"""Browser end-to-end test (Playwright + Chromium) against a live server using the TEST-ONLY stub engine.
A synthetic canvas replaces the camera; a 'head follower' turns the synthetic head when the screen asks for it.
Run: python tests/ui_v2.py      (UI_AR=1 also audits Arabic/RTL; SHOTS=dir for screenshots)"""
import json, os, re, sqlite3, subprocess, sys, tempfile, time, urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SHOTS = os.environ.get("SHOTS", "/tmp/claude-0/-home-claude/0f1afe85-1b61-5527-85ee-a341e3b8a6ba/scratchpad/shots2")
os.makedirs(SHOTS, exist_ok=True)
PORT = 5058
BASE = f"http://127.0.0.1:{PORT}"
DB = os.path.join(tempfile.mkdtemp(), "ui.db")
APW, MPW, EPW = "Adm1nPassw0rd!x", "ManagerTemp123", "EmployeeTemp123"
ENV = dict(os.environ, CCE_ENV="test", CCE_STUB_ENGINE="1", CCE_DB_PATH=DB, CCE_PORT=str(PORT), CCE_ADMIN_PASSWORD=APW, PYTHONPATH=ROOT)

FAKE_CAM = """
(() => {
  window.__seed = [40, 56]; window.__pose = 0;
  const cv = document.createElement('canvas'); cv.width = 640; cv.height = 480; const c = cv.getContext('2d');
  const draw = () => {
    c.fillStyle = 'rgb(70,78,90)'; c.fillRect(0, 0, 640, 480);
    c.fillStyle = `rgb(${window.__pose*64},${window.__seed[1]},${window.__seed[0]})`; c.fillRect(0, 0, 64, 64);
    for (let i = 0; i < 400; i++) { c.fillStyle = `rgb(${Math.random()*255|0},${Math.random()*255|0},${Math.random()*255|0})`; c.fillRect(200 + Math.random()*240, 150 + Math.random()*180, 3, 3); }
    c.fillStyle = '#fff'; c.font = '28px sans-serif'; c.fillText('TEST CAMERA', 230, 240);
  };
  setInterval(draw, 60); draw();
  navigator.mediaDevices.getUserMedia = async () => cv.captureStream(15);
  navigator.mediaDevices.enumerateDevices = async () => [{ kind: 'videoinput', deviceId: 'fake-cam-1', label: 'Test camera' }];
})();
"""
FOLLOW = """() => { if (window.__hf) return; window.__hf = setInterval(() => {
  const p = (document.querySelector('#sub')||{dataset:{}}).dataset.pose; window.__pose = p === 'left' ? 1 : p === 'right' ? 2 : 0; }, 80); }"""
problems = []


def api(pg, m, u, body=None):
    return pg.evaluate("([m,u,b]) => CCE.api[m](u,b).then(r=>r,e=>({__err:e.message}))", [m, u, body])


def portal_login(pg, portal, ident, pw, expect_error=False):
    pg.goto(f"{BASE}/#/login/{portal}"); pg.wait_for_selector("#lf")
    pg.fill("#u", ident); pg.fill("#p", pw); pg.click("#go")
    if expect_error:
        pg.wait_for_selector("#err:not(.hidden)"); return pg.inner_text("#err")


def wizard_password(pg, old, new):
    pg.wait_for_selector("#wf"); pg.fill("#c", old); pg.fill("#n", new); pg.fill("#n2", new); pg.click("#wf button[type=submit]")


def logout(pg):
    pg.click("#lo"); pg.wait_for_selector(".portal-grid")


DATA_NAMES = {"Ahmed Mohamed", "Mona Manager", "mona", "Engineer", "Reception", "Main", "All day", "Family event", "System Administrator", "stub-test-only", "settings", "Reception · Main entrance"}
def is_data(x):
    """User-entered data, log codes, ids, dates, JSON and user agents are not interface text."""
    return (x in DATA_NAMES or "@" in x or x.startswith(("{", "Mozilla", "· ")) or bool(re.fullmatch(r"[A-Z0-9_ ]+", x))
            or bool(re.fullmatch(r"[a-z]+ \d+", x)) or bool(re.search(r"\b20\d\d\b", x) and not re.search(r"remaining|Late", x))
            or bool(re.fullmatch(r"[A-Z]{2}", x)) or bool(re.search(r"\b(E\d+|ST-[A-Z0-9]+)\b", x)) or bool(re.fullmatch(r"(Sun|Mon|Tue|Wed|Thu|Fri|Sat)( (Sun|Mon|Tue|Wed|Thu|Fri|Sat))*", x))
            or x.startswith("mona "))


