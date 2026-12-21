"""Dedicated ephemeral BCHN only. Cannot attach to an external RPC endpoint."""

import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from bch_stratum_core.codec import payout
from bch_stratum_core.config import MiningConfig
from bch_stratum_core.rpc import RpcClient, RpcError
from conftest import port, run, wait
from harness import Miner, legacy

from bch_mining_stack.manager import Manager


def exercise(root, node_port, proc):
    cookie = root / "regtest/.cookie"

    def ready():
        if proc.poll() is not None:
            raise RuntimeError("BCHN startup failed")
        if not cookie.exists():
            return False
        user, secret = cookie.read_text().strip().split(":", 1)
        try:
            return (
                RpcClient(
                    MiningConfig(user, secret, "regtest", rpc_port=node_port)
                ).call("getblockchaininfo")["chain"]
                == "regtest"
            )
        except RpcError:
            return False

    wait(ready, 30)
    user, secret = cookie.read_text().strip().split(":", 1)
    rpc = RpcClient(
        MiningConfig(user, secret, "regtest", rpc_port=node_port, timeout_s=15)
    )
    print("BCHN", rpc.call("getnetworkinfo")["subversion"])
    wallet = rpc.call("getnewaddress")
    rpc.call("generatetoaddress", [105, wallet])
    assert rpc.synced()
    wait(lambda: rpc.call("getconnectioncount") > 0, 12)
    rpc.template()
    listen = port()
    cfg = dict(
        network="regtest",
        rpc=dict(port=node_port, username=user, password=secret),
        stratum=dict(
            host="127.0.0.1",
            port=listen,
            min_difficulty=1e-12,
            initial_difficulty=1e-12,
        ),
        jobs=dict(tip_poll_s=1, template_refresh_s=5),
    )
    key = secrets.token_bytes(32)

    def manager():
        return Manager(root, key, root / "snapshot.json")

    m = manager()
    try:
        result = run(m, cfg=cfg)
        assert result["state"] == "SUCCEEDED", result
        hashes = []
        for n in (1, 2):
            addr, script = payout(legacy(n, 111), "regtest")
            if n == 2:
                txid = rpc.call("sendtoaddress", [addr, 1.0])
                wait(
                    lambda: len(m.engine.current.transactions) > 0
                    if m.engine.current
                    else False,
                    20,
                )
            miner = Miner(listen)
            try:
                job = miner.login(addr + ".test")
                assert script in job[3]
                for nonce in range(128):
                    assert miner.call(
                        "submit", miner.user, job[0], "00000000", job[7], f"{nonce:08x}"
                    )["result"]
                    if rpc.call("getblockcount") == 105 + n:
                        break
                wait(lambda: rpc.call("getblockcount") == 105 + n)
                h = rpc.call("getbestblockhash")
                block = rpc.call("getblock", [h, 2])
                assert block["confirmations"] > 0 and len(block["tx"]) == n
                assert block["tx"][0]["vout"][0]["scriptPubKey"]["hex"] == script
                if n == 2:
                    assert block["tx"][1]["txid"] == txid
                print("height", block["height"], "tx", n, "hash", h, "payout OK")
                hashes.append(h)
                wait(lambda: m.pool()["blocks_found"] == n)
                wait(lambda: m.engine.current and m.engine.current.tip == h)
            finally:
                miner.close()
        rpc.call("invalidateblock", [hashes[-1]])
        m.stats.recheck("regtest", rpc)
        wait(lambda: m.pool()["orphaned_blocks"] == 1)
        print("invalidateblock OK")
        best = m.pool()["best_difficulty"]
    finally:
        m.close()
    m = manager()
    try:
        assert (
            m.pool()["best_difficulty"] == best
            and m.pool()["blocks_found"] == 2
            and not m.pool()["active_connections"]
        )
        print("restart history OK")
        if "--latency" in sys.argv:
            wait(lambda: m.status() == "RUNNING", 10)
            miner = Miner(listen)
            try:
                miner.login(addr)
                times = []
                for i in range(100):
                    before = time.monotonic()
                    tip = rpc.call("generatetoaddress", [1, wallet])[0]
                    while True:
                        msg = miner.read()
                        if msg["method"] == "mining.notify" and msg["params"][8]:
                            break
                    elapsed = time.monotonic() - before
                    assert msg["params"][1] == "".join(
                        tip[j : j + 8] for j in range(56, -1, -8)
                    )
                    times.append(elapsed)
                print("100 tips seconds", "p95", sorted(times)[94], "max", max(times))
                assert sorted(times)[94] <= 2
            finally:
                miner.close()
    finally:
        m.close()
    rpc.call("stop")
    proc.wait(20)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        node_port = port()
        args = [
            sys.argv[1],
            "-regtest",
            f"-datadir={root}",
            "-server",
            "-listen=0",
            "-connect=0",
            "-dnsseed=0",
            "-rpcbind=127.0.0.1",
            "-rpcallowip=127.0.0.1",
            f"-rpcport={node_port}",
            "-fallbackfee=0.0001",
            "-printtoconsole=0",
        ]
        peer_root = root / "peer"
        peer_root.mkdir()
        p2p = port()
        peer = subprocess.Popen(
            [
                sys.argv[1],
                "-regtest",
                f"-datadir={peer_root}",
                f"-bind=127.0.0.1:{p2p}",
                f"-port={p2p}",
                "-listen=1",
                "-connect=0",
                "-dnsseed=0",
                "-discover=0",
                "-disablewallet",
                f"-rpcport={port()}",
                "-printtoconsole=0",
            ],
            stdout=subprocess.DEVNULL,
        )
        try:
            args[args.index("-connect=0")] = f"-connect=127.0.0.1:{p2p}"
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL)
            try:
                exercise(root, node_port, proc)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(15)
        finally:
            if peer.poll() is None:
                peer.terminate()
                peer.wait(15)
