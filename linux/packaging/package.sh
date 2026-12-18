#!/usr/bin/env bash
# Builds the Linux preview package testers install: linux/build/chitragupta-linux-<version>-preview.tar.gz
#   linux/packaging/package.sh                  without Google Calendar sign-in
#   linux/packaging/package.sh --with-calendar  includes mac/Resources/google-oauth-client.json (kept out of git)
# Contains only what install.sh needs: engine source, the Linux app, the Chrome extension (never its .pem), the icon.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$REPO/linux/pyproject.toml" | head -1)"
NAME="chitragupta-linux-$VERSION-preview"
OUT="$REPO/linux/build"
STAGE="$(mktemp -d)/$NAME"
trap 'rm -rf "$(dirname "$STAGE")"' EXIT

mkdir -p "$STAGE/linux" "$STAGE/mac/Resources/icon" "$STAGE/browser" "$OUT"
rsync -a --exclude '__pycache__' "$REPO/engine/pyproject.toml" "$REPO/engine/uv.lock" "$REPO/engine/src" "$STAGE/engine/"
rsync -a --exclude '__pycache__' --exclude 'google-oauth-client.json' \
    "$REPO/linux/pyproject.toml" "$REPO/linux/chitragupta_linux" "$REPO/linux/packaging" "$STAGE/linux/"
rsync -a --exclude '*.pem' "$REPO/browser/speaker-probe" "$STAGE/browser/"
cp "$REPO/mac/Resources/icon/chitragupta.svg" "$STAGE/mac/Resources/icon/"
cp "$REPO/linux/TESTERS.md" "$STAGE/README.md"
cp "$REPO/LICENSE" "$STAGE/LICENSE"
printf '#!/usr/bin/env bash\nexec "$(dirname "$0")/linux/packaging/install.sh" "$@"\n' > "$STAGE/install.sh"
chmod 755 "$STAGE/install.sh" "$STAGE/linux/packaging/install.sh"

if [ "${1:-}" = "--with-calendar" ]; then
    cp "$REPO/mac/Resources/google-oauth-client.json" "$STAGE/linux/packaging/google-oauth-client.json"
fi
if find "$STAGE" -name '*.pem' | grep -q .; then echo "refusing: a .pem got into the package" >&2; exit 1; fi

COPYFILE_DISABLE=1 tar --no-mac-metadata --no-xattrs -C "$(dirname "$STAGE")" -czf "$OUT/$NAME.tar.gz" "$NAME"
echo "$OUT/$NAME.tar.gz ($(du -h "$OUT/$NAME.tar.gz" | cut -f1))"
