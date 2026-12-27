#!/bin/bash
# Host JVM tests only. No Android device, ADB, downloads, key stores or package installation.
set -euo pipefail
cd "$(dirname "$0")"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/mobox-jvm.XXXXXX")"
trap 'rm -rf -- "$tmp"' EXIT
python3 android_offline.py
python3 installer_offline.py
javac --release 11 -d "$tmp" ../src/com/morad/mobox/UpdateRelease.java ReleasePolicyTest.java
java -cp "$tmp" com.morad.mobox.ReleasePolicyTest
