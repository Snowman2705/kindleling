"""SQLite storage: the history of everything sent, plus book details you've edited."""
import csv
import os
import sqlite3
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "kindleling"
DB_FILE = DATA_DIR / "history.db"
COVERS_DIR = DATA_DIR / "covers"

META_FIELDS = ["title", "authors", "series", "series_index", "published", "publisher",
               "language", "isbn", "tags", "description"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS sends (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sent_at       TEXT NOT NULL,              -- local ISO timestamp
    title         TEXT NOT NULL,              -- book title (file name if unknown)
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

-- Book details entered by hand (override what's inside the file).
CREATE TABLE IF NOT EXISTS books (
    file_path    TEXT PRIMARY KEY,
    title        TEXT, authors TEXT, series TEXT, series_index TEXT,
    published    TEXT, publisher TEXT, language TEXT, isbn TEXT,
    tags         TEXT, description TEXT,
    cover_path   TEXT,                        -- copy kept in COVERS_DIR
    updated_at   TEXT
);
"""

# Columns added to `sends` after 1.0.0 (migrated in place on older databases).
NEW_SEND_COLUMNS = ["authors", "series", "series_index", "published", "publisher",
                    "language", "isbn", "tags", "description", "details_embedded"]

COLUMNS = ["id", "sent_at", "title", "authors", "series", "series_index", "published",
           "publisher", "language", "isbn", "tags", "description", "file_name",
           "file_path", "size_bytes", "format", "sent_format", "converted",
           "details_embedded", "kindle_email", "sender_email", "status", "error",
           "message_id", "smtp_response"]


def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_FILE)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    have = {r["name"] for r in con.execute("PRAGMA table_info(sends)")}
    for col in NEW_SEND_COLUMNS:
        if col not in have:
            kind = "INTEGER NOT NULL DEFAULT 0" if col == "details_embedded" else "TEXT"
            con.execute(f"ALTER TABLE sends ADD COLUMN {col} {kind}")
    return con


# ---------------------------------------------------------------- sends ----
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
        cols = ["title", "authors", "series", "file_name", "kindle_email", "error",
                "publisher", "tags"]
        q += " AND (" + " OR ".join(f"{c} LIKE ?" for c in cols) + ")"
        args += [f"%{text}%"] * len(cols)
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
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- books ----
def get_book(file_path):
    """Details saved by hand for this file, or None."""
    with connect() as con:
        r = con.execute("SELECT * FROM books WHERE file_path = ?", (str(file_path),)).fetchone()
        return dict(r) if r else None


def save_book(file_path, meta, cover_path=None, keep_cover=True):
    """Save hand-entered details; also refresh past history rows for that file."""
    file_path = str(file_path)
    old = get_book(file_path) or {}
    cover = old.get("cover_path") if keep_cover else None
    if cover_path:
        cover = _store_cover(file_path, cover_path)
    vals = {k: str(meta.get(k) or "").strip() for k in META_FIELDS}
    with connect() as con:
        con.execute(
            f"INSERT INTO books (file_path, {', '.join(META_FIELDS)}, cover_path, updated_at) "
            f"VALUES (?, {', '.join('?' * len(META_FIELDS))}, ?, ?) "
            f"ON CONFLICT(file_path) DO UPDATE SET "
            + ", ".join(f"{k}=excluded.{k}" for k in META_FIELDS + ["cover_path", "updated_at"]),
            [file_path, *[vals[k] for k in META_FIELDS], cover,
             datetime.now().isoformat(timespec="seconds")])
        sets = {k: vals[k] for k in META_FIELDS if k != "title"}
        if vals["title"]:
            sets["title"] = vals["title"]
        con.execute(f"UPDATE sends SET {', '.join(f'{k}=?' for k in sets)} WHERE file_path = ?",
                    [*sets.values(), file_path])
    return cover


def _store_cover(file_path, src):
    import hashlib
    import shutil
    COVERS_DIR.mkdir(parents=True, exist_ok=True)
    ext = Path(src).suffix.lower() or ".jpg"
    dest = COVERS_DIR / (hashlib.sha1(file_path.encode()).hexdigest()[:16] + ext)
    if Path(src).resolve() != dest.resolve():
        shutil.copyfile(src, dest)
    return str(dest)
