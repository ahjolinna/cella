#!/bin/sh
# Builds OneBack (https://github.com/lorenz-graf/oneback, MIT licence) for cella:
# the pinned release source plus the patches in this folder. The steps are the
# ones OneBack's own Gradle-free build.sh runs. Output: build/oneback.apk.
#
# Needs patch, python3, a JDK 17+ (javac, keytool, java) on PATH, and:
#   ANDROID_JAR  android.jar of API 36
#   BUILD_TOOLS  a folder with aapt2, d8, zipalign and apksigner
#   TARBALL      optional: the release tarball, already downloaded (else curl)
# An AOSP tree has all of these: prebuilts/sdk/36/public/android.jar,
# prebuilts/sdk/tools/linux/bin/aapt2, prebuilts/build-tools/linux-x86/bin/zipalign,
# prebuilts/jdk/jdk21/linux-x86/bin. Its d8 and apksigner wrappers do not find
# their jars from another folder: in BUILD_TOOLS, make d8 a script running
# "java -cp prebuilts/sdk/tools/linux/lib/d8.jar com.android.tools.r8.D8" and
# apksigner one running "java -jar prebuilts/sdk/tools/linux/lib/apksigner.jar".
#
# The signing key is oneback.keystore in this folder, made on the first build.
# Keep it: Android installs an update only when it has the same signature.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
VERSION=1.7
VERSION_CODE=8
SHA256=2229890de912513c87b41f140e50befb937489cab6f7ee8d706ce4029dd3d8cd
URL=https://codeload.github.com/lorenz-graf/oneback/tar.gz/refs/tags/v$VERSION

: "${ANDROID_JAR:?set ANDROID_JAR to an android.jar of API 36}"
: "${BUILD_TOOLS:?set BUILD_TOOLS to a folder with aapt2, d8, zipalign and apksigner}"
KEYSTORE=${KEYSTORE:-$here/oneback.keystore}
BT=$BUILD_TOOLS

out=$here/build
rm -rf "$out"
mkdir -p "$out/gen" "$out/classes" "$out/dex"
tarball=${TARBALL:-$out/oneback-$VERSION.tar.gz}
[ -f "$tarball" ] || curl -sSfL -o "$tarball" "$URL"
echo "$SHA256  $tarball" | sha256sum -c -
tar -xzf "$tarball" -C "$out"
src=$out/oneback-$VERSION
for p in "$here"/*.patch; do
    patch -d "$src" -p1 < "$p"
done

"$BT/aapt2" compile --dir "$src/res" -o "$out/res.zip"
"$BT/aapt2" link -I "$ANDROID_JAR" --manifest "$src/AndroidManifest.xml" \
    -o "$out/base.apk" "$out/res.zip" --java "$out/gen" \
    --min-sdk-version 24 --target-sdk-version 35 \
    --version-code $VERSION_CODE --version-name $VERSION
javac --release 17 -classpath "$ANDROID_JAR" -d "$out/classes" \
    $(find "$src/src" "$out/gen" -name '*.java')
"$BT/d8" --release --lib "$ANDROID_JAR" --min-api 24 --output "$out/dex" \
    $(find "$out/classes" -name '*.class')
cp "$out/base.apk" "$out/unsigned.apk"
python3 -I -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1], "a", zipfile.ZIP_DEFLATED).write(sys.argv[2], "classes.dex")' \
    "$out/unsigned.apk" "$out/dex/classes.dex"
"$BT/zipalign" -f -p 4 "$out/unsigned.apk" "$out/aligned.apk"

if [ ! -f "$KEYSTORE" ]; then
    keytool -genkeypair -keystore "$KEYSTORE" -storepass oneback -keypass oneback \
        -alias oneback -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=OneBack for cella"
fi
"$BT/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:oneback --key-pass pass:oneback \
    --out "$out/oneback.apk" "$out/aligned.apk"
"$BT/apksigner" verify "$out/oneback.apk"
echo "built: $out/oneback.apk"
