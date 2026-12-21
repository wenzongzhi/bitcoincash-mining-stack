"""Isolated frozen resources, SQLite, Argon2 and loopback integration smoke."""

import json
import secrets
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from bch_stratum_core.config import MiningConfig
from bch_stratum_core.rpc import RpcClient

from . import ROOT, auth
from .api import control
from .cli import Paths
from .manager import Manager
from .server import start, terminate
from .web import Web


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        result = {
            "getblockchaininfo": {"chain": "regtest", "initialblockdownload": False},
            "getbestblockhash": "00" * 32,
            "getblocktemplate": dict(
                height=500,
                previousblockhash="00" * 32,
                transactions=[],
                curtime=1700000000,
                bits="207fffff",
                version=0x20000000,
                coinbasevalue=1,
            ),
        }[msg["method"]]
        self.send_response(200)
        self.end_headers()
        self.wfile.write(
            json.dumps(dict(id=msg["id"], result=result, error=None)).encode()
        )


async def smoke():
    with tempfile.TemporaryDirectory() as tmp:
        p = Paths(Path(tmp), True)
        m = Manager(p.root / "core", p.key, p.snapshot)
        try:
            w = Web(p)
            auth.password("temporary test", auth.password("temporary test"))
            for app in (w.public, w.admin, control(m)):
                if not app.openapi().get("paths"):
                    raise RuntimeError()
                pair = await start(app, "127.0.0.1", 0)
                await terminate(pair)
            await w.client.aclose()
            for name in (
                "public.html",
                "public.js",
                "admin.html",
                "admin.js",
                "style.css",
            ):
                if not (ROOT / "static" / name).is_file():
                    raise FileNotFoundError()
            with ThreadingHTTPServer(("127.0.0.1", 0), Mock) as server:
                t = threading.Thread(target=server.serve_forever, daemon=True)
                t.start()
                try:
                    client = RpcClient(
                        MiningConfig(
                            "smoke",
                            secrets.token_hex(10),
                            "regtest",
                            rpc_port=server.server_port,
                        )
                    )
                    if not client.synced() or client.template().height != 500:
                        raise RuntimeError()
                finally:
                    server.shutdown()
                    t.join()
        finally:
            m.close()
        print("Frozen resources and loopback smoke OK")
