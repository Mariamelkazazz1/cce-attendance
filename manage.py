#!/usr/bin/env python3
"""C.C.E management CLI.
  python manage.py gen-secrets            print fresh secrets for the environment
  python manage.py migrate                apply pending database migrations
  python manage.py create-admin USER      create a Super Admin (prompts for password, or CCE_ADMIN_PASSWORD)
  python manage.py check                  verify secrets, database, migrations and face-engine models
  python manage.py backup [DEST]          consistent online copy of the database
  python manage.py restore FILE           restore a backup (stop the server first; current DB is kept as .before-restore)
"""
import base64
import getpass
import os
import secrets
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "gen-secrets":
        print("CCE_BIOMETRIC_KEY=" + base64.b64encode(secrets.token_bytes(32)).decode())
        print("# Store this in your secret manager. LOSING CCE_BIOMETRIC_KEY makes every face template unreadable (re-enrol everyone).")
        return
    from server import core, db, security
    if cmd == "migrate":
        applied = db.migrate()
        print("schema version:", db.schema_version(), "| applied now:", applied or "nothing")
    elif cmd == "create-admin":
        if len(sys.argv) < 3:
            sys.exit("usage: manage.py create-admin USERNAME")
        security.biometric_key()
        db.migrate()
        core.ensure_defaults()
        pw = os.environ.get("CCE_ADMIN_PASSWORD") or getpass.getpass("Password: ")
        probs = security.password_problems(pw)
        if probs:
            sys.exit("Password needs: " + ", ".join(probs))
        name = input("Full name: ") if sys.stdin.isatty() else "System Administrator"
        email = (input("Email (for password recovery, optional): ") if sys.stdin.isatty() else os.environ.get("CCE_ADMIN_EMAIL", "")).strip().lower() or None
        n = db.q1("SELECT COUNT(*) n FROM users WHERE role='admin'")["n"]
        now = core.iso(core.utcnow())
        db.x("INSERT INTO users(employee_code,username,full_name,email,role,password_hash,must_change_password,active,created_at,updated_at) "
             "VALUES(?,?,?,?,?,?,?,1,?,?)", (f"ADMIN-{n + 1}", sys.argv[2].lower(), name, email, "admin", security.hash_password(pw), 1, now, now))
        print("Super Admin created. The password must be changed at first sign-in.")
    elif cmd == "check":
        from server import ops
        from server.biometric import get_engine
        security.biometric_key()
        db.migrate()
        ok, why = get_engine().ready()
        print("secrets: OK\ndatabase:", db.DB_PATH, "| schema version", db.schema_version())
        print("face engine:", "READY" if ok else "NOT READY - " + why)
        print("passive anti-spoof model:", "installed" if ok and get_engine().pad_available() else "not installed (challenge-response liveness only)")
        print("admins:", db.q1("SELECT COUNT(*) n FROM users WHERE role='admin' AND active=1")["n"], "| stations:", db.q1("SELECT COUNT(*) n FROM devices WHERE active=1")["n"])
        print("email (SMTP):", "configured" if os.environ.get("CCE_SMTP_HOST") else "NOT configured (password-reset emails and email alerts will not be sent)")
    elif cmd == "backup":
        from server import ops
        if len(sys.argv) > 2:
            import sqlite3
            src = sqlite3.connect(db.DB_PATH)
            dst = sqlite3.connect(sys.argv[2])
            src.backup(dst)
            dst.close()
            src.close()
            print("backup written to", sys.argv[2])
        else:
            db.migrate()
            print("backup written to", os.path.join(ops.BACKUP_DIR, ops.create_backup("cli")))
    elif cmd == "restore":
        if len(sys.argv) < 3:
            sys.exit("usage: manage.py restore FILE")
        import sqlite3
        try:
            chk = sqlite3.connect(sys.argv[2])
            assert chk.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            chk.execute("SELECT 1 FROM schema_migrations LIMIT 1")
            chk.close()
        except Exception as e:
            sys.exit(f"Not a valid C.C.E backup: {e}")
        if os.path.exists(db.DB_PATH):
            shutil.copy2(db.DB_PATH, db.DB_PATH + ".before-restore")
        for ext in ("-wal", "-shm"):
            if os.path.exists(db.DB_PATH + ext):
                os.remove(db.DB_PATH + ext)
        shutil.copy2(sys.argv[2], db.DB_PATH)
        print("restored. Start the server again; run 'manage.py migrate' if the backup is older than the code.")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
