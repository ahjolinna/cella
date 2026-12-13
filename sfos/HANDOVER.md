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
  the values of the last full build**, or the whole analysis runs again: 18GiB/50 since build 13
  (2026-12-12, the sensors change re-ran the analysis; before that 24GiB/100).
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

Cold start, for reference (session 5 on build 11):

- host→init 2 s; 45 APEX loop mounts 3.7 s; init→zygote 9 s; zygote→"Boot is finished" 13 s; unlock
  1.6 s; app ~1 s
- in total ~28–32 s cold; a warm relaunch is 0.3–1.4 s

There's no single hog, which is why the session stays warm.

## 7. Open items and ideas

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
