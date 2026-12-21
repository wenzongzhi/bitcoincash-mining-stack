import asyncio
import datetime
import ipaddress
import json
import logging
import time
import uuid
from urllib.parse import quote

import httpx
from fastapi import Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import Field, field_validator

from . import ROOT, __version__, auth
from .api import Limits, accepted, app_base, logs
from .config import Apply, Command, Fault, Id, Model, Port, TestConfig, hostname
from .db import db, migrate, ms, stamp
from .server import shutdown_event, start, terminate


class WebConfig(Model):
    public_host: str = "0.0.0.0"
    public_port: Port = 8000
    advertised_stratum_endpoint: str | None = None

    @field_validator("public_host")
    @classmethod
    def ip(cls, v):
        return str(ipaddress.IPv4Address(v))

    @field_validator("advertised_stratum_endpoint")
    @classmethod
    def endpoint(cls, v):
        if v is None:
            return v
        host, _, port = v.rpartition(":")
        if (
            hostname(host) == "0.0.0.0"
            or not port.isascii()
            or not port.isdigit()
            or not 1 <= int(port) <= 65535
        ):
            raise ValueError()
        return f"{host}:{int(port)}"


class WebApply(Command):
    config: WebConfig


class Login(Model):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(max_length=256, repr=False)


class Password(Model):
    current_password: str = Field(max_length=256, repr=False)
    new_password: str = Field(min_length=12, max_length=256, repr=False)


class SetupTest(Model):
    setup_code: str = Field(max_length=128, repr=False)
    core_config: dict


class Setup(SetupTest, Login):
    request_id: Id
    web_config: WebConfig = WebConfig()


class Resume(Model):
    request_id: Id | None = None
    core_config: dict | None = None


class Metrics(Model):
    active_connections: int | None
    hashrate_5m_hps: float | None
    hashrate_1h_hps: float | None
    warming_up: bool | None
    accepted_count: int | None
    rejected_count: int | None
    best_difficulty: float | None


class Worker(Metrics):
    name: str
    online: bool
    first_seen_at: str
    last_seen_at: str
    last_share_at: str | None


class Summary(Metrics):
    network: str | None
    generated_at: str
    stale: bool
    active_workers: int | None
    blocks_found: int | None
    active_chain_blocks: int | None
    orphaned_blocks: int | None


class Pool(Summary):
    schema_version: int = 1
    state: str
    stratum_port: int | None = None
    stratum_endpoint: str | None = None
    height: int | None
    network_difficulty: float | None


class Address(Summary):
    canonical_address: str
    found: bool
    workers: list[Worker]
    next_cursor: str | None


def project(cls, obj):
    return cls.model_validate(
        {k: v for k, v in obj.items() if k in cls.model_fields}
    ).model_dump()


def asset(name):
    return FileResponse(
        ROOT / "static" / name,
        media_type={".js": "text/javascript", ".css": "text/css", ".html": "text/html"}[
            name[name.rfind(".") :]
        ],
    )


def outdated(data):
    try:
        return (
            abs(
                time.time()
                - datetime.datetime.fromisoformat(data["generated_at"]).timestamp()
            )
            > 5
        )
    except (KeyError, ValueError, TypeError):
        return True


