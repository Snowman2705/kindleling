#!/usr/bin/env python3
"""Kindleling — a small KDE/Qt desktop app that emails books to your
Kindle's Send-to-Kindle address, converting unsupported formats with Calibre.

Usage:
    kindleling [FILE ...]        open the app with files queued
"""
import html
import json
import mimetypes
import os
import shutil
import smtplib
import ssl
import subprocess
import sys
import tempfile
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

import history
import metadata
import theme

from PyQt6.QtCore import (QEvent, QObject, QRegularExpression, QSize, QThread, Qt, QUrl,
                          pyqtSignal)
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QPixmap, QRegularExpressionValidator
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

APP_NAME = "Kindleling"
__version__ = "1.1.0"
_CONFIG_ROOT = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
CONFIG_DIR = _CONFIG_ROOT / "kindleling"
CONFIG_FILE = CONFIG_DIR / "config.json"

# Formats Amazon's Send to Kindle e-mail service accepts directly.
NATIVE = {".epub", ".pdf", ".doc", ".docx", ".txt", ".rtf", ".htm", ".html",
          ".png", ".gif", ".jpg", ".jpeg", ".bmp"}
# Formats we can convert to EPUB with Calibre's ebook-convert.
CONVERTIBLE = {".mobi", ".azw", ".azw3", ".azw4", ".fb2", ".fbz", ".lit",
               ".pdb", ".lrf", ".odt", ".cbz", ".cbr", ".cb7", ".djvu",
               ".snb", ".tcr", ".txtz", ".htmlz", ".md", ".markdown"}
MAX_BYTES = 50 * 1024 * 1024  # Amazon's per-email limit

PRESETS = {
    "Gmail": ("smtp.gmail.com", 587, "starttls"),
    "Outlook / Hotmail": ("smtp-mail.outlook.com", 587, "starttls"),
    "Yahoo": ("smtp.mail.yahoo.com", 465, "ssl"),
    "iCloud": ("smtp.mail.me.com", 587, "starttls"),
    "Fastmail": ("smtp.fastmail.com", 465, "ssl"),
    "Proton (Bridge)": ("127.0.0.1", 1025, "starttls"),
    "Custom": None,
}

DEFAULTS = {
    "kindle_email": "", "sender_email": "", "smtp_host": "", "smtp_port": 587,
    "security": "starttls", "username": "", "password": "",
    "convert_pdf": False, "preset": "Gmail",
}


# ---------------------------------------------------------------- config ----
def migrate_old_dirs():
    """Carry settings and history over from the app's old 'send-to-kindle' name."""
    for old, new in ((_CONFIG_ROOT / "send-to-kindle", CONFIG_DIR),
                     (history.DATA_DIR.parent / "send-to-kindle", history.DATA_DIR)):
        if old.is_dir() and not new.exists():
            try:
                old.rename(new)
            except OSError:
                pass

def load_config():
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text()))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_FILE)
    os.chmod(CONFIG_FILE, 0o600)


def is_configured(cfg):
    return all(cfg.get(k) for k in ("kindle_email", "sender_email", "smtp_host", "password"))


# --------------------------------------------------------------- sending ----
def smtp_connect(cfg):
    ctx = ssl.create_default_context()
    host, port = cfg["smtp_host"], int(cfg["smtp_port"])
    if cfg["security"] == "ssl":
        s = smtplib.SMTP_SSL(host, port, context=ctx, timeout=60)
    else:
        s = smtplib.SMTP(host, port, timeout=60)
        s.ehlo()
        if cfg["security"] == "starttls":
            s.starttls(context=ctx)
            s.ehlo()
    s.login(cfg["username"] or cfg["sender_email"], cfg["password"])
    return s


def deliver(smtp, msg):
    """Send msg, returning the server's final reply (e.g. '250 Ok: queued as X')."""
    smtp.ehlo_or_helo_if_needed()
    code, resp = smtp.mail(msg["From"])
    if code != 250:
        raise smtplib.SMTPSenderRefused(code, resp, msg["From"])
    code, resp = smtp.rcpt(msg["To"])
    if code not in (250, 251):
        smtp.rset()
        raise smtplib.SMTPRecipientsRefused({msg["To"]: (code, resp)})
    code, resp = smtp.data(msg.as_bytes())
    if code != 250:
        smtp.rset()
        raise smtplib.SMTPDataError(code, resp)
    return f"{code} {resp.decode(errors='replace')}"


def convert_to_epub(src: Path, workdir: Path, extra_args=()) -> Path:
    exe = shutil.which("ebook-convert")
    if not exe:
        raise RuntimeError("Calibre's ebook-convert is needed for this format "
                           "(sudo apt install calibre)")
    out = workdir / (src.stem + ".epub")
    proc = subprocess.run([exe, str(src), str(out), *extra_args], capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
        raise RuntimeError("Conversion failed: " + " ".join(tail))
    return out


def build_message(cfg, path: Path, subject=None, filename=None):
    msg = EmailMessage()
    msg["From"] = cfg["sender_email"]
    msg["To"] = cfg["kindle_email"]
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    is_pdf = path.suffix.lower() == ".pdf"
    msg["Subject"] = "convert" if (is_pdf and cfg.get("convert_pdf")) else (subject or path.stem)
    msg.set_content(f"Sent with {APP_NAME}.")
    ctype, _ = mimetypes.guess_type(path.name)
    if path.suffix.lower() == ".epub":
        ctype = "application/epub+zip"
    maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
    msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype,
                       filename=filename or path.name)
    return msg


def merged_details(file_meta, saved):
    """What we know about a book: details in the file, overridden by hand-entered ones."""
    out = metadata.empty()
    for src in (file_meta or {}, saved or {}):
        for k in metadata.FIELDS:
            v = str(src.get(k) or "").strip()
            if v:
                out[k] = v
    return out


