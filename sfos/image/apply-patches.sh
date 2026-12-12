#!/bin/bash
# Apply WayDroid-ATV's Android 17 patches (vendor/extra/waydroid-patches/base-patches-37), then
# cella's own (patches/ next to this script), with git am. Run from the top of the tree, after sync.sh. Their apply-patches.sh does the same and also retries
# conflicts from roms-patches (none for 37). A patch whose project is not synced (cella leaves out
# the Intel media drivers) is skipped. A patch already in a project's history is skipped, so this
# can run again after a partial failure. Stops at the first conflict. A patch in patches/ with the
# same path as one of WayDroid-ATV's replaces it (a rebased copy, same subject).
set -e
top=$(pwd)
own=$(cd "$(dirname "$0")" && pwd)/patches
apply_dir() {
pd=$1
[ -d "$pd" ] || { echo "no $pd: run sync.sh first" >&2; exit 1; }
cd "$pd"
find . -name '*.patch' | sed 's#^\./##' | sort | while read -r p; do
  proj=$(dirname "$p")
  if [ ! -d "$top/$proj/.git" ] && [ ! -f "$top/$proj/.git" ]; then
    echo "skip (not synced)  $p"
    continue
  fi
  file=$pd/$p
  if [ "$pd" != "$own" ] && [ -f "$own/$p" ]; then
    file=$own/$p
  fi
  # git's own header parsing: joins a wrapped Subject and drops "[PATCH n/m]"
  subj=$(git mailinfo /dev/null /dev/null < "$file" | sed -n 's/^Subject: //p')
  if git -C "$top/$proj" log --format=%s -n 300 | grep -qxF -- "$subj"; then
    echo "already applied    $p"
    continue
  fi
  if git -C "$top/$proj" am -3 -q "$file"; then
    if [ "$file" = "$pd/$p" ]; then
      echo "applied            $p"
    else
      echo "applied (cella's)  $p"
    fi
  else
    git -C "$top/$proj" am --abort || true
    echo "CONFLICT           $p" >&2
    exit 1
  fi
done
}
apply_dir "$top/vendor/extra/waydroid-patches/base-patches-37"
apply_dir "$own"
echo "patches done"