class Web:
    def __init__(self, paths, transport=None):
        self.paths = paths
        self.path = paths.root / "web/web.db"
        migrate(self.path)
        with db(self.path, True) as d:
            cutoff = ms() - 90 * 86400000
            d.execute("DELETE FROM web_audit WHERE at < ?", (cutoff,))
            d.execute("DELETE FROM web_operations WHERE completed_at < ?", (cutoff,))
            d.execute(
                "UPDATE web_operations SET state='INTERRUPTED',completed_at=? WHERE state='RUNNING'",
                (ms(),),
            )
        self.client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{paths.control}/internal/v1/",
            timeout=5,
            headers={"Authorization": "Bearer " + paths.key.decode()},
            trust_env=False,
            transport=transport,
        )
        self.pair = None
        self.cache = None
        self.expires = 0
        self.task = None
        self.public = public(self)
        self.admin = admin(self)

    async def call(self, route, body=None, params=None):
        try:
            if body is None:
                r = await self.client.get(route, params=params)
            else:
                r = await self.client.post(
                    route, json=body, timeout=125 if route == "config/test" else 5
                )
            obj = r.json()
            if r.status_code >= 400:
                raise Fault(obj["error"]["code"], r.status_code)
            return obj
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise Fault("CORE_UNAVAILABLE", 503)

    def settings(self):
        with db(self.path) as d:
            return dict(
                d.execute(
                    "SELECT revision,public_host,public_port,advertised_stratum_endpoint FROM web_config"
                ).fetchone()
            )

    async def bind(self, c):
        pair = await start(self.public, c["public_host"], c["public_port"])
        host = c["public_host"] if c["public_host"] != "0.0.0.0" else "127.0.0.1"
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
                health = await client.get(f"http://{host}:{c['public_port']}/healthz")
                health.raise_for_status()
            return pair
        except Exception:
            await terminate(pair)
            raise

    def op(self, oid):
        with db(self.path) as d:
            row = d.execute(
                "SELECT * FROM web_operations WHERE operation_id=?", (oid,)
            ).fetchone()
            if row:
                return dict(
                    operation_id=oid,
                    kind="web",
                    state=row["state"],
                    error={"code": row["error_code"]} if row["error_code"] else None,
                )

    def apply(self, b):
        oid = str(uuid.uuid4())
        cfg = b.config.model_dump_json()
        with db(self.path, True) as d:
            found = d.execute(
                "SELECT * FROM web_operations WHERE request_id=?", (b.request_id,)
            ).fetchone()
            if found:
                if (
                    found["candidate_json"] != cfg
                    or found["expected_revision"] != b.expected_revision
                ):
                    raise Fault("REQUEST_ID_REUSE", 409)
                return self.op(found["operation_id"])
            if self.task and not self.task.done():
                raise Fault("OPERATION_BUSY", 409)
            if self.settings()["revision"] != b.expected_revision:
                raise Fault("REVISION_CONFLICT", 409)
            d.execute(
                "INSERT INTO web_operations VALUES(?,?,'RUNNING',?,?,NULL,?,NULL)",
                (oid, b.request_id, b.expected_revision, cfg, ms()),
            )
        self.task = asyncio.create_task(self.rebind(oid, b.config.model_dump()))
        return self.op(oid)

    async def rebind(self, oid, c):
        old = self.settings()
        pair = self.pair
        new = None
        changed = not pair or any(
            c[k] != old[k] for k in ("public_port", "public_host")
        )
        try:
            if changed:
                if c["public_port"] == old["public_port"]:
                    await terminate(pair)
                    self.pair = None
                new = await self.bind(c)
            with db(self.path, True) as d:
                d.execute(
                    "UPDATE web_config SET public_host=?,public_port=?,advertised_stratum_endpoint=?,revision=revision+1,updated_at=?",
                    (
                        c["public_host"],
                        c["public_port"],
                        c["advertised_stratum_endpoint"],
                        ms(),
                    ),
                )
                d.execute(
                    "UPDATE web_operations SET state='SUCCEEDED',completed_at=? WHERE operation_id=?",
                    (ms(), oid),
                )
                d.execute(
                    "INSERT INTO web_audit VALUES(NULL,?,'listener','SUCCEEDED')",
                    (ms(),),
                )
        except Exception:
            await terminate(new)
            with db(self.path, True) as d:
                d.execute(
                    "UPDATE web_operations SET state='ROLLED_BACK',error_code='PORT_CONFLICT',completed_at=? WHERE operation_id=?",
                    (ms(), oid),
                )
            if not self.pair:
                try:
                    self.pair = await self.bind(old)
                except Exception:
                    logging.error("PUBLIC_UNAVAILABLE")
            return
        if new:
            previous, self.pair = self.pair, new
            await terminate(previous)


