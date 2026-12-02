"""Operations: backups, biometric/data retention, recognition performance, company network rule, background jobs."""
import ipaddress
import os
import re
import sqlite3
import threading
import time
from datetime import timedelta

from . import core, db, faceflow

BACKUP_DIR = os.environ.get("CCE_BACKUP_DIR", os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), "backups"))
NAME_RE = re.compile(r"^cce-\d{8}-\d{6}(-[a-z0-9]+)?\.db$")


# ---------------------------------------------------------------- backups
def create_backup(label=""):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = core.utcnow().strftime("%Y%m%d-%H%M%S")
    name = f"cce-{stamp}{'-' + re.sub('[^a-z0-9]', '', label.lower())[:12] if label else ''}.db"
    path = os.path.join(BACKUP_DIR, name)
    src = db.conn()
    dst = sqlite3.connect(path)
    try:
        src.backup(dst)  # consistent online copy
    finally:
        dst.close()
    os.chmod(path, 0o600)
    prune_backups()
    return name


def list_backups():
    if not os.path.isdir(BACKUP_DIR):
        return []
    out = []
    for n in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if NAME_RE.match(n):
            st = os.stat(os.path.join(BACKUP_DIR, n))
            out.append({"name": n, "size": st.st_size, "created_at": core.iso(core.utcnow().fromtimestamp(st.st_mtime, tz=core.timezone.utc))})
    return out


def backup_path(name):
    if not NAME_RE.match(name or ""):
        raise ValueError("Invalid backup name")
    p = os.path.join(BACKUP_DIR, name)
    if not os.path.isfile(p):
        raise FileNotFoundError(name)
    return p


def delete_backup(name):
    os.remove(backup_path(name))


def prune_backups():
    keep = max(1, core.setting_i("backup_keep"))
    for b in list_backups()[keep:]:
        try:
            os.remove(os.path.join(BACKUP_DIR, b["name"]))
        except OSError:
            pass


# ---------------------------------------------------------------- retention
def run_retention(actor_id=None):
    """Delete what policy says must not be kept. Audit rows are never purged."""
    now = core.utcnow()
    res = {}
    days = core.setting_i("retention_inactive_template_days")
    cutoff = core.iso(now - timedelta(days=days))
    # biometric templates of deactivated employees, once the grace period has passed
    uids = [r["id"] for r in db.q("SELECT u.id FROM users u WHERE u.active=0 AND u.updated_at<? AND EXISTS (SELECT 1 FROM face_templates ft WHERE ft.user_id=u.id)", (cutoff,))]
    for uid in uids:
        faceflow.delete_templates(uid, actor_id, f"retention: deactivated more than {days} days")
    res["templates_deleted_for_users"] = len(uids)
    res["recognition_events"] = db.x("DELETE FROM recognition_events WHERE created_at<?", (core.iso(now - timedelta(days=core.setting_i("retention_recognition_days"))),)).rowcount
    res["security_events"] = db.x("DELETE FROM security_events WHERE created_at<?", (core.iso(now - timedelta(days=core.setting_i("retention_security_days"))),)).rowcount
    res["challenges"] = db.x("DELETE FROM liveness_challenges WHERE created_at<?", (core.iso(now - timedelta(days=1)),)).rowcount + \
        db.x("DELETE FROM station_challenges WHERE created_at<?", (core.iso(now - timedelta(days=1)),)).rowcount
    res["sessions"] = db.x("DELETE FROM sessions WHERE expires_at<? OR revoked_at<?", (core.iso(now - timedelta(days=1)), core.iso(now - timedelta(days=7)))).rowcount
    res["password_resets"] = db.x("DELETE FROM password_resets WHERE expires_at<?", (core.iso(now - timedelta(days=7)),)).rowcount
    core.audit(actor_id, "RETENTION_RUN", "system", None, res)
    return res


