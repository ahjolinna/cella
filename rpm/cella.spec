# cella for Sailfish OS (hybris devices). Replaces Chum's waydroid, waydroid-settings and
# waydroid-gbinder-config-hybris: cella keeps Waydroid's container, unit, bus name and paths.
# Build with rpm/build-rpm.sh (needs sfos/oneback/build.sh and sfos/keyboard/build.sh to have
# made the OneBack and keyboard APKs first).
Name:       cella
Version:    1.6.3
Release:    12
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
Requires:   python3-gbinder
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
# The session's user units: the session itself, its start at login, and app launches from Settings.
for unit in cella-session.service cella-boot.service cella-launch@.service; do
    install -D -m 644 sfos/systemd/$unit %{buildroot}%{_prefix}/lib/systemd/user/$unit
done
install -d %{buildroot}%{_prefix}/lib/systemd/user/post-user-session.target.wants
ln -s ../cella-boot.service %{buildroot}%{_prefix}/lib/systemd/user/post-user-session.target.wants/
install -D -m 644 sfos/pulse/xpolicy-cella.conf %{buildroot}%{_sysconfdir}/pulse/xpolicy.conf.d/cella.conf
install -D -m 644 sfos/settings/cella.json %{buildroot}%{_datadir}/jolla-settings/entries/cella.json
install -D -m 644 sfos/settings/pages/cella.qml %{buildroot}%{_datadir}/jolla-settings/pages/cella/cella.qml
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

%preun
if [ $1 -eq 0 ]; then
    systemctl stop waydroid-container.service >/dev/null 2>&1 || :
fi

%postun
systemctl daemon-reload || :
systemctl-user daemon-reload >/dev/null 2>&1 || :

%files
%license LICENSE
%doc README.md
%{_bindir}/cella
%{_bindir}/waydroid
%{_prefix}/lib/waydroid
%{_unitdir}/waydroid-container.service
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
%{_prefix}/lib/systemd/user/post-user-session.target.wants/cella-boot.service
%{_datadir}/jolla-settings/entries/cella.json
%{_datadir}/jolla-settings/pages/cella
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