def public(w):
    limits = Limits()
    app = app_base("BCH Mining Dashboard")

    @app.get("/")
    @app.get("/address/{address}")
    def homepage():
        return asset("public.html")

    @app.get("/style.css")
    def css():
        return asset("style.css")

    @app.get("/public.js")
    def js():
        return asset("public.js")

    @app.get("/healthz")
    def health():
        return {"ok": True}

    @app.get("/api/v1/pool", response_model=Pool)
    async def pool(request: Request):
        limits.check((request.client.host, "pool"))
        offline = False
        if time.monotonic() >= w.expires:
            try:
                w.cache = project(Pool, await w.call("stats/pool"))
                w.expires = time.monotonic() + 0.8
            except Fault:
                offline = True
                try:
                    snap = json.loads(w.paths.snapshot.read_text("utf8"))
                    if snap["schema_version"] == 1:
                        w.cache = project(Pool, snap["pool"])
                except (KeyError, OSError, ValueError, TypeError):
                    pass
        obj = dict(w.cache or dict.fromkeys(Pool.model_fields))
        if offline or outdated(obj):
            obj.update(
                schema_version=1,
                generated_at=obj["generated_at"] or stamp(),
                stale=True,
                state="OFFLINE",
            )
            for k in (
                "height",
                "network_difficulty",
                "active_connections",
                "active_workers",
                "hashrate_5m_hps",
                "hashrate_1h_hps",
                "warming_up",
            ):
                obj[k] = None
        endpoint = w.settings()["advertised_stratum_endpoint"]
        obj["stratum_endpoint"] = "stratum+tcp://" + endpoint if endpoint else None
        return obj

    @app.get("/api/v1/address/{address}", response_model=Address)
    async def address(
        request: Request, address: str, limit: int = 25, cursor: str | None = None
    ):
        limits.check((request.client.host, "address"))
        if (
            not 1 <= limit <= 100
            or len(address) > 160
            or not address.isascii()
            or not address.replace(":", "").isalnum()
        ):
            raise Fault("INVALID_ADDRESS", 400)
        obj = await w.call(
            "stats/address/" + quote(address, safe=""),
            params=dict(limit=limit, cursor=cursor or ""),
        )
        obj["workers"] = [project(Worker, i) for i in obj["workers"]]
        return project(Address, obj)

    return app


