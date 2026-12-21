from types import SimpleNamespace

import httpx
import pytest
from conftest import port, wait
from fastapi.testclient import TestClient
from harness import legacy

from bch_mining_stack import auth
from bch_mining_stack.api import control
from bch_mining_stack.config import Fault
from bch_mining_stack.web import Web

origin = "http://127.0.0.1:8001"
creds = dict(username="admin", password="not a real password")


@pytest.fixture
def web(tmp_path, manager):
    (tmp_path / "web").mkdir()
    paths = SimpleNamespace(
        root=tmp_path,
        key=manager.key,
        control=17333,
        admin=8001,
        snapshot=manager.snapshot,
    )
    w = Web(paths, httpx.ASGITransport(app=control(manager)))
    with TestClient(w.admin, base_url=origin, headers={"Origin": origin}) as c:
        yield w, c
        if w.pair:
            from bch_mining_stack.server import terminate

            c.portal.call(terminate, w.pair)
        c.portal.call(w.client.aclose)


p = "/admin/api/v1/"


def sign(c):
    r = c.post(p + "login", json=creds)
    assert r.status_code == 200, r.text
    assert "HttpOnly" in r.headers["set-cookie"]
    token = c.get(p + "session").json()["csrf_token"]
    c.headers["X-CSRF-Token"] = token


def setup(web, cfg, manager):
    w, c = web
    code = auth.issue(w.path)
    body = dict(
        **creds,
        setup_code=code,
        request_id="setup",
        core_config=cfg,
        web_config=dict(public_host="127.0.0.1", public_port=port()),
    )
    assert (
        c.post(
            p + "setup/test", json=dict(setup_code=code, core_config=cfg)
        ).status_code
        == 200
    )
    assert c.post(p + "setup/complete", json=body).status_code == 202
    assert c.post(p + "setup/complete", json=body).status_code == 403
    wait(lambda: manager.revision == 1)
    sign(c)
    assert c.get(p + "overview").status_code == 403
    r = c.post(p + "setup/resume", json={})
    assert r.json()["state"] == "READY", r.text
    wait(lambda: w.op(r.json()["web_operation"])["state"] == "SUCCEEDED")
    sign(c)
    with pytest.raises(Fault):
        auth.issue(w.path)


def test_legacy_demo_is_not_served(web):
    w, admin = web
    with TestClient(w.public) as public:
        for client, script in ((public, "/public.js"), (admin, "/admin.js")):
            home = client.get("/")
            assert home.status_code == 200
            assert script in home.text
            assert client.get("/?plugin=dummy").content == home.content
            for path in (
                "/static/index.html",
                "/static/app.js",
                "/api/plugins",
                "/api/plugins/dummy/snapshot",
                "/api/plugins/dummy/metrics",
            ):
                assert client.get(path).status_code == 404


def test_public(web, manager, cfg):
    w, c = web
    with TestClient(w.public) as client:
        for url in (
            "/admin/api/v1/session",
            "/admin/login",
            "/api/plugins",
            "/internal/v1/config",
            "/docs",
            "/openapi.json",
            "/runtime_status.json",
            "/admin.js",
        ):
            assert client.get(url).status_code == 404
        assert client.get("/api/v1/pool").json()["state"] == "UNCONFIGURED"
        setup(web, cfg, manager)
        w.expires = 0
        pool = client.get("/api/v1/pool")
        assert pool.json()["state"] == "RUNNING"
        assert all(
            s not in pool.text
            for s in ("127.0.0.1", "dummy-xyz", "rpc", "session", "abcd")
        )
        addr = client.get("/api/v1/address/" + legacy())
        assert addr.json()["found"] is False
        assert client.get("/api/v1/address/bad").status_code == 400
        assert (
            client.get("/api/v1/address/" + legacy() + "?limit=500").status_code == 400
        )

        async def offline(*args, **kwargs):
            raise Fault("CORE_UNAVAILABLE", 503)

        w.call = offline
        w.expires = 0
        pool = client.get("/api/v1/pool").json()
        assert (
            pool["stale"]
            and pool["state"] == "OFFLINE"
            and pool["active_workers"] is None
        )
        assert c.get(p + "overview").json()["core"]["state"] == "OFFLINE"
        assert (
            c.post(
                p + "engine/start", json=dict(request_id="another", expected_revision=1)
            ).status_code
            == 503
        )


def test_admin(web, cfg, manager):
    w, c = web
    assert c.get(p + "overview").status_code == 401
    assert c.get(p + "session", headers={"host": "invalid"}).status_code == 403
    assert (
        c.post(p + "login", json=creds, headers={"origin": "http://bad"}).status_code
        == 403
    )
    assert c.post(p + "login", json=dict(creds, x="x" * 33000)).status_code == 400
    setup(web, cfg, manager)
    assert (
        c.post(p + "logout", json={}, headers={"X-CSRF-Token": "bad"}).status_code
        == 403
    )
    assert "dummy-xyz" not in c.get(p + "settings/core").text
    assert b"dummy-xyz" not in w.path.read_bytes()
    assert (
        c.post(
            p + "password",
            json=dict(
                current_password=creds["password"], new_password="another test value"
            ),
        ).status_code
        == 200
    )
    assert c.get(p + "session").status_code == 401
    for _ in range(5):
        assert c.post(p + "login", json=creds).status_code == 401
    assert c.post(p + "login", json=creds).status_code == 429


def test_web_listener(web, cfg, manager):
    w, c = web
    setup(web, cfg, manager)
    old = w.settings()
    op = c.post(
        p + "settings/web/apply",
        json=dict(
            request_id="new",
            expected_revision=old["revision"],
            config={"public_host": "127.0.0.1", "public_port": cfg["stratum"]["port"]},
        ),
    ).json()
    wait(lambda: w.op(op["operation_id"])["state"] == "ROLLED_BACK")
    assert (
        httpx.get(
            "http://127.0.0.1:%s/healthz" % old["public_port"], trust_env=False
        ).status_code
        == 200
    )
    assert w.settings() == old and manager.status() == "RUNNING"
