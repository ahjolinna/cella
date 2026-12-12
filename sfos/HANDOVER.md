# cella on Sailfish OS: handover

Written 2026-12-12, for cella 1.6.3-7 on the Galaxy Tab S6 Lite 2022 port (gta4xlve, Sailfish OS 5.3.0.25,
hybris on an Android 17 vendor).

- `README.md` says what cella does for its users.
- This file is for whoever works on it next: state, layout, how to build, deploy and debug, the traps,
  and what is still open.
- The findings in the order they were made, with causes and the searches done before each fix, are in
  the port's notes: `~/Projects/sailfishos-gta4xlve/notes/research.md`, section "cella … on gta4xlve",
  items 1–33.
- The port itself has `~/Projects/sailfishos-gta4xlve/HANDOVER.md`.

## 1. State

**On the tablet (2026-12-12):**

- cella 1.6.3-7 + cella-oneback (RPMs; `rpm -V` clean; the installed `tools/` match this tree).
- The Android 17 guest images are from build 11:
  - system 3f2b1684dfb839d7…, vendor 7ba4c765a6d2c446…
  - in `/home/waydroid/cella-images`, which `/etc/waydroid-extra/images` links to; copied by hand, not
    packaged
- The A13 images and data are kept for going back: `/home/waydroid/cella-images-a13`,
  `~defaultuser/.local/share/waydroid-a13`, `/root/waydroid.cfg.a13`.
