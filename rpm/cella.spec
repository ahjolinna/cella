# cella for Sailfish OS (hybris devices). Replaces Chum's waydroid, waydroid-settings and
# waydroid-gbinder-config-hybris: cella keeps Waydroid's container, unit, bus name and paths.
# Build with rpm/build-rpm.sh (needs sfos/oneback/build.sh and sfos/keyboard/build.sh to have
# made the OneBack and keyboard APKs first).
Name:       cella
Version:    1.6.3
Release:    29
Summary:    Android apps in their own windows, on Waydroid's container
License:    GPL-3.0-or-later
BuildArch:  noarch
Source0:    %{name}-%{version}.tar.gz
# Built by sfos/oneback/build.sh from OneBack 1.7 (MIT) with sfos/oneback/tablet-landscape.patch.
Source1:    oneback.apk
Source2:    oneback-LICENSE
# Built by sfos/keyboard/build.sh: cella's own keyless input method for the Sailfish OS keyboard.
Source3:    keyboard.apk
BuildRequires: make
BuildRequires: python3-base
Requires:   lxc
Requires:   dnsmasq
Requires:   iptables
Requires:   python3-base
Requires:   python3-dbus
Requires:   python3-gobject
# Chum's python3-gbinder "1.3.1+git7" is gbinder-python 1.1.2, which crashes the session on
# notification images. Ours is the real 1.3.1, with null strings and empty arrays fixed
# (sfos/HANDOVER.md §5).
Requires:   python3-gbinder >= 1.3.1+git7+cella1
# Settings > cella reads and writes the user's settings with dconf.
Requires:   dconf
Requires(post): systemd
Requires(preun): systemd
Requires(postun): systemd
Recommends: waydroid-sensors
Recommends: %{name}-oneback
# Replaces Chum's packages under their names too: device patterns (e.g. gta4xlveu's) require them.
Provides:   waydroid = %{version}
Obsoletes:  waydroid < %{version}
Provides:   waydroid-settings = %{version}
Obsoletes:  waydroid-settings < %{version}
Provides:   waydroid-gbinder-config = %{version}
Provides:   waydroid-gbinder-config-hybris = %{version}
Obsoletes:  waydroid-gbinder-config-hybris < %{version}

%description
cella runs one Android app per window. It is a soft fork of Waydroid's host tools: no Lineage
launcher, setup wizard or full Android UI. On Sailfish OS each app gets a launcher icon and a
switcher cover, and Android's adb stays off unless auto_adb is set. Settings > cella starts and
stops Android and holds cella's options.

%package oneback
Summary:    Floating Back button for Android apps in cella
License:    MIT
Requires:   %{name}

%description oneback
OneBack by Lorenz Graf: a small floating Back button drawn by an Android accessibility service.
Sailfish OS keeps every screen edge for its own gestures, so Android apps have no Back swipe.
cella installs it into Android at the first session and turns its service on once.

%prep
%setup -q -n %{name}-%{version}

%build

%install
make install DESTDIR=%{buildroot} USE_SYSTEMD=1 USE_DBUS_ACTIVATION=1 USE_NFTABLES=0
# The Makefile links with realpath --relative-to, which the Sailfish builder's realpath lacks.
ln -sfn ../lib/waydroid/waydroid.py %{buildroot}%{_bindir}/cella
# Byte-compile here (the builder's Python is the device's 3.11), so running as root doesn't leave
# unowned __pycache__ files under /usr/lib/waydroid.
python3 -m compileall -q -d %{_prefix}/lib/waydroid %{buildroot}%{_prefix}/lib/waydroid
install -D -m 644 sfos/gbinder/hybris.conf %{buildroot}%{_sysconfdir}/gbinder.d/cella.conf
install -d %{buildroot}%{_sysconfdir}/modules-load.d
printf 'veth\nxt_CHECKSUM\n' > %{buildroot}%{_sysconfdir}/modules-load.d/cella.conf
# Android's data and images are large and the root filesystem is small: like Chum's waydroid,
# /var/lib/waydroid points into /home.
install -d -m 755 %{buildroot}/home/waydroid
install -d %{buildroot}%{_localstatedir}/lib
ln -s /home/waydroid %{buildroot}%{_localstatedir}/lib/waydroid
# The session's user units: the session itself, its start at login, app launches from Settings,
# uninstalls from the launcher, and the setup wizard's choices.
for unit in cella-session.service cella-boot.service cella-launch@.service cella-remove@.service cella-setup.service; do
    install -D -m 644 sfos/systemd/$unit %{buildroot}%{_prefix}/lib/systemd/user/$unit
