import collections
import hmac
import json
import logging
import sqlite3
import threading
import time
import uuid

from bch_stratum_core.codec import hash_to_difficulty, payout

from .config import Fault
from .db import db, migrate, ms, stamp


def rates(samples, age):
    return {
        **{
            f"hashrate_{key}_hps": sum(
                work for at, work in samples if age[0] - at < window
            )
            * 2**32
            / window
            for key, window in (("5m", 300), ("1h", 3600))
        },
        "warming_up": age[1] < 3600,
    }


class Stats:
    def __init__(self, path, boot, key):
        self.path, self.boot, self.key = path, boot, key
        migrate(path)
        with db(path, True) as d:
            d.execute(
                "UPDATE sessions SET disconnected_at=?, reason='restart' WHERE disconnected_at IS NULL",
                (ms(),),
            )
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.live = {}
        self.pending = []
        self.healthy = True
        self.lost = 0
        self.writer = threading.Thread(target=self.run, daemon=True)
        self.writer.start()

    def event(self, kind, *, network, generation, session, **data):
        now = int(time.monotonic())
        with self.lock:
            if kind == "connect":
                self.live[session] = dict(
                    **data,
                    network=network,
                    started=now,
                    samples=collections.deque(maxlen=3601),
                    accepted=0,
                    rejected=0,
                )
            elif kind == "disconnect":
                self.live.pop(session, None)
            elif kind in ("accept", "reject") and session in self.live:
                row = self.live[session]
                if kind == "accept":
                    row["accepted"] += 1
                    samples = row["samples"]
                    if samples and samples[-1][0] == now:
                        samples[-1][1] += data["assigned"]
                    else:
                        samples.append([now, data["assigned"]])
                else:
                    row["rejected"] += 1
            if len(self.pending) >= (
                65536 if kind in ("block", "connect", "disconnect", "chain") else 60000
            ):
                self.lost += 1
                if self.lost == 1:
                    logging.error("STATS_QUEUE_FULL")
                return
            self.pending.append((kind, network, session, data, ms()))
            if kind == "block" or len(self.pending) >= 2048:
                self.wake.set()

    def run(self):
        batch = []
        while True:
            self.wake.wait(1)
            self.wake.clear()
            if not batch:
                with self.lock:
                    batch, self.pending = self.pending, []
                ident = uuid.uuid4().hex
            try:
                with db(self.path, True) as d:
                    if not d.execute(
                        "SELECT 1 FROM stats_meta WHERE batch=?", (ident,)
                    ).fetchone():
                        for args in batch:
                            self.persist(d, *args)
                        d.execute(
                            "INSERT OR REPLACE INTO stats_meta VALUES(1,?,?,1,?)",
                            (self.boot, ms(), ident),
                        )
                        cutoff = ms() - 30 * 86400000
                        d.execute(
                            "DELETE FROM worker_minutes WHERE rowid IN (SELECT rowid FROM worker_minutes WHERE bucket_start<? LIMIT 500)",
                            (cutoff,),
                        )
                        d.execute(
                            "DELETE FROM sessions WHERE session_id IN (SELECT session_id FROM sessions WHERE disconnected_at<? LIMIT 500)",
                            (cutoff,),
                        )
                self.healthy = True
                batch = []
            except sqlite3.Error:
                self.healthy = False
                logging.error("STATS_WRITE_FAILED")
                if self.stop.wait(0.5):
                    return
            if self.stop.is_set():
                with self.lock:
                    if not self.pending:
                        return
                self.wake.set()

    def close(self):
        self.stop.set()
        self.wake.set()
        self.writer.join(8)
        if self.writer.is_alive() or not self.healthy:
            raise RuntimeError("STATS_DRAIN_FAILED")

    def persist(self, d, k, net, s, e, at):
        q = d.execute
        if k == "connect":
            a = q(
                """INSERT INTO accounts(network,canonical_address,payout_script_hex,first_seen_at,last_seen_at)
              VALUES(?,?,?,?,?) ON CONFLICT(network,canonical_address) DO UPDATE SET last_seen_at=excluded.last_seen_at RETURNING id""",
                (net, e["address"], e["script"], at, at),
            ).fetchone()[0]
            w = q(
                """INSERT INTO workers(account_id,name,first_seen_at,last_seen_at) VALUES(?,?,?,?)
              ON CONFLICT(account_id,name) DO UPDATE SET last_seen_at=excluded.last_seen_at RETURNING id""",
                (a, e["name"], at, at),
            ).fetchone()[0]
            q("INSERT OR IGNORE INTO worker_totals(worker_id) VALUES(?)", (w,))
            q("INSERT OR IGNORE INTO pool_totals(network) VALUES(?)", (net,))
            q("INSERT INTO sessions VALUES(?,?,?,?,NULL,NULL)", (s, w, self.boot, at))
            return
        if k == "chain":
            q(
                """UPDATE block_candidates SET chain_state=?,confirm_count=?,last_checked_at=?,
                submit_state=CASE WHEN ?>0 THEN 'ACCEPTED' ELSE submit_state END WHERE network=? AND block_hash=?""",
                (e["chain"], e["count"], at, e["count"], net, e["hash"]),
            )
            return
        session = q(
            "SELECT worker_id FROM sessions WHERE session_id=?", (s,)
        ).fetchone()
        if not session:
            self.lost += 1
            logging.error("MISSING_SESSION")
            return
        w = session[0]
        q("UPDATE workers SET last_seen_at=? WHERE id=?", (at, w))
        if k == "disconnect":
            q(
                "UPDATE sessions SET disconnected_at=?,reason='closed' WHERE session_id=?",
                (at, s),
            )
        elif k == "block":
            n = e.get("confirmations")
            chain = "UNKNOWN" if n is None else ("ACTIVE" if n > 0 else "ORPHANED")
            q(
                """INSERT INTO block_candidates VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              ON CONFLICT(network,block_hash) DO UPDATE SET submit_state=excluded.submit_state,
              submitted_at=coalesce(block_candidates.submitted_at,excluded.submitted_at),chain_state=excluded.chain_state,
              confirm_count=excluded.confirm_count,last_checked_at=excluded.last_checked_at
              WHERE block_candidates.submit_state!='ACCEPTED'""",
                (
                    net,
                    e["block_hash"],
                    w,
                    s,
                    e["height"],
                    e["job_id"],
                    hash_to_difficulty(int(e["block_hash"], 16)),
                    at,
                    at if e["state"] != "DETECTED" else None,
                    e["state"],
                    chain,
                    n,
                    at,
                    None,
                ),
            )
        else:
            ok = int(k == "accept")
            best = e.get("actual")
            updates = """ SET accepted_count=accepted_count+?,rejected_count=rejected_count+?,
                 best_at=CASE WHEN ?>coalesce(best_difficulty,0) THEN ? ELSE best_at END,
                 best_difficulty=CASE WHEN ?>coalesce(best_difficulty,0) THEN ? ELSE best_difficulty END"""
            args = (ok, 1 - ok, best, at, best, best)
            q("UPDATE pool_totals" + updates + " WHERE network=?", (*args, net))
            q(
                "UPDATE worker_totals"
                + updates
                + ",last_accepted_at=coalesce(?,last_accepted_at),last_rejected_at=coalesce(?,last_rejected_at) WHERE worker_id=?",
                (*args, at if ok else None, None if ok else at, w),
            )
            q(
                """INSERT INTO worker_minutes VALUES(?,?,?,?,?,?) ON CONFLICT(worker_id,bucket_start) DO UPDATE SET
               accepted_work=accepted_work+excluded.accepted_work,accepted_count=accepted_count+excluded.accepted_count,
               rejected_count=rejected_count+excluded.rejected_count,
               best_difficulty=CASE WHEN excluded.best_difficulty>coalesce(best_difficulty,0) THEN excluded.best_difficulty ELSE best_difficulty END""",
                (w, at // 60000 * 60000, e.get("assigned", 0), ok, 1 - ok, best),
            )

    def recheck(self, network, rpc):
        with db(self.path) as d:
            rows = d.execute(
                """SELECT block_hash FROM block_candidates WHERE network=? AND submit_state!='REJECTED'
             ORDER BY last_checked_at LIMIT 8""",
                (network,),
            ).fetchall()
        for row in rows:
            n = rpc.confirmations(row[0])
            if n is None:
                continue
            self.event(
                "chain",
                network=network,
                session=None,
                generation=0,
                hash=row[0],
                count=n,
                chain="ACTIVE" if n > 0 else "ORPHANED",
            )

    def workers(self, net):
        with self.lock:
            return [
                {
                    k: r[k]
                    for k in ("address", "name", "ip", "agent", "accepted", "rejected")
                }
                for r in self.live.values()
                if r["network"] == net
            ]

    def summary(self, net, address=None, limit=25, cursor=None):
        if address is not None:
            if not net:
                raise Fault("SERVICE_NOT_READY", 503)
            try:
                address = payout(address, net)[0]
            except ValueError:
                raise Fault("INVALID_ADDRESS", 400)

        def token(n):
            return (
                str(n)
                + "-"
                + hmac.digest(
                    self.key, f"{net}/{address}/{n}".encode(), "sha256"
                ).hex()[:24]
            )

        offset = 0
        if cursor:
            if (
                not cursor.isascii()
                or not cursor.partition("-")[0].isdigit()
                or len(cursor) > 36
            ):
                raise Fault("INVALID_CURSOR", 400)
            offset = int(cursor.partition("-")[0])
            if not hmac.compare_digest(token(offset), cursor):
                raise Fault("INVALID_CURSOR", 400)
        now = int(time.monotonic())
        with self.lock:
            rows = [
                (r["address"], r["name"], r["started"], list(r["samples"]))
                for r in self.live.values()
                if r["network"] == net and (address is None or r["address"] == address)
            ]

        def live(group):
            return rates(
                [s for *_, samples in group for s in samples],
                (now, min((now - r[2] for r in group), default=3600)),
            )

        out = dict(
            generated_at=stamp(),
            network=net,
            stale=False,
            active_connections=len(rows),
            active_workers=len({r[:2] for r in rows}),
            **live(rows),
        )
        with db(self.path) as d:
            q = d.execute
            where = " WHERE a.network=?" + (
                " AND a.canonical_address=?" if address else ""
            )
            params = (net, address) if address else (net,)
            blocks = q(
                """SELECT count(*),sum(chain_state='ACTIVE'),sum(chain_state='ORPHANED') FROM block_candidates b
                 JOIN workers w ON w.id=b.worker_id JOIN accounts a ON a.id=w.account_id"""
                + where
                + " AND b.submit_state='ACCEPTED'",
                params,
            ).fetchone()
            out.update(
                blocks_found=blocks[0],
                active_chain_blocks=blocks[1] or 0,
                orphaned_blocks=blocks[2] or 0,
            )
            join = (
                " FROM workers w JOIN accounts a ON a.id=w.account_id JOIN worker_totals t ON t.worker_id=w.id"
                + where
            )
            if not address:
                totals = q(
                    "SELECT accepted_count,rejected_count,best_difficulty FROM pool_totals WHERE network=?",
                    params,
                ).fetchone()
            else:
                totals = q(
                    "SELECT sum(accepted_count),sum(rejected_count),max(best_difficulty)"
                    + join,
                    params,
                ).fetchone()
                names = list({r[1] for r in rows})
                items = q(
                    """SELECT w.*,t.*"""
                    + join
                    + """ ORDER BY (w.name IN (SELECT value FROM json_each(?))) DESC,
                     w.last_seen_at DESC,w.id LIMIT ? OFFSET ?""",
                    (*params, json.dumps(names), limit + 1, offset),
                ).fetchall()
                out.update(
                    canonical_address=address,
                    found=totals[0] is not None,
                    workers=[],
                    next_cursor=token(offset + limit) if len(items) > limit else None,
                )
                for item in items[:limit]:
                    group = [r for r in rows if r[1] == item["name"]]
                    last = max(
                        item["last_accepted_at"] or 0, item["last_rejected_at"] or 0
                    )
                    out["workers"].append(
                        dict(
                            name=item["name"],
                            online=bool(group),
                            active_connections=len(group),
                            first_seen_at=stamp(item["first_seen_at"]),
                            last_seen_at=stamp(item["last_seen_at"]),
                            last_share_at=stamp(last) if last else None,
                            accepted_count=item["accepted_count"],
                            rejected_count=item["rejected_count"],
                            best_difficulty=item["best_difficulty"],
                            **live(group),
                        )
                    )
            a, r, b = totals or (0, 0, None)
            return dict(
                out, accepted_count=a or 0, rejected_count=r or 0, best_difficulty=b
            )
