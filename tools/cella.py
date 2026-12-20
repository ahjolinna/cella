# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Host policy for cella.

The Lineage shell is still in the stock image. These rules keep it from
being the thing the session shows. SystemUI stays installed; removing that
package is the image work in a later phase.
"""
import glob
import os
import re
import stat
import struct
import zipfile

# Trebuchet, the Lineage setup wizard, and Jelly. Names that are absent on a
# given image are ignored by pm.
SHELL_PACKAGES = (
    "com.android.launcher3",
    "org.lineageos.setupwizard",
    "org.lineageos.jelly",
)

# LineageOS's setup wizard (one of SHELL_PACKAGES) sets these when it finishes. Without them Android
# counts the device as not set up: Settings exits at once ("Device is not provisioned"). The
# guest's defaults set them from build 18; cella sets them on existing data at unlock.
PROVISIONED_SETTINGS = (
    ("global", "device_provisioned", "1"),
    ("secure", "user_setup_complete", "1"),
)

# LineageOS Trust judges the guest image: its onboarding notice and warnings (SELinux, build keys,
# security patch) say nothing about the device. Lineage's own settings provider, set at unlock;
# they apply from the next start (Trust posts at boot).
LINEAGE_SETTINGS = (
    ("system", "trust_interface_hinted", "1"),
    ("secure", "trust_warnings", "0"),
)


def content_value(output):
    """The value from `content query --projection value`, or None ("No result found.")."""
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("Row:") and "value=" in line:
            return line.split("value=", 1)[1].strip()
    return None

# Read by the guest at boot, before any activity starts.
BOOT_PROPS = (
    "persist.waydroid.multi_windows=true",
    "debug.sf.nobootanimation=1",
    # Target latency of WayDroid-ATV's audio HAL (default 21 ms). PulseAudio keeps about this much
    # of Android's sound buffered: the slack when the session's bridge or PulseAudio waits on swap
    # for a moment, as with a memory-hungry game (21 ms stuttered). Android's write period is it
    # rounded up to a power of two frames: 42 ms is 2048 frames at 48 kHz, 43 would be 4096 (85 ms
    # more delay for the same slack). Jolla's Android support buffers its default output 40 ms.
    "ro.boot.audio.nominal_latency_ms=42",
    # Android's low-memory killer as Jolla's Android support sets it (seen on a Jolla Phone):
    # pressure stall information instead of WayDroid's minfree levels. Those judge the host's free
    # memory, which zram keeps looking fine, so background apps stayed until a game had pushed
    # everything into swap. waydroid.prop is read last, so these replace system.prop's.
    "ro.lmk.use_minfree_levels=false",
    "ro.lmk.critical_upgrade=true",
    "ro.lmk.upgrade_pressure=40",
    "ro.lmk.downgrade_pressure=60",
    "ro.lmk.kill_heaviest_task=false",
    # The USB port is the host's: Android reads the host's USB gadget state, and posted "Charging
    # this device via USB" at every start and offered USB modes it can't set (UsbDeviceManager).
    "persist.charging.notify=0",
)

SAILFISH_RELEASE = "/etc/sailfish-release"

# Sailfish OS. Lipstick takes a window's size, and so the area that receives
# touch, from the buffer attached to it and ignores wp_viewport. Waydroid's
# composer gives each toplevel a 1x1 background buffer scaled up by a viewport
# and draws the app in a subsurface: the app shows, but no touch reaches it.
# no_background_subsurface puts the app's buffer on the toplevel itself.
# Multi-window mode keeps Android's freeform task size, a small window in the
# middle of the screen, so the foreground app gets the single full-screen window.
SAILFISH_PROPS = {
    "persist.waydroid.multi_windows": "false",
    "persist.waydroid.no_background_subsurface": "true",
    # Uncompressed graphics buffers (Qualcomm's gralloc; other grallocs don't read it). In
    # single-window mode the hwcomposer freezes an app's card by reading SurfaceFlinger's last
    # frame with the CPU (hardware/waydroid 0009), and a UBWC-compressed buffer read that way is
    # noise: the card showed a mostly transparent picture with dotted rows. Formats that are UBWC
    # by name (hardware video) stay compressed.
    "vendor.gralloc.disable_ubwc": "1",
}


def is_sailfish(release_file=SAILFISH_RELEASE):
    return os.path.exists(release_file)


def multi_windows(release_file=SAILFISH_RELEASE):
    return not is_sailfish(release_file)


def boot_props(sailfish=None):
    """BOOT_PROPS, with SAILFISH_PROPS in place of the defaults on Sailfish OS."""
    if sailfish is None:
        sailfish = is_sailfish()
    if not sailfish:
        return BOOT_PROPS
    keep = tuple(p for p in BOOT_PROPS if p.split("=", 1)[0] not in SAILFISH_PROPS)
    return keep + tuple(key + "=" + value for key, value in SAILFISH_PROPS.items())


# Namespaces of IPlatform.settingsPutString (lineageos.waydroid.Platform).
SETTINGS_SECURE = 0
SETTINGS_SYSTEM = 1
SETTINGS_GLOBAL = 2

# Sailfish OS's orientation lock (Settings > Display), read by lipstick.
ORIENTATION_LOCK_KEY = "/lipstick/orientationLock"
# A lock as Android's user_rotation. Android's ROTATION_90 is the device turned
# counter-clockwise, which lipstick calls Landscape (RightUp).
LOCKED_ROTATIONS = {
    "portrait": "0",
    "landscape": "1",
    "portrait-inverted": "2",
    "landscape-inverted": "3",
}
# Set by the guest's WayDroidService once it follows the rotation; the
# hwcomposer then reports it to lipstick. An image without it leaves lipstick's
# status bar upright under a turned app, so cella leaves rotation alone there.
ROTATION_PROP = "waydroid.display_rotation"


def rotation_settings(lock):
    """Android's rotation settings for Sailfish's orientation lock, as (namespace, key, value).

    "dynamic" (the default) or anything unknown lets Android turn with the sensor,
    as lipstick does. Apps that ask for an orientation get it either way.
    """
    rotation = LOCKED_ROTATIONS.get(lock)
    if rotation is None:
        return [(SETTINGS_SYSTEM, "accelerometer_rotation", "1")]
    return [(SETTINGS_SYSTEM, "accelerometer_rotation", "0"),
            (SETTINGS_SYSTEM, "user_rotation", rotation)]


def orientation_lock(read=None):
    """Sailfish's orientation lock: "dynamic", "portrait", "landscape", ..."""
    if read is None:
        read = _dconf_read
    value = parse_gvariant(read(ORIENTATION_LOCK_KEY))
    return value if isinstance(value, str) and value else "dynamic"


