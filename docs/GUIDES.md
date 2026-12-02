# C.C.E - Guides (v2)

## 1. Install
`pip install -r requirements.txt` · `python manage.py gen-secrets` (put the values in `.env`, see `.env.example`) · `python manage.py migrate` · `python manage.py create-admin` · `python manage.py check` · `python run.py` (waitress). Docker: `docker build -t cce . && docker run -p 8080:8080 --env-file .env -v cce-data:/app/data cce`. Put a TLS reverse proxy in front (set `CCE_HTTPS=1`, and `CCE_TRUST_PROXY=1` only if it sets `X-Forwarded-For`).

## 2. Portals and roles
`/` shows the splash (real start-up checks, no fake progress) then three portals: Employee, Manager, Super Admin. An account can sign in only through its own portal. No public self-registration: the Super Admin creates managers; managers/Super Admin create employees. First sign-in forces a password change; employees then confirm profile and decide biometric consent. Password recovery sends a one-time link that expires in 30 minutes (needs SMTP) or an administrator can create a link and hand it over in person.

## 3. Attendance station (the ONLY way attendance is recorded)
1. Super Admin > Stations & Networks > Register station -> one-time activation code.
2. On the headquarters computer open `https://<host>/station`, enter the code once. The browser then holds a device credential cookie.
3. Add the headquarters network (CIDR) and turn on "Require company network". The server rejects station requests from other addresses.
4. Press F11 / "Full screen". For real lock-down also configure the OS kiosk mode (dedicated Windows/Linux user, auto-start browser in kiosk, no other apps).
Phones and tablets are rejected by user-agent. Revoke or rotate a station at any time; the change is effective immediately. This is device-credential + network control, **not** hardware attestation or proof of physical presence: use OS lock-down, a managed device and optionally mTLS at the proxy for stronger guarantees.

## 4. Camera
Built-in or USB webcam. Admin can pick a camera and capture resolution per station (Stations > Settings, choices are the cameras the station reported). Camera disconnection is shown on the station, retried automatically and raises an administrator alert via heartbeat. Camera access needs HTTPS (or localhost).

## 5. Face recognition / AI
See DEPLOY.md section 1. Models are not bundled. Without them the engine fails closed and no attendance can be recorded. Identification is 1:N on the server with a similarity threshold and a margin over the second-best employee; a server-issued single-use head-turn challenge provides liveness; an optional passive anti-spoof ONNX model adds screen/print detection. Tune thresholds under System Settings > Face recognition using Recognition performance statistics. The stub engine exists only for automated tests (`CCE_ENV=test CCE_STUB_ENGINE=1`).

## 6. Administration
Managers & Roles: permissions (manage employees, register faces, manage shifts, approve requests, view reports) and scope (all employees, or assigned employees and departments). Organization: departments, job titles, leave types. System Settings: company, attendance rules (grace, early check-in window, overtime, missing check-out), face thresholds, privacy/retention, backups. Logs & Security: audit trail (never deleted) and security events.

## 7. Shift engine
Multiple shifts per employee, overnight shifts (end earlier than start), lateness grace, early departure, overtime, missing check-out, approved leave. Corrections never overwrite silently: original values, actor and reason are kept in the record history.

## 8. Languages and themes
Arabic (RTL) and English, dark and light, switchable anywhere including the station; the choice is remembered.

## 9. Backups and privacy
Backups from System Settings or `python manage.py backup` / `restore`. Face templates are AES-256-GCM encrypted; images are not stored. Consent withdrawal deletes templates immediately; retention policy deletes data of long-deactivated employees. Obtain local legal/privacy review before collecting biometric data.
