"""Daily work: employee self-service, manager/admin dashboards, attendance review & corrections, leave, notifications, reports."""
import json
import os
import re
from collections import defaultdict
from datetime import date, timedelta

from flask import Blueprint, Response, g, jsonify, request, stream_with_context

from . import core, db, reports
from .core import audit, iso, parse_iso, utcnow
from .r_people import HM_RE, save_photo
from .web import body, client_ip, clean_text, err, login_required, need, parse_date

bp = Blueprint("work", __name__)
LOGO = os.path.join(os.path.dirname(__file__), "..", "static", "img", "cce-logo.jpeg")
ATTACH_RE = re.compile(r"^data:(image/(?:jpeg|png)|application/pdf);base64,(.+)$", re.S)
MAX_ATTACH = 3 * 1024 * 1024


def _now():
    return iso(utcnow())


def today():
    return core.local(utcnow()).date()


def _attachment(d):
    """-> (name, mime, bytes) or (None, None, None). Validates type and size."""
    a = d.get("attachment")
    if not a:
        return None, None, None
    from .faceflow import b64_to_bytes
    m = ATTACH_RE.match(a.get("data", "") if isinstance(a, dict) else "")
    if not m:
        raise ValueError("Attachment must be a JPEG, PNG or PDF file")
    raw = b64_to_bytes(m.group(2))
    if len(raw) > MAX_ATTACH:
        raise ValueError("Attachment is larger than 3 MB")
    return clean_text(a.get("name") or "attachment", 120), m.group(1), raw


def _rows_for(user_ids, d1, d2, **kw):
    return core.build_rows(d1, d2, user_ids=user_ids, **kw)


# ================================================================= employee self-service
@bp.get("/api/my/today")
@login_required("employee")
def my_today():
    u = g.user
    t = today()
    rows = [r for r in _rows_for([u["id"]], t - timedelta(days=1), t) if r["date"] == t.isoformat() or (r["check_in"] and not r["check_out"])]
    return jsonify({"date": t.isoformat(), "rows": rows, "shifts": [{"id": s["id"], "name": s["name"], "start": s["start_time"], "end": s["end_time"],
                                                                      "overnight": core.is_overnight(s), "works_today": t.weekday() in core.workdays_of(s)} for s in core.effective_shifts(u)],
                    "face_enrolled": bool(db.q1("SELECT 1 FROM face_templates WHERE user_id=?", (u["id"],))), "server_time": _now()})


@bp.get("/api/my/history")
@login_required("employee")
def my_history():
    t = today()
    d2 = parse_date(request.args.get("to"), t)
    d1 = parse_date(request.args.get("from"), d2 - timedelta(days=30))
    if (d2 - d1).days > 366:
        raise ValueError("Range too large")
    rows = _rows_for([g.user["id"]], d1, d2)
    return jsonify({"rows": rows, "summary": core.summarize(rows)})


@bp.get("/api/my/overview")
@login_required("employee")
def my_overview():
    t = today()
    rows = _rows_for([g.user["id"]], t.replace(day=1), t)
    uid = g.user["id"]
    return jsonify({"month": core.summarize(rows), "balances": core.leave_balances(uid),
                    "pending_leave": db.q1("SELECT COUNT(*) n FROM leave_requests WHERE user_id=? AND status='PENDING'", (uid,))["n"],
                    "pending_corrections": db.q1("SELECT COUNT(*) n FROM correction_requests WHERE user_id=? AND status='PENDING'", (uid,))["n"],
                    "unread": db.q1("SELECT COUNT(*) n FROM notifications WHERE recipient_id=? AND read_at IS NULL", (uid,))["n"]})


@bp.get("/api/leave-types")
@login_required()
def leave_types():
    return jsonify({"items": [dict(r) | {"paid": bool(r["paid"]), "active": bool(r["active"])} for r in db.q("SELECT * FROM leave_types ORDER BY id")
                              if g.user["role"] == "admin" or r["active"]]})


