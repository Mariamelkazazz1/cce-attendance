"""People & organisation: departments, job titles, shifts, employees, managers, consent, supervised face enrolment."""
import json
import re

from flask import Blueprint, Response, g, jsonify, request

from . import core, db, faceflow, security
from .core import audit, iso, utcnow
from .web import body, client_ip, clean_text, err, login_required, need, user_public, POLICY_VERSION

bp = Blueprint("people", __name__)
CODE_RE = re.compile(r"^[A-Za-z0-9._-]{2,32}$")
HM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _now():
    return iso(utcnow())


def _emp_or_404(uid):
    u = db.q1("SELECT * FROM users WHERE id=? AND role='employee'", (uid,))
    if not u or not core.in_scope(g.user, uid):
        return None
    return u


# ================================================================= departments
@bp.get("/api/departments")
@login_required("manager", "admin")
def departments():
    rows = db.q("SELECT d.*, (SELECT COUNT(*) FROM users u WHERE u.department_id=d.id AND u.role='employee' AND u.active=1) AS employees FROM departments d ORDER BY d.name")
    out = []
    for d in rows:
        out.append({"id": d["id"], "name": d["name"], "employees": d["employees"],
                    "shift_ids": [r["shift_id"] for r in db.q("SELECT shift_id FROM department_shifts WHERE department_id=?", (d["id"],))]})
    return jsonify({"items": out})


@bp.post("/api/departments")
@login_required("admin")
def department_create():
    d = body()
    need(d, "name")
    name = clean_text(d["name"], 80)
    if db.q1("SELECT 1 FROM departments WHERE name=? COLLATE NOCASE", (name,)):
        return err("DUPLICATE", "A department with this name already exists.", 409)
    cur = db.x("INSERT INTO departments(name,created_at) VALUES(?,?)", (name, _now()))
    audit(g.user["id"], "DEPARTMENT_CREATED", "department", cur.lastrowid, {"name": name}, client_ip())
    return jsonify({"id": cur.lastrowid}), 201


@bp.put("/api/departments/<int:did>")
@login_required("admin")
def department_update(did):
    d = body()
    if not db.q1("SELECT 1 FROM departments WHERE id=?", (did,)):
        return err("NOT_FOUND", "Not found", 404)
    if "name" in d:
        name = clean_text(d["name"], 80)
        if db.q1("SELECT 1 FROM departments WHERE name=? COLLATE NOCASE AND id<>?", (name, did)):
            return err("DUPLICATE", "A department with this name already exists.", 409)
        db.x("UPDATE departments SET name=? WHERE id=?", (name, did))
    if "shift_ids" in d:
        db.x("DELETE FROM department_shifts WHERE department_id=?", (did,))
        for sid in d["shift_ids"]:
            if db.q1("SELECT 1 FROM shifts WHERE id=?", (int(sid),)):
                db.x("INSERT OR IGNORE INTO department_shifts(department_id,shift_id) VALUES(?,?)", (did, int(sid)))
    audit(g.user["id"], "DEPARTMENT_UPDATED", "department", did, d, client_ip())
    return jsonify({"ok": True})


@bp.delete("/api/departments/<int:did>")
@login_required("admin")
def department_delete(did):
    if db.q1("SELECT 1 FROM users WHERE department_id=?", (did,)):
        return err("IN_USE", "Move or remove the people in this department first.", 409)
    db.x("DELETE FROM departments WHERE id=?", (did,))
    audit(g.user["id"], "DEPARTMENT_DELETED", "department", did, None, client_ip())
    return jsonify({"ok": True})


# ================================================================= job titles
@bp.get("/api/job-titles")
@login_required("manager", "admin")
def job_titles():
    return jsonify({"items": [dict(r) for r in db.q("SELECT id,name,active FROM job_titles ORDER BY name")]})


@bp.post("/api/job-titles")
@login_required("admin")
def job_title_create():
    d = body()
    need(d, "name")
    name = clean_text(d["name"], 80)
    if db.q1("SELECT 1 FROM job_titles WHERE name=? COLLATE NOCASE", (name,)):
        return err("DUPLICATE", "This job title already exists.", 409)
    cur = db.x("INSERT INTO job_titles(name,created_at) VALUES(?,?)", (name, _now()))
    audit(g.user["id"], "JOB_TITLE_CREATED", "job_title", cur.lastrowid, {"name": name}, client_ip())
    return jsonify({"id": cur.lastrowid}), 201


