"""Run with PYTHONPATH=src:.work/core:.work/core/test plus Playwright and Chrome."""

import asyncio
import secrets
import tempfile
from pathlib import Path
from types import SimpleNamespace

from conftest import port
from harness import Miner, Node, legacy
from playwright.async_api import async_playwright, expect

from bch_mining_stack.api import control
from bch_mining_stack.auth import issue
from bch_mining_stack.manager import Manager
from bch_mining_stack.server import start, terminate
from bch_mining_stack.web import Web


async def main(root, node):
    for name in ("web", "core"):
        (root / name).mkdir()
    paths = SimpleNamespace(
        admin=port(),
        control=port(),
        root=root,
        key=secrets.token_urlsafe().encode(),
        snapshot=root / "snapshot.json",
    )
    m = Manager(root / "core", paths.key, paths.snapshot)
    ipc = await start(control(m), "127.0.0.1", paths.control)
    w = Web(paths)
    ui = await start(w.admin, "127.0.0.1", paths.admin)
    public, stratum = port(), port()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(channel="chrome", headless=True)
            print("Chrome", browser.version)
            page = await browser.new_page()
            page.set_default_timeout(10000)
            errors = []
            page.on("pageerror", lambda e: errors.append(type(e).__name__))
            await page.goto(f"http://127.0.0.1:{paths.admin}/")
            password = secrets.token_urlsafe(20)
            for group, fields in dict(
                adminFields=dict(
                    setup_code=issue(w.path), password=password, confirm=password
                ),
                rpc=dict(port=node.port, username="fake", password="fixture"),
                stratum=dict(port=stratum, host="127.0.0.1"),
                web=dict(public_port=public, public_host="127.0.0.1"),
            ).items():
                for name, value in fields.items():
                    await page.fill(f"#{group} [name={name}]", str(value))
            await page.click("#test")
            await expect(page.locator("#message")).to_contain_text("Template ready")
            await page.click("#complete")
            await expect(page.locator("#done")).to_be_visible()
            await expect(page.locator("#done p")).to_contain_text("Miner")
            await page.click("#done a[href='/admin/login']")
            await page.fill("#login [name=password]", password)
            await page.click("#login button")
            await expect(page.locator("#info")).to_contain_text("RUNNING")
            miner = Miner(stratum)
            try:
                await asyncio.to_thread(miner.login, legacy() + ".NerdQaxe-01")
                await page.set_viewport_size({"width": 390, "height": 844})
                await page.goto(f"http://127.0.0.1:{public}")
                await page.fill("#address", legacy())
                await page.click("#lookup button")
                await expect(page.locator("tbody")).to_contain_text(
                    "NerdQaxe-01", timeout=10000
                )
                assert await page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                )
                assert not errors, errors
                print("browser setup, login, address, mobile OK")
            finally:
                miner.close()
            await browser.close()
    finally:
        await terminate(ui)
        await terminate(w.pair)
        await w.client.aclose()
        await terminate(ipc)
        m.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, Node() as node:
        asyncio.run(main(Path(tmp), node))
