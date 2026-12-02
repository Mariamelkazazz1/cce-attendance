"""Core domain logic: time, settings, audit, scope/permissions, notifications, shift-based attendance engine, leave."""
import json
import os
import queue
import smtplib
import threading
from datetime import datetime, date, timedelta, timezone
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from . import db

# ---------------------------------------------------------------- settings
DEFAULTS = {
    "company_name": "Cooperative Consulting Engineers",
    "company_address": "", "company_phone": "", "company_email": "", "public_url": "",
    "timezone": "Africa/Cairo",
    "min_checkout_gap_minutes": "10",        # a 2nd scan sooner than this is rejected as a duplicate
    "auto_break_minutes": "0",               # deducted when worked > 6h (0 = off)
    "early_checkin_window_minutes": "180",   # how long before a shift starts a scan counts as that shift's check-in
    "missing_checkout_after_hours": "4",     # open record this long after shift end = missing check-out
    "max_open_hours": "20",                  # open record without a shift older than this = missing check-out
    "allow_outside_shift": "1",              # 1 = scans outside every shift window are recorded (no lateness), 0 = rejected
    "session_idle_minutes": "60",
    "require_company_network": "0",          # 1 = station requests must come from an active company network (CIDR)
    "allow_self_enrollment": "0",            # 1 = employees may enrol their own face from the employee portal
    "match_threshold": "0.40", "match_margin": "0.05", "consistency_threshold": "0.30",
    "yaw_turn_threshold": "0.18", "yaw_center_max": "0.12", "min_face_width": "0.18",
    "min_detection_score": "0.90", "min_sharpness": "30", "challenge_ttl_seconds": "60",
    "min_challenge_seconds": "1.5", "pad_threshold": "0.70",
    "failed_alert_after": "3",               # repeated failed scans on one station within 10 min -> alert admins
    "retention_inactive_template_days": "30",
    "retention_recognition_days": "90",
    "retention_security_days": "365",
    "backup_auto": "1", "backup_keep": "14",
}
TEXT_KEYS = {"company_name", "company_address", "company_phone", "company_email", "public_url", "timezone"}
PERMS = ["manage_employees", "enroll_faces", "manage_shifts", "approve_requests", "view_reports"]


def setting(key):
    r = db.q1("SELECT value FROM settings WHERE key=?", (key,))
    return r["value"] if r else DEFAULTS[key]


def setting_f(key):
    return float(setting(key))


def setting_i(key):
    return int(float(setting(key)))


def all_settings():
    out = dict(DEFAULTS)
    for r in db.q("SELECT key,value FROM settings"):
        if r["key"] in DEFAULTS:
            out[r["key"]] = r["value"]
    return out


def set_setting(key, value, actor_id):
    if key not in DEFAULTS:
        raise ValueError(f"unknown setting {key}")
    value = str(value).strip()
    if key == "timezone":
        ZoneInfo(value)
    elif key not in TEXT_KEYS:
        float(value)
    if key in TEXT_KEYS and len(value) > 200:
        raise ValueError("Text too long")
    db.x("INSERT INTO settings(key,value,updated_by,updated_at) VALUES(?,?,?,?) "
         "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
         (key, value, actor_id, iso(utcnow())))


# ---------------------------------------------------------------- time (server-generated, one company timezone)
def utcnow():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc) if s else None


def tz():
    return ZoneInfo(setting("timezone"))


def local(dt):
    return dt.astimezone(tz())


def local_date_str(dt):
    return local(dt).strftime("%Y-%m-%d")


def hhmm(s):
    h, m = s.split(":")
    return int(h), int(m)


def at(day: date, hm: str, tzinfo=None):
    h, m = hhmm(hm)
    return datetime(day.year, day.month, day.day, h, m, tzinfo=tzinfo or tz())


