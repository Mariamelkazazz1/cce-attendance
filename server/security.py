"""Passwords, revocable sessions, one-time tokens, device credentials, biometric template encryption, rate limiting."""
import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import numpy as np
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import db

ENV = os.environ.get("CCE_ENV", "production")


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- secrets
def biometric_key():
    raw = os.environ.get("CCE_BIOMETRIC_KEY")
    if not raw:
        if ENV == "test":
            raw = base64.b64encode(b"\x01" * 32).decode()
        else:
            raise RuntimeError("Missing required secret CCE_BIOMETRIC_KEY. Generate with: python manage.py gen-secrets")
    key = base64.b64decode(raw)
    if len(key) != 32:
        raise RuntimeError("CCE_BIOMETRIC_KEY must be 32 random bytes, base64 encoded")
    return key


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


# ---------------------------------------------------------------- passwords (scrypt)
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2 ** 15, 8, 1
    dk = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, dk = stored.split("$")
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                              maxmem=64 * 1024 * 1024, dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except Exception:
        return False


def password_problems(pw: str):
    out = []
    if len(pw) < 10:
        out.append("at least 10 characters")
    if pw.lower() == pw or pw.upper() == pw:
        out.append("upper and lower case letters")
    if not any(ch.isdigit() for ch in pw):
        out.append("a digit")
    return out


# ---------------------------------------------------------------- sessions (opaque token, stored hashed, revocable)
def _idle_minutes():
    r = db.q1("SELECT value FROM settings WHERE key='session_idle_minutes'")
    try:
        return float(r["value"]) if r else 60.0
    except ValueError:
        return 60.0


def create_session(user_id, portal, remember, ip, ua):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    now = _now()
    life = timedelta(days=30) if remember else timedelta(hours=12)
    db.x("INSERT INTO sessions(id,user_id,portal,remember,csrf,created_at,last_seen_at,expires_at,ip,user_agent) VALUES(?,?,?,?,?,?,?,?,?,?)",
         (sha256(token), user_id, portal, 1 if remember else 0, csrf, _iso(now), _iso(now), _iso(now + life), ip, (ua or "")[:200]))
    return token, csrf, int(life.total_seconds())


def read_session(token):
    """Return the live session row or None. Enforces expiry, revocation and idle timeout; slides last_seen."""
    if not token:
        return None
    s = db.q1("SELECT * FROM sessions WHERE id=?", (sha256(token),))
    if not s or s["revoked_at"]:
        return None
    now = _now()
    if now > _parse(s["expires_at"]):
        return None
    idle = timedelta(days=30) if s["remember"] else timedelta(minutes=_idle_minutes())
    if now - _parse(s["last_seen_at"]) > idle:
        db.x("UPDATE sessions SET revoked_at=? WHERE id=?", (_iso(now), s["id"]))
        return None
    if (now - _parse(s["last_seen_at"])).total_seconds() > 30:
        db.x("UPDATE sessions SET last_seen_at=? WHERE id=?", (_iso(now), s["id"]))
    return s


def revoke_session(session_id):
    db.x("UPDATE sessions SET revoked_at=? WHERE id=? AND revoked_at IS NULL", (_iso(_now()), session_id))


def revoke_user_sessions(user_id, except_id=None):
    db.x("UPDATE sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL AND id<>?", (_iso(_now()), user_id, except_id or ""))


# ---------------------------------------------------------------- one-time password reset tokens
def create_reset_token(user_id, created_by=None, channel="EMAIL", ip=None, minutes=30):
    token = secrets.token_urlsafe(32)
    now = _now()
    db.x("UPDATE password_resets SET used_at=? WHERE user_id=? AND used_at IS NULL", (_iso(now), user_id))  # older links die
    db.x("INSERT INTO password_resets(user_id,token_hash,expires_at,created_by,channel,created_at,ip) VALUES(?,?,?,?,?,?,?)",
         (user_id, sha256(token), _iso(now + timedelta(minutes=minutes)), created_by, channel, _iso(now), ip))
    return token


def consume_reset_token(token):
    """Returns user_id for a valid unused token and marks it used (atomic), else None."""
    h = sha256(token or "")
    c = db.conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        r = c.execute("SELECT * FROM password_resets WHERE token_hash=?", (h,)).fetchone()
        ok = r and not r["used_at"] and _now() <= _parse(r["expires_at"])
        if ok:
            c.execute("UPDATE password_resets SET used_at=? WHERE id=?", (_iso(_now()), r["id"]))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return r["user_id"] if ok else None


def peek_reset_token(token):
    r = db.q1("SELECT * FROM password_resets WHERE token_hash=?", (sha256(token or ""),))
    return bool(r and not r["used_at"] and _now() <= _parse(r["expires_at"]))


# ---------------------------------------------------------------- attendance device credentials
def new_device_secret():
    return secrets.token_urlsafe(32)


def device_from_credentials(code, secret):
    d = db.q1("SELECT * FROM devices WHERE device_code=?", (code or "",))
    # always hash, so timing does not reveal whether the code exists
    h = sha256(secret or "")
    if d and hmac.compare_digest(h, d["secret_hash"]) and d["active"] and not d["revoked_at"]:
        return d
    return None


# ---------------------------------------------------------------- biometric template encryption
def encrypt_template(vec: np.ndarray, user_id: int):
    """AES-256-GCM; user id bound as associated data so a template cannot be swapped between users."""
    nonce = secrets.token_bytes(12)
    ct = AESGCM(biometric_key()).encrypt(nonce, vec.astype("<f4").tobytes(), f"cce-user:{user_id}".encode())
    return nonce, ct


def decrypt_template(nonce: bytes, ct: bytes, user_id: int) -> np.ndarray:
    raw = AESGCM(biometric_key()).decrypt(nonce, ct, f"cce-user:{user_id}".encode())
    return np.frombuffer(raw, dtype="<f4").copy()


# ---------------------------------------------------------------- rate limiting (in-process sliding window)
class RateLimiter:
    def __init__(self):
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str, limit: int, window: int) -> bool:
        now = time.time()
        with self.lock:
            d = self.hits[key]
            while d and d[0] <= now - window:
                d.popleft()
            if len(d) >= limit:
                return False
            d.append(now)
            return True


limiter = RateLimiter()
