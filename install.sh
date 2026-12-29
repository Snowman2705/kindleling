#!/bin/bash
# Install Kindleling for the current user (no root needed).
set -euo pipefail
cd "$(dirname "$0")"

if ! python3 -c "import PyQt6.QtWidgets, PyQt6.QtSvg" 2>/dev/null; then
    echo "Kindleling needs PyQt6. On Ubuntu/Debian:  sudo apt install python3-pyqt6 python3-pyqt6.qtsvg" >&2
    exit 1
fi
command -v ebook-convert >/dev/null || \
    echo "Note: Calibre not found - MOBI/AZW3/FB2/CBZ conversion won't work (sudo apt install calibre)."

./build.sh
BIN="$HOME/.local/bin"
APPS="$HOME/.local/share/applications"
MENUS="$HOME/.local/share/kio/servicemenus"
ICONS="$HOME/.local/share/icons/hicolor"

install -Dm755 dist/kindleling "$BIN/kindleling"
install -Dm644 src/kindleling.svg "$ICONS/scalable/apps/kindleling.svg"
QT_QPA_PLATFORM=offscreen python3 - "$ICONS" <<'EOF' 2>/dev/null || true
import os, sys
sys.path.insert(0, "src")
from PyQt6.QtGui import QGuiApplication
app = QGuiApplication([])
import theme
for n in (16, 24, 32, 48, 64, 128, 256, 512):
    d = os.path.join(sys.argv[1], f"{n}x{n}", "apps")
    os.makedirs(d, exist_ok=True)
    theme.pixmap(n).save(os.path.join(d, "kindleling.png"))
EOF

MIME="application/epub+zip;application/pdf;application/x-mobipocket-ebook;application/vnd.amazon.ebook;application/x-fictionbook+xml;application/vnd.comicbook+zip;application/vnd.openxmlformats-officedocument.wordprocessingml.document;application/msword;application/rtf;text/plain;"

mkdir -p "$APPS"
cat > "$APPS/kindleling.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Kindleling
GenericName=Send to Kindle
Comment=Send books to your Kindle — by Snowman © 2026
Exec=$BIN/kindleling %F
Icon=kindleling
Terminal=false
Categories=Office;Viewer;
Keywords=kindle;ebook;epub;book;amazon;send;
MimeType=$MIME
StartupWMClass=kindleling
EOF

# Dolphin right-click action (KDE). Harmless on other desktops.
mkdir -p "$MENUS"
cat > "$MENUS/kindleling.desktop" <<EOF
[Desktop Entry]
Type=Service
MimeType=${MIME}inode/directory;
Actions=kindleling
X-KDE-Priority=TopLevel

[Desktop Action kindleling]
Name=Send to Kindle with Kindleling
Icon=kindleling
Exec=$BIN/kindleling %F
EOF
chmod +x "$APPS/kindleling.desktop" "$MENUS/kindleling.desktop"

gtk-update-icon-cache -f -t "$ICONS" >/dev/null 2>&1 || true
update-desktop-database "$APPS" >/dev/null 2>&1 || true
kbuildsycoca6 >/dev/null 2>&1 || kbuildsycoca5 >/dev/null 2>&1 || true

echo "Installed. Launch 'Kindleling' from your app menu, or run: kindleling [books...]"
