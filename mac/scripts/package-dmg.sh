#!/usr/bin/env bash
# Builds a disk image for alpha testers: Chitragupta.app, an Applications shortcut and "Read Me First".
# Usage: scripts/package-dmg.sh [version]   →  build/Chitragupta-<version>.dmg
set -euo pipefail
cd "$(dirname "$0")/.."
export VERSION="${1:-0.2.0}"
./scripts/build-app.sh

STAGE="$(mktemp -d)/Chitragupta"
mkdir -p "$STAGE"
ditto build/Chitragupta.app "$STAGE/Chitragupta.app"
ln -s /Applications "$STAGE/Applications"
cp ../docs/ALPHA-TESTERS.md "$STAGE/Read Me First.md"
cp ../docs/RELEASE-NOTES.md "$STAGE/What's New.md"

DMG="build/Chitragupta-$VERSION.dmg"
rm -f "$DMG"
hdiutil create -volname "Chitragupta $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null
rm -rf "$(dirname "$STAGE")"
echo "Built $(pwd)/$DMG ($(du -h "$DMG" | cut -f1))"
