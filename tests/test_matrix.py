import threading

import pytest
from bch_stratum_core.codec import payout
from bch_stratum_core.config import MiningConfig
from bch_stratum_core.jobs import Template
from bch_stratum_core.rpc import RpcClient
from conftest import run, wait
from harness import Miner, legacy, template

from bch_mining_stack.config import Apply, Fault
from bch_mining_stack.db import db
from bch_mining_stack.stats import rates


def test_candidate_proposal_and_unknown(node):
    t = Template.parse(dict(template(), capabilities=["proposal"]), "mainnet")
    rpc = RpcClient(MiningConfig("u", "p", rpc_port=node.port, proposal=True))
    calls = []

    def call(method, params):
        calls.append((method, params))
        return "bad-cb"

    rpc.call = call
    assert rpc.submit(t, "00" * 32, "00")[0] == "REJECTED"
    assert calls == [
        ("getblocktemplate", [dict(mode="proposal", data="00", workid="mock-7")])
    ]
    node.fault = "getblocktemplate"
    rpc = RpcClient(rpc.config)
    assert rpc.submit(t, "00" * 32, "00")[0] == "ACCEPTED"
    assert node.blocks == [["00", {"workid": "mock-7"}]]
    node.fault = "submitblock"
    t = Template.parse(template(), "mainnet")
    assert rpc.submit(t, "00" * 32, "00") == ("ACCEPTED", 1)
    assert len(node.blocks) == 2


def test_concurrent(manager, cfg, monkeypatch):
    paused = threading.Event()
    release = threading.Event()
    validate = manager.validate

    def delay(c):
        paused.set()
        release.wait(4)
        return validate(c)

    monkeypatch.setattr(manager, "validate", delay)
    args = dict(request_id="same", candidate_config=cfg, expected_revision=0)
    first = manager.enqueue("apply", Apply(**args))
    try:
        assert paused.wait(2)
        assert (
            first["operation_id"]
            == manager.enqueue("apply", Apply(**args))["operation_id"]
        )
        with pytest.raises(Fault, match="OPERATION_BUSY"):
            manager.enqueue("apply", Apply(**dict(args, request_id="other")))
        assert manager.engine is None
    finally:
        release.set()
    wait(lambda: manager.status() == "RUNNING")
    del cfg["rpc"]["password"]
    assert run(manager, request_id="retain", cfg=cfg)["state"] == "SUCCEEDED"
    assert manager.config.rpc.password == "dummy-xyz"


def test_pagination_and_work(manager, cfg):
    run(manager, cfg=cfg)
    stats = manager.stats
    addr, script = payout(legacy(), "mainnet")
    for i in range(3):
        stats.event(
            "connect",
            network="mainnet",
            session=str(i),
            generation=1,
            address=addr,
            script=script,
            name=f"w{i}",
            ip="192.0.2.1",
            agent="sim",
        )
        if i != 0:
            stats.event("disconnect", network="mainnet", session=str(i), generation=1)
    stats.event(
        "accept",
        network="mainnet",
        session="0",
        generation=1,
        assigned=4096,
        actual=1e8,
    )
    wait(lambda: manager.pool()["accepted_count"] == 1)
    a = stats.summary("mainnet", addr, 1)
    assert a["workers"][0]["name"] == "w0" and a["workers"][0]["online"]
    assert a["hashrate_5m_hps"] == 4096 * 2**32 / 300
    assert not stats.summary("mainnet", addr, 1, a["next_cursor"])["workers"][0][
        "online"
    ]
    with pytest.raises(Fault):
        stats.summary("mainnet", legacy(2), 1, a["next_cursor"])
    with db(stats.path) as d:
        assert d.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert not d.execute("PRAGMA foreign_key_check").fetchall()
        assert (
            d.execute("SELECT accepted_work FROM worker_minutes").fetchone()[0] == 4096
        )
    assert stats.summary("chipnet")["accepted_count"] == 0
    assert rates([(0, 1)], (300, 300))["hashrate_5m_hps"] == 0


def test_protocol_compatibility(manager, cfg, node):
    node.gbt["bits"] = "1d00ffff"
    run(manager, cfg=cfg)
    m = Miner(cfg["stratum"]["port"])
    try:
        params = {
            "version-rolling.mask": "00001000",
            "version-rolling.min-bit-count": 2,
            "minimum-difficulty.value": 2048,
        }
        response = m.call(
            "configure",
            ["version-rolling", "minimum-difficulty", "info", "unknown"],
            params,
        )["result"]
        assert (
            response["version-rolling.mask"] == "00000000" and not response["unknown"]
        )
        assert m.call("extranonce.subscribe")["result"]
        j = m.login(legacy())
        s = manager.engine.clients[0]
        s.send_client_message("test")
        assert m.read() == dict(id=None, method="client.show_message", params=["test"])
        assert (
            m.call("submit", m.user, j[0], "00" * 4, j[7], "00" * 4, "00002000")[
                "error"
            ][0]
            == 20
        )
        assert (
            m.call("submit", m.user, j[0], "00" * 4, j[7], "00" * 4)["error"][0] == 23
        )
        assert m.call("authorize", legacy(2))["result"]
        m.read()
        assert m.read()["params"][3] != j[3]
        assert (
            m.call("submit", legacy(2), j[0], "00" * 4, j[7], "00" * 4)["error"][0]
            == 21
        )
    finally:
        m.close()
