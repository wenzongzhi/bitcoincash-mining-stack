import argparse
import asyncio
import contextlib
import ctypes
import getpass
import hashlib
import json
import logging
import os
import secrets
import sqlite3
import sys
import tomllib
from pathlib import Path

import httpx

from . import ROOT, __version__, auth
from .config import Fault
from .db import stamp

WIN = os.name == "nt"
DEFAULT = """schema_version = 1
[admin]
host = "127.0.0.1"
port = 8001
[control]
host = "127.0.0.1"
port = 17333
"""


def system_root():
    if not WIN:
        return Path("/var/lib/bch-mining-stack")
    buf = ctypes.create_unicode_buffer(1024)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 35, None, 0, buf) != 0:
        raise PermissionError()
    return Path(buf.value) / "BCH Mining Stack"


def create(path, value):
    if path.exists():
        return
    tmp = path.with_name(secrets.token_hex(16))
    try:
        with tmp.open("x", encoding="utf8") as f:
            f.write(value)
        os.chmod(tmp, 0o600)
        try:
            (os.rename if WIN else os.link)(tmp, path)
        except FileExistsError:
            pass
    finally:
        tmp.unlink(missing_ok=True)


class Paths:
    def __init__(self, dev=None, init=False):
        self.dev = bool(dev)
        self.root = Path(dev).resolve() if dev else system_root()
        shared = self.root / "shared"
        self.bootstrap = (
            shared if WIN or dev else Path("/etc/bch-mining-stack")
        ) / "bootstrap.toml"
        self.secret = shared / "control.key"
        self.snapshot = (
            self.root / "runtime" if WIN or dev else Path("/run/bch-mining-stack")
        ) / "runtime_status.json"
        if init:
            for folder in (
                shared,
                self.root / "core",
                self.root / "web",
                self.bootstrap.parent,
                self.snapshot.parent,
            ):
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            create(self.bootstrap, DEFAULT)
            create(self.secret, secrets.token_urlsafe(32))
        cfg = tomllib.loads(self.bootstrap.read_text("utf8"))
        if cfg["schema_version"] != 1:
            raise ValueError()
        for name in ("admin", "control"):
            c = cfg[name]
            if (
                c["host"] != "127.0.0.1"
                or type(c["port"]) is not int
                or not 1 <= c["port"] <= 65535
            ):
                raise ValueError()
        self.admin = cfg["admin"]["port"]
        self.control = cfg["control"]["port"]
        self.key = self.secret.read_bytes().strip()
        if self.admin == self.control or len(self.key) < 43:
            raise ValueError()


@contextlib.contextmanager
def lock(root, service):
    with (root / service / "service.lock").open("a+b") as f:
        f.seek(0)
        try:
            if WIN:
                import msvcrt

                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Fault("SERVICE_ACTIVE", 4)
        yield


