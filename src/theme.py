"""Kindleling look & feel: blood red and black."""
import re
from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPalette, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QStyleFactory

CREDIT = "Developed by Snowman © 2026"

BLOOD = "#8a0010"
BLOOD_BRIGHT = "#d0021b"
BLOOD_GLOW = "#ff2a3d"
INK = "#0b0b0b"
OK_GREEN = "#5fd068"
FAIL_RED = "#ff4d5e"

ICON_SVG = r"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
  <defs>
    <radialGradient id="bg" cx="50%" cy="42%" r="70%">
      <stop offset="0" stop-color="#b3000f"/>
      <stop offset="0.55" stop-color="#6e0008"/>
      <stop offset="1" stop-color="#1a0002"/>
    </radialGradient>
    <radialGradient id="body" cx="38%" cy="30%" r="75%">
      <stop offset="0" stop-color="#3a3a3a"/>
      <stop offset="0.35" stop-color="#111"/>
      <stop offset="1" stop-color="#000"/>
    </radialGradient>
    <linearGradient id="glass" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#ff3b3b"/>
      <stop offset="1" stop-color="#c4000c"/>
    </linearGradient>
  </defs>

  <!-- background tile -->
  <rect x="8" y="8" width="240" height="240" rx="52" fill="url(#bg)"/>
  <rect x="8" y="8" width="240" height="240" rx="52" fill="none" stroke="#000" stroke-opacity=".55" stroke-width="6"/>

  <!-- faint web -->
  <g stroke="#000" stroke-opacity=".28" stroke-width="1.6" fill="none">
    <path d="M128 8V248M8 128H248M43 43L213 213M213 43L43 213"/>
    <path d="M128 40L190 66L216 128L190 190L128 216L66 190L40 128L66 66Z"/>
    <path d="M128 74L166 90L182 128L166 166L128 182L90 166L74 128L90 90Z"/>
  </g>

  <!-- silk thread the widow hangs from -->
  <path d="M128 8V74" stroke="#000" stroke-opacity=".7" stroke-width="2"/>

  <!-- legs: left side, mirrored for the right -->
  <g id="legs" fill="none" stroke="#000" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">
    <path d="M114 84 L80 50 L60 18"/>
    <path d="M111 92 L64 78 L28 66"/>
    <path d="M111 101 L62 122 L32 150"/>
    <path d="M115 109 L80 160 L62 214"/>
  </g>
  <use href="#legs" transform="translate(256 0) scale(-1 1)"/>

  <!-- leg tips a touch thinner -->
  <g fill="#000">
    <circle cx="80" cy="50" r="5"/><circle cx="64" cy="78" r="5"/>
    <circle cx="62" cy="122" r="5"/><circle cx="80" cy="160" r="5"/>
    <circle cx="176" cy="50" r="5"/><circle cx="192" cy="78" r="5"/>
    <circle cx="194" cy="122" r="5"/><circle cx="176" cy="160" r="5"/>
  </g>

  <!-- cephalothorax + head -->
  <ellipse cx="128" cy="96" rx="19" ry="21" fill="url(#body)"/>
  <ellipse cx="128" cy="76" rx="10" ry="8" fill="#000"/>
  <!-- abdomen -->
  <ellipse cx="128" cy="158" rx="46" ry="54" fill="url(#body)"/>
  <!-- gloss -->
  <ellipse cx="111" cy="132" rx="15" ry="20" fill="#fff" fill-opacity=".13" transform="rotate(-20 111 132)"/>
  <ellipse cx="121" cy="90" rx="6" ry="7" fill="#fff" fill-opacity=".12"/>

  <!-- the red hourglass -->
  <path d="M110 134 Q128 140 146 134 Q132 150 130.5 160 Q132 170 146 186 Q128 180 110 186 Q124 170 125.5 160 Q124 150 110 134Z"
        fill="url(#glass)" stroke="#5a0006" stroke-width="1.5"/>

  <!-- eyes -->
  <g fill="#ff2a2a">
    <circle cx="124" cy="72" r="2"/><circle cx="132" cy="72" r="2"/>
  </g>