- `waydroid.cfg`: `vendor_type = HALIUM_17`, `mount_overlays = True`.
- Installed in the guest:
  - F-Droid
  - microG v0.3.18 (GmsCore + Companion; the image spoofs the signature)
  - Aurora 4.8.5-preload as a privileged system app (from Settings › cella's switch)
  - Firefox Focus (the owner's)
- Aurora's ToS, Google sign-in and microG's permissions are the owner's to accept.
- Android is stopped and the dconf keys are unset (defaults).

**Confirmed by the owner:**

- touch, covers, launcher icons and Back (OneBack) on the Android 17 guest (2026-12-09)
- Firefox Focus installed through Aurora without a prompt: "done and works"

**Verified on the tablet but not yet seen by the owner:**

- The Settings › cella page:
  - loads without QML warnings
  - every switch tested over D-Bus/dconf
- The owner hasn't looked at it yet (the tablet was locked).

A test notification "cella-test8 / forwarding-test-8" may still sit in the owner's Events: swipe it.

**Git:**

- Local branch `cella`, made from `main` = upstream Waydroid a1a1936 (`UPSTREAM`):
  - 8abb9c7 `sfos/image`: build cella's Android 17 guest image
  - 3206cef cella: Waydroid soft fork for Sailfish OS (1.6.3-6); this includes the owner's earlier WIP
  - 3880253 sfos: developer handover
- `origin` is github.com/waydroid/waydroid: **never push there**.
- No push or fork anywhere unless the owner asks.
- Commit only when asked, as `ahjolinna <6993072+ahjolinna@users.noreply.github.com>` without a
  Co-Authored-By trailer.
- `.gitignore` keeps out `sfos/oneback/build/`, `sfos/oneback/oneback.keystore` and `rpm/out/`.
- **The OneBack keystore must never be packed, published or committed.** Android updates OneBack only
  with the same key, so keep it.

## 2. How it fits together

```
launcher icon / Settings › cella
        │  (desktop file: cella launch <pkg>; Settings: systemd StartUnit / D-Bus)
        ▼
cella launch ──► systemctl --user start cella-session.service ──► cella session  (user, Wayland, D-Bus session)
                                                                    │ id.waydro.Session /SessionManager
                                                                    │ (IsReady, SetForeground, Stop)
                                                                    ▼
                          waydroid-container.service  = cella container start  (root)
                                  id.waydro.Container /ContainerManager
                                  (Start, Stop, ForceStop, Freeze, Unfreeze, GetSession, AppAlive,
                                   InstallBundledApps, HideLineageShell, GetAndroidInfo,
                                   GetPrivilegedStore, SetPrivilegedStore)
                                  │ LXC (/var/lib/waydroid/lxc), binder = /dev/puddlejumper…
                                  ▼
                          Android 17 guest (system.img + vendor.img, overlay /var/lib/waydroid/overlay)
                          host GPU via /vendor_extra (HALIUM_17), buffers to lipstick as android_wlegl
```

**Host tools** (Python, `/usr/lib/waydroid/tools` when installed):

| File | What |
|---|---|
| `tools/cella.py` | cella's own constants and helpers. It has the Sailfish detection and props, and the settings: dconf `/apps/cella/`, `read_setting`, `idle_seconds`, `forward_notifications_prop`. It also has the Android info and the Aurora release/allowlist helpers |
| `tools/actions/app_manager.py` | `install`, `launch`: starts the session unit, waits for the session and Android's unlock, opens the app and exits once it is in front |
| `tools/actions/session_manager.py` | the session. Its watchdog keeps Android `keep_running` s after the last app, or until stopped. It also has wait_ready/IsReady and forwards notifications |
| `tools/actions/container_manager.py` | the root D-Bus service. Start mounts the rootfs, saves Android info, configures binder/LXC. It also holds the owner check (uid 0 or group `sailfish-system`) and runs the bundled-app install thread |
| `tools/actions/store_manager.py` | Aurora switch: download → verify → overlay files; off = install as a data app first; after unlock `pm uninstall-system-updates` once |
| `tools/helpers/apk.py` | pure-Python APK v2/v3 signature verifier (RSA PKCS#1 v1.5 + PSS) and binary-XML manifest reader. The tablet has no openssl or python cryptography |
| `tools/services/*` | host services the guest calls (user/notification/clipboard/hardware managers) |
| `tools/helpers/images.py` | the guest prop file. It includes `persist.waydroid.forward_notifications` |

**Sailfish files** (`sfos/`):

| Path | Installed as |
|---|---|
| `systemd/cella-session.service` | user unit, `ExecStart=/usr/bin/cella session`. The session lives here, not in the launcher's process |
| `systemd/cella-boot.service` | user oneshot in `post-user-session.target.wants`; starts the session if dconf `start_at_boot` is true |
| `systemd/cella-launch@.service` | user oneshot `cella launch %i` (Settings' "Android settings"/"OneBack settings" buttons) |
| `settings/cella.json`, `settings/pages/cella.qml` | jolla-settings entry `system_settings/info/cella` (order 350, icon-m-android) and its page |
| `gbinder/hybris.conf` | `/etc/gbinder.d/cella.conf` (puddlejumper nodes) |
| `oneback/` | OneBack v1.7 + `tablet-landscape.patch`, built from source; `/usr/share/cella/apps/oneback.apk` |
| `image/` | the Android 17 guest recipe (§4) |

**Settings keys** (dconf `/apps/cella/`, the page writes them, the session reads them when it needs them):

| Key | Default | Effect |
|---|---|---|
| `keep_running` | 120 | seconds Android stays after the last app; 0 = stop at once; -1 = until stopped |
| `start_at_boot` | false | cella-boot starts the session at login; such a session never stops by itself |
| `notifications` | true | guest prop at boot + drops what arrives while off |

## 3. Build and deploy cella

**Tests** (host, from the tree):

```
python3 -m unittest discover -s tests
```

- 40 tests at 1.6.3-7. Two are skipped without `CELLA_TEST_APK`.
- `CELLA_TEST_APK=<aurora apk> CELLA_TEST_APK_SHA256=<its cert sha256>` runs the real-APK verifier
  tests.
- `tests/test_apk.py` uses the host's `cryptography` for the RSA cases (skipped without it).

**OneBack APK** (needs the build tools of an AOSP tree; the port's `android/` tree has them):

```
A=~/Projects/sailfishos-gta4xlve/android; BT=<new dir>; L=$A/prebuilts/sdk/tools/linux/lib
printf '#!/bin/sh\nexec java -Xmx2G -cp %s com.android.tools.r8.D8 "$@"\n' $L/d8.jar > $BT/d8
printf '#!/bin/sh\nexec java -jar %s "$@"\n' $L/apksigner.jar > $BT/apksigner; chmod 755 $BT/*
PATH=$A/prebuilts/jdk/jdk21/linux-x86/bin:$PATH ANDROID_JAR=$A/prebuilts/sdk/36/public/android.jar \
  BUILD_TOOLS=$BT nice -n 19 taskset -c 4-7,12-15 sh sfos/oneback/build.sh
```

The first build makes `sfos/oneback/oneback.keystore` (chmod 600; never commit it).

**RPMs:**

```
sh rpm/build-rpm.sh
```

- This runs in `localhost/gta4xlve-builder:5.3.0.25`, made by the port's `scripts/make-builder.sh`.
- The output is `rpm/out/cella-<v>.noarch.rpm`, `cella-oneback-<v>.noarch.rpm` and the source RPM.
- Bump `Version/Release` and the `%changelog` in `rpm/cella.spec` for every build that goes to the tablet.
- The port's `build-sailfish-all.sh` step `cella` does the same into the port's local repo.

**Deploy to the tablet** (root SSH over USB, debug image; scp doesn't work, so pipe through cat):

```
for f in cella-1.6.3-7.noarch.rpm cella-oneback-1.6.3-7.noarch.rpm; do dssh "cat > /tmp/$f" < rpm/out/$f; done
dssh 'rpm -Uvh --replacepkgs /tmp/cella-1.6.3-7.noarch.rpm /tmp/cella-oneback-1.6.3-7.noarch.rpm; rm -f /tmp/cella-*.rpm; rpm -V cella cella-oneback'
dssh 'systemctl restart waydroid-container.service'      # only while Android is stopped
```

- `dssh` = `ssh -i ~/Projects/sailfishos-gta4xlve/build/ssh/id_ed25519_gta4xlve -o IdentitiesOnly=yes root@192.168.2.15`.
- `%post` runs `systemctl-user daemon-reload` for the user units.
- cella has no `upgrade` command. Before a container start, the container manager rewrites a stale LXC
  config and the base props itself (`tools_config_stale()`).

## 4. The Android 17 guest image

**Why:** the host's Adreno EGL and gralloc are built for Android 17. An Android 13 guest can't load them
(libc++ symbols and LLNDK libapexsupport are missing), so it fell back to SwiftShader. The owner prefers
newer software, so cella builds its own LineageOS 24.0 guest from WayDroid-ATV's lineage-24.0 branches:

- no GApps, no Mesa
- `lineage_waydroid_arm64-cp2a-userdebug`; cella sets `ro.debuggable=0` at boot, and userdebug lets microG
  spoof the signature

**Tree:** `~/Projects/SFOS/cella-android/` (`android/` source, ~137 GB synced;
`logs/build-N.log`). The manifest is `sfos/image/cella-waydroid-37.xml`.

1. `sync.sh`: a full download. A shallow LOS tree can't serve as `--reference`.
2. `apply-patches.sh`: WayDroid-ATV's base-patches-37, then `sfos/image/patches/`.
3. `build.sh [targets]`.

All three run in `gta4xlve-habuild`. Each script's header has its command. The last builds were
incremental:

```
T=~/Projects/SFOS/cella-android; C=~/Projects/SFOS/cella
taskset -c 4-7,12-15 chrt -i 0 podman run -d --rm --name cella-build --security-opt label=disable \
  --userns=keep-id -e HOME=/work/.home -e GOMEMLIMIT=24GiB -e GOGC=100 -v $T:/work -v $C/sfos/image:/recipe:ro \
  gta4xlve-habuild bash -c "bash /recipe/build.sh systemimage vendorimage > /work/logs/build-N.log 2>&1; echo EXIT=\$? >> /work/logs/build-N.log"
sh ~/Projects/sailfishos-gta4xlve/scripts/watch-build.sh cella-build 'cella-a17-build-*.log'   # RAM guard
```

**Memory rules (the owner's, the desktop is shared):**

- 4 jobs, SCHED_IDLE, cores 4–7/12–15.
- The first Soong analysis reaches 23–25 GB. Run it only when the owner says they're away, with
  `GOMEMLIMIT=24GiB GOGC=100` and `GUARD_GB=1`. Otherwise use 18GiB/50 and `GUARD_GB=4`.
- The build/soong patch puts GOMEMLIMIT/GOGC on soong_build's command line. **Incremental builds must pass
  the values of the last full build (24GiB/100)**, or the whole analysis runs again.
- `build.sh` exports `SOONG_NINJA=ninja`: siso read 15.6 GB of inputs from the HDD at 17 MB/s and sat at
  17 GB RSS.
- Use `--security-opt label=disable`, not `:z`: the relabel takes minutes on the HDD.
- A kati re-read after source edits is ~10 GB, which is fine.
- `systemimage vendorimage` takes 14–17 min incremental. The full run 4 took 11 h 27 min.

**Image patches** (local commits in the tree, exported to `sfos/image/patches/`):

| Patch | Why |
|---|---|
| system/core 0001 (3d36c7a) | ueventd: `fsopen()` is Linux 5.2+; on ENOSYS skip the uevent regeneration (host kernel 4.14) |
| system/apex 0002 (1204ee6) | apexd: read-only /sys on ENOSYS; unlabeled loop nodes when setfscreatecon fails (SELinux built in, no policy); mkdir /dev/block |
| frameworks/native 0001 (0bf5d6c) | libui (API 36+) accepts IMapper 2/3 again: the host only has the passthrough mapper 2.x |
| hardware/interfaces 0001 (41cd4fb) | mapper 2.1 passthrough: gralloc.qcom lacks gralloc1 function 23 → the 2.1 extras are optional (2.0 behaviour) |
| vendor/waydroid/init 0001 (579d178) | waydroid-init is MAINLINE-only: keep a Halium host's gralloc/EGL/vulkan props and the gralloc 2.0 service |
| hardware/waydroid 0001 (1d307d5) | A14+ app layers are `VRI-<pkg>/<title>` (no `TID:`): find the task through the task table |
| hardware/waydroid 0002 (8b8a6aa) | task HAL's hand-written IActivityTaskManager numbers for A17 (setFocusedTask 18, removeTask 20, removeAllVisibleRecentTasks 21); IPlatform descriptor `id.waydro.waydroid.IPlatform` |
| hardware/waydroid 0003 (11c2886) | single-window mode: keep focus on a task drawn inside the app's window (the installer's "Install?" dialog was aborted by a refocus) |
| frameworks/waydroid 0001 (014bcbc) | WayDroidService keeps its PackageMonitor in a field (A17 holds it weakly → GC'd → no install/remove events) |
| external/minigbm 0001 (8bac9b9) | gbm_mesa_driver only with Mesa's libgbm |
| packages/apps/SetupWizard 0001 | WayDroid-ATV's "skip bluetooth pairing", rebased |

On the host side, cella's tools handle the rest:

- they bind `/dev/loop-control`, and `/dev/ashmem` as `/dev/ashmem<boot_id>`
- they pass `ro.bpf.kver_override` (5.10.239)
- they pick HALIUM_17 from `ro.vendor.build.version.sdk=37` with no `ro.vndk.version`
- they read the guest's AIDL package (`id.waydro.waydroid` vs `lineageos.waydroid`) from framework.jar

**Deploy the images.** Only while the container is STOPPED:

```
O=$T/android/out/target/product/waydroid_arm64
tar cf - -C $O system.img vendor.img | dssh 'd=/home/waydroid/cella-images; mkdir -p $d/new && tar -C $d/new -xf - \
  && mv -f $d/new/system.img $d/system.img && mv -f $d/new/vendor.img $d/vendor.img && rmdir $d/new; sha256sum $d/*.img'
```

The first time on a device, run `cella init -f` with the images in `/etc/waydroid-extra/images`; it picks
HALIUM_17 by itself.

## 5. Traps (each one cost time)

- **Jolla's lxc-attach 6.0.6 drops the last argument** of the attached command. cella's `attach_argv()`
  copes. In manual calls, end with a throwaway argument (`… getprop sys.boot_completed x`).
- **Never let the container use the host's plain `/dev/binder`.** The first existing puddlejumper node
  wins. **Never bind `/dev/device-mapper`**: the host's partitions use it.
- **No synchronous `pm install` inside the userUnlocked callback.** Android waits for that callback, so it
  deadlocks and the watchdog restarts system_server. Bundled apps install in a thread.
- **Don't call your own bus name from inside the session process** (D-Bus waits for itself: a 25 s
  NoReply). The session arms its own object directly and stops itself through `GLib.idle_add`.
- **`IsReady` UnknownMethod** right after the session starts means its object isn't exported yet, not
  an old session. It counts as old only if Introspect shows the interface without IsReady.
- **Lipstick ignores `wp_viewport`** for the touch area. On Sailfish: `no_background_subsurface=true`,
  `multi_windows=false`. A `persist.waydroid.multi_windows` set at runtime is saved in /data and beats
  the boot prop file.
- **Back on an app's first screen** brings Android's HOME (Settings' FallbackHome) to the front. AppAlive
  treats FallbackHome/launcher3 in front as "closed". A FROZEN container counts as alive.
- **Don't use Settings as a launch test**: A17 `launchApp` fronts the existing FallbackHome task, which
  belongs to Settings.
- **Don't strace the container's composer**: debuggerd can't ptrace it, crash_dump sends SIGPIPE, the
  composer dies and Android restarts.
- **A session can end without calling Stop** (SIGKILL, OOM, crash). Before 1.6.3-7 the container
  service then kept tracking it: Android stayed up, usually frozen, and every later `Start` failed with
  `Already tracking a session`. This happened from 2026-12-09 21:42 (a test session killed by hand) to
  2026-12-12, when Settings › Start silently did nothing. Upstream Waydroid behaves the same.
  1.6.3-7 fixes it in three places:
  - the container service watches the session's system-bus connection and stops Android when it
    goes away (only for a Start called by the session's own process)
  - `do_start` stops a tracked session whose process is gone (pid + start time, `session_process_alive`)
  - `stop` thaws a FROZEN container before `lxc-stop -k`, and sends SIGUSR1 only while the pid is
    still that session
  The session exits 1 when the container refuses it, so `cella-session.service` shows failed, and the
  page says "Android did not start". On an older cella, recover with the container's `Unfreeze`, then
  `Stop false`: `false` keeps Stop from signalling the old pid, which may belong to another process by
  then. Tested on the tablet 2026-12-12: SIGKILL of a running session stops Android within 1 s, a
  root-registered session with a dead pid is cleaned up by the next Start, and a frozen Android
  stops normally.
- **Notifications** are forwarded only if `persist.waydroid.forward_notifications=true` at the guest's boot
  (WayDroidService.onStart). Notifications posted as root are refused (NameNotFoundException "root"):
  test as uid 2000 (§6).
- **Android doesn't verify system-partition APKs**, so the Aurora overlay is safe only because cella
  verifies the download itself (v2/v3 signature + cert pin `4c626157…aa280f` + package name).
- **Sailfish env for user commands**: the systemd user manager has `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR` and
  the bus. Plain `runuser` lacks `WAYLAND_DISPLAY`: use `systemctl --user` / `systemd-run --user` for
  anything that opens windows.
- **systemd 238**: write `$$` for a literal `$` in unit `ExecStart`.

## 6. Debugging recipes

Helpers: on the host run `sh ~/Projects/sailfishos-gta4xlve/scripts/tablet/push.sh`, then on the tablet
`. /run/cella-ctl.sh`. That gives `u CMD` (as defaultuser with group privileged and the user's bus) and
`a CMD … x` (inside the container).

| Want | How |
|---|---|
| cella's log | `cella log`, or `/var/lib/waydroid/waydroid.log`. The container service and every session (`(pid)` prefix) write there. The session unit logs nothing to the journal; `journalctl -u waydroid-container` has the service's start/stop |
| verbose client | `cella --details-to-stdout launch <pkg>` (install: look for "Received transaction: 2" = packageStateChanged) |
| guest logcat per session | `nohup sh /run/cella-logwatch.sh 7200 &` → `/run/cella-dbg/watch-N.txt` (0700; grep there, it holds app output) |
| Java stack dump | `a /system/bin/kill -3 <pid> x`, then the newest `/data/anr/trace_*` |
| hwcomposer state | `a /system/bin/setprop waydroid.dump_hal 1 x; a /system/bin/service call SurfaceFlinger 1004 x` (repaint), then logcat |
| test notification | `lxc-attach -P /var/lib/waydroid/lxc -n waydroid --uid 2000 --gid 2000 --clear-env --set-var PATH=/system/bin --set-var ANDROID_ROOT=/system --set-var ANDROID_DATA=/data -- /system/bin/cmd notification post -t T tag body x` |
| was it forwarded | grep only your own test string in `/home/defaultuser/.local/share/system/privileged/Notifications/notifications.db*` (WAL, wait a moment; never read the owner's notifications) |
| touch without the owner | write MT-B events to the touchscreen evdev node (sec_touchscreen, 0..1199 × 0..1999). **Only when the lock screen isn't showing** |
| lock state | `mcetool \| grep -E "Display state\|Touchscreen/Keypad lock"` and devicelock `state` over D-Bus (port handover §3) |
| screenshot | port `scripts/tablet-screenshot.sh` (unblanks first; not on the lock screen) |
| open the page | `u dbus-send --session --dest=com.jolla.settings /com/jolla/settings/ui com.jolla.settings.ui.showPage string:"system_settings/info/cella"`; QML warnings go to the journal as `jolla-settings[pid] [W]`. Kill the Settings instance you started by PID afterwards |
| D-Bus API by hand | `dbus-send --system --print-reply --dest=id.waydro.Container /ContainerManager id.waydro.ContainerManager.GetAndroidInfo` |

Cold start, for reference (session 5 on build 11):

- host→init 2 s; 45 APEX loop mounts 3.7 s; init→zygote 9 s; zygote→"Boot is finished" 13 s; unlock
  1.6 s; app ~1 s
- in total ~28–32 s cold; a warm relaunch is 0.3–1.4 s

There's no single hog, which is why the session stays warm.

## 7. Open items and ideas

- **Owner to check** Settings › cella by eye, and swipe the leftover test notification.
- **Rotation, the Sailfish keyboard, copy & paste** (owner's request 2026-12-12; findings in the port's
  research.md item 35).
  - Rotation: Android has the accelerometer, but auto-rotate is off; set `accelerometer_rotation` at
    unlock. AAS works the same way: Android rotates from Sailfish's sensors, and the window reports its
    orientation with wl_surface.set_buffer_transform, which becomes lipstick's contentOrientation. cella's
    xdg windows go through XdgWindowWrapper, which rotates the item by that transform. Test whether the
    status bar and edge swipes follow too (research.md item 35).
  - Keyboard: the same design as AAS (seen on the JP26): a keyless Android IME in the guest, plus a
    bridge in the session that speaks Maliit's D-Bus protocol (uiserver1/inputcontext1) to maliit-server.
    The keyboard's paste key then pastes Sailfish text into Android.
  - Clipboard: the guest already uses wl_data_device through the hwcomposer, as AAS does; test it first.
- **Ship the Android 17 images with the port.** They aren't packaged: an RPM (~1.6 GB), a first-run
  download, or a manual copy. The owner decides. Without them `cella init` falls back to Waydroid's
  images and SwiftShader.
- **OneBack fork into cella** (the owner's long-term plan). With cella's own image it can be a
  privileged system app that sends Back without an accessibility service. That also helps the banking
  apps that refuse to run with accessibility services on.
- **The Aurora switch doesn't refresh the overlay APK.** Aurora updates itself as a data update over the
  system copy (same certificate, fine). Turning the switch off and on fetches the newest preload build.
- Offered, not asked for yet: a top-menu quick toggle (start/stop Android) and translations of the page
  (it is English only; jolla-settings pages use qsTrId).
- **The upstream Lineage shell strip** ("What this phase changes" in README): `system_server`,
  SurfaceFlinger and SystemUI still run.
- **lxc-attach dropping its last argument** is Jolla's 6.0.6 build. The upstream code has nothing that
  does this; worth a report to Jolla.
- **Rebasing on upstream:** `main` tracks waydroid/waydroid. Fetch it, then rebase `cella` onto the new
  upstream commit and update `UPSTREAM`. Only when the owner asks.
- **WayDroid-ATV upstream**: our image patches 0001–0003 for hardware/waydroid and frameworks/waydroid
  0001 fix bugs that exist upstream too (lineage-24.0 heads e3bd87d / 7eb6918 at the time). Offer them
  upstream only if the owner wants to.

## 8. Rules

- No push or fork. Commit only when asked: branch `cella`, as `ahjolinna <6993072+ahjolinna@users.noreply.github.com>`, no trailer.
- **Tablet changes:**
  - Only reversible ones. No flashing: the port's images are flashed only when the owner says so.
  - No injected input or screenshot loops on the lock screen.
- **Privacy:**
  - Device logs go in 0700 folders.
  - Never print the serial: `persist.adb.wifi.guid` contains it, and so do fingerprints and cmdline.
  - Don't read the owner's notifications.
- **The owner's things:**
  - Accepting ToS, EULAs and sign-ins (Aurora, Google, microG permissions) is the owner's job.
  - Don't change their settings except temporarily, and put them back.
  - Don't use their personal APKs from ~/Downloads.
- **Jolla's code:** the Jolla Phone (JP26) is a reference for layouts only. Copy none of Jolla's
  proprietary code (the AAS settings page included).
- **Processes:** kill by PID.
- **Downloads:** each into its own new folder. Run Python on them with `-I`, and never run downloaded
  scripts.
- **Porting:** before an own fix for a porting problem, search hadk-faq, sailfishos.wiki HADK HOT and the
  porters archive, and note what was found.