# Android's clock as Sailfish OS's (container_manager.SyncTime): the host's time zone, and the
# user's 12- or 24-hour format. Android starts on GMT, with automatic time zone on and nothing to
# detect a zone from, and with a 12-hour clock for its en-US locale. timed keeps the zone as the
# localtime link in TIMED_DIR (/etc/localtime points at it) and replaces the link on a change.
HOUR_FORMAT_KEY = "/sailfish/i18n/lc_timeformat24h"
TIMED_DIR = "/var/lib/timed"
LOCALTIME = "/etc/localtime"
ZONEINFO_DIR = "/usr/share/zoneinfo/"
_ZONE = re.compile(r"[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+)*")


def hour_format(read=None):
    """Sailfish OS's clock format, "24" or "12", or "" when none is set."""
    if read is None:
        read = _dconf_read
    value = parse_gvariant(read(HOUR_FORMAT_KEY))
    return value if value in ("12", "24") else ""


def time_zone(target):
    """The zone (e.g. "Europe/Helsinki") of the resolved localtime path, or "" when it is not a
    zoneinfo file."""
    if not target.startswith(ZONEINFO_DIR):
        return ""
    name = target[len(ZONEINFO_DIR):]
    for variant in ("posix/", "right/"):
        if name.startswith(variant):
            name = name[len(variant):]
    return name if _ZONE.fullmatch(name) else ""


def time_script(zone, hour_format):
    """Commands for Android's root shell that set its clock like Sailfish OS's, or "" for none.

    Automatic time zone goes off, so nothing in Android changes the zone it is given. The zone is
    set through AlarmManager (cmd alarm), which tells running apps; the format through the setting
    and the broadcast Android's own Settings sends, which the status bar clock and apps follow.
    """
    commands = []
    if _ZONE.fullmatch(zone or ""):
        commands += ["settings put global auto_time_zone 0", "cmd alarm set-timezone " + zone]
    if hour_format in ("12", "24"):
        commands += ["settings put system time_12_24 " + hour_format,
                     "am broadcast -a android.intent.action.TIME_SET --ei "
                     "android.intent.extra.TIME_PREF_24_HOUR_FORMAT %d >/dev/null"
                     % (1 if hour_format == "24" else 0)]
    return "; ".join(commands)


# The Sailfish OS keyboard for Android (tools/services/keyboard_manager.py, sfos/keyboard).
# Qt::InputMethodHint bits the keyboard app sends (Maliit passes Qt's hints on).
IMH_HIDDEN_TEXT = 0x1
IMH_SENSITIVE_DATA = 0x2
IMH_NO_AUTO_UPPERCASE = 0x4
IMH_NO_PREDICTIVE_TEXT = 0x40
IMH_MULTI_LINE = 0x400
IMH_DIGITS_ONLY = 0x10000
IMH_FORMATTED_NUMBERS_ONLY = 0x20000
IMH_DIALABLE_CHARACTERS_ONLY = 0x100000
IMH_EMAIL_CHARACTERS_ONLY = 0x200000
IMH_URL_CHARACTERS_ONLY = 0x400000
IMH_EXCLUSIVE_INPUT_MASK = 0xffff0000
# Maliit::TextContentType
CONTENT_FREE_TEXT, CONTENT_NUMBER, CONTENT_PHONE_NUMBER, CONTENT_EMAIL, CONTENT_URL = range(5)


def keyboard_content_type(hints):
    """Maliit's content type for Qt input method hints (what Qt's Maliit input context sends)."""
    exclusive = hints & IMH_EXCLUSIVE_INPUT_MASK
    if exclusive in (IMH_DIGITS_ONLY, IMH_FORMATTED_NUMBERS_ONLY):
        return CONTENT_NUMBER
    return {IMH_DIALABLE_CHARACTERS_ONLY: CONTENT_PHONE_NUMBER,
            IMH_EMAIL_CHARACTERS_ONLY: CONTENT_EMAIL,
            IMH_URL_CHARACTERS_ONLY: CONTENT_URL}.get(exclusive, CONTENT_FREE_TEXT)


def keyboard_widget_info(hints, enter_key_type, text, cursor, anchor):
    """maliit-server's updateWidgetInformation state for a focused Android text field."""
    return {
        "focusState": True,
        "surroundingText": text,
        "cursorPosition": cursor,
        "anchorPosition": anchor,
        "hasSelection": cursor != anchor,
        "contentType": keyboard_content_type(hints),
        "autocapitalizationEnabled": not hints & IMH_NO_AUTO_UPPERCASE,
        "hiddenText": bool(hints & IMH_HIDDEN_TEXT),
        "predictionEnabled": not hints & IMH_NO_PREDICTIVE_TEXT,
        "maliit-inputmethod-hints": hints,
        "enterKeyType": enter_key_type,
        "toolbarId": 0,
    }


def keyboard_angle(rotation):
    """Maliit's app orientation for Android's display rotation.

    Maliit wants the angle from the screen's primary orientation (QScreen::angleBetween), and
    ROTATION_90 is Qt's Landscape (see LOCKED_ROTATIONS): 90 degrees per step.
    """
    return (int(rotation) % 4) * 90


def dconf_change_covers(key, prefix, paths):
    """Whether dconf's Notify(prefix, paths) changed key: the key itself or a directory above it."""
    for path in paths or [""]:
        changed = prefix + path
        if changed == key or (changed.endswith("/") and key.startswith(changed)):
            return True
    return False


def unlock_settings(auto_adb):
    """Android settings to write once the user is unlocked, as (namespace, key, value).

    adb stays off unless auto_adb is set. While it is on, Android shows a
    "USB debugging connected" notification over the app.
    """
    return [(SETTINGS_GLOBAL, "adb_enabled", "1" if auto_adb else "0")]


