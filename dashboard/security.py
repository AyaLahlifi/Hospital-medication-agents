"""Logins and roles, hash-chained audit log, backups. Stored beside the hospital database in
security.db (never in hospital.db), so that the accounts and the audit trail are kept apart from
the pharmacy data.

Limits (prototype): passwords are salted PBKDF2-SHA256 hashes (600 000 rounds), five wrong
passwords lock an account for five minutes, and the session lives in Streamlit's memory. This is
NOT hospital-grade authentication: no HTTPS by itself, no central directory (LDAP / SSO), no
multi-factor authentication, and anyone with access to the computer can read the database files."""
import hashlib, hmac, os, secrets, sqlite3, time
from contextlib import closing
from datetime import datetime
from functools import wraps
from pathlib import Path

from config import DB_PATH

ROLES = ("admin", "pharmacist", "viewer")


def _open(db_path):
    conn = sqlite3.connect(Path(db_path).with_name("security.db"), timeout=10)
    conn.executescript(
        "CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, hash BLOB, role TEXT,"
        " fails INTEGER DEFAULT 0, locked REAL DEFAULT 0);"
        "CREATE TABLE IF NOT EXISTS audit(n INTEGER PRIMARY KEY, at TEXT, user TEXT, action TEXT,"
        " detail TEXT, prev TEXT, hash TEXT);")
    return closing(conn)


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)


def has_users(db_path=DB_PATH):
    with _open(db_path) as c:
        return c.execute("SELECT 1 FROM users").fetchone() is not None


def add_user(name, password, role, db_path=DB_PATH):
    name = name.strip()
    if not name or len(password) < 8 or role not in ROLES:
        raise ValueError("Name required, password of at least 8 characters.")
    salt = secrets.token_bytes(16)
    with _open(db_path) as c, c:
        c.execute("INSERT INTO users(name, salt, hash, role) VALUES (?,?,?,?)",
                  (name, salt, _hash(password, salt), role))
    log("user_created", f"{name} ({role})", db_path)


def login(name, password, db_path=DB_PATH):
    """{'name', 'role'} or None. Five wrong passwords lock the account for 5 minutes."""
    with _open(db_path) as c, c:
        row = c.execute("SELECT salt, hash, role, fails, locked FROM users WHERE name=?", (name,)).fetchone()
        if not row or row[4] > time.time():
            return None
        ok = hmac.compare_digest(_hash(password, row[0]), row[1])
        fails = 0 if ok else row[3] + 1
        c.execute("UPDATE users SET fails=?, locked=? WHERE name=?",
                  (fails % 5, time.time() + 300 if fails >= 5 else 0, name))
    return {"name": name, "role": row[2]} if ok else None


def lock_remaining(name, db_path=DB_PATH):
    """Seconds before a locked account can sign in again (0 when it is not locked). Read only."""
    with _open(db_path) as c:
        row = c.execute("SELECT locked FROM users WHERE name=?", (str(name).strip(),)).fetchone()
    return max(0, int(row[0] - time.time())) if row and row[0] else 0


def user():
    try:
        import streamlit as st
        return st.session_state.get("user")
    except Exception:
        return None


def _digest(prev, at, who, action, detail):
    return hashlib.sha256("\x1f".join((prev, at, who, action, detail)).encode()).hexdigest()


def log(action, detail="", db_path=DB_PATH):
    who = (user() or {}).get("name", "system")
    at = datetime.now().isoformat(timespec="seconds")
    with _open(db_path) as c, c:
        c.execute("BEGIN IMMEDIATE")
        last = c.execute("SELECT hash FROM audit ORDER BY n DESC LIMIT 1").fetchone()
        prev = last[0] if last else ""
        c.execute("INSERT INTO audit(at,user,action,detail,prev,hash) VALUES (?,?,?,?,?,?)",
                  (at, who, action, detail, prev, _digest(prev, at, who, action, detail)))


def entries(db_path=DB_PATH):
    with _open(db_path) as c:
        return c.execute("SELECT n,at,user,action,detail,prev,hash FROM audit ORDER BY n").fetchall()


def chain_ok(db_path=DB_PATH):
    """False if a line was edited or removed from the middle of the log."""
    prev = ""
    for _, at, who, action, detail, p, h in entries(db_path):
        if p != prev or h != _digest(p, at, who, action, detail):
            return False
        prev = h
    return True


def backup(db_path=DB_PATH):
    folder = Path(db_path).parent / "backups"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    for source in (Path(db_path), Path(db_path).with_name("security.db")):
        if source.exists():
            with closing(sqlite3.connect(source)) as a, closing(sqlite3.connect(folder / f"{stamp}-{source.name}")) as b:
                a.backup(b)
    return stamp


def audited(func):
    """Refuses viewers, and records every successful action with its author."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        if (user() or {}).get("role") == "viewer":
            return {"ok": False, "action": func.__name__, "id_reco": None, "hint": None,
                    "message": "Your account is read-only.", "error": "forbidden"}
        result = func(*args, **kwargs)
        if result.get("ok"):
            log(func.__name__, str(result.get("message", "")), kwargs.get("db_path", DB_PATH))
        return result
    return wrapper