</svg>
"""


def pixmap(size):
    r = QSvgRenderer(QByteArray(ICON_SVG.encode()))
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF(0, 0, size, size))
    p.end()
    return QPixmap.fromImage(img)


def icon():
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(pixmap(s))
    return ic


STYLESHEET = """
* { outline: none; }
QWidget { background: #0b0b0b; color: #ecdede; font-size: 10.5pt; }
QMainWindow, QDialog, QMessageBox { background: #0b0b0b; }
QLabel { background: transparent; }

#header {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 #3a0006, stop:0.45 #160203, stop:1 #0b0b0b);
    border-bottom: 2px solid #8a0010;
}
#header QWidget { background: transparent; }
#title { color: #e0102a; font-family: "Noto Serif", "DejaVu Serif", serif;
         font-size: 26pt; font-weight: 800; letter-spacing: 3px; }
#subtitle { color: #a08c8c; font-size: 10pt; letter-spacing: 1px; }
#target { color: #cbb6b6; }
#target b { color: #ff5468; }

#footer { background: #060606; border-top: 1px solid #2a0004; }
#footer QLabel { color: #7d5d5d; font-size: 9pt; }
#footer #credit { color: #c4001a; font-weight: bold; letter-spacing: 1px; }

QTabWidget::pane { border: 1px solid #3a0007; border-radius: 10px;
                   background: #0f0f0f; top: -1px; }
QTabBar::tab { background: #141414; color: #a99; padding: 9px 26px;
               border: 1px solid #2a0004; border-bottom: none;
               border-top-left-radius: 9px; border-top-right-radius: 9px;
               margin-right: 4px; font-weight: bold; letter-spacing: 1px; }
QTabBar::tab:selected { background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
                        stop:0 #c4001a, stop:1 #6e000c); color: #fff;
                        border-color: #ff2a3d; }
QTabBar::tab:hover:!selected { background: #2a0004; color: #fff; }

QPushButton { background: #181818; color: #eee; border: 1px solid #5a0008;
              border-radius: 7px; padding: 7px 16px; }
QPushButton:hover { background: #2a0004; border-color: #d0021b; color: #fff; }
QPushButton:pressed { background: #5a0008; }
QPushButton:disabled { color: #555; border-color: #262626; background: #121212; }
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #e0102a, stop:1 #7a0010);
    border: 1px solid #ff2a3d; color: #fff; font-weight: bold;
    padding: 9px 26px; letter-spacing: 1px; }
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ff2a3d, stop:1 #9a0014); }
QPushButton#primary:pressed { background: #6e000c; }
QPushButton#primary:disabled { background: #240709; color: #7a5a5a; border-color: #3a0007; }

QTableWidget { background: #0e0e0e; alternate-background-color: #160809;
               gridline-color: #24060a; border: 1px solid #3a0007;
               border-radius: 8px; selection-background-color: #8a0010;
               selection-color: #fff; }
QTableWidget::item { padding: 4px 6px; }
QHeaderView { background: transparent; }
QHeaderView::section { background: #1c0204; color: #ff5468; padding: 7px 6px;
                       border: none; border-bottom: 2px solid #8a0010;
                       border-right: 1px solid #2a0004; font-weight: bold; }
QTableCornerButton::section { background: #1c0204; border: none; }

QTreeWidget { background: #0e0e0e; alternate-background-color: #160809;
              border: 1px solid #3a0007; border-radius: 8px;
              selection-background-color: #8a0010; selection-color: #fff; }
QTreeWidget::item { padding: 5px 4px; border: none; }
QTreeWidget::item:hover { background: #22070a; }
QTreeWidget::item:selected { background: #8a0010; color: #fff; }
QTreeView::branch { background: transparent; }
QTreeView::branch:has-children:closed { image: url(@RIGHT@); }
QTreeView::branch:has-children:open { image: url(@DOWN@); }

#detailPanel { background: #130406; border: 1px solid #4a0009; border-left: 3px solid #d0021b;
               border-radius: 8px; margin: 4px 6px 8px 0; }
#detailPanel QLabel { background: transparent; }
#detailHead { color: #ff3b4e; font-weight: bold; letter-spacing: 2px; font-size: 9.5pt;
              padding-bottom: 2px; border-bottom: 1px solid #3a0007; }
#detailKey { color: #8f7474; }
#detailVal { color: #f0e4e4; }
#detailMissing { color: #5a4444; }
#coverThumb, #coverPreview { background: #160809; border: 1px solid #3a0007; border-radius: 6px;
                             color: #6d5050; }
#dialogFile { color: #ff5468; font-size: 11pt; }
#dialogNote { color: #a08c8c; padding-bottom: 4px; }

QPlainTextEdit { background: #141414; border: 1px solid #3a0007; border-radius: 6px;
                 padding: 4px 6px; color: #eee; selection-background-color: #8a0010; }
QPlainTextEdit:focus { border: 1px solid #e0102a; }

QLineEdit, QSpinBox, QComboBox {
    background: #141414; border: 1px solid #3a0007; border-radius: 6px;
    padding: 6px 8px; color: #eee; selection-background-color: #8a0010; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border: 1px solid #e0102a; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url(@DOWN@); width: 11px; height: 11px; }
QComboBox::down-arrow:on { image: url(@UP@); }
QSpinBox { padding-right: 24px; }
QSpinBox::up-button, QSpinBox::down-button { subcontrol-origin: border; width: 22px;
    border: none; border-left: 1px solid #3a0007; background: #1a0306; }
QSpinBox::up-button { subcontrol-position: top right; border-top-right-radius: 6px; }
QSpinBox::down-button { subcontrol-position: bottom right; border-bottom-right-radius: 6px; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: #5a0008; }
QSpinBox::up-arrow { image: url(@UP@); width: 9px; height: 9px; }
QSpinBox::down-arrow { image: url(@DOWN@); width: 9px; height: 9px; }
QComboBox QAbstractItemView { background: #141414; border: 1px solid #5a0008;
                              selection-background-color: #8a0010; color: #eee; }
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #8a0010;
                       border-radius: 4px; background: #141414; }
QCheckBox::indicator:checked { background: #d0021b; border-color: #ff2a3d; }

QScrollBar:vertical { background: #0b0b0b; width: 11px; margin: 0; }
QScrollBar:horizontal { background: #0b0b0b; height: 11px; margin: 0; }
QScrollBar::handle { background: #5a0008; border-radius: 5px; min-height: 30px; min-width: 30px; }
QScrollBar::handle:hover { background: #b3001a; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

QToolTip { background: #1c0204; color: #fff; border: 1px solid #d0021b; padding: 4px; }

#dropZone { border: 2px dashed #8a0010; border-radius: 16px; background: #0f0506; }
#dropZone[hover="true"] { border-color: #ff2a3d; background: #1e0306; }
#dropTitle { color: #ff3b4e; font-size: 15pt; font-weight: bold; }
#dropText { color: #9a8686; }
#summary { color: #a08c8c; }
"""


def _arrow_files():
    """Stylesheets need image files for arrows; write tiny SVGs to the cache."""
    import os
    from pathlib import Path
    d = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "kindleling"
    d.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, pts in (("down", "1,3 11,3 6,9"), ("up", "1,9 11,9 6,3"), ("right", "3,1 9,6 3,11")):
        f = d / f"arrow-{name}.svg"
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12">'
               f'<polygon points="{pts}" fill="{BLOOD_GLOW}"/></svg>')
        if not f.exists() or f.read_text() != svg:
            f.write_text(svg)
        paths[name] = f.as_posix()
    return paths


def apply(app):
    app.setStyle(QStyleFactory.create("Fusion"))
    pal = QPalette()
    for role, col in {
        QPalette.ColorRole.Window: "#0b0b0b", QPalette.ColorRole.WindowText: "#ecdede",
        QPalette.ColorRole.Base: "#0e0e0e", QPalette.ColorRole.AlternateBase: "#160809",
        QPalette.ColorRole.Text: "#ecdede", QPalette.ColorRole.Button: "#181818",
        QPalette.ColorRole.ButtonText: "#ecdede", QPalette.ColorRole.Highlight: BLOOD,
        QPalette.ColorRole.HighlightedText: "#ffffff", QPalette.ColorRole.Link: BLOOD_GLOW,
        QPalette.ColorRole.LinkVisited: BLOOD_BRIGHT, QPalette.ColorRole.ToolTipBase: "#1c0204",
        QPalette.ColorRole.ToolTipText: "#ffffff", QPalette.ColorRole.PlaceholderText: "#6d5a5a",
        QPalette.ColorRole.BrightText: BLOOD_GLOW, QPalette.ColorRole.Mid: "#3a0007",
    }.items():
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#555"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#555"))
    app.setPalette(pal)
    try:
        arrows = _arrow_files()
        css = (STYLESHEET.replace("@DOWN@", arrows["down"]).replace("@UP@", arrows["up"])
               .replace("@RIGHT@", arrows["right"]))
    except OSError:
        css = re.sub(r"url\(@\w+@\)", "none", STYLESHEET)
    app.setStyleSheet(css)
    app.setWindowIcon(icon())