# ---------------------------------------------------------------- defaults
def ensure_defaults():
    now = iso(utcnow())
    if not db.q1("SELECT 1 FROM shifts LIMIT 1"):
        db.x("INSERT INTO shifts(name,start_time,end_time,grace_minutes,created_at) VALUES(?,?,?,?,?)", ("Standard", "09:00", "17:00", 15, now))
    if not db.q1("SELECT 1 FROM departments LIMIT 1"):
        db.x("INSERT INTO departments(name,created_at) VALUES(?,?)", ("General", now))
    if not db.q1("SELECT 1 FROM leave_types LIMIT 1"):
        for n, paid, days in (("Annual Leave", 1, 21), ("Sick Leave", 1, 15), ("Emergency Leave", 1, 6), ("Unpaid Leave", 0, None)):
            db.x("INSERT INTO leave_types(name,paid,annual_days,created_at) VALUES(?,?,?,?)", (n, paid, days, now))
    if not db.q1("SELECT 1 FROM job_titles LIMIT 1"):
        for n in ("Engineer", "Senior Engineer", "Project Manager", "Accountant", "Administrative Assistant"):
            db.x("INSERT INTO job_titles(name,created_at) VALUES(?,?)", (n, now))


# ---------------------------------------------------------------- audit and security events
def audit(actor_id, action, target_type=None, target_id=None, detail=None, ip=None):
    db.x("INSERT INTO audit_logs(actor_id,action,target_type,target_id,detail_json,ip,created_at) VALUES(?,?,?,?,?,?,?)",
         (actor_id, action, target_type, None if target_id is None else str(target_id),
          json.dumps(detail, default=str) if detail is not None else None, ip, iso(utcnow())))


def security_event(kind, user_id=None, detail=None, ip=None, device_id=None):
    db.x("INSERT INTO security_events(kind,user_id,device_id,detail_json,ip,created_at) VALUES(?,?,?,?,?,?)",
         (kind, user_id, device_id, json.dumps(detail, default=str) if detail is not None else None, ip, iso(utcnow())))


# ---------------------------------------------------------------- scope and permissions (managers see only their people)
def has_perm(user, perm):
    if user["role"] == "admin":
        return True
    if user["role"] != "manager":
        return False
    try:
        return perm in json.loads(user["permissions"] or "[]")
    except ValueError:
        return False


def scope_ids(user):
    """None = every employee (admin or explicitly authorised manager); otherwise the set of employee ids."""
    if user["role"] == "admin" or user["scope_all"]:
        return None
    uid = user["id"]
    return {r["id"] for r in db.q(
        "SELECT id FROM users WHERE role='employee' AND (manager_id=? OR department_id IN (SELECT department_id FROM manager_departments WHERE manager_id=?))", (uid, uid))}


def in_scope(user, emp_id):
    s = scope_ids(user)
    return s is None or emp_id in s


def narrow(user, requested=None):
    """Combine the caller's scope with an optional requested id list -> None (all) or a list (maybe empty)."""
    s = scope_ids(user)
    if requested is not None:
        requested = set(requested)
        return list(requested if s is None else requested & s)
    return None if s is None else list(s)


# ---------------------------------------------------------------- notifications (DB is the source of truth; SSE wakes streams)
class Hub:
    def __init__(self):
        self.lock = threading.Lock()
        self.subs = {}

    def subscribe(self, uid):
        qu = queue.Queue()
        with self.lock:
            self.subs.setdefault(uid, set()).add(qu)
        return qu

    def unsubscribe(self, uid, qu):
        with self.lock:
            self.subs.get(uid, set()).discard(qu)

    def wake(self, uid):
        with self.lock:
            for qu in list(self.subs.get(uid, ())):
                qu.put(1)


hub = Hub()

PREF_FOR_KIND = {"CHECK_IN": "notify_checkin", "CHECK_OUT": "notify_checkout", "LATE": "notify_late", "FAILED_VERIFICATION": "notify_failed",
                 "SUSPICIOUS_FAILURES": "notify_failed", "LEAVE_REQUEST": "notify_requests", "CORRECTION_REQUEST": "notify_requests"}
