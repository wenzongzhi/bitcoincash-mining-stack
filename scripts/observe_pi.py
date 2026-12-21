"""Read-only Debian Pi acceptance sampler. No credentials, addresses or remote access."""

import argparse
import datetime
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx


def read_service(name):
    pid = int(
        subprocess.check_output(
            ["systemctl", "show", "-p", "MainPID", "--value", "bch-mining-" + name]
        )
    )
    info = Path("/proc") / str(pid)
    stat = (info / "stat").read_text().rsplit(")", 1)[1].split()
    return dict(
        pid=pid,
        rss_bytes=int(stat[21]) * os.sysconf("SC_PAGESIZE"),
        cpu_seconds=(int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK"),
        start_ticks=int(stat[19]),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=float, default=72)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    begin = time.monotonic()
    root = Path("/var/lib/bch-mining-stack")
    with (
        args.out.open("x", encoding="utf8") as file,
        httpx.Client(trust_env=False, timeout=5) as client,
    ):
        while True:
            row = {
                "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "elapsed_s": time.monotonic() - begin,
            }
            try:
                row.update(core=read_service("core"), web=read_service("web"))
                row["rss_bytes"] = row["core"]["rss_bytes"] + row["web"]["rss_bytes"]
                row["db_bytes"] = sum(
                    f.stat().st_size
                    for component in ("core", "web")
                    for f in (root / component).glob("*.db*")
                )
                row["free_bytes"] = shutil.disk_usage(root).free
                row["journal_usage"] = subprocess.check_output(
                    ["journalctl", "--disk-usage"], text=True
                ).strip()
                pool = client.get(f"http://127.0.0.1:{args.port}/api/v1/pool").json()
                for field in (
                    "state",
                    "stale",
                    "accepted_count",
                    "rejected_count",
                    "active_connections",
                    "blocks_found",
                    "height",
                ):
                    row[field] = pool[field]
            except Exception as exc:
                row["error"] = type(exc).__name__
            print(json.dumps(row), file=file, flush=True)
            if row["elapsed_s"] >= args.hours * 3600:
                break
            time.sleep(60)


if __name__ == "__main__":
    main()
