#!/bin/bash
# Builds "MoBox.app" (Universal arm64 + x86_64) — swiftc only, no Xcode project.
set -euo pipefail

cd "$(dirname "$0")"
HERE="$(pwd -P)"
ROOT="$(cd .. && pwd -P)"
NAME="MoBox"
OUT="${1:-$HERE/build}"
git -C "$ROOT" diff --quiet HEAD -- && git -C "$ROOT" diff --cached --quiet HEAD -- || {
    echo "Build requires clean tracked source; commit or use a clean checkout." >&2; exit 1;
}
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd -P)"
DEST="$OUT/MoBox.app"
if [ -e "$DEST" ] || [ -L "$DEST" ]; then
    echo "Output already exists. Choose a new output directory; nothing was replaced." >&2
    exit 1
fi
STAGE="$(mktemp -d "$OUT/.mobox-build.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/MoBox.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/engine"
echo "Bundling only versioned engine inputs..."
python3 - "$ROOT" "$APP/Contents/Resources/engine" <<'PYTHON'
import os, shutil, subprocess, sys
from pathlib import Path
root, out = map(Path, sys.argv[1:])
paths = subprocess.check_output(["git","-C",str(root),"ls-files","-z","--","fixer","web"]).split(b"\0")
for name in filter(None,paths):
    relative = Path(os.fsdecode(name))
    src = root/relative
    if not src.is_file() or src.is_symlink() or src.resolve()!=src.absolute():
        raise SystemExit("Engine source is not an ordinary local file: " + str(relative))
    dest=out/relative
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dest)
PYTHON
cp "$HERE/Resources/update_helper.py" "$APP/Contents/Resources/update_helper.py"
cp "$HERE/icon-preview.png" "$APP/Contents/Resources/engine/MoBoxIcon.png"

cp "$HERE/Resources/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
cp "$HERE/Resources/benign-monster-octopus.png" "$APP/Contents/Resources/benign-monster-octopus.png"

COMMIT="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
BUILD_DATE="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key>            <string>MoBox</string>
    <key>CFBundleIdentifier</key>            <string>com.morad.mobox</string>
    <key>CFBundleName</key>                  <string>MoBox</string>
    <key>CFBundleDisplayName</key>           <string>MoBox</string>
    <key>CFBundleIconFile</key>              <string>AppIcon.icns</string>
    <key>CFBundlePackageType</key>           <string>APPL</string>
    <key>CFBundleShortVersionString</key>    <string>2.3.2</string>
    <key>CFBundleVersion</key>               <string>25</string>
    <key>MoBoxBuildCommit</key>              <string>${COMMIT}</string>
    <key>MoBoxBuildDate</key>                <string>${BUILD_DATE}</string>
    <key>LSMinimumSystemVersion</key>        <string>13.0</string>
    <key>NSHighResolutionCapable</key>       <true/>
    <key>NSPrincipalClass</key>              <string>NSApplication</string>
    <key>NSLocalNetworkUsageDescription</key>
    <string>MoBox discovers your Mi Box or Android TV on your home Wi-Fi and serves the Phone Web App on your local network.</string>
    <key>NSAppTransportSecurity</key>
    <dict>
        <key>NSAllowsLocalNetworking</key>    <true/>
    </dict>
</dict>
</plist>
PLIST

echo "Compiling Universal macOS Binary (arm64 + x86_64)..."
mkdir -p "$STAGE/arch"
for arch in arm64 x86_64; do
    swiftc -O \
        -swift-version 5 \
        -parse-as-library \
        -target "$arch-apple-macos13.0" \
        -o "$STAGE/arch/MoBox-$arch" \
        "$HERE"/Sources/{App,Model,Views,EngineSession}.swift
done

lipo -create \
    "$STAGE/arch/MoBox-arm64" \
    "$STAGE/arch/MoBox-x86_64" \
    -output "$APP/Contents/MacOS/MoBox"

codesign --force --deep --sign - "$APP"
lipo -info "$APP/Contents/MacOS/MoBox"
codesign --verify --deep --strict "$APP"
python3 - "$APP" "$DEST" <<'PYTHON'
import ctypes, os, sys
lib = ctypes.CDLL(None,use_errno=True)
if lib.renamex_np(os.fsencode(sys.argv[1]),os.fsencode(sys.argv[2]),4) != 0:
    n=ctypes.get_errno(); raise OSError(n,os.strerror(n))
PYTHON
echo "Built: $DEST"
