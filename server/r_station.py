"""Attendance station (authorised company computer) and super-admin operations: devices, networks, recognition monitoring,
backups, retention, settings, audit and security logs."""
import base64
import json
import os
import re
import threading
import time
from datetime import timedelta

from flask import Blueprint, Response, g, jsonify, request

from . import core, db, faceflow, ops, security
from .core import audit, iso, utcnow
from .web import DEVICE_COOKIE, HTTPS, body, client_ip, clean_text, device_required, err, login_required, need, public

bp = Blueprint("station", __name__)
_locks = {}
_locks_guard = threading.Lock()


def _now():
    return iso(utcnow())


def _lock_for(device_id):
    with _locks_guard:
        return _locks.setdefault(device_id, threading.Lock())


# ================================================================= station side
@bp.post("/api/station/activate")
@public
def station_activate():
    """One-time setup on the company computer: the administrator's activation code is exchanged for a device cookie."""
    ip = client_ip()
    if not security.limiter.allow(f"activate:{ip}", 10, 600):
        return err("RATE_LIMIT", "Too many attempts. Try again later.", 429)
    code = str(body().get("activation_code", "")).strip()
    dcode, _, secret = code.partition(":")
    d = security.device_from_credentials(dcode, secret)
    if d is None:
        core.security_event("DEVICE_ACTIVATION_FAILED", None, {"code": dcode[:24]}, ip)
        return err("BAD_ACTIVATION", "This activation code is not valid, or the station was revoked.", 403)
    if ops.is_mobile_ua(request.headers.get("User-Agent")):
        return err("MOBILE_BLOCKED", "Attendance stations run only on company computers, not phones or tablets.", 403)
    ok, why = ops.network_allows(ip)
    if not ok:
        core.security_event("DEVICE_ACTIVATION_FAILED", None, {"code": dcode[:24], "reason": why, "ip": ip}, ip, d["id"])
        return err(why, "This computer is not on an approved company network.", 403)
    audit(None, "DEVICE_ACTIVATED", "device", d["id"], {"ip": ip}, ip)
    resp = jsonify({"ok": True, "name": d["name"]})
    resp.set_cookie(DEVICE_COOKIE, f"{dcode}:{secret}", httponly=True, samesite="Strict", secure=HTTPS, max_age=10 * 365 * 86400, path="/")
    return resp


@bp.post("/api/station/deactivate")
@device_required
def station_deactivate():
    resp = jsonify({"ok": True})
    resp.delete_cookie(DEVICE_COOKIE, path="/")
    return resp


@bp.get("/api/station/config")
@public
def station_config():
    """Tells the page whether this browser is an authorised station (without leaking why not)."""
    cred = request.cookies.get(DEVICE_COOKIE, "")
    code, _, secret = cred.partition(":")
    d = security.device_from_credentials(code, secret)
    if d is None:
        return jsonify({"authorized": False, "reason": "NOT_ACTIVATED"})
    if ops.is_mobile_ua(request.headers.get("User-Agent")):
        return jsonify({"authorized": False, "reason": "MOBILE_BLOCKED"})
    ok, why = ops.network_allows(client_ip())
    if not ok:
        core.security_event("DEVICE_REJECTED", None, {"path": request.path, "reason": why}, client_ip(), d["id"])
        return jsonify({"authorized": False, "reason": why})
    ready, ew = faceflow.get_engine().ready()
    db.x("UPDATE devices SET last_seen_at=?, last_ip=? WHERE id=?", (_now(), client_ip(), d["id"]))
    return jsonify({"authorized": True, "name": d["name"], "location": d["location"], "camera": json.loads(d["camera_config"] or "{}"),
                    "engine_ready": ready, "engine_message": None if ready else ew, "company_name": core.setting("company_name"),
                    "server_time": _now(), "timezone": core.setting("timezone")})


