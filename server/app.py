"""C.C.E Flask application: wiring, static files, authentication, sessions and password recovery."""
import os
import re
from datetime import timedelta

from flask import Blueprint, Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from . import core, db, faceflow, ops, security
from .core import audit, iso, security_event, utcnow
from .web import (COOKIE, HTTPS, POLICY_VERSION, body, client_ip, err, login_required, need, public, user_public, load_session, secure_headers)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STATIC = os.path.join(ROOT, "static")

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.before_request(load_session)
app.after_request(secure_headers)
auth = Blueprint("auth", __name__)

PORTALS = ("employee", "manager", "admin")


# ================================================================= errors
@app.errorhandler(ValueError)
def _val(e):
    return err("INVALID", str(e), 400)


@app.errorhandler(faceflow.FaceError)
def _face(e):
    return err(e.code, e.message, e.http)


@app.errorhandler(413)
def _big(e):
    return err("TOO_LARGE", "Upload too large", 413)


@app.errorhandler(Exception)
def _any(e):
    if isinstance(e, HTTPException):
        return err(e.name.upper().replace(" ", "_"), e.description, e.code)
    app.logger.exception("unhandled")
    return err("SERVER", "Unexpected server error", 500)


# ================================================================= static
@app.get("/")
@app.get("/station")
@app.get("/station/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/<path:p>")
def static_files(p):
    if p.startswith("api/"):
        return err("NOT_FOUND", "Not found", 404)
    return send_from_directory(STATIC, p)


@auth.get("/api/health")
@public
def health():
    """Public readiness probe used by the splash screen: server, database, face engine (boolean only)."""
    db.q1("SELECT 1")
    ok, _ = faceflow.get_engine().ready()
    return jsonify({"ok": True, "schema_version": db.schema_version(), "face_engine_ready": ok, "company_name": core.setting("company_name"),
                    "server_time": iso(utcnow()), "timezone": core.setting("timezone")})


# ================================================================= authentication
def _find_login(identifier):
    ident = identifier.strip()
    return db.q1("SELECT * FROM users WHERE username=? COLLATE NOCASE OR lower(email)=lower(?) OR upper(employee_code)=upper(?)", (ident, ident, ident))


@auth.post("/api/login")
@public
def login():
    d = body()
    need(d, "identifier", "password", "portal")
    portal = d["portal"]
    if portal not in PORTALS:
        raise ValueError("Unknown portal")
    ident = str(d["identifier"]).strip()
    ip = client_ip()
    if not security.limiter.allow(f"login:{ip}", 30, 300) or not security.limiter.allow(f"login:{ident.lower()}", 10, 300):
        security_event("RATE_LIMIT", None, {"path": "login", "identifier": ident}, ip)
        return err("RATE_LIMIT", "Too many sign-in attempts. Try again in a few minutes.", 429)
    u = _find_login(ident)
    if u and u["locked_until"] and core.parse_iso(u["locked_until"]) > utcnow():
        return err("LOCKED", "Account temporarily locked. Try again later.", 423)
    if not u or not security.verify_password(str(d["password"]), u["password_hash"]):
        if u:
            n = u["failed_logins"] + 1
            lock = iso(utcnow() + timedelta(minutes=15)) if n >= 5 else None
            db.x("UPDATE users SET failed_logins=?, locked_until=? WHERE id=?", (0 if lock else n, lock, u["id"]))
            security_event("LOCKOUT" if lock else "LOGIN_FAILED", u["id"], {"identifier": ident, "portal": portal}, ip)
        else:
            security_event("LOGIN_FAILED", None, {"identifier": ident, "portal": portal}, ip)
        return err("BAD_CREDENTIALS", "Incorrect ID / email or password.", 401)
    # credentials are right: now tell the person precisely why they cannot enter
    if not u["active"]:
        security_event("LOGIN_DISABLED", u["id"], {"portal": portal}, ip)
        return err("ACCOUNT_DISABLED", "This account is disabled. Contact your administrator.", 403)
    if u["role"] != portal:
        security_event("PORTAL_MISMATCH", u["id"], {"role": u["role"], "portal": portal}, ip)
        return err("WRONG_PORTAL", f"This account does not belong to the {portal} portal.", 403, role=u["role"])
    db.x("UPDATE users SET failed_logins=0, locked_until=NULL WHERE id=?", (u["id"],))
    remember = bool(d.get("remember"))
    tok, csrf, life = security.create_session(u["id"], portal, remember, ip, request.headers.get("User-Agent"))
    audit(u["id"], "LOGIN", "user", u["id"], {"portal": portal, "remember": remember}, ip)
    resp = jsonify({"user": user_public(u), "csrf": csrf})
    resp.set_cookie(COOKIE, tok, httponly=True, samesite="Strict", secure=HTTPS, max_age=life if remember else None, path="/")
    return resp


