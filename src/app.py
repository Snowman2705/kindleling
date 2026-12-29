#!/usr/bin/env python3
"""Kindleling — a small KDE/Qt desktop app that emails books to your
Kindle's Send-to-Kindle address, converting unsupported formats with Calibre.

Usage:
    kindleling [FILE ...]        open the app with files queued
"""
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
import theme

from PyQt6.QtCore import QObject, QThread, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

APP_NAME = "Kindleling"
__version__ = "1.0.0"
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


def convert_to_epub(src: Path, workdir: Path) -> Path:
    exe = shutil.which("ebook-convert")
    if not exe:
        raise RuntimeError("Calibre's ebook-convert is needed for this format "
                           "(sudo apt install calibre)")
    out = workdir / (src.stem + ".epub")
    proc = subprocess.run([exe, str(src), str(out)], capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists():
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
        raise RuntimeError("Conversion failed: " + " ".join(tail))
    return out


def build_message(cfg, path: Path):
    msg = EmailMessage()
    msg["From"] = cfg["sender_email"]
    msg["To"] = cfg["kindle_email"]
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    is_pdf = path.suffix.lower() == ".pdf"
    msg["Subject"] = "convert" if (is_pdf and cfg.get("convert_pdf")) else path.stem
    msg.set_content(f"Sent with {APP_NAME}.")
    ctype, _ = mimetypes.guess_type(path.name)
    if path.suffix.lower() == ".epub":
        ctype = "application/epub+zip"
    maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
    msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype,
                       filename=path.name)
    return msg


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


class SendWorker(QObject):
    status = pyqtSignal(int, str)   # row, text
    finished = pyqtSignal(int, int)  # ok, failed

    def __init__(self, cfg, jobs):
        super().__init__()
        self.cfg, self.jobs = cfg, jobs  # jobs: list[(row, Path)]

    def run(self):
        ok = failed = 0
        smtp = None
        with tempfile.TemporaryDirectory(prefix="kindleling-") as tmp:
            tmpdir = Path(tmp)
            for row, path in self.jobs:
                rec = {"title": path.stem, "file_name": path.name, "file_path": str(path),
                       "format": path.suffix.lower().lstrip("."),
                       "kindle_email": self.cfg["kindle_email"],
                       "sender_email": self.cfg["sender_email"]}
                try:
                    if not path.is_file():
                        raise RuntimeError("File not found")
                    ext = path.suffix.lower()
                    send_path = path
                    if ext in CONVERTIBLE:
                        self.status.emit(row, "Converting to EPUB…")
                        send_path = convert_to_epub(path, tmpdir)
                    elif ext not in NATIVE:
                        raise RuntimeError(f"Unsupported format {ext or '(none)'}")
                    rec["size_bytes"] = path.stat().st_size
                    rec["converted"] = int(send_path != path)
                    rec["sent_format"] = send_path.suffix.lower().lstrip(".")
                    if send_path.stat().st_size > MAX_BYTES:
                        raise RuntimeError("Larger than Amazon's 50 MB limit")
                    self.status.emit(row, "Sending…")
                    if smtp is None:
                        smtp = smtp_connect(self.cfg)
                    msg = build_message(self.cfg, send_path)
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


class HistoryTab(QWidget):
    HEADERS = ["Date", "Book", "Format", "Size", "Kindle", "Result", "Server reply / error"]

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search history…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.reload)
        self.filter = QComboBox()
        self.filter.addItem("All", None)
        self.filter.addItem("Sent", "sent")
        self.filter.addItem("Failed", "failed")
        self.filter.currentIndexChanged.connect(self.reload)
        self.summary = QLabel()
        self.summary.setObjectName("summary")

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        hdr = self.table.horizontalHeader()
        for c in range(len(self.HEADERS)):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.doubleClicked.connect(self.show_details)

        resend = QPushButton("Resend")
        resend.clicked.connect(self.resend)
        details = QPushButton("Details")
        details.clicked.connect(self.show_details)
        delete = QPushButton("Delete entry")
        delete.clicked.connect(self.delete)
        export = QPushButton("Export CSV…")
        export.clicked.connect(self.export)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.filter)
        bottom = QHBoxLayout()
        bottom.addWidget(self.summary)
        bottom.addStretch()
        for b in (details, resend, delete, export):
            bottom.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.table)
        lay.addLayout(bottom)
        self.rows = []
        self.reload()

    def reload(self, *_):
        self.rows = history.search(self.search.text().strip(), self.filter.currentData())
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.rows))
        for r, rec in enumerate(self.rows):
            fmt = rec["format"] or ""
            if rec["converted"]:
                fmt += f" → {rec['sent_format']}"
            size = f"{rec['size_bytes'] / 1048576:.1f} MB" if rec["size_bytes"] else ""
            ok = rec["status"] == "sent"
            cells = [rec["sent_at"].replace("T", " "), rec["title"], fmt, size,
                     rec["kindle_email"] or "", "✔ Sent" if ok else "✘ Failed",
                     (rec["smtp_response"] if ok else rec["error"]) or ""]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, rec["id"])
                it.setToolTip(rec["file_path"] if c == 1 else text)
                if c == 5:
                    it.setForeground(QColor(theme.OK_GREEN if ok else theme.FAIL_RED))
                self.table.setItem(r, c, it)
        self.table.setSortingEnabled(True)
        s = history.stats()
        self.summary.setText(f"{s['books']} books delivered · {s['ok']} sends ok · "
                             f"{s['bad']} failed")

    def selected(self):
        ids = {self.table.item(i.row(), 0).data(Qt.ItemDataRole.UserRole)
               for i in self.table.selectedIndexes()}
        return [rec for rec in self.rows if rec["id"] in ids]

    def show_details(self, *_):
        sel = self.selected()
        if not sel:
            return
        rec = sel[0]
        text = "\n".join(f"{k}: {rec[k]}" for k in history.COLUMNS if rec[k] not in (None, ""))
        box = QMessageBox(QMessageBox.Icon.Information, "Send details", text, parent=self)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.exec()

    def resend(self):
        sel = self.selected()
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
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.icon())
        self.resize(940, 620)
        self.setMinimumSize(720, 480)
        self.setAcceptDrops(True)

        self.target = QLabel()
        self.target.setObjectName("target")
        self.target.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Book", "Size", "Status"])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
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
        settings = QPushButton("⚙  Settings")
        settings.clicked.connect(self.open_settings)
        self.send = QPushButton("Send to Kindle  ➤")
        self.send.setObjectName("primary")
        self.send.setDefault(True)
        self.send.clicked.connect(self.start_send)

        row = QHBoxLayout()
        for b in (add, rem, clr, settings):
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
        existing = {self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                    for r in range(self.table.rowCount())}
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
            self.table.setItem(r, 1, QTableWidgetItem(f"{p.stat().st_size / 1048576:.1f} MB"))
            ext = p.suffix.lower()
            status = ("Ready" if ext in NATIVE else
                      "Ready (will convert to EPUB)" if ext in CONVERTIBLE else
                      "✘ Unsupported format")
            prev = history.last_success(p)
            if prev and not status.startswith("✘"):
                status += f" · already sent {prev.replace('T', ' ')[:16]}"
            self.table.setItem(r, 2, QTableWidgetItem(status))
        self.refresh()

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
            if self.table.item(r, 2).text().startswith("✔"):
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
            st = self.table.item(r, 2).text()
            if st.startswith("✔"):
                continue
            jobs.append((r, Path(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole))))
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
        item = self.table.item(row, 2)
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
