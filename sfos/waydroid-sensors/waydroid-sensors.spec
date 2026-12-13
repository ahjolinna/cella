# waydroid-sensors for cella: upstream's sensor bridge (sensorfw -> Android's sensors HAL) at a
# pinned commit, with cella's fixes. Replaces Chum's waydroid-sensors (0.2.0+git2) by version.
# Build with sfos/waydroid-sensors/build.sh.
%global commit 88c3536b994417262322f11145c71d5b6191227e

Name:       waydroid-sensors
Version:    0.2.0+git20261027
Release:    2.cella
Summary:    Sensors for Waydroid's Android, from sensorfw
License:    GPL-3.0-only
URL:        https://github.com/waydroid/waydroid-sensors
Source0:    %{name}-%{commit}.tar.gz
Patch1:     0001-SensorFW-no-device-orientation-event-when-flat.patch
Patch2:     0002-SensorFW-report-the-current-device-orientation-when-enabled.patch
BuildRequires: cmake
BuildRequires: gcc-c++
BuildRequires: pkgconfig(gio-2.0)
BuildRequires: pkgconfig(gio-unix-2.0)
BuildRequires: pkgconfig(glib-2.0)
BuildRequires: pkgconfig(libglibutil)
BuildRequires: pkgconfig(libgbinder) >= 1.1.20

%description
waydroid-sensord serves Android's sensors HAL (android.hardware.sensors@1.0) over binder from
the host's sensorfw: accelerometer, gyroscope, magnetometer, light, pressure, device
orientation and more. cella starts it with the container.

%prep
%autosetup -p1 -n %{name}-%{commit}

%build
mkdir -p build
cd build
/usr/bin/cmake .. -DCMAKE_INSTALL_PREFIX=%{_prefix} -DCMAKE_BUILD_TYPE=RelWithDebInfo
%make_build

%install
cd build
%make_install

%files
%license LICENSE
%{_bindir}/waydroid-sensord

%changelog
* Sun Dec 13 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 0.2.0+git20261027-2.cella
- The device orientation is reported as soon as Android enables the sensor: Android's rotation
  waits for a first event, and sensorfw sends one only on change, so an app started in landscape
  came up in portrait until the device was turned (also after Android's screen woke).

* Sat Dec 12 2026 ahjolinna <6993072+ahjolinna@users.noreply.github.com> - 0.2.0+git20261027-1.cella
- Upstream 88c3536b (2026-10-27): event timestamps and units fixed, batch() honoured, every
  sample delivered, pressure in hPa, uncalibrated magnetometer fixed.
- No device orientation event for face up, face down or unknown: a device laid flat kept
  turning Android back to portrait while Sailfish stayed in landscape.
