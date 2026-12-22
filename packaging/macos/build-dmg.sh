#!/bin/sh
# Build the macOS app and its disk image (Apple Silicon and Intel in one file).
#   ./packaging/macos/build-dmg.sh   ->  dist/deepin-jumplist_<version>_macos.dmg
# Needs macOS and a universal Python 3.12 such as the one from python.org.
# Set PYTHON to choose it. Set CODESIGN_IDENTITY to sign with a Developer ID;
# without it the app gets an ad-hoc signature.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$ROOT/deepin_jumplist/__init__.py")"
APP="Deepin Jumplist.app"
BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT

"${PYTHON:-python3}" -m venv "$BUILD/venv"
PY="$BUILD/venv/bin/python"
"$PY" -m pip install --quiet -r "$HERE/requirements.txt"
"$PY" "$HERE/make_universal.py"

ICNS="$BUILD/deepin-jumplist.icns"
export ICNS
"$PY" "$HERE/make_icon.py" "$ROOT/deepin_jumplist/resources/deepin-jumplist.svg" "$ICNS"
"$PY" -m PyInstaller --noconfirm --log-level WARN \
    --workpath "$BUILD/work" --distpath "$BUILD/dist" "$HERE/deepin-jumplist.spec"

if [ -n "${CODESIGN_IDENTITY:-}" ]; then
    codesign --force --deep --options runtime --timestamp --sign "$CODESIGN_IDENTITY" "$BUILD/dist/$APP"
fi
codesign --verify --deep --strict "$BUILD/dist/$APP"

mkdir "$BUILD/image"
ditto "$BUILD/dist/$APP" "$BUILD/image/$APP"
ln -s /Applications "$BUILD/image/Applications"
mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/deepin-jumplist_${VERSION}_macos.dmg"
hdiutil create -quiet -ov -volname "Deepin Jumplist" -srcfolder "$BUILD/image" -fs HFS+ -format UDZO "$OUT"
echo "Built $OUT"