TITLES = {"CHECK_IN": "NEW EMPLOYEE ATTENDANCE", "CHECK_OUT": "EMPLOYEE CHECK-OUT", "LATE": "LATE ARRIVAL",
          "FAILED_VERIFICATION": "FAILED VERIFICATION ATTEMPTS", "SUSPICIOUS_FAILURES": "REPEATED FAILED SCANS",
          "LEAVE_REQUEST": "NEW LEAVE REQUEST", "CORRECTION_REQUEST": "ATTENDANCE CORRECTION REQUEST",
          "LEAVE_DECIDED": "LEAVE REQUEST UPDATED", "CORRECTION_DECIDED": "CORRECTION REQUEST UPDATED",
          "MY_CHECK_IN": "CHECK-IN RECORDED", "MY_CHECK_OUT": "CHECK-OUT RECORDED"}


def get_prefs(uid):
    r = db.q1("SELECT * FROM user_prefs WHERE user_id=?", (uid,))
    if not r:
        db.x("INSERT OR IGNORE INTO user_prefs(user_id) VALUES(?)", (uid,))
        r = db.q1("SELECT * FROM user_prefs WHERE user_id=?", (uid,))
    return dict(r)


def recipients_for(subject):
    """Managers authorised for this employee: assigned manager, department managers, explicitly all-access managers.
    If there is none, active admins receive the alert so it is never dropped."""
    mgrs = db.q("SELECT * FROM users WHERE role='manager' AND active=1 AND (id=? OR scope_all=1 OR id IN "
                "(SELECT manager_id FROM manager_departments WHERE department_id=?))", (subject["manager_id"] or -1, subject["department_id"] or -1))
    return mgrs or db.q("SELECT * FROM users WHERE role='admin' AND active=1")


def fmt_body(subject, att, kind, extra=None):
    dept = db.q1("SELECT name FROM departments WHERE id=?", (subject["department_id"],)) if subject["department_id"] else None
    now_l = local(utcnow())
    body = {"employee_name": subject["full_name"], "employee_code": subject["employee_code"], "email": subject["email"],
            "department": dept["name"] if dept else "-", "date": now_l.strftime("%d %B %Y"), "attendance_status": None, "verification": "SUCCESSFUL"}
    if att is not None:
        body["attendance_status"] = "LATE" if att["status"] == "LATE" else "PRESENT"
        if att["check_in_at"]:
            body["check_in_time"] = local(parse_iso(att["check_in_at"])).strftime("%I:%M %p")
        if kind == "CHECK_OUT" and att["check_out_at"]:
            body["check_out_time"] = local(parse_iso(att["check_out_at"])).strftime("%I:%M %p")
            body["worked_minutes"] = att["worked_minutes"]
        if att["late_minutes"]:
            body["late_minutes"] = att["late_minutes"]
        sh = db.q1("SELECT name FROM shifts WHERE id=?", (att["shift_id"],)) if att["shift_id"] else None
        if sh:
            body["shift"] = sh["name"]
    if extra:
        body.update(extra)
    return body


def _insert_notification(rcp_id, kind, subject_id, att_id, title, body, ref=None):
    cur = db.x("INSERT INTO notifications(recipient_id,kind,subject_user_id,attendance_id,ref_type,ref_id,title,body_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
               (rcp_id, kind, subject_id, att_id, ref[0] if ref else None, ref[1] if ref else None, title, json.dumps(body), iso(utcnow())))
    hub.wake(rcp_id)
    return cur.lastrowid


def _maybe_email(rcp, prefs, title, body):
    if prefs.get("email_enabled") and rcp["email"]:
        threading.Thread(target=_send_email, args=(rcp["email"], title, body), daemon=True).start()


def notify(kind, subject, att=None, extra=None, ref=None):
    """Attendance / request event -> every authorised manager (respecting their preferences)."""
    body = fmt_body(subject, att, kind, extra)
    ids = []
    for rcp in recipients_for(subject):
        prefs = get_prefs(rcp["id"])
        pk = PREF_FOR_KIND.get(kind)
        if pk and not prefs[pk]:
            continue
        ids.append(_insert_notification(rcp["id"], kind, subject["id"], att["id"] if att is not None else None, TITLES[kind], body, ref))
        _maybe_email(rcp, prefs, TITLES[kind], body)
    return ids