@bp.post("/api/leave-types")
@login_required("admin")
def leave_type_create():
    d = body()
    need(d, "name")
    name = clean_text(d["name"], 60)
    if db.q1("SELECT 1 FROM leave_types WHERE name=? COLLATE NOCASE", (name,)):
        return err("DUPLICATE", "This leave type already exists.", 409)
    days = float(d["annual_days"]) if d.get("annual_days") not in (None, "") else None
    cur = db.x("INSERT INTO leave_types(name,paid,annual_days,created_at) VALUES(?,?,?,?)", (name, 1 if d.get("paid", True) else 0, days, _now()))
    audit(g.user["id"], "LEAVE_TYPE_CREATED", "leave_type", cur.lastrowid, d, client_ip())
    return jsonify({"id": cur.lastrowid}), 201


@bp.put("/api/leave-types/<int:tid>")
@login_required("admin")
def leave_type_update(tid):
    d = body()
    if not db.q1("SELECT 1 FROM leave_types WHERE id=?", (tid,)):
        return err("NOT_FOUND", "Not found", 404)
    if "name" in d:
        db.x("UPDATE leave_types SET name=? WHERE id=?", (clean_text(d["name"], 60), tid))
    if "paid" in d:
        db.x("UPDATE leave_types SET paid=? WHERE id=?", (1 if d["paid"] else 0, tid))
    if "annual_days" in d:
        db.x("UPDATE leave_types SET annual_days=? WHERE id=?", (float(d["annual_days"]) if d["annual_days"] not in (None, "") else None, tid))
    if "active" in d:
        db.x("UPDATE leave_types SET active=? WHERE id=?", (1 if d["active"] else 0, tid))
    audit(g.user["id"], "LEAVE_TYPE_UPDATED", "leave_type", tid, d, client_ip())
    return jsonify({"ok": True})


def _leave_json(r, with_person=False):
    j = {"id": r["id"], "leave_type_id": r["leave_type_id"], "type": r["type_name"], "start_date": r["start_date"], "end_date": r["end_date"], "days": r["days"],
         "reason": r["reason"], "status": r["status"], "has_document": bool(r["doc_name"]), "document_name": r["doc_name"], "decided_at": r["decided_at"],
         "decision_note": r["decision_note"], "decided_by": r["decider"], "created_at": r["created_at"]}
    if with_person:
        j.update(user_id=r["user_id"], employee_name=r["full_name"], employee_code=r["employee_code"], department=r["dept"])
    return j


LEAVE_SQL = ("SELECT lr.*, lt.name AS type_name, u.full_name, u.employee_code, d.name AS dept, m.full_name AS decider FROM leave_requests lr "
             "JOIN leave_types lt ON lt.id=lr.leave_type_id JOIN users u ON u.id=lr.user_id LEFT JOIN departments d ON d.id=u.department_id "
             "LEFT JOIN users m ON m.id=lr.decided_by")


@bp.get("/api/my/leave")
@login_required("employee")
def my_leave():
    rows = db.q(LEAVE_SQL + " WHERE lr.user_id=? ORDER BY lr.id DESC LIMIT 200", (g.user["id"],))
    return jsonify({"items": [_leave_json(r) for r in rows], "balances": core.leave_balances(g.user["id"])})