done
install -d %{buildroot}%{_prefix}/lib/systemd/user/post-user-session.target.wants
ln -s ../cella-boot.service %{buildroot}%{_prefix}/lib/systemd/user/post-user-session.target.wants/
# The launcher's uninstall for cella's apps: a patched Launcher.qml, mounted at boot.
install -D -m 755 sfos/launcher/launcher-patch.py %{buildroot}%{_libexecdir}/cella/launcher-patch
install -D -m 644 sfos/launcher/cella-launcher.service %{buildroot}%{_unitdir}/cella-launcher.service
install -d %{buildroot}%{_unitdir}/multi-user.target.wants
ln -s ../cella-launcher.service %{buildroot}%{_unitdir}/multi-user.target.wants/
install -D -m 644 sfos/pulse/xpolicy-cella.conf %{buildroot}%{_sysconfdir}/pulse/xpolicy.conf.d/cella.conf
install -D -m 644 sfos/settings/cella.json %{buildroot}%{_datadir}/jolla-settings/entries/cella.json
install -D -m 644 sfos/settings/pages/cella.qml %{buildroot}%{_datadir}/jolla-settings/pages/cella/cella.qml
# cella's step in the setup wizard (jolla-startupwizard's one extension page).
install -D -m 644 sfos/wizard/PageAfterFingerPrint.qml %{buildroot}%{_datadir}/jolla-startupwizard/extensions/PageAfterFingerPrint.qml
install -D -m 644 %{SOURCE1} %{buildroot}%{_datadir}/%{name}/apps/oneback.apk
install -D -m 644 %{SOURCE2} %{buildroot}%{_datadir}/licenses/%{name}-oneback/LICENSE
install -D -m 644 %{SOURCE3} %{buildroot}%{_datadir}/%{name}/apps/keyboard.apk

%post
systemctl daemon-reload || :
systemctl-user daemon-reload >/dev/null 2>&1 || :
# No config rewrite here: cella has no upgrade command. The container manager rewrites the LXC
# config and base props itself at the next container start when other tools wrote them.
# An upgrade: the container manager is a running daemon and keeps the old code until it
# restarts, as Debian's waydroid package does. This stops Android, which ends its session.
if [ $1 -ge 2 ]; then
    systemctl try-restart waydroid-container.service >/dev/null 2>&1 || :
fi

%posttrans
# The launcher patch is mounted after the whole transaction, not in %post: a launcher update later
# in the same transaction would find its file mounted over (rpm can't rename onto a mount point).
# The launcher reads the patched copy when it next starts (reboot or home screen restart).
# remount: an upgrade's patch may differ from the mounted one.
%{_libexecdir}/cella/launcher-patch remount >/dev/null 2>&1 || :
systemctl start cella-launcher.service >/dev/null 2>&1 || :

%preun
if [ $1 -eq 0 ]; then
    systemctl stop waydroid-container.service >/dev/null 2>&1 || :
    systemctl stop cella-launcher.service >/dev/null 2>&1 || :
    %{_libexecdir}/cella/launcher-patch umount >/dev/null 2>&1 || :
fi

%postun
systemctl daemon-reload || :
systemctl-user daemon-reload >/dev/null 2>&1 || :