def notify_user(user_id, kind, body, subject_id=None, att_id=None, ref=None):
    """Direct notification to one person (employee confirmations, request decisions)."""
    return _insert_notification(user_id, kind, subject_id, att_id, TITLES[kind], body, ref)


def notify_admins(kind, body):
    for a in db.q("SELECT * FROM users WHERE role='admin' AND active=1"):
        prefs = get_prefs(a["id"])
        if PREF_FOR_KIND.get(kind) and not prefs[PREF_FOR_KIND[kind]]:
            continue
        _insert_notification(a["id"], kind, None, None, TITLES[kind], body)
        _maybe_email(a, prefs, TITLES[kind], body)


def send_email(to, subject, text):
    host = os.environ.get("CCE_SMTP_HOST")
    if not host:
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("CCE_SMTP_FROM", "no-reply@localhost")
    msg["To"] = to
    msg.set_content(text)
    with smtplib.SMTP(host, int(os.environ.get("CCE_SMTP_PORT", "587")), timeout=15) as s:
        if os.environ.get("CCE_SMTP_TLS", "1") == "1":
            s.starttls()
        if os.environ.get("CCE_SMTP_USER"):
            s.login(os.environ["CCE_SMTP_USER"], os.environ.get("CCE_SMTP_PASSWORD", ""))
        s.send_message(msg)
    return True


def _send_email(to, title, body):
    try:
        send_email(to, f"C.C.E - {title}", "\n".join(f"{k.replace('_', ' ').title()}: {v}" for k, v in body.items() if v is not None))
    except Exception as e:
        try:
            audit(None, "EMAIL_FAILED", "notification", None, {"to": to, "error": str(e)[:200]})
        except Exception:
            pass


# ---------------------------------------------------------------- shifts
def workdays_of(shift):
    return {int(x) for x in shift["workdays"].split(",") if x != ""}


def is_overnight(shift):
    return shift["end_time"] <= shift["start_time"]


def instance(shift, day: date):
    """(start, end) datetimes of this shift when it starts on `day`; overnight shifts end the next calendar day."""
    start = at(day, shift["start_time"])
    end = at(day + timedelta(days=1) if is_overnight(shift) else day, shift["end_time"])
    return start, end


def shift_by_id(sid):
    return db.q1("SELECT * FROM shifts WHERE id=?", (sid,)) if sid else None


def effective_shifts(user):
    """Explicit employee shifts, else department shifts, else the first active shift."""
    rows = db.q("SELECT s.* FROM shifts s JOIN employee_shifts es ON es.shift_id=s.id WHERE es.user_id=? AND s.active=1 ORDER BY s.start_time", (user["id"],))
    if not rows and user["department_id"]:
        rows = db.q("SELECT s.* FROM shifts s JOIN department_shifts ds ON ds.shift_id=s.id WHERE ds.department_id=? AND s.active=1 ORDER BY s.start_time", (user["department_id"],))
    if not rows:
        rows = db.q("SELECT * FROM shifts WHERE active=1 ORDER BY id LIMIT 1")
    return rows


def shift_ids_for(user_id):
    return [r["shift_id"] for r in db.q("SELECT shift_id FROM employee_shifts WHERE user_id=?", (user_id,))]


