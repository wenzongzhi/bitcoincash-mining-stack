import hmac
import json
import logging
import threading
import time
import uuid
from queue import Empty, Queue

from bch_stratum_core.codec import hash_to_difficulty
from bch_stratum_core.config import NETWORKS
from bch_stratum_core.engine import MiningEngine, listener
from bch_stratum_core.rpc import RpcClient, RpcError
from pydantic import ValidationError

from . import __version__
from .config import Config, Fault
from .db import atomic, audit, db, migrate, ms, stamp
from .stats import Stats


class Manager:
    def __init__(self, root, key, snapshot, reserved=()):
        self.path = root / "core.db"
        self.key, self.snapshot, self.reserved = key, snapshot, reserved
        self.boot = str(uuid.uuid4())
        self.generation = 0
        self.queue = Queue(1)
        self.stop = threading.Event()
        self.fatal = False
        self.engine = None
        self.error = None
        migrate(self.path)
        with db(self.path, True) as d:
            d.execute(
                "UPDATE operations SET state='INTERRUPTED',completed_at=? WHERE state IN ('RUNNING','QUEUED')",
                (ms(),),
            )
            d.execute(
                "UPDATE config_revisions SET status='FAILED',config_json=NULL WHERE status='PENDING'"
            )
            rev, desired, cfg = d.execute(
                "SELECT active_revision,desired_running,config_json FROM engine_state LEFT JOIN config_revisions ON revision=active_revision"
            ).fetchone()
            self.revision = rev or 0
            self.config = Config.model_validate_json(cfg) if cfg else None
            self.desired = bool(desired)
        self.stats = Stats(root / "stats.db", self.boot, key)
        self.state = (
            "UNCONFIGURED"
            if not rev
            else ("WAITING_FOR_NODE" if desired else "STOPPED")
        )
        self.threads = [
            threading.Thread(target=f, daemon=True)
            for f in (self.worker, self.snapshots, self.confirm)
        ]
        for t in self.threads:
            t.start()

    def close(self):
        self.stop.set()
        deadline = time.monotonic() + 30
        for t in self.threads:
            t.join(max(0, deadline - time.monotonic()))
        if any(t.is_alive() for t in self.threads):
            raise TimeoutError("DRAIN_TIMEOUT")
        self.shutdown_engine()
        self.stats.close()
        self.state = "STOPPED" if self.config else "UNCONFIGURED"
        self.write()

    def shutdown_engine(self):
        if self.engine:
            try:
                self.engine.stop()
            except TimeoutError:
                self.fatal = True
                self.state = "ERROR"
                raise
            self.engine = None

    def candidate(self, raw):
        try:
            data = dict(raw)
            if (
                self.config
                and isinstance(data.get("rpc"), dict)
                and "password" not in data["rpc"]
            ):
                data["rpc"] = dict(data["rpc"], password=self.config.rpc.password)
            return Config.model_validate(data)
        except (ValidationError, ValueError, TypeError):
            raise Fault("INVALID_CONFIG")

    def validate(self, c):
        rpc = RpcClient(c.mining())
        try:
            synced = rpc.synced()
            if synced:
                rpc.template()
            elif self.config and self.desired:
                raise Fault("NODE_SYNCING")
        except RpcError as e:
            raise Fault(str(e))
        own = self.engine and (self.engine.config.host, self.engine.config.port) == (
            c.stratum.host,
            c.stratum.port,
        )
        if c.stratum.port in self.reserved:
            raise Fault("PORT_CONFLICT", 409)
        if not own:
            try:
                listener(c.mining()).close()
            except OSError:
                raise Fault("PORT_CONFLICT", 409)
        return dict(
            chain=NETWORKS[c.network].chain, synced=synced, template_ready=synced
        )

    def operation(self, oid=None, req=None):
        with db(self.path) as d:
            r = d.execute(
                "SELECT * FROM operations WHERE operation_id=? OR request_id=?",
                (oid, req),
            ).fetchone()
            if not r:
                raise Fault("OPERATION_NOT_FOUND", 404)
            return dict(
                **{
                    k: r[k]
                    for k in (
                        "operation_id",
                        "request_id",
                        "kind",
                        "state",
                        "from_revision",
                        "active_revision",
                    )
                },
                engine_state=self.status(),
                error={"code": r["error_code"]} if r["error_code"] else None,
            )

    def enqueue(self, kind, body):
        digest = hmac.digest(
            self.key,
            json.dumps(
                [kind, body.model_dump()], sort_keys=True, allow_nan=False
            ).encode(),
            "sha256",
        ).hex()
        with db(self.path, True) as d:
            q = d.execute
            old = q(
                "SELECT operation_id,request_fingerprint FROM operations WHERE request_id=?",
                (body.request_id,),
            ).fetchone()
            if old:
                if not hmac.compare_digest(old[1], digest):
                    raise Fault("REQUEST_ID_REUSE", 409)
                return self.operation(old[0])
            if q(
                "SELECT 1 FROM operations WHERE state IN ('QUEUED','RUNNING')"
            ).fetchone():
                raise Fault("OPERATION_BUSY", 409)
            rev = q("SELECT coalesce(active_revision,0) FROM engine_state").fetchone()[
                0
            ]
            if body.expected_revision != rev:
                raise Fault("REVISION_CONFLICT", 409)
            if not rev and kind != "apply":
                raise Fault("SERVICE_NOT_READY", 503)
            if kind == "restart" and not self.desired:
                raise Fault("ENGINE_STOPPED", 409)
            oid = str(uuid.uuid4())
            config = None
            candidate = None
            if kind == "apply":
                config = self.candidate(body.candidate_config)
                candidate = rev + 1
                q(
                    "INSERT OR REPLACE INTO config_revisions VALUES(?,'PENDING',?,?,NULL)",
                    (candidate, config.model_dump_json(), ms()),
                )
            q(
                "INSERT INTO operations VALUES(?,?,?,'QUEUED',?,?,?,?,NULL,NULL,NULL,?)",
                (oid, body.request_id, kind, rev, candidate, digest, ms(), rev),
            )
        self.queue.put_nowait((oid, kind, config))
        return self.operation(oid)

    def launch(self, c):
        self.generation += 1
        engine = MiningEngine(self.stats.event)
        engine.prepare(c.mining(), self.generation)
        self.engine = engine

    def restore(self):
        if not self.config:
            self.state = "UNCONFIGURED"
        elif not self.desired:
            self.state = "STOPPED"
        else:
            try:
                self.state = "STARTING"
                self.launch(self.config)
                self.engine.activate()
                self.error = None
                self.state = "RUNNING"
            except RpcError as e:
                self.state, self.error = "WAITING_FOR_NODE", str(e)
            except OSError:
                self.state, self.error = "ERROR", "PORT_CONFLICT"

    def worker(self):
        retry = 0.5
        next_attempt = 0.0
        while not self.stop.is_set():
            try:
                item = self.queue.get(timeout=0.5)
            except Empty:
                if (
                    self.state == "WAITING_FOR_NODE"
                    and not self.engine
                    and time.monotonic() >= next_attempt
                ):
                    self.restore()
                    next_attempt = time.monotonic() + retry
                    retry = min(10, 2 * retry) if not self.engine else 0.5
                continue
            retry, next_attempt = 0.5, 0.0
            try:
                self.execute(*item)
            except Exception:
                logging.error("OPERATION_EXECUTOR_FAILED")
                self.fatal = True
                return

    def execute(self, oid, kind, c):
        changed = False
        committed = False
        try:
            with db(self.path, True) as d:
                d.execute(
                    "UPDATE operations SET state='RUNNING',started_at=? WHERE operation_id=?",
                    (ms(), oid),
                )
            synced = self.validate(c)["synced"] if c else True
            desired = self.desired if c else kind != "stop"
            rev = self.revision + int(bool(c))
            if kind != "start" or self.engine is None:
                changed = True
                self.state = "RESTARTING" if desired else "STOPPING"
                self.shutdown_engine()
                if desired and synced:
                    try:
                        self.launch(c or self.config)
                    except RpcError:
                        if c:
                            raise
            with db(self.path, True) as d:
                q = d.execute
                if c:
                    q(
                        "UPDATE config_revisions SET status='SUPERSEDED',config_json=NULL WHERE status='COMMITTED'"
                    )
                    q(
                        "UPDATE config_revisions SET status='COMMITTED',committed_at=? WHERE revision=?",
                        (ms(), rev),
                    )
                q(
                    "UPDATE engine_state SET active_revision=?,desired_running=?,updated_at=?",
                    (rev, desired, ms()),
                )
                q(
                    "UPDATE operations SET state='SUCCEEDED',active_revision=?,completed_at=? WHERE operation_id=?",
                    (rev, ms(), oid),
                )
                q(
                    "INSERT INTO core_audit VALUES(NULL,?,?,?,'SUCCEEDED')",
                    (ms(), kind, oid),
                )
                cutoff = ms() - 90 * 86400000
                q("DELETE FROM core_audit WHERE at<?", (cutoff,))
                q(
                    "DELETE FROM operations WHERE completed_at<? AND from_revision>0",
                    (cutoff,),
                )
            committed = True
            self.revision, self.config, self.desired = rev, c or self.config, desired
            if changed and self.engine:
                self.engine.activate()
            self.state = (
                ("RUNNING" if self.engine else "WAITING_FOR_NODE")
                if desired
                else "STOPPED"
            )
            self.error = None
            audit("core", kind, "SUCCEEDED")
        except Exception as e:
            if committed:
                raise
            code = (
                str(e)
                if isinstance(e, (Fault, RpcError))
                else ("PORT_CONFLICT" if isinstance(e, OSError) else "OPERATION_FAILED")
            )
            state = "FAILED"
            if changed and not self.fatal:
                self.state = "ROLLING_BACK"
                self.shutdown_engine()
                self.restore()
                if self.config and self.state != "ERROR":
                    state = "ROLLED_BACK"
            self.error = code
            with db(self.path, True) as d:
                d.execute(
                    "UPDATE config_revisions SET config_json=NULL,status='FAILED' WHERE status='PENDING'"
                )
                d.execute(
                    "UPDATE operations SET state=?,error_code=?,completed_at=? WHERE operation_id=?",
                    (state, code, ms(), oid),
                )
                d.execute(
                    "INSERT INTO core_audit VALUES(NULL,?,?,?,?)",
                    (ms(), kind, oid, code),
                )
            audit("core", kind, code)

    def status(self):
        if self.state == "RUNNING" and (not self.engine or not self.engine.healthy()):
            return "WAITING_FOR_NODE"
        return self.state

    def network(self):
        return self.config.network if self.config else None

    def health(self):
        engine = self.engine
        return dict(
            version=__version__,
            boot_id=self.boot,
            revision=self.revision,
            desired_running=self.desired,
            state=self.status(),
            generation=self.generation,
            network=self.network(),
            stats_healthy=self.stats.healthy and not self.stats.lost,
            lost_events=self.stats.lost,
            pending=len(self.stats.pending),
            error=(engine.error if engine else None) or self.error,
            last_gbt=stamp(engine.last_gbt * 1000) if engine else None,
            synced=engine.healthy() if engine else None,
            stratum_host=self.config.stratum.host if self.config else None,
            stratum_port=self.config.stratum.port if self.config else None,
            chain=NETWORKS[self.config.network].chain if self.config else None,
            connections=len(self.stats.live),
        )

    def pool(self):
        engine = self.engine
        t = engine.current if engine and self.status() == "RUNNING" else None
        return dict(
            self.stats.summary(self.network()),
            schema_version=1,
            state=self.status(),
            stratum_port=self.config.stratum.port if self.config else None,
            height=t.height - 1 if t else None,
            network_difficulty=hash_to_difficulty(t.target) if t else None,
        )

    def write(self):
        atomic(
            self.snapshot,
            dict(
                schema_version=1,
                boot_id=self.boot,
                generated_at=stamp(),
                active_revision=self.revision,
                state=self.status(),
                desired_running=self.desired,
                pool=self.pool(),
                stats_healthy=self.health()["stats_healthy"],
            ),
        )

    def snapshots(self):
        while not self.stop.is_set():
            try:
                self.write()
            except Exception:
                logging.error("SNAPSHOT_FAILED")
            self.stop.wait(1)

    def confirm(self):
        while not self.stop.wait(15):
            engine = self.engine
            if engine and engine.healthy():
                try:
                    self.stats.recheck(engine.config.network, engine.rpc)
                except Exception:
                    logging.error("CONFIRMATION_FAILED")
