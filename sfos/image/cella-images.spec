# cella's Android 17 guest images, as a package for the Sailfish OS image (the port's pattern
# requires it), so Android apps work on first boot. Built by sfos/image/build-rpm.sh from the
# guest build's out/ folder; the build number is the package version.
#
# cella looks for preinstalled images in /etc/waydroid-extra/images first, then here. A newer
# build copied by hand into /etc/waydroid-extra/images (or a link to one on /home) takes over
# without removing this package.
Name:       cella-images
Version:    %{guest_build}
Release:    1
Summary:    Android 17 for cella (guest build %{guest_build})
# The Android Open Source Project, LineageOS and WayDroid-ATV, with microG, F-Droid and Aurora
# Store: mostly Apache-2.0, with GPL and other licences for some components.
License:    Apache-2.0 AND GPL-2.0-only AND GPL-3.0-or-later AND others
BuildArch:  noarch
Source0:    system.img
Source1:    vendor.img
Requires:   cella

# 1.6 GB of filesystem images: nothing to strip or scan, and the payload stays uncompressed
# (the package only goes into the image build's local repo; the image's own packing compresses).
%global __os_install_post %{nil}
%global debug_package %{nil}
%global _build_id_links none
%global _binary_payload w0.ufdio

%description
The system and vendor images of cella's Android 17 guest (LineageOS 24.0 for Waydroid, with
microG, F-Droid and Aurora Store), build %{guest_build}. cella's first start uses them from
/usr/share/waydroid-extra/images.

%prep

%build

%install
install -D -m 644 %{SOURCE0} %{buildroot}%{_datadir}/waydroid-extra/images/system.img
install -D -m 644 %{SOURCE1} %{buildroot}%{_datadir}/waydroid-extra/images/vendor.img

%files
%dir %{_datadir}/waydroid-extra
%dir %{_datadir}/waydroid-extra/images
%{_datadir}/waydroid-extra/images/system.img
%{_datadir}/waydroid-extra/images/vendor.img