def prepare_book(path: Path, saved, workdir: Path, status=lambda t: None):
    """Return (file to attach, details_embedded). Hand-entered details are written
    into a temporary copy — the original file is never touched here."""
    ext = path.suffix.lower()
    cover = (saved or {}).get("cover_path")
    cover = cover if cover and Path(cover).is_file() else None
    wants = metadata.has_details(saved) or bool(cover)
    workdir.mkdir(parents=True, exist_ok=True)
    if ext in CONVERTIBLE or (wants and ext in metadata.CONVERT_FOR_META):
        status("Converting to EPUB…")
        args = metadata.convert_args(saved, cover) if wants else []
        return convert_to_epub(path, workdir, args), wants
    if ext not in NATIVE:
        raise RuntimeError(f"Unsupported format {ext or '(none)'}")
    if wants and ext in metadata.WRITABLE and metadata.available():
        status("Adding book details…")
        out = workdir / path.name
        shutil.copy2(path, out)
        metadata.write(out, saved, cover)
        return out, True
    return path, False


class SendWorker(QObject):
    status = pyqtSignal(int, str)   # row, text
    finished = pyqtSignal(int, int)  # ok, failed

    def __init__(self, cfg, jobs):
        super().__init__()
        self.cfg, self.jobs = cfg, jobs  # jobs: list[(row, Path, file_meta)]

    def run(self):
        ok = failed = 0
        smtp = None
        with tempfile.TemporaryDirectory(prefix="kindleling-") as tmp:
            tmpdir = Path(tmp)
            for row, path, file_meta in self.jobs:
                saved = None
                try:
                    saved = history.get_book(path)
                except Exception:  # noqa: BLE001
                    pass
                info = merged_details(file_meta, saved)
                rec = {**info, "title": info["title"] or path.stem,
                       "file_name": path.name, "file_path": str(path),
                       "format": path.suffix.lower().lstrip("."),
                       "kindle_email": self.cfg["kindle_email"],
                       "sender_email": self.cfg["sender_email"]}
                try:
                    if not path.is_file():
                        raise RuntimeError("File not found")
                    send_path, embedded = prepare_book(
                        path, saved, tmpdir / str(row), lambda t: self.status.emit(row, t))
                    rec["size_bytes"] = path.stat().st_size
                    rec["converted"] = int(send_path.suffix.lower() != path.suffix.lower())
                    rec["sent_format"] = send_path.suffix.lower().lstrip(".")
                    rec["details_embedded"] = int(embedded)
                    if send_path.stat().st_size > MAX_BYTES:
                        raise RuntimeError("Larger than Amazon's 50 MB limit")
                    self.status.emit(row, "Sending…")
                    if smtp is None:
                        smtp = smtp_connect(self.cfg)
                    nice = metadata.display_name(info, path.stem) if info["title"] else send_path.stem
                    msg = build_message(self.cfg, send_path, subject=info["title"] or path.stem,
                                        filename=nice + send_path.suffix.lower())
                    rec["message_id"] = msg["Message-ID"]
                    try:
                        reply = deliver(smtp, msg)
                    except smtplib.SMTPServerDisconnected:
                        smtp = smtp_connect(self.cfg)
                        reply = deliver(smtp, msg)
                    rec.update(status="sent", smtp_response=reply)
                    self.status.emit(row, "✔ Sent – " + reply)
                    ok += 1
                except smtplib.SMTPAuthenticationError as e:
                    rec.update(status="failed", error=f"Login failed: {e}")
                    self.status.emit(row, "✘ Login failed – check settings / app password")
                    failed += 1
                except Exception as e:  # noqa: BLE001
                    rec.update(status="failed", error=str(e) or type(e).__name__)
                    self.status.emit(row, f"✘ {rec['error']}")
                    failed += 1
                try:
                    history.record(**rec)
                except Exception as e:  # noqa: BLE001
                    print("could not write history:", e, file=sys.stderr)
        if smtp is not None:
            try:
                smtp.quit()
            except Exception:  # noqa: BLE001
                pass
        self.finished.emit(ok, failed)


class MetaReader(QThread):
    """Reads the details stored inside queued books, off the GUI thread."""
    loaded = pyqtSignal(str, dict)

    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self.paths = list(paths)

    def run(self):
        for p in self.paths:
            if self.isInterruptionRequested():
                return
            try:
                meta, _ = metadata.read(p, want_cover=False)
            except Exception:  # noqa: BLE001
                meta = metadata.empty()
            self.loaded.emit(str(p), meta)