def audit_arabic(pg, name):
    """Switch to Arabic, assert RTL and no untranslated English; returns list of leftover strings."""
    pg.evaluate("() => { CCE.untranslated.clear(); if (CCE.lang !== 'ar') CCE.setLang('ar'); }")
    pg.wait_for_timeout(400)
    assert pg.evaluate("() => document.documentElement.dir") == "rtl"
    left = [x for x in pg.evaluate("() => [...CCE.untranslated]") if not is_data(x)]
    ov = pg.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    pg.screenshot(path=f"{SHOTS}/ar_{name}.png")
    pg.evaluate("() => CCE.setLang('en')")
    pg.wait_for_timeout(700)  # the view re-renders on language change; let it settle
    return left, ov


def scenario(M, E, S, base):
    AR = {}
    AUD = bool(os.environ.get("UI_AR"))
    def aud(pg, name):
        if AUD:
            l, ov = audit_arabic(pg, name)
            if l: AR[name] = l
            if ov > 2: problems.append(f"[ar:{name}] horizontal overflow {ov}px")
    # ---------- splash with REAL progress, portal selection
    M.goto(base); M.wait_for_selector("#splash")
    M.wait_for_function("() => document.querySelector('#splash .bar') && +document.querySelector('#splash .bar').getAttribute('aria-valuenow') > 0")
    M.screenshot(path=f"{SHOTS}/01_splash.png")
    M.wait_for_selector(".portal-grid", timeout=10000); assert M.locator(".portal").count() == 3
    M.screenshot(path=f"{SHOTS}/02_portals.png"); aud(M, "portals")
    M.click("[data-portal=employee]"); M.wait_for_selector("#lf"); M.screenshot(path=f"{SHOTS}/03_login_employee.png"); aud(M, "login")
    M.click("#back"); M.wait_for_selector(".portal-grid")
    # wrong portal: admin credentials in the employee portal
    msg = portal_login(M, "employee", "boss", APW, expect_error=True); assert "does not belong" in msg, msg
    # show/hide password
    M.fill("#p", "abc"); M.click("[data-eye=p]"); assert M.get_attribute("#p", "type") == "text"
    # forgot password screen
    M.click("#fg"); M.wait_for_selector("#ff"); M.fill("#u", "boss"); M.click("#go"); M.wait_for_selector("#ok:not(.hidden)"); aud(M, "forgot")
    # ---------- admin: first login wizard
    portal_login(M, "admin", "boss", APW); wizard_password(M, APW, "AdminNewPass123")
    M.wait_for_selector("text=Your profile"); M.screenshot(path=f"{SHOTS}/04_wizard_profile.png"); M.click("#wf button[type=submit]")
    M.wait_for_selector("text=Readiness checklist", timeout=8000); M.screenshot(path=f"{SHOTS}/05_admin_overview.png"); aud(M, "admin_overview")
    # setup through real API calls as the admin
    api(M, "put", "/api/admin/settings", {"min_checkout_gap_minutes": "0", "min_challenge_seconds": "0"})
    shift = api(M, "post", "/api/shifts", {"name": "All day", "start_time": "00:00", "end_time": "23:59", "grace_minutes": 600, "workdays": [0, 1, 2, 3, 4, 5, 6]}); assert "__err" not in shift, shift
    dept = api(M, "get", "/api/departments")["items"][0]["id"]
    mgr = api(M, "post", "/api/managers", {"employee_code": "mona", "full_name": "Mona Manager", "password": MPW, "email": "mona@example.test", "permissions": ["manage_employees", "enroll_faces", "manage_shifts", "approve_requests", "view_reports"], "scope_all": True}); assert "__err" not in mgr, mgr
    emp = api(M, "post", "/api/employees", {"employee_code": "E100", "full_name": "Ahmed Mohamed", "password": EPW, "department_id": dept, "manager_id": mgr["id"], "shift_ids": [shift["id"]], "email": "ahmed@example.test", "job_title": "Engineer"}); assert "__err" not in emp, emp
    dev = api(M, "post", "/api/admin/devices", {"name": "Reception", "location": "Main entrance"}); code = dev["activation_code"]
    for p_ in ("/admin/managers", "/admin/org", "/admin/stations", "/admin/recognition", "/admin/settings", "/admin/logs"):
        M.goto(base + "/#" + p_); M.wait_for_selector(".top h1"); M.wait_for_timeout(500); nm = p_.strip("/").replace("/", "_"); M.screenshot(path=f"{SHOTS}/06_{nm}.png"); aud(M, nm)
    logout(M)

    # ---------- manager
    portal_login(M, "manager", "mona", MPW); wizard_password(M, MPW, "ManagerNew1234"); M.wait_for_selector("text=Your profile"); M.click("#wf button[type=submit]")
    M.wait_for_selector("text=Attendance Overview"); M.wait_for_timeout(600); M.screenshot(path=f"{SHOTS}/07_manager_dashboard.png", full_page=True); aud(M, "manager_dashboard")
    M.goto(base + "/#/employees"); M.wait_for_selector("text=Ahmed Mohamed"); aud(M, "employees")
    M.goto(f"{base}/#/enroll/{emp['id']}"); M.wait_for_selector("text=Biometric consent required"); M.screenshot(path=f"{SHOTS}/08_consent.png")
    M.check("#ok"); M.click("#go"); M.wait_for_selector(".cam", timeout=8000); M.evaluate(FOLLOW)
    M.wait_for_selector("text=Face registered", timeout=60000); M.screenshot(path=f"{SHOTS}/09_enrolled.png")
    # ---------- employee: wizard with consent
    portal_login(E, "employee", "E100", EPW); wizard_password(E, EPW, "EmployeeNew1234")
    E.wait_for_selector("text=Your profile"); E.click("#wf button[type=submit]")
    E.wait_for_selector("#agree", timeout=8000); E.check("#ok"); E.click("#agree")
    E.wait_for_selector("text=Attendance is recorded automatically", timeout=8000); E.wait_for_timeout(500); E.screenshot(path=f"{SHOTS}/10_employee_home.png", full_page=True)
    assert E.locator(".scanbtn").count() == 0, "employee app must not offer attendance scanning"
    aud(E, "employee_home")

    # ---------- station: activation, impostor, real check-in, check-out
    S.goto(f"{base}/station"); S.wait_for_selector("#af", timeout=10000); S.screenshot(path=f"{SHOTS}/11_station_setup.png"); aud(S, "station_setup")
    S.fill("#ac", "ST-WRONG:nope"); S.click("#af button[type=submit]"); S.wait_for_selector("#err:not(.hidden)")
    S.fill("#ac", code); S.click("#af button[type=submit]")
    S.wait_for_selector(".kiosk", timeout=15000); S.evaluate(FOLLOW)
    S.evaluate("() => { window.__seed=[200,40]; }")
    S.wait_for_selector(".k-card.bad", timeout=60000); S.screenshot(path=f"{SHOTS}/12_station_not_recognized.png")
    S.wait_for_selector(".k-card", state="detached", timeout=15000)
    S.evaluate("() => { window.__seed=[40,56]; }")
    S.wait_for_selector(".k-card:not(.bad)", timeout=60000); S.screenshot(path=f"{SHOTS}/13_station_checkin.png"); txt = S.inner_text(".k-card"); assert "Ahmed Mohamed" in txt and "CHECK-IN" in txt.upper().replace("CHECK IN", "CHECK-IN"), txt
    aud(S, "station_success")
    M.wait_for_selector(".livetoast", timeout=30000); M.screenshot(path=f"{SHOTS}/14_manager_live.png")
    assert "Ahmed Mohamed" in M.inner_text(".livetoast")
    S.wait_for_selector(".k-card", state="detached", timeout=15000)
    S.wait_for_selector(".k-card:not(.bad)", timeout=60000); assert "CHECK-OUT" in S.inner_text(".k-card").upper()
    # employee sees confirmations, history; manager sees record
    E.goto(base + "/#/attendance"); E.wait_for_selector("h1:has-text(\"My Attendance\")"); E.wait_for_timeout(700); E.screenshot(path=f"{SHOTS}/15_employee_history.png", full_page=True); aud(E, "employee_history")
    # ---------- leave + correction request flow
    E.goto(base + "/#/leave"); E.wait_for_selector("#new"); E.click("#new"); E.wait_for_selector("form")
    d = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400 * 14))
    E.fill("[name=start_date]", d); E.fill("[name=end_date]", d); E.fill("[name=reason]", "Family event"); E.click("form button[type=submit]")
    E.wait_for_selector("text=Family event"); E.screenshot(path=f"{SHOTS}/16_leave.png"); aud(E, "leave")
    E.goto(base + "/#/corrections"); E.wait_for_selector("#new"); E.click("#new"); E.wait_for_selector("form")
    yd = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * 2))
    E.fill("[name=work_date]", yd); E.fill("[name=check_in]", "09:05"); E.fill("[name=check_out]", "17:00"); E.fill("[name=reason]", "Station was offline"); E.click("form button[type=submit]")
    E.wait_for_selector("text=Station was offline"); aud(E, "corrections")
    M.goto(base + "/#/requests"); M.wait_for_selector("text=Family event"); M.screenshot(path=f"{SHOTS}/17_requests.png"); aud(M, "requests")
    M.click("[data-a=ok]"); M.wait_for_selector("form"); M.click("form button[type=submit]"); M.wait_for_selector("#list:has-text(\"No requests\")", timeout=8000)
    M.click("#tabs [data-t=corrections]"); M.wait_for_selector("text=Station was offline"); M.screenshot(path=f"{SHOTS}/18_correction_request.png")
    M.click("[data-a=ok]"); M.wait_for_selector("form"); M.click("form button[type=submit]"); M.wait_for_timeout(800)
    E.goto(base + "/#/notifications"); E.wait_for_selector(".notif"); aud(E, "notifications")
    for p_, nm in (("/attendance", "m_attendance"), ("/shifts", "m_shifts"), ("/reports", "m_reports"), ("/notifications", "m_notifications"), ("/profile", "m_profile")):
        M.goto(base + "/#" + p_); M.wait_for_selector(".top h1, .top"); M.wait_for_timeout(600); M.screenshot(path=f"{SHOTS}/19_{nm}.png"); aud(M, nm)
    E.goto(base + "/#/profile"); E.wait_for_selector("h1:has-text(\"My Profile\")"); aud(E, "e_profile")
    # RBAC in the browser
    E.goto(base + "/#/dashboard"); E.wait_for_timeout(800); assert E.url.endswith("#/home"), E.url
    # ---------- light mode
    M.evaluate("() => CCE.setTheme('light')"); M.goto(base + "/#/dashboard"); M.wait_for_timeout(900); M.screenshot(path=f"{SHOTS}/20_light_dashboard.png", full_page=True)
    M.goto(base + "/#/employees"); M.wait_for_timeout(600); M.screenshot(path=f"{SHOTS}/21_light_employees.png")
    # mobile overflow in English
    for p_ in ("/home", "/attendance", "/leave", "/corrections", "/notifications", "/profile"):
        E.goto(base + "/#" + p_); E.wait_for_timeout(500)
        ov = E.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
        if ov > 2: problems.append(f"[mobile:{p_}] horizontal overflow {ov}px")
    return AR