@bp.post("/api/my/leave")
@login_required("employee")
def leave_create():
    d = body()
    need(d, "leave_type_id", "start_date", "end_date", "reason")
    lt = db.q1("SELECT * FROM leave_types WHERE id=? AND active=1", (int(d["leave_type_id"]),))
    if not lt:
        raise ValueError("Unknown leave type")
    s, e = parse_date(d["start_date"]), parse_date(d["end_date"])
    if e < s:
        raise ValueError("End date is before start date")
    if (e - s).days > 120:
        raise ValueError("Leave period is too long")
    if s < today() - timedelta(days=30):
        raise ValueError("Leave cannot start more than 30 days in the past")
    reason = clean_text(d["reason"], 500)
    if len(reason) < 3:
        raise ValueError("Please give a reason")
    if db.q1("SELECT 1 FROM leave_requests WHERE user_id=? AND status IN ('PENDING','APPROVED') AND start_date<=? AND end_date>=?", (g.user["id"], e.isoformat(), s.isoformat())):
        return err("OVERLAP", "You already have a leave request covering part of these dates.", 409)
    days = core.leave_days(g.user, s, e)
    if days <= 0:
        raise ValueError("These dates contain no working days for you")
    bal = next((b for b in core.leave_balances(g.user["id"], s.year) if b["leave_type_id"] == lt["id"]), None)
    if bal and bal["remaining"] is not None and days > bal["remaining"]:
        return err("INSUFFICIENT_BALANCE", f"Not enough balance: {bal['remaining']:g} day(s) remaining, {days:g} requested.", 409)
    name, mime, raw = _attachment(d)
    cur = db.x("INSERT INTO leave_requests(user_id,leave_type_id,start_date,end_date,days,reason,doc_name,doc_mime,doc_data,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (g.user["id"], lt["id"], s.isoformat(), e.isoformat(), days, reason, name, mime, raw, _now()))
    audit(g.user["id"], "LEAVE_REQUESTED", "leave_request", cur.lastrowid, {"from": s.isoformat(), "to": e.isoformat(), "days": days}, client_ip())
    core.notify("LEAVE_REQUEST", g.user, None, {"leave_type": lt["name"], "from": s.isoformat(), "to": e.isoformat(), "days": days, "request_id": cur.lastrowid},
                ref=("leave_request", cur.lastrowid))
    return jsonify({"id": cur.lastrowid}), 201


@bp.post("/api/my/leave/<int:rid>/cancel")
@login_required("employee")
def leave_cancel(rid):
    r = db.q1("SELECT * FROM leave_requests WHERE id=? AND user_id=?", (rid, g.user["id"]))
    if not r:
        return err("NOT_FOUND", "Not found", 404)
    if r["status"] != "PENDING":
        return err("NOT_PENDING", "Only pending requests can be cancelled.", 409)
    db.x("UPDATE leave_requests SET status='CANCELLED', decided_at=? WHERE id=?", (_now(), rid))
    audit(g.user["id"], "LEAVE_CANCELLED", "leave_request", rid, None, client_ip())
    return jsonify({"ok": True})


@bp.get("/api/leave-requests")
@login_required("manager", "admin")
def leave_list():
    st = request.args.get("status")
    ids = core.narrow(g.user)
    sql, args = LEAVE_SQL + " WHERE 1=1", []
    if ids is not None:
        sql += f" AND lr.user_id IN ({','.join('?' * len(ids)) or 'NULL'})"
        args += ids
    if st:
        sql += " AND lr.status=?"
        args.append(st)
    return jsonify({"items": [_leave_json(r, True) for r in db.q(sql + " ORDER BY (lr.status='PENDING') DESC, lr.id DESC LIMIT 500", args)]})


@bp.post("/api/leave-requests/<int:rid>/decide")
@login_required("manager", "admin", perm="approve_requests")
def leave_decide(rid):
    d = body()
    r = db.q1("SELECT * FROM leave_requests WHERE id=?", (rid,))
    if not r or not core.in_scope(g.user, r["user_id"]):
        return err("NOT_FOUND", "Not found", 404)
    if r["status"] != "PENDING":
        return err("NOT_PENDING", "This request was already decided.", 409)
    approve = bool(d.get("approve"))
    note = clean_text(d.get("note"), 300)
    if not approve and not note:
        raise ValueError("Please give a reason for rejecting")
    if approve:
        bal = next((b for b in core.leave_balances(r["user_id"], int(r["start_date"][:4])) if b["leave_type_id"] == r["leave_type_id"]), None)
        if bal and bal["remaining"] is not None and bal["remaining"] < 0:  # pending days are already counted in "remaining"
            return err("INSUFFICIENT_BALANCE", "The employee no longer has enough balance.", 409)
    status = "APPROVED" if approve else "REJECTED"
    n = db.x("UPDATE leave_requests SET status=?,decided_by=?,decided_at=?,decision_note=? WHERE id=? AND status='PENDING'", (status, g.user["id"], _now(), note or None, rid)).rowcount
    if not n:
        return err("NOT_PENDING", "This request was already decided.", 409)
    audit(g.user["id"], "LEAVE_" + status, "leave_request", rid, {"employee": r["user_id"], "note": note}, client_ip())
    core.notify_user(r["user_id"], "LEAVE_DECIDED", {"status": status, "from": r["start_date"], "to": r["end_date"], "days": r["days"], "note": note or None, "decided_by": g.user["full_name"]},
                     ref=("leave_request", rid))
    return jsonify({"ok": True, "status": status})


@bp.get("/api/leave-requests/<int:rid>/document")
@login_required()
def leave_doc(rid):
    r = db.q1("SELECT * FROM leave_requests WHERE id=?", (rid,))
    if not r or not r["doc_data"]:
        return err("NOT_FOUND", "Not found", 404)
    if g.user["role"] == "employee":
        ok = r["user_id"] == g.user["id"]
    else:
        ok = core.in_scope(g.user, r["user_id"])
    if not ok:
        return err("NOT_FOUND", "Not found", 404)
    return Response(r["doc_data"], mimetype=r["doc_mime"], headers={"Content-Disposition": f'inline; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", r["doc_name"] or "document")}"'})


# ---------------------------------------------------------------- correction requests
def _corr_json(r, with_person=False):
    j = {"id": r["id"], "work_date": r["work_date"], "shift_id": r["shift_id"], "shift_name": r["shift_name"] or "-", "requested": json.loads(r["requested_json"]),
         "original": json.loads(r["original_json"]) if r["original_json"] else None, "final": json.loads(r["final_json"]) if r["final_json"] else None,
         "reason": r["reason"], "status": r["status"], "has_evidence": bool(r["evidence_name"]), "evidence_name": r["evidence_name"],
         "decided_at": r["decided_at"], "decision_note": r["decision_note"], "decided_by": r["decider"], "created_at": r["created_at"]}
    if with_person:
        j.update(user_id=r["user_id"], employee_name=r["full_name"], employee_code=r["employee_code"], department=r["dept"])
    return j


CORR_SQL = ("SELECT cr.*, s.name AS shift_name, u.full_name, u.employee_code, d.name AS dept, m.full_name AS decider FROM correction_requests cr "
            "JOIN users u ON u.id=cr.user_id LEFT JOIN departments d ON d.id=u.department_id LEFT JOIN shifts s ON s.id=cr.shift_id LEFT JOIN users m ON m.id=cr.decided_by")


def _validate_times(d):
    out = {"status": d.get("status") or "PRESENT"}
    if out["status"] not in ("PRESENT", "LATE", "ABSENT", "ON_LEAVE"):
        raise ValueError("Bad status")
    for k in ("check_in", "check_out"):
        v = d.get(k) or None
        if v and not HM_RE.match(v):
            raise ValueError(f"{k} must be HH:MM")
        out[k] = v
    if out["status"] in ("PRESENT", "LATE") and not out["check_in"]:
        raise ValueError("A check-in time is required")
    return out


@bp.get("/api/my/corrections")
@login_required("employee")
def my_corrections():
    return jsonify({"items": [_corr_json(r) for r in db.q(CORR_SQL + " WHERE cr.user_id=? ORDER BY cr.id DESC LIMIT 200", (g.user["id"],))]})


@bp.post("/api/my/corrections")
@login_required("employee")
def correction_create():
    d = body()
    need(d, "work_date", "reason")
    day = parse_date(d["work_date"])
    t = today()
    if day > t:
        raise ValueError("You cannot request a correction for a future date")
    if (t - day).days > 60:
        raise ValueError("Corrections can only be requested for the last 60 days")
    shift_id = int(d.get("shift_id") or 0)
    if shift_id and shift_id not in {s["id"] for s in core.effective_shifts(g.user)}:
        raise ValueError("This shift is not assigned to you")
    req = _validate_times(d)
    reason = clean_text(d["reason"], 500)
    if len(reason) < 5:
        raise ValueError("Please explain what happened")
    if db.q1("SELECT 1 FROM correction_requests WHERE user_id=? AND shift_id=? AND work_date=? AND status='PENDING'", (g.user["id"], shift_id, day.isoformat())):
        return err("DUPLICATE", "You already have a pending request for this day.", 409)
    att = db.q1("SELECT * FROM attendance WHERE user_id=? AND shift_id=? AND work_date=?", (g.user["id"], shift_id, day.isoformat()))
    orig = core._snapshot(att) if att else None
    name, mime, raw = _attachment(d)
    cur = db.x("INSERT INTO correction_requests(user_id,attendance_id,shift_id,work_date,requested_json,reason,evidence_name,evidence_mime,evidence_data,original_json,created_at) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (g.user["id"], att["id"] if att else None, shift_id, day.isoformat(), json.dumps(req), reason, name, mime, raw,
                                                 json.dumps(orig) if orig else None, _now()))
    audit(g.user["id"], "CORRECTION_REQUESTED", "correction_request", cur.lastrowid, {"date": day.isoformat(), "requested": req}, client_ip())
    core.notify("CORRECTION_REQUEST", g.user, None, {"work_date": day.isoformat(), "requested": f"{req['check_in'] or '-'} - {req['check_out'] or '-'} ({req['status']})",
                                                    "request_id": cur.lastrowid}, ref=("correction_request", cur.lastrowid))
    return jsonify({"id": cur.lastrowid}), 201


