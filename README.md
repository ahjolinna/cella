# cella

cella runs one Android app. It does not open the Lineage launcher, setup wizard, or browser.

Page: <https://ahjolinna.github.io/cella/>

> [!WARNING]
> **cella was made with AI**: started with Grok (xAI) and continued with Claude (Anthropic), with a
> human testing every change on a real tablet, the Galaxy Tab S6 Lite 2022 on Sailfish OS 5.3. Other devices are untested.
> **Use at your own discretion.** cella is not made by, or affiliated with, the Waydroid
> project or Jolla.

This tree is a soft fork of Waydroid's host tools. The container, binder nodes, and image paths stay Waydroid's, including `/var/lib/waydroid` and the `id.waydro.Container` bus name. The upstream commit is in `UPSTREAM`. The license is GPL-3.0.

## Commands

Run `init` as root. Run `install`, `launch`, `remove` and `stop` as the desktop user, inside a Wayland session.

```
sudo cella init
cella install app.apk
cella launch com.example.app
cella remove com.example.app
cella stop
```

`install` and `remove` start a session the same way when none is running, and the session then idles as after an app closes. Several of them, and an app, can use one session at once: it doesn't stop under any of them. `launch` starts a session when none is running: it starts the user unit `cella-session.service` (`sfos/systemd/`), waits until Android's user is unlocked, opens the app and stays until the app is in front. The session doesn't live in the process the launcher started, so the launcher never mistakes the session for the app. Without a systemd user manager, `launch` hosts the session itself, as before. A second `launch` replaces the app that is already open. When the app's process is gone, or if it has not appeared within 20 seconds, Android keeps running for 2 minutes by default (Android's idle suspend freezes it meanwhile; Settings > cella changes the time). An app opened in that time starts in about a second. Otherwise the session stops.

`init` installs a VANILLA system image. On x86 and x86_64 the vendor image is MAINLINE. On arm and arm64 it is HALIUM_13. `--vendor-type` overrides that.

## What this phase changes

- No `show-full-ui` and no default action that opens the shell.
- `persist.waydroid.multi_windows=true` and `debug.sf.nobootanimation=1` are written into the guest property file at every container start.
- After boot, `pm disable-user` runs for Trebuchet (`com.android.launcher3`), `org.lineageos.setupwizard`, and `org.lineageos.jelly`.
- The app is the only foreground package. Its window hides the status and navigation bars.
- Per-app desktop files call `cella launch`.

`system_server`, SurfaceFlinger, and SystemUI still run. The stock Lineage image is unchanged. That strip is the next phase.

## What stays

LXC, the Waydroid systemd unit, and libgbinder. The unit is still `waydroid-container.service` because D-Bus activation looks it up by that name. Its command is `cella container start`.

Sailfish hybris kernels use `/dev/puddlejumper`, `/dev/vndpuddlejumper`, and `/dev/hwpuddlejumper`. Copy `sfos/gbinder/hybris.conf` to `/etc/gbinder.d/`. An x86 test box with `binder_linux` uses `sfos/gbinder/mainline.conf`.

Install with `sudo make install`. `cella` is the command. `waydroid` is a symlink to it, and it prints the same help.

## Sailfish OS

Tested on a hybris tablet (Galaxy Tab S6 Lite 2022, Sailfish OS 5.3 on an Android 17 vendor). cella detects Sailfish by `/etc/sailfish-release`. For whoever works on cella next, `sfos/HANDOVER.md` covers its state, how to build, deploy and debug it, the traps and the open items.

- One full-screen window per app. On Sailfish the guest gets `persist.waydroid.multi_windows=false` and `persist.waydroid.no_background_subsurface=true`. Lipstick sizes a window's touch area from its buffer and ignores `wp_viewport`, so Waydroid's 1×1 background buffer got no touch. With the app's buffer on the toplevel, touch works, and the app switcher shows the live window as its cover.
- Desktop files get `X-apkd-packageName=waydroid.<package>` (the window's app id, which is how lipstick matches a launcher icon to a window) and `[X-Sailjail] Sandboxing=Disabled`.
- Uninstall from the app grid: the launcher sends every uninstall to Jolla's installation handler, which takes an entry with `X-apkd-packageName` for an Android App Support app and refuses without it. At boot `cella-launcher.service` patches a copy of the launcher's `Launcher.qml` in /run, so that cella's entries start `cella-remove@<package>.service` (`cella remove`, which starts Android if it isn't running) and bind-mounts it over the original. If the launcher's code changed so the patch doesn't fit, it mounts nothing. RPM file triggers unmount it around a transaction that updates the launcher, as rpm can't replace a file that is a mount point.
- Android's adb is switched off when the user unlocks (`adb_enabled=0`), unless `auto_adb` is set. This removes the "USB debugging connected" notification.
- Back: lipstick owns all four screen edges and has no Back gesture. cella installs OneBack (`sfos/oneback/`, a floating Back button) and enables its accessibility service the first time a session starts. Both Android bars stay hidden. OneBack has no icon in the app grid; Settings > cella opens it.

### Settings > cella

`sfos/settings/` adds a page under Settings > Info, like Jolla's Android AppSupport page:

- Android's version, API level and security patch (the container service reads them from the image's `build.prop` at each container start), and whether Android is running, starting, stopping or stopped.
- Start and Stop. Start runs `cella-session.service` through systemd's user manager; Stop calls the session's own `Stop`. "Android settings" and "OneBack settings" start `cella-launch@<package>.service`.
- The user's settings, as dconf keys under `/apps/cella/`, which the session reads when it needs them:
  - `start_at_boot` (off): `cella-boot.service`, enabled for every user, starts the session at login when this is on. Such a session never stops by itself.
  - `keep_running` (120): seconds Android stays after the last app closes; 0 stops it at once, -1 keeps it until stopped.
  - `notifications` (on): Android app notifications in Events. The session passes it to the guest as `persist.waydroid.forward_notifications` at boot (Android reads it once then), and drops what Android still sends after the switch is turned off.