@auth.post("/api/logout")
@public
def logout():
    if g.sess:
        security.revoke_session(g.sess["id"])
        audit(g.user["id"], "LOGOUT", "user", g.user["id"], None, client_ip())
    resp = jsonify({"ok": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp


@auth.get("/api/me")
@public
def me():
    if not g.user:
        return err("AUTH", "Not signed in", 401)
    s = core.all_settings()
    return jsonify({"user": user_public(g.user), "csrf": g.sess["csrf"], "portal": g.sess["portal"],
                    "settings": {"timezone": s["timezone"], "company_name": s["company_name"], "allow_self_enrollment": s["allow_self_enrollment"] == "1"},
                    "permissions": [p for p in core.PERMS if core.has_perm(g.user, p)], "scope_all": core.scope_ids(g.user) is None,
                    "server_time": iso(utcnow()), "policy_version": POLICY_VERSION})


@auth.post("/api/change-password")
@login_required()
def change_password():
    d = body()
    need(d, "current_password", "new_password")
    if not security.verify_password(d["current_password"], g.user["password_hash"]):
        return err("BAD_CREDENTIALS", "Current password is incorrect.", 401)
    probs = security.password_problems(d["new_password"])
    if probs:
        return err("WEAK_PASSWORD", "Password needs: " + ", ".join(probs))
    if d["new_password"] == d["current_password"]:
        return err("WEAK_PASSWORD", "New password must differ from the current one.")
    db.x("UPDATE users SET password_hash=?, must_change_password=0, updated_at=? WHERE id=?", (security.hash_password(d["new_password"]), iso(utcnow()), g.user["id"]))
    security.revoke_user_sessions(g.user["id"], except_id=g.sess["id"])  # every other device is signed out
    audit(g.user["id"], "PASSWORD_CHANGED", "user", g.user["id"], None, client_ip())
    return jsonify({"ok": True})


# ---------------------------------------------------------------- password recovery (one-time, expiring, emailed link)
def reset_link(token):
    base = (core.setting("public_url") or request.host_url).rstrip("/")
    return f"{base}/#/reset?token={token}"


@auth.post("/api/password/forgot")
@public
def password_forgot():
    """Always answers the same way, so it cannot be used to discover which accounts exist."""
    d = body()
    need(d, "identifier")
    ip = client_ip()
    if not security.limiter.allow(f"forgot:{ip}", 8, 900) or not security.limiter.allow(f"forgot:{str(d['identifier']).lower()}", 3, 900):
        return err("RATE_LIMIT", "Too many requests. Try again later.", 429)
    u = _find_login(str(d["identifier"]))
    if u and u["active"]:
        tok = security.create_reset_token(u["id"], None, "EMAIL", ip)
        delivered = False
        if u["email"]:
            try:
                delivered = core.send_email(u["email"], "C.C.E - Reset your password",
                                            f"Hello {u['full_name']},\n\nUse this link to choose a new password (valid for 30 minutes, one use):\n{reset_link(tok)}\n\n"
                                            "If you did not ask for this, ignore this email and tell your administrator.")
            except Exception as e:
                audit(u["id"], "PASSWORD_RESET_EMAIL_FAILED", "user", u["id"], {"error": str(e)[:200]}, ip)
        audit(u["id"], "PASSWORD_RESET_REQUESTED", "user", u["id"], {"delivered": delivered}, ip)
        if not delivered:
            security_event("PASSWORD_RESET_NOT_DELIVERED", u["id"], {"reason": "no email on file or SMTP not configured"}, ip)
    return jsonify({"ok": True})


@auth.get("/api/password/reset-check")
@public
def password_reset_check():
    return jsonify({"valid": security.peek_reset_token(request.args.get("token", ""))})


@auth.post("/api/password/reset")
@public
def password_reset():
    d = body()
    need(d, "token", "new_password")
    if not security.limiter.allow(f"reset:{client_ip()}", 10, 900):
        return err("RATE_LIMIT", "Too many attempts. Try again later.", 429)
    probs = security.password_problems(d["new_password"])
    if probs:
        return err("WEAK_PASSWORD", "Password needs: " + ", ".join(probs))
    uid = security.consume_reset_token(d["token"])
    if uid is None:
        return err("BAD_TOKEN", "This reset link is invalid or has expired. Request a new one.", 400)
    db.x("UPDATE users SET password_hash=?, must_change_password=0, failed_logins=0, locked_until=NULL, updated_at=? WHERE id=?",
         (security.hash_password(d["new_password"]), iso(utcnow()), uid))
    security.revoke_user_sessions(uid)
    audit(uid, "PASSWORD_RESET_COMPLETED", "user", uid, None, client_ip())
    return jsonify({"ok": True})


@auth.post("/api/users/<int:uid>/reset-link")
@login_required("manager", "admin", perm="manage_employees")
def make_reset_link(uid):
    """For staff without a working inbox: generate a one-time link to hand over in person."""
    u = db.q1("SELECT * FROM users WHERE id=?", (uid,))
    if not u or (u["role"] != "employee" and g.user["role"] != "admin") or (u["role"] == "employee" and not core.in_scope(g.user, uid)):
        return err("NOT_FOUND", "Not found", 404)
    tok = security.create_reset_token(uid, g.user["id"], "MANUAL", client_ip(), minutes=60)
    audit(g.user["id"], "PASSWORD_RESET_LINK_CREATED", "user", uid, None, client_ip())
    return jsonify({"link": reset_link(tok), "expires_in_minutes": 60})


@auth.post("/api/users/<int:uid>/reset-password")
@login_required("manager", "admin", perm="manage_employees")
def reset_password(uid):
    u = db.q1("SELECT * FROM users WHERE id=?", (uid,))
    if not u or (u["role"] != "employee" and g.user["role"] != "admin") or (u["role"] == "employee" and not core.in_scope(g.user, uid)):
        return err("NOT_FOUND", "Not found", 404)
    pw = str(body().get("password", ""))
    probs = security.password_problems(pw)
    if probs:
        raise ValueError("Password needs: " + ", ".join(probs))
    db.x("UPDATE users SET password_hash=?, must_change_password=1, failed_logins=0, locked_until=NULL, updated_at=? WHERE id=?", (security.hash_password(pw), iso(utcnow()), uid))
    security.revoke_user_sessions(uid)
    audit(g.user["id"], "PASSWORD_RESET", "user", uid, None, client_ip())
    return jsonify({"ok": True})


# ---------------------------------------------------------------- session management
@auth.get("/api/me/sessions")
@login_required()
def my_sessions():
    rows = db.q("SELECT * FROM sessions WHERE user_id=? AND revoked_at IS NULL AND expires_at>? ORDER BY last_seen_at DESC", (g.user["id"], iso(utcnow())))
    return jsonify({"items": [{"id": r["id"][:10], "current": r["id"] == g.sess["id"], "portal": r["portal"], "remember": bool(r["remember"]), "ip": r["ip"],
                               "user_agent": r["user_agent"], "created_at": r["created_at"], "last_seen_at": r["last_seen_at"]} for r in rows]})


@auth.post("/api/me/sessions/revoke-others")
@login_required()
def revoke_others():
    security.revoke_user_sessions(g.user["id"], except_id=g.sess["id"])
    audit(g.user["id"], "SESSIONS_REVOKED", "user", g.user["id"], None, client_ip())
    return jsonify({"ok": True})


# ================================================================= wiring
def create_app():
    from . import r_people, r_station, r_work
    db.migrate()
    core.ensure_defaults()
    security.biometric_key()  # fail fast when the secret is missing
    if "auth" not in app.blueprints:
        for bp in (auth, r_people.bp, r_work.bp, r_station.bp):
            app.register_blueprint(bp)
    ops.start_jobs()
    return app