# -------------------------------------------------------------------- UI ----
class SettingsDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(460)
        self.cfg = dict(cfg)

        self.kindle = QLineEdit(cfg["kindle_email"])
        self.kindle.setPlaceholderText("yourname_abc@kindle.com")
        self.sender = QLineEdit(cfg["sender_email"])
        self.sender.setPlaceholderText("you@gmail.com")
        self.preset = QComboBox()
        self.preset.addItems(PRESETS.keys())
        self.host = QLineEdit(cfg["smtp_host"])
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(int(cfg["smtp_port"]))
        self.security = QComboBox()
        self.security.addItem("STARTTLS", "starttls")
        self.security.addItem("SSL/TLS", "ssl")
        self.security.addItem("None (insecure)", "none")
        self.security.setCurrentIndex(max(0, self.security.findData(cfg["security"])))
        self.user = QLineEdit(cfg["username"])
        self.user.setPlaceholderText("defaults to sender address")
        self.pw = QLineEdit(cfg["password"])
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw.setPlaceholderText("an app password is usually required")
        self.convert = QCheckBox("Ask Amazon to convert PDFs to Kindle format")
        self.convert.setChecked(bool(cfg.get("convert_pdf")))

        help_ = QLabel(
            "<small>1. Find your Kindle address at amazon.com → <i>Manage Your Content and "
            "Devices → Preferences → Personal Document Settings</i>.<br>"
            "2. Add the sender address to the <b>Approved Personal Document E-mail List</b> "
            "on the same page.<br>"
            "3. For Gmail/Yahoo/iCloud/Outlook, create an <b>app password</b> (requires 2-step "
            "verification) and use it here.</small>")
        help_.setWordWrap(True)
        help_.setTextFormat(Qt.TextFormat.RichText)

        form = QFormLayout()
        form.addRow("Kindle e-mail:", self.kindle)
        form.addRow("Send from:", self.sender)
        form.addRow("Provider:", self.preset)
        form.addRow("SMTP server:", self.host)
        form.addRow("Port:", self.port)
        form.addRow("Security:", self.security)
        form.addRow("Username:", self.user)
        form.addRow("Password:", self.pw)
        form.addRow("", self.convert)

        test = QPushButton("Test connection")
        test.clicked.connect(self.test_connection)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton(test, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(help_)
        lay.addLayout(form)
        lay.addWidget(buttons)

        self.preset.setCurrentText(cfg.get("preset", "Custom"))
        if not cfg["smtp_host"]:
            self.apply_preset(self.preset.currentText())
        self.preset.currentTextChanged.connect(self.apply_preset)
        self.sender.textEdited.connect(self.guess_preset)

    def guess_preset(self, text):
        domain = text.rpartition("@")[2].lower()
        guess = {"gmail.com": "Gmail", "googlemail.com": "Gmail",
                 "outlook.com": "Outlook / Hotmail", "hotmail.com": "Outlook / Hotmail",
                 "live.com": "Outlook / Hotmail", "yahoo.com": "Yahoo",
                 "icloud.com": "iCloud", "me.com": "iCloud", "fastmail.com": "Fastmail",
                 "proton.me": "Proton (Bridge)", "protonmail.com": "Proton (Bridge)"}.get(domain)
        if guess and guess != self.preset.currentText():
            self.preset.setCurrentText(guess)

    def apply_preset(self, name):
        p = PRESETS.get(name)
        if p:
            self.host.setText(p[0])
            self.port.setValue(p[1])
            self.security.setCurrentIndex(self.security.findData(p[2]))

    def values(self):
        return {
            "kindle_email": self.kindle.text().strip(),
            "sender_email": self.sender.text().strip(),
            "smtp_host": self.host.text().strip(),
            "smtp_port": self.port.value(),
            "security": self.security.currentData(),
            "username": self.user.text().strip(),
            "password": self.pw.text(),
            "convert_pdf": self.convert.isChecked(),
            "preset": self.preset.currentText(),
        }

    def test_connection(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            smtp_connect(self.values()).quit()
            QApplication.restoreOverrideCursor()
            QMessageBox.information(self, APP_NAME, "Connected and logged in successfully.")
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, f"Connection failed:\n{e}")

    def accept(self):
        v = self.values()
        if v["kindle_email"] and not v["kindle_email"].lower().endswith(("@kindle.com", "@kindle.cn", "@free.kindle.com")):
            if QMessageBox.question(self, APP_NAME,
                                    "That doesn't look like a Kindle address "
                                    "(…@kindle.com). Save anyway?") != QMessageBox.StandardButton.Yes:
                return
        super().accept()


class BookDetailsDialog(QDialog):
    """Edit title / author / series / date … for a book, with a cover."""

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = Path(path)
        self.ext = self.path.suffix.lower()
        self.setWindowTitle("Book details")
        self.setMinimumWidth(720)
        self.new_cover = None      # path of a cover the user picked this time
        self.file_cover = None     # bytes of the cover inside the file

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.file_meta, self.file_cover = metadata.read(self.path)
        finally:
            QApplication.restoreOverrideCursor()
        self.saved = history.get_book(self.path) or {}
        start = merged_details(self.file_meta, self.saved)

        # --- fields
        self.f = {}
        for k in ("title", "authors", "series", "publisher", "isbn", "tags"):
            self.f[k] = QLineEdit(start[k])
        self.f["authors"].setPlaceholderText("e.g. Elle Kay  (several: Elle Kay & Jo Bloggs)")
        self.f["tags"].setPlaceholderText("comma separated, e.g. romance, dark")
        self.f["isbn"].setPlaceholderText("optional")
        self.f["series_index"] = QLineEdit(start["series_index"])
        self.f["series_index"].setPlaceholderText("#")
        self.f["series_index"].setMaximumWidth(70)
        self.f["series_index"].setValidator(QRegularExpressionValidator(
            QRegularExpression(r"\d{0,4}(\.\d{0,2})?")))
        self.f["published"] = QLineEdit(start["published"])
        self.f["published"].setPlaceholderText("YYYY  or  YYYY-MM-DD")
        self.f["published"].setValidator(QRegularExpressionValidator(
            QRegularExpression(r"\d{0,4}(-\d{0,2}(-\d{0,2})?)?")))
        self.f["language"] = QComboBox()
        self.f["language"].setEditable(False)
        for code, name in metadata.LANGUAGES:
            self.f["language"].addItem(f"{name} ({code})" if code else name, code)
        i = self.f["language"].findData(start["language"])
        if i < 0 and start["language"]:
            self.f["language"].addItem(start["language"], start["language"])
            i = self.f["language"].count() - 1
        self.f["language"].setCurrentIndex(max(i, 0))
        self.f["description"] = QPlainTextEdit(start["description"])
        self.f["description"].setPlaceholderText("Blurb / summary (optional)")
        self.f["description"].setMinimumHeight(90)

        series_row = QHBoxLayout()
        series_row.addWidget(self.f["series"], 1)
        series_row.addWidget(QLabel("Book #"))
        series_row.addWidget(self.f["series_index"])

        form = QFormLayout()
        form.addRow("Title:", self.f["title"])
        form.addRow("Author:", self.f["authors"])
        form.addRow("Series:", series_row)
        form.addRow("Published:", self.f["published"])
        form.addRow("Publisher:", self.f["publisher"])
        form.addRow("Language:", self.f["language"])
        form.addRow("ISBN:", self.f["isbn"])
        form.addRow("Tags:", self.f["tags"])
        form.addRow("Description:", self.f["description"])

        # --- cover
        self.cover = QLabel()
        self.cover.setObjectName("coverPreview")
        self.cover.setFixedSize(150, 225)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pick = QPushButton("Choose cover…")
        pick.clicked.connect(self.choose_cover)
        self.reset_cover = QPushButton("Use file's cover")
        self.reset_cover.clicked.connect(self.use_file_cover)
        cov = QVBoxLayout()
        cov.addWidget(self.cover)
        cov.addWidget(pick)
        cov.addWidget(self.reset_cover)
        cov.addStretch()
        self.show_cover()

        # --- header / notes
        name = QLabel(f"<b>{html.escape(self.path.name)}</b>")
        name.setObjectName("dialogFile")
        name.setWordWrap(True)
        note = QLabel(self.format_note())
        note.setObjectName("dialogNote")
        note.setWordWrap(True)

        guess = QPushButton("✨  Guess from file name")
        guess.setToolTip("Fill empty fields from a file name like\n"
                         "'Title (Series Book 1) (Author) (site.sk)'")
        guess.clicked.connect(self.guess)
        reload_ = QPushButton("Reload from file")
        reload_.setToolTip("Discard edits and show what's stored inside the book file")
        reload_.clicked.connect(self.reload_from_file)
        self.write_orig = QCheckBox("Also save these details into the original file")
        writable = self.ext in metadata.WRITABLE and metadata.available() and self.path.is_file()
        self.write_orig.setEnabled(writable)
        self.write_orig.setToolTip("Changes the book file on disk. Without this, details are only "
                                   "added to the copy sent to your Kindle." if writable else
                                   "This format can't store book details.")

        tools = QHBoxLayout()
        tools.addWidget(guess)
        tools.addWidget(reload_)
        tools.addStretch()

        body = QHBoxLayout()
        body.addLayout(cov)
        body.addSpacing(10)
        body.addLayout(form, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(name)
        lay.addWidget(note)
        lay.addLayout(tools)
        lay.addLayout(body)
        lay.addWidget(self.write_orig)
        lay.addWidget(buttons)

    def format_note(self):
        if not self.path.is_file():
            return "The file is no longer on disk — details will be saved in your history only."
        if self.ext in metadata.NO_META:
            return (f"{self.ext[1:].upper()} files can't hold book details, so these are kept "
                    "in Kindleling's history only.")
        if self.ext in metadata.CONVERT_FOR_META:
            return (f"{self.ext[1:].upper()} can't hold book details, so it will be converted "
                    "to EPUB with these details when sent.")
        if not metadata.available():
            return "Install Calibre to add these details to the book when it's sent."
        return ("These details are added to the copy sent to your Kindle, so it shows the right "
                "title and author. Your original file stays untouched unless you tick the box below.")

    def values(self):
        v = {k: w.text().strip() for k, w in self.f.items() if isinstance(w, QLineEdit)}
        v["language"] = self.f["language"].currentData() or ""
        v["description"] = self.f["description"].toPlainText().strip()
        return v

    def set_values(self, meta, only_empty=False):
        for k, w in self.f.items():
            new = str(meta.get(k) or "")
            if only_empty and (not new or self.values().get(k)):
                continue
            if k == "language":
                i = w.findData(new)
                if i >= 0:
                    w.setCurrentIndex(i)
            elif k == "description":
                w.setPlainText(new)
            else:
                w.setText(new)

    def guess(self):
        g = metadata.guess_from_filename(self.path.name)
        before = self.values()
        if g["title"] and metadata.is_junk_title(before["title"], self.path.name):
            self.f["title"].setText(g["title"])
        self.set_values(g, only_empty=True)
        if before == self.values():
            QMessageBox.information(self, APP_NAME, "Nothing new could be guessed from the file "
                                    "name — the filled-in fields were left as they are.")

    def reload_from_file(self):
        self.set_values(self.file_meta)
        self.new_cover = None
        self.show_cover()

    def choose_cover(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose a cover image", str(self.path.parent),
                                           "Images (*.jpg *.jpeg *.png *.webp *.gif *.bmp)")
        if f:
            self.new_cover = f
            self.show_cover()

    def use_file_cover(self):
        self.new_cover = None
        self.saved["cover_path"] = None
        self.show_cover()

    def show_cover(self):
        pm = QPixmap()
        src = self.new_cover or self.saved.get("cover_path")
        if src and Path(src).is_file():
            pm.load(src)
        elif self.file_cover:
            pm.loadFromData(self.file_cover)
        if pm.isNull():
            self.cover.setPixmap(QPixmap())
            self.cover.setText("No cover")
        else:
            self.cover.setPixmap(pm.scaled(self.cover.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
        self.reset_cover.setEnabled(bool(src))

    def accept(self):
        v = self.values()
        if not metadata.valid_date(v["published"]):
            QMessageBox.warning(self, APP_NAME, "Published date should look like 2023 or 2023-05-01.")
            return
        keep_cover = bool(self.saved.get("cover_path"))
        cover = history.save_book(self.path, v, cover_path=self.new_cover, keep_cover=keep_cover)
        if self.write_orig.isChecked():
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                metadata.write(self.path, v, cover)
            except Exception as e:  # noqa: BLE001
                QApplication.restoreOverrideCursor()
                QMessageBox.warning(self, APP_NAME, f"Saved in Kindleling, but the file itself "
                                    f"couldn't be updated:\n{e}")
            else:
                QApplication.restoreOverrideCursor()
        super().accept()


SORT_ROLE = Qt.ItemDataRole.UserRole + 1
ID_ROLE = Qt.ItemDataRole.UserRole


class SortItem(QTreeWidgetItem):
    def __lt__(self, other):
        tree = self.treeWidget()
        col = tree.sortColumn() if tree else 0
        a, b = self.data(col, SORT_ROLE), other.data(col, SORT_ROLE)
        if a is None or b is None:
            return self.text(col).lower() < other.text(col).lower()
        return a < b


class HistoryTab(QWidget):
    HEADERS = ["Date", "Title", "Author", "Series", "Format", "Size", "Result"]
    WIDTHS = [158, 230, 150, 140, 95, 65, 80]

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search title, author, series, tags…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.reload)
        self.filter = QComboBox()
        self.filter.addItem("All", None)
        self.filter.addItem("Sent", "sent")
        self.filter.addItem("Failed", "failed")
        self.filter.currentIndexChanged.connect(self.reload)
        self.summary = QLabel()
        self.summary.setObjectName("summary")

        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(self.HEADERS))
        self.tree.setHeaderLabels(self.HEADERS)
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(False)
        self.tree.setAnimated(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.SortOrder.DescendingOrder)
        self.tree.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(True)
        hdr.setSectionsMovable(True)
        for c, w in enumerate(self.WIDTHS):
            self.tree.setColumnWidth(c, w)
        self.tree.itemExpanded.connect(self.build_details)
        self.tree.viewport().installEventFilter(self)
        self.panels = {}   # child item -> panel widget

        expand = QPushButton("Expand all")
        expand.clicked.connect(self.expand_all)
        collapse = QPushButton("Collapse all")
        collapse.clicked.connect(self.tree.collapseAll)
        edit = QPushButton("✎  Edit details…")
        edit.clicked.connect(lambda: self.edit_details())
        resend = QPushButton("Resend")
        resend.clicked.connect(lambda: self.resend())
        delete = QPushButton("Delete entry")
        delete.clicked.connect(self.delete)
        export = QPushButton("Export CSV…")
        export.clicked.connect(self.export)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.filter)
        top.addWidget(expand)
        top.addWidget(collapse)
        bottom = QHBoxLayout()
        bottom.addWidget(self.summary)
        bottom.addStretch()
        for b in (edit, resend, delete, export):
            bottom.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.tree)
        lay.addLayout(bottom)
        self.rows, self.by_id = [], {}
        self.reload()

    # --- building --------------------------------------------------------
    def reload(self, *_):
        open_ids = {self.tree.topLevelItem(i).data(0, ID_ROLE)
                    for i in range(self.tree.topLevelItemCount())
                    if self.tree.topLevelItem(i).isExpanded()}
        self.rows = history.search(self.search.text().strip(), self.filter.currentData())
        self.by_id = {r["id"]: r for r in self.rows}
        self.tree.setSortingEnabled(False)
        self.panels.clear()
        self.tree.clear()
        for rec in self.rows:
            fmt = rec["format"] or ""
            if rec["converted"]:
                fmt += f" → {rec['sent_format']}"
            ok = rec["status"] == "sent"
            series = rec.get("series") or ""
            if series and rec.get("series_index"):
                series += f" #{rec['series_index']}"
            size = rec["size_bytes"] or 0
            cells = [rec["sent_at"].replace("T", " ")[:16], rec["title"], rec.get("authors") or "",
                     series, fmt, f"{size / 1048576:.1f} MB" if size else "",
                     "✔ Sent" if ok else "✘ Failed"]
            it = SortItem(cells)
            it.setData(0, ID_ROLE, rec["id"])
            it.setData(0, SORT_ROLE, rec["sent_at"])
            it.setData(5, SORT_ROLE, size)
            it.setData(3, SORT_ROLE, (series.lower(), float(rec.get("series_index") or 0)))
            it.setToolTip(1, rec["file_path"])
            if not rec.get("authors"):
                it.setText(2, "— add author")
                it.setForeground(2, QColor("#6d5050"))
                it.setData(2, SORT_ROLE, "~")
            it.setForeground(6, QColor(theme.OK_GREEN if ok else theme.FAIL_RED))
            it.addChild(QTreeWidgetItem())          # placeholder → shows the ▸ arrow
            self.tree.addTopLevelItem(it)
        self.tree.setSortingEnabled(True)
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(0, ID_ROLE) in open_ids:
                it.setExpanded(True)
        s = history.stats()
        self.summary.setText(f"{s['books']} books delivered · {s['ok']} sends ok · "
                             f"{s['bad']} failed")

    def build_details(self, item):
        if item.parent() is not None or item.childCount() == 0:
            return
        child = item.child(0)
        if self.tree.itemWidget(child, 0) is not None:
            return
        rec = self.by_id.get(item.data(0, ID_ROLE))
        if not rec:
            return
        panel = self.detail_panel(rec)
        child.setFirstColumnSpanned(True)
        child.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.tree.setItemWidget(child, 0, panel)
        self.panels[id(child)] = (child, panel)
        self.fit_panel(child, panel)

    def fit_panel(self, child, panel):
        """Keep an expanded panel exactly as wide as the visible list."""
        width = max(480, self.tree.viewport().width() - self.tree.indentation() - 6)
        panel.setFixedWidth(width)
        lay = panel.layout()
        h = lay.heightForWidth(width) if lay.hasHeightForWidth() else panel.sizeHint().height()
        h = max(h, panel.minimumSizeHint().height())
        panel.setFixedHeight(h)
        child.setSizeHint(0, QSize(width, h))

    def eventFilter(self, obj, ev):
        if obj is self.tree.viewport() and ev.type() == QEvent.Type.Resize:
            for child, panel in list(self.panels.values()):
                try:
                    self.fit_panel(child, panel)
                except RuntimeError:   # item already deleted
                    pass
            self.tree.doItemsLayout()
        return super().eventFilter(obj, ev)

    def detail_panel(self, rec):
        panel = QWidget()
        panel.setObjectName("detailPanel")
        panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer = QHBoxLayout(panel)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(18)

        book = history.get_book(rec["file_path"]) or {}
        cover = QLabel()
        cover.setObjectName("coverThumb")
        cover.setFixedSize(84, 126)
        cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = QPixmap(book["cover_path"]) if book.get("cover_path") else QPixmap()
        if pm.isNull():
            cover.setPixmap(theme.pixmap(64))
        else:
            cover.setPixmap(pm.scaled(cover.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation))
        outer.addWidget(cover, 0, Qt.AlignmentFlag.AlignTop)

        def section(title, pairs):
            box = QVBoxLayout()
            box.setSpacing(4)
            head = QLabel(title)
            head.setObjectName("detailHead")
            box.addWidget(head)
            grid = QGridLayout()
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(3)
            for r, (k, v) in enumerate(pairs):
                key = QLabel(k)
                key.setObjectName("detailKey")
                val = QLabel(str(v) if v not in (None, "") else "—")
                val.setTextFormat(Qt.TextFormat.PlainText)
                val.setObjectName("detailVal" if v not in (None, "") else "detailMissing")
                val.setWordWrap(True)
                val.setMinimumWidth(60)
                val.setToolTip(str(v) if v not in (None, "") else "")
                val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                grid.addWidget(key, r, 0, Qt.AlignmentFlag.AlignTop)
                grid.addWidget(val, r, 1)
            grid.setColumnStretch(1, 1)
            box.addLayout(grid)
            box.addStretch()
            return box

        lang = rec.get("language") or ""
        lang = next((f"{n} ({c})" for c, n in metadata.LANGUAGES if c and c == lang), lang)
        series = rec.get("series") or ""
        if series and rec.get("series_index"):
            series += f"  ·  book {rec['series_index']}"
        desc = rec.get("description") or ""
        if len(desc) > 360:
            desc = desc[:357] + "…"
        outer.addLayout(section("BOOK", [
            ("Title", rec["title"]), ("Author", rec.get("authors")), ("Series", series),
            ("Published", rec.get("published")), ("Publisher", rec.get("publisher")),
            ("Language", lang), ("ISBN", rec.get("isbn")), ("Tags", rec.get("tags")),
            ("Description", desc)]), 3)

        ok = rec["status"] == "sent"
        fmt = (rec["format"] or "").upper()
        if rec["converted"]:
            fmt += f" → {(rec['sent_format'] or '').upper()} (converted)"
        outer.addLayout(section("DELIVERY", [
            ("File", rec["file_name"]), ("Folder", str(Path(rec["file_path"]).parent)),
            ("Sent to", rec["kindle_email"]),
            ("From", rec["sender_email"]), ("Format", fmt),
            ("Details", "added to the sent copy" if rec.get("details_embedded")
             else "not added"),
            ("Result", "Sent" if ok else "Failed"),
            ("Server reply" if ok else "Error", rec["smtp_response"] if ok else rec["error"]),
            ("Message-ID", rec["message_id"])]), 3)

        btns = QVBoxLayout()
        b_edit = QPushButton("✎  Edit details…")
        b_edit.clicked.connect(lambda: self.edit_details(rec))
        b_resend = QPushButton("Resend")
        b_resend.clicked.connect(lambda: self.resend([rec]))
        b_open = QPushButton("Open folder")
        b_open.setEnabled(Path(rec["file_path"]).parent.is_dir())
        b_open.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(Path(rec["file_path"]).parent))))
        for b in (b_edit, b_resend, b_open):
            btns.addWidget(b)
        btns.addStretch()
        outer.addLayout(btns)
        return panel

    def expand_all(self):
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setExpanded(True)

    # --- actions ---------------------------------------------------------
    def selected(self):
        ids = []
        for it in self.tree.selectedItems():
            top = it if it.parent() is None else it.parent()
            i = top.data(0, ID_ROLE)
            if i not in ids:
                ids.append(i)
        return [self.by_id[i] for i in ids if i in self.by_id]

    def edit_details(self, rec=None):
        rec = rec or next(iter(self.selected()), None)
        if not rec:
            QMessageBox.information(self, APP_NAME, "Select a book in the list first.")
            return
        if BookDetailsDialog(rec["file_path"], self).exec():
            self.reload()
            self.main.refresh_details(rec["file_path"])

    def resend(self, sel=None):
        sel = sel or self.selected()
        if not sel:
            return
        missing = [r["file_name"] for r in sel if not Path(r["file_path"]).is_file()]
        if missing:
            QMessageBox.warning(self, APP_NAME, "These files no longer exist:\n" + "\n".join(missing))
        self.main.add_files([r["file_path"] for r in sel if r["file_name"] not in missing])
        self.main.tabs.setCurrentIndex(0)

    def delete(self):
        sel = self.selected()
        if sel and QMessageBox.question(self, APP_NAME, f"Delete {len(sel)} history "
                                        "entr{}?".format("y" if len(sel) == 1 else "ies")) \
                == QMessageBox.StandardButton.Yes:
            history.delete([r["id"] for r in sel])
            self.reload()

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export history",
                                              str(Path.home() / "kindle-history.csv"),
                                              "CSV files (*.csv)")
        if path:
            history.export_csv(path, self.rows)
            QMessageBox.information(self, APP_NAME, f"Exported {len(self.rows)} entries to\n{path}")