@bp.post("/api/my/corrections/<int:rid>/cancel")
@login_required("employee")
def correction_cancel(rid):
    r = db.q1("SELECT * FROM correction_requests WHERE id=? AND user_id=?", (rid, g.user["id"]))
    if not r:
        return err("NOT_FOUND", "Not found", 404)
    if r["status"] != "PENDING":
        return err("NOT_PENDING", "Only pending requests can be cancelled.", 409)
    db.x("UPDATE correction_requests SET status='CANCELLED', decided_at=? WHERE id=?", (_now(), rid))
    audit(g.user["id"], "CORRECTION_CANCELLED", "correction_request", rid, None, client_ip())
    return jsonify({"ok": True})


@bp.get("/api/correction-requests")
@login_required("manager", "admin")
def correction_list():
    st = request.args.get("status")
    ids = core.narrow(g.user)
    sql, args = CORR_SQL + " WHERE 1=1", []
    if ids is not None:
        sql += f" AND cr.user_id IN ({','.join('?' * len(ids)) or 'NULL'})"
        args += ids
    if st:
        sql += " AND cr.status=?"
        args.append(st)
    return jsonify({"items": [_corr_json(r, True) for r in db.q(sql + " ORDER BY (cr.status='PENDING') DESC, cr.id DESC LIMIT 500", args)]})