# APKs cella installs when the user is unlocked and the package is missing.
# Android's audio services (audioserver, the audio HAL) run with this primary group, AID_AUDIO.
# Apps never do: each runs with a group of its own.
ANDROID_AUDIO_GID = 1005
# What the PulseAudio bridge calls its client (application.process.binary): Sailfish's audio
# policy places it by that (sfos/pulse/xpolicy-cella.conf).
PULSE_BRIDGE_BINARY = "cella"


def pulse_bridge_socket(xdg_runtime_dir):
    """The bridge's socket, which the container mounts as Android's PulseAudio socket."""
    return os.path.join(xdg_runtime_dir, "cella", "pulse")


def pulse_host_socket(session):
    """The host socket to mount for Android: the bridge's when the session opened it, else
    PulseAudio's own (which refuses Android's audio services on Sailfish OS)."""
    if session.get("pulse_bridge") == "true":
        return pulse_bridge_socket(session["xdg_runtime_dir"])
    return os.path.join(session["pulse_runtime_path"], "native")


def pulse_bridge_identity(pid, user):
    """The process properties the bridge gives Android's PulseAudio client: its own."""
    return {"application.process.id": str(pid),
            "application.process.user": user,
            "application.process.binary": PULSE_BRIDGE_BINARY}


# PulseAudio's native protocol (pulsecore/pstream.c, tagstruct.c, native-common.h; pulse/internal.h).
# A packet is a descriptor (length, channel, offset high and low, flags: big-endian) and a payload;
# control packets, on channel 0xffffffff, carry a tagstruct: typed values, each after a tag byte.
PA_DESCRIPTOR = struct.Struct(">5I")
PA_CONTROL_CHANNEL = 0xFFFFFFFF
PA_FRAME_SIZE_MAX = 16 * 1024 * 1024
PA_COMMAND_AUTH = 8
PA_COMMAND_SET_CLIENT_NAME = 9
PA_PROTOCOL_VERSION_MASK = 0x0000FFFF
PA_PROTOCOL_FLAG_SHM = 0x80000000
PA_PROTOCOL_FLAG_MEMFD = 0x40000000
PA_NATIVE_COOKIE_LENGTH = 256


def pulse_next_packet(buf):
    """(packet, rest) when buf starts with a whole packet, else (None, buf)."""
    if len(buf) < PA_DESCRIPTOR.size:
        return None, buf
    length = PA_DESCRIPTOR.unpack_from(buf)[0]
    if length > PA_FRAME_SIZE_MAX:
        raise ValueError("PulseAudio packet of %d bytes" % length)
    end = PA_DESCRIPTOR.size + length
    if len(buf) < end:
        return None, buf
    return bytes(buf[:end]), buf[end:]


class _PulseTags:
    """Reads a tagstruct. Anything malformed raises ValueError."""

    def __init__(self, data):
        self.data = data
        self.pos = 0

    def _tag(self, tag):
        if self.data[self.pos:self.pos + 1] != tag:
            raise ValueError("PulseAudio tag %r expected at %d" % (tag, self.pos))
        self.pos += 1

    def _u32(self):
        if self.pos + 4 > len(self.data):
            raise ValueError("PulseAudio tagstruct ends early")
        value = struct.unpack_from(">I", self.data, self.pos)[0]
        self.pos += 4
        return value

    def u32(self):
        self._tag(b"L")
        return self._u32()

    def string(self):
        if self.data[self.pos:self.pos + 1] == b"N":
            self.pos += 1
            return None
        self._tag(b"t")
        end = self.data.index(b"\0", self.pos)
        value = self.data[self.pos:end].decode("utf-8")
        self.pos = end + 1
        return value

    def arbitrary(self, length=None):
        self._tag(b"x")
        size = self._u32()
        if (length is not None and size != length) or self.pos + size > len(self.data):
            raise ValueError("PulseAudio data of %d bytes" % size)
        value = self.data[self.pos:self.pos + size]
        self.pos += size
        return value

    def proplist(self):
        self._tag(b"P")
        props = []
        while True:
            key = self.string()
            if key is None:
                return props
            size = self.u32()
            props.append((key, self.arbitrary(size)))

    def end(self):
        if self.pos != len(self.data):
            raise ValueError("PulseAudio tagstruct has %d bytes left" % (len(self.data) - self.pos))


def _pulse_u32(value):
    return b"L" + struct.pack(">I", value)


def _pulse_string(value):
    return b"t" + value.encode("utf-8") + b"\0"


def _pulse_arbitrary(data):
    return b"x" + struct.pack(">I", len(data)) + data


def _pulse_proplist(props):
    return (b"P" + b"".join(_pulse_string(key) + _pulse_u32(len(value)) + _pulse_arbitrary(value)
                            for key, value in props) + b"N")


class PulseHandshake:
    """The client's opening packets, as the bridge passes them on to PulseAudio.

    AUTH loses the shared-memory and memfd flags: PulseAudio offers shared memory to clients of
    its own user, which the bridge now is, and Android's side of it can't be shared across the
    container. SET_CLIENT_NAME's process properties become the bridge's: Sailfish's audio policy
    ties rules and resources to the client's process, and Android's pid means nothing on the host
    (or another process there). Anything else first, or a protocol too old for properties, is
    refused (ValueError)."""

    def __init__(self, identity):
        self.identity = identity
        self.step = 0

    @property
    def done(self):
        return self.step == 2

    def rewrite(self, packet):
        _, channel, offset_hi, offset_lo, flags = PA_DESCRIPTOR.unpack_from(packet)
        if (channel, offset_hi, offset_lo, flags) != (PA_CONTROL_CHANNEL, 0, 0, 0):
            raise ValueError("PulseAudio handshake: not a control packet")
        tags = _PulseTags(packet[PA_DESCRIPTOR.size:])
        command, tag = tags.u32(), tags.u32()
        if self.step == 0:
            if command != PA_COMMAND_AUTH:
                raise ValueError("PulseAudio handshake: command %d before AUTH" % command)
            version = tags.u32()
            cookie = tags.arbitrary(PA_NATIVE_COOKIE_LENGTH)
            tags.end()
            if (version & PA_PROTOCOL_VERSION_MASK) < 13:
                raise ValueError("PulseAudio protocol %d" % (version & PA_PROTOCOL_VERSION_MASK))
            version &= ~(PA_PROTOCOL_FLAG_SHM | PA_PROTOCOL_FLAG_MEMFD) & 0xFFFFFFFF
            body = _pulse_u32(command) + _pulse_u32(tag) + _pulse_u32(version) + _pulse_arbitrary(cookie)
        else:
            if command != PA_COMMAND_SET_CLIENT_NAME:
                raise ValueError("PulseAudio handshake: command %d before SET_CLIENT_NAME" % command)
            props = tags.proplist()
            tags.end()
            props = [(key, value) for key, value in props if key not in self.identity]
            props += [(key, value.encode("utf-8") + b"\0") for key, value in self.identity.items()]
            body = _pulse_u32(command) + _pulse_u32(tag) + _pulse_proplist(props)
        self.step += 1
        return PA_DESCRIPTOR.pack(len(body), PA_CONTROL_CHANNEL, 0, 0, 0) + body


