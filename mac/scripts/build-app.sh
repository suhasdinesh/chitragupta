#!/usr/bin/env bash
# Builds Chitragupta.app (Dock + menu bar) into mac/build/ and ad-hoc signs it.
# Ad-hoc signatures change on every build, so macOS may ask for mic / system-audio
# permission again after a rebuild.
set -euo pipefail

cd "$(dirname "$0")/.."
swift build -c release

APP="build/Chitragupta.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$(swift build -c release --show-bin-path)/Chitragupta" "$APP/Contents/MacOS/Chitragupta"
cp Resources/icon/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"  # regenerate with scripts/make-icon.sh

# The engine travels inside the app (source + exact lockfile); its Python environment is installed per user by
# the setup assistant into ~/Library/Application Support/Chitragupta/engine-env. uv comes along so testers need
# nothing installed.
ENGINE_SRC="../engine"
rm -rf "$APP/Contents/Resources/engine"
mkdir -p "$APP/Contents/Resources/engine" "$APP/Contents/Resources/bin"
cp "$ENGINE_SRC/pyproject.toml" "$ENGINE_SRC/uv.lock" "$APP/Contents/Resources/engine/"
rsync -a --exclude '__pycache__' "$ENGINE_SRC/src" "$APP/Contents/Resources/engine/"
UV_BIN="$(readlink -f "$(command -v uv)")"
cp "$UV_BIN" "$APP/Contents/Resources/bin/uv"
chmod 755 "$APP/Contents/Resources/bin/uv"
codesign --force --sign - "$APP/Contents/Resources/bin/uv"

# The Chrome extension (record card + speaker names). The app copies it to its home folder for "Load unpacked";
# the manifest's "key" gives it the same id everywhere, which the native host allows.
rm -rf "$APP/Contents/Resources/chrome-extension"
rsync -a --exclude '*.pem' ../browser/speaker-probe/ "$APP/Contents/Resources/chrome-extension/"

# Google Calendar sign-in: the OAuth client (Desktop app) from Google Cloud, if present. Kept out of git.
if [ -f Resources/google-oauth-client.json ]; then
    cp Resources/google-oauth-client.json "$APP/Contents/Resources/google-oauth-client.json"
fi

VERSION="${VERSION:-0.2.0}"
BUILD="${BUILD:-$(date +%Y%m%d%H%M)}"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key><string>com.suhas.chitragupta</string>
    <key>CFBundleName</key><string>Chitragupta</string>
    <key>CFBundleDisplayName</key><string>Chitragupta</string>
    <key>CFBundleExecutable</key><string>Chitragupta</string>
    <key>CFBundleIconFile</key><string>AppIcon</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>${VERSION}</string>
    <key>CFBundleVersion</key><string>${BUILD}</string>
    <key>LSMinimumSystemVersion</key><string>26.0</string>
    <key>NSMicrophoneUsageDescription</key>
    <string>Chitragupta records your side of meetings.</string>
    <key>NSAudioCaptureUsageDescription</key>
    <string>Chitragupta records the other participants from your meeting app.</string>
    <key>NSAppleEventsUsageDescription</key>
    <string>Setup opens Terminal to install Claude Code and sign you in.</string>
</dict>
</plist>
PLIST

codesign --force --sign - "$APP"
echo "Built $(pwd)/$APP"

# --install: replace ~/Applications/Chitragupta.app with this build (Spotlight and Open at Login find it there).
if [ "${1:-}" = "--install" ]; then
    pkill -f "Chitragupta.app/Contents/MacOS/Chitragupta" || true
    mkdir -p "$HOME/Applications"
    rm -rf "$HOME/Applications/Chitragupta.app"
    ditto "$APP" "$HOME/Applications/Chitragupta.app"
    echo "Installed $HOME/Applications/Chitragupta.app"
fi