@bp.post("/api/correction-requests/<int:rid>/decide")
@login_required("manager", "admin", perm="approve_requests")
def correction_decide(rid):
    d = body()
    r = db.q1("SELECT * FROM correction_requests WHERE id=?", (rid,))
    if not r or not core.in_scope(g.user, r["user_id"]):
        return err("NOT_FOUND", "Not found", 404)
    if r["status"] != "PENDING":
        return err("NOT_PENDING", "This request was already decided.", 409)
    note = clean_text(d.get("note"), 300)
    approve = bool(d.get("approve"))
    if not approve and not note:
        raise ValueError("Please give a reason for rejecting")
    final = None
    if approve:
        final = _validate_times({**json.loads(r["requested_json"]), **(d.get("override") or {})})  # manager may adjust, never silently
        emp = db.q1("SELECT * FROM users WHERE id=?", (r["user_id"],))
        claimed = db.x("UPDATE correction_requests SET status='APPROVED',decided_by=?,decided_at=?,decision_note=?,final_json=? WHERE id=? AND status='PENDING'",
                       (g.user["id"], _now(), note or None, json.dumps(final), rid)).rowcount
        if not claimed:
            return err("NOT_PENDING", "This request was already decided.", 409)
        try:
            att, _ = core.apply_manual(g.user["id"], emp, date.fromisoformat(r["work_date"]), r["shift_id"], final["check_in"], final["check_out"], final["status"],
                                       f"Approved request #{rid}: {r['reason']}", request_id=rid)
            db.x("UPDATE correction_requests SET attendance_id=? WHERE id=?", (att["id"], rid))
        except Exception:
            db.x("UPDATE correction_requests SET status='PENDING',decided_by=NULL,decided_at=NULL,decision_note=NULL,final_json=NULL WHERE id=?", (rid,))
            raise
    else:
        db.x("UPDATE correction_requests SET status='REJECTED',decided_by=?,decided_at=?,decision_note=? WHERE id=?", (g.user["id"], _now(), note, rid))
    status = "APPROVED" if approve else "REJECTED"
    audit(g.user["id"], "CORRECTION_" + status, "correction_request", rid, {"employee": r["user_id"], "final": final, "note": note}, client_ip())
    core.notify_user(r["user_id"], "CORRECTION_DECIDED", {"status": status, "work_date": r["work_date"], "note": note or None, "decided_by": g.user["full_name"]},
                     ref=("correction_request", rid))
    return jsonify({"ok": True, "status": status})