BUNDLED_APPS_DIR = "/usr/share/cella/apps"
BUNDLED_APPS = {
    # The app's window hides the navigation bar, and Sailfish OS keeps every
    # screen edge for its own gestures. OneBack's floating button is Back
    # (sfos/oneback).
    "dev.local.oneback": "oneback.apk",
    # Android's text fields get the Sailfish OS keyboard (sfos/keyboard).
    "cella.keyboard": "keyboard.apk",
}
# Accessibility services to turn on when cella installs their package. Only
# then: a service the user switched off later stays off.
BUNDLED_SERVICES = {
    "dev.local.oneback": "dev.local.oneback/dev.local.oneback.BackService",
}
# Input methods to switch to when cella installs their package. Only then: one the user
# changed later stays changed, and Android's own keyboard stays enabled as the fallback.
BUNDLED_IMES = {
    "cella.keyboard": "cella.keyboard/.BridgeService",
}


def with_service(enabled, service):
    """enabled_accessibility_services with service added once."""
    services = [s for s in (enabled or "").split(":") if s and s != "null"]
    if service not in services:
        services.append(service)
    return ":".join(services)


def desktop_entry_keys(package, sailfish=None):
    """Extra desktop-file keys for an app, as (group, key, value).

    Sailfish OS: lipstick finds an Android app's window, to raise it from the
    launcher, by X-apkd-packageName. It compares that with the window's app id,
    which Waydroid's composer sets to "waydroid.<package>". The container runs
    outside Sailjail, so the launcher entry does too.
    """
    if sailfish is None:
        sailfish = is_sailfish()
    if not sailfish:
        return []
    return [
        ("Desktop Entry", "X-apkd-packageName", "waydroid." + package),
        ("X-Sailjail", "Sandboxing", "Disabled"),
    ]

# Package of Waydroid's own AIDL interfaces (IPlatform, IUserMonitor, ...) in the guest framework.
# Waydroid's images up to lineage-20 use lineageos.waydroid. WayDroid-ATV's newer ports (cella's
# Android 17 image) moved them to id.waydro.waydroid, which changes every interface descriptor, and
# binder drops a transaction whose descriptor doesn't match.
AIDL_PREFIX_LINEAGE = "lineageos.waydroid"
AIDL_PREFIX_WAYDRO = "id.waydro.waydroid"
_WAYDRO_CLASS = b"Lid/waydro/waydroid/IPlatform;"


def _framework_files(rootfs):
    # The interfaces are in framework.jar (and services.jar uses them). Read only these: the
    # check runs at every container start.
    fw = os.path.join(rootfs, "system", "framework")
    files = []
    for name in ("framework*.jar", "services.jar"):
        files += sorted(glob.glob(os.path.join(fw, name)))
    for name in ("framework*.vdex", "services.vdex"):
        files += sorted(glob.glob(os.path.join(fw, "oat", "*", name)))
    return files


def aidl_prefix(rootfs):
    """The guest's AIDL package, read from its framework dex (system/framework jars or vdex)."""
    for path in _framework_files(rootfs):
        try:
            if path.endswith(".jar"):
                with zipfile.ZipFile(path) as jar:
                    for name in jar.namelist():
                        if name.endswith(".dex") and _WAYDRO_CLASS in jar.read(name):
                            return AIDL_PREFIX_WAYDRO
            else:
                with open(path, "rb") as f:
                    if _WAYDRO_CLASS in f.read():
                        return AIDL_PREFIX_WAYDRO
        except (OSError, zipfile.BadZipFile):
            continue
    return AIDL_PREFIX_LINEAGE


def tools_config_stale(lxc_config, post_stop_script, base_prop, version):
    """True when other tools wrote the container's config: a different install (the LXC post-stop
    hook's path) or version (waydroid.tools_version in waydroid_base.prop). cella has no upgrade
    command, so a package update or a switch from Chum's waydroid relies on this check."""
    try:
        with open(lxc_config) as f:
            config = f.read().splitlines()
    except OSError:
        return False  # not initialized: init writes it
    if "lxc.hook.post-stop = " + post_stop_script not in config:
        return True
    try:
        with open(base_prop) as f:
            props = f.read().splitlines()
    except OSError:
        return True
    return "waydroid.tools_version=" + version not in props


def framework_key(rootfs):
    """Size and mtime of the guest's framework.jar, to notice a new system image."""
    try:
        st = os.stat(os.path.join(rootfs, "system", "framework", "framework.jar"))
    except OSError:
        return ""
    return "%d:%d" % (st.st_size, int(st.st_mtime))


def aidl_interface(args, name):
    """Descriptor of one of Waydroid's interfaces, e.g. aidl_interface(args, "IPlatform")."""
    prefix = getattr(args, "AIDL_PREFIX", None) or AIDL_PREFIX_LINEAGE
    return prefix + "." + name


