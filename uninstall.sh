#!/bin/bash
# Remove Kindleling. Pass --purge to also delete settings and send history.
set -u
rm -f "$HOME/.local/bin/kindleling" \
      "$HOME/.local/share/applications/kindleling.desktop" \
      "$HOME/.local/share/kio/servicemenus/kindleling.desktop"
find "$HOME/.local/share/icons/hicolor" -name 'kindleling.*' -delete 2>/dev/null
rm -rf "$HOME/.cache/kindleling"
if [ "${1:-}" = "--purge" ]; then
    rm -rf "$HOME/.config/kindleling" "$HOME/.local/share/kindleling"
    echo "Removed Kindleling, its settings and its history."
else
    echo "Removed Kindleling. Settings and history kept (use --purge to delete them)."
fi
