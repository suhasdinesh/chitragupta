#!/usr/bin/env bash
# Installs Chitragupta for the current user on Ubuntu 24.04+ (no sudo; it tells you which apt packages to add).
#   linux/packaging/install.sh            install or update
#   linux/packaging/install.sh --check    only check what's missing
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
APP_HOME="$DATA/chitragupta"
VENV="$APP_HOME/venv"
BIN="$HOME/.local/bin"

missing=()
python3 -c 'import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1")' 2>/dev/null || missing+=(python3-gi gir1.2-gtk-4.0 gir1.2-adw-1)
python3 -c 'import gi; gi.require_version("AyatanaAppIndicator3","0.1")' 2>/dev/null || missing+=(gir1.2-ayatanaappindicator3-0.1)
command -v pw-record >/dev/null || missing+=(pipewire-bin)
command -v ffmpeg >/dev/null || missing+=(ffmpeg)
python3 -c 'import ensurepip' 2>/dev/null || missing+=(python3-venv)   # `import venv` alone passes without it
if [ ${#missing[@]} -gt 0 ]; then
    echo "Install these first, then run this again:"
    echo "  sudo apt install ${missing[*]}"
    exit 1
fi
[ "${1:-}" = "--check" ] && { echo "Everything Chitragupta needs is installed."; exit 0; }

echo "→ Python environment ($VENV)"
mkdir -p "$APP_HOME" "$BIN"
python3 -m venv --system-site-packages "$VENV"      # system GTK bindings (python3-gi) stay visible
"$VENV/bin/pip" install --quiet --upgrade pip
# A regular (not editable) install, so the unpacked folder can be deleted afterwards. Developers: pip install -e.
"$VENV/bin/pip" install --quiet "$REPO/engine" "$REPO/linux"

# Google Calendar sign-in: the OAuth client file, when the package includes one (kept out of git).
[ -f "$HERE/google-oauth-client.json" ] && cp "$HERE/google-oauth-client.json" "$APP_HOME/google-oauth-client.json"

echo "→ Launchers"
cat > "$BIN/chitragupta-linux" <<SH
#!/bin/sh
exec "$VENV/bin/python" -m chitragupta_linux.app "\$@"
SH
cat > "$BIN/chitragupta-tray" <<SH
#!/bin/sh
exec "$VENV/bin/python" -m chitragupta_linux.tray "\$@"
SH
cat > "$BIN/chitragupta" <<SH
#!/bin/sh
exec "$VENV/bin/python" -m chitragupta.cli "\$@"
SH
chmod 755 "$BIN/chitragupta-linux" "$BIN/chitragupta-tray" "$BIN/chitragupta"

mkdir -p "$DATA/applications" "$CONFIG/autostart" "$DATA/icons/hicolor/scalable/apps"
sed "s|@BIN@|$BIN|" "$HERE/chitragupta.desktop" > "$DATA/applications/chitragupta.desktop"
sed "s|@BIN@|$BIN|" "$HERE/chitragupta-tray.desktop" > "$CONFIG/autostart/chitragupta-tray.desktop"
cp "$REPO/mac/Resources/icon/chitragupta.svg" "$DATA/icons/hicolor/scalable/apps/chitragupta.svg"
command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" || true

echo "→ Chrome extension"
rm -rf "$APP_HOME/chrome-extension"
cp -R "$REPO/browser/speaker-probe" "$APP_HOME/chrome-extension"
find "$APP_HOME/chrome-extension" -name '*.pem' -delete
"$VENV/bin/python" - "$APP_HOME" "$BIN/chitragupta" <<'PY'
import sys
from pathlib import Path
from chitragupta.platform_paths import chrome_hosts_dirs
from chitragupta.speakerlog import EXTENSION_ID, install_host
home, launcher = Path(sys.argv[1]), sys.argv[2]
for hosts in chrome_hosts_dirs():
    if hosts.parent.exists():  # only browsers that are installed for this user
        print("   helper for", hosts.parent.name, "→", install_host(home, [EXTENSION_ID], [launcher], hosts_dir=hosts))
PY

cat <<MSG

Chitragupta is installed.
  • Open it from the app grid (or run: chitragupta-linux). First run: Settings → Set Up / Repair downloads the
    speech model (about 3 GB).
  • The tray icon starts at login; start it now with: chitragupta-tray &
  • Chrome: chrome://extensions → Developer mode → Load unpacked → $APP_HOME/chrome-extension
MSG