@bp.put("/api/job-titles/<int:jid>")
@login_required("admin")
def job_title_update(jid):
    d = body()
    if not db.q1("SELECT 1 FROM job_titles WHERE id=?", (jid,)):
        return err("NOT_FOUND", "Not found", 404)
    if "name" in d:
        db.x("UPDATE job_titles SET name=? WHERE id=?", (clean_text(d["name"], 80), jid))
    if "active" in d:
        db.x("UPDATE job_titles SET active=? WHERE id=?", (1 if d["active"] else 0, jid))
    audit(g.user["id"], "JOB_TITLE_UPDATED", "job_title", jid, d, client_ip())
    return jsonify({"ok": True})


# ================================================================= shifts
def _shift_json(s):
    return {"id": s["id"], "name": s["name"], "start_time": s["start_time"], "end_time": s["end_time"], "grace_minutes": s["grace_minutes"],
            "early_departure_minutes": s["early_departure_minutes"], "overtime_enabled": bool(s["overtime_enabled"]),
            "overtime_after_minutes": s["overtime_after_minutes"], "workdays": sorted(core.workdays_of(s)), "active": bool(s["active"]),
            "overnight": core.is_overnight(s),
            "employees": db.q1("SELECT COUNT(*) n FROM employee_shifts WHERE shift_id=?", (s["id"],))["n"]}


def _shift_fields(d, cur=None):
    cur = dict(cur) if cur else {"grace_minutes": 15, "early_departure_minutes": 15, "overtime_enabled": 1, "overtime_after_minutes": 30,
                                  "workdays": "6,0,1,2,3", "active": 1}
    for k in ("start_time", "end_time"):
        if k in d:
            if not HM_RE.match(str(d[k])):
                raise ValueError(f"{k} must be HH:MM")
            cur[k] = d[k]
    if "name" in d:
        cur["name"] = clean_text(d["name"], 60)
    for k in ("grace_minutes", "early_departure_minutes", "overtime_after_minutes"):
        if k in d:
            v = int(d[k])
            if not 0 <= v <= 600:
                raise ValueError(f"{k} out of range")
            cur[k] = v
    if "overtime_enabled" in d:
        cur["overtime_enabled"] = 1 if d["overtime_enabled"] else 0
    if "active" in d:
        cur["active"] = 1 if d["active"] else 0
    if "workdays" in d:
        days = sorted({int(x) for x in d["workdays"]})
        if not days or any(x < 0 or x > 6 for x in days):
            raise ValueError("Choose at least one working day")
        cur["workdays"] = ",".join(map(str, days))
    if cur.get("start_time") == cur.get("end_time"):
        raise ValueError("Start and end time cannot be the same")
    return cur


@bp.get("/api/shifts")
@login_required("manager", "admin")
def shifts():
    return jsonify({"items": [_shift_json(s) for s in db.q("SELECT * FROM shifts ORDER BY start_time, name")]})


@bp.post("/api/shifts")
@login_required("admin", "manager", perm="manage_shifts")
def shift_create():
    d = body()
    need(d, "name", "start_time", "end_time")
    f = _shift_fields(d)
    if db.q1("SELECT 1 FROM shifts WHERE name=? COLLATE NOCASE", (f["name"],)):
        return err("DUPLICATE", "A shift with this name already exists.", 409)
    cur = db.x("INSERT INTO shifts(name,start_time,end_time,grace_minutes,early_departure_minutes,overtime_enabled,overtime_after_minutes,workdays,active,created_at) "
               "VALUES(?,?,?,?,?,?,?,?,?,?)", (f["name"], f["start_time"], f["end_time"], f["grace_minutes"], f["early_departure_minutes"], f["overtime_enabled"],
                                              f["overtime_after_minutes"], f["workdays"], f["active"], _now()))
    audit(g.user["id"], "SHIFT_CREATED", "shift", cur.lastrowid, f, client_ip())
    return jsonify({"id": cur.lastrowid}), 201


