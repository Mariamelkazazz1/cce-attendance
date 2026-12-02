"""Browser end-to-end test (Playwright + Chromium) against a live server running the TEST-ONLY stub engine.
A synthetic canvas replaces the camera; the test 'turns the head' by reading the on-screen instruction."""
import os, subprocess, sys, tempfile, time, sqlite3, json

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SHOTS = os.environ.get("SHOTS", "/tmp/claude-0/-home-claude/0f1afe85-1b61-5527-85ee-a341e3b8a6ba/scratchpad/shots")
os.makedirs(SHOTS, exist_ok=True)
PORT = 5057
DB = os.path.join(tempfile.mkdtemp(), "ui.db")
ENV = dict(os.environ, CCE_ENV="test", CCE_STUB_ENGINE="1", CCE_DB_PATH=DB, CCE_PORT=str(PORT), CCE_ADMIN_PASSWORD="Adm1nPassw0rd!x", PYTHONPATH=ROOT)

FAKE_CAM = """
(() => {
  window.__seed = [40, 56]; window.__pose = 0; window.__noface = false;
  const cv = document.createElement('canvas'); cv.width = 640; cv.height = 480; const c = cv.getContext('2d');
  const draw = () => {
    c.fillStyle = 'rgb(70,78,90)'; c.fillRect(0, 0, 640, 480);
    if (!window.__noface) { c.fillStyle = `rgb(${window.__pose*64 > 0 ? window.__pose*64 : 0},${window.__seed[1]},${window.__seed[0]})`; }
    else c.fillStyle = 'rgb(0,0,0)';
    // pixel (0,0) block: R=pose code, G/B=identity. canvas RGB -> server BGR: B=seed[0], G=seed[1]
    if (!window.__noface) c.fillStyle = `rgb(${window.__pose*64},${window.__seed[1]},${window.__seed[0]})`;
    c.fillRect(0, 0, 64, 64);
    for (let i = 0; i < 400; i++) { c.fillStyle = `rgb(${Math.random()*255|0},${Math.random()*255|0},${Math.random()*255|0})`; c.fillRect(200 + Math.random()*240, 150 + Math.random()*180, 3, 3); }
    c.fillStyle = '#fff'; c.font = '28px sans-serif'; c.fillText('TEST CAMERA', 230, 240);
  };
  setInterval(draw, 60); draw();
  navigator.mediaDevices.getUserMedia = async () => cv.captureStream(15);
})();
"""


def head_follower(page, stop):
    """Background loop: sets synthetic head pose from the instruction on screen."""
    page.evaluate("""() => { if (window.__hf) return; window.__hf = setInterval(() => {
        const t = (document.querySelector('#sub')||{}).textContent || '';
        window.__pose = /LEFT/.test(t) ? 1 : /RIGHT/.test(t) ? 2 : 0; }, 80); }""")


