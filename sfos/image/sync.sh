#!/bin/sh
# Sync the source of cella's Android 17 image (inside the gta4xlve-habuild container):
#   podman run --rm --userns=keep-id -e HOME=/work/.home \
#     -v TREE:/work:z -v CELLA/sfos/image:/recipe:ro,z gta4xlve-habuild sh /recipe/sync.sh
# TREE gets android/ (the source) and .home/. A shallow LineageOS tree can't serve as --reference:
# its commits have no parents, and fetches through it fail ("remote did not send all necessary
# objects"), so this downloads everything.
set -e
mkdir -p /work/android
cd /work/android
git config --global user.name "${GIT_NAME:-cella builder}"
git config --global user.email "${GIT_EMAIL:-cella@localhost}"
git config --global color.ui false
git lfs install --skip-repo >/dev/null
if [ ! -d .repo/manifests ]; then
  repo init -u https://github.com/LineageOS/android.git -b lineage-24.0 --depth=1 --no-clone-bundle \
    --git-lfs -g default,-darwin,-mips,-notdefault
fi
mkdir -p .repo/local_manifests
cp /recipe/cella-waydroid-37.xml .repo/local_manifests/cella-waydroid-37.xml
repo sync -c -j${JOBS:-6} --no-tags --no-clone-bundle --optimized-fetch --force-sync
echo "sync done: $(repo list | wc -l) projects"
