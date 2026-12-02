"""Backend tests (TEST-ONLY stub engine; real models are not needed). Covers portals, recovery, scope, station, engine, leave, corrections."""
import base64, os, sys, tempfile
import cv2
import numpy as np
import pytest

os.environ.update(CCE_ENV="test", CCE_STUB_ENGINE="1", CCE_DB_PATH=os.path.join(tempfile.mkdtemp(), "t.db"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import app as appmod, core, db, security  # noqa: E402

PW = "Str0ngPassw0rd"


def frame(seed, pose):
    img = np.full((240, 320, 3), 128, np.uint8)
    img[0:8, 0:8] = (seed[0], seed[1], {"center": 0, "left": 64, "right": 128}[pose])
    img[100:140, 100:140] = np.random.randint(0, 255, (40, 40, 3))
    return "data:image/png;base64," + base64.b64encode(cv2.imencode(".png", img)[1]).decode()


class C:
    def __init__(self, app):
        self.c, self.csrf = app.test_client(), None

    def login(self, ident, portal, pw=PW, remember=False):
        r = self.c.post("/api/login", json={"identifier": ident, "password": pw, "portal": portal, "remember": remember})
        if r.status_code == 200:
            self.csrf = r.json["csrf"]
        return r

    def _h(self):
        return {"X-CSRF-Token": self.csrf} if self.csrf else {}

    def get(self, u): return self.c.get(u, headers=self._h())
    def post(self, u, j=None): return self.c.post(u, json=j or {}, headers=self._h())
    def put(self, u, j=None): return self.c.put(u, json=j or {}, headers=self._h())
    def delete(self, u): return self.c.delete(u, headers=self._h())


@pytest.fixture(scope="module")
def app():
    a = appmod.create_app()
    a.config["TESTING"] = True
    now = core.iso(core.utcnow())
    db.x("INSERT INTO users(employee_code,username,full_name,email,role,password_hash,must_change_password,active,created_at,updated_at) VALUES(?,?,?,?,?,?,0,1,?,?)",
         ("ADMIN-1", "admin", "Root Admin", "admin@x.test", "admin", security.hash_password(PW), now, now))
    for k, v in (("min_challenge_seconds", "0"), ("min_checkout_gap_minutes", "0")):
        core.set_setting(k, v, 1)
    db.x("INSERT INTO shifts(name,start_time,end_time,grace_minutes,workdays,created_at) VALUES('AllDay','00:00','23:59',600,'0,1,2,3,4,5,6',?)", (now,))
    return a


@pytest.fixture(scope="module")
def world(app):
    adm = C(app); assert adm.login("admin", "admin").status_code == 200
    allday = db.q1("SELECT id FROM shifts WHERE name='AllDay'")["id"]
    dept = {r["name"]: r["id"] for r in db.q("SELECT * FROM departments")}["General"]
    d2 = adm.post("/api/departments", {"name": "Design"}).json["id"]
    mA = adm.post("/api/managers", {"employee_code": "MA", "full_name": "Manager A", "password": PW, "email": "ma@x.test", "permissions": ["approve_requests", "view_reports", "enroll_faces"], "department_ids": [dept]}).json["id"]
    mB = adm.post("/api/managers", {"employee_code": "MB", "full_name": "Manager B", "password": PW, "permissions": [], "department_ids": [d2]}).json["id"]
    e1 = adm.post("/api/employees", {"employee_code": "E1", "full_name": "Emp One", "password": PW, "department_id": dept, "manager_id": mA, "shift_ids": [allday], "email": "e1@x.test"}).json["id"]
    e2 = adm.post("/api/employees", {"employee_code": "E2", "full_name": "Emp Two", "password": PW, "department_id": d2, "manager_id": mB, "shift_ids": [allday]}).json["id"]
    db.x("UPDATE users SET must_change_password=0 WHERE role<>'admin'")
    return dict(adm=adm, mA=mA, mB=mB, e1=e1, e2=e2, allday=allday)


def test_portal_enforcement_and_sessions(app, world):
    c = C(app)
    r = c.login("E1", "manager"); assert r.status_code == 403 and r.json["error"]["code"] == "WRONG_PORTAL"
    assert c.login("MA", "employee").status_code == 403
    assert c.login("E1", "employee", "wrong").status_code == 401
    r = c.login("E1", "employee", remember=True); assert r.status_code == 200
    assert "Max-Age" in r.headers["Set-Cookie"]
    assert c.get("/api/me").json["portal"] == "employee"
    assert c.get("/api/dashboard").status_code == 403          # employee cannot reach manager API
    assert C(app).get("/api/dashboard").status_code == 401
    c.post("/api/logout"); assert c.get("/api/me").status_code == 401
    r = C(app).login("E1", "employee"); assert "Max-Age" not in r.headers["Set-Cookie"]  # session cookie when not remembered


def test_first_login_forces_password_change(app, world):
    adm = world["adm"]
    adm.post("/api/employees", {"employee_code": "NEW1", "full_name": "New Person", "password": PW})
    c = C(app); assert c.login("NEW1", "employee").status_code == 200
    assert c.get("/api/my/today").json["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    assert c.post("/api/change-password", {"current_password": PW, "new_password": "An0therStrongPw"}).status_code == 200
    assert c.get("/api/my/today").status_code == 200


def test_password_recovery(app, world, monkeypatch):
    sent = []
    monkeypatch.setattr(core, "send_email", lambda to, s, t: sent.append((to, t)) or True)
    c = C(app)
    assert c.post("/api/password/forgot", {"identifier": "nobody"}).status_code == 200      # no account enumeration
    assert not sent
    assert c.post("/api/password/forgot", {"identifier": "e1@x.test"}).status_code == 200
    token = sent[0][1].split("token=")[1].split()[0]
    assert c.get("/api/password/reset-check?token=" + token).json["valid"]
    assert c.post("/api/password/reset", {"token": token, "new_password": "weak"}).status_code == 400
    assert c.post("/api/password/reset", {"token": token, "new_password": "Br4ndNewPassw0rd"}).status_code == 200
    assert c.post("/api/password/reset", {"token": token, "new_password": "Br4ndNewPassw0rd2"}).status_code == 400  # single use
    assert C(app).login("E1", "employee", PW).status_code == 401
    assert C(app).login("E1", "employee", "Br4ndNewPassw0rd").status_code == 200
    db.x("UPDATE users SET password_hash=? WHERE id=?", (security.hash_password(PW), world["e1"]))


def test_manager_scope_and_permissions(app, world):
    a, b = C(app), C(app)
    a.login("MA", "manager"); b.login("MB", "manager")
    assert [e["employee_code"] for e in a.get("/api/employees").json["items"]] == ["E1"]
    assert [e["employee_code"] for e in b.get("/api/employees").json["items"]] == ["E2"]
    assert a.get(f"/api/employees/{world['e2']}").status_code == 404                       # not even existence leaks
    assert a.post("/api/attendance/correct", {"user_id": world["e2"], "date": core.local(core.utcnow()).strftime("%Y-%m-%d"), "reason": "x1x", "check_in": "09:00", "status": "PRESENT"}).status_code == 404
    assert b.post("/api/leave-requests/1/decide", {"approve": True}).status_code == 403   # MB has no approve_requests
    assert a.post("/api/shifts", {"name": "X", "start_time": "08:00", "end_time": "16:00"}).status_code == 403
    assert a.get("/api/admin/devices").status_code == 403
    assert all(r["user_id"] == world["e1"] for r in a.get("/api/attendance").json["rows"])


def _station(app, world, name="Front desk"):
    r = world["adm"].post("/api/admin/devices", {"name": name}); assert r.status_code == 201
    st = app.test_client()
    ok = st.post("/api/station/activate", json={"activation_code": r.json["activation_code"]}, headers={"X-Station": "1"})
    assert ok.status_code == 200
    return st, r.json


def H(): return {"X-Station": "1"}


def enroll(app, world, uid, seed, who=None):
    mA = who or C(app)
    if not who: mA.login("MA", "manager")
    assert mA.post(f"/api/employees/{uid}/enroll/challenge").json["error"]["code"] == "NO_CONSENT"
    assert mA.post(f"/api/employees/{uid}/consent", {"agree": True}).status_code == 200
    ch = mA.post(f"/api/employees/{uid}/enroll/challenge").json
    r = mA.post(f"/api/employees/{uid}/enroll", {"challenge_id": ch["challenge_id"], "frames": [frame(seed, s) for s in ch["steps"]]})
    assert r.status_code == 200, r.json


def scan(st, seed, frames_for=None):
    ch = st.post("/api/station/challenge", json={}, headers=H()).json
    return st.post("/api/station/scan", json={"challenge_id": ch["challenge_id"], "frames": [frame(seed, s) for s in (frames_for or ch["steps"])]}, headers=H()), ch


def test_station_authorisation(app, world):
    anon = app.test_client()
    for path in ("/api/station/challenge", "/api/station/scan", "/api/station/heartbeat"):
        assert anon.post(path, json={}, headers=H()).status_code == 401
    assert anon.post("/api/station/scan", json={}).status_code == 403                  # missing X-Station header
    assert anon.post("/api/station/activate", json={"activation_code": "ST-FAKE:nope"}, headers=H()).status_code == 403
    assert anon.get("/api/station/config").json["authorized"] is False
    st, info = _station(app, world, "Rev test")
    assert st.get("/api/station/config").json["authorized"] is True
    # an employee/manager session is NOT a station credential
    emp = C(app); emp.login("E1", "employee")
    assert emp.post("/api/station/challenge").status_code in (401, 403)
    world["adm"].post(f"/api/admin/devices/{info['id']}/revoke")
    assert st.post("/api/station/challenge", json={}, headers=H()).status_code == 401
    assert st.get("/api/station/config").json["authorized"] is False


def test_company_network_rule(app, world):
    st, _ = _station(app, world, "Net test")
    adm = world["adm"]
    assert adm.put("/api/admin/settings", {"require_company_network": True}).status_code == 400  # needs a network first
    nid = adm.post("/api/admin/networks", {"name": "Elsewhere", "cidr": "10.99.0.0/16"}).json["id"]
    assert adm.put("/api/admin/settings", {"require_company_network": True}).status_code == 200
    assert st.post("/api/station/challenge", json={}, headers=H()).status_code == 403          # test client is 127.0.0.1
    adm.put(f"/api/admin/networks/{nid}", {"cidr": "127.0.0.0/8"})
    assert st.post("/api/station/challenge", json={}, headers=H()).status_code == 200
    adm.put("/api/admin/settings", {"require_company_network": False})
    adm.delete(f"/api/admin/networks/{nid}")


def test_identification_attendance_and_notifications(app, world):
    seed1, seed2, stranger = (40, 80), (120, 200), (200, 40)
    enroll(app, world, world["e1"], seed1)
    enroll(app, world, world["e2"], seed2, who=world["adm"])
    st, info = _station(app, world, "Main")
    mA, mB = C(app), C(app); mA.login("MA", "manager"); mB.login("MB", "manager")
    r, _ = scan(st, stranger); assert r.status_code == 422 and r.json["error"]["code"] == "NOT_RECOGNIZED"
    r, ch = scan(st, seed1, ["center", "center", "center"]); assert r.status_code == 422          # no head turns = photo attack
    r, ch = scan(st, seed1); assert r.status_code == 200, r.json
    assert r.json["kind"] == "CHECK_IN" and r.json["full_name"] == "Emp One"                      # identified WITHOUT being told who
    replay = st.post("/api/station/scan", json={"challenge_id": ch["challenge_id"], "frames": [frame(seed1, s) for s in ch["steps"]]}, headers=H())
    assert replay.status_code == 422                                                              # challenge is single use
    ev = mA.get("/api/notifications").json
    assert any(n["kind"] == "CHECK_IN" and n["body"]["employee_name"] == "Emp One" for n in ev["items"])
    assert not any(n["body"].get("employee_name") == "Emp One" for n in mB.get("/api/notifications").json["items"])   # other manager sees nothing
    me = C(app); me.login("E1", "employee")
    assert any(n["kind"] == "MY_CHECK_IN" for n in me.get("/api/notifications").json["items"])
    r, _ = scan(st, seed1); assert r.json["kind"] == "CHECK_OUT"
    row = [x for x in mA.get("/api/attendance").json["rows"] if x["user_id"] == world["e1"]][0]
    assert row["check_in"] and row["check_out"]
    r, _ = scan(st, seed2); assert r.json["full_name"] == "Emp Two"
    stats = world["adm"].get("/api/admin/recognition").json
    assert stats["success"] >= 3 and stats["by_outcome"].get("NOT_RECOGNIZED", 0) >= 1
    # repeated failures raise an admin alert
    for _ in range(3): scan(st, stranger)
    assert any(n["kind"] == "SUSPICIOUS_FAILURES" for n in world["adm"].get("/api/notifications").json["items"])


def test_duplicate_face_enrolment_rejected(app, world):
    mA = C(app); mA.login("MA", "manager")
    e3 = world["adm"].post("/api/employees", {"employee_code": "E3", "full_name": "Emp Three", "password": PW, "department_id": 1, "manager_id": world["mA"]}).json["id"]
    mA.post(f"/api/employees/{e3}/consent", {"agree": True})
    ch = mA.post(f"/api/employees/{e3}/enroll/challenge").json
    r = mA.post(f"/api/employees/{e3}/enroll", {"challenge_id": ch["challenge_id"], "frames": [frame((40, 80), s) for s in ch["steps"]]})
    assert r.status_code == 409 and r.json["error"]["code"] == "DUPLICATE_FACE"


def test_leave_flow(app, world):
    e, m = C(app), C(app); e.login("E1", "employee"); m.login("MA", "manager")
    types = e.get("/api/leave-types").json["items"]; annual = next(t for t in types if t["name"] == "Annual Leave")
    day = (core.local(core.utcnow()) + __import__("datetime").timedelta(days=10)).strftime("%Y-%m-%d")
    r = e.post("/api/my/leave", {"leave_type_id": annual["id"], "start_date": day, "end_date": day, "reason": "family event"}); assert r.status_code == 201
    assert e.post("/api/my/leave", {"leave_type_id": annual["id"], "start_date": day, "end_date": day, "reason": "again"}).status_code == 409   # overlap
    assert e.post("/api/my/leave", {"leave_type_id": annual["id"], "start_date": day, "end_date": "2000-01-01", "reason": "bad"}).status_code == 400
    assert any(n["kind"] == "LEAVE_REQUEST" for n in m.get("/api/notifications").json["items"])
    rid = r.json["id"]
    assert m.post(f"/api/leave-requests/{rid}/decide", {"approve": False}).status_code == 400            # rejection needs a reason
    assert m.post(f"/api/leave-requests/{rid}/decide", {"approve": True}).status_code == 200
    assert m.post(f"/api/leave-requests/{rid}/decide", {"approve": True}).status_code == 409             # no double decision
    bal = next(b for b in e.get("/api/my/leave").json["balances"] if b["name"] == "Annual Leave"); assert bal["used"] == 1
    assert any(n["kind"] == "LEAVE_DECIDED" for n in e.get("/api/notifications").json["items"])
    other = C(app); other.login("E2", "employee")
    assert other.get(f"/api/leave-requests/{rid}/document").status_code in (403, 404)


def test_correction_request_preserves_original(app, world):
    e, m = C(app), C(app); e.login("E2", "employee"); mB = C(app); mB.login("MB", "manager"); m.login("MA", "manager")
    day = (core.local(core.utcnow()) - __import__("datetime").timedelta(days=3)).strftime("%Y-%m-%d")
    r = e.post("/api/my/corrections", {"work_date": day, "shift_id": world["allday"], "check_in": "09:05", "check_out": "17:00", "status": "PRESENT", "reason": "Station was offline"})
    assert r.status_code == 201
    rid = r.json["id"]
    assert e.post("/api/my/corrections", {"work_date": day, "shift_id": world["allday"], "check_in": "09:05", "status": "PRESENT", "reason": "duplicate one"}).status_code == 409
    assert e.post("/api/my/corrections", {"work_date": "2999-01-01", "check_in": "09:00", "status": "PRESENT", "reason": "future one"}).status_code == 400
    assert m.post(f"/api/correction-requests/{rid}/decide", {"approve": True}).status_code == 404         # wrong manager
    mB2 = mB.post(f"/api/correction-requests/{rid}/decide", {"approve": True}); assert mB2.status_code == 403   # MB lacks permission
    db.x("UPDATE users SET permissions='[\"approve_requests\"]' WHERE id=?", (world["mB"],)); mB = C(app); mB.login("MB", "manager")
    assert mB.post(f"/api/correction-requests/{rid}/decide", {"approve": True, "note": "ok"}).status_code == 200
    att = db.q1("SELECT * FROM attendance WHERE user_id=? AND work_date=?", (world["e2"], day))
    assert att["check_in_method"] == "MANUAL"
    hist = mB.get(f"/api/attendance/{att['id']}/history").json["items"]
    assert hist and hist[-1]["reason"].startswith("Approved request") and hist[-1]["original"] is None
    # a second direct correction keeps the previous values
    assert mB.post("/api/attendance/correct", {"user_id": world["e2"], "date": day, "shift_id": world["allday"], "check_in": "09:30", "check_out": "17:00", "status": "PRESENT", "reason": "adjusted"}).status_code == 200
    h2 = mB.get(f"/api/attendance/{att['id']}/history").json["items"]
    assert len(h2) == 2 and h2[1]["original"]["check_in_at"] and h2[1]["new"]["check_in_at"] != h2[1]["original"]["check_in_at"]


def test_shift_engine_overnight_and_overtime(app, world):
    from datetime import date
    now = core.iso(core.utcnow())
    sid = db.x("INSERT INTO shifts(name,start_time,end_time,grace_minutes,overtime_after_minutes,early_departure_minutes,workdays,created_at) VALUES('Night','22:00','06:00',10,30,15,'0,1,2,3,4,5,6',?)", (now,)).lastrowid
    assert core.is_overnight(db.q1("SELECT * FROM shifts WHERE id=?", (sid,)))
    emp = db.q1("SELECT * FROM users WHERE id=?", (world["e1"],))
    day = date(2026, 10, 5)
    a, _ = core.apply_manual(1, emp, day, sid, "22:20", "06:45", "PRESENT", "test overnight")
    assert a["check_out_at"] > a["check_in_at"] and a["late_minutes"] == 20
    assert a["worked_minutes"] == 8 * 60 + 25 and a["overtime_minutes"] == 45
    b, _ = core.apply_manual(1, emp, date(2026, 10, 6), sid, "22:00", "05:00", "PRESENT", "left early")
    assert b["early_leave_minutes"] == 60 and b["overtime_minutes"] == 0
    rows = core.build_rows(date(2026, 10, 5), date(2026, 10, 6), user_ids=[emp["id"]], shift_id=sid)
    assert {r["date"] for r in rows} == {"2026-10-05", "2026-10-06"} and rows[0]["check_out"].endswith("+1")
    db.x("UPDATE shifts SET active=0 WHERE id=?", (sid,))


def test_admin_surface(app, world):
    adm = world["adm"]
    assert adm.get("/api/admin/overview").json["employees"] >= 2
    assert adm.post("/api/admin/backups").status_code == 201
    name = adm.get("/api/admin/backups").json["items"][0]["name"]
    assert adm.get("/api/admin/backups/" + name).data[:6] == b"SQLite"
    assert adm.get("/api/admin/backups/..%2Fetc%2Fpasswd").status_code == 404
    assert adm.post("/api/admin/retention/run").status_code == 200
    assert adm.get("/api/admin/audit?action=LEAVE").json["items"]
    assert adm.get("/api/admin/security-events").json["items"]
    r = adm.get("/api/reports/monthly?format=xlsx"); assert r.status_code == 200 and r.data[:2] == b"PK"
    assert adm.get("/api/reports/leave?format=pdf").data[:4] == b"%PDF"
    mA = C(app); mA.login("MA", "manager")
    assert mA.get("/api/reports/corrections").status_code == 200
    assert adm.get("/api/health").status_code == 200