@bp.post("/api/station/heartbeat")
@device_required
def station_heartbeat():
    d = body()
    cams = [{"id": str(c.get("id", ""))[:200], "label": str(c.get("label", ""))[:120]} for c in (d.get("cameras") or [])[:10] if isinstance(c, dict)]
    ok = 1 if d.get("camera_ok") else 0
    prev = g.device["camera_ok"]
    db.x("UPDATE devices SET cameras_json=?, camera_ok=? WHERE id=?", (json.dumps(cams), ok, g.device["id"]))
    if prev and not ok:
        core.security_event("CAMERA_DISCONNECTED", None, {"error": str(d.get("camera_error", ""))[:200]}, client_ip(), g.device["id"])
        core.notify_admins("SUSPICIOUS_FAILURES", {"station": g.device["name"], "issue": "Camera disconnected or unavailable", "time": core.local(utcnow()).strftime("%H:%M")})
    return jsonify({"ok": True, "server_time": _now()})


@bp.post("/api/station/analyze")
@device_required
def station_analyze():
    d = body()
    need(d, "image")
    if not security.limiter.allow(f"sanalyze:{g.device['id']}", 900, 60):
        return err("RATE_LIMIT", "Too many frames.", 429)
    return jsonify(faceflow.analyze_live(d["image"]))


@bp.post("/api/station/challenge")
@device_required
def station_challenge():
    if not security.limiter.allow(f"schallenge:{g.device['id']}", 60, 60):
        return err("RATE_LIMIT", "Too many attempts. Wait a moment.", 429)
    return jsonify(faceflow.new_station_challenge(g.device["id"]))


def _event(device_id, outcome, reason=None, user_id=None, score=None, second=None, started=None):
    db.x("INSERT INTO recognition_events(device_id,outcome,reason,user_id,score,second_score,duration_ms,created_at) VALUES(?,?,?,?,?,?,?,?)",
         (device_id, outcome, reason, user_id, score, second, int((time.time() - started) * 1000) if started else None, _now()))


OUTCOME = {"NOT_RECOGNIZED": "NOT_RECOGNIZED", "SPOOF": "SPOOF", "NO_FACE": "NO_FACE", "LIVENESS_FAILED": "LIVENESS_FAILED", "WRONG_POSE": "LIVENESS_FAILED"}


def _failure_alert(device):
    """Repeated failed scans on one station within ten minutes -> alert administrators (at most one alert per window)."""
    since = iso(utcnow() - timedelta(minutes=10))
    n = db.q1("SELECT COUNT(*) n FROM recognition_events WHERE device_id=? AND outcome IN ('NOT_RECOGNIZED','SPOOF','LIVENESS_FAILED') AND created_at>=?", (device["id"], since))["n"]
    if n >= core.setting_i("failed_alert_after") and not db.q1("SELECT 1 FROM security_events WHERE kind='REPEATED_FAILED_SCANS' AND device_id=? AND created_at>=?", (device["id"], since)):
        core.security_event("REPEATED_FAILED_SCANS", None, {"count": n}, client_ip(), device["id"])
        core.notify_admins("SUSPICIOUS_FAILURES", {"station": device["name"], "failed_attempts": n, "window_minutes": 10, "time": core.local(utcnow()).strftime("%H:%M")})


