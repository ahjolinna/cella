#!/bin/sh
# Package the guest build's system.img and vendor.img as cella-images-<build>-1.noarch.rpm, for
# the Sailfish OS image's local repo:
#   sh sfos/image/build-rpm.sh <build number> [images folder] [output folder]
# The images folder defaults to cella-android's out/target/product/waydroid_arm64; the output to
# ./out. Runs rpmbuild in the port's aarch64 builder (QEMU), SCHED_IDLE on cores 4-7,12-15; the
# payload is uncompressed, so it takes a few minutes, not an hour.
set -eu
B=${1:?usage: build-rpm.sh <build number> [images folder] [output folder]}
I=$(realpath "${2:-$(dirname "$0")/../../../cella-android/android/out/target/product/waydroid_arm64}")
O=$(realpath -m "${3:-out}")
H=$(dirname "$(realpath "$0")")
BUILDER=${BUILDER:-localhost/gta4xlve-builder:5.3.0.25}
for f in system.img vendor.img; do [ -f "$I/$f" ] || { echo "no $I/$f" >&2; exit 1; }; done
mkdir -p "$O"
echo "images: $I"
sha256sum "$I/system.img" "$I/vendor.img"
taskset -c 4-7,12-15 chrt -i 0 podman run --rm --platform linux/arm64 --security-opt label=disable \
  -v "$I":/images:ro -v "$H":/recipe:ro -v "$O":/out "$BUILDER" \
  rpmbuild -bb --define "guest_build $B" --define '_sourcedir /images' --define '_rpmdir /out' \
    --define '_topdir /tmp/rpmbuild' /recipe/cella-images.spec
ls -l "$O"/noarch/cella-images-"$B"-*.rpm
