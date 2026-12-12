#!/bin/bash
# Build cella's Android 17 images (inside the gta4xlve-habuild container, after sync.sh and
# apply-patches.sh):
#   podman run --rm --name cella-build --userns=keep-id -e HOME=/work/.home \
#     -v TREE:/work:z -v CELLA/sfos/image:/recipe:ro,z gta4xlve-habuild bash /recipe/build.sh [targets]
# Product lineage_waydroid_arm64 (WayDroid-ATV's device tree), release cp2a (LineageOS 24.0),
# userdebug like Waydroid's own images; cella sets ro.debuggable=0 at boot. No GApps (cella stays
# vanilla) and no Mesa: on a hybris host the GPU comes from the host's vendor (/vendor_extra), and
# SwiftShader (vulkan.pastel under ANGLE) is the software fallback. Leaving Mesa out also skips
# building LLVM.
# Kept light for a shared desktop: 4 ninja jobs, one memory-heavy Java step at a time, soong_build
# capped by GOMEMLIMIT (patches/build/soong), SCHED_IDLE + idle I/O on cores 4-7,12-15.
# Override with JOBS=, HIGHMEM_JOBS=, GOMAXPROCS=, GOMEMLIMIT=, GOGC=, CPUS=, SOONG_NINJA=.
# GOMEMLIMIT and GOGC end up on soong_build's command line, so changing them re-runs the whole
# analysis (23-25 GB). For an incremental build, pass the values of the last full one.
set -e
cd /work/android
export USE_CCACHE=1 CCACHE_EXEC=/usr/bin/ccache CCACHE_DIR=/work/.ccache
export NINJA_HIGHMEM_NUM_JOBS=${HIGHMEM_JOBS:-1}
export GOMAXPROCS=${GOMAXPROCS:-4}
export GOMEMLIMIT=${GOMEMLIMIT:-18GiB} GOGC=${GOGC:-50}
export ANDROID_USE_GAPPS=false TARGET_USE_MESA=false
# Classic ninja, not siso (the default since Android 16): siso reads the content of every input
# before it starts (15 GB in 12 min on a hard disk, at 17 GB RSS); ninja only checks timestamps.
export SOONG_NINJA=${SOONG_NINJA:-ninja}
ccache -M 30G >/dev/null
source build/envsetup.sh
lunch lineage_waydroid_arm64-cp2a-userdebug
taskset -cp ${CPUS:-4-7,12-15} $$ >/dev/null
chrt -i -p 0 $$
ionice -c 3 -p $$
make -j${JOBS:-4} ${*:-systemimage vendorimage}