@bp.post("/api/station/scan")
@device_required
def station_scan():
    """Identify who is in front of the camera (1:N) after the liveness challenge, then record attendance on the server clock."""
    dev = g.device
    d = body()
    need(d, "challenge_id", "frames")
    if not security.limiter.allow(f"sscan:{dev['id']}", 40, 60):
        return err("RATE_LIMIT", "Too many attempts. Wait a moment.", 429)
    lock = _lock_for(dev["id"])
    if not lock.acquire(blocking=False):  # duplicate submission while one is in flight
        return err("BUSY", "A scan is already being processed.", 429)
    started = time.time()
    try:
        try:
            user, score, second = faceflow.identify(dev["id"], d["challenge_id"], d["frames"])
        except faceflow.FaceError as e:
            if e.code not in ("ENGINE_NOT_READY",):
                _event(dev["id"], OUTCOME.get(e.code, "REJECTED"), e.code, started=started)
                if e.code in ("NOT_RECOGNIZED", "SPOOF", "LIVENESS_FAILED"):
                    core.security_event("SCAN_FAILED", None, {"code": e.code}, client_ip(), dev["id"])
                    _failure_alert(dev)
            raise
        try:
            att, kind = core.record_scan(user, score, dev["id"], "FACE")
        except core.ScanRejected as e:
            _event(dev["id"], "REJECTED", e.code, user["id"], score, second, started)
            body_ = {"error": {"code": e.code, "message": e.message}, "employee": {"full_name": user["full_name"], "employee_code": user["employee_code"]}}
            return jsonify(body_), 409
        _event(dev["id"], "SUCCESS", kind, user["id"], score, second, started)
        audit(user["id"], kind, "attendance", att["id"], {"device": dev["name"], "score": round(score, 3)}, client_ip())
        core.notify(kind, user, att)
        if att["status"] == "LATE" and kind == "CHECK_IN":
            core.notify("LATE", user, att)
        core.notify_user(user["id"], "MY_" + kind, core.fmt_body(user, att, kind), user["id"], att["id"])
        ph = db.q1("SELECT mime,data FROM user_photos WHERE user_id=?", (user["id"],))
        t = att["check_out_at"] if kind == "CHECK_OUT" else att["check_in_at"]
        return jsonify({"kind": kind, "status": att["status"], "full_name": user["full_name"], "employee_code": user["employee_code"], "job_title": user["job_title"],
                        "time": core.local(core.parse_iso(t)).strftime("%H:%M"), "late_minutes": att["late_minutes"], "worked_minutes": att["worked_minutes"],
                        "overtime_minutes": att["overtime_minutes"], "early_leave_minutes": att["early_leave_minutes"],
                        "photo": f"data:{ph['mime']};base64,{base64.b64encode(ph['data']).decode()}" if ph else None})
    finally:
        lock.release()


# ================================================================= super-admin: stations
def _dev_json(r):
    return {"id": r["id"], "name": r["name"], "device_code": r["device_code"], "location": r["location"], "active": bool(r["active"]), "revoked_at": r["revoked_at"],
            "last_seen_at": r["last_seen_at"], "last_ip": r["last_ip"], "camera": json.loads(r["camera_config"] or "{}"), "cameras": json.loads(r["cameras_json"] or "[]"),
            "camera_ok": bool(r["camera_ok"]), "created_at": r["created_at"]}


@bp.get("/api/admin/devices")
@login_required("admin")
def devices_list():
    return jsonify({"items": [_dev_json(r) for r in db.q("SELECT * FROM devices ORDER BY id DESC")]})


@bp.post("/api/admin/devices")
@login_required("admin")
def device_create():
    d = body()
    need(d, "name")
    name = clean_text(d["name"], 80)
    code = "ST-" + security.new_device_secret()[:10].upper().replace("-", "X").replace("_", "Y")
    secret = security.new_device_secret()
    cur = db.x("INSERT INTO devices(name,device_code,secret_hash,location,created_by,created_at) VALUES(?,?,?,?,?,?)",
               (name, code, security.sha256(secret), clean_text(d.get("location"), 120) or None, g.user["id"], _now()))
    audit(g.user["id"], "DEVICE_CREATED", "device", cur.lastrowid, {"name": name}, client_ip())
    return jsonify({"id": cur.lastrowid, "activation_code": f"{code}:{secret}", "note": "Shown only once. Enter it on the company computer at /station."}), 201


