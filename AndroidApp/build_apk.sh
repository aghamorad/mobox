#!/bin/bash
# Compiles MoBox.apk (Android 7.0+ / API 24+, works on 32-bit Mi Box 4 AND 64-bit Android phones)
# using plain javac + d8 + aapt2 + apksigner (zero Gradle).
set -euo pipefail

cd "$(dirname "$0")"
HERE="$PWD"
ROOT="$(cd .. && pwd)"

# Never write into docs/downloads or silently create a release signing identity.
# Use an explicit NEW output directory. Refuse even a previously empty one.
umask 077
if [[ $# != 2 || ( "$1" != "--unsigned" && "$1" != "--signed" ) ]]; then
    echo "Usage: $0 --unsigned|--signed /absolute/new-output-directory" >&2; exit 2
fi
mode="$1"; OUT="$2"
[[ "$OUT" == /* && ! -e "$OUT" && ! -L "$OUT" ]] || { echo "Output must be a new absolute directory" >&2; exit 2; }
if [[ "$mode" == --signed ]]; then
    : "${MOBOX_KEYSTORE:?Signing requires an explicitly provided existing keystore}"
    : "${MOBOX_KEY_ALIAS:?Missing signing alias}" "${MOBOX_STORE_PASSWORD:?Missing store password}" "${MOBOX_KEY_PASSWORD:?Missing key password}"
    [[ -f "$MOBOX_KEYSTORE" ]] || { echo "Keystore not found" >&2; exit 2; }
fi

# Explicit toolchain overrides support clean, isolated builds.
BT_DIR="${MOBOX_BUILD_TOOLS:-}"
ANDROID_JAR="${MOBOX_ANDROID_JAR:-}"
if [[ -z "$BT_DIR" && -x "$HOME/.cache/android-sdk/android-14/aapt2" ]]; then
    BT_DIR="$HOME/.cache/android-sdk/android-14"; ANDROID_JAR="$HOME/.cache/android-sdk/android-34/android.jar"
elif [[ -z "$BT_DIR" ]]; then
    sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
    BT_DIR="$sdk/build-tools/34.0.0"; ANDROID_JAR="$sdk/platforms/android-34/android.jar"
fi
[[ -x "$BT_DIR/aapt2" && -f "$ANDROID_JAR" ]] || { echo "Provide compatible Android build-tools and android.jar." >&2; exit 1; }
AAPT2="$BT_DIR/aapt2"; D8="$BT_DIR/d8"; ZIPALIGN="$BT_DIR/zipalign"; APKSIGNER="$BT_DIR/apksigner"

# Prefer JDK 17 so d8 never hits JDK 25+ NestHost issues
if [ -d "/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home" ]; then
    export JAVA_HOME="/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home"
    export PATH="$JAVA_HOME/bin:$PATH"
elif [ -d "/Library/Java/JavaVirtualMachines/temurin-17.jdk/Contents/Home" ]; then
    export JAVA_HOME="/Library/Java/JavaVirtualMachines/temurin-17.jdk/Contents/Home"
    export PATH="$JAVA_HOME/bin:$PATH"
fi

BUILD="$(mktemp -d "${TMPDIR:-/tmp}/mobox-apk.XXXXXX")"
trap 'rm -rf -- "$BUILD"' EXIT
mkdir "$BUILD/gen" "$BUILD/classes" "$BUILD/dex"
# Build from committed launcher/banner resources, without regenerating or modifying project files.
# 2. Compile resources with aapt2
"$AAPT2" compile --dir "$HERE/res" -o "$BUILD/res.zip"
"$AAPT2" link \
    -I "$ANDROID_JAR" \
    --manifest "$HERE/AndroidManifest.xml" \
    -o "$BUILD/unaligned.apk" \
    --java "$BUILD/gen" \
    "$BUILD/res.zip"

# 3. Compile Java sources (Java 11 bytecode for d8 desugaring to min-api 24)
javac --release 11 \
    -cp "$ANDROID_JAR" \
    -d "$BUILD/classes" \
    "$HERE"/src/com/morad/mobox/*.java \
    "$BUILD/gen/com/morad/mobox/R.java"

# 4. Package classes.jar and convert to classes.dex with d8
jar cf "$BUILD/classes.jar" -C "$BUILD/classes" .
"$D8" --lib "$ANDROID_JAR" --min-api 24 --output "$BUILD/dex" "$BUILD/classes.jar"

# 5. Add classes.dex into the APK
(cd "$BUILD/dex" && zip -q "$BUILD/unaligned.apk" classes.dex)

# 6. Align and sign the APK
"$ZIPALIGN" -f 4 "$BUILD/unaligned.apk" "$BUILD/aligned.apk"

if [[ "$mode" == --signed ]]; then
    artifact="MoBox.apk"
    "$APKSIGNER" sign --ks "$MOBOX_KEYSTORE" --ks-key-alias "$MOBOX_KEY_ALIAS" \
        --ks-pass env:MOBOX_STORE_PASSWORD --key-pass env:MOBOX_KEY_PASSWORD \
        --out "$BUILD/$artifact" "$BUILD/aligned.apk"
    "$APKSIGNER" verify "$BUILD/$artifact"
else
    artifact="MoBox-unsigned.apk"
    mv "$BUILD/aligned.apk" "$BUILD/$artifact"
fi
# Reserve a unique destination before publishing; never replace existing output or source.
mkdir -m 700 -- "$OUT"
mv "$BUILD/$artifact" "$OUT/$artifact"
ls -lh "$OUT/$artifact"
