import collections
import hmac
import logging
import sqlite3
import time
import uuid

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import __version__
from .config import Apply, Command, Fault, TestConfig
from .db import db, stamp


def failure(code, status):
    return JSONResponse(
        {
            "error": dict(
                code=code,
                message=code.replace("_", " ").capitalize(),
                request_id=uuid.uuid4().hex,
                field_errors={},
            )
        },
        status,
        headers={"Retry-After": "60"} if status == 429 else None,
    )


def app_base(title, guard=None):
    app = FastAPI(
        title=title,
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        return failure("INVALID_REQUEST", 400)

    @app.exception_handler(Fault)
    async def fault(req, exc):
        return failure(exc.code, exc.status)

    @app.middleware("http")
    async def protect(req, call_next):
        try:
            if guard:
                guard(req)
            if req.method == "POST":
                if (
                    req.headers.get("content-type", "").partition(";")[0]
                    != "application/json"
                ):
                    raise Fault("INVALID_REQUEST", 400)
                body = bytearray()
                async for chunk in req.stream():
                    body.extend(chunk)
                    if len(body) > 32768:
                        raise Fault("INVALID_REQUEST", 400)
                req._body = bytes(body)
            response = await call_next(req)
        except Fault as e:
            response = failure(e.code, e.status)
        except sqlite3.Error:
            response = failure("STATS_UNAVAILABLE", 503)
        except Exception:
            logging.error("HTTP_INTERNAL_ERROR")
            response = failure("INTERNAL_ERROR", 500)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
                "Referrer-Policy": "no-referrer",
            }
        )
        return response

    return app


def accepted(op, prefix):
    return JSONResponse(
        op, 202, headers={"Location": prefix + "/operations/" + op["operation_id"]}
    )


def logs(path, component, limit, cursor, level):
    if not 1 <= limit <= 200 or cursor < 0:
        raise Fault("INVALID_CURSOR", 400)
    table = {"core": "core_audit", "web": "web_audit"}[component]
    with db(path) as d:
        rows = d.execute(
            f"SELECT id,at,action,result FROM {table} WHERE id<? ORDER BY id DESC LIMIT ?",
            (cursor or 2**63 - 1, limit),
        ).fetchall()
    items = [
        dict(
            at=stamp(r[1]),
            component=component,
            action=r[2],
            result=r[3],
            level="INFO" if r[3] == "SUCCEEDED" else "ERROR",
        )
        for r in rows
    ]
    return dict(
        items=[i for i in items if not level or level == i["level"]],
        next_cursor=rows[-1][0] if len(rows) == limit else None,
    )


class Limits:
    def __init__(self):
        self.times = collections.OrderedDict()

    def check(self, k, n=60, seconds=60, record=True):
        now = time.monotonic()
        entries = self.times.setdefault(k, collections.deque())
        while entries and entries[0] <= now - seconds:
            entries.popleft()
        if len(entries) >= n:
            raise Fault("RATE_LIMITED", 429)
        if record:
            entries.append(now)
        if len(self.times) > 4096:
            self.times.popitem(last=False)


def control(manager):
    def guard(req):
        if not hmac.compare_digest(
            req.headers.get("authorization", "").encode(), b"Bearer " + manager.key
        ):
            raise Fault("INVALID_CONTROL_TOKEN", 401)

    app = app_base("Mining control", guard)
    p = "/internal/v1"
    app.get(p + "/health")(manager.health)
    app.get(p + "/stats/pool")(manager.pool)

    @app.get(p + "/config")
    def config():
        return dict(
            config=manager.config.safe() if manager.config else None,
            revision=manager.revision,
            desired_running=manager.desired,
        )

    @app.post(p + "/config/test")
    def test(body: TestConfig):
        return manager.validate(manager.candidate(body.candidate_config))

    @app.post(p + "/config/apply", status_code=202)
    def apply(body: Apply):
        return accepted(manager.enqueue("apply", body), p)

    @app.post(p + "/engine/{action}", status_code=202)
    def engine(action: str, body: Command):
        if action not in ("start", "stop", "restart"):
            raise Fault("INVALID_REQUEST", 400)
        return accepted(manager.enqueue(action, body), p)

    @app.get(p + "/operations/{oid}")
    def operation(oid: str):
        return manager.operation(oid)

    @app.get(p + "/operations")
    def lookup(request_id: str):
        return manager.operation(req=request_id)

    @app.get(p + "/stats/address/{address}")
    def address(address: str, limit: int = 25, cursor: str | None = None):
        if not 1 <= limit <= 100:
            raise Fault("INVALID_REQUEST", 400)
        return manager.stats.summary(manager.network(), address, limit, cursor)

    @app.get(p + "/workers")
    def workers(limit: int = 25, cursor: int = 0):
        if not 1 <= limit <= 100 or cursor < 0:
            raise Fault("INVALID_CURSOR", 400)
        rows = manager.stats.workers(manager.network())
        return dict(
            items=rows[cursor : cursor + limit],
            next_cursor=cursor + limit if len(rows) > cursor + limit else None,
        )

    @app.get(p + "/logs")
    def history(limit: int = 50, cursor: int = 0, level: str = ""):
        return logs(manager.path, "core", limit, cursor, level)

    return app
