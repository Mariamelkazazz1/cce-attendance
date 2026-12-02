# C.C.E - Cooperative Consulting Engineers: Smart Attendance

Face-recognition attendance with real-time manager alerts. Flask + SQLite backend, vanilla JS 3D glass UI (no build step).

    server/    API, rules, face flow, security, reports      static/   web app (employee, manager, super admin)
    tests/     backend e2e (pytest) + browser e2e (Playwright)   manage.py   admin CLI     DEPLOY.md   go-live checklist

Quick start (development, needs the model files - see DEPLOY.md):

    python manage.py gen-secrets            # export the two values
    CCE_ADMIN_PASSWORD='ChooseStrong#Pass1' python manage.py create-admin owner
    python manage.py check
    python run.py                           # http://127.0.0.1:8080

Roles: **Super Admin** (everything), **Manager** (employees, attendance, reports, alerts), **Employee** (own face scan, history, profile).

How a scan works: the employee opens the scan screen -> camera -> server issues a random head-pose challenge -> frames are checked for pose,
quality, identity consistency and replay -> matched against the employee's own encrypted templates (and must beat every other employee's)
-> attendance is written with a server timestamp in the company timezone -> an alert is stored for every manager and pushed live.

Tests: `CCE_ENV=test python -m pytest tests/test_e2e.py` and `python tests/ui_test.py`.
The tests use a clearly named stub engine that only loads when `CCE_ENV=test`; production never can.

## v2 documentation
- `docs/GUIDES.md` - install, portals, station setup, camera, AI, admin, shift engine
- `docs/API.md` - generated HTTP endpoint list
- `.env.example` - environment variables
- `DEPLOY.md` - required external components (face models, HTTPS, secrets) and known limitations
Tests: `pytest tests/test_v2.py`; UI: `python tests/ui_v2.py` (`UI_AR=1` adds the Arabic/RTL audit).
