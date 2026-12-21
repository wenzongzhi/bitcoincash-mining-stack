import hashlib
import hmac
import secrets
import threading

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from .config import Fault
from .db import db, ms, stamp

hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
slots = threading.BoundedSemaphore(1)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password(value, encoded=None):
    if not slots.acquire(timeout=2):
        raise Fault("RATE_LIMITED", 429)
    try:
        if encoded:
            if not hasher.verify(encoded, value):
                raise Fault("INVALID_CREDENTIALS", 401)
        else:
            if not 12 <= len(value) <= 256:
                raise Fault("INVALID_PASSWORD", 400)
            return hasher.hash(value)
    except VerificationError:
        raise Fault("INVALID_CREDENTIALS", 401)
    finally:
        slots.release()


def state(d):
    return d.execute("SELECT * FROM setup_state").fetchone()


def issue(path):
    code = secrets.token_urlsafe(32)
    with db(path, True) as d:
        if state(d)["state"] != "UNINITIALIZED":
            raise Fault("SETUP_LOCKED", 403)
        d.execute("DELETE FROM setup_codes")
        d.execute(
            "INSERT INTO setup_codes VALUES(?,?,NULL)", (digest(code), ms() + 900000)
        )
    return code


def verify(d, code):
    if state(d)["state"] != "UNINITIALIZED":
        raise Fault("SETUP_LOCKED", 403)
    row = d.execute(
        "SELECT * FROM setup_codes WHERE consumed_at IS NULL AND expires_at>?", (ms(),)
    ).fetchone()
    if not row or not hmac.compare_digest(row["code_hash"], digest(code)):
        raise Fault("INVALID_SETUP_CODE", 401)


def reset(path, value, current=None):
    with db(path, True) as d:
        admin = d.execute("SELECT * FROM admin_identity").fetchone()
        if not admin:
            raise Fault("SETUP_REQUIRED")
        if current is not None:
            password(current, admin["password_hash"])
        d.execute(
            "UPDATE admin_identity SET password_hash=?,credential_epoch=credential_epoch+1,updated_at=?",
            (password(value), ms()),
        )
        d.execute("DELETE FROM admin_sessions")
        d.execute(
            "INSERT INTO web_audit VALUES(NULL,?,'password','SUCCEEDED')", (ms(),)
        )


def login(path, name, value):
    with db(path, True) as d:
        admin = d.execute("SELECT * FROM admin_identity").fetchone()
        if not admin:
            raise Fault("INVALID_CREDENTIALS", 401)
        password(value, admin["password_hash"])
        if name != admin["username"]:
            raise Fault("INVALID_CREDENTIALS", 401)
        token = secrets.token_urlsafe(32)
        scope = "FULL" if state(d)["state"] == "READY" else "SETUP_RESUME"
        now = ms()
        d.execute(
            "DELETE FROM admin_sessions WHERE expires_at<=? OR last_seen_at<?",
            (now, now - 1800000),
        )
        d.execute(
            "INSERT INTO admin_sessions VALUES(?,?,?,?,?,?,?)",
            (
                digest(token),
                admin["credential_epoch"],
                now,
                now + 43200000,
                now,
                secrets.token_urlsafe(32),
                scope,
            ),
        )
        d.execute("INSERT INTO web_audit VALUES(NULL,?,'login','SUCCEEDED')", (now,))
        return token, scope


def session(path, request, scope="FULL"):
    key = digest(request.cookies.get("bms", ""))
    with db(path, True) as d:
        r = d.execute(
            """SELECT s.*,a.username FROM admin_sessions s JOIN admin_identity a USING(credential_epoch)
          WHERE session_hash=? AND expires_at>? AND last_seen_at>?""",
            (key, ms(), ms() - 1800000),
        ).fetchone()
        if not r:
            raise Fault("AUTH_REQUIRED", 401)
        if scope and scope != r["session_scope"]:
            raise Fault("FORBIDDEN", 403)
        if request.method == "POST" and not hmac.compare_digest(
            request.headers.get("x-csrf-token", "").encode(), r["csrf"].encode()
        ):
            raise Fault("CSRF_FAILED", 403)
        d.execute(
            "UPDATE admin_sessions SET last_seen_at=? WHERE session_hash=?", (ms(), key)
        )
        return dict(
            username=r["username"],
            scope=r["session_scope"],
            csrf_token=r["csrf"],
            expires_at=stamp(r["expires_at"]),
        )