@bp.put("/api/shifts/<int:sid>")
@login_required("admin", "manager", perm="manage_shifts")
def shift_update(sid):
    s = db.q1("SELECT * FROM shifts WHERE id=?", (sid,))
    if not s:
        return err("NOT_FOUND", "Not found", 404)
    f = _shift_fields(body(), s)
    if db.q1("SELECT 1 FROM shifts WHERE name=? COLLATE NOCASE AND id<>?", (f["name"], sid)):
        return err("DUPLICATE", "A shift with this name already exists.", 409)
    db.x("UPDATE shifts SET name=?,start_time=?,end_time=?,grace_minutes=?,early_departure_minutes=?,overtime_enabled=?,overtime_after_minutes=?,workdays=?,active=? WHERE id=?",
         (f["name"], f["start_time"], f["end_time"], f["grace_minutes"], f["early_departure_minutes"], f["overtime_enabled"], f["overtime_after_minutes"], f["workdays"], f["active"], sid))
    audit(g.user["id"], "SHIFT_UPDATED", "shift", sid, {"before": _shift_json(s), "after": f}, client_ip())
    return jsonify({"ok": True})


@bp.delete("/api/shifts/<int:sid>")
@login_required("admin", "manager", perm="manage_shifts")
def shift_delete(sid):
    if db.q1("SELECT 1 FROM attendance WHERE shift_id=?", (sid,)):
        return err("IN_USE", "This shift has attendance history. Deactivate it instead.", 409)
    db.x("DELETE FROM employee_shifts WHERE shift_id=?", (sid,))
    db.x("DELETE FROM department_shifts WHERE shift_id=?", (sid,))
    db.x("DELETE FROM shifts WHERE id=?", (sid,))
    audit(g.user["id"], "SHIFT_DELETED", "shift", sid, None, client_ip())
    return jsonify({"ok": True})


def _set_employee_shifts(uid, ids):
    db.x("DELETE FROM employee_shifts WHERE user_id=?", (uid,))
    for sid in {int(x) for x in ids}:
        if db.q1("SELECT 1 FROM shifts WHERE id=?", (sid,)):
            db.x("INSERT INTO employee_shifts(user_id,shift_id) VALUES(?,?)", (uid, sid))


@bp.put("/api/employees/<int:uid>/shifts")
@login_required("admin", "manager", perm="manage_shifts")
def employee_shifts(uid):
    u = _emp_or_404(uid)
    if not u:
        return err("NOT_FOUND", "Not found", 404)
    ids = body().get("shift_ids", [])
    _set_employee_shifts(uid, ids)
    audit(g.user["id"], "EMPLOYEE_SHIFTS_SET", "user", uid, {"shift_ids": ids}, client_ip())
    return jsonify({"ok": True})


# ================================================================= employees
def _emp_row(u):
    j = user_public(u)
    j["last_attendance"] = None
    return j


@bp.get("/api/employees")
@login_required("manager", "admin")
def employees_list():
    q = (request.args.get("q") or "").strip().lower()
    dept = request.args.get("department_id", type=int)
    ids = core.narrow(g.user)
    rows = core.employees(active_only=False, dept_id=dept, user_ids=ids)
    out = []
    for u in rows:
        if q and q not in (u["full_name"] + " " + u["employee_code"] + " " + (u["email"] or "")).lower():
            continue
        out.append(user_public(u))
    return jsonify({"items": out})


def _validate_person(d, uid=None, role="employee"):
    out = {}
    if "full_name" in d:
        out["full_name"] = clean_text(d["full_name"], 100)
        if len(out["full_name"]) < 2:
            raise ValueError("Full name is required")
    if "email" in d:
        e = clean_text(d["email"], 120).lower() or None
        if e and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", e):
            raise ValueError("Invalid email")
        if e and db.q1("SELECT 1 FROM users WHERE lower(email)=? AND id<>?", (e, uid or -1)):
            raise ValueError("This email is already used")
        out["email"] = e
    if "phone" in d:
        out["phone"] = clean_text(d["phone"], 30) or None
    if "department_id" in d:
        did = d["department_id"] or None
        if did and not db.q1("SELECT 1 FROM departments WHERE id=?", (int(did),)):
            raise ValueError("Unknown department")
        out["department_id"] = int(did) if did else None
    if "job_title" in d:
        out["job_title"] = clean_text(d["job_title"], 80) or None
    if "manager_id" in d:
        mid = d["manager_id"] or None
        if mid and not db.q1("SELECT 1 FROM users WHERE id=? AND role='manager' AND active=1", (int(mid),)):
            raise ValueError("Unknown manager")
        out["manager_id"] = int(mid) if mid else None
    return out