- Aurora Store without install prompts. The container service downloads Aurora's "preload" build from its GitLab release, verifies its APK Signature Scheme v2/v3 signature in Python (`tools/helpers/apk.py`) against the certificate Aurora publishes, and checks the package name. Android doesn't verify APKs on its system partition when it scans them, so this check is what keeps a modified APK out. It puts the APK into the system overlay (`/var/lib/waydroid/overlay/system/priv-app/AuroraStore/`) with a privapp-permissions allowlist for `INSTALL_PACKAGES` and `DELETE_PACKAGES`. At the next unlock it removes an ordinary Aurora copy that sits on the system app as its update (`pm uninstall-system-updates` keeps the data). Turning it off while Android runs installs the same build as an ordinary app first, so Aurora and its data stay. Only root and the device owner (group `sailfish-system`, which Settings has) can change this switch. A change takes effect when Android starts again; the page offers a restart.

### Package

`rpm/cella.spec` packages cella for Sailfish OS as `cella` and `cella-oneback`. `cella` replaces Chum's `waydroid`, `waydroid-settings` and `waydroid-gbinder-config-hybris`, and also provides their names, because device patterns require them. It needs `lxc`, `libgbinder` (Jolla), and `python3-gbinder` and `dnsmasq` (Chum), and it recommends `waydroid-sensors`. Like Chum's package, it links `/var/lib/waydroid` to `/home/waydroid`, because the root filesystem is small. Run `sfos/oneback/build.sh`, then `sh rpm/build-rpm.sh`; the RPMs land in `rpm/out/`.

### Android 17 image

`sfos/image/` builds cella's own system and vendor images: LineageOS 24.0 with WayDroid-ATV's Waydroid port, no GApps, no Mesa. A hybris host's GPU drivers are built for its own Android version. On an Android 17 vendor, the Android 13 images can't load them, so the guest falls back to SwiftShader. With an Android 17 guest, the host's EGL and gralloc load from `/vendor_extra` (vendor type `HALIUM_17`). Run `sync.sh`, then `apply-patches.sh`, then `build.sh` in the `gta4xlve-habuild` container; each script's header has the command. On the Galaxy Tab S6 Lite 2022 the image boots in about 25 seconds, and SurfaceFlinger and apps render on the host's Adreno 618.

Android 14 and later mount their APEXes on loop devices, so cella passes `/dev/loop-control` into the container, and apexd creates the nodes for the loops it takes. WayDroid-ATV's ueventd and apexd open a private sysfs with `fsopen()`, which needs Linux 5.2 or later. cella's patches let both fall back on older kernels; hybris hosts often run 4.14.

Other things an Android 17 guest needs on such a host, all in cella's patches or tools:

- The host's gralloc is a gralloc1 module, served through the passthrough IMapper 2.1. Qualcomm's `gralloc.qcom` on an Android 17 vendor lacks some of its functions, so they are optional (the mapper then behaves as 2.0), and libui accepts mapper 2 and 3 again.
- libcutils opens `/dev/ashmem<boot_id>`, which ueventd would make from a uevent the container doesn't get. cella binds the host's `/dev/ashmem` under that name.
- On Android 14 and later an app draws into a layer named `VRI-<package>/<title>`, without the `TID:` prefix the hwcomposer's single-window mode looks for. The hwcomposer finds the task through its task table instead.
- Waydroid's task HAL talks to Android's `IActivityTaskManager` with hand-written transaction numbers, which must match the image's Android release. With older numbers, focusing a window on Android 17 removed its task.
- WayDroidService kept its package monitor in a local variable. On Android 17 only a weak reference holds a monitor, so it was collected soon after boot. Installs and removals then never reached cella, and a new app got its launcher entry only at the next session. The image patch keeps the monitor in a field.
- Android Settings can't be a launch test: Android 17's `launchApp` brings an existing task of the package to the front, and the home screen (FallbackHome) belongs to Settings.

## Later

Play Services stay out until a VANILLA app launches cleanly. They are an image choice after that, not a new container stack.

Podman is an x86-only backend for after this launch path works. The phone build stays on LXC. Sailfish does not ship podman, and the hybris binder nodes are already wired through this service.

A Harbour app can be the phone's launcher after the command works on device. It would list apps and call `cella launch`. The container still runs as root, outside the Harbour sandbox. That UI is not in this tree.