def backup(paths, dest):
    if not dest.is_absolute():
        dest = dest.resolve()
    with lock(paths.root, "core"), lock(paths.root, "web"):
        dest.mkdir(mode=0o700)
        if WIN and not paths.dev:
            import subprocess

            subprocess.run(
                [
                    str(Path(os.environ["SystemRoot"]) / "System32/icacls.exe"),
                    str(dest),
                    "/inheritance:r",
                    "/grant:r",
                    "*S-1-5-32-544:(OI)(CI)F",
                    "*S-1-5-18:(OI)(CI)F",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        pin = (
            ROOT.parent / "core.lock"
            if getattr(sys, "frozen", False)
            else ROOT.parents[1] / "vendor/core.lock"
        )
        manifest = dict(
            product_version=__version__,
            core_commit=pin.read_text().split()[1] if pin.is_file() else None,
            created_at=stamp(),
            files={},
            schemas={},
            network=None,
            revision=0,
        )
        for file in (
            paths.bootstrap,
            paths.secret,
            paths.root / "core/core.db",
            paths.root / "core/stats.db",
            paths.root / "web/web.db",
        ):
            if file.is_symlink():
                raise ValueError()
            out = dest / file.name
            if file.suffix == ".db":
                if not file.exists():
                    raise Fault("MISSING_DB")
                with (
                    contextlib.closing(
                        sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)
                    ) as src,
                    contextlib.closing(sqlite3.connect(out)) as dst,
                ):
                    src.backup(dst)
                    dst.execute("PRAGMA journal_mode=DELETE")
                    if (
                        dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                        or dst.execute("PRAGMA foreign_key_check").fetchone()
                    ):
                        raise Fault("INTEGRITY_FAILED")
                    manifest["schemas"][file.name] = dst.execute(
                        "SELECT max(version) FROM schema_migrations"
                    ).fetchone()[0]
                    if file.name == "core.db":
                        net = dst.execute(
                            "SELECT revision,json_extract(config_json,'$.network') FROM config_revisions WHERE status='COMMITTED'"
                        ).fetchone()
                        if net:
                            manifest.update(revision=net[0], network=net[1])
            else:
                out.write_bytes(file.read_bytes())
            with out.open("rb") as f:
                manifest["files"][file.name] = dict(
                    bytes=out.stat().st_size,
                    sha256=hashlib.file_digest(f, "sha256").hexdigest(),
                )
        (dest / "manifest.json").write_text(json.dumps(manifest, indent=2), "utf8")


def status(paths):
    out = dict(
        version=__version__,
        admin_url=f"http://127.0.0.1:{paths.admin}",
        core="OFFLINE",
        web="OFFLINE",
    )
    with httpx.Client(trust_env=False, timeout=3) as client:
        try:
            r = client.get(out["admin_url"] + "/admin/api/v1/setup/status")
            if r.status_code == 200:
                out["web"] = r.json()["state"]
        except httpx.HTTPError:
            pass
        try:
            base = f"http://127.0.0.1:{paths.control}/internal/v1/"
            headers = {"Authorization": "Bearer " + paths.key.decode()}
            r = client.get(base + "health", headers=headers)
            if r.status_code == 200:
                health = r.json()
                out.update(
                    core=health["state"],
                    revision=health["revision"],
                    stratum_port=client.get(
                        base + "stats/pool", headers=headers
                    ).json()["stratum_port"],
                )
        except httpx.HTTPError:
            pass
    print(json.dumps(out))
    return 4 if "OFFLINE" in out.values() else 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="bch-mining-stack", description="BCH Solo Mining · " + str(system_root())
    )
    parser.add_argument("--version", action="version", version=__version__)
    if not getattr(sys, "frozen", False):
        parser.add_argument("--dev-dir", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("core", "web", "status", "initialize", "self-test"):
        sub.add_parser(name)
    sub.add_parser("admin").add_argument(
        "action", choices=("setup-token", "reset-password")
    )
    sub.add_parser("backup").add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    cmd = args.command
    dev = getattr(args, "dev_dir", None)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        if cmd in ("admin", "backup", "initialize") and not dev:
            if not (
                ctypes.windll.shell32.IsUserAnAdmin() if WIN else os.geteuid() == 0
            ):
                raise PermissionError()
        if cmd == "self-test":
            from .smoke import smoke

            asyncio.run(smoke())
            return 0
        paths = Paths(dev, cmd == "initialize")
        if cmd == "initialize":
            print(
                f"Admin http://127.0.0.1:{paths.admin} · bch-mining-stack admin setup-token"
            )
        elif cmd in ("core", "web"):
            from .server import core_service
            from .web import web_service

            with lock(paths.root, cmd):
                asyncio.run((core_service if cmd == "core" else web_service)(paths))
        elif cmd == "admin":
            if not WIN and not dev:
                import pwd

                account = pwd.getpwnam("bch-mining-web")
                os.setgroups([])
                os.setgid(account.pw_gid)
                os.setuid(account.pw_uid)
            file = paths.root / "web/web.db"
            if not file.exists():
                raise Fault("START_WEB_FIRST")
            if not sys.stdout.isatty():
                raise Fault("INTERACTIVE_TERMINAL_REQUIRED")
            if args.action == "setup-token":
                print(auth.issue(file))
            else:
                if not sys.stdin.isatty():
                    raise Fault("INTERACTIVE_TERMINAL_REQUIRED")
                value = getpass.getpass("New password: ")
                if not secrets.compare_digest(
                    value.encode(), getpass.getpass("Repeat password: ").encode()
                ):
                    raise Fault("MISMATCH")
                auth.reset(file, value)
        elif cmd == "status":
            return status(paths)
        elif cmd == "backup":
            backup(paths, args.out)
        return 0
    except (KeyError, PermissionError, FileNotFoundError, ValueError):
        print("Permission or bootstrap configuration error", file=sys.stderr)
        return 3
    except Fault as e:
        print(e.code, file=sys.stderr)
        return 4 if e.status == 4 else 5
    except OSError:
        print("Service, storage or endpoint unavailable", file=sys.stderr)
        return 4
    except Exception as e:
        print("Operation failed", type(e).__name__, file=sys.stderr)
        return 5