%transfiletriggerun -- /usr/share/lipstick-jolla-home-qt5/launcher/Launcher.qml
# rpm replaces a file by renaming over it, which fails on a mount point: unmount the patched copy
# before a transaction that updates or removes the launcher's file, and mount it again after.
%{_libexecdir}/cella/launcher-patch umount >/dev/null 2>&1 || :

%transfiletriggerin -- /usr/share/lipstick-jolla-home-qt5/launcher/Launcher.qml
%{_libexecdir}/cella/launcher-patch mount >/dev/null 2>&1 || :

%files
%license LICENSE
%doc README.md
%{_bindir}/cella
%{_bindir}/waydroid
%{_prefix}/lib/waydroid
%{_unitdir}/waydroid-container.service
%{_unitdir}/cella-launcher.service
%{_unitdir}/multi-user.target.wants/cella-launcher.service
%dir %{_libexecdir}/cella
%{_libexecdir}/cella/launcher-patch
%config %{_sysconfdir}/pulse/xpolicy.conf.d/cella.conf
%{_datadir}/dbus-1/system.d/id.waydro.Container.conf
%{_datadir}/dbus-1/system-services/id.waydro.Container.service
%{_datadir}/polkit-1/actions/id.waydro.Container.policy
%{_datadir}/applications/Waydroid.desktop
%{_datadir}/applications/waydroid.app.install.desktop
%{_datadir}/desktop-directories/waydroid.directory
%{_datadir}/metainfo/id.waydro.waydroid.metainfo.xml
%{_datadir}/icons/hicolor/512x512/apps/waydroid.png
%{_sysconfdir}/xdg/menus/applications-merged/waydroid.menu
%{_prefix}/lib/systemd/user/cella-session.service
%{_prefix}/lib/systemd/user/cella-boot.service
%{_prefix}/lib/systemd/user/cella-launch@.service
%{_prefix}/lib/systemd/user/cella-remove@.service
%{_prefix}/lib/systemd/user/cella-setup.service
%{_prefix}/lib/systemd/user/post-user-session.target.wants/cella-boot.service
%{_datadir}/jolla-settings/entries/cella.json
%{_datadir}/jolla-settings/pages/cella
%{_datadir}/jolla-startupwizard/extensions/PageAfterFingerPrint.qml
%config(noreplace) %{_sysconfdir}/gbinder.d/cella.conf
%config %{_sysconfdir}/modules-load.d/cella.conf
%dir %{_datadir}/%{name}
%dir %{_datadir}/%{name}/apps
%{_datadir}/%{name}/apps/keyboard.apk
%dir /home/waydroid
%{_localstatedir}/lib/waydroid

%files oneback
%{_datadir}/%{name}/apps/oneback.apk
%{_datadir}/licenses/%{name}-oneback/LICENSE

%changelog
* Mon Dec 14 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-29
- An app's card after another app was opened showed a mostly transparent, dotted picture: the
  hwcomposer reads the card's last frame with the CPU, and Qualcomm's gralloc compressed it (UBWC).
  vendor.gralloc.disable_ubwc=1 on Sailfish OS; the tools version (1.6.3-cella2) makes existing
  installs rewrite their base props at the next start.

* Mon Dec 14 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-28
- Several Android apps at once, each with its card: opening an app from the app grid no longer
  force-stops the one opened before. The session runs while any Android app is in front
  (ContainerManager.AnyAppOpen), not only the one opened last, so closing that one's card leaves
  the others running. The cards themselves need guest build 21 (hwcomposer 0009).
- Android's clock follows Sailfish OS's: the host's time zone and the 12/24-hour setting, when
  Android starts and on every change (ContainerManager.SyncTime; the session watches timed's
  localtime link and dconf). Android was on GMT with a 12-hour clock.