# Android's home screen. cella disables the Lineage launcher, so the HOME activity is Settings'
# placeholder, FallbackHome: Back on the app's first screen brings it to the front. It shows a
# spinning "starting" bar, and a guest without the host GPU redraws that on the CPU every frame.
# The app's process stays cached behind it, so a process check alone kept such sessions running.
HOME_ACTIVITIES = ("com.android.settings/.FallbackHome",)
HOME_PACKAGES = ("com.android.launcher3",)

# Run in the container: prints the top resumed activity, whichever app it is (about 13 ms of
# system_server CPU). The session runs while any app is in front: several can be open, each with
# its card, and closing the one opened last leaves the others.
ANY_APP_FRONT_SCRIPT = 'dumpsys activity activities 2>/dev/null | grep -m1 topResumedActivity; exit 0'
# The same with the package as $1, for the launcher waiting for its app: fails when the app's
# process is gone.
APP_FRONT_SCRIPT = 'pidof "$1" >/dev/null || exit 1; ' + ANY_APP_FRONT_SCRIPT

# Android 13 prints e.g. "topResumedActivity=ActivityRecord{27710b0 u0 com.android.settings/.FallbackHome} t5}".
_TOP_RESUMED = re.compile(r"topResumedActivity=ActivityRecord\{\S+ u\d+ ([^\s/}]+)/([^\s}]+)")


def home_in_front(dump):
    """True when the top resumed activity in APP_FRONT_SCRIPT's output is Android's home."""
    match = _TOP_RESUMED.search(dump or "")
    if not match:
        return False
    package, activity = match.groups()
    if activity.startswith(package + "."):
        activity = activity[len(package):]
    return package + "/" + activity in HOME_ACTIVITIES or package in HOME_PACKAGES


WATCH_SECONDS = 2
LAUNCH_TIMEOUT_SECONDS = 20
# After the last app closes, Android keeps running this long by default (Android's own
# idle suspend freezes it meanwhile), so an app opened again, or a Back press
# undone, starts in about a second instead of a 30 s boot. The user chooses it in
# Settings (keep_running).
IDLE_SECONDS = 120
# The session runs in this user unit (sfos/systemd), not in the process the launcher started
# for the first app: that process exits when its app is in front, so the next tap on any app
# icon starts a new launch. Settings' Start button and the start at login use the same unit.
SESSION_UNIT = "cella-session.service"
# Two missed polls after the process has been seen, so one pidof blip
# does not tear the session down.
EXIT_MISSES = 2

_PACKAGE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")


def valid_package(name):
    return bool(name) and _PACKAGE.fullmatch(name) is not None


# Apps opened by an intent action rather than as their package. WayDroid's launchApp fronts any
# task of the package, and Settings' FallbackHome (a home task, which the composer never shows) is
# com.android.settings too: "Android settings" opened nothing. Fixed in the guest from build 18.
LAUNCH_ACTIONS = {
    "com.android.settings": "android.settings.SETTINGS",
}


def launch_action(package):
    """The intent action that opens package, or None to launch it as its package."""
    return LAUNCH_ACTIONS.get(package)


def vendor_for_arch(arch, override=None):
    """x86 tests use the mainline vendor image. Phones use Halium 13."""
    if override:
        return override
    if arch.startswith("x86"):
        return "MAINLINE"
    return "HALIUM_13"


# The user's settings, written by the Settings page (sfos/settings) with Nemo.Configuration.
SETTINGS_PATH = "/apps/cella/"
SETTING_DEFAULTS = {
    "keep_running": IDLE_SECONDS,  # seconds after the last app closes; -1: until stopped
    "start_at_boot": False,
    "notifications": True,
    "live_covers": False,
}


def parse_gvariant(text):
    """A value `dconf read` printed: bool, int, float or str; None for an unset key."""
    text = (text or "").strip()
    if not text:
        return None
    if text in ("true", "false"):
        return text == "true"
    parts = text.split(" ", 1)
    if len(parts) == 2 and parts[0] in ("byte", "int16", "uint16", "int32", "uint32",
                                        "int64", "uint64", "double"):
        text = parts[1]
    if text[:1] in "'\"" and text[-1:] == text[:1] and len(text) >= 2:
        return text[1:-1]
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


def read_setting(name, read=None):
    """The user's setting name, or its default when unset or unreadable."""
    default = SETTING_DEFAULTS[name]
    if read is None:
        read = _dconf_read
    value = parse_gvariant(read(SETTINGS_PATH + name))
    if value is None or type(value) is str:
        return default
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(value, bool):
        return default
    return int(value)