@bp.post("/api/employees")
@login_required("admin", "manager", perm="manage_employees")
def employee_create():
    d = body()
    need(d, "employee_code", "full_name", "password")
    code = str(d["employee_code"]).strip()
    if not CODE_RE.match(code):
        raise ValueError("Employee ID: 2-32 letters, digits, . _ -")
    username = str(d.get("username") or code).strip()
    if not CODE_RE.match(username):
        raise ValueError("Username: 2-32 letters, digits, . _ -")
    if db.q1("SELECT 1 FROM users WHERE upper(employee_code)=upper(?) OR username=? COLLATE NOCASE", (code, username)):
        return err("DUPLICATE", "Employee ID or username already exists.", 409)
    probs = security.password_problems(d["password"])
    if probs:
        raise ValueError("Password needs: " + ", ".join(probs))
    f = _validate_person(d)
    if g.user["role"] == "manager" and not f.get("manager_id") and core.scope_ids(g.user) is not None:
        f["manager_id"] = g.user["id"]  # a scoped manager can only add people to their own team
    now = _now()
    cur = db.x("INSERT INTO users(employee_code,username,full_name,email,phone,role,department_id,job_title,manager_id,password_hash,must_change_password,created_at,updated_at) "
               "VALUES(?,?,?,?,?,'employee',?,?,?,?,1,?,?)",
               (code, username, f["full_name"], f.get("email"), f.get("phone"), f.get("department_id"), f.get("job_title"), f.get("manager_id"),
                security.hash_password(d["password"]), now, now))
    if d.get("shift_ids"):
        _set_employee_shifts(cur.lastrowid, d["shift_ids"])
    audit(g.user["id"], "EMPLOYEE_CREATED", "user", cur.lastrowid, {"code": code, "name": f["full_name"]}, client_ip())
    return jsonify({"id": cur.lastrowid}), 201


@bp.get("/api/employees/<int:uid>")
@login_required("manager", "admin")
def employee_get(uid):
    u = _emp_or_404(uid)
    if not u:
        return err("NOT_FOUND", "Not found", 404)
    j = user_public(u)
    j["consent_history"] = [dict(r) for r in db.q("SELECT policy_version,granted_at,withdrawn_at,method FROM biometric_consents WHERE user_id=? ORDER BY id DESC", (uid,))]
    return jsonify(j)


@bp.put("/api/employees/<int:uid>")
@login_required("admin", "manager", perm="manage_employees")
def employee_update(uid):
    u = _emp_or_404(uid)
    if not u:
        return err("NOT_FOUND", "Not found", 404)
    d = body()
    f = _validate_person(d, uid)
    if "active" in d:
        f["active"] = 1 if d["active"] else 0
    if g.user["role"] == "manager" and "manager_id" in f and core.scope_ids(g.user) is not None and f["manager_id"] != g.user["id"]:
        raise ValueError("You can only keep employees in your own team")
    if f:
        sets = ",".join(f"{k}=?" for k in f)
        db.x(f"UPDATE users SET {sets}, updated_at=? WHERE id=?", (*f.values(), _now(), uid))
        if f.get("active") == 0:
            security.revoke_user_sessions(uid)
            faceflow.invalidate_cache()
    if "shift_ids" in d:
        _set_employee_shifts(uid, d["shift_ids"])
    audit(g.user["id"], "EMPLOYEE_UPDATED", "user", uid, {k: v for k, v in d.items() if k != "password"}, client_ip())
    return jsonify({"ok": True})


@bp.get("/api/users/<int:uid>/photo")
@login_required()
def photo_get(uid):
    if g.user["id"] != uid:
        u = db.q1("SELECT role FROM users WHERE id=?", (uid,))
        if not u or g.user["role"] == "employee" or (u["role"] == "employee" and not core.in_scope(g.user, uid)):
            return err("NOT_FOUND", "Not found", 404)
    r = db.q1("SELECT * FROM user_photos WHERE user_id=?", (uid,))
    if not r:
        return err("NOT_FOUND", "No photo", 404)
    return Response(r["data"], mimetype=r["mime"], headers={"Cache-Control": "private, max-age=60"})