@bp.get("/api/correction-requests/<int:rid>/evidence")
@login_required()
def correction_evidence(rid):
    r = db.q1("SELECT * FROM correction_requests WHERE id=?", (rid,))
    if not r or not r["evidence_data"]:
        return err("NOT_FOUND", "Not found", 404)
    ok = r["user_id"] == g.user["id"] if g.user["role"] == "employee" else core.in_scope(g.user, r["user_id"])
    if not ok:
        return err("NOT_FOUND", "Not found", 404)
    return Response(r["evidence_data"], mimetype=r["evidence_mime"], headers={"Content-Disposition": f'inline; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", r["evidence_name"] or "evidence")}"'})


# ---------------------------------------------------------------- profile + preferences
@bp.put("/api/me/profile")
@login_required()
def profile_update():
    d = body()
    sets = {}
    if "phone" in d:
        sets["phone"] = clean_text(d["phone"], 30) or None
    if "email" in d and g.user["role"] != "employee":
        e = clean_text(d["email"], 120).lower() or None
        if e and db.q1("SELECT 1 FROM users WHERE lower(email)=? AND id<>?", (e, g.user["id"])):
            raise ValueError("This email is already used")
        sets["email"] = e
    if sets:
        db.x(f"UPDATE users SET {','.join(k + '=?' for k in sets)}, updated_at=? WHERE id=?", (*sets.values(), _now(), g.user["id"]))
        audit(g.user["id"], "PROFILE_UPDATED", "user", g.user["id"], sets, client_ip())
    return jsonify({"ok": True})


@bp.put("/api/me/photo")
@login_required()
def my_photo():
    save_photo(g.user["id"], body().get("photo"))
    audit(g.user["id"], "PHOTO_SET", "user", g.user["id"], None, client_ip())
    return jsonify({"ok": True})


PREF_KEYS = ("sound_enabled", "email_enabled", "notify_checkin", "notify_checkout", "notify_late", "notify_failed", "notify_requests")


@bp.get("/api/me/prefs")
@login_required()
def prefs_get():
    p = core.get_prefs(g.user["id"])
    return jsonify({k: bool(p[k]) for k in PREF_KEYS})


@bp.put("/api/me/prefs")
@login_required()
def prefs_set():
    d = body()
    core.get_prefs(g.user["id"])
    for k in PREF_KEYS:
        if k in d:
            db.x(f"UPDATE user_prefs SET {k}=? WHERE user_id=?", (1 if d[k] else 0, g.user["id"]))
    return jsonify({"ok": True})


# ================================================================= notifications
def _notif_json(n):
    return {"id": n["id"], "kind": n["kind"], "title": n["title"], "body": json.loads(n["body_json"]), "read": bool(n["read_at"]), "created_at": n["created_at"],
            "subject_user_id": n["subject_user_id"], "ref_type": n["ref_type"], "ref_id": n["ref_id"]}


@bp.get("/api/notifications")
@login_required()
def notif_list():
    since = request.args.get("since_id", type=int) or 0
    rows = db.q("SELECT * FROM notifications WHERE recipient_id=? AND id>? ORDER BY id DESC LIMIT 100", (g.user["id"], since))
    unread = db.q1("SELECT COUNT(*) n FROM notifications WHERE recipient_id=? AND read_at IS NULL", (g.user["id"],))["n"]
    return jsonify({"items": [_notif_json(n) for n in rows], "unread": unread})