@bp.put("/api/admin/devices/<int:did>")
@login_required("admin")
def device_update(did):
    r = db.q1("SELECT * FROM devices WHERE id=?", (did,))
    if not r:
        return err("NOT_FOUND", "Not found", 404)
    d = body()
    if "name" in d:
        db.x("UPDATE devices SET name=? WHERE id=?", (clean_text(d["name"], 80), did))
    if "location" in d:
        db.x("UPDATE devices SET location=? WHERE id=?", (clean_text(d["location"], 120) or None, did))
    if "camera" in d:
        c = d["camera"] or {}
        cfg = {"device_id": str(c.get("device_id", ""))[:200], "width": int(c.get("width") or 1280), "height": int(c.get("height") or 720)}
        if not (320 <= cfg["width"] <= 3840 and 240 <= cfg["height"] <= 2160):
            raise ValueError("Camera resolution out of range")
        db.x("UPDATE devices SET camera_config=? WHERE id=?", (json.dumps(cfg), did))
    if "active" in d and not r["revoked_at"]:
        db.x("UPDATE devices SET active=? WHERE id=?", (1 if d["active"] else 0, did))
    audit(g.user["id"], "DEVICE_UPDATED", "device", did, d, client_ip())
    return jsonify({"ok": True})


@bp.post("/api/admin/devices/<int:did>/revoke")
@login_required("admin")
def device_revoke(did):
    if not db.q1("SELECT 1 FROM devices WHERE id=?", (did,)):
        return err("NOT_FOUND", "Not found", 404)
    db.x("UPDATE devices SET active=0, revoked_at=? WHERE id=?", (_now(), did))
    audit(g.user["id"], "DEVICE_REVOKED", "device", did, None, client_ip())
    return jsonify({"ok": True})


@bp.post("/api/admin/devices/<int:did>/rotate")
@login_required("admin")
def device_rotate(did):
    r = db.q1("SELECT * FROM devices WHERE id=?", (did,))
    if not r or r["revoked_at"]:
        return err("NOT_FOUND", "Not found or revoked", 404)
    secret = security.new_device_secret()
    db.x("UPDATE devices SET secret_hash=? WHERE id=?", (security.sha256(secret), did))
    audit(g.user["id"], "DEVICE_SECRET_ROTATED", "device", did, None, client_ip())
    return jsonify({"activation_code": f"{r['device_code']}:{secret}", "note": "The old credential stopped working. Enter the new code on the station."})


@bp.get("/api/admin/devices/<int:did>/activity")
@login_required("admin")
def device_activity(did):
    ev = db.q("SELECT e.*, u.full_name FROM recognition_events e LEFT JOIN users u ON u.id=e.user_id WHERE e.device_id=? ORDER BY e.id DESC LIMIT 100", (did,))
    return jsonify({"items": [{"at": e["created_at"], "outcome": e["outcome"], "reason": e["reason"], "employee": e["full_name"], "score": e["score"], "duration_ms": e["duration_ms"]} for e in ev]})


# ---------------------------------------------------------------- company networks
@bp.get("/api/admin/networks")
@login_required("admin")
def networks_list():
    return jsonify({"items": [dict(r) | {"active": bool(r["active"])} for r in db.q("SELECT * FROM company_networks ORDER BY id")],
                    "rule_enabled": bool(core.setting_i("require_company_network")), "your_ip": client_ip()})


@bp.post("/api/admin/networks")
@login_required("admin")
def network_create():
    d = body()
    need(d, "name", "cidr")
    cidr = ops.valid_cidr(str(d["cidr"]))
    cur = db.x("INSERT INTO company_networks(name,cidr,created_at) VALUES(?,?,?)", (clean_text(d["name"], 80), cidr, _now()))
    audit(g.user["id"], "NETWORK_ADDED", "network", cur.lastrowid, {"cidr": cidr}, client_ip())
    return jsonify({"id": cur.lastrowid}), 201


@bp.put("/api/admin/networks/<int:nid>")
@login_required("admin")
def network_update(nid):
    d = body()
    if not db.q1("SELECT 1 FROM company_networks WHERE id=?", (nid,)):
        return err("NOT_FOUND", "Not found", 404)
    if "name" in d:
        db.x("UPDATE company_networks SET name=? WHERE id=?", (clean_text(d["name"], 80), nid))
    if "cidr" in d:
        db.x("UPDATE company_networks SET cidr=? WHERE id=?", (ops.valid_cidr(str(d["cidr"])), nid))
    if "active" in d:
        db.x("UPDATE company_networks SET active=? WHERE id=?", (1 if d["active"] else 0, nid))
    audit(g.user["id"], "NETWORK_UPDATED", "network", nid, d, client_ip())
    return jsonify({"ok": True})