* Mon Dec 14 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-27
- launcher-patch takes its lock only on a booted system: in an image build it left an empty
  /run/cella/launcher-patch.lock in the image (hidden by /run's tmpfs at boot).

* Mon Dec 14 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-26
- The launcher's uninstall did nothing: cella-remove@.service ran `cella app remove`, and cella's
  command line has no `app` group. New verb `cella remove <package>`, which the unit runs now.
- A test checks that every unit's ExecStart uses a verb cella has.
- `cella remove` uninstalls through the container service's new RemoveApp (root's `pm uninstall`
  in the container, device owner only). The guest's IPlatform.removeApp first makes itself the
  app's installer, which Android refuses (SecurityException) for apps another store installed,
  so nothing was removed. cella's own apps (microG, Aurora, F-Droid, OneBack, keyboard) are left
  to Settings > cella.
- `cella install` and `cella remove` start the session's user unit when Android isn't running, as
  `cella launch` does, instead of running the session in their own process. One in the launcher's
  uninstall unit could be killed at its timeout with an app open, and an app opened meanwhile was
  stopped with it. The session counts them as busy (new Busy/Idle) and idles after the last one
  as after an app closes (keep_running), so commands at once and apps opened meanwhile keep it.
- Two commands at once no longer freeze Android under each other: every one calls Unfreeze, and
  only one that found Android frozen freezes it again (RefreezeAfter skips that if another thawed).
- The launcher patch is mounted in %posttrans, after the whole transaction: in %post, a launcher
  update later in the same transaction would have failed on the mount point. launcher-patch runs
  one at a time (lock), `check` handles a missing file, failed cella-remove@ units aren't kept.

* Mon Dec 14 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-25
- Uninstall from the app grid works for cella's apps. The launcher sent it to Jolla's installation
  handler, which refused ("Android App Support not installed"). cella-launcher.service mounts a
  patched copy of the launcher's Launcher.qml at boot that sends cella's entries to
  cella-remove@<package>.service; if the launcher changed so the patch doesn't fit, it mounts
  nothing. File triggers unmount it around rpm transactions that update the launcher.
- `cella app remove` starts Android when it isn't running and stops it again once the app's entry
  is gone. It thaws a frozen session for the removal and freezes it again also when that fails.

* Mon Dec 14 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-24
- `cella install` and `cella launch` wait for a session that another process is still starting,
  and leave that session running: an install could go to an Android that wasn't up yet, then stop
  the other process's session.
- Each `cella install` copies its APK under a name of its own. Two at once removed each other's.
- Settings > cella: turning microG and Aurora Store off at once no longer shares one temporary
  copy. F-Droid's waiting download installs once, even when its download and Android's unlock
  find it at the same moment.
- An update downloaded while Android started or stopped goes in the right place: staged when
  Android runs, into the overlay when it doesn't. The choice was made before the download.
- The PulseAudio bridge ends a connection that Android leaves during the handshake at once. It
  used to wait up to PulseAudio's authentication timeout. A connection accepted while the bridge
  stops ends too.
- A short thaw of a frozen Android (a rotation-lock or covers change, `cella install`, `list`,
  `prop`) freezes it again only if nothing else thawed it meanwhile: an app launched at that
  moment was frozen under the user (container service: Unfreeze returns a number, RefreezeAfter).
- Settings > cella: a component's switch stays busy until its request is under way. The 1 s poll
  could answer with the state from before the request.
- The keyboard bridge's thread doesn't start its loop after the session has stopped.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-23
- The notification bridge drops two of Android's own notices that make no sense on this tablet and
  came at every Android start: "Missing DMA-BUF support" and "Configure wayland_keyboard". Only
  the system's ("android") notices that name them; any guest image (build 18 stops posting them).

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-22
- Offline at the end of the setup wizard, Android starts once right away, so it and its apps are
  in the app grid; only microG, Aurora Store and F-Droid wait for an internet connection.
  (Android itself was already set up offline: `cella setup` asks the container service first.)
- While the wizard's choices wait, Settings > cella says so under "Android is": waiting for an
  internet connection, installing, or trying again every 15 minutes. A notification says it too
  while there's no connection, and goes once everything is installed.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-21