def _dconf_read(key):
    import subprocess
    try:
        return subprocess.run(["dconf", "read", key], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=5).stdout.decode(errors="replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def forward_notifications_prop(read=None):
    """persist.waydroid.forward_notifications for the user's notifications setting.

    Android's WayDroidService reads it once at boot. Turning notifications off applies at once
    too: the session drops what Android still sends (notification_manager).
    """
    return "true" if read_setting("notifications", read) else "false"


# Settings > cella > covers: whether Android apps run on while lipstick shows them as covers or not
# at all (live covers), or pause until they are on screen again (picture covers). The guest's
# hwcomposer reads it whenever a window's state changes, so it applies at once. Not a persist.*
# prop: Android's saved value would outrank the boot props (see forward_notifications_prop).
LIVE_COVERS_PROP = "waydroid.live_covers"


def live_covers_prop(read=None):
    """LIVE_COVERS_PROP for the user's covers setting."""
    return "true" if read_setting("live_covers", read) else "false"


# Android's codec list. On a hybris host the container also sees the host's /vendor and /odm (as
# /vendor_extra, /odm_extra), and WayDroid's MediaCodecsXmlParser looks there before the guest's
# /vendor/etc. The host's media_codecs.xml names its own hardware codecs, which the container
# can't reach, and hides the guest's, which brings in the ffmpeg decoders. WayDroid leaves AOSP's
# software video decoders out unless gralloc is minigbm, so Android had no video decoder at all
# (YouTube: "fmt.noneavailable"). The variant names a file that only the guest has.
CODECS_XML_VARIANT = "_ffmpeg_c2"


def codecs_variant_prop(guest_vendor, host_dirs=("/vendor", "/odm", "/vendor/odm")):
    """ro.media.xml_variant.codecs for a guest whose codec list a host's hides, else None.

    guest_vendor: where the guest's vendor image is mounted. host_dirs: the host's
    directories that the container sees (pass none for a MAINLINE container)."""
    name = "media_codecs" + CODECS_XML_VARIANT + ".xml"
    if not os.path.isfile(os.path.join(guest_vendor, "etc", name)):
        return None
    for host in host_dirs:
        etc = os.path.join(host, "etc")
        if (os.path.isfile(os.path.join(etc, "media_codecs.xml"))
                and not os.path.isfile(os.path.join(etc, name))):
            return "ro.media.xml_variant.codecs=" + CODECS_XML_VARIANT
    return None


def idle_seconds(keep_running, start_at_boot):
    """How long the session keeps Android after the last app closes; None: until stopped.

    A session the user starts at login is there for notifications and fast first launches, so it
    never stops by itself.
    """
    if start_at_boot or keep_running < 0:
        return None
    return keep_running


# What Settings shows about the image, read from its build.prop at each container start.
ANDROID_INFO_PROPS = {
    "release": ("ro.build.version.release_or_codename", "ro.build.version.release"),
    "sdk": ("ro.build.version.sdk",),
    "security_patch": ("ro.build.version.security_patch",),
}


def android_info(build_prop):
    props = {}
    for line in build_prop.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            props.setdefault(key.strip(), value.strip())
    info = {}
    for name, keys in ANDROID_INFO_PROPS.items():
        info[name] = next((props[k] for k in keys if props.get(k)), "")
    return info


# A store that may install apps without asking: Aurora Store's "preload" build, which asks for
# INSTALL_PACKAGES and DELETE_PACKAGES, made a privileged system app (store_manager). Only Aurora's
# own release, signed with Aurora's key (fingerprint published in its README), is accepted.
STORE = {
    "id": "aurora",
    "kind": "privileged",
    "package": "com.aurora.store",
    "name": "Aurora Store",
    "project": 6922885,  # gitlab.com/AuroraOSS/AuroraStore
    "asset": re.compile(r"AuroraStore-preload-[0-9][0-9A-Za-z.]*\.apk"),
    "cert_sha256": "4c626157ad02bda3401a7263555f68a79663fc3e13a4d4369a12570941aa280f",
    "permissions": ("android.permission.INSTALL_PACKAGES", "android.permission.DELETE_PACKAGES"),
    "app_dir": "AuroraStore",
}
_UPLOAD_LINK = re.compile(r"\[([^\]\s]+)\]\((/uploads/[0-9a-f]{32}/([^)\s/]+))\)")


def store_release(releases, store=STORE):
    """(version, URL) of the store APK in the newest release that has one, or None.

    releases is GitLab's release list (newest first). Aurora links its APKs in the release
    notes as project uploads.
    """
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get("upcoming_release"):
            continue
        links = []
        for name, path, file_name in _UPLOAD_LINK.findall(str(release.get("description") or "")):
            if name == file_name:
                links.append((name, "https://gitlab.com/-/project/{}{}".format(
                    store["project"], path)))
        for link in (release.get("assets") or {}).get("links") or []:
            url = str(link.get("direct_asset_url") or link.get("url") or "")
            links.append((str(link.get("name") or ""), url))
        for name, url in links:
            if store["asset"].fullmatch(name) and url.startswith("https://gitlab.com/"):
                return str(release.get("tag_name") or ""), url
    return None


def privapp_permissions_xml(package, permissions):
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             "<!-- Written by cella (Settings > cella). -->",
             "<permissions>",
             '    <privapp-permissions package="{}">'.format(package)]
    lines += ['        <permission name="{}"/>'.format(p) for p in permissions]
    lines += ["    </privapp-permissions>", "</permissions>", ""]
    return "\n".join(lines)


# Android apps and services cella installs from their projects' own releases (Settings > cella and
# the setup wizard; tools.actions.store_manager). "privileged" ones become system apps in the
# system overlay, "app" ones ordinary apps.
MICROG = {
    "id": "microg",
    "kind": "privileged",
    "name": "microG",
    "repo": "microg/GmsCore",  # github.com/microg/GmsCore
    "cert_sha256": "9bd06727e62796c0130eb6dab39b73157451582cbd138e86c468acc395d14165",
    # Services and Companion. Not the -hw builds (for Huawei devices) nor org.microg.gms (the
    # build for phones that have Google's services).
    "apps": (
        {"package": "com.google.android.gms", "app_dir": "GmsCore",
         "asset": re.compile(r"com\.google\.android\.gms-([0-9]+)\.apk")},
        {"package": "com.android.vending", "app_dir": "MicrogCompanion",
         "asset": re.compile(r"com\.android\.vending-([0-9]+)\.apk")},
    ),
    # Push messages need microG's connection kept up while Android dozes.
    "power_save": ("com.google.android.gms",),
}
FDROID = {
    "id": "fdroid",
    "kind": "app",
    "name": "F-Droid",
    "package": "org.fdroid.fdroid",
    "url": "https://f-droid.org/F-Droid.apk",
    "cert_sha256": "43238d512c1e5eb2d6569f4a3afbf5523418b82e0a3ed1552770abb9a9c9ccab",
}
COMPONENTS = {c["id"]: c for c in (MICROG, STORE, FDROID)}


def component_apps(component):
    """The packages of a component: [{package, app_dir, permissions (None: all it requests)}]."""
    if "apps" in component:
        return [dict(app, permissions=app.get("permissions")) for app in component["apps"]]
    return [{"package": component["package"], "app_dir": component.get("app_dir"),
             "permissions": component.get("permissions")}]


def settings_managed(package):
    """cella's own apps: Settings > cella turns them on and off, `cella remove` leaves them."""
    return package in BUNDLED_APPS or any(
        app["package"] == package for c in COMPONENTS.values() for app in component_apps(c))


def dbus_error_text(message):
    """The reason in a D-Bus error from a Python service: its message is the whole traceback,
    whose last line is "SomeError: reason"."""
    lines = (message or "").strip().splitlines()
    if not lines:
        return "unknown error"
    return re.sub(r"^[A-Za-z_][\w.]*(Error|Exception): ", "", lines[-1].strip())


