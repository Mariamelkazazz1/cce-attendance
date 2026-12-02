# C.C.E - Deployment and Required External Components

Everything below must be provided **before go-live**. Nothing in this project simulates a successful face match:
without the model files the server refuses every face scan (fail-closed).

## 1. Face engine models (REQUIRED - not bundled)

Download two ONNX files from the OpenCV Model Zoo (https://github.com/opencv/opencv_zoo) and place them in `models/`:

| File | Source folder in opencv_zoo | License |
|---|---|---|
| `face_detection_yunet_2023mar.onnx` | `models/face_detection_yunet` | MIT |
| `face_recognition_sface_2021dec.onnx` | `models/face_recognition_sface` | Apache-2.0 |

(`face_recognition_sface_2021dec.onnx` is stored with Git LFS - use the "Download raw file" button, not a repository clone without LFS. A valid file is a few MB; a ~130-byte file is an LFS pointer.)

Verify: `python manage.py check` must print `face engine: READY`.

### Strongly recommended: passive anti-spoof model
The built-in liveness is an **active challenge**: the server issues a random sequence of head poses and measures them
from facial landmarks, requires the same person in every frame, rejects replayed frames and single-use challenges.
This stops printed photos and naive video replay. It does **not** make the system spoof-proof against a determined attacker
(e.g. a recorded video of the victim turning in every direction, a deepfake, a 3D mask).
Add a passive presentation-attack-detection model (e.g. a MiniFASNet-type classifier exported to ONNX) as `models/anti_spoof.onnx`
and set `CCE_REQUIRE_PAD=1`. Check your model's class order and input size against `OpenCVEngine.pad_real_probability` in
`server/biometric.py` before enabling it, and test it with your own camera hardware. For high-security use, run the scan on a
supervised company-owned device/kiosk instead of personal phones, and consider certified PAD (ISO/IEC 30107-3) software.

### Calibrate before trusting
`match_threshold` (default 0.40, cosine similarity) and `match_margin` are tunable in **System Settings**.
Test with real staff, different lighting and cameras; measure false accepts and false rejects; then adjust.

## 2. Secrets (REQUIRED)

    python manage.py gen-secrets

Set `CCE_JWT_SECRET` and `CCE_BIOMETRIC_KEY` in your secret manager / environment.
**Back up `CCE_BIOMETRIC_KEY`.** If it is lost, every stored face template becomes unreadable and all employees must re-register.
The server will not start without them.

## 3. First Super Admin

    CCE_ADMIN_PASSWORD='ChooseStrong#Pass1' python manage.py create-admin owner

(or omit the variable to be prompted). The password must be changed at first sign-in.
Then create departments, schedules, managers and employees from the Super Admin and Manager screens.

## 4. HTTPS (REQUIRED)

Browsers only allow camera access on `https://` or `localhost`, and session cookies must be `Secure`.
Run behind a TLS reverse proxy (nginx, Caddy, Cloudflare Tunnel, cloud load balancer) and set:

    CCE_HTTPS=1          # Secure cookies + HSTS
    CCE_TRUST_PROXY=1    # only if the proxy overwrites X-Forwarded-For

Disable response buffering for `/api/notifications/stream` (nginx: `proxy_buffering off;`) - this is the live manager alert channel.

## 5. Running

    pip install -r requirements.txt
    CCE_ENV=production CCE_DB_PATH=/var/lib/cce/cce.db python run.py     # waitress, threaded
    # or: docker build -t cce . && docker run -p 8080:8080 -v cce-data:/app/data --env-file cce.env cce

Run **one process** (many threads). Live notifications, rate limiting and the face-template cache are in-process.
To scale horizontally you would move these to Redis and the database to PostgreSQL.

## 6. Optional services

| Feature | What is required |
|---|---|
| Email notifications | SMTP account: `CCE_SMTP_HOST`, `CCE_SMTP_PORT`, `CCE_SMTP_USER`, `CCE_SMTP_PASSWORD`, `CCE_SMTP_FROM`; managers need an email address and must switch the option on in Alerts |
| Push when the app is closed | **Not included.** Browser alerts + sound work while C.C.E is open in a tab/installed app (Server-Sent Events). Background mobile push needs Firebase Cloud Messaging / Web Push (VAPID) credentials and a service worker |
| Backups | `python manage.py backup /path/cce-backup.db` on a schedule; encrypt and store off-server |

## 7. Data protection

* Biometric templates: AES-256-GCM, key from `CCE_BIOMETRIC_KEY`, bound to the employee id. Camera images are processed in memory and never stored. Nobody (including admins) can read templates through the application.
* Consent: employees consent in-app (versioned), or a manager records a signed paper form (recorded with the manager's identity). Withdrawal deletes the template immediately.
* Every sensitive action is in the audit log; failed logins, face mismatches, replayed challenges, rate-limit hits are in Security Events.
* This is a technical implementation. Have counsel review the consent text and retention rules against the Egyptian Personal Data Protection Law (Law 151 of 2020) and your internal policies before collecting biometrics.

## 8. Known limitations

* UI language is English. Arabic/RTL is not implemented (the logo itself contains the Arabic name).
* PDF export uses a Latin font; Arabic employee names will not be letter-joined in PDF. Use **Print** (browser, full Arabic support) or **Excel** for Arabic names.
* Single-server SQLite (WAL) is appropriate for hundreds of employees; use PostgreSQL beyond that.
* Leave/holiday calendars are not modelled; use manual entry (`On leave`) in Attendance Management. Weekends come from the schedule (default Fri/Sat).
