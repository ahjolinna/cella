#!/bin/sh
# Build the cella RPMs (noarch) and the source RPM in the Sailfish OS 5.3 builder image:
#   sh rpm/build-rpm.sh [outdir]      (default rpm/out)
# Run sfos/oneback/build.sh and sfos/keyboard/build.sh first: the APKs need an AOSP tree's build
# tools, which the Sailfish builder doesn't have, so the spec takes them as sources. Their signing
# keystores are never packed.
set -e
top=$(cd "$(dirname "$0")/.." && pwd)
out=${1:-$top/rpm/out}
spec=$top/rpm/cella.spec
version=$(sed -n 's/^Version: *//p' "$spec")
apk=$top/sfos/oneback/build/oneback.apk
lic=$(ls "$top"/sfos/oneback/build/oneback-*/LICENSE 2>/dev/null | head -1)
[ -f "$apk" ] && [ -n "$lic" ] || { echo "run sfos/oneback/build.sh first" >&2; exit 1; }
keyboard=$top/sfos/keyboard/build/keyboard.apk
[ -f "$keyboard" ] || { echo "run sfos/keyboard/build.sh first" >&2; exit 1; }
work=$out/rpmbuild
rm -rf "$work"
mkdir -p "$out"
rm -f "$out"/*.rpm
mkdir -p "$work/SOURCES" "$work/SPECS"
tar -C "$top" --exclude-vcs --exclude=__pycache__ --exclude='*.pyc' --exclude=./rpm/out \
    --exclude=./sfos/oneback/build --exclude=./sfos/oneback/oneback.keystore \
    --exclude=./sfos/keyboard/build --exclude=./sfos/keyboard/keyboard.keystore \
    --transform "s,^\.,cella-$version," \
    -czf "$work/SOURCES/cella-$version.tar.gz" .
cp "$apk" "$work/SOURCES/oneback.apk"
cp "$lic" "$work/SOURCES/oneback-LICENSE"
cp "$keyboard" "$work/SOURCES/keyboard.apk"
cp "$spec" "$work/SPECS/cella.spec"
podman run --rm --platform linux/arm64 -v "$work:/rpmbuild:z" localhost/gta4xlve-builder:5.3.0.25 \
    rpmbuild -ba --define "_topdir /rpmbuild" /rpmbuild/SPECS/cella.spec
find "$work/RPMS" "$work/SRPMS" -name '*.rpm' -exec cp {} "$out/" \;
ls -l "$out"/*.rpm
