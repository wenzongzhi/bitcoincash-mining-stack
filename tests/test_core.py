import json
import socket

import pytest
from bch_stratum_core.codec import payout
from bch_stratum_core.rpc import RpcError
from conftest import run, wait
from fastapi.testclient import TestClient
from harness import Miner, legacy

from bch_mining_stack.api import control
from bch_mining_stack.config import Fault
from bch_mining_stack.db import db, migrate
from bch_mining_stack.manager import Manager


def test_control(manager, cfg, node):
    with TestClient(control(manager), base_url="http://testserver/internal/v1/") as c:
        assert c.get("health").status_code == 401
        c.headers["authorization"] = "Bearer abcd"
        assert c.get("health").json()["state"] == "UNCONFIGURED"
        body = dict(request_id="A", expected_revision=0, candidate_config=cfg)
        assert (
            c.post(
                "config/test", json={"candidate_config": dict(cfg, extra=3)}
            ).status_code
            == 422
        )
        node.fault = "auth"
        assert (
            c.post("config/test", json={"candidate_config": cfg}).json()["error"][
                "code"
            ]
            == "RPC_AUTH_FAILED"
        )
        node.fault = ""
        node.ibd = True
        result = c.post("config/apply", json=body)
        assert result.status_code == 202, result.text
        wait(lambda: manager.revision == 1)
        assert (
            c.post("config/apply", json=body).json()["operation_id"]
            == result.json()["operation_id"]
        )
        assert (
            c.post("config/apply", json=dict(body, request_id="b")).status_code == 409
        )
        assert (
            c.post("config/apply", json=dict(body, expected_revision=1)).status_code
            == 409
        )
        assert manager.status() == "WAITING_FOR_NODE"
        node.ibd = False
        wait(lambda: manager.status() == "RUNNING")
        assert "dummy-xyz" not in c.get("config").text
        assert run(manager, "stop", "s")["state"] == "SUCCEEDED"
        assert run(manager, request_id="b", cfg=cfg)["state"] == "SUCCEEDED"
        assert manager.status() == "STOPPED"


def test_rollback(manager, cfg, node, monkeypatch):
    assert run(manager, cfg=cfg)["state"] == "SUCCEEDED"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        other = dict(cfg, stratum=dict(cfg["stratum"], port=s.getsockname()[1]))
        assert (
            run(manager, request_id="2", cfg=other)["error"]["code"] == "PORT_CONFLICT"
        )
    launch = manager.launch

    def fail(c):
        if c.rpc.username == "new":
            raise RpcError("RPC_UNREACHABLE")
        launch(c)

    monkeypatch.setattr(manager, "launch", fail)
    cfg["rpc"]["username"] = "new"
    assert run(manager, request_id="3", cfg=cfg)["state"] == "ROLLED_BACK"
    assert manager.revision == 1 and manager.status() == "RUNNING"
    node.chain = "chip"
    cfg["network"] = "chipnet"
    cfg["rpc"]["username"] = "old"
    assert run(manager, request_id="4", cfg=cfg)["state"] == "SUCCEEDED"
    assert manager.network() == "chipnet"


def test_sessions(manager, cfg, node):
    run(manager, cfg=cfg)
    stats = manager.stats
    a, b = [Miner(cfg["stratum"]["port"]) for i in range(2)]
    addr = legacy()
    canonical = payout(addr)[0]
    j = a.login(addr)
    b.login(canonical)
    assert (
        manager.pool()["active_connections"] == 2
        and manager.pool()["active_workers"] == 1
    )
    with db(stats.path, True):
        for i in range(32):
            assert a.call("submit", addr, j[0], "00000000", j[7], f"{i:08x}")["result"]
            if node.blocks:
                break
        wait(lambda: node.blocks)
        assert (
            a.call("submit", addr, j[0], "00000000", j[7], f"{i:08x}")["error"][0] == 22
        )

    def lookup():
        return stats.summary("mainnet", canonical.split(":")[1])

    wait(lambda: lookup()["blocks_found"] == 1 and lookup()["rejected_count"] == 1)
    assert lookup()["best_difficulty"] > 0 and lookup()["accepted_count"] == i + 1
    assert lookup()["hashrate_5m_hps"] > 0
    assert not stats.summary("mainnet", legacy(2))["found"]
    with pytest.raises(Fault):
        stats.summary("mainnet", addr, cursor="bad")
    node.confirmations = -1
    stats.recheck("mainnet", manager.engine.rpc)
    a.close()
    b.close()
    wait(
        lambda: not lookup()["active_connections"] and lookup()["orphaned_blocks"] == 1
    )
    assert lookup()["hashrate_5m_hps"] == 0
    assert "dummy-xyz" not in manager.snapshot.read_text()


def test_restart(tmp_path, cfg):
    path = tmp_path / "snap"

    def new():
        return Manager(tmp_path, b"key", path)

    m = new()
    run(m, cfg=cfg)
    run(m, "stop", "s")
    m.close()
    with db(m.path, True) as d:
        d.execute("UPDATE operations SET state='RUNNING' WHERE request_id='s'")
    m = new()
    try:
        assert m.operation(req="s")["state"] == "INTERRUPTED"
        assert m.state == "STOPPED" and m.revision == 1
        run(m, "start", "again")
        assert m.state == "RUNNING"
    finally:
        m.close()
    assert json.loads(path.read_text())["state"] == "STOPPED"
    with db(m.path, True) as d:
        d.execute("INSERT INTO schema_migrations VALUES(2,1)")
    with pytest.raises(RuntimeError):
        migrate(m.path)