@bp.delete("/api/admin/networks/<int:nid>")
@login_required("admin")
def network_delete(nid):
    db.x("DELETE FROM company_networks WHERE id=?", (nid,))
    audit(g.user["id"], "NETWORK_REMOVED", "network", nid, None, client_ip())
    return jsonify({"ok": True})


# ---------------------------------------------------------------- recognition performance + engine
@bp.get("/api/admin/recognition")
@login_required("admin")
def recognition():
    s = ops.recognition_stats(min(365, max(1, request.args.get("days", 30, type=int))))
    ready, why = faceflow.get_engine().ready()
    eng = faceflow.get_engine()
    s["engine"] = {"id": eng.id, "ready": ready, "message": None if ready else why, "anti_spoof_model": bool(eng.pad_available()) if ready else False,
                   "thresholds": {k: core.setting(k) for k in ("match_threshold", "match_margin", "consistency_threshold", "pad_threshold")},
                   "enrolled_employees": db.q1("SELECT COUNT(DISTINCT user_id) n FROM face_templates")["n"],
                   "active_employees": db.q1("SELECT COUNT(*) n FROM users WHERE role='employee' AND active=1")["n"]}
    return jsonify(s)


# ---------------------------------------------------------------- backups and retention
@bp.get("/api/admin/backups")
@login_required("admin")
def backups_list():
    return jsonify({"items": ops.list_backups(), "auto": bool(core.setting_i("backup_auto")), "keep": core.setting_i("backup_keep")})


@bp.post("/api/admin/backups")
@login_required("admin")
def backup_create():
    name = ops.create_backup("manual")
    audit(g.user["id"], "BACKUP_CREATED", "backup", name, None, client_ip())
    return jsonify({"name": name}), 201


