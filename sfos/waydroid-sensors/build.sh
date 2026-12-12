#!/bin/sh
# Builds the waydroid-sensors RPMs (aarch64) and source RPM in the Sailfish OS 5.3 builder image:
#   sh sfos/waydroid-sensors/build.sh [outdir]      (default sfos/waydroid-sensors/out)
# Downloads upstream at the spec's pinned commit; the builder installs the build dependencies
# from Jolla's repositories.
set -e
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/out}
spec=$here/waydroid-sensors.spec
commit=$(sed -n 's/^%global commit *//p' "$spec")
work=$out/rpmbuild
rm -rf "$work"
mkdir -p "$work/SOURCES" "$work/SPECS" "$out"
rm -f "$out"/*.rpm
curl -sSfL -o "$work/SOURCES/waydroid-sensors-$commit.tar.gz" \
    "https://github.com/waydroid/waydroid-sensors/archive/$commit.tar.gz"
cp "$here"/*.patch "$work/SOURCES/"
cp "$spec" "$work/SPECS/"
podman run --rm --platform linux/arm64 -v "$work:/rpmbuild:z" localhost/gta4xlve-builder:5.3.0.25 sh -c '
    zypper -n --gpg-auto-import-keys ref >/dev/null 2>&1
    zypper -n in --no-recommends cmake glib2-devel libglibutil-devel libgbinder-devel >/dev/null
    rpmbuild -ba --define "_topdir /rpmbuild" /rpmbuild/SPECS/waydroid-sensors.spec'
find "$work/RPMS" "$work/SRPMS" -name '*.rpm' -exec cp {} "$out/" \;
ls -l "$out"/*.rpm
