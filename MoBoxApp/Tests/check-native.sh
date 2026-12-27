#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
swiftc -parse-as-library -target arm64-apple-macos13.0 -warnings-as-errors -typecheck Sources/*.swift
for test in ModelChecks EngineChecks ResourceProbe; do
  swiftc -O -parse-as-library -target arm64-apple-macos13.0 -warnings-as-errors Sources/{Model,EngineSession}.swift Tests/{Metrics,OfflineSession,"$test"}.swift -o "$tmp/$test"
  "$tmp/$test"
done
python3 -B Tests/UpdateChecks.py
# No production delegate, open(), foreground window, external network or real engine.
swiftc -O -parse-as-library -target arm64-apple-macos13.0 -warnings-as-errors Sources/{Model,EngineSession,Views}.swift Tests/{Metrics,OfflineSession,WindowProbe}.swift -o "$tmp/WindowProbe"
"$tmp/WindowProbe"
# Normal transport branch: our test child binds only ephemeral loopback. Has no TV/device tools.
f="$tmp/LoopFixture.app/Contents"
mkdir -p "$f/MacOS" "$f/Resources/engine/fixer"
cp Tests/fixture/Info.plist "$f/Info.plist"
cp Tests/fixture/fake_engine.py "$f/Resources/engine/fixer/web.py"
touch "$f/Resources/engine/fixer/__init__.py"
swiftc -O -parse-as-library -target arm64-apple-macos13.0 -warnings-as-errors Sources/{Model,EngineSession}.swift Tests/fixture/LoopFixture.swift -o "$f/MacOS/Verify"
"$f/MacOS/Verify"
