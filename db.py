"""
db.py - SQLite persistence layer for AgreementFlow.

We use plain sqlite3 (no ORM) so the project has zero external
dependencies beyond Flask and python-docx.
"""
import sqlite3
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "instance", "agreementflow.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    role TEXT NOT NULL,        -- junior | senior | manager | founder | client
    email TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    client_name TEXT NOT NULL,
    stage INTEGER NOT NULL DEFAULT 1,      -- 1..5
    status TEXT NOT NULL DEFAULT 'in_progress', -- in_progress|with_client|approved|changes_requested
    cycle INTEGER NOT NULL DEFAULT 1,      -- increments every time client requests changes
    docx_path TEXT NOT NULL,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(created_by) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS document_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    version_number INTEGER NOT NULL,
    file_path TEXT NOT NULL,
    edited_by INTEGER NOT NULL,
    stage_at_edit INTEGER NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(document_id) REFERENCES documents(id),
    FOREIGN KEY(edited_by) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    user_name TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    stage INTEGER NOT NULL,
    details TEXT,
    timestamp TEXT NOT NULL,
    FOREIGN KEY(document_id) REFERENCES documents(id)
);

CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    cycle INTEGER NOT NULL,
    author TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(document_id) REFERENCES documents(id)
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    document_id INTEGER NOT NULL,
    message TEXT NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id)
);
"""

ROLE_BY_STAGE = {1: "junior", 2: "senior", 3: "manager", 4: "founder", 5: "client"}
STAGE_LABEL = {
    1: "Junior Draft",
    2: "Senior Review",
    3: "Manager Review",
    4: "Founder Sign-off",
    5: "Client Review",
}


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(reset=False):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    if reset and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def now():
    return datetime.utcnow().isoformat(timespec="seconds")


# ---------- Users ----------

def seed_users_if_empty():
    conn = get_conn()
    count = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
    if count == 0:
        users = [
            ("Alex Kim", "junior", "alex.kim@company.com"),
            ("Priya Shah", "senior", "priya.shah@company.com"),
            ("Marcus Lee", "manager", "marcus.lee@company.com"),
            ("Dana Wolfe", "founder", "dana.wolfe@company.com"),
            ("Jordan Blake", "client", "jordan.blake@clientco.com"),
        ]
        conn.executemany(
            "INSERT INTO users (name, role, email) VALUES (?, ?, ?)", users
        )
        conn.commit()
    conn.close()


def get_user(user_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    conn.close()
    return row


def get_users_by_role(role):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM users WHERE role=?", (role,)).fetchall()
    conn.close()
    return rows


def all_users():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
    conn.close()
    return rows


# ---------- Documents ----------

def create_document(title, client_name, docx_path, created_by):
    conn = get_conn()
    ts = now()
    cur = conn.execute(
        """INSERT INTO documents (title, client_name, stage, status, cycle,
           docx_path, created_by, created_at, updated_at)
           VALUES (?, ?, 1, 'in_progress', 1, ?, ?, ?, ?)""",
        (title, client_name, docx_path, created_by, ts, ts),
    )
    conn.commit()
    doc_id = cur.lastrowid
    conn.close()
    return doc_id


def get_document(doc_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    conn.close()
    return row


def list_documents():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM documents ORDER BY updated_at DESC").fetchall()
    conn.close()
    return rows


def update_document_stage(doc_id, stage, status):
    conn = get_conn()
    conn.execute(
        "UPDATE documents SET stage=?, status=?, updated_at=? WHERE id=?",
        (stage, status, now(), doc_id),
    )
    conn.commit()
    conn.close()


def bump_cycle_and_reset(doc_id):
    conn = get_conn()
    doc = conn.execute("SELECT cycle FROM documents WHERE id=?", (doc_id,)).fetchone()
    new_cycle = doc["cycle"] + 1
    conn.execute(
        "UPDATE documents SET stage=1, status='changes_requested', cycle=?, updated_at=? WHERE id=?",
        (new_cycle, now(), doc_id),
    )
    conn.commit()
    conn.close()
    return new_cycle


# ---------- Versions ----------

def add_version(document_id, file_path, edited_by, stage_at_edit, notes):
    conn = get_conn()
    count = conn.execute(
        "SELECT COUNT(*) c FROM document_versions WHERE document_id=?", (document_id,)
    ).fetchone()["c"]
    version_number = count + 1
    conn.execute(
        """INSERT INTO document_versions (document_id, version_number, file_path,
           edited_by, stage_at_edit, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (document_id, version_number, file_path, edited_by, stage_at_edit, notes, now()),
    )
    conn.commit()
    conn.close()
    return version_number


def list_versions(document_id):
    conn = get_conn()
    rows = conn.execute(
        """SELECT v.*, u.name as editor_name FROM document_versions v
           JOIN users u ON u.id = v.edited_by
           WHERE v.document_id=? ORDER BY v.version_number ASC""",
        (document_id,),
    ).fetchall()
    conn.close()
    return rows


# ---------- Audit log ----------

def log_action(document_id, user, action, stage, details=""):
    conn = get_conn()
    conn.execute(
        """INSERT INTO audit_log (document_id, user_id, user_name, role, action,
           stage, details, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (document_id, user["id"], user["name"], user["role"], action, stage, details, now()),
    )
    conn.commit()
    conn.close()


def get_audit_log(document_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM audit_log WHERE document_id=? ORDER BY id ASC", (document_id,)
    ).fetchall()
    conn.close()
    return rows


# ---------- Comments (client revision briefs) ----------

def add_comment(document_id, cycle, author, content):
    conn = get_conn()
    conn.execute(
        """INSERT INTO comments (document_id, cycle, author, content, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (document_id, cycle, author, content, now()),
    )
    conn.commit()
    conn.close()


def get_comments(document_id, cycle=None):
    conn = get_conn()
    if cycle is None:
        rows = conn.execute(
            "SELECT * FROM comments WHERE document_id=? ORDER BY cycle, id", (document_id,)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM comments WHERE document_id=? AND cycle=? ORDER BY id",
            (document_id, cycle),
        ).fetchall()
    conn.close()
    return rows


# ---------- Notifications ----------

def notify_role(role, document_id, message):
    users = get_users_by_role(role)
    conn = get_conn()
    ts = now()
    for u in users:
        conn.execute(
            """INSERT INTO notifications (user_id, document_id, message, is_read, created_at)
               VALUES (?, ?, ?, 0, ?)""",
            (u["id"], document_id, message, ts),
        )
    conn.commit()
    conn.close()


def get_notifications(user_id, unread_only=False):
    conn = get_conn()
    if unread_only:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE user_id=? AND is_read=0 ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 30",
            (user_id,),
        ).fetchall()
    conn.close()
    return rows


def mark_notifications_read(user_id):
    conn = get_conn()
    conn.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (user_id,))
    conn.commit()
    conn.close()
