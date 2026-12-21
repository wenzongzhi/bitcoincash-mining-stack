"""Process crash regression using disposable loopback-only endpoints."""

import os
import subprocess
import sys
from pathlib import Path

import httpx
from conftest import port, wait
from harness import Miner, legacy

from bch_mining_stack.cli import Paths
from bch_mining_stack.db import db, migrate


def test_processes(tmp_path, cfg):
    path = Paths(tmp_path, True)
    a, c, p = port(), port(), port()
    path.bootstrap.write_text(
        path.bootstrap.read_text().replace("8001", str(a)).replace("17333", str(c))
    )
    file = tmp_path / "web/web.db"
    migrate(file)
    with db(file, True) as d:
        d.execute("UPDATE web_config SET public_host='127.0.0.1',public_port=?", (p,))
    processes = []

    def launch(cmd):
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(
            str(Path(part).resolve()) for part in ("src", ".work/core")
        )
        proc = subprocess.Popen(
            [sys.executable, "-m", "bch_mining_stack", "--dev-dir", str(tmp_path), cmd],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        processes.append(proc)
        return proc

    def kill(proc):
        proc.kill()
        proc.wait(8)

    def wait_state(client, path, state):
        def check():
            try:
                return client.get(path).json()["state"] == state
            except (httpx.HTTPError, KeyError):
                return False

        wait(check, 20)

    try:
        with (
            httpx.Client(
                base_url=f"http://127.0.0.1:{c}/internal/v1/",
                trust_env=False,
                headers={"Authorization": "Bearer " + path.key.decode()},
            ) as core,
            httpx.Client(
                base_url=f"http://127.0.0.1:{p}/api/v1/", trust_env=False
            ) as web,
        ):
            engine = launch("core")
            dashboard = launch("web")
            wait_state(core, "health", "UNCONFIGURED")
            wait_state(web, "pool", "UNCONFIGURED")
            r = core.post(
                "config/apply",
                json=dict(
                    request_id="first", expected_revision=0, candidate_config=cfg
                ),
            )
            assert r.status_code == 202
            wait_state(core, "health", "RUNNING")
            miner = Miner(cfg["stratum"]["port"])
            try:
                miner.login(legacy())
                kill(dashboard)
                assert miner.call("ping")["result"]
                launch("web")
                wait_state(web, "pool", "RUNNING")
                kill(engine)
                wait_state(web, "pool", "OFFLINE")
                engine = launch("core")
                wait_state(core, "health", "RUNNING")
                assert core.get("health").json()["connections"] == 0
                core.post(
                    "engine/stop", json=dict(request_id="stop", expected_revision=1)
                ).raise_for_status()
                wait_state(core, "health", "STOPPED")
                kill(engine)
                launch("core")
                wait_state(core, "health", "STOPPED")
                assert core.get("health").json()["desired_running"] is False
            finally:
                miner.close()
    finally:
        for proc in processes:
            if proc.poll() is None:
                kill(proc)