def scenario(M, E, base, problems):
    call = lambda pg, m, u, body=None: pg.evaluate("([m,u,b]) => CCE.api[m](u,b).then(r=>r,e=>({__err:e.message}))", [m, u, body])
    # ---------- splash + login
    M.goto(base); M.wait_for_selector("#splash"); M.screenshot(path=f"{SHOTS}/01_splash.png")
    M.wait_for_selector("#lf", timeout=8000); M.screenshot(path=f"{SHOTS}/02_login.png")
    # wrong password
    M.fill("#u", "boss"); M.fill("#p", "wrong"); M.click("#go"); M.wait_for_selector("#err:not(.hidden)")
    # ---------- admin first login -> authentication screen
    M.fill("#u", "boss"); M.fill("#p", ENV["CCE_ADMIN_PASSWORD"]); M.click("#go"); M.wait_for_selector("#af")
    M.screenshot(path=f"{SHOTS}/03_auth.png")
    M.fill("#c", ENV["CCE_ADMIN_PASSWORD"]); M.fill("#n", "AdminNewPass123"); M.fill("#n2", "AdminNewPass123"); M.click("#af button[type=submit]")
    M.wait_for_selector("text=Face recognition engine"); M.screenshot(path=f"{SHOTS}/04_admin.png")

    # ---------- admin setup through the real API (department, manager, employee)
    call = lambda pg, m, u, body=None: pg.evaluate("([m,u,b]) => CCE.api[m](u,b).then(r=>r,e=>({__err:e.message}))", [m, u, body])
    dep = call(M, "post", "/api/departments", {"name": "Engineering"})["id"]
    call(M, "post", "/api/departments", {"name": "Finance"})
    r = call(M, "post", "/api/managers", {"username": "mona", "full_name": "Mona Manager", "password": "MonaTemp12345", "role": "manager"}); assert "__err" not in r, r
    M.click("text=System Settings"); M.wait_for_selector("text=Company working hours"); M.screenshot(path=f"{SHOTS}/05_settings.png")
    M.click("text=Managers & Roles"); M.wait_for_selector("text=Mona Manager")
    # logout admin
    M.click("#lo"); M.wait_for_selector("#lf")

    # ---------- manager login
    M.fill("#u", "mona"); M.fill("#p", "MonaTemp12345"); M.click("#go"); M.wait_for_selector("#af")
    M.fill("#c", "MonaTemp12345"); M.fill("#n", "MonaNewPass123"); M.fill("#n2", "MonaNewPass123"); M.click("#af button[type=submit]")
    M.wait_for_selector("text=Attendance Overview")
    # manager adds employee through the UI form
    M.click("text=Employees"); M.wait_for_selector("#add"); M.click("#add")
    M.fill("[name=full_name]", "Ahmed Mohamed"); M.fill("[name=username]", "ahmed"); M.fill("[name=password]", "AhmedTemp12345"); M.fill("[name=job_title]", "Engineer")
    M.select_option("[name=department_id]", label="Engineering")
    M.click("form button[type=submit]")
    M.wait_for_selector("text=Biometric consent required", timeout=8000)  # redirected to face registration
    M.screenshot(path=f"{SHOTS}/06_manager_consent.png")
    # manager records written consent, then registers face on this device
    M.check("#ok"); M.click("#go"); M.wait_for_selector(".cam", timeout=8000)
    M.evaluate("() => { window.__seed=[40,56]; }"); head_follower(M, None)
    M.wait_for_selector("text=Liveness Check", timeout=20000); M.screenshot(path=f"{SHOTS}/07_enroll_scanning.png")
    M.wait_for_selector("text=Face registered", timeout=60000); M.screenshot(path=f"{SHOTS}/08_enroll_done.png")
    M.click("text=Back to employees"); M.wait_for_selector("text=Registered")
    M.goto(base + "/#/dashboard"); M.wait_for_selector("text=Attendance Overview")

    # ---------- employee (mobile): login, change password, scan
    E.goto(base); E.wait_for_selector("#lf", timeout=8000); E.fill("#u", "ahmed"); E.fill("#p", "AhmedTemp12345"); E.click("#go"); E.wait_for_selector("#af")
    E.fill("#c", "AhmedTemp12345"); E.fill("#n", "AhmedNewPass123"); E.fill("#n2", "AhmedNewPass123"); E.click("#af button[type=submit]")
    E.wait_for_selector(".scanbtn:not([disabled])"); E.wait_for_timeout(600); E.screenshot(path=f"{SHOTS}/09_employee_home_mobile.png")
    # impostor first: a different face on Ahmed's account
    E.evaluate("() => { window.__seed=[120,200]; }"); E.evaluate("() => document.querySelector('.scanbtn').click()"); head_follower(E, None)
    E.wait_for_selector("text=Face Not Recognized", timeout=60000)
    E.wait_for_selector(".seal.bad"); E.screenshot(path=f"{SHOTS}/10_failure_mobile.png")
    # real Ahmed
    E.evaluate("() => { window.__seed=[40,56]; }"); E.click("#retry"); head_follower(E, None)
    E.wait_for_selector("text=Liveness Check", timeout=20000); E.screenshot(path=f"{SHOTS}/11_scan_mobile.png")
    # manager must have received the live alert while on dashboard
    M.wait_for_selector(".livetoast", timeout=90000); M.screenshot(path=f"{SHOTS}/12_manager_live_toast.png")
    E.wait_for_selector("text=Checked in successfully", timeout=60000); E.screenshot(path=f"{SHOTS}/13_success_mobile.png")
    toast_text = M.inner_text(".livetoast")
    assert ("NEW EMPLOYEE ATTENDANCE" in toast_text or "LATE ARRIVAL" in toast_text) and "Ahmed Mohamed" in toast_text, toast_text
    # manager dashboard shows real counts
    M.wait_for_function("() => document.querySelector('#stats') && /Present today/.test(document.querySelector('#stats').innerText)")
    M.wait_for_timeout(1500); M.screenshot(path=f"{SHOTS}/14_manager_dashboard.png", full_page=True)
    stats = M.inner_text("#stats")
    assert "Ahmed" in M.inner_text("#tbl"), "employee not in table"
    # notifications centre + click-through
    M.click(".livetoast", force=True) if M.query_selector(".livetoast") else None
    M.wait_for_selector("text=Attendance details"); M.screenshot(path=f"{SHOTS}/15_notification_detail.png"); M.click("text=Close")
    M.click("text=Alerts"); M.wait_for_selector(".notif"); M.screenshot(path=f"{SHOTS}/16_notifications.png")
    M.click("text=Attendance"); M.wait_for_selector("text=Manual entry"); M.wait_for_timeout(700); M.screenshot(path=f"{SHOTS}/17_attendance.png")
    M.click("text=Reports"); M.wait_for_selector("text=Daily Attendance"); M.wait_for_timeout(700); M.screenshot(path=f"{SHOTS}/18_reports.png")
    M.click("text=Employees"); M.wait_for_selector("text=Ahmed Mohamed"); M.screenshot(path=f"{SHOTS}/19_employees.png")
    # employee history + profile
    E.goto(base + "/#/history"); E.wait_for_selector("text=Attendance History"); E.wait_for_timeout(600); E.screenshot(path=f"{SHOTS}/20_history_mobile.png", full_page=True)
    # RBAC in the browser: employee cannot reach manager routes
    E.goto(base + "/#/dashboard"); E.wait_for_timeout(800); assert E.url.endswith("#/home"), E.url
    print("UI TEST PASSED. stats:", " ".join(stats.split()))


