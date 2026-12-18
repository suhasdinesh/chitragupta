#!/usr/bin/env bash
# Regenerates Resources/icon/AppIcon.icns from Resources/icon/chitragupta.svg (rendered by AppKit).
set -euo pipefail
cd "$(dirname "$0")/.."
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
swiftc -O scripts/render-svg.swift -o "$WORK/render"
SET="$WORK/AppIcon.iconset"
mkdir -p "$SET"
for size in 16 32 128 256 512; do
    "$WORK/render" Resources/icon/chitragupta.svg "$SET/icon_${size}x${size}.png" "$size"
    "$WORK/render" Resources/icon/chitragupta.svg "$SET/icon_${size}x${size}@2x.png" "$((size * 2))"
done
iconutil -c icns "$SET" -o Resources/icon/AppIcon.icns
echo "Wrote $(pwd)/Resources/icon/AppIcon.icns"