def pm_succeeded(output):
    """Whether `pm uninstall`'s output says it worked: its last line is "Success"."""
    lines = output.strip().splitlines()
    return bool(lines) and lines[-1].strip() == "Success"


def github_release(releases, component=MICROG):
    """(version, [URL per app], [versionCode per app]) from the newest GitHub release that has
    every app's APK, or None. microG names its APKs <package>-<versionCode>.apk."""
    prefix = "https://github.com/{}/releases/download/".format(component["repo"])
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        urls, codes = {}, {}
        for asset in release.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "")
            url = str(asset.get("browser_download_url") or "")
            if not url.startswith(prefix) or url.rsplit("/", 1)[-1] != name:
                continue
            for app in component["apps"]:
                match = app["asset"].fullmatch(name)
                if match and app["package"] not in urls:
                    urls[app["package"]] = url
                    codes[app["package"]] = int(match.group(1)) if match.groups() else None
        if all(app["package"] in urls for app in component["apps"]):
            version = str(release.get("tag_name") or "")
            return (version[1:] if version.startswith("v") else version,
                    [urls[app["package"]] for app in component["apps"]],
                    [codes[app["package"]] for app in component["apps"]])
    return None


def update_available(installed_codes, latest_codes):
    """True if the release has a newer build of any app than the system copies have."""
    for installed, latest in zip(installed_codes, latest_codes):
        if latest is not None and (installed is None or latest > installed):
            return True
    return False


# microG's online services as the wizard and Settings show them, with the microG settings each
# one stands for. cella writes them into the system's microg.xml, microG's own file of defaults
# (play-services-base SettingsProvider): a default counts until the setting is changed in microG.
MICROG_SERVICES = (
    ("checkin", ("checkin_enable_service",)),
    ("gcm", ("gcm_enable_mcs_service",)),
    ("attestation", ("safetynet_enabled", "droidguard_enabled")),
    ("location", ("location_wifi_mls", "location_cell_mls", "location_geocoder_nominatim")),
    ("vending", ("vending_licensing", "vending_billing", "vending_asset_delivery",
                 "vending_split_install", "vending_device_sync")),
)
# The owner's choice: all of them on.
MICROG_SERVICE_DEFAULTS = {name: True for name, _ in MICROG_SERVICES}
# Wi-Fi and cell location need an online service to look the scans up; without one microG posts
# "Configuration required" at every start. beaconDB is official microG's built-in one (the owner's
# choice, 2026-12-13); microG's location settings can change it.
MICROG_STRINGS = (
    ("location", "location_online_source", "beacondb"),
)


def microg_xml(services):
    """microG's defaults file (an Android SharedPreferences file) for the chosen services."""
    lines = ["<?xml version='1.0' encoding='utf-8' standalone='yes' ?>", "<map>"]
    for name, keys in MICROG_SERVICES:
        value = services.get(name, MICROG_SERVICE_DEFAULTS[name])
        for key in keys:
            lines.append('    <boolean name="{}" value="{}" />'.format(key, "true" if value else "false"))
    for name, key, text in MICROG_STRINGS:
        if services.get(name, MICROG_SERVICE_DEFAULTS[name]):
            lines.append('    <string name="{}">{}</string>'.format(key, text))
    lines.append("</map>")
    return "\n".join(lines) + "\n"


def parse_microg_xml(text):
    """The services a microg.xml turns on ({name: bool}), or None if it is not one."""
    import xml.etree.ElementTree as ElementTree
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return None
    if root.tag != "map":
        return None
    values = {e.get("name"): e.get("value") == "true" for e in root.findall("boolean")}
    return {name: all(values.get(key, False) for key in keys) for name, keys in MICROG_SERVICES}


def power_save_xml(packages):
    """A sysconfig file that keeps packages out of Android's battery optimisation."""
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             "<!-- Written by cella (Settings > cella). -->",
             "<config>"]
    lines += ['    <allow-in-power-save package="{}" />'.format(p) for p in packages]
    lines += ["</config>", ""]
    return "\n".join(lines)


# Android doesn't unpack a system app's native libraries: they go next to the APK, in
# lib/<instruction set>. The guest's architecture (waydroid.cfg arch) to (APK ABI, lib dir).
NATIVE_LIB_DIRS = {
    "arm64": ("arm64-v8a", "arm64"),
    "x86_64": ("x86_64", "x86_64"),
    "arm": ("armeabi-v7a", "arm"),
    "x86": ("x86", "x86"),
}


def native_libs(names, arch):
    """(entry, file name) of the APK's native libraries for the guest's architecture."""
    abi = NATIVE_LIB_DIRS.get(arch, (None,))[0]
    prefix = "lib/{}/".format(abi)
    found = []
    for name in names:
        if abi and name.startswith(prefix) and name.endswith(".so"):
            base = name[len(prefix):]
            if base and "/" not in base and not base.startswith("."):
                found.append((name, base))
    return found


def user_app_apk(data_dir, package):
    """The base.apk of an app installed in Android's data (not a system app), or None."""
    if not data_dir or not valid_package(package):
        return None
    found = sorted(glob.glob(os.path.join(data_dir, "app", "*", package + "-*", "base.apk")))
    found += sorted(glob.glob(os.path.join(data_dir, "app", package + "-*", "base.apk")))
    return found[0] if found else None


def package_version_codes(text):
    """{package: versionCode} from `cmd package list packages --show-versioncode`."""
    codes = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("package:") and parts[1].startswith("versionCode:"):
            try:
                codes[parts[0][len("package:"):]] = int(parts[1][len("versionCode:"):])
            except ValueError:
                pass
    return codes


# Downloads wait for the network for this long, trying again after these delays (seconds): at
# the setup wizard's step the network usually comes up a little later.
NETWORK_WAIT_SECONDS = 2 * 3600
_RETRY_DELAYS = (15, 30, 60, 120, 300)


def download_retry_delay(attempt):
    return _RETRY_DELAYS[min(attempt, len(_RETRY_DELAYS) - 1)]


