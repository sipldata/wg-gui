#!/bin/sh
# Build wg-gui .deb and .rpm packages with nfpm.
set -e

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
PROJECT_ROOT=$(cd "$SCRIPT_DIR/.." && pwd)
OUT="$PROJECT_ROOT/packaging/output"
NFPM="$PROJECT_ROOT/.tools/nfpm"

if [ ! -x "$NFPM" ]; then
    echo "nfpm not found at $NFPM. Run: scripts/install-nfpm.sh" >&2
    exit 1
fi

mkdir -p "$OUT"
rm -f "$OUT"/*.deb "$OUT"/*.rpm

cd "$SCRIPT_DIR"

# Strip __pycache__ from the source tree so it doesn't end up in the package.
find "$PROJECT_ROOT/src" -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true

echo "→ building .deb"
"$NFPM" package --config nfpm.yaml --target "$OUT/" --packager deb

echo "→ building .rpm"
"$NFPM" package --config nfpm.yaml --target "$OUT/" --packager rpm

echo
echo "Output:"
ls -lh "$OUT/"