def admin(w):
    p = "/admin/api/v1"
    path = w.path
    limits = Limits()
    allowed = {f"{host}:{w.paths.admin}" for host in ("127.0.0.1", "localhost")}

    def guard(req):
        host = req.headers.get("host")
        if host not in allowed or (
            req.method == "POST"
            and req.headers.get("origin") != req.url.scheme + "://" + host
        ):
            raise Fault("HOST_ORIGIN_DENIED", 403)
        route = req.url.path
        if route.startswith(p + "/") and route[len(p) :] not in (
            "/login",
            "/setup/status",
            "/setup/test",
            "/setup/complete",
        ):
            scope = {
                "/session": None,
                "/logout": None,
                "/setup/resume": "SETUP_RESUME",
            }.get(route[len(p) :], "FULL")
            req.state.identity = auth.session(path, req, scope)

    app = app_base("BCH Mining Admin", guard)
    app.router.redirect_slashes = False

    @app.get(p + "/setup/status")
    def status():
        with db(path) as d:
            return {"state": auth.state(d)["state"]}

    @app.get("/")
    def home():
        return RedirectResponse(
            "/admin/setup"
            if status()["state"] == "UNINITIALIZED"
            else "/admin/overview"
        )

    @app.get("/admin/{page}")
    @app.get("/admin/setup/resume")
    def page(request: Request):
        if request.url.path not in ("/admin/setup", "/admin/login"):
            try:
                auth.session(
                    path,
                    request,
                    "SETUP_RESUME" if request.url.path.endswith("/resume") else "FULL",
                )
            except Fault:
                return RedirectResponse("/admin/login")
        return asset("admin.html")

    @app.get("/style.css")
    def css():
        return asset("style.css")

    @app.get("/admin.js")
    def js():
        return asset("admin.js")

    def verify(req, code):
        k = (req.client.host, "setup")
        limits.check(k, 5, 300, False)
        try:
            with db(path) as d:
                auth.verify(d, code)
        except Fault:
            limits.check(k, 5, 300)
            raise

    @app.post(p + "/setup/test")
    async def setup_test(request: Request, b: SetupTest):
        verify(request, b.setup_code)
        return await w.call("config/test", dict(candidate_config=b.core_config))

    async def initial(req, cfg):
        op = await w.call(
            "config/apply",
            dict(request_id=req, expected_revision=0, candidate_config=cfg),
        )
        with db(path, True) as d:
            d.execute(
                "UPDATE setup_state SET core_operation_id=?,updated_at=? WHERE setup_request_id=?",
                (op["operation_id"], ms(), req),
            )
        return accepted(op, p)

    @app.post(p + "/setup/complete", status_code=202)
    async def complete(request: Request, b: Setup):
        verify(request, b.setup_code)
        if b.web_config.public_port in (w.paths.admin, w.paths.control):
            raise Fault("PORT_CONFLICT", 409)
        if not 12 <= len(b.password) <= 256:
            raise Fault("INVALID_PASSWORD", 400)
        encoded = await asyncio.to_thread(auth.password, b.password)
        with db(path, True) as d:
            auth.verify(d, b.setup_code)
            d.execute("UPDATE setup_codes SET consumed_at=?", (ms(),))
            d.execute(
                "INSERT INTO admin_identity VALUES(1,?,?,1,?,?)",
                (b.username, encoded, ms(), ms()),
            )
            d.execute(
                "UPDATE setup_state SET state='PENDING',setup_request_id=?,updated_at=?,pending_web=?",
                (b.request_id, ms(), b.web_config.model_dump_json()),
            )
        return await initial(b.request_id, b.core_config)

    @app.post(p + "/setup/resume")
    async def resume(b: Resume):
        with db(path) as d:
            r = auth.state(d)
        if r["state"] != "PENDING":
            raise Fault("SETUP_LOCKED", 403)
        try:
            op = await w.call(
                "operations", params=dict(request_id=r["setup_request_id"])
            )
        except Fault as e:
            if e.status != 404:
                raise
            op = dict(state="INTERRUPTED")
        if (
            op["state"] == "SUCCEEDED"
            and op.get("kind") == "apply"
            and op.get("from_revision") == 0
        ):
            with db(path, True) as d:
                current = auth.state(d)
                if (
                    current["state"] != "PENDING"
                    or current["setup_request_id"] != r["setup_request_id"]
                ):
                    raise Fault("SETUP_LOCKED", 403)
                d.execute(
                    "UPDATE setup_state SET state='READY',core_revision=?,updated_at=?",
                    (op["active_revision"], ms()),
                )
                d.execute("DELETE FROM admin_sessions")
            result = w.apply(
                WebApply(
                    request_id="setup-" + uuid.uuid4().hex,
                    expected_revision=w.settings()["revision"],
                    config=WebConfig.model_validate_json(r["pending_web"]),
                )
            )
            return dict(state="READY", web_operation=result["operation_id"])
        if (
            op["state"] in ("FAILED", "INTERRUPTED", "ROLLED_BACK")
            and b.core_config
            and b.request_id
        ):
            if b.request_id == r["setup_request_id"]:
                raise Fault("REQUEST_ID_REUSE", 409)
            with db(path, True) as d:
                if (
                    d.execute(
                        "UPDATE setup_state SET setup_request_id=?,updated_at=? WHERE state='PENDING' AND setup_request_id=?",
                        (b.request_id, ms(), r["setup_request_id"]),
                    ).rowcount
                    != 1
                ):
                    raise Fault("OPERATION_BUSY", 409)
            return await initial(b.request_id, b.core_config)
        return op

    @app.post(p + "/login")
    async def login(request: Request, response: Response, b: Login):
        keys = [("ip", request.client.host), ("name", b.username)]
        for key in keys:
            limits.check(key, 5, 300, False)
        try:
            token, scope = await asyncio.to_thread(
                auth.login, path, b.username, b.password
            )
        except Fault:
            for key in keys:
                limits.check(key, 5, 300)
            raise
        response.set_cookie(
            "bms",
            token,
            max_age=43200,
            path="/admin",
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
        return dict(scope=scope)

    @app.get(p + "/session")
    def session(request: Request):
        return request.state.identity

    @app.post(p + "/logout")
    def logout(request: Request, response: Response):
        with db(path, True) as d:
            d.execute(
                "DELETE FROM admin_sessions WHERE session_hash=?",
                (auth.digest(request.cookies["bms"]),),
            )
        response.delete_cookie("bms", path="/admin")
        return {"ok": True}

    @app.post(p + "/password")
    def password(b: Password):
        auth.reset(path, b.new_password, b.current_password)
        return {"ok": True}

    @app.get(p + "/overview")
    async def overview():
        try:
            health = await w.call("health")
        except Fault:
            health = dict(state="OFFLINE", error="CORE_UNAVAILABLE")
        return dict(
            core=health,
            version=__version__,
            data_dir=str(w.paths.root),
            public_ready=bool(w.pair),
            admin_ready=True,
        )

    @app.get(p + "/settings/core")
    async def core():
        return await w.call("config")

    @app.post(p + "/settings/core/test")
    async def test(b: TestConfig):
        return await w.call("config/test", b.model_dump())

    @app.post(p + "/settings/core/apply", status_code=202)
    async def update(b: Apply):
        return accepted(await w.call("config/apply", b.model_dump()), p)

    @app.get(p + "/settings/web")
    def web():
        return w.settings()

    @app.post(p + "/settings/web/apply", status_code=202)
    async def listener(b: WebApply):
        if b.config.public_port in (w.paths.admin, w.paths.control):
            raise Fault("PORT_CONFLICT", 409)
        return accepted(w.apply(b), p)

    @app.post(p + "/engine/{action}", status_code=202)
    async def engine(action: str, b: Command):
        if action not in ("start", "stop", "restart"):
            raise Fault("INVALID_REQUEST", 400)
        return accepted(await w.call("engine/" + action, b.model_dump()), p)

    @app.get(p + "/operations/{oid}")
    async def operation(oid: uuid.UUID):
        return w.op(str(oid)) or await w.call("operations/" + str(oid))

    @app.get(p + "/workers")
    async def workers(limit: int = 25, cursor: int = 0):
        return await w.call("workers", params=dict(limit=limit, cursor=cursor))

    @app.get(p + "/logs")
    async def history(
        component: str = "core", level: str = "", cursor: int = 0, limit: int = 50
    ):
        if component == "web":
            return logs(path, "web", limit, cursor, level)
        if component != "core":
            raise Fault("INVALID_REQUEST", 400)
        return await w.call(
            "logs", params=dict(limit=limit, level=level, cursor=cursor)
        )

    return app


async def web_service(paths):
    event = shutdown_event()
    w = Web(paths)
    console = await start(w.admin, "127.0.0.1", paths.admin)
    try:
        try:
            w.pair = await w.bind(w.settings())
        except Exception:
            logging.error("PUBLIC_UNAVAILABLE")
        while not event.is_set():
            if console[1].done():
                raise RuntimeError("ADMIN_STOPPED")
            await asyncio.sleep(0.2)
    finally:
        await terminate(console)
        if w.task:
            await w.task
        await terminate(w.pair)
        await w.client.aclose()