@bp.get("/api/admin/backups/<name>")
@login_required("admin")
def backup_download(name):
    try:
        p = ops.backup_path(name)
    except (ValueError, FileNotFoundError):
        return err("NOT_FOUND", "Not found", 404)
    audit(g.user["id"], "BACKUP_DOWNLOADED", "backup", name, None, client_ip())
    with open(p, "rb") as f:
        data = f.read()
    return Response(data, mimetype="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.delete("/api/admin/backups/<name>")
@login_required("admin")
def backup_delete(name):
    try:
        ops.delete_backup(name)
    except (ValueError, FileNotFoundError):
        return err("NOT_FOUND", "Not found", 404)
    audit(g.user["id"], "BACKUP_DELETED", "backup", name, None, client_ip())
    return jsonify({"ok": True})


@bp.post("/api/admin/retention/run")
@login_required("admin")
def retention_run():
    return jsonify(ops.run_retention(g.user["id"]))


# ---------------------------------------------------------------- settings
@bp.get("/api/admin/settings")
@login_required("admin")
def settings_get():
    return jsonify({"settings": core.all_settings()})


@bp.put("/api/admin/settings")
@login_required("admin")
def settings_put():
    d = body()
    changed = {}
    for k, v in d.items():
        if k not in core.DEFAULTS:
            raise ValueError(f"Unknown setting: {k}")
        if k == "require_company_network" and str(v) in ("1", "true", "True") and not db.q1("SELECT 1 FROM company_networks WHERE active=1"):
            raise ValueError("Add at least one company network before turning this rule on.")
        if isinstance(v, bool):
            v = "1" if v else "0"
        core.set_setting(k, v, g.user["id"])
        changed[k] = str(v)
    audit(g.user["id"], "SETTINGS_CHANGED", "settings", None, changed, client_ip())
    return jsonify({"ok": True, "settings": core.all_settings()})


# ---------------------------------------------------------------- logs, security, overview
@bp.get("/api/admin/audit")
@login_required("admin")
def audit_list():
    a = request.args
    sql, args = "SELECT l.*, u.full_name AS actor FROM audit_logs l LEFT JOIN users u ON u.id=l.actor_id WHERE 1=1", []
    if a.get("action"):
        sql += " AND l.action LIKE ?"
        args.append(a["action"].upper() + "%")
    if a.get("actor_id", type=int):
        sql += " AND l.actor_id=?"
        args.append(a.get("actor_id", type=int))
    if a.get("from"):
        sql += " AND l.created_at>=?"
        args.append(a["from"])
    limit = min(500, a.get("limit", 100, type=int))
    rows = db.q(sql + " ORDER BY l.id DESC LIMIT ? OFFSET ?", (*args, limit, a.get("offset", 0, type=int)))
    return jsonify({"items": [{"id": r["id"], "at": r["created_at"], "actor": r["actor"] or "system / station", "action": r["action"], "target_type": r["target_type"],
                               "target_id": r["target_id"], "detail": json.loads(r["detail_json"]) if r["detail_json"] else None, "ip": r["ip"]} for r in rows]})


@bp.get("/api/admin/security-events")
@login_required("admin")
def security_list():
    a = request.args
    sql, args = ("SELECT e.*, u.full_name AS who, d.name AS device FROM security_events e LEFT JOIN users u ON u.id=e.user_id "
                 "LEFT JOIN devices d ON d.id=e.device_id WHERE 1=1"), []
    if a.get("kind"):
        sql += " AND e.kind=?"
        args.append(a["kind"])
    rows = db.q(sql + " ORDER BY e.id DESC LIMIT ?", (*args, min(500, a.get("limit", 100, type=int))))
    return jsonify({"items": [{"id": r["id"], "at": r["created_at"], "kind": r["kind"], "user": r["who"], "device": r["device"],
                               "detail": json.loads(r["detail_json"]) if r["detail_json"] else None, "ip": r["ip"]} for r in rows]})


@bp.get("/api/admin/users")
@login_required("admin")
def admin_users():
    rows = db.q("SELECT id,employee_code,full_name,role,active,email FROM users ORDER BY role, full_name")
    return jsonify({"items": [dict(r) | {"active": bool(r["active"])} for r in rows]})


@bp.get("/api/admin/overview")
@login_required("admin")
def admin_overview():
    c = lambda sql, *a: db.q1(sql, a)["n"]
    since = iso(utcnow() - timedelta(days=1))
    ready, why = faceflow.get_engine().ready()
    return jsonify({"employees": c("SELECT COUNT(*) n FROM users WHERE role='employee' AND active=1"), "managers": c("SELECT COUNT(*) n FROM users WHERE role='manager' AND active=1"),
                    "enrolled": c("SELECT COUNT(DISTINCT user_id) n FROM face_templates"), "devices": c("SELECT COUNT(*) n FROM devices WHERE active=1"),
                    "devices_online": c("SELECT COUNT(*) n FROM devices WHERE active=1 AND last_seen_at>=?", iso(utcnow() - timedelta(minutes=5))),
                    "departments": c("SELECT COUNT(*) n FROM departments"), "shifts": c("SELECT COUNT(*) n FROM shifts WHERE active=1"),
                    "security_events_24h": c("SELECT COUNT(*) n FROM security_events WHERE created_at>=?", since),
                    "failed_scans_24h": c("SELECT COUNT(*) n FROM recognition_events WHERE outcome<>'SUCCESS' AND created_at>=?", since),
                    "engine_ready": ready, "engine_message": None if ready else why, "schema_version": db.schema_version(),
                    "last_backup": (ops.list_backups() or [None])[0],
                    "network_rule": bool(core.setting_i("require_company_network")),
                    "smtp_configured": bool(os.environ.get("CCE_SMTP_HOST")), "https": os.environ.get("CCE_HTTPS") == "1",
                    "anti_spoof_model": bool(ready and faceflow.get_engine().pad_available()), "public_url_set": bool(core.setting("public_url"))})