def save_photo(uid, data_url):
    m = re.match(r"^data:(image/(?:jpeg|png|webp));base64,(.+)$", data_url or "", re.S)
    if not m:
        raise ValueError("Photo must be a JPEG, PNG or WebP image")
    raw = faceflow.b64_to_bytes(m.group(2))
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("Photo is larger than 2 MB")
    db.x("INSERT INTO user_photos(user_id,mime,data,updated_at) VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET mime=excluded.mime,data=excluded.data,updated_at=excluded.updated_at",
         (uid, m.group(1), raw, _now()))


@bp.put("/api/employees/<int:uid>/photo")
@login_required("admin", "manager", perm="manage_employees")
def employee_photo(uid):
    if not _emp_or_404(uid):
        return err("NOT_FOUND", "Not found", 404)
    save_photo(uid, body().get("photo"))
    audit(g.user["id"], "PHOTO_SET", "user", uid, None, client_ip())
    return jsonify({"ok": True})


# ================================================================= managers (admin)
@bp.get("/api/managers")
@login_required("admin")
def managers_list():
    return jsonify({"items": [user_public(u) | {"employees": db.q1("SELECT COUNT(*) n FROM users WHERE manager_id=? AND role='employee'", (u["id"],))["n"]}
                              for u in db.q("SELECT * FROM users WHERE role='manager' ORDER BY full_name")]})


def _apply_manager_fields(uid, d):
    sets, args = [], []
    if "permissions" in d:
        perms = [p for p in d["permissions"] if p in core.PERMS]
        sets.append("permissions=?")
        args.append(json.dumps(sorted(set(perms))))
    if "scope_all" in d:
        sets.append("scope_all=?")
        args.append(1 if d["scope_all"] else 0)
    if sets:
        db.x(f"UPDATE users SET {','.join(sets)} WHERE id=?", (*args, uid))
    if "department_ids" in d:
        db.x("DELETE FROM manager_departments WHERE manager_id=?", (uid,))
        for did in {int(x) for x in d["department_ids"]}:
            if db.q1("SELECT 1 FROM departments WHERE id=?", (did,)):
                db.x("INSERT INTO manager_departments(manager_id,department_id) VALUES(?,?)", (uid, did))


@bp.post("/api/managers")
@login_required("admin")
def manager_create():
    d = body()
    need(d, "employee_code", "full_name", "password")
    code = str(d["employee_code"]).strip()
    username = str(d.get("username") or code).strip()
    if not CODE_RE.match(code) or not CODE_RE.match(username):
        raise ValueError("ID / username: 2-32 letters, digits, . _ -")
    if db.q1("SELECT 1 FROM users WHERE upper(employee_code)=upper(?) OR username=? COLLATE NOCASE", (code, username)):
        return err("DUPLICATE", "ID or username already exists.", 409)
    probs = security.password_problems(d["password"])
    if probs:
        raise ValueError("Password needs: " + ", ".join(probs))
    f = _validate_person(d)
    now = _now()
    cur = db.x("INSERT INTO users(employee_code,username,full_name,email,phone,role,department_id,job_title,password_hash,must_change_password,created_at,updated_at) "
               "VALUES(?,?,?,?,?,'manager',?,?,?,1,?,?)",
               (code, username, f["full_name"], f.get("email"), f.get("phone"), f.get("department_id"), f.get("job_title"), security.hash_password(d["password"]), now, now))
    _apply_manager_fields(cur.lastrowid, d)
    audit(g.user["id"], "MANAGER_CREATED", "user", cur.lastrowid, {"code": code, "permissions": d.get("permissions", [])}, client_ip())
    return jsonify({"id": cur.lastrowid}), 201


@bp.put("/api/managers/<int:uid>")
@login_required("admin")
def manager_update(uid):
    u = db.q1("SELECT * FROM users WHERE id=? AND role='manager'", (uid,))
    if not u:
        return err("NOT_FOUND", "Not found", 404)
    d = body()
    f = _validate_person(d, uid)
    if "active" in d:
        f["active"] = 1 if d["active"] else 0
    if f:
        db.x(f"UPDATE users SET {','.join(k + '=?' for k in f)}, updated_at=? WHERE id=?", (*f.values(), _now(), uid))
        if f.get("active") == 0:
            security.revoke_user_sessions(uid)
    _apply_manager_fields(uid, d)
    if d.get("active") is False or any(k in d for k in ("permissions", "scope_all", "department_ids")):
        security.revoke_user_sessions(uid) if d.get("active") is False else None
    audit(g.user["id"], "MANAGER_UPDATED", "user", uid, d, client_ip())
    return jsonify({"ok": True})