def main():
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "run.py")], env=ENV, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    subprocess.run([sys.executable, os.path.join(ROOT, "manage.py"), "create-admin", "boss"], env=ENV, cwd=ROOT, check=True)
    db = sqlite3.connect(DB); db.execute("INSERT INTO settings(key,value,updated_at) VALUES('min_checkout_gap_minutes','0','x')"); db.commit(); db.close()
    from playwright.sync_api import sync_playwright
    import urllib.request
    for _ in range(50):
        try: urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health"); break
        except Exception: time.sleep(0.2)
    base = f"http://127.0.0.1:{PORT}"
    problems = []
    rc = 0
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            mc = b.new_context(viewport={"width": 1366, "height": 860}, device_scale_factor=1)
            ec = b.new_context(viewport={"width": 390, "height": 800}, device_scale_factor=2, is_mobile=True, has_touch=True)
            for ctx_ in (mc, ec): ctx_.add_init_script(FAKE_CAM); ctx_.grant_permissions(["camera"], origin=base)
            M, E = mc.new_page(), ec.new_page()
            for pg, nm in ((M, "manager"), (E, "employee")):
                pg.on("pageerror", lambda e, nm=nm: problems.append(f"[{nm}] pageerror: {e}"))
                pg.on("console", lambda m, nm=nm: problems.append(f"[{nm}] console.{m.type}: {m.text}") if m.type == "error" else None)
            try:
                scenario(M, E, base, problems)
            except Exception as ex:
                rc = 1; print("SCENARIO FAILED:", repr(ex)[:400])
                for pg, nm in ((M, "M"), (E, "E")):
                    try:
                        pg.screenshot(path=f"{SHOTS}/FAIL_{nm}.png"); print(nm, "page text:", pg.inner_text("body")[:400].replace("\n", " | "))
                    except Exception as e2: print("shot fail", e2)
            b.close()
    finally:
        srv.terminate()
        out = srv.stdout.read().decode(errors="ignore") if srv.stdout else ""
        real = [x for x in problems if "401" not in x and "422" not in x]
        if real: print("BROWSER PROBLEMS:\n" + "\n".join(real[:20])); rc = rc or 1
        if "Traceback" in out: print("SERVER TRACEBACKS:\n" + out[-3000:]); rc = rc or 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