- The setup wizard's microG and Aurora Store install together: their downloads had the same file
  name, and the wizard's setup runs both at once, so Aurora's check read microG's bytes ("the
  APK's content does not match its signature") and its cleanup removed microG's download. Each
  component now downloads to its own files. (Settings installs one at a time, which never hit it.)

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-20
- Android starts on a fresh install. Nothing ran `cella init` there, so every start, the setup
  wizard's choices included, ended with "not initialized". The container service now sets
  Android up from the preinstalled images (the cella-images package, or the owner's copy in
  /etc/waydroid-extra/images) when nothing is set up: at its start, and when a cella command or
  Settings asks. It is offline and leaves an existing setup alone.
- Settings > cella shows Android's version, API level and security patch before Android's first
  start too: the container service reads them from the system image (mounted read-only for a
  moment) when it is newer than what it saved at the last start.
- The setup wizard asks about Android apps right after the network step, connected or skipped,
  instead of before it. "Use Android apps" is on that first page: off, nothing is set up,
  downloaded or started until it is turned on in Settings > cella.
- The wizard's choices are carried out once there is a network, however long that takes:
  microG, Aurora Store and F-Droid are tried again every 15 minutes until they are installed, and
  the request stays until then, so the next login goes on with it. It used to give up after two
  hours and forget the request.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-19
- Requires python3-gbinder 1.3.1+git7+cella1 or newer. Chum's python3-gbinder "1.3.1+git7" is
  built from gbinder-python 1.1.2, whose read_byte_array turns the data pointer into a Python
  object: the session died with SIGSEGV on the first Android notification with an image, a few
  seconds after every start, and took Android with it.
- The session unit sets PYTHONFAULTHANDLER=1, so a crash in native code leaves every thread's
  stack in the journal.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-18
- Android's sound no longer goes missing after some starts. The PulseAudio bridge passed the audio
  HAL's AUTH packet on without credentials of its own: the kernel adds the sender's only while
  the connection waits to be accepted, or once PulseAudio has turned on credential passing for
  it, which it does after accepting. An AUTH sent in between reached PulseAudio as "nobody", it
  refused it ("invalid authentication data"), and ATV's HAL, which connects once, left Android
  without outputs until its next start: every app's AudioTrack failed, and YouTube's player kept
  restarting. The bridge sends the handshake with its credentials, as libpulse does.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-17
- Fewer Android notifications at start, about things that belong to Sailfish OS:
  - "Charging this device via USB": Android read the host's USB gadget state and offered USB modes
    it can't set; persist.charging.notify=0 among the boot properties.
  - LineageOS Trust's "Discover Trust" and its warnings, which judge the guest image: cella sets
    trust_interface_hinted and trust_warnings at unlock, from the next start.
  - The guest's DMA-BUF and keyboard layout notices go in build 18.
- microG's preconfigured location service uses beaconDB, official microG's built-in online
  service: Wi-Fi and cell location work, and microG no longer posts "Configuration required".
  An existing defaults file is brought up to date at the next start, with the same services.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-16
- Android settings opens: Android counted the device as never set up, because cella disables
  LineageOS's setup wizard, which sets device_provisioned and user_setup_complete when it
  finishes, and Settings exits at once on such a device ("Device is not provisioned"). cella sets
  both at unlock; the guest's defaults set them from build 18.
- Settings > cella > Restart Android works: systemd restarts the session (RestartUnit). The page
  used to stop Android and start it once the session had gone from the bus, and that start came
  while systemd still had the old session running, so it did nothing. It also needed the page in
  the foreground throughout.
- microG updates from Settings > cella: Check for updates compares the newest release's builds
  with the system copies, and Download update installs it, checked like the first install. While
  Android runs, the update waits and goes in place at the next start, before the overlay is
  mounted (Android has the APKs open).

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-15
- Settings > cella > Android settings opens Android's settings again. WayDroid's launch fronts
  any task of the app's package, and Settings' FallbackHome, a home task that is never shown,
  is com.android.settings too: the button opened nothing. cella now opens Settings by its
  intent action (the guest itself is fixed from build 18).
