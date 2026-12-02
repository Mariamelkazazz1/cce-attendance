"""Shared Flask helpers: error responses, auth decorators, request hooks. No app instance lives here."""
import json
import os
import re
from datetime import datetime
from functools import wraps

from flask import g, jsonify, request

from . import core, db, security

COOKIE = "cce_session"
DEVICE_COOKIE = "cce_device"
POLICY_VERSION = "2026-11"
HTTPS = os.environ.get("CCE_HTTPS", "0") == "1"

ROUTES = []  # (rule, methods, roles, perm, doc) collected for docs/API.md


def err(code, message, http=400, **extra):
    return jsonify({"error": {"code": code, "message": message, **extra}}), http


def client_ip():
    """X-Forwarded-For is trusted only when explicitly running behind a reverse proxy that overwrites it."""
    if os.environ.get("CCE_TRUST_PROXY") == "1":
        return request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[-1].strip()
    return request.remote_addr or ""


def body():
    return request.get_json(silent=True) or {}


def need(d, *keys):
    miss = [k for k in keys if d.get(k) in (None, "")]
    if miss:
        raise ValueError(f"Missing: {', '.join(miss)}")


def parse_date(s, default=None):
    if not s:
        return default
    return datetime.strptime(s, "%Y-%m-%d").date()


def clean_text(v, maxlen=120):
    v = (v or "").strip() if isinstance(v, str) or v is None else str(v).strip()
    if len(v) > maxlen:
        raise ValueError("Text too long")
    return v


def jdump(x):
    return json.dumps(x, default=str)


# ---------------------------------------------------------------- hooks
def load_session():
    g.user = g.sess = g.device = None
    if not request.path.startswith("/api/"):
        return None
    s = security.read_session(request.cookies.get(COOKIE))
    if s:
        u = db.q1("SELECT * FROM users WHERE id=? AND active=1", (s["user_id"],))
        if u:
            g.user, g.sess = u, s
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if request.path.startswith("/api/station/"):
            if request.headers.get("X-Station") != "1":
                return err("CSRF", "Invalid request.", 403)
        elif g.user and request.headers.get("X-CSRF-Token") != g.sess["csrf"]:
            return err("CSRF", "Invalid request token. Reload the page.", 403)
        if request.path not in ("/api/face/analyze", "/api/station/analyze"):
            if not security.limiter.allow(f"api:{client_ip()}", 600, 60):
                core.security_event("RATE_LIMIT", g.user["id"] if g.user else None, {"path": request.path}, client_ip())
                return err("RATE_LIMIT", "Too many requests. Slow down.", 429)
    return None


def secure_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                                               "script-src 'self'; connect-src 'self'; media-src 'self' blob: data:; frame-ancestors 'none'")
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    if HTTPS:
        resp.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    return resp


# ---------------------------------------------------------------- decorators
def _register(fn, roles, perm, kind="user"):
    fn._meta = {"roles": roles, "perm": perm, "kind": kind}


def login_required(*roles, perm=None):
    """Require a signed-in user. `roles` restricts the portal; `perm` additionally requires a manager permission (admins pass)."""
    def deco(fn):
        @wraps(fn)
        def w(*a, **k):
            if not g.user:
                return err("AUTH", "Please sign in.", 401)
            if roles and g.user["role"] not in roles:
                core.security_event("FORBIDDEN", g.user["id"], {"path": request.path, "role": g.user["role"]}, client_ip())
                return err("FORBIDDEN", "You do not have permission for this action.", 403)
            if perm and not core.has_perm(g.user, perm):
                core.security_event("FORBIDDEN", g.user["id"], {"path": request.path, "missing_permission": perm}, client_ip())
                return err("FORBIDDEN", "You do not have permission for this action.", 403)
            if g.user["must_change_password"] and request.path not in ("/api/change-password", "/api/me", "/api/logout"):
                return err("PASSWORD_CHANGE_REQUIRED", "You must set a new password first.", 403)
            return fn(*a, **k)
        _register(w, roles, perm)
        return w
    return deco


def public(fn):
    _register(fn, (), None, "public")
    return fn


def device_required(fn):
    """Attendance station endpoints: valid device credential + company network rule. Never a user session."""
    @wraps(fn)
    def w(*a, **k):
        from . import ops
        cred = request.cookies.get(DEVICE_COOKIE, "")
        code, _, secret = cred.partition(":")
        d = security.device_from_credentials(code, secret)
        ip = client_ip()
        if d is None:
            core.security_event("DEVICE_REJECTED", None, {"path": request.path, "reason": "unknown, revoked or inactive device", "code": code[:24]}, ip)
            return err("DEVICE_UNAUTHORIZED", "This computer is not an authorised attendance station.", 401)
        if ops.is_mobile_ua(request.headers.get("User-Agent")):
            core.security_event("DEVICE_REJECTED", None, {"path": request.path, "reason": "MOBILE_BLOCKED"}, ip, d["id"])
            return err("MOBILE_BLOCKED", "Attendance can only be recorded on a company computer, not a phone or tablet.", 403)
        ok, why = ops.network_allows(ip)
        if not ok:
            core.security_event("DEVICE_REJECTED", None, {"path": request.path, "reason": why, "ip": ip}, ip, d["id"])
            return err(why, "This station is not on an approved company network.", 403)
        g.device = d
        db.x("UPDATE devices SET last_seen_at=?, last_ip=? WHERE id=?", (core.iso(core.utcnow()), ip, d["id"]))
        return fn(*a, **k)
    _register(w, (), None, "device")
    return w


def current_scope_check(emp_id):
    """404 (not 403) for employees outside the caller's scope, so existence is not revealed."""
    return core.in_scope(g.user, emp_id)


# ---------------------------------------------------------------- public view of a user
def user_public(u):
    from . import faceflow
    d = db.q1("SELECT name FROM departments WHERE id=?", (u["department_id"],)) if u["department_id"] else None
    mgr = db.q1("SELECT full_name FROM users WHERE id=?", (u["manager_id"],)) if u["manager_id"] else None
    out = {"id": u["id"], "employee_code": u["employee_code"], "username": u["username"], "full_name": u["full_name"], "email": u["email"], "phone": u["phone"],
           "role": u["role"], "department_id": u["department_id"], "department": d["name"] if d else None, "job_title": u["job_title"],
           "manager_id": u["manager_id"], "manager_name": mgr["full_name"] if mgr else None, "active": bool(u["active"]),
           "must_change_password": bool(u["must_change_password"]),
           "has_photo": bool(db.q1("SELECT 1 FROM user_photos WHERE user_id=?", (u["id"],)))}
    if u["role"] == "employee":
        out["shifts"] = [{"id": s["id"], "name": s["name"], "start": s["start_time"], "end": s["end_time"]} for s in core.effective_shifts(u)]
        out["shift_ids"] = core.shift_ids_for(u["id"])
        out["face_enrolled"] = faceflow.has_template(u["id"])
        out["consent"] = faceflow.has_consent(u["id"])
    if u["role"] == "manager":
        out["permissions"] = json.loads(u["permissions"] or "[]")
        out["scope_all"] = bool(u["scope_all"])
        out["department_ids"] = [r["department_id"] for r in db.q("SELECT department_id FROM manager_departments WHERE manager_id=?", (u["id"],))]
    return out
