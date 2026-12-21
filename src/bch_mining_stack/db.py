import contextlib
import datetime
import json
import logging
import os
import secrets
import sqlite3
import time

from . import ROOT


def ms():
    return time.time_ns() // 1000000


def stamp(n=None):
    return (
        datetime.datetime.fromtimestamp(
            (ms() if n is None else n) / 1000, datetime.timezone.utc
        )
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def audit(component, action, result):
    logging.info(
        json.dumps(dict(at=stamp(), component=component, action=action, result=result))
    )


@contextlib.contextmanager
def db(path, write=False):
    con = sqlite3.connect(path, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA synchronous=FULL")
        con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield con
        con.commit()
    finally:
        con.close()


def migrate(path):
    con = sqlite3.connect(path)
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY,applied_at INTEGER)"
        )
        version = con.execute(
            "SELECT coalesce(max(version),0) FROM schema_migrations"
        ).fetchone()[0]
        if version > 1:
            raise RuntimeError("NEWER_SCHEMA")
        if version == 0:
            for stmt in (
                (ROOT / "sql" / (path.stem + ".sql")).read_text("utf8").split(";")
            ):
                if stmt.strip():
                    con.execute(stmt)
            con.execute("INSERT INTO schema_migrations VALUES(1,?)", (ms(),))
        con.commit()
    finally:
        con.close()


def atomic(path, data):
    tmp = path.with_name(secrets.token_hex(12) + ".tmp")
    try:
        with tmp.open("x", encoding="utf8") as f:
            json.dump(data, f, allow_nan=False)
            f.flush()
            if os.name != "nt":
                os.fchown(f.fileno(), -1, path.parent.stat().st_gid)
                os.fchmod(f.fileno(), 0o640)
        for i in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if i == 4:
                    raise
                time.sleep(0.02 * (i + 1))
    finally:
        tmp.unlink(missing_ok=True)