- Settings > cella has a microG section with a button for microG's settings, also for a microG
  installed by hand: like WayDroid's other system apps it has no icon in the app grid.
- microG, Aurora Store and F-Droid from their projects' own releases, each checked against its
  project's signing key. microG (Services and Companion) and Aurora Store become privileged system
  apps, with their native libraries unpacked next to them (Android doesn't do that for a system
  app; Aurora Store's system build was missing its library, which the next container start
  unpacks) and allowlists of the permissions they request. A copy installed by hand becomes the system app, with its data; one signed with
  another key is refused, because Android would remove it. F-Droid installs as an ordinary app.
  Downloads wait for the network. Turning a system app off needs Android running, so the app
  stays as an ordinary one with its data.
- microG's online services can be preconfigured: device registration, cloud messaging, device
  attestation, network location and Play Store services, written into microG's own defaults file
  (/system/etc/microg.xml through the overlay). microG gets a power-save exemption for push
  messages.
- A cella step in Sailfish OS's setup wizard, with Advanced options for cella, microG (and its
  online services), Aurora Store and F-Droid; cella-setup.service carries the choices out after
  the wizard and starts Android once, so the apps show up in the app grid.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-14
- Android plays video again: it had no video decoder at all. The host's media_codecs.xml, which
  the container sees in /vendor_extra and WayDroid's codec list reads before the guest's, hid
  the guest's list and with it the ffmpeg decoders (AOSP's software video decoders are left out
  unless gralloc is minigbm). The session now points Android at the guest's own ffmpeg list
  (ro.media.xml_variant.codecs=_ffmpeg_c2) when the guest has it and a host list is in the way.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-13
- Settings > cella: Android app covers, picture (the default) or live. With picture covers an
  Android app that is not on screen, a cover in the app switcher or hidden, pauses as on a
  phone with its screen off, and its cover keeps its last picture. Live covers keep the apps
  running, as before. The guest's hwcomposer follows it (waydroid.live_covers), from guest
  build 16; the session sets it at Android's boot and whenever it changes.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-12
- Android's low-memory killer works from memory pressure (PSI), with the thresholds Jolla's
  Android support uses, instead of WayDroid's free-memory levels: with zram those let background
  apps stay until a game had pushed everything into swap, and the game stuttered and stalled.

* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-11
- Android's audio targets 42 ms of latency instead of WayDroid-ATV's 21 ms
  (ro.boot.audio.nominal_latency_ms): with a memory-hungry game, the bridge or PulseAudio waiting on
  swap for a moment made the sound stutter. 42 ms keeps Android's writes at 2048 frames; the HAL
  rounds anything above to 4096 (85 ms).

* Sat Dec 12 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-10
- Android's sound goes through a bridge in the session, which runs as the user, as Jolla's
  Android support does; it replaces 1.6.3-9's extra PulseAudio socket, which relied on the host
  having a group with Android's audio group number. The bridge takes connections only from
  Android's audio services (their group as the kernel reports it) and passes them to PulseAudio as
  its own client, with shared memory off and its own process properties.
- A Sailfish audio policy rule (/etc/pulse/xpolicy.conf.d/cella.conf) puts Android's stream in the
  player group, like other media players. PulseAudio reads it when it starts.

* Sat Dec 12 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-9
- Android has sound. Sailfish OS's PulseAudio refused Android's audio services, which run as
  another user without its cookie, so Android had no audio output and YouTube's player didn't
  start. The session opens a PulseAudio socket of its own that admits only group audio, which
  Android's audio services run with and its apps don't, and mounts it into the container.
- An upgrade restarts the container manager (and so Android), which otherwise ran the old code
  until the next boot.