class MainWindow(QMainWindow):
    def __init__(self, files):
        super().__init__()
        self.cfg = load_config()
        self.send_thread = None
        self.worker = None
        self.file_meta = {}      # path -> details read from inside the file
        self.readers = []        # running MetaReader threads
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.icon())
        self.resize(940, 620)
        self.setMinimumSize(720, 480)
        self.setAcceptDrops(True)

        self.target = QLabel()
        self.target.setObjectName("target")
        self.target.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Title", "Author", "Size", "Status"])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(True)
        for c, w in enumerate((300, 190, 80)):
            self.table.setColumnWidth(c, w)
        self.table.verticalHeader().setVisible(False)
        self.table.cellDoubleClicked.connect(lambda r, c: self.edit_details(r))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)

        self.hint = QWidget()
        self.hint.setObjectName("dropZone")
        self.hint.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        dz = QVBoxLayout(self.hint)
        dz.setSpacing(10)
        dz.addStretch()
        spider = QLabel()
        spider.setPixmap(theme.pixmap(96))
        spider.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dtitle = QLabel("Drop your books into the web")
        dtitle.setObjectName("dropTitle")
        dtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dtext = QLabel("or click <b>Add books…</b><br><small>EPUB, PDF, DOCX, TXT, RTF, HTML, "
                       "images — MOBI / AZW3 / FB2 / CBZ are converted to EPUB with Calibre</small>")
        dtext.setObjectName("dropText")
        dtext.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for wdg in (spider, dtitle, dtext):
            dz.addWidget(wdg)
        dz.addStretch()

        add = QPushButton("＋  Add books…")
        add.clicked.connect(self.pick_files)
        rem = QPushButton("Remove")
        rem.clicked.connect(self.remove_selected)
        clr = QPushButton("Clear sent")
        clr.clicked.connect(self.clear_sent)
        edit = QPushButton("✎  Edit details…")
        edit.setToolTip("Add or fix title, author, series, date, cover…  (or double-click a book)")
        edit.clicked.connect(lambda: self.edit_details())
        settings = QPushButton("⚙  Settings")
        settings.clicked.connect(self.open_settings)
        self.send = QPushButton("Send to Kindle  ➤")
        self.send.setObjectName("primary")
        self.send.setDefault(True)
        self.send.clicked.connect(self.start_send)

        row = QHBoxLayout()
        for b in (add, edit, rem, clr, settings):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(self.send)

        send_tab = QWidget()
        lay = QVBoxLayout(send_tab)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.addWidget(self.hint, 1)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)

        self.history = HistoryTab(self)
        self.history.layout().setContentsMargins(14, 14, 14, 14)
        self.tabs = QTabWidget()
        self.tabs.addTab(send_tab, "SEND")
        self.tabs.addTab(self.history, "HISTORY")
        self.tabs.currentChanged.connect(lambda i: i == 1 and self.history.reload())

        # header: logo + name + destination
        header = QWidget()
        header.setObjectName("header")
        header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 12, 18, 12)
        logo = QLabel()
        logo.setPixmap(theme.pixmap(64))
        title = QLabel("KINDLELING")
        title.setObjectName("title")
        sub = QLabel("Books, delivered by the widow")
        sub.setObjectName("subtitle")
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(title)
        names.addWidget(sub)
        hl.addWidget(logo)
        hl.addSpacing(8)
        hl.addLayout(names)
        hl.addStretch()
        hl.addWidget(self.target)

        # footer: credit + about
        footer = QWidget()
        footer.setObjectName("footer")
        footer.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(18, 6, 12, 6)
        credit = QLabel(f"{theme.CREDIT}  ·  v{__version__}")
        credit.setObjectName("credit")
        about = QPushButton("About")
        about.setFlat(True)
        about.setStyleSheet("QPushButton{border:none;padding:2px 8px;color:#a08c8c;background:transparent}"
                            "QPushButton:hover{color:#ff3b4e}")
        about.clicked.connect(self.show_about)
        fl.addWidget(credit)
        fl.addStretch()
        fl.addWidget(about)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(header)
        body = QVBoxLayout()
        body.setContentsMargins(14, 14, 14, 10)
        body.addWidget(self.tabs)
        cl.addLayout(body, 1)
        cl.addWidget(footer)
        self.setCentralWidget(central)

        self.refresh()
        self.add_files(files)

    # --- file list -------------------------------------------------------
    def add_files(self, paths):
        existing = {self.row_path(r) for r in range(self.table.rowCount())}
        new = []
        for p in paths:
            p = Path(p).expanduser().resolve()
            if p.is_dir():
                self.add_files(sorted(c for c in p.iterdir()
                                      if c.suffix.lower() in NATIVE | CONVERTIBLE))
                continue
            if str(p) in existing or not p.is_file():
                continue
            existing.add(str(p))
            r = self.table.rowCount()
            self.table.insertRow(r)
            name = QTableWidgetItem(p.name)
            name.setData(Qt.ItemDataRole.UserRole, str(p))
            name.setToolTip(str(p))
            self.table.setItem(r, 0, name)
            self.table.setItem(r, 1, QTableWidgetItem(""))
            self.table.setItem(r, 2, QTableWidgetItem(f"{p.stat().st_size / 1048576:.1f} MB"))
            ext = p.suffix.lower()
            status = ("Ready" if ext in NATIVE else
                      "Ready (will convert to EPUB)" if ext in CONVERTIBLE else
                      "✘ Unsupported format")
            prev = history.last_success(p)
            if prev and not status.startswith("✘"):
                status += f" · already sent {prev.replace('T', ' ')[:16]}"
            self.table.setItem(r, 3, QTableWidgetItem(status))
            self.show_row_details(r)
            if str(p) not in self.file_meta and metadata.can_carry(ext):
                new.append(p)
        if new and metadata.available():
            reader = MetaReader(new, self)
            reader.loaded.connect(self.on_meta_loaded, Qt.ConnectionType.QueuedConnection)
            reader.finished.connect(lambda rd=reader: self._reader_done(rd))
            self.readers.append(reader)
            reader.start()
        self.refresh()

    def _reader_done(self, reader):
        if reader in self.readers:
            self.readers.remove(reader)
        reader.deleteLater()

    def row_path(self, r):
        return self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)

    def rows_for(self, path):
        return [r for r in range(self.table.rowCount()) if self.row_path(r) == str(path)]

    def on_meta_loaded(self, path, meta):
        self.file_meta[path] = meta
        for r in self.rows_for(path):
            self.show_row_details(r)

    def refresh_details(self, path):
        for r in self.rows_for(path):
            self.show_row_details(r)

    def show_row_details(self, r):
        path = Path(self.row_path(r))
        info = merged_details(self.file_meta.get(str(path)), history.get_book(path))
        title_item, author_item = self.table.item(r, 0), self.table.item(r, 1)
        title_item.setText(info["title"] or path.name)
        if not metadata.can_carry(path.suffix):
            author_item.setText("—")
            author_item.setForeground(QColor("#6d5050"))
            author_item.setToolTip("This format can't hold book details")
        elif info["authors"]:
            series = f"  ·  {info['series']} #{info['series_index']}" if info["series"] else ""
            author_item.setText(info["authors"] + series)
            author_item.setForeground(QColor("#ecdede"))
            author_item.setToolTip("Double-click to edit book details")
        else:
            author_item.setText("＋ add details")
            author_item.setForeground(QColor(theme.BLOOD_GLOW))
            author_item.setToolTip("No author in this book — double-click to add title, "
                                   "author, date, cover…")

    def edit_details(self, row=None):
        if row is None:
            rows = sorted({i.row() for i in self.table.selectedIndexes()})
            if not rows:
                QMessageBox.information(self, APP_NAME, "Select a book in the list first "
                                        "(or double-click it).")
                return
            row = rows[0]
        path = self.row_path(row)
        if BookDetailsDialog(path, self).exec():
            self.file_meta.pop(path, None)
            self.refresh_details(path)
            self.history.reload()

    def pick_files(self):
        pattern = " ".join("*" + e for e in sorted(NATIVE | CONVERTIBLE))
        files, _ = QFileDialog.getOpenFileNames(
            self, "Choose books", str(Path.home()),
            f"Books ({pattern});;All files (*)")
        self.add_files(files)

    def remove_selected(self):
        if self.send_thread is not None:
            return
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
        self.refresh()

    def clear_sent(self):
        if self.send_thread is not None:
            return
        for r in reversed(range(self.table.rowCount())):
            if self.table.item(r, 3).text().startswith("✔"):
                self.table.removeRow(r)
        self.refresh()

    def refresh(self):
        empty = self.table.rowCount() == 0
        self.hint.setVisible(empty)
        self.table.setVisible(not empty)
        busy = self.send_thread is not None
        self.send.setEnabled(not empty and not busy)
        if is_configured(self.cfg):
            self.target.setText(f"<span style='color:#7d5d5d'>DELIVERING TO</span><br>"
                                f"<b style='color:#ff5468'>{self.cfg['kindle_email']}</b><br>"
                                f"<small style='color:#7d5d5d'>from {self.cfg['sender_email']}</small>")
        else:
            self.target.setText("<b style='color:#ff5468'>Not set up yet</b><br>"
                                "<small>click ⚙ Settings to add your Kindle address</small>")

    def show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle(f"About {APP_NAME}")
        box.setIconPixmap(theme.pixmap(96))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        box.setText(f"<h2 style='color:#e0102a;letter-spacing:2px'>KINDLELING</h2>"
                    f"<p>Version {__version__}</p>"
                    f"<p>Send your books to Kindle — straight from the desktop.</p>"
                    f"<p><a href='https://github.com/Snowman2705/kindleling'>"
                    f"github.com/Snowman2705/kindleling</a></p>"
                    f"<p style='color:#b3001a'><b>{theme.CREDIT}</b></p>"
                    f"<p style='color:#7d5d5d'><small>Settings: {CONFIG_DIR}<br>"
                    f"History: {history.DB_FILE}</small></p>")
        box.exec()

    # --- drag & drop -----------------------------------------------------
    def _drop_hover(self, on):
        self.hint.setProperty("hover", on)
        self.hint.style().unpolish(self.hint)
        self.hint.style().polish(self.hint)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drop_hover(True)

    def dragLeaveEvent(self, e):
        self._drop_hover(False)

    def dropEvent(self, e):
        self._drop_hover(False)
        self.add_files(u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile())

    # --- settings & send -------------------------------------------------
    def open_settings(self):
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec():
            self.cfg = dlg.values()
            save_config(self.cfg)
            self.refresh()

    def start_send(self):
        if not is_configured(self.cfg):
            self.open_settings()
            if not is_configured(self.cfg):
                return
        jobs = []
        for r in range(self.table.rowCount()):
            st = self.table.item(r, 3).text()
            if st.startswith("✔"):
                continue
            path = self.row_path(r)
            jobs.append((r, Path(path), self.file_meta.get(path)))
        if not jobs:
            QMessageBox.information(self, APP_NAME, "Everything in the list has already been sent.")
            return
        self.send_thread = QThread(self)
        self.worker = SendWorker(dict(self.cfg), jobs)
        self.worker.moveToThread(self.send_thread)
        self.send_thread.started.connect(self.worker.run)
        # Bound methods of this window -> queued to the GUI thread (never touch
        # widgets from the worker thread).
        self.worker.status.connect(self.set_status, Qt.ConnectionType.QueuedConnection)
        self.worker.finished.connect(self.done, Qt.ConnectionType.QueuedConnection)
        self.refresh()
        self.send_thread.start()

    def set_status(self, row, text):
        item = self.table.item(row, 3)
        if item is not None:
            item.setText(text)

    def done(self, ok, failed):
        # quit() is thread-safe; ask the worker thread's loop to exit, then join it.
        self.send_thread.quit()
        self.send_thread.wait()
        self.send_thread.deleteLater()
        self.worker.deleteLater()
        self.send_thread = self.worker = None
        self.refresh()
        self.history.reload()
        msg = f"Sent {ok} book{'s' if ok != 1 else ''}."
        if failed:
            msg += f" {failed} failed — see the Status column."
        else:
            msg += "\nThey'll appear on your Kindle in a few minutes."
        (QMessageBox.warning if failed else QMessageBox.information)(self, APP_NAME, msg)

    def closeEvent(self, e):
        if self.send_thread is not None:
            if QMessageBox.question(self, APP_NAME, "Still sending. Quit anyway?") \
                    != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            # Let the current e-mail finish rather than killing the thread mid-send.
            self.worker.status.disconnect()
            self.worker.finished.disconnect()
            self.send_thread.quit()
            self.send_thread.wait(15000)
        for rd in list(self.readers):
            rd.requestInterruption()
            rd.wait(5000)
        e.accept()


def main():
    if "--version" in sys.argv:
        print(f"{APP_NAME} {__version__}")
        return
    migrate_old_dirs()
    app = QApplication(sys.argv)
    app.setApplicationName("kindleling")
    app.setApplicationVersion(__version__)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName("kindleling")
    theme.apply(app)
    w = MainWindow([a for a in sys.argv[1:] if not a.startswith("-")])
    w.show()
    if not is_configured(w.cfg):
        w.open_settings()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