@bp.post("/api/notifications/read")
@login_required()
def notif_read():
    ids = body().get("ids")
    if ids:
        for i in ids:
            db.x("UPDATE notifications SET read_at=? WHERE id=? AND recipient_id=? AND read_at IS NULL", (_now(), int(i), g.user["id"]))
    else:
        db.x("UPDATE notifications SET read_at=? WHERE recipient_id=? AND read_at IS NULL", (_now(), g.user["id"]))
    return jsonify({"ok": True})


@bp.get("/api/notifications/stream")
@login_required()
def notif_stream():
    uid = g.user["id"]
    qu = core.hub.subscribe(uid)
    last = request.args.get("since_id", type=int) or (db.q1("SELECT COALESCE(MAX(id),0) m FROM notifications WHERE recipient_id=?", (uid,))["m"])

    def gen():
        nonlocal last
        import queue
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    qu.get(timeout=20)
                except queue.Empty:
                    yield ": keep-alive\n\n"
                    continue
                for n in reversed(db.q("SELECT * FROM notifications WHERE recipient_id=? AND id>? ORDER BY id DESC LIMIT 50", (uid, last))):
                    last = max(last, n["id"])
                    yield f"id: {n['id']}\nevent: notification\ndata: {json.dumps(_notif_json(n))}\n\n"
        finally:
            core.hub.unsubscribe(uid, qu)

    return Response(stream_with_context(gen()), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ================================================================= manager / admin: dashboard + attendance
def _filters():
    a = request.args
    uid = a.get("user_id", type=int)
    ids = core.narrow(g.user, [uid] if uid else None)
    return ids, a.get("department_id", type=int), a.get("shift_id", type=int)


@bp.get("/api/dashboard")
@login_required("manager", "admin")
def dashboard():
    ids, dept, shift = _filters()
    d = parse_date(request.args.get("date"), today())
    rows = core.build_rows(d - timedelta(days=6), d, dept_id=dept, user_ids=ids, shift_id=shift)
    day_rows = [r for r in rows if r["date"] == d.isoformat()]
    trend = defaultdict(lambda: {"present": 0, "late": 0, "absent": 0})
    for r in rows:
        t = trend[r["date"]]
        if r["status"] in ("PRESENT", "MISSING_CHECKOUT"):
            t["present"] += 1
        elif r["status"] == "LATE":
            t["late"] += 1
        elif r["status"] == "ABSENT":
            t["absent"] += 1
    by_dept = defaultdict(lambda: {"present": 0, "late": 0, "absent": 0})
    for r in day_rows:
        k = by_dept[r["department"]]
        if r["status"] in ("PRESENT", "MISSING_CHECKOUT"):
            k["present"] += 1
        elif r["status"] == "LATE":
            k["late"] += 1
        elif r["status"] == "ABSENT":
            k["absent"] += 1
    scope_n = len(core.employees(True, dept, ids))
    pend = {"leave": 0, "corrections": 0}
    if core.has_perm(g.user, "approve_requests"):
        cond, args = "", []
        if ids is not None:
            cond = f" AND user_id IN ({','.join('?' * len(ids)) or 'NULL'})"
            args = ids
        pend["leave"] = db.q1("SELECT COUNT(*) n FROM leave_requests WHERE status='PENDING'" + cond, args)["n"]
        pend["corrections"] = db.q1("SELECT COUNT(*) n FROM correction_requests WHERE status='PENDING'" + cond, args)["n"]
    return jsonify({"date": d.isoformat(), "total_employees": scope_n, "summary": core.summarize(day_rows), "rows": day_rows,
                    "trend": [{"date": k, **v} for k, v in sorted(trend.items())], "by_department": [{"department": k, **v} for k, v in sorted(by_dept.items())],
                    "pending": pend, "unread": db.q1("SELECT COUNT(*) n FROM notifications WHERE recipient_id=? AND read_at IS NULL", (g.user["id"],))["n"]})


@bp.get("/api/attendance")
@login_required("manager", "admin")
def attendance_list():
    ids, dept, shift = _filters()
    t = today()
    d2 = parse_date(request.args.get("to"), t)
    d1 = parse_date(request.args.get("from"), d2)
    if (d2 - d1).days > 92:
        raise ValueError("Range too large (max 92 days)")
    rows = core.build_rows(d1, d2, dept_id=dept, user_ids=ids, shift_id=shift)
    st, q = request.args.get("status"), (request.args.get("q") or "").strip().lower()
    if st:
        rows = [r for r in rows if r["status"] == st]
    if q:
        rows = [r for r in rows if q in (r["full_name"] + " " + r["employee_code"]).lower()]
    return jsonify({"rows": rows[:3000], "summary": core.summarize(rows), "truncated": len(rows) > 3000})


@bp.post("/api/attendance/correct")
@login_required("manager", "admin", perm="approve_requests")
def attendance_correct():
    """Direct correction by an authorised manager. Always needs a reason; the original is preserved in attendance_corrections."""
    d = body()
    need(d, "user_id", "date", "reason")
    emp = db.q1("SELECT * FROM users WHERE id=? AND role='employee'", (int(d["user_id"]),))
    if not emp or not core.in_scope(g.user, emp["id"]):
        return err("NOT_FOUND", "Not found", 404)
    reason = clean_text(d["reason"], 300)
    if len(reason) < 3:
        raise ValueError("A reason is required")
    day = parse_date(d["date"])
    if day > today():
        raise ValueError("Cannot correct a future date")
    f = _validate_times(d)
    att, orig = core.apply_manual(g.user["id"], emp, day, int(d.get("shift_id") or 0), f["check_in"], f["check_out"], f["status"], reason)
    audit(g.user["id"], "ATTENDANCE_CORRECTED", "attendance", att["id"], {"employee": emp["id"], "original": orig, "new": core._snapshot(att), "reason": reason}, client_ip())
    return jsonify({"ok": True, "attendance_id": att["id"]})


@bp.get("/api/attendance/<int:aid>/history")
@login_required("manager", "admin")
def attendance_history(aid):
    a = db.q1("SELECT * FROM attendance WHERE id=?", (aid,))
    if not a or not core.in_scope(g.user, a["user_id"]):
        return err("NOT_FOUND", "Not found", 404)
    rows = db.q("SELECT c.*, u.full_name AS actor FROM attendance_corrections c JOIN users u ON u.id=c.corrected_by WHERE c.attendance_id=? ORDER BY c.id", (aid,))
    return jsonify({"items": [{"at": r["created_at"], "by": r["actor"], "reason": r["reason"], "request_id": r["request_id"],
                               "original": json.loads(r["original_json"]) if r["original_json"] else None, "new": json.loads(r["new_json"])} for r in rows]})


# ================================================================= reports
@bp.get("/api/reports/types")
@login_required("manager", "admin", perm="view_reports")
def report_types():
    return jsonify({"items": [{"id": k, "title": v} for k, v in reports.REPORT_TYPES.items()]})


@bp.get("/api/reports/<rtype>")
@login_required("manager", "admin", perm="view_reports")
def report_get(rtype):
    a = request.args
    uid = a.get("user_id", type=int)
    ids = core.narrow(g.user, [uid] if uid else None)
    rep = reports.build(rtype, parse_date(a.get("date"), today()), parse_date(a.get("from")), parse_date(a.get("to")), ids, a.get("department_id", type=int),
                        a.get("shift_id", type=int), a.get("status") or None)
    fmt = a.get("format", "json")
    audit(g.user["id"], "REPORT_EXPORTED" if fmt != "json" else "REPORT_VIEWED", "report", rtype, {"format": fmt, "from": rep["meta"]["from"], "to": rep["meta"]["to"]}, client_ip())
    name = f"cce-{rtype}-{rep['meta']['from']}_{rep['meta']['to']}"
    if fmt == "xlsx":
        return Response(reports.to_xlsx(rep), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})
    if fmt == "pdf":
        return Response(reports.to_pdf(rep, LOGO), mimetype="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
    if fmt == "html":
        return Response(reports.to_html(rep, "/img/cce-logo.jpeg"), mimetype="text/html")
    return jsonify(rep)