# ---------------------------------------------------------------- attendance engine
class ScanRejected(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def _minutes(a, b):
    return int((a - b).total_seconds() // 60)


def compute_checkout(att, shift, cin, cout):
    """worked / overtime / early-leave minutes for a record, using its shift's rules."""
    worked = _minutes(cout, cin)
    brk = setting_i("auto_break_minutes")
    if brk and worked > 360:
        worked -= brk
    ot = early = 0
    if shift is not None:
        day = date.fromisoformat(att["work_date"])
        _, end = instance(shift, day)
        end_u = end.astimezone(timezone.utc)
        over = _minutes(cout, end_u)
        if shift["overtime_enabled"] and over >= shift["overtime_after_minutes"]:
            ot = over
        left_early = _minutes(end_u, cout)
        if left_early >= max(1, shift["early_departure_minutes"]):
            early = left_early
    return max(0, worked), ot, early


def _stale_open(att, now):
    """An open record whose shift ended long ago (or that has been open far too long) counts as a missing check-out."""
    cin = parse_iso(att["check_in_at"])
    if att["shift_id"]:
        sh = shift_by_id(att["shift_id"])
        if sh:
            _, end = instance(sh, date.fromisoformat(att["work_date"]))
            return now > end.astimezone(timezone.utc) + timedelta(hours=setting_f("missing_checkout_after_hours"))
    return (now - cin) > timedelta(hours=setting_f("max_open_hours"))


def record_scan(user, score, device_id=None, method="FACE"):
    """Apply attendance rules for a VERIFIED identity. Server timestamp, company timezone, atomic.
    Returns (attendance_row, kind) with kind CHECK_IN or CHECK_OUT."""
    now = utcnow()
    now_l = local(now)
    c = db.conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        open_ = c.execute("SELECT * FROM attendance WHERE user_id=? AND check_in_at IS NOT NULL AND check_out_at IS NULL "
                          "AND status IN ('PRESENT','LATE') ORDER BY check_in_at DESC LIMIT 1", (user["id"],)).fetchone()
        stale = bool(open_) and _stale_open(open_, now)
        if open_ is not None and not stale:
            cin = parse_iso(open_["check_in_at"])
            gap = (now - cin).total_seconds() / 60
            if gap < setting_i("min_checkout_gap_minutes"):
                raise ScanRejected("TOO_SOON", f"Already checked in {int(gap)} min ago. Check-out opens after {setting_i('min_checkout_gap_minutes')} minutes.")
            worked, ot, early = compute_checkout(open_, shift_by_id(open_["shift_id"]), cin, now)
            c.execute("UPDATE attendance SET check_out_at=?,check_out_method=?,check_out_score=?,check_out_device_id=?,worked_minutes=?,overtime_minutes=?,"
                      "early_leave_minutes=?,updated_at=? WHERE id=?", (iso(now), method, score, device_id, worked, ot, early, iso(now), open_["id"]))
            kind, att_id = "CHECK_OUT", open_["id"]
        else:
            window = timedelta(minutes=setting_i("early_checkin_window_minutes"))
            best, any_done, locked = None, False, False
            for sh in effective_shifts(user):
                wd = workdays_of(sh)
                for d in (now_l.date() - timedelta(days=1), now_l.date(), now_l.date() + timedelta(days=1)):
                    if d.weekday() not in wd:
                        continue
                    start, end = instance(sh, d)
                    if not (start - window <= now_l <= end):
                        continue
                    ex = c.execute("SELECT * FROM attendance WHERE user_id=? AND shift_id=? AND work_date=?", (user["id"], sh["id"], d.isoformat())).fetchone()
                    if ex is not None:
                        if ex["check_in_at"] is None:
                            locked = True
                        else:
                            any_done = True
                        continue
                    if best is None or start < best[2]:
                        best = (sh, d, start)
            if best is None:
                if stale:
                    raise ScanRejected("MISSING_CHECKOUT", "Your previous check-out is missing. Ask your manager to correct it, then scan again.")
                if locked:
                    raise ScanRejected("DAY_LOCKED", "This day was marked by a manager; ask them to correct it.")
                if any_done:
                    raise ScanRejected("ALREADY_COMPLETE", "You have already checked in and out for this shift.")
                if not setting_i("allow_outside_shift"):
                    raise ScanRejected("NO_SHIFT", "There is no active shift for you right now.")
                sid, wd_str, late_min, is_late = 0, now_l.strftime("%Y-%m-%d"), 0, False
            else:
                sh, d, start = best
                sid, wd_str = sh["id"], d.isoformat()
                late_min = max(0, _minutes(now_l, start))
                is_late = late_min > sh["grace_minutes"]
            cur = c.execute("INSERT INTO attendance(user_id,shift_id,work_date,check_in_at,check_in_method,check_in_score,check_in_device_id,status,late_minutes,created_at,updated_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (user["id"], sid, wd_str, iso(now), method, score, device_id,
                                                              "LATE" if is_late else "PRESENT", late_min if is_late else 0, iso(now), iso(now)))
            kind, att_id = "CHECK_IN", cur.lastrowid
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return db.q1("SELECT * FROM attendance WHERE id=?", (att_id,)), kind


def recompute(user, att):
    """Re-derive late / worked / overtime / early-leave for a (manually edited) record from stored times and its shift."""
    if att["status"] in ("ABSENT", "ON_LEAVE") or not att["check_in_at"]:
        return 0, 0, 0, 0, att["status"]
    cin = parse_iso(att["check_in_at"])
    sh = shift_by_id(att["shift_id"])
    late, status = 0, att["status"]
    if sh:
        start, _ = instance(sh, date.fromisoformat(att["work_date"]))
        raw = max(0, _minutes(local(cin), start))
        is_late = raw > sh["grace_minutes"]
        late = raw if is_late else 0
        if status in ("PRESENT", "LATE"):
            status = "LATE" if is_late else "PRESENT"
    worked = ot = early = 0
    if att["check_out_at"]:
        worked, ot, early = compute_checkout(att, sh, cin, parse_iso(att["check_out_at"]))
    return late, worked, ot, early, status


def _snapshot(a):
    return {k: a[k] for k in ("check_in_at", "check_out_at", "status", "late_minutes", "worked_minutes", "overtime_minutes", "early_leave_minutes")}


def apply_manual(actor_id, user, day: date, shift_id, check_in, check_out, status, reason, request_id=None):
    """Create or correct a day record. The original values, the actor and the reason are preserved in attendance_corrections.
    check_in / check_out are 'HH:MM' company-time strings or None. Returns (attendance_row, original_snapshot)."""
    if status not in ("PRESENT", "LATE", "ABSENT", "ON_LEAVE"):
        raise ValueError("Bad status")
    sh = shift_by_id(shift_id) if shift_id else None
    if shift_id and not sh:
        raise ValueError("Unknown shift")
    if status in ("ABSENT", "ON_LEAVE"):
        check_in = check_out = None
    if check_out and not check_in:
        raise ValueError("Check-out requires check-in")
    cin = cout = None
    if check_in:
        cin_dt = at(day, check_in)
        cin = iso(cin_dt)
        if check_out:
            cout_dt = at(day, check_out)
            if cout_dt <= cin_dt:
                cout_dt += timedelta(days=1)  # overnight / after-midnight check-out
                if (sh is not None and not is_overnight(sh)) or cout_dt - cin_dt > timedelta(hours=20):
                    raise ValueError("Check-out must be after check-in")
            cout = iso(cout_dt)
    now = iso(utcnow())
    c = db.conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        a = c.execute("SELECT * FROM attendance WHERE user_id=? AND shift_id=? AND work_date=?", (user["id"], shift_id or 0, day.isoformat())).fetchone()
        original = _snapshot(a) if a else None
        if a is None:
            c.execute("INSERT INTO attendance(user_id,shift_id,work_date,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                      (user["id"], shift_id or 0, day.isoformat(), status, now, now))
            a = c.execute("SELECT * FROM attendance WHERE user_id=? AND shift_id=? AND work_date=?", (user["id"], shift_id or 0, day.isoformat())).fetchone()
        c.execute("UPDATE attendance SET check_in_at=?,check_out_at=?,status=?,check_in_method=?,check_out_method=?,updated_at=? WHERE id=?",
                  (cin, cout, status, "MANUAL" if cin else None, "MANUAL" if cout else None, now, a["id"]))
        a = c.execute("SELECT * FROM attendance WHERE id=?", (a["id"],)).fetchone()
        late, worked, ot, early, st2 = recompute(user, a)
        c.execute("UPDATE attendance SET late_minutes=?,worked_minutes=?,overtime_minutes=?,early_leave_minutes=?,status=? WHERE id=?", (late, worked, ot, early, st2, a["id"]))
        a = c.execute("SELECT * FROM attendance WHERE id=?", (a["id"],)).fetchone()
        c.execute("INSERT INTO attendance_corrections(attendance_id,corrected_by,request_id,reason,original_json,new_json,created_at) VALUES(?,?,?,?,?,?,?)",
                  (a["id"], actor_id, request_id, reason, json.dumps(original), json.dumps(_snapshot(a)), now))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    return a, original


# ---------------------------------------------------------------- views / summaries
def employees(active_only=True, dept_id=None, user_ids=None):
    sql = "SELECT u.*, d.name AS dept FROM users u LEFT JOIN departments d ON d.id=u.department_id WHERE u.role='employee'"
    args = []
    if active_only:
        sql += " AND u.active=1"
    if dept_id:
        sql += " AND u.department_id=?"
        args.append(dept_id)
    if user_ids is not None:
        if not user_ids:
            return []
        sql += f" AND u.id IN ({','.join('?' * len(user_ids))})"
        args += list(user_ids)
    return db.q(sql + " ORDER BY u.full_name", args)


def daterange(d1: date, d2: date):
    d = d1
    while d <= d2:
        yield d
        d += timedelta(days=1)


def approved_leave_days(user_ids, d1, d2):
    """{(user_id, 'YYYY-MM-DD')} covered by approved leave."""
    if not user_ids:
        return set()
    rows = db.q(f"SELECT user_id,start_date,end_date FROM leave_requests WHERE status='APPROVED' AND end_date>=? AND start_date<=? "
                f"AND user_id IN ({','.join('?' * len(user_ids))})", (d1.isoformat(), d2.isoformat(), *user_ids))
    out = set()
    for r in rows:
        for d in daterange(max(d1, date.fromisoformat(r["start_date"])), min(d2, date.fromisoformat(r["end_date"]))):
            out.add((r["user_id"], d.isoformat()))
    return out


def _fmt_t(dt, work_date):
    if not dt:
        return None
    l = local(dt)
    return l.strftime("%H:%M") + (" +1" if l.strftime("%Y-%m-%d") > work_date else "")


def build_rows(d1: date, d2: date, dept_id=None, user_ids=None, shift_id=None, include_nonworking=False):
    """One row per employee per expected shift-day (plus unexpected records), including computed ABSENT / ON_LEAVE rows.
    Everything derives from stored data. `user_ids` None = all employees; [] = nobody (used for empty manager scope)."""
    emps = employees(True, dept_id, user_ids)
    if not emps:
        return []
    ids = [e["id"] for e in emps]
    ph = ",".join("?" * len(ids))
    atts = db.q(f"SELECT * FROM attendance WHERE work_date BETWEEN ? AND ? AND user_id IN ({ph})", (d1.isoformat(), d2.isoformat(), *ids))
    by_user = {}
    for a in atts:
        by_user.setdefault(a["user_id"], {})[(a["shift_id"], a["work_date"])] = a
    leave = approved_leave_days(ids, d1, d2)
    shifts_cache = {r["id"]: r for r in db.q("SELECT * FROM shifts")}
    now_u = utcnow()
    now_l = local(now_u)
    today = now_l.date()
    out = []

    def row(e, d, sh, att, status):
        cin = parse_iso(att["check_in_at"]) if att and att["check_in_at"] else None
        cout = parse_iso(att["check_out_at"]) if att and att["check_out_at"] else None
        return {"attendance_id": att["id"] if att else None, "user_id": e["id"], "employee_code": e["employee_code"], "full_name": e["full_name"],
                "department": e["dept"] or "-", "job_title": e["job_title"] or "", "date": d.isoformat(),
                "shift_id": sh["id"] if sh else 0, "shift_name": sh["name"] if sh else "-",
                "check_in": _fmt_t(cin, d.isoformat()), "check_out": _fmt_t(cout, d.isoformat()),
                "worked_minutes": att["worked_minutes"] if att else 0, "late_minutes": att["late_minutes"] if att else 0,
                "early_leave_minutes": att["early_leave_minutes"] if att else 0, "overtime_minutes": att["overtime_minutes"] if att else 0,
                "status": status}

    for e in emps:
        hired = local(parse_iso(e["created_at"])).date()
        mine = by_user.get(e["id"], {})
        eshifts = effective_shifts(e)
        seen = set()
        for d in daterange(d1, min(d2, today)):
            expected = [s for s in eshifts if d.weekday() in workdays_of(s)]
            for sh in expected:
                key = (sh["id"], d.isoformat())
                att = mine.get(key)
                seen.add(key)
                if att is not None:
                    continue
                if d < hired:
                    continue
                start, end = instance(sh, d)
                if (e["id"], d.isoformat()) in leave:
                    st = "ON_LEAVE"
                elif d < today or now_l >= end:
                    st = "ABSENT"
                elif now_l >= start + timedelta(minutes=sh["grace_minutes"]):
                    st = "ABSENT"
                else:
                    st = "NOT_YET"
                if shift_id and sh["id"] != shift_id:
                    continue
                out.append(row(e, d, sh, None, st))
        for key, att in mine.items():
            sh = shifts_cache.get(att["shift_id"])
            if shift_id and att["shift_id"] != shift_id:
                continue
            d = date.fromisoformat(att["work_date"])
            if att["status"] in ("ABSENT", "ON_LEAVE"):
                st = att["status"]
            elif att["check_in_at"] and not att["check_out_at"] and _stale_open(att, now_u):
                st = "MISSING_CHECKOUT"
            else:
                st = att["status"]
            out.append(row(e, d, sh, att, st))
    out.sort(key=lambda r: (r["date"], r["full_name"], r["shift_name"]))
    return out


def summarize(rows):
    present = [r for r in rows if r["status"] in ("PRESENT", "LATE", "MISSING_CHECKOUT")]
    absent = [r for r in rows if r["status"] == "ABSENT"]
    expected = len(present) + len(absent)
    return {
        "present": len(present), "late": len([r for r in rows if r["status"] == "LATE"]), "absent": len(absent),
        "on_leave": len([r for r in rows if r["status"] == "ON_LEAVE"]),
        "currently_working": len([r for r in rows if r["check_in"] and not r["check_out"] and r["status"] in ("PRESENT", "LATE")]),
        "checked_out": len([r for r in rows if r["check_out"]]),
        "missing_checkout": len([r for r in rows if r["status"] == "MISSING_CHECKOUT"]),
        "early_leave": len([r for r in rows if r["early_leave_minutes"]]),
        "worked_minutes": sum(r["worked_minutes"] for r in rows), "overtime_minutes": sum(r["overtime_minutes"] for r in rows),
        "attendance_rate": round(100.0 * len(present) / expected, 1) if expected else 0.0,
    }


# ---------------------------------------------------------------- leave
def leave_days(user, start: date, end: date):
    """Working days in [start, end] according to the employee's shifts (falls back to Sun-Thu)."""
    wd = set()
    for s in effective_shifts(user):
        wd |= workdays_of(s)
    wd = wd or {6, 0, 1, 2, 3}
    return float(sum(1 for d in daterange(start, end) if d.weekday() in wd))


def leave_balances(user_id, year=None):
    year = year or local(utcnow()).year
    out = []
    for t in db.q("SELECT * FROM leave_types WHERE active=1 ORDER BY id"):
        used = db.q1("SELECT COALESCE(SUM(days),0) d FROM leave_requests WHERE user_id=? AND leave_type_id=? AND status='APPROVED' AND substr(start_date,1,4)=?", (user_id, t["id"], str(year)))["d"]
        pend = db.q1("SELECT COALESCE(SUM(days),0) d FROM leave_requests WHERE user_id=? AND leave_type_id=? AND status='PENDING' AND substr(start_date,1,4)=?", (user_id, t["id"], str(year)))["d"]
        out.append({"leave_type_id": t["id"], "name": t["name"], "paid": bool(t["paid"]), "entitlement": t["annual_days"], "used": used, "pending": pend,
                    "remaining": None if t["annual_days"] is None else t["annual_days"] - used - pend})
    return out
