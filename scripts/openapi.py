"""Generate offline developer schemas. No production OpenAPI listener."""

import asyncio
import json
import tempfile
from pathlib import Path

from bch_mining_stack.api import control
from bch_mining_stack.cli import Paths
from bch_mining_stack.manager import Manager
from bch_mining_stack.web import Web

with tempfile.TemporaryDirectory() as tmp:
    p = Paths(Path(tmp), True)
    m = Manager(p.root / "core", p.key, p.snapshot)
    try:
        w = Web(p)
        output = Path("build/openapi")
        output.mkdir(parents=True, exist_ok=True)
        for name, app in {
            "control": control(m),
            "public": w.public,
            "admin": w.admin,
        }.items():
            (output / (name + ".json")).write_text(
                json.dumps(app.openapi(), indent=2), "utf8"
            )
        asyncio.run(w.client.aclose())
    finally:
        m.close()