def main():
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "run.py")], env=ENV, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    subprocess.run([sys.executable, os.path.join(ROOT, "manage.py"), "create-admin", "boss"], env=ENV, cwd=ROOT, check=True)
    from playwright.sync_api import sync_playwright
    for _ in range(60):
        try: urllib.request.urlopen(f"{BASE}/api/health"); break
        except Exception: time.sleep(0.25)
    rc, AR = 0, {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctxs = [b.new_context(viewport={"width": 1366, "height": 860}), b.new_context(viewport={"width": 390, "height": 800}, device_scale_factor=2, is_mobile=True, has_touch=True), b.new_context(viewport={"width": 1366, "height": 768})]
            pages = []
            for c in ctxs:
                c.add_init_script(FAKE_CAM); c.grant_permissions(["camera"], origin=BASE); pg = c.new_page(); pages.append(pg)
                pg.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
                pg.on("console", lambda m: problems.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
            M, E, S = pages
            try:
                AR = scenario(M, E, S, BASE)
            except Exception as ex:
                rc = 1; print("SCENARIO FAILED:", repr(ex)[:600])
                for pg, nm in zip(pages, "MES"):
                    try: pg.screenshot(path=f"{SHOTS}/FAIL_{nm}.png"); print(nm, pg.url, "|", pg.inner_text("body")[:300].replace("\n", " | "))
                    except Exception as e2: print("shot fail", e2)
            b.close()
    finally:
        srv.terminate(); out = srv.stdout.read().decode(errors="ignore") if srv.stdout else ""
        real = [x for x in problems if not re.search(r"\b(401|403|409|422|429)\b", x)]
        if real: print("BROWSER PROBLEMS:\n" + "\n".join(real[:25])); rc = rc or 1
        if "Traceback" in out: print("SERVER TRACEBACKS:\n" + out[-3000:]); rc = rc or 1
    if AR:
        allv = sorted({s for v in AR.values() for s in v}); json.dump(allv, open(os.path.join(SHOTS, "untranslated.json"), "w"), ensure_ascii=False, indent=1)
        print(f"UNTRANSLATED: {len(allv)} strings -> {SHOTS}/untranslated.json"); rc = rc or 1
    if rc == 0: print("UI V2 TEST PASSED")
    return rc


if __name__ == "__main__":
    sys.exit(main())