# ================================================================= biometric consent + supervised enrolment
@bp.post("/api/me/consent")
@login_required("employee")
def consent_self():
    d = body()
    if d.get("withdraw"):
        db.x("UPDATE biometric_consents SET withdrawn_at=? WHERE user_id=? AND withdrawn_at IS NULL", (_now(), g.user["id"]))
        faceflow.delete_templates(g.user["id"], g.user["id"], "consent withdrawn by employee")
        audit(g.user["id"], "CONSENT_WITHDRAWN", "user", g.user["id"], None, client_ip())
        return jsonify({"ok": True})
    if not d.get("agree"):
        raise ValueError("Consent must be given explicitly")
    if not faceflow.has_consent(g.user["id"]):
        db.x("INSERT INTO biometric_consents(user_id,policy_version,granted_at,method,ip) VALUES(?,?,?,'SELF',?)", (g.user["id"], POLICY_VERSION, _now(), client_ip()))
        audit(g.user["id"], "CONSENT_GRANTED", "user", g.user["id"], {"policy": POLICY_VERSION}, client_ip())
    return jsonify({"ok": True})


@bp.post("/api/employees/<int:uid>/consent")
@login_required("admin", "manager", perm="enroll_faces")
def consent_record(uid):
    """Written/in-person consent recorded by the person doing the enrolment."""
    if not _emp_or_404(uid):
        return err("NOT_FOUND", "Not found", 404)
    if not body().get("agree"):
        raise ValueError("Confirm that the employee gave consent")
    if not faceflow.has_consent(uid):
        db.x("INSERT INTO biometric_consents(user_id,policy_version,granted_at,method,recorded_by,ip) VALUES(?,?,?,'ASSISTED',?,?)",
             (uid, POLICY_VERSION, _now(), g.user["id"], client_ip()))
        audit(g.user["id"], "CONSENT_RECORDED", "user", uid, {"policy": POLICY_VERSION}, client_ip())
    return jsonify({"ok": True})


@bp.post("/api/face/analyze")
@login_required()
def face_analyze():
    d = body()
    need(d, "image")
    if not security.limiter.allow(f"analyze:{g.user['id']}", 600, 60):
        return err("RATE_LIMIT", "Too many frames.", 429)
    return jsonify(faceflow.analyze_live(d["image"]))


def _enroll_target(uid):
    """Employees enrol themselves only when the company allows it; otherwise staff do it, supervised."""
    if g.user["role"] == "employee":
        if uid != g.user["id"] or core.setting("allow_self_enrollment") != "1":
            return None
        return g.user
    if not core.has_perm(g.user, "enroll_faces"):
        return None
    return _emp_or_404(uid)


@bp.post("/api/employees/<int:uid>/enroll/challenge")
@login_required()
def enroll_challenge(uid):
    u = _enroll_target(uid)
    if not u:
        return err("FORBIDDEN", "Face enrolment is not permitted for you here.", 403)
    if not faceflow.has_consent(uid):
        return err("NO_CONSENT", "Biometric consent has not been recorded for this employee.", 403)
    return jsonify(faceflow.new_challenge(uid, "ENROLL"))


@bp.post("/api/employees/<int:uid>/enroll")
@login_required()
def enroll_submit(uid):
    u = _enroll_target(uid)
    if not u:
        return err("FORBIDDEN", "Face enrolment is not permitted for you here.", 403)
    d = body()
    need(d, "challenge_id", "frames")
    faceflow.enroll(u, d["challenge_id"], d["frames"], g.user)
    return jsonify({"ok": True, "face_enrolled": True})


@bp.delete("/api/employees/<int:uid>/face")
@login_required("admin", "manager", perm="enroll_faces")
def face_delete(uid):
    if not _emp_or_404(uid):
        return err("NOT_FOUND", "Not found", 404)
    faceflow.delete_templates(uid, g.user["id"], body().get("reason") or "removed by staff")
    return jsonify({"ok": True})
