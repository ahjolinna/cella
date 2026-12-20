# cella on Sailfish OS: handover

Written 2026-12-12 for cella 1.6.3-7; §1, §4's patch table, §5, §6 and §7 brought up to date 2026-12-13
~17:15 (cella 1.6.3-18, guest build 17); §1, §3, §4 and §7 again ~20:30 (cella 1.6.3-19, the guest
images as a package, and the port's fresh install image); §1 again ~23:00 (the owner's fresh install, cella
1.6.3-20). For the Galaxy Tab S6 Lite 2022 port (gta4xlve, Sailfish OS
5.3.0.25, hybris on an Android 17 vendor).

- `README.md` says what cella does for its users.
- This file is for whoever works on it next: state, layout, how to build, deploy and debug, the traps,
  and what is still open.
- The findings in the order they were made, with causes and the searches done before each fix, are in
  the port's notes: `~/Projects/sailfishos-gta4xlve/notes/research.md`, section "cella … on gta4xlve",
  items 1–36. Most of 2026-12-13's findings are written up only here (§5, §7).
- The port itself has `~/Projects/sailfishos-gta4xlve/HANDOVER.md`. Since 2026-12-13 evening the port
  lives on the archive HDD; the `~/Projects` path
  is a symlink to it.
- The host's codec packages (ffmpeg with every decoder, x264/x265/dav1d, gst-plugins-ugly) are a separate
  project: `~/Projects/SFOS/sfos-codecs/HANDOVER.md`.
- **Where to start next time:** `~/Projects/SFOS/NEXT-SESSION.md`.

## 1. State

**2026-12-14 evening: several apps at once, the status bar, Android's clock.** The owner asked for
each Android app to have its own card, and for Android's status bar clock to be right. Found on the
tablet (cella 1.6.3-25, guest 19):

- Opening an app from the app grid **force-stopped the app opened before** (session_manager `_arm`
  called ForceStop on the session's one tracked package). Opening from inside Android (Aurora's
  "Open", a link) skipped that, so it sometimes gave two cards.
- Single-window mode drew each frame into the window of the **lowest** task in it: an app opened
  over another was drawn inside the old app's card until the old app's layers were gone.
- The old card kept SurfaceFlinger's client target, which SurfaceFlinger **keeps drawing into**: the
  card showed the next app's opening animation (the owner's "distorted preview"). The WMS snapshot
  meant to replace it is **never saved** on the tablet (no "Saved snapshot" in a whole session; every
  early return in saveTaskSnapshot was silent), so cards waited 180 frames for it.