# ---------------------------------------------------------------- company network rule
def network_allows(ip: str):
    """(allowed, reason). When 'require_company_network' is on, the request must come from an active company CIDR.
    Fails closed if the rule is on but no network is configured."""
    if not core.setting_i("require_company_network"):
        return True, ""
    nets = db.q("SELECT cidr FROM company_networks WHERE active=1")
    if not nets:
        return False, "NETWORK_NOT_CONFIGURED"
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False, "NETWORK_DENIED"
    for n in nets:
        try:
            if addr in ipaddress.ip_network(n["cidr"], strict=False):
                return True, ""
        except ValueError:
            continue
    return False, "NETWORK_DENIED"


MOBILE_UA = re.compile(r"Android|iPhone|iPad|iPod|Mobile|Tablet|Silk|Kindle", re.I)


def is_mobile_ua(ua):
    """Stations run on company computers only: phones and tablets are refused (defence in depth; the device credential is the real control)."""
    return bool(MOBILE_UA.search(ua or ""))


def valid_cidr(text):
    try:
        return str(ipaddress.ip_network(text.strip(), strict=False))
    except ValueError:
        raise ValueError("Invalid network. Use CIDR like 192.168.1.0/24 or a single address.")


# ---------------------------------------------------------------- recognition performance
def recognition_stats(days=30):
    since = core.iso(core.utcnow() - timedelta(days=days))
    rows = db.q("SELECT * FROM recognition_events WHERE created_at>=?", (since,))
    total = len(rows)
    ok = [r for r in rows if r["outcome"] == "SUCCESS"]
    by_outcome, by_day, by_device = {}, {}, {}
    for r in rows:
        by_outcome[r["outcome"]] = by_outcome.get(r["outcome"], 0) + 1
        d = core.local_date_str(core.parse_iso(r["created_at"]))
        x = by_day.setdefault(d, {"date": d, "success": 0, "failed": 0})
        x["success" if r["outcome"] == "SUCCESS" else "failed"] += 1
        y = by_device.setdefault(r["device_id"], {"device_id": r["device_id"], "success": 0, "failed": 0})
        y["success" if r["outcome"] == "SUCCESS" else "failed"] += 1
    names = {d["id"]: d["name"] for d in db.q("SELECT id,name FROM devices")}
    for y in by_device.values():
        y["device"] = names.get(y["device_id"], "-")
    scores = [r["score"] for r in ok if r["score"] is not None]
    durs = [r["duration_ms"] for r in rows if r["duration_ms"] is not None]
    return {"days": days, "total": total, "success": len(ok), "success_rate": round(100.0 * len(ok) / total, 1) if total else 0.0,
            "avg_score": round(sum(scores) / len(scores), 3) if scores else None, "min_score": round(min(scores), 3) if scores else None,
            "avg_duration_ms": int(sum(durs) / len(durs)) if durs else None, "by_outcome": by_outcome,
            "by_day": sorted(by_day.values(), key=lambda x: x["date"]), "by_device": list(by_device.values())}


# ---------------------------------------------------------------- background jobs
_started = False


def start_jobs():
    """Daily backup + retention. Single process only (see DEPLOY.md)."""
    global _started
    if _started or os.environ.get("CCE_ENV") == "test":
        return
    _started = True

    def loop():
        time.sleep(30)
        while True:
            try:
                if core.setting_i("backup_auto"):
                    last = list_backups()
                    if not last or (core.utcnow() - core.parse_iso(last[0]["created_at"])) > timedelta(hours=23):
                        core.audit(None, "BACKUP_AUTO", "system", None, {"name": create_backup("auto")})
                run_retention(None)
            except Exception as e:  # never kill the job thread
                try:
                    core.audit(None, "JOB_FAILED", "system", None, {"error": str(e)[:200]})
                except Exception:
                    pass
            time.sleep(6 * 3600)

    threading.Thread(target=loop, daemon=True, name="cce-jobs").start()