# The setup wizard's choices (sfos/wizard), which `cella setup` carries out.
SETUP_PATH = "/apps/cella/setup/"
SETUP_DEFAULTS = {
    "pending": False,
    "microg": True,
    "microg_preconfigure": True,
    "aurora": True,
    "fdroid": False,
}
SETUP_DEFAULTS.update(("microg_" + name, value) for name, value in MICROG_SERVICE_DEFAULTS.items())


def read_setup(read=None):
    if read is None:
        read = _dconf_read
    choices = {}
    for name, default in SETUP_DEFAULTS.items():
        value = parse_gvariant(read(SETUP_PATH + name))
        choices[name] = value if isinstance(value, bool) else default
    return choices


def setup_requests(choices):
    """What the wizard's choices ask of cella's container service, in order.

    [("services", preconfigure, {service: bool})?, ("component", name)...]
    """
    if not choices.get("pending"):
        return []
    requests = []
    if choices.get("microg"):
        requests.append(("services", bool(choices.get("microg_preconfigure")),
                         {name: bool(choices.get("microg_" + name)) for name, _ in MICROG_SERVICES}))
    for name in ("microg", "aurora", "fdroid"):
        if choices.get(name):
            requests.append(("component", name))
    return requests


def hidden_notification(package_name, summary, body):
    """Android's own notices that make no sense on this host, so the bridge doesn't post them:
    "Missing DMA-BUF support" (a hybris kernel has ION, no DMA-BUF heaps; codecs use gralloc
    buffers) and "Configure wayland_keyboard" / "wayland_keyboard configured" (the host
    compositor's keyboard pipe, there at every start). Both come from the system server
    ("android"); device names and "DMA-BUF" aren't translated, so this holds in every language.
    Guest build 18 no longer posts them either (frameworks/waydroid 0006, frameworks/base 0001)."""
    if package_name != "android":
        return False
    summary = summary or ""
    return "wayland_" in summary or "DMA-BUF" in summary or "DMA-BUF" in (body or "")


# What `cella setup` is doing, in dconf for Settings > cella: waiting for a network, installing,
# or waiting to try again after a failure; "" (or unset) when it isn't working on anything.
SETUP_STATUS = ("network", "installing", "retry")


def setup_waiting_text(names):
    """The notification's text while the setup waits for a network: "microG and Aurora Store are
    installed once the tablet is online." """
    labels = [COMPONENTS[name]["name"] if name in COMPONENTS else name for name in names]
    if len(labels) > 1:
        labels = [", ".join(labels[:-1]) + " and " + labels[-1]]
    verb = "are" if len(names) > 1 else "is"
    return "{} {} installed once the tablet is online.".format(labels[0] if labels else "Android apps", verb)


def preinstalled_images(paths):
    """The first folder with both a system and a vendor image (the cella-images package's, or the
    owner's own copy in /etc/waydroid-extra/images), or None."""
    def image_exists(path):
        try:
            mode = os.stat(path).st_mode
        except OSError:
            return False
        return stat.S_ISREG(mode) or stat.S_ISBLK(mode)
    for path in paths:
        if image_exists(os.path.join(path, "system.img")) and image_exists(os.path.join(path, "vendor.img")):
            return path
    return None


def download_names(component_id, count):
    """Download file names for a component's APKs. The component is in the name: the wizard's
    setup runs microG's and Aurora's jobs at the same time, and with download-<n>.apk both wrote
    the same file (Aurora "failed its check" on microG's bytes, and its cleanup took microG's)."""
    return ["download-{}-{}.apk".format(component_id, i) for i in range(count)]


def setup_missing(states, names):
    """The setup's components that aren't installed (yet) by the container service's states."""
    return [name for name in names if str(states.get(name, {}).get("state", "")) != "on"]


def network_up(state):
    """connman's Manager State: "ready" is connected while its online check hasn't passed (or is
    turned off), so it counts too."""
    return str(state) in ("ready", "online")


def watch_tick(seen, misses, elapsed, alive):
    """One poll of the foreground app.

    Returns (seen, misses, action) where action is "wait" or "stop".
    """
    if alive:
        return True, 0, "wait"
    if not seen:
        if elapsed >= LAUNCH_TIMEOUT_SECONDS:
            return False, misses, "stop"
        return False, misses, "wait"
    misses += 1
    if misses >= EXIT_MISSES:
        return True, misses, "stop"
    return True, misses, "wait"


def process_start_time(pid, proc="/proc"):
    """The kernel's start time of process pid (field 22 of /proc/<pid>/stat), or None if it is gone.

    A pid and its start time name one process: the number alone can belong to another process
    later on.
    """
    try:
        with open("{}/{}/stat".format(proc, int(pid))) as f:
            data = f.read()
    except (OSError, ValueError):
        return None
    # The command name (field 2) may contain spaces and parentheses: count from the last ")".
    fields = data.rpartition(")")[2].split()
    return fields[19] if len(fields) > 19 else None


# The cgroup LXC 4+ puts the container's processes in (lxc-start -n waydroid).
CONTAINER_CGROUP = "lxc.payload.waydroid"


def in_container(pid, proc="/proc"):
    """True if process pid runs inside Android's container, by its cgroups (/proc/<pid>/cgroup,
    readable for everyone). False for 0, a gone process or a host process.

    lipstick names the topmost window's client by its host pid; for an Android card that is the
    guest composer, which sits in the container's cgroup under v1 and v2 alike.
    """
    try:
        if int(pid) <= 0:
            return False
        with open("{}/{}/cgroup".format(proc, int(pid))) as f:
            lines = f.read().splitlines()
    except (OSError, ValueError, TypeError):
        return False
    for line in lines:
        path = line.split(":", 2)[-1]
        if path == "/" + CONTAINER_CGROUP or path.startswith("/" + CONTAINER_CGROUP + "/"):
            return True
    return False


def session_process_alive(session, proc="/proc"):
    """True while the process that started session (its "pid" and "pid_starttime") still runs.

    A session tracked without a recorded start time counts as alive while its pid exists.
    """
    started = process_start_time(session.get("pid", ""), proc)
    if started is None:
        return False
    recorded = session.get("pid_starttime", "")
    return not recorded or started == recorded
