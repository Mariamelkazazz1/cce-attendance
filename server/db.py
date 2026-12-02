"""C.C.E database layer (SQLite, WAL) with versioned SQL migrations (server/migrations/NNN_name.sql)."""
import glob
import os
import sqlite3
import threading
from datetime import datetime, timezone

DB_PATH = os.environ.get("CCE_DB_PATH", os.path.join(os.path.dirname(__file__), "..", "data", "cce.db"))
MIGRATIONS_DIR = os.path.join(os.path.dirname(__file__), "migrations")
_local = threading.local()


def conn():
    """One connection per thread (autocommit; explicit BEGIN IMMEDIATE where atomicity matters)."""
    c = getattr(_local, "c", None)
    if c is None:
        os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
        c = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=NORMAL")
        _local.c = c
    return c


def migrate():
    """Apply every pending migration file in order, each inside one transaction."""
    c = conn()
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)")
    done = {r["version"] for r in c.execute("SELECT version FROM schema_migrations")}
    applied = []
    for path in sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "*.sql"))):
        name = os.path.basename(path)
        version = int(name.split("_", 1)[0])
        if version in done:
            continue
        sql = open(path, encoding="utf-8").read()
        c.execute("BEGIN IMMEDIATE")
        try:
            # executescript would COMMIT implicitly, so run statements one by one inside our transaction
            for stmt in _split(sql):
                c.execute(stmt)
            c.execute("INSERT INTO schema_migrations(version,name,applied_at) VALUES(?,?,?)",
                      (version, name, datetime.now(timezone.utc).isoformat()))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        applied.append(name)
    return applied


def _split(sql):
    out, buf = [], ""
    for line in sql.splitlines():
        if line.strip().startswith("--"):
            continue
        buf += line + "\n"
        if sqlite3.complete_statement(buf):
            if buf.strip():
                out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


init_db = migrate  # backwards-compatible name


def schema_version():
    r = conn().execute("SELECT MAX(version) v FROM schema_migrations").fetchone()
    return r["v"] if r else 0


def reset_thread_connection():
    c = getattr(_local, "c", None)
    if c is not None:
        c.close()
        _local.c = None


def q(sql, args=()):
    return conn().execute(sql, args).fetchall()


def q1(sql, args=()):
    return conn().execute(sql, args).fetchone()


def x(sql, args=()):
    return conn().execute(sql, args)
