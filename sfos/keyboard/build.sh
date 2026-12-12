#!/bin/sh
# Builds cella's keyboard bridge app (cella.keyboard): Android's input method
# that hands text fields to the Sailfish OS keyboard. No Gradle; the same steps
# and tools as sfos/oneback/build.sh, which says where an AOSP tree has them.
# Output: build/keyboard.apk.
#
#   ANDROID_JAR  android.jar of API 36
#   BUILD_TOOLS  a folder with aapt2, d8, zipalign and apksigner
#
# The signing key is keyboard.keystore in this folder, made on the first build.
# Keep it (Android installs an update only with the same signature) and never
# commit it.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
VERSION=1.0
VERSION_CODE=1

: "${ANDROID_JAR:?set ANDROID_JAR to an android.jar of API 36}"
: "${BUILD_TOOLS:?set BUILD_TOOLS to a folder with aapt2, d8, zipalign and apksigner}"
KEYSTORE=${KEYSTORE:-$here/keyboard.keystore}
BT=$BUILD_TOOLS

out=$here/build
rm -rf "$out"
mkdir -p "$out/gen" "$out/classes" "$out/dex"

"$BT/aapt2" compile --dir "$here/res" -o "$out/res.zip"
"$BT/aapt2" link -I "$ANDROID_JAR" --manifest "$here/AndroidManifest.xml" \
    -o "$out/base.apk" "$out/res.zip" --java "$out/gen" \
    --min-sdk-version 31 --target-sdk-version 35 \
    --version-code $VERSION_CODE --version-name $VERSION
javac --release 17 -Xlint:all -Xlint:-options -Werror -classpath "$ANDROID_JAR" -d "$out/classes" \
    $(find "$here/src" "$out/gen" -name '*.java')
"$BT/d8" --release --lib "$ANDROID_JAR" --min-api 31 --output "$out/dex" \
    $(find "$out/classes" -name '*.class')
cp "$out/base.apk" "$out/unsigned.apk"
python3 -I -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1], "a", zipfile.ZIP_DEFLATED).write(sys.argv[2], "classes.dex")' \
    "$out/unsigned.apk" "$out/dex/classes.dex"
"$BT/zipalign" -f -p 4 "$out/unsigned.apk" "$out/aligned.apk"

if [ ! -f "$KEYSTORE" ]; then
    (umask 077; keytool -genkeypair -keystore "$KEYSTORE" -storepass cellakeyboard -keypass cellakeyboard \
        -alias keyboard -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=cella keyboard")
fi
"$BT/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:cellakeyboard --key-pass pass:cellakeyboard \
    --out "$out/keyboard.apk" "$out/aligned.apk"
"$BT/apksigner" verify "$out/keyboard.apk"
echo "built: $out/keyboard.apk"