- **Android's status bar shows in every app** that doesn't hide it (42 px, LineageOS's 28dp), not
  only with the keyboard: Android 17's WMS registers `policy_control` without acting on it.
  `cmd overlay fabricate` can't test a size (it takes int and colour types only).
- Android's clock was **GMT, 12-hour**. `cmd alarm set-timezone` as root works at runtime (tested).

Fixes, **on the tablet since 20:55** (owner's OK; cella 1.6.3-28, cella-oneback 1.6.3-28,
cella-images 22-1, `rpm -V` clean, image hashes = out/'s). Checked there: Android up in 36 s, the
status bar's inset frame is [0,0][0,0], `waydroid.translucent_tasks` is published, and SyncTime over
D-Bus took Android from GMT/12-hour back to Europe/Helsinki/24-hour. The owner's tests of the cards
are next:
- cella **1.6.3-28** (0e38a30 + 83a58cc + 229f90f, `rpm/out/`): no force-stop; the session runs while any app is in
  front (ContainerManager.AnyAppOpen); ContainerManager.SyncTime sets the host's zone and the user's
  12/24-hour format at Android's unlock and on every change. Also carries -26/-27 (launcher uninstall).
- **Guest build 22** (`logs/build-22.log`): build 20 plus device/waydroid 0007 (status bar 0dp),
  vendor/lineage 0004 (drops LineageOS's 28dp, which won over the device's: aapt2 links the static
  overlays device first, LineageOS's no-rro after, and the last one wins; build 21 had 0007 without
  it and still showed 28dp in framework-res), frameworks/waydroid 0008 (`waydroid.translucent_tasks`,
  snapshot failures logged) and hardware/waydroid 0009 (frames go to Android's focused task's card
  unless its top activity doesn't fill the screen; the old card is read back at once). Untested: the
  CPU readback of the client target on this gralloc (a UBWC buffer would read back scrambled) and
  the 0dp status bar. Check a build's status bar height with out/host's aapt2 `dump resources` on
  framework-res.apk.

**On the tablet since 23:35** (owner's OK): cella 1.6.3-29, cella-oneback 1.6.3-29, cella-images 23-1
(`rpm -V` clean; build 23's hwcomposer is byte-identical to the module build the owner tested). The
owner's card tests on 22 found the two traps in §5 (UBWC; gralloc buffers across the doze): 1.6.3-29
sets vendor.gralloc.disable_ubwc=1 (in waydroid.prop with the other boot props; the tools version
1.6.3-cella2 made the container manager rewrite it), build 23 adds hardware/waydroid 0010. Test edits
removed: the hwcomposer overlay file and the prop line added to waydroid_base.prop by hand. Checked:
Android up in 35 s, Europe/Helsinki, 24-hour, status bar 0dip. cella-images 22-1 is the rollback
copy in the port's build/held/.

**2026-12-14:** cella 1.6.3-24 (the review's race fixes, §2 "Threads and races") is built into the
next install images, not on the tablet yet. Guest patch `frameworks/waydroid/0007` (rotation read
when the watcher is set) waits for guest build 20. The tablet has build 19.

**Since ~22:30 the tablet runs the fresh RELEASE install** (0.0.1.202612131730, no root key: I can't log
in until the owner turns on developer mode and adds a key; the list below "checked 17:10" is the old
install, gone). It is the **PRIVATE-DEBUG** zip after all (owner confirmed), so root SSH works over
Wi-Fi with the port's key (host key from the owner's `~/.ssh/known_hosts`). **cella 1.6.3-21 is
installed (23:20)** and did the whole fresh-install path: set Android up by itself, installed microG
and Aurora from the owner's waiting wizard choices, started Android once. The owner's findings, and
what 1.6.3-20 (4d1cc19) and -21 (acc4afc) do about them:

- **"cella won't launch", and Settings > cella shows no Android version:** nothing ran `cella init` on a
  fresh install, so everything stopped at "not initialized" (the wizard's setup too). 1.6.3-20: the
  container service runs `cella init` itself from the preinstalled images when nothing is set up
  (`initializer.auto_init`, at its start and in GetAndroidInfo; `ensure_initialized` makes every
  `cella` command ask it), and reads the version from system.img (mounted read-only in /run) when
  its saved info is older than the image. Until it is installed: `devel-su cella init` once.
- **Wizard:** the owner wants cella's step after the network step, an install later when there was
  no internet, and a way to decline. The wizard has one extension point, before its network step,
  so the page now *is* the network step (the system's NetworkCheckDialog with the wizard's own
  texts), and cella's dialog comes after it; both are pushed (a replaced page would destroy the
  component the next one comes from). "Use Android apps" is on the first page. cella-setup waits
  for connman ready/online without a limit, retries every 15 min until every chosen app is "on",
  and leaves `pending` set until then. Parse-checked with qmllint in the builder; only a fresh
  install shows it for real.
- **microG and Aurora failed together** (found on the tablet with 1.6.3-20): both jobs downloaded to
  `download-0.apk`, and the wizard's setup runs them at once. 1.6.3-21: `tools.cella.download_names`
  puts the component in the name. Settings installs one at a time and never hit it.
- **Offline after the wizard** (owner: Android should set up offline; only the stores and microG need
  the network): Android was already set up offline (`cella setup` goes through ensure_initialized).
  1.6.3-22 (c5268c5, installed 23:38) starts Android once right away when offline, writes
  `/apps/cella/setup/status` (network/installing/retry), which Settings > cella shows under "Android
  is", and posts a notification while offline (id in `/apps/cella/setup/notification`, closed when
  done). Tested on the tablet with the network check faked offline for three checks.
- **"Missing DMA-BUF support" / "Configure wayland_keyboard" at every Android start** (owner, 23:40):
  1.6.3-23 (b7b30e6, installed 23:45) drops them in the notification bridge
  (`tools.cella.hidden_notification`: package "android" and "wayland_" in the title or "DMA-BUF" in
  title/text; also catches "wayland_keyboard configured"). Tested with guest 17: all three dropped.
  The owner chose both fixes: guest build 18 was started 23:41 (18GiB/50, `logs/build-18.log`, RAM
  guard `logs/watch-cella-build-18.log` in the port), then cella-images 18 and one image rebuild.
- **USB offers only "Charging"**: the debug image's USB fallback (port HANDOVER §10); fixed in the port.

**The old install (checked 2026-12-13 17:10, before the fresh install):**

- **Packages:**
  - cella 1.6.3-18 and cella-oneback 1.6.3-18 (RPMs).
  - waydroid-sensors 0.2.0+git20261027-2.cella, installed 2026-12-13 17:45, with Android restarted
    after it. The owner confirmed rotation works.
  - **python3-gbinder 1.3.1+git7+cella1**, built by us and installed 18:09. It replaces Chum's
    package, which was really gbinder-python 1.1.2 and crashed the session (§5, first trap). The
    repo is `~/Projects/SFOS/gbinder-python`, branch `cella`.
- **The Android 17 guest images are build 17:**
  - system 71dd3eee4084b477…, vendor d5d969caf01e333a…
  - They are the same files as cella-android's `out/` after build-17.log: system from 2026-12-13
    09:06, vendor 08:31.
  - They live in `/home/waydroid/cella-images`, which `/etc/waydroid-extra/images` links to. They
    were copied by hand, not packaged.
- **The A13 images and data are kept** for going back: `/home/waydroid/cella-images-a13`,
  `~defaultuser/.local/share/waydroid-a13`, `/root/waydroid.cfg.a13`.
- **`waydroid.cfg`:** `vendor_type = HALIUM_17`, `mount_overlays = True`.
- **Android is running**, started 18:10 to test the gbinder fix; the session stayed up. The codec
  test is still active.
- **Temporary debugging still in place:**
  - `/run/user/100000/systemd/user/cella-session.service.d/50-cella-debug.conf` sets
    `PYTHONFAULTHANDLER=1` (the session prints every thread's stack if it crashes). It is gone at
    reboot; to remove it earlier, delete it and run `systemctl --user daemon-reload` as defaultuser.
  - `/run/cella-dbg/watch-*.txt`: guest logcat per session, root-only.
- **A test is live: the host's Qualcomm hardware codecs inside Android.** Five files are in
  `/var/lib/waydroid/overlay/vendor/etc`; see §7. To undo, delete them and restart Android. It isn't
  in cella's code yet.
- **In the guest:**
  - microG 0.3.18 (GmsCore + Companion) and Aurora 4.8.5-preload, both privileged system apps;
  - F-Droid 2.0.3 as an ordinary app;
  - and the owner's own apps.
  - Aurora's ToS, Google sign-in and microG's permissions are the owner's to accept.
- **dconf `/apps/cella/`:** `keep_running=-1` (until stopped) and `notifications=true`. On 2026-12-12
  both were unset; leave them, they're the owner's.
- **The host's media stack has the sfos-codecs packages** since 2026-12-13 17:45: ffmpeg
  8.1.2+git1+codecs1 replaced Jolla's, plus x264, x265, dav1d, gst-plugins-ugly and -bad-extra. See
  sfos-codecs' HANDOVER.

**Confirmed by the owner:**

- Touch, covers, launcher icons and Back (OneBack) on the Android 17 guest (2026-12-09).
- Firefox Focus installed through Aurora without a prompt: "done and works".
- Rotation with guest build 13 and typing with the host keyboard (2026-12-12).
- "audio works now" (2026-12-13, cella 1.6.3-18).
- With the host-codec test and sensors 2.cella (2026-12-13 evening): "YT works now as it should and
  rotation works".
- **Then: "Angry Birds 2 doesnt launch anymore".** Every Android start died a few seconds in. Cause:
  §5, first trap; fixed 18:09. The owner's own retest of the game is still to come.

- With python3-gbinder 1.3.1+git7+cella1 (2026-12-13 ~18:30): "Angry Birds 2 works now".

**In the port's fresh install image, built 2026-12-13 20:16 and not flashed yet**
(`Sailfish_OS-5.3.0.25-gta4xlveu-0.0.1.202612131730[-PRIVATE-DEBUG].zip`):

- cella and cella-oneback 1.6.3-19: requires our python3-gbinder, fault handler in the session.
- cella-images 17-1: guest build 17 (the same files as on the tablet) in
  `/usr/share/waydroid-extra/images`, so Android works on first boot (§4, "The guest images as a
  package").
- python3-gbinder 1.3.1+git7+cella1 and waydroid-sensors 2.cella.
- Not in it: the hardware-codec test overlay (it lives in `/var/lib/waydroid/overlay`, §7 step 2),
  and the owner's Android apps and data. **A fresh install wipes /home, and with it Android's data
  (`~/.local/share/waydroid`) and the apps' progress.**

**Reported by the owner on 2026-12-13, each followed up in §7:**

- YouTube is capped at 720p and slow to start a video.
- Every Android restart sends the Settings app to the app switcher.
- With the tablet in landscape, Android apps start in portrait.

**Verified on the tablet but not yet seen by the owner:** the Settings › cella page (no QML warnings,
every switch tested over D-Bus/dconf). A test notification "cella-test8 / forwarding-test-8" may still
sit in the owner's Events: swipe it.

**Git:**

- Local branch `cella`, made from `main` = upstream Waydroid a1a1936 (`UPSTREAM`). Everything was
  committed on the owner's request (2026-12-13 evening). The latest commits:
  - 9048799 image: package the guest images as cella-images
  - 1cf9fd9 HANDOVER: host codecs, sensors, the gbinder crash, image patch table
  - 918c57c cella: require our python3-gbinder, fault handler in the session (1.6.3-19)
  - 47b2731 hwcodec-test: the files of the host Qualcomm Codec2 test (throwaway, §7)
  - e16b03e image: full-UI window only when kept, no FFmpeg AV1 decoder (build 18)
  - b7a1eae waydroid-sensors: report the orientation when Android enables it (2.cella)
- Waydroid's `.gitignore` ignores `*.spec` (PyInstaller). Our specs are tracked anyway: add a new one
  with `git add -f`.
- The guest tree's local commits (cella-android/android) are all exported to `sfos/image/patches/`
  (§4).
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
                                  (Start, Stop, ForceStop, Freeze, Unfreeze, RefreezeAfter,
                                   GetSession, AppAlive, InstallBundledApps, HideLineageShell,
                                   GetAndroidInfo, GetPrivilegedStore, SetPrivilegedStore,
                                   Get/SetComponent(s), CheckComponentUpdate, Get/SetMicrogServices)
                                  │ LXC (/var/lib/waydroid/lxc), binder = /dev/puddlejumper…
                                  ▼
                          Android 17 guest (system.img + vendor.img, overlay /var/lib/waydroid/overlay)
                          host GPU via /vendor_extra (HALIUM_17), buffers to lipstick as android_wlegl
```

**Threads and races** (the 2026-12-14 review, 1.6.3-24):

- One process runs the session: the one that gets the bus name `id.waydro.Session` (atomic,
  `do_not_queue`). Another `cella install`/`launch` that loses that race waits for its Android
  (`wait_ready`) and stops only a session it owns (`stop_own`). A process never calls its own bus
  name synchronously (25 s NoReply, see `session_manager._manager`).
- The session's GLib default context runs every callback: D-Bus, libgbinder's binder calls (the
  keyboard's too) and `GLib.idle_add`. The services' own threads only set up and wait. Their
  loops are on the same default context, so they don't dispatch while the main loop runs.
- The audio bridge has one thread per connection. `_connections` and `_stopped` go under `_lock`.
- In the container service, D-Bus methods run on its main loop one at a time. store_manager's
  downloads and InstallBundledApps run in threads: `_jobs` goes under `_lock`, and a pending APK
  installs under `_install_lock`. A short thaw (prop, install, list, a dconf change) freezes
  again with `RefreezeAfter(Unfreeze())`, which leaves Android thawed if another Unfreeze, such
  as a launch, came in between.
- The temporary APK copies in Android's `/data/waydroid_tmp` have one name per writer.

**Host tools** (Python, `/usr/lib/waydroid/tools` when installed):

| File | What |
|---|---|
| `tools/cella.py` | cella's own constants and helpers. It has the Sailfish detection and props, and the settings: dconf `/apps/cella/`, `read_setting`, `idle_seconds`, `forward_notifications_prop`. It also has the Android info and the Aurora release/allowlist helpers |
| `tools/actions/app_manager.py` | `install`, `launch`, `remove`: start the session unit if none runs and wait for the session and Android's unlock. `launch` opens the app and exits once it is in front. `install` and `remove` (`_session_job`) hold the session with `Busy` while they work, wait (15 s at most) until the session wrote or deleted the app's launcher entry, then `Idle`. They thaw Android with `_thawed`: every command calls Unfreeze, only one that found Android frozen refreezes, and RefreezeAfter skips that if anything thawed since. Without a systemd user manager they host the session themselves (`_host_job`), as before |
| `tools/actions/session_manager.py` | the session. It idles (`_idle`: keeps Android `keep_running` s, or until stopped) when the last app closes and no command holds it. `Busy`/`Idle` (D-Bus, per caller; a caller that exits counts as Idle) let install and remove share a session with each other and with an app: none stops it under another. It also has wait_ready/IsReady and forwards notifications |
| `tools/actions/container_manager.py` | the root D-Bus service. Start mounts the rootfs, saves Android info, configures binder/LXC. It also holds the owner check (uid 0 or group `sailfish-system`) and runs the bundled-app install thread |
| `tools/actions/store_manager.py` | Aurora switch: download → verify → overlay files; off = install as a data app first; after unlock `pm uninstall-system-updates` once |
| `tools/helpers/apk.py` | pure-Python APK v2/v3 signature verifier (RSA PKCS#1 v1.5 + PSS) and binary-XML manifest reader. The tablet has no openssl or python cryptography |
| `tools/services/*` | host services the guest calls (user/notification/clipboard/hardware managers) |
| `tools/services/screen_hold.py` | in the container service: while Android holds the screen (IHardware.setScreenHold, frameworks/base 0002) and an Android card is lipstick's topmost window (`privateTopmostWindowProcessId` in the container's cgroup, `tools.cella.in_container`), an mce blanking pause renewed every 30 s. lipstick has no Wayland idle-inhibit, so the composer's inhibitor never reaches mce. Every Android stop, suspend and reboot drops it (the service outlives Android, so mce never sees the connection close) |
| `tools/helpers/images.py` | the guest prop file. It includes `persist.waydroid.forward_notifications` |

**Sailfish files** (`sfos/`):

| Path | Installed as |
|---|---|
| `systemd/cella-session.service` | user unit, `ExecStart=/usr/bin/cella session`. The session lives here, not in the launcher's process |
| `systemd/cella-boot.service` | user oneshot in `post-user-session.target.wants`; starts the session if dconf `start_at_boot` is true |
| `systemd/cella-launch@.service` | user oneshot `cella launch %i` (Settings' "Android settings"/"OneBack settings" buttons) |
| `systemd/cella-remove@.service` | user oneshot `cella remove %i`, started by the patched launcher's uninstall. `cella remove` calls the container service's `RemoveApp` (root `pm uninstall` in the container, owner only, refuses cella's own apps). Not the guest's IPlatform.removeApp: Waydroid's code calls setInstallerPackageName first, a SecurityException (binder exception -1) for apps another store (Aurora) installed |
| `launcher/launcher-patch.py`, `launcher/cella-launcher.service` | `/usr/libexec/cella/launcher-patch` and a system oneshot before `systemd-user-sessions.service`: patches a copy of lipstick-jolla-home's `launcher/Launcher.qml` into /run/cella/launcher and bind-mounts it over the original, so the app grid's uninstall sends cella's entries (`~/.local/share/applications/waydroid.<pkg>.desktop`) to `cella-remove@<pkg>.service` instead of Jolla's installation handler (which refuses: "Android App Support not installed"). Patch doesn't fit exactly → nothing mounted, launcher stock. `%transfiletriggerun`/`in` on that file unmount before and remount after an rpm transaction that touches it (rename onto a mount point is EBUSY). `launcher-patch check` says mounted / fits / doesn't fit. The launcher reads it at start: after install, reboot or restart the home screen |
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

- 79 tests at 1.6.3-18 (2026-12-13: all pass). Two are skipped without `CELLA_TEST_APK`.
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
V=1.6.3-18   # the version you built
for f in cella-$V.noarch.rpm cella-oneback-$V.noarch.rpm; do dssh "cat > /tmp/$f" < rpm/out/$f; done
dssh "rpm -Uvh --replacepkgs /tmp/cella-$V.noarch.rpm /tmp/cella-oneback-$V.noarch.rpm; rm -f /tmp/cella-*.rpm; rpm -V cella cella-oneback"
dssh 'systemctl restart waydroid-container.service'      # only while Android is stopped
```

- `dssh` = the port's SSH command in §6 (its own key and known_hosts; never skip the host-key check).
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
  the values of the last full build**, or the whole analysis runs again: 18GiB/50 since build 13
  (2026-12-12, the sensors change re-ran the analysis; before that 24GiB/100).
- `build.sh` exports `SOONG_NINJA=ninja`: siso read 15.6 GB of inputs from the HDD at 17 MB/s and sat at
  17 GB RSS.
- Use `--security-opt label=disable`, not `:z`: the relabel takes minutes on the HDD.
- A kati re-read after source edits is ~10 GB, which is fine.
- `systemimage vendorimage` takes 14–17 min incremental. The full run 4 took 11 h 27 min.

**Image patches** (local commits in the tree, exported to `sfos/image/patches/`; `apply-patches.sh`
applies them in folder order). "Image": the build that first had it, where the patch says so. Since guest build 19 (2026-12-14) every patch is in an image. The full list,
2026-12-13:

| Patch | Why | Image |
|---|---|---|
| build/soong 0001 | GOMEMLIMIT/GOGC on soong_build's command line (Soong runs it under `env -i`); the RAM caps work only through this | all |
| system/core 0001 | ueventd: `fsopen()` is Linux 5.2+; on ENOSYS skip the uevent regeneration (host kernel 4.14) | ≤ 11 |
| system/core 0002 | libcutils: ask the fd whether it is a memfd when readlink is refused. Chromium's sandbox made every WebView page blank (this guest uses ashmem) | 14 |
| system/apex 0002 | apexd: read-only /sys on ENOSYS; unlabeled loop nodes when setfscreatecon fails (SELinux built in, no policy); mkdir /dev/block | ≤ 11 |
| frameworks/native 0001 | libui (API 36+) accepts IMapper 2/3 again: the host only has the passthrough mapper 2.x | ≤ 11 |
| hardware/interfaces 0001 | mapper 2.1 passthrough: gralloc.qcom lacks gralloc1 function 23 → the 2.1 extras are optional (2.0 behaviour) | ≤ 11 |
| vendor/waydroid/init 0001 | waydroid-init is MAINLINE-only: keep a Halium host's gralloc/EGL/vulkan props and the gralloc 2.0 service | ≤ 11 |
| external/minigbm 0001 | gbm_mesa_driver only with Mesa's libgbm | ≤ 11 |
| packages/apps/SetupWizard 0001 | WayDroid-ATV's "skip bluetooth pairing", rebased | ≤ 11 |
| hardware/waydroid 0001 | A14+ app layers are `VRI-<pkg>/<title>` (no `TID:`): find the task through the task table | ≤ 11 |
| hardware/waydroid 0002 | task HAL's hand-written IActivityTaskManager numbers for A17 (setFocusedTask 18, removeTask 20, removeAllVisibleRecentTasks 21); IPlatform descriptor `id.waydro.waydroid.IPlatform` | ≤ 11 |
| hardware/waydroid 0003 | single-window mode: keep focus on a task drawn inside the app's window (the installer's "Install?" dialog was aborted by a refocus) | ≤ 11 |
| hardware/waydroid 0004 | tell lipstick which way Android's picture faces (buffer transform in the frame's own commit; alien_surface beside the xdg toplevel) | 12 |
| hardware/waydroid 0005 | Waydroid's stub sensors HAL service: the A17 guest had AOSP's example HAL, a fixed accelerometer | 13 |
| hardware/waydroid 0006 | pause Android while lipstick shows its window as a cover or hides it (picture covers) | 16 |
| hardware/waydroid 0007 | end a closed card's app at once, and keep its last frame off a new card | 17 |
| **hardware/waydroid 0008** | the bootstrap full-UI window calibrates without mapping (no buffer) when it isn't kept (`waydroid.background_start`). It mapped for a moment at every start, so lipstick raised it and dropped to the switcher (§5). The first version (no window at all) left the display 0x0: build 18 crashed SurfaceFlinger | 19 |
| frameworks/waydroid 0001 | WayDroidService keeps its PackageMonitor in a field (A17 holds it weakly → GC'd → no install/remove events) | ≤ 11 |
| frameworks/waydroid 0002 | publish the display rotation (`waydroid.display_rotation`) for the hwcomposer | 12 |
| frameworks/waydroid 0003 | `closeTask`, which ends a closed task's app at once (removeTask waited ~10 s for the next idle) | 17 |
| frameworks/waydroid 0004 | no Bluetooth test in setprop (WayDroid-ATV's "hello??????" and BT on at every call) | 17 |
| **frameworks/waydroid 0005** | don't front a home task (Settings' FallbackHome) when showing an app | 19 |
| **frameworks/waydroid 0006** | no "Missing DMA-BUF support" notification (a hybris kernel has ION, no DMA-BUF heaps) | 19 |
| **frameworks/base 0001** | no keyboard-layout notification for the host compositor's keyboard (wayland_keyboard) | 19 |
| frameworks/base 0002 | DisplayContent tells the host when the default display's screen wake lock changes (Hardware.setScreenHold, background thread, also the first pass after a system_server start): the host keeps its display on during videos | — (overlay test 2026-12-20) |
| frameworks/waydroid 0009 | `IHardware.setScreenHold` (oneway, code 8) + `Hardware.setScreenHold`, for frameworks/base 0002; an older host ignores it | — (overlay test 2026-12-20) |
| device/waydroid 0001 | take the sensors from the host again (HIDL 1.0 in the device manifest + the stub gated by waydroid.stub_sensors_hal) | 13 |
| device/waydroid 0002 | keep Android's volume at full (config_useFixedVolume): the host owns the volume | 15 |
| device/waydroid 0003 | leave out Bluetooth, AudioFX, Seedvault and the like: memory on a 4 GB tablet | 16 |
| device/waydroid 0004 | leave out LineageOS's updater | 17 |
| device/waydroid 0005 | no colour fade when Android's screen goes off (the cover kept a black frame) | 17 |
| **device/waydroid 0006** | count the device as set up (DEVICE_PROVISIONED, USER_SETUP_COMPLETE): cella disables the setup wizard, and Settings exited with "Device is not provisioned" | 19 |
| vendor/lineage 0001 | let devices leave out Seedvault | 16 |
| vendor/lineage 0002, 0003 | keep Seedvault's backup transport with Seedvault; let devices leave out the updater | 17 |
| **external/stagefright-plugins 0001** | don't list FFmpeg's AV1 decoder: it decodes nothing on ARM, and YouTube stalled on it for 10–20 s before falling back to VP9 (§7) | 19 |

cella already works around two of them: frameworks/waydroid 0005 since 1.6.3-15 (Settings opens by its
action) and device 0006 since 1.6.3-16 (cella sets both flags at unlock). So for those two, build 18
tidies up rather than fixing anything the owner sees. hardware/waydroid 0008 and stagefright 0001 do fix visible problems.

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

**The guest images as a package** (2026-12-13): `sh sfos/image/build-rpm.sh <build> [out folder]
[rpm folder]` packs out/'s system.img and vendor.img as `cella-images-<build>-1.noarch.rpm` (80 s;
rpmbuild in the port's aarch64 builder, uncompressed payload, 1.6 GB). It installs to
`/usr/share/waydroid-extra/images`, cella's second preinstalled-images folder. `/etc/waydroid-extra/images`
is looked at first, so a newer build copied (or linked) there by hand takes over without removing the
package. The port's pattern requires cella-images; its build puts the RPM in the port's
`build/rpmbuild-cella-images/RPMS`, which `update-local-repo.sh` collects. For a new guest build,
rebuild the package with the new number before the next image.

## 5. Traps (each one cost time)

- **Qualcomm's gralloc compresses Android's buffers (UBWC), and a CPU read of one is noise.**
  2026-12-14 guest 22's first card after a second app opened showed a mostly transparent picture
  with dotted rows ("Frozen card … from buffer readback": hardware/waydroid 0009 reads
  SurfaceFlinger's client target with `cpu_render_to_pixels`). `vendor.gralloc.disable_ubwc=1` (read
  by `libgrallocutils.so` when the allocator starts; the guest had 0) fixed it: the owner's
  test of the same two apps gave clean cards. It is in SAILFISH_PROPS from 1.6.3-29, with the tools
  version 1.6.3-cella2 so existing installs rewrite their base props. The WMS snapshot path still
  saves nothing ("No snapshot of task N: no buffer": `getHardwareBuffer()` is null in-process).
- **A card's last frame doesn't survive Android's doze; freeze cards before KEY_SLEEP.** 2026-12-14
  (guest 22 + module builds 23-27-hwc): with compression off the first switch was clean, but cards
  went transparent after switching through lipstick's switcher (Android sleeps there after ~0.5 s).
  A debug build logged each frozen picture's content: the blank ones were "99% transparent, mean
  0,0,0", read after Android woke from the gralloc buffer the card had before the doze. An app opened
  from the grid as Android slept had drawn its splash into it instead (white), and one opened while
  Android was awake drew its opening animation into the card in front. hardware/waydroid 0010:
  `freeze_cards_for_doze` before KEY_SLEEP; a picked card (setFocusedTask) holds frames until its task
  draws (≤1 s), a task created with no card on screen until it draws (≤3 s); held frames go to no
  card and the cards freeze at the first. Owner 23:10: "it was clean"; holds end in 0.1-0.5 s. The
  freeze log line now gives "(N% transparent, N% black)": ~100% transparent means a dead buffer.
- **Test files bind-mounted over cella's installed files break the next `rpm -U`.** 2026-12-14 the
  1.6.3-26 test copies (`/run/cella-test/fix26/*` over six files in `/usr/lib/waydroid/tools`) made
  cella 1.6.3-28 fail with "cpio: rename failed - Directory not empty", after it had already written
  the files before them: a half-installed package, still registered as the old version. Check
  `grep /usr/lib/waydroid /proc/mounts` and unmount before installing; then `rpm -V` must be clean.
- **Chum's python3-gbinder "1.3.1+git7" is gbinder-python 1.1.2, and it kills the session on
  notification images** (2026-12-13).
  - The symptom: `cella-session.service` died with SIGSEGV a few seconds after Android was ready.
    Android went down with it, so every app launch failed ("Angry Birds 2 doesnt launch").
    The 11:03 crash the same morning was very likely the same.
  - **How it was found:** `PYTHONFAULTHANDLER=1` through a runtime drop-in for the user unit. It
    showed the crashing thread in `tools/interfaces/INotifications.py` line 81:
    `reader.read_byte_array()` on a forwarded notification's image. rich-core keeps no cores while
    its privacy notice isn't accepted, which is the owner's call.
  - **Cause:** Chum's commit 7a4b167 ("Add patch for older cython") moved the package's `upstream`
    submodule from 1.3.1 (86b8feb) back to a2c5093 = 1.1.2. 1.1.2's `read_byte_array` does
    `return <object>ptr, len`: it casts the array's data pointer to a Python object. Python then
    increments a "refcount" inside the read-only binder buffer, which is SIGSEGV. The cella code (from
    Waydroid 1.6.3) expects 1.3.x, which returns the bytes.
  - **1.3.1 still has two traps with libgbinder 1.1.56:**
    - A null string16/string8 is decoded from NULL, which is SIGSEGV too.
    - An empty or null byte array comes back as a non-NULL pointer with length 0, and the
      zero-length Cython view raises ValueError.
  - **The fix:** our build `python3-gbinder-1.3.1+git7+cella1` (repo
    `~/Projects/SFOS/gbinder-python`, branch `cella`, Chum's repo + 31821b9).
    - The submodule is back at 1.3.1, built without `--cython` (1.3.x rejects it, upstream issue
      #21).
    - The no-noexcept patch is applied only where `sailfishos_version` ≤ 5.0. The port's builder
      doesn't define that macro, and stripping `noexcept` under Cython 3 would leak callback
      exceptions into the thread state.
    - Patch 002: null strings → None (and their copies freed); byte arrays → a `bytes` copy, `b""`
      for empty ones.
  - **Build:** `USE_DIR=1 RPM_BUILD_NCPUS=4 sh ~/Projects/sailfishos-gta4xlve/scripts/build-mw.sh
    ~/Projects/SFOS/gbinder-python gbinder-python.spec` (4.5 min).
  - **Checked:** with it, the same boot (Firefox Focus starting, notification images processed) left
    the session running, with no WayDroidNotifications errors.
  - **Searches:** porters archive "waydroid notification", "gbinder segfault" and "waydroid session
    crash": 0 hits. Waydroid's issues: none. gbinder-python has issue #22 (a different
    use-after-free in local_transact_callback) and #21 (`--cython`).
  - **Telling Chum** (an issue or PR on sailfishos-chum/gbinder-python) is the owner's decision.

- **Android had no sound: Sailfish's PulseAudio refuses its audio HAL** ("Denied access to client with
  invalid authentication data" in the journal at Android's start). PulseAudio admits its own user or its
  cookie; the HAL runs as audioserver/audio. ATV's HAL connects once (`std::call_once`), so one refusal
  leaves Android without outputs for the whole run (`dumpsys media.audio_policy`: no speaker output,
  only Telephony Tx), and YouTube's player didn't start. 1.6.3-9 tried a second PulseAudio socket
  with `auth-group=audio`: it worked, but only where the host has a group with Android's number
  (hybris), so 1.6.3-10 does it Jolla's way instead: a bridge in the session (services/
  audio_manager.py), running as the user, listens on `$XDG_RUNTIME_DIR/cella/pulse` (mounted as
  `/run/xdg/pulse/native`), takes only peers with gid 1005 (SO_PEERCRED), and passes each to
  PulseAudio as its own connection. It rewrites only the client's first two packets
  (tools.cella.PulseHandshake): AUTH loses the SHM/memfd flags (PulseAudio would offer shared memory
  to its own user, which can't cross into the container), SET_CLIENT_NAME gets the bridge's
  application.process.id/user and binary "cella". sfos/pulse/xpolicy-cella.conf puts that in the
  `player` group; PulseAudio reads it at its start (restart pulseaudio.service, or reboot).
  Check: `pactl list clients` shows binary "cella", user defaultuser; the sink input has
  policy.group "player". If PulseAudio restarts while Android runs, ATV's HAL doesn't reconnect
  (call_once): restart Android. **Intermittent no-sound (2026-12-13, 1 start in 6, fixed 1.6.3-18):**
  PulseAudio turns on SO_PASSCRED per connection only after accepting it; the kernel adds a
  sender's credentials implicitly only before accept or after that, so an AUTH the bridge sent in
  between arrived as uid 65534 and was refused. The bridge now sends the handshake with explicit
  SCM_CREDENTIALS, as libpulse does (test_pulse_bridge_sends_credentials reproduces it). Symptom:
  `dumpsys media.audio_flinger` has only the Telephony Tx output, AudioTrack status -38, YouTube's
  player restarting ("Cannot create AudioTrack"), green frame/flicker; `setprop ctl.restart
  vendor.audio-hal-aidl` in the container recovers without an Android restart. Jolla's AAS (JP26): host bridge appsupportaudio as defaultuser,
  libresource, per-output streams (primary, deep buffer, VoIP…) sorted into groups by name.
- **Android's own volume quieted everything** (5 of 15 while Sailfish's was at its top: the keys only
  reach Sailfish). Guest build 15 sets config_useFixedVolume in the device overlay.
- **Games stutter and stall on this 4 GB tablet: it is memory.** Angry Birds 2 alone was ~1.2 GB (half
  in zram); Android ~1.3 GB after boot (system_server 258 MB PSS), Sailfish ~0.45 GB. Android's mixer had
  no underruns: the gaps came from the bridge/PulseAudio waiting on swap, the ANRs ("Waited 5000ms for
  FocusEvent") from stalled main threads. Measure with smaps_rollup (Pss+SwapPss), not RSS: RSS counts
  ~60-80 MB of shared zygote pages per app. Done:
  - ro.boot.audio.nominal_latency_ms=42 (1.6.3-11; ATV default 21). The HAL rounds Android's buffer up to
    a power of two frames: 42 ms = 2048, 43+ = 4096 (85 ms). PulseAudio keeps ~that much buffered.
    Jolla (JP26) buffers its default output 40 ms, deep buffer 80, fast 10, VoIP 20.
  - lmkd as Jolla's (1.6.3-12): use_minfree_levels=false (PSI works in the container: "Using psi monitors"),
    critical_upgrade=true, upgrade/downgrade_pressure 40/60, kill_heaviest_task=false. cella's
    waydroid.prop is loaded last by init, so it overrides system.prop's ro.lmk.*.
  - Image (device/waydroid/waydroid 0003, vendor/lineage 0001): no Bluetooth (HAL, manifest entry,
    feature withdrawn by cella_unavailable_features.xml), AudioFX, Seedvault (backup transport back to
    AOSP's), WaydroidUpdater. Changes PRODUCT_PACKAGES: the next guest build reruns the Soong analysis.
    Build 16 still sets Seedvault's transport: a product overlay (PRODUCT_PACKAGE_OVERLAYS, Lineage's
    overlay/common) outranks a device one (DEVICE_PACKAGE_OVERLAYS), so device/waydroid's
    def_backup_transport lost. vendor/lineage (uncommitted, for build 17) moves Lineage's into
    overlay/seedvault, added only with Seedvault. def_backup_transport seeds a fresh userdata only.
    Still in: LineageOS's own Updater (org.lineageos.updater, vendor/lineage common.mk) and the
    com.android.bt APEX (mainline; its service doesn't start without the feature).
  - Not changed: Dalvik heap (waydroid-init sets it from RAM at boot: 256m/512m here, Jolla 128m/256m).
- **Closing a card took ~10 s, the game's sound playing on.** Android's removeTask kills a removed
  task's processes only once its activities have stopped (ActivityTaskSupervisor
  killTaskProcessesIfPossible: "has an activity not stopped"), i.e. after the next activity
  (FallbackHome, restarted after lmkd) went idle. Meanwhile WMS's taskRemoved (sent when removal
  *starts*) made the hwcomposer forget the task, the still-drawing app self-healed it into a new
  card, lipstick activated that and the hwcomposer setFocusedTask()ed the dying task. Fix (guest
  build 16): IPlatform.closeTask (16th method, frameworks/waydroid) = removeTask + killUid for
  app uids (>= 10000; Settings shares system_server's uid), not force-stop (alarms/pushes keep
  working); the task HAL's removeTask calls it and falls back to removeTask on an old framework;
  the hwcomposer keeps a 30 s tombstone per removed task (display::removed_tasks, task_closing).
  Jolla's Android side has IAlienService closeApp/forceStopPackage (names only, JP26).
- **Covers: picture (default) or live, Settings > cella (1.6.3-13 + guest build 16).** lipstick
  tells an alien_surface hidden (off screen) or cover (QWindow::Minimized, in the switcher) — the
  same signal native covers get; lipstick sends no wl_surface.enter/leave. The hwcomposer used to
  ack and ignore it, and WayDroid-ATV's system.prop sets persist.waydroid.unfocused_doze_ms=0,
  which switched its whole screen-power logic off: Android never slept, a game ran on with the
  display off. Now with waydroid.live_covers=false (non-persist; the session writes it at boot
  and on dconf /apps/cella/live_covers changes, thawing a frozen Android for the binder call)
  an off-screen alien window counts as invisible, the doze gate opens for lipstick, and after
  500 ms with every window off screen KEY_SLEEP puts Android to sleep (dozing keeps the last frame
  on the card = the picture). Back on screen: cancel the check, KEY_WAKEUP, reassert focus.
  Jolla (JP26) has notifyAppHidden/homeResumed and isBackgroundEnabled/setBackgroundEnabled.
  Porter sources (hadk-faq, HADK HOT, porters archive) have nothing on Waydroid covers.
  Build 16's picture covers were black: going to sleep, DisplayPowerController fades the screen
  out with ColorFade (a black layer drawn over everything) before SurfaceFlinger stops, so the
  last frame kept on the card was black. Build 17's device overlay sets
  config_displayColorFadeDisabled (AOSP's switch): the screen goes off with the app's frame.
- **Android had no video decoder (YouTube: "fmt.noneavailable", canH264Main.0).** `dumpsys
  media.player` listed audio decoders and encoders only. On a hybris host the container sees the
  host's /vendor as /vendor_extra, and WayDroid's MediaCodecsXmlParser.h searches /odm_extra/etc
  and /vendor_extra/etc before /vendor/etc: the host's (Samsung's) media_codecs.xml won, the guest's,
  which includes media_codecs_ffmpeg_c2.xml, was never read ("component 'c2.ffmpeg.h264.decoder'
  not found in xml"), and WayDroid's Codec2InfoBuilder patch drops AOSP's c2.android video
  decoders unless ro.hardware.gralloc is minigbm (here qcom). The host's own codecs can't help:
  the guest's VINTF declares no OMX ("Cannot find an IOmxStore service") and the Codec2 client sees
  only the container's stores (ffmpeg, software, __ApexCodecs__). Fix (cella 1.6.3-14):
  ro.media.xml_variant.codecs=_ffmpeg_c2 makes the parser look for media_codecs_ffmpeg_c2.xml,
  which only the guest has (a standalone <MediaCodecs>; the guest's top file adds only
  max-video-encoder-input-buffers=12). mediaserver keeps the list it got at boot, so it takes an
  Android restart. Test without one: `start media.codeclist.generator; service call
  media.codeclist.generator 1` and read its log. Porter sources: nothing (one 2025 line asking
  about vendor_extra's priority). YouTube itself doesn't need these: it decodes AV1 in the app.
- **YouTube: "playback error" on every video, after a few minutes of working (2026-12-13).** Not
  cella: the owner's microG (0.3.18) has device attestation (DroidGuard) off, its default
  (DroidGuardPreferences.isEnabled defaults to false). YouTube asks for a player check
  (`yt_player_ias`) before each video and a PoToken; microG answers "DroidGuard should not be
  available locally" and its fallback throws NotImplementedError (DroidGuardHandleImpl.snapshot),
  PoTokens "response token data is missing or empty". YouTube let the first video play, then a
  reload (on return from the switcher) and every new video failed: "fmt.noneavailable",
  PLAYER_ERROR within 10 ms of loadVideo. Turning attestation on is the owner's choice (it runs
  Google's DroidGuard code). Logs: grep GmsGuardHandleImpl/DGFallback/PoTokens.
- **A Codec2 store that Android is told about but can't reach stops all of Android's codecs**
  (2026-12-13, host codec test).
  - The test declares the host's Qualcomm service in the guest's VINTF:
    `android.hardware.media.c2@1.0::IComponentStore/default`.
  - When that service crash-looped, media.codec and media.codeclist.generator waited for the
    "default" store, and no codec worked at all.
  - So cella may declare the store only when it is sure the service runs. Check
    `init.svc.<name>=running` and `lshal`.
- **minijail reads the seccomp policy files with O_NOFOLLOW.** The host's Codec2 service loads
  `/vendor/etc/seccomp_policy/codec2.vendor.{base,ext}.policy`, which inside the container is the
  guest's /vendor.
  - A symlink to `/vendor_extra/etc/seccomp_policy/…` aborts the service with "Could not read base
    policy file".
  - Copies work (mode 644).
- **Codec order: an XML `rank` attribute beats the component's own rank, and lower comes first.**
  - The guest's FFmpeg decoders had rank 0 and Qualcomm's report 256, so FFmpeg won every type.
  - With `rank="512"` on c2.ffmpeg's h264/hevc/vp8/vp9 decoders, `dumpsys media.player` lists c2.qti
    first.
  - The Codec2 client also sorts the store named "default" first.
- **The guest's media XML search order** is /product/etc, /odm_extra/etc, /vendor_extra/etc,
  /odm/etc, /vendor/etc, /system/etc. `<Include href="media_codecs_c2.xml"/>` in a guest file
  therefore finds the host's Qualcomm list first.
  - That list is Qualcomm-proprietary: include it at run time, never copy it into a repo.
  - An included file may have `<MediaCodecs>` or `<Included>` as its root.
- **FFmpeg's AV1 decoder decodes nothing on ARM.** In this build it is a hwaccel-only wrapper (VA-API),
  and libdav1d is off in the arm64 build.
  - YouTube took the listed c2.ffmpeg.av1.decoder for a decoder.
  - It stalled ("android.stuck.bufferfull") and fell back to VP9 after 10–20 s: the owner's "takes
    a long time for the video to start".
  - external/stagefright-plugins 0001 drops the entry (build 18). The test overlay's list leaves it
    out already.
- **The full-UI window flashes at every Android start, and lipstick reacts to it.** The guest
  hwcomposer always made its "Waydroid" toplevel at init, and with `waydroid.background_start` (true)
  destroyed it at once.
  - `window::create` commits, waits for the configure and attaches a 1x1 buffer, so the window
    mapped.
  - Lipstick raised it over the Sailfish app in front (the owner had Settings › cella open) and,
    when it went away, dropped to the app switcher. The owner saw "minimises (goes to multitask
    view) the settings app".
  - In logcat, "creating toplevel task=0 app=Waydroid" appears ~11 s before any task. It isn't the
    boot animation: `debug.sf.nobootanimation=1`.
  - hardware/waydroid 0008 makes the window only when it is kept (build 18).
- **Android learns the device orientation only on a change.** waydroid-sensord forwards SensorFW's
  orientation events, and SensorFW sends one only when the orientation changes. So an app opened
  with the tablet already in landscape started in portrait until the tablet was turned.
  waydroid-sensors patch 0002 sends the current orientation when Android enables the sensor
  (2.cella, built, not installed).
- **"Android settings" opened nothing.** WayDroidService.frontOrLaunch fronts any task whose
  activities belong to the package (findTaskForPackage), and Settings' FallbackHome, a home task
  the composer never shows (blacklisted_apps), is com.android.settings too. cella 1.6.3-15 opens
  Settings by its action (tools.cella.LAUNCH_ACTIONS, IPlatform.launchIntent); the guest skips home
  tasks from build 18 (frameworks/waydroid, uncommitted).
- **microG has no grid icon:** WayDroid's user_manager system_apps list (com.google.android.gms
  among them) writes NoDisplay=true. Settings > cella has a microG button (1.6.3-15), shown when
  ~/.local/share/applications/waydroid.com.google.android.gms.desktop exists.
- **JP26's Android setup (names/structure only, for a cella equivalent).** jolla-startupwizard
  has AppSupportDialog/AppSupportAdvancedPage (the tablet's 0.8.23 has them too, but they install
  Jolla's Android support from the Jolla Store). Advanced options: components (Connectivity,
  Compatibility: microG) and microG online services: device registration, cloud messaging,
  device attestation, network location, Store device sync; "Disable online services", "Reset to
  defaults". The wizard writes /var/lib/jolla-startupwizard/microg.xml; aliendalvik-microg's
  appsupport.conf.d/20-microg.conf binds /opt/appsupport/etc/microg.xml to system/etc/microg.xml.
  That file is microG's own defaults mechanism (play-services-base SettingsProvider reads
  /system/etc/microg.xml and /<partition>/etc/microg.xml; keys like checkin_enable_service,
  gcm_enable_mcs_service, safetynet_enabled, droidguard_enabled). The wizard's own extension hook
  is extensions/PageAfterFingerPrint.qml (main.qml line 62 on the tablet). Aurora on JP26 is an
  RPM (harbour-apk-com.aurora.store); cella installs Aurora's signed release (STORE).
- **microG / Aurora Store / F-Droid components and the wizard step (cella 1.6.3-15).**
  Owner's decisions (2026-12-13): cella's own wizard step with Advanced options (cella, microG
  plus its online services, Aurora Store, F-Droid); official microG as a privileged system app;
  services all on (attestation too); F-Droid an ordinary app; wizard defaults cella+microG+Aurora.
  - tools/actions/store_manager.py is now generic (tools.cella.COMPONENTS: MICROG from GitHub
    microg/GmsCore, cert 9bd06727...; STORE (Aurora) from GitLab; FDROID f-droid.org/F-Droid.apk,
    cert 43238d51...). D-Bus: GetComponent(s)/GetComponents/SetComponent(sb)/
    GetMicrogServices/SetMicrogServices(b,as); the old Get/SetPrivilegedStore remain.
  - System apps: overlay/system/priv-app/<dir>/<dir>.apk plus lib/<isa>/*.so. Android doesn't
    unpack a bundled app's libs: a priv-app directory is a "cluster install" and looks in
    <dir>/lib/arm64 (PackageAbiHelperImpl). The allowlist = every permission the APK requests
    (apk.requested_permissions): ro.control_privapp_permissions=enforce makes a missing
    privileged entry fatal at boot. microG: 14 privileged perms, Companion 3, all covered.
    repair_native_libs unpacks libs for system APKs that lack them (Aurora's
    libandroidx.graphics.path.so was never unpacked before).
  - Signature spoofing: LineageOS's ComputerEngine.isMicrogSigned/generateFakeSignature, only for
    microG's real key: works for system and user installs alike.
  - A user install signed with another key is refused (Android would delete it with its data).
    After turning on, the next unlock runs pm uninstall-system-updates only if the update is not
    newer than the system copy. Turning off needs Android running (installs an ordinary copy
    first, keeps data).
  - microG's defaults: overlay/system/etc/microg.xml, a SharedPreferences map (microG's
    SettingsProvider reads /system/etc/microg.xml; a default counts until changed in microG).
    sysconfig cella-microg.xml: allow-in-power-save for GmsCore.
  - Wizard: sfos/wizard/PageAfterFingerPrint.qml in /usr/share/jolla-startupwizard/extensions
    (main.qml's extension slot; acceptDestination networkCheckComponent, checked in a harness on
    the tablet). It writes /apps/cella/setup/* and starts cella-setup.service (`cella setup`):
    it waits for the container service's downloads (network retries up to 2 h), then starts
    Android once. cella-boot.service re-runs it at login while setup/pending is true.
  - Not yet tested on the device: the real wizard (needs a fresh setup), the Settings section's
    D-Bus calls, a real microG switch. Host end-to-end download/verify/layout test passed.
- **Android Settings exits at once: "Device is not provisioned".** cella disables
  org.lineageos.setupwizard (SHELL_PACKAGES), which sets global device_provisioned and secure
  user_setup_complete when it finishes; SettingsHomepageActivity finishes itself without them
  (the launch itself worked: task created, removed 33 ms later). cella 1.6.3-16 sets both at
  unlock (PROVISIONED_SETTINGS); device overlay SettingsProvider config.xml
  def_device_provisioned/def_user_setup_complete true from build 18 (no product overlay sets
  them). Nothing in hadk-faq/HOT/porters archive.
- **Settings > cella > Restart Android did nothing** (2026-12-13): the page's poll saw the
  session leave the bus and called StartUnit while systemd still had the unit active, a no-op.
  1.6.3-16 uses RestartUnit. Start right after Stop has the same race in principle.
- **microG as a system app works** (verified 2026-12-13 09:23 boot): both packages SYSTEM +
  PRIVILEGED from /system/priv-app after the unlock's uninstall-system-updates, privileged
  permissions granted, deviceidle whitelist, /system/etc/microg.xml read from the overlay.
  Updates (1.6.3-16): CheckComponentUpdate compares versionCodes from the release's asset names
  with the system APKs; while Android runs a download is staged in cella-store/staged-<id> and
  prepare_overlay puts it in place at the next container start.
- **Android notifications at every start** (2026-12-13, owner: "pointless spam"):
  - "Charging this device via USB": UsbDeviceManager (legacy handler) reads the host's
    /sys/class/android_usb/android0/state (CONFIGURED) and its uevents. persist.charging.notify=0
    in BOOT_PROPS (1.6.3-17). Hiding sysfs wouldn't stop the uevents.
  - LineageOS Trust onboarding ("Discover Trust", id 89) at boot until trust_interface_hinted=1;
    after that its warnings (SELinux, keys) unless secure trust_warnings=0. 1.6.3-17 sets both at
    unlock with `content` on content://lineagesettings. `content` is app_process: it needs
    cella's attach env (BOOTCLASSPATH etc. from android_env_attach_options); a bare lxc-attach
    aborts.
  - "Missing DMA-BUF support": WayDroidService, no /dev/dma_heap on the 4.14 kernel; codecs
    already fall back to gralloc. Build 18 drops the notification (log line kept).
  - "Configure wayland_keyboard": KeyboardLayoutManager, the compositor's keyboard pipe has no
    layout. Build 18 skips devices named wayland_* in maybeUpdateNotification (frameworks/base).
  - microG "Configuration required": no location_online_source. Owner chose beaconDB:
    MICROG_STRINGS in microg.xml when location is on (microG 0.3.18 reads <string> defaults);
    prepare_overlay rewrites an older file with the same services.
- **A root-side change needs the container manager restarted.** waydroid-container.service is a
  daemon: until 1.6.3-9 an upgrade left it on the old code (lxc.py ignored the new socket). The spec now
  try-restarts it on upgrade, which stops Android once.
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
| SSH to the tablet | `ssh -i ~/Projects/sailfishos-gta4xlve/build/ssh/id_ed25519_gta4xlve -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=~/Projects/sailfishos-gta4xlve/build/ssh/known_hosts root@192.168.2.15`. The tablet's host key is in the port's known_hosts; ~/.ssh/known_hosts has a stale one, so never bypass the check. For long commands write a script, `cat > /run/y.sh` over ssh, run it and remove it |
| restart Android | as defaultuser with `XDG_RUNTIME_DIR=/run/user/100000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/100000/dbus/user_bus_socket`: `systemctl --user stop cella-session.service`; wait until `lxc-info -P /var/lib/waydroid/lxc -n waydroid -s` says STOPPED; `systemctl --user start --no-block cella-session.service`; poll `a /system/bin/getprop sys.boot_completed x` for 1 (~26 s) |
| Codec2 stores | `a /system/bin/lshal x \| grep media.c2`; logcat "Available Codec2 services" (expect "default" "ffmpeg" "software" "__ApexCodecs__" with the host test) ; `a /system/bin/getprop init.svc.cella-host-codec2 x` |
| codec list and order | `a /system/bin/dumpsys media.player x`: each media type lists its decoders, the first is preferred. A list change needs an Android restart (or `start media.codeclist.generator`, see §5) |
| which decoder a video uses | logcat, grep `CCodec\|MediaCodec\|Codec2Client` for the component name (c2.qti.… or c2.ffmpeg.…) and `stuck`. **Always add `\| grep -vE 'https?:'`** (YouTube logs video IDs and URLs) **and `\| grep -vi fingerprint`** |
| a guest service's crash | `/data/tombstones/` and logcat "DEBUG". Tombstone headers carry the build fingerprint: filter it out before printing anything |
| test the host's codecs by hand | `a /vendor_extra/bin/hw/vendor.qti.media.c2@1.0-service x` would run it as root without seccomp; use the init service (§7) instead, which runs it as mediacodec like the host does |

Cold start, for reference (session 5 on build 11):

- host→init 2 s; 45 APEX loop mounts 3.7 s; init→zygote 9 s; zygote→"Boot is finished" 13 s; unlock
  1.6 s; app ~1 s
- in total ~28–32 s cold; a warm relaunch is 0.3–1.4 s

There's no single hog, which is why the session stays warm.

## 7. Open items and ideas

- **2026-12-13 afternoon: what's next, in order.** The owner reported three things that day:
  "YouTube quality is now capped at 720p", "it takes a long time for the video to start", Settings
  going to the app switcher at each Android restart, and apps opened in landscape starting in
  portrait. On codecs the owner said: "I would rather have proper hardware decorder support than
  any software" and "proprietary codecs are allowed to be enabled".

  1. **waydroid-sensors 2.cella: installed 2026-12-13 17:45, Android restarted.** The new
     waydroid-sensord runs (the container start launches it; the stop ends it). **Still the owner's
     check:** with the tablet already in landscape, open an Android app; it should start in landscape.
     Commit the spec change and patch 0002 when the owner asks.

  2. **Hardware video: the owner's YouTube test of the live overlay.**
     - **The theory to test.** YouTube's start delay is the AV1 stall (§5). The 720p cap is YouTube
       judging a software decoder (c2.ffmpeg VP9/H.264, rank 0 until the test), not the hardware.
       With c2.qti first, YouTube should offer 1080p and start at once.
     - **What to look at while the owner plays a video:**
       - logcat: which component is created (c2.qti.vp9.decoder or c2.qti.avc.decoder), any
         "stuck", and errors from the service, "media.hwcodec";
       - the resolutions YouTube offers;
       - start time; green or garbled frames; seeking; pausing to a cover and back.
       - Filter URLs and the fingerprint (§6).
     - **What runs now** (files under `/var/lib/waydroid/overlay/vendor/etc/`). cella's own three are
       copied to `sfos/hwcodec-test/` (uncommitted, with a README); the policies are the host's and
       stay out of the repo:
       - `init/cella-host-codec2.rc`: `service cella-host-codec2
         /vendor_extra/bin/hw/vendor.qti.media.c2@1.0-service`, class hal, user mediacodec, groups
         mediadrm camera drmrpc system, `ioprio rt 4`, task_profiles ProcessCapacityHigh. These are
         the host rc's values.
       - `vintf/manifest/cella-host-codec2.xml`: hidl `android.hardware.media.c2`, hwbinder,
         `@1.0::IComponentStore/default`.
       - `seccomp_policy/codec2.vendor.base.policy` and `codec2.vendor.ext.policy`: copies of the
         host's (§5: no symlinks).
       - `media_codecs_ffmpeg_c2.xml`: it shadows the guest's file of the same name (variant
         `_ffmpeg_c2`). Its root is `<MediaCodecs>`, with `<Include href="media_codecs_c2.xml"/>`
         (the host's list) and the guest's FFmpeg decoders without AV1. The h264, hevc, vp8 and
         vp9 ones are at `rank="512"`.
     - **What the host has.** The service is 32-bit HIDL, from the host /vendor (Android 17, SDK 37,
       board atoll). The guest has the 32-bit libraries (waydroid_arm64 with arm as second arch),
       and WayDroid's linkerconfig gives /vendor_extra/bin the vendor namespace, searching
       /vendor_extra/${LIB}.
       - Codecs: c2.qti avc, hevc, vp8 and vp9 decoders, plus their .secure variants. Encoders:
         avc, hevc, heic and vp8.
       - Hardware: Venus at /dev/video32 and /dev/video33.
       - cella's lxc.py already passes /dev/ion, /dev/kgsl-3d0, /dev/video* and /dev/dma_heap/*.
     - **Checked so far:**
       - `init.svc.cella-host-codec2=running`;
       - lshal lists IComponentStore/default;
       - "Available Codec2 services: default ffmpeg software __ApexCodecs__";
       - dumpsys media.player has c2.qti first for avc, hevc, vp8 and vp9.
       - **The owner's playback (17:4x): "YT works now as it should".** The logcat of that session
       was lost to the 17:46 restart, so which decoder YouTube used isn't recorded.
     - **But seccomp killed the service twice** (init: "Service 'cella-host-codec2' received
       SIGSYS", 17:48:26 and 17:48:27; init restarted it). No tombstone and no syscall number were
       written. To do: find the blocked call, for example by running the service once with
       minijail's logging, or comparing the host's policy against what the guest's bionic calls.
       Until then, a crash just sends Android to FFmpeg.

  3. **If it works, build it into cella** (a design, not written yet):
     - **A `prepare_overlay(args)`** beside `store_manager.prepare_overlay(args)` in
       container_manager's start, before `mount_rootfs`. Something like
       `tools/actions/codec_manager.py`. Only for a HALIUM container, and only when the host has
       `/vendor/bin/hw/vendor.qti.media.c2@1.0-service` and `/vendor/etc/media_codecs_c2.xml`.
       Else it removes its files.
     - **It writes** the rc, the VINTF fragment and the policy copies as above. Take the rc's user,
       groups and ioprio from the host's own rc in `/vendor/etc/init/`, not hard-coded. Copy only
       the policy files that rc names, each time, so they follow host updates.
     - **Its own variant name**, for example `_cella_c2`, instead of shadowing the guest's
       `media_codecs_ffmpeg_c2.xml`. `tools.cella.codecs_variant_prop()` then returns that variant
       when the file exists.
       - The file = an Include of the host's list (never a copy: it is Qualcomm-proprietary) + the
         guest's FFmpeg list. Read the FFmpeg list from the image at start, and add `rank="512"`
         to each decoder whose media type the host list covers.
       - That keeps working when the guest's list changes. After build 18 the AV1 entry is gone
         from the guest's list anyway.
     - **Never declare the store unless the service can start** (§5: a dead store stops every
       codec). Maybe check after boot that `init.svc` says running, and otherwise turn it off for
       the next start, with a log line.
     - **A Settings switch?** "Hardware video decoding", on by default. That's the owner's call.
     - **Open questions:**
       - The host list also has the `.secure` decoders. Widevine L1 apps may try them and fail, since
         the container has no TZ/DRM access. Watch for it; an Include can't drop single entries.
       - Hardware encoding (camera apps, video calls) comes with it: test it once.
       - Tests in `tests/test_cella.py` for the generation (rank rewrite, variant prop, MAINLINE
         skip).
     - **Searches before this fix (CLAUDE.md):**
       - porters archive "waydroid codec", "c2.qti" and "venus": 0 hits;
       - hadk-faq and HADK HOT: nothing about Waydroid codecs.
       - Upstream Waydroid's own handling of host codecs on Halium was not searched; do that before
         writing step 3.

  4. **Guest build 18** (the owner asked 2026-12-13 23:40; started 23:41). **Built 00:16 (23 min), BROKEN on
     the tablet** (installed 00:20, rolled back to cella-images 17 at 00:25; the 18 RPM is in the port's
     build/held/, not in the local repo): SurfaceFlinger aborts at start, "Invalid skiaCacheLimit (size:
     0x0) ... fail to find the largest display?", zygote restarts forever. Cause: hardware/waydroid 0008.
     The ctl's first window is what calibrates the display size (wayland-hwc.cpp create_window,
     `calibrating`); with waydroid.background_start (cella's default) 0008 makes no window, so 0x0.
     Idea for a real fix: keep the calibration window but skip the 1x1 buffer when the first configure
     already gave req_width/height (lipstick does: xdg-shell configures the initial commit), so the
     surface never maps; else fall back to full_width/height. Test with a module-only build
     (hwcomposer.waydroid) on the tablet before any image. The other build-18 changes checked in out/:
     services.jar has both notice fixes, the AV1 entry is gone, SettingsProvider rebuilt.
     - **0008 reworked** (owner: "Fix 0008 properly first"): hardware/waydroid b6814b8 (amended b5017ea; patch
       re-exported as 0008-hwcomposer-the-bootstrap-window-calibrates-without-m.patch). The bootstrap window
       is always made, and with background_start `display->calibrate_unmapped` makes window::create attach
       neither the calibration 1x1 buffer nor the background buffer (early return), so it never maps.
     - **Live test on the tablet since 00:53**: module build 19-hwc (`m hwcomposer.waydroid`, 10 min) in
       `/var/lib/waydroid/overlay/vendor/lib64/hw/hwcomposer.waydroid.so` on top of guest 17 (delete it and
       restart Android to undo). Android ready in 25 s, geometry scale 1 1200x2000 full 1200x2000 (same as
       17), guest hash matches. The window's creation can't be seen in logcat (logd starts later) and
       lipstick logs nothing: the owner checks Settings > cella restart and an app by eye. **Owner 01:00:
       "those 2 things work"** (Settings stays in front after restarting Android; apps show normally).
       Then guest build 19 (= 18 with the reworked 0008).
     - 01:05 owner: YouTube slow to start, ads audio only, autoplayed next video buffers forever. logcat:
       YouTube picked c2.ffmpeg.av1.decoder ~50 times (guest 17's list; §7). Interim: build 18/19's
       media_codecs_ffmpeg_c2.xml (only the AV1 entry removed, diffed) in
       `/var/lib/waydroid/overlay/vendor/etc/` from Android's next start. Remove both overlay files when
       cella-images 19 is installed (the image then has the same). Owner 01:10 after restarting Android:
       "youtube works now".
     - **Guest build 19** (01:00-01:19, 14 min, 18GiB/50, `logs/build-19.log`): 18 plus the reworked 0008; its
       hwcomposer is byte-identical to the tested one. cella-images 19 (01:21) is in the port's
       rpmbuild-cella-images; 17 moved to the port's build/held/ (rollback copy), 18 deleted. **On the
       tablet since 01:22**, both overlay test files removed. Android ready in 28 s, geometry 1200x2000, no
       notice reached the bridge (0 "Not posting"), WayDroidService logs "codecs use gralloc buffers", no
       AV1 entry, device_provisioned=1 user_setup_complete=1. It has hardware/waydroid 0008 (Settings to
     the switcher), stagefright 0001 (AV1) and the four tidy-ups in §4's table. Use the incremental
     command in §4 with the RAM caps of the last full analysis (18GiB/50), then deploy as in §4 and
     restart Android.
     - Build 18 drops the AV1 entry from the guest's list. If the test overlay is still in place, its
       own list (a copy of the old guest list without AV1) is then stale: replace it by step 3.

  5. **Session SIGSEGVs: solved 18:09** (§5, first trap: Chum's python3-gbinder was 1.1.2). The
     owner confirmed Angry Birds 2 works. Done in 1.6.3-19 (in the fresh image; the tablet still has
     1.6.3-18 with the runtime drop-in until a reboot): the session unit sets
     `PYTHONFAULTHANDLER=1`, and the RPM requires `python3-gbinder >= 1.3.1+git7+cella1`. The
     gbinder-python branch is committed (31821b9, tag 1.3.1+git7+cella1). Telling Chum is the
     owner's call.

  6. **Codec packages for the host** (`~/Projects/SFOS/sfos-codecs`, own HANDOVER):
     ffmpeg 8.1.2 with every decoder plus x264/x265/dav1d, gst-plugins-ugly and gst-plugins-bad-extra
     (x265enc) 1.28.6, version-synced with Sailfish OS. They are for Sailfish apps, not Android.
     Android decodes with its own Codec2 (FFmpeg in the guest, Qualcomm's with the test).

- **Owner to check** Settings › cella by eye, and swipe the leftover test notification.
- **Rotation, the Sailfish keyboard, copy & paste** (owner's request 2026-12-12; research in the
  port's notes/research.md item 35). **On the tablet since 2026-12-12 (guest build 12, cella
  1.6.3-8). The checks that need no screen pass; the screen tests are still to do.** Passed:
  cella.keyboard installed and set as the IME, `service check cellakeyboard` finds it,
  `waydroid.display_rotation=0`, and accelerometer_rotation went 0 → 1 with an unset (dynamic) lock.
  To revert the guest: build 11's images are /home/waydroid/cella-images/{system,vendor}.img.11.
  2026-12-12 owner test: **typing works** after one fix; **rotation needs guest build 13**.
  - Keyboard: maliit-server sent every letter back, but the bridge's binder call into Android
    raised OverflowError and maliit dropped it without a log. gbinder-python's append_int32 takes
    an *unsigned* int, and commits carry cursorPos -1. Fixed by masking with 0xFFFFFFFF (Android
    reads it back signed); a failed call is now logged as an error. `CELLA_KEYBOARD_TRACE=1` in
    the session's environment (`systemctl --user set-environment`) logs each call by name and
    text length, never the text. maliit's "An inactive plugin is misbehaving - tried to show a
    window!" appears with Android fields but did not stop typing.
  - Rotation: sensorfw delivers real accelerometer data (checked against its D-Bus `xyz`), but
    the A17 guest ran AOSP's example AIDL sensor HAL (com.android.hardware.sensors in device.mk,
    taken over from the WayDroid-ATV fork). Android's sensorservice prefers AIDL, so it never used
    the host's waydroid-sensord (HIDL android.hardware.sensors@1.0) and saw a fixed face-up
    accelerometer (0, 0, 9.80): every Android sensor was fake. Build 13 restores upstream Waydroid's
    setup: the device manifest declares sensors@1.0, and the stub service
    hardware/waydroid/sensors (from waydroid/android_hardware_waydroid dev/lineage-23.2, Apache-2.0)
    runs only with `waydroid.stub_sensors_hal`, which cella sets when waydroid-sensord is missing.
    SELinux is disabled in the guest, so no policy is needed.
  - Build 13 deployed 2026-12-12 19:43 (build 12 kept as *.img.12): Android gets the real sensors
    ("SensorFW … The Waydroid Project") and **rotation works** (owner). Open bug: lying the tablet
    flat turns Android back to portrait while lipstick stays landscape (Aurora then shows a ~618 px
    column). Cause: waydroid-sensord SensorFW.cpp GetOrientationEvent maps every unknown PoseData
    (FaceUp, FaceDown, Undefined) to 0 (`default: *degree = 0`); same in upstream HEAD, no upstream
    issue. Fixed in sfos/waydroid-sensors: upstream HEAD 88c3536b (2026-10-27) plus
    0001-SensorFW-no-device-orientation-event-when-flat.patch (no event for those, so Android
    keeps its rotation). `sh sfos/waydroid-sensors/build.sh` builds it in the 5.3 builder (zypper
    installs cmake and the devel packages). 0.2.0+git20261027-1.cella replaced Chum's
    0.2.0+git2-1.2.1.bso on the tablet 2026-12-12 21:56; revert with Chum's package via
    `zypper in --oldpackage`. Not yet tested by the owner. Worth sending upstream.
  - Aurora Store narrows to a ~618 px column in landscape only while a keyboard is open (owner).
    Same with Android's own LatinIME (A/B test 2026-12-12), and the IME window is right
    (frame [0,620][2000,1200]); Aurora's window stays 2000x1200. Aurora's own layout reacting to
    the keyboard; Firefox uses the full width. Not a cella bug.
  - WebView pages are blank (e.g. YouTube's first-run policy dialog). The renderer logs
    `memfd_set_prot_region(...): F_GET_SEALS failed: Invalid argument` after `readlink(/proc/self/fd/N)
    failed: Operation not permitted`. A17 libcutils is_memfd_fd() assumes memfd when the sandbox
    refuses readlink, but this guest uses ashmem (use_memfd() is false: no memfd_class SELinux
    capability, vendor API < 202604), so ashmem_set_prot_region ran memfd seal calls on an ashmem
    fd. Fix in system/core (uncommitted): on EPERM, memfd iff fcntl(F_GET_SEALS) succeeds. Guest
    build 14 (incremental, 18GiB/50). Alternative not taken: sys.use_memfd=true (the kernel has
    F_SEAL_FUTURE_WRITE), which would change shared memory for every app.
    Build 14 (27 min; the static libcutils relinks ~1400 targets) deployed 2026-12-12 22:55; the
    tablet keeps builds 12 and 13 as *.img.12 / *.img.13 (build 11's removed). **WebView works**
    (owner: YouTube's policy dialog shows; its "precondition check failed" went away after the
    owner accepted the policy).
  - Rotation, as AAS does it: Android rotates itself, and the window tells lipstick which way the
    content faces.
    - Guest: WayDroidService registers a rotation watcher (IWindowManager.watchRotation) and sets
      `waydroid.display_rotation`.
    - Guest hwcomposer: binds lipstick's `alien_manager` and adds an `alien_surface` to each xdg
      toplevel. The home screen then uses its plain WindowWrapper, which follows the surface's
      content orientation; XdgWindowWrapper would rotate the item instead. Each frame carries
      `wl_surface.set_buffer_transform` as the hint: Sailfish qtwayland reads it as
      contentOrientation and does not rotate the buffer. Mapping: Android 0/1/2/3 →
      NORMAL/270/180/90. The protocol code is generated (protocol/alien-manager.xml, Jolla's
      permissive licence) and #included into wayland-hwc.cpp, so Android.bp is unchanged and the
      build stays incremental. `persist.waydroid.alien_surfaces=false` turns it off.
    - Host: tools/cella.py rotation_settings() maps /lipstick/orientationLock (dynamic, portrait,
      landscape, …) to Android's accelerometer_rotation/user_rotation. user_manager applies it at
      unlock and on dconf's Notify, only when the guest has `waydroid.display_rotation`.
    - To check: the sign of the mapping (status bar on the right edge?), touch after rotation,
      covers of rotated apps.
  - Keyboard, as AAS does it: a keyless Android input method plus a host bridge to maliit-server.
    - sfos/keyboard: `cella.keyboard/.BridgeService` (build.sh, the same tools as OneBack). It finds
      the host's binder service `cellakeyboard` with ServiceManager.checkService (hidden but
      "unsupported", so apps may call it), sends the field's Qt hints, enter key, surrounding text
      and rotation, and applies commit/preedit/key/selection. Its input view is a transparent strip
      as tall as the Sailfish keyboard, so apps make room. Without the host service it switches to
      Android's next keyboard.
    - tools/services/keyboard_manager.py: registers `cellakeyboard`, connects peer-to-peer to
      maliit-server (address from org.maliit.server on the session bus), exports
      com.meego.inputmethod.inputcontext1 and calls uiserver1. Probed 2026-12-12: maliit-server
      accepts the connection and calls the context back.
    - cella installs keyboard.apk as a bundled app and then runs `ime enable` + `ime set` once.
      Revert by hand: `ime set com.android.inputmethod.latin/.LatinIME` in the container.
  - Copy & paste: the guest's ClipboardService already goes through WaydroidClipboard to the
    hwcomposer's wl_data_device; still to test. The keyboard's paste key commits the Sailfish
    clipboard.
  - Uncommitted: cella (1.6.3-8), hardware/waydroid (hwcomposer), frameworks/waydroid
    (WayDroidService). Export them as image patches once tested.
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
  - Filter `fingerprint` out of every logcat grep, tombstone and getprop listing. On 2026-12-13 a
    tombstone header printed the guest's build fingerprint once.
  - Filter `https?:` out of logcat: YouTube logs video IDs, cpn values and stream URLs.
  - Never print IMEI/IMSI/ICCID/phone numbers, Bluetooth names or addresses, or GPS coordinates.
    Mask SSIDs and MACs.
  - Don't read the owner's notifications.
- **The owner's things:**
  - Accepting ToS, EULAs and sign-ins (Aurora, Google, microG permissions) is the owner's job.
  - Don't change their settings except temporarily, and put them back.
  - Don't use their personal APKs from ~/Downloads.
- **Jolla's code:** the Jolla Phone (JP26) is a reference for layouts only. Copy none of Jolla's
  proprietary code (the AAS settings page included).
- **The host's vendor files:** Qualcomm's and Samsung's files (media_codecs_c2.xml, seccomp policies,
  blobs) are used at run time from /vendor_extra or copied on the device. Never put them in a repo.
- **Processes:** kill by PID.
- **Downloads:** each into its own new folder. Run Python on them with `-I`, and never run downloaded
  scripts.
- **Porting:** before an own fix for a porting problem, search hadk-faq, sailfishos.wiki HADK HOT and the
  porters archive, and note what was found.
