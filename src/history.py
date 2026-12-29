"""SQLite history of everything sent to Kindle."""
import csv
import os
import sqlite3
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "kindleling"
DB_FILE = DATA_DIR / "history.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sends (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sent_at       TEXT NOT NULL,              -- local ISO timestamp
    title         TEXT NOT NULL,              -- file name without extension
    file_name     TEXT NOT NULL,
    file_path     TEXT NOT NULL,
    size_bytes    INTEGER,
    format        TEXT,                       -- original extension, e.g. epub
    sent_format   TEXT,                       -- what was attached (after conversion)
    converted     INTEGER NOT NULL DEFAULT 0,
    kindle_email  TEXT,
    sender_email  TEXT,
    status        TEXT NOT NULL,              -- 'sent' | 'failed'
    error         TEXT,
    message_id    TEXT,
    smtp_response TEXT
);
CREATE INDEX IF NOT EXISTS idx_sends_path ON sends(file_path);
CREATE INDEX IF NOT EXISTS idx_sends_time ON sends(sent_at);
"""

COLUMNS = ["id", "sent_at", "title", "file_name", "file_path", "size_bytes", "format",
           "sent_format", "converted", "kindle_email", "sender_email", "status",
           "error", "message_id", "smtp_response"]


def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_FILE)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def record(**fields):
    fields.setdefault("sent_at", datetime.now().isoformat(timespec="seconds"))
    keys = [k for k in COLUMNS if k in fields and k != "id"]
    with connect() as con:
        cur = con.execute(
            f"INSERT INTO sends ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
            [fields[k] for k in keys])
        return cur.lastrowid


def search(text="", status=None):
    q = "SELECT * FROM sends WHERE 1=1"
    args = []
    if text:
        q += " AND (title LIKE ? OR file_name LIKE ? OR kindle_email LIKE ? OR error LIKE ?)"
        args += [f"%{text}%"] * 4
    if status:
        q += " AND status = ?"
        args.append(status)
    q += " ORDER BY sent_at DESC, id DESC"
    with connect() as con:
        return [dict(r) for r in con.execute(q, args)]


def last_success(file_path):
    with connect() as con:
        r = con.execute("SELECT sent_at FROM sends WHERE file_path = ? AND status = 'sent' "
                        "ORDER BY sent_at DESC LIMIT 1", (str(file_path),)).fetchone()
        return r["sent_at"] if r else None


def delete(ids):
    with connect() as con:
        con.executemany("DELETE FROM sends WHERE id = ?", [(i,) for i in ids])


def stats():
    with connect() as con:
        r = con.execute("SELECT COUNT(*) total, "
                        "SUM(status='sent') ok, SUM(status='failed') bad, "
                        "COUNT(DISTINCT CASE WHEN status='sent' THEN file_path END) books "
                        "FROM sends").fetchone()
        return {k: r[k] or 0 for k in ("total", "ok", "bad", "books")}


def export_csv(path, rows=None):
    rows = search() if rows is None else rows
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