* Sat Dec 12 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-8
- Android's text fields use the Sailfish OS keyboard. cella.keyboard, a keyless Android input
  method, reports the focused field to the session, which opens the keyboard through
  maliit-server and passes its text and keys back. The keyboard's paste key pastes the Sailfish
  clipboard. Without a session Android falls back to its own keyboard.
- Android turns with the device: Sailfish's orientation lock (Settings > Display) sets Android's
  auto-rotate or its fixed rotation, at unlock and when the lock changes. Only with a guest image
  that reports its rotation to lipstick (waydroid.display_rotation).

* Sat Dec 12 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-7
- A session that ended without stopping Android (killed or crashed) left the container running,
  usually frozen, and every later start was refused with "Already tracking a session": Settings'
  Start did nothing. The container service now stops Android as soon as the session's process
  leaves the bus, and a start cleans up after a session whose process is gone.
- Stopping thaws a frozen container first, and signals the old session only while its pid still
  belongs to that session (pid and start time).
- The session exits with an error when the container refuses it, and Settings > cella says when
  Android did not start.

* Wed Dec 09 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-6
- Settings > cella (under Info): Android's version, API level and security patch, Start/Stop,
  Android's own settings, start at login, how long Android stays after the last app (2 minutes
  by default), Android app notifications on or off, and the Aurora Store switch.
- Aurora Store switch: downloads Aurora's "preload" build from its GitLab release, verifies its
  v2/v3 signature against Aurora's published certificate (Android doesn't verify APKs on its
  system partition) and makes it a privileged system app, so it installs and updates apps
  without asking. Off keeps Aurora as an ordinary app when Android runs.
- The session is now the static user unit cella-session.service; cella launch starts it and
  waits for Android. cella-launch@<package>.service opens an app (Settings uses it).
- OneBack opens from Settings > cella and is hidden from the app grid.
- Android app notifications reach Events: the guest forwards them only when
  persist.waydroid.forward_notifications is set at its boot, which cella never did. The
  notifications setting (on by default) now sets it.
- A launch into a session that is still booting waited for its unlock only once the session's
  object was on the bus; before that, IsReady's UnknownMethod was taken for an old session and
  the app was opened too early.
* Wed Dec 09 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-5
- Pass /dev/loop-control into the container: Android 14 and later images mount their APEXes
  on loop devices.
- Pass the host's ro.bpf.kver_override to the guest: on a 4.14 kernel with eBPF backports,
  Android 15 and later need it for netbpfload.
- Bind /dev/ashmem as /dev/ashmem<boot_id> too, the name libcutils opens: an Android 17 image
  can't make it itself on a kernel before 5.2.
- Don't end the session while the container is frozen: the app watchdog counted the app as
  gone because it could not look inside.
- Answer enableNFC and enableBluetooth with 0 instead of failing on the callbacks' None.
- Stop a session from inside its own process without calling its own bus name (25 s NoReply),
  and after `cella install` wait for the app's launcher entry before stopping.
- Hide Android 17's Lineage apps (AudioFX, Glimpse, Twelve) from the launcher, as their Android 13
  counterparts are.
- Run the session in the user unit cella-session instead of the first app's launch process, and
  keep Android for 2 minutes after the last app closes: opening an app again takes about a second
  instead of a 30 s boot, and a tap on an icon is never taken for the running session.
- Launches into a session that is still booting wait until Android's user is unlocked.
* Tue Dec 08 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-4
- Fix the home screen check for Android's real dumpsys format ("}" after the component).
* Tue Dec 08 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-3
- End the session when Android's home screen is in front: Back on the app's first screen left
  the app's process cached behind FallbackHome, whose spinner kept the CPU busy.
* Tue Dec 08 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-2
- Drop the post-install "cella upgrade -o": cella has no upgrade command. The container
  config is rewritten at the next container start instead.
* Tue Dec 08 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 1.6.3-1
- First Sailfish OS package: replaces Chum's waydroid 1.4.3 packages.
