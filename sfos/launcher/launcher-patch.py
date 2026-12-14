#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-3.0-or-later
"""Makes the Sailfish launcher's uninstall remove cella's Android apps.

The launcher (lipstick-jolla-home-qt5, Jolla's QML) sends every uninstall to Jolla's installation
handler. That one takes an entry with X-apkd-packageName for an Android App Support app and refuses
without AAS ("not installed"). cella's entries need the key: lipstick matches a window to its
launcher icon by it. So at boot this patches a copy of launcher/Launcher.qml in /run, where cella's
own entries (~/.local/share/applications/waydroid.<package>.desktop) start the user unit
cella-remove@<package>.service instead, and bind-mounts the copy over the original.

A file that is a mount point can't be replaced (rename gives EBUSY), so an update of the launcher
would fail: cella's RPM file triggers unmount before a transaction that touches the file and mount
again after it. If the launcher's code changed so that the patch doesn't fit exactly, nothing is
mounted and the launcher stays stock.

  launcher-patch mount | umount | remount | check
"""
import fcntl
import os
import re
import subprocess
import sys

TARGET = "/usr/share/lipstick-jolla-home-qt5/launcher/Launcher.qml"
COPY_DIR = "/run/cella/launcher"
COPY = COPY_DIR + "/Launcher.qml"
# The boot unit and rpm's scriptlets may run it at once: one at a time.
LOCK = "/run/cella/launcher-patch.lock"

MARK = "// cella: a patched copy, mounted by cella-launcher.service (/usr/libexec/cella/launcher-patch)\n"
CALL = 'installationHandler.call("removePackageByDesktopFile", desktopFile)'
ANCHOR = re.compile(r"^([ \t]*)DBusInterface\s*\{\s*id:\s*installationHandler\b", re.M)
ADDED = """\
// cella: its Android apps go to cella, not to Jolla's installation handler
function cellaRemove(file) {
    var m = /\\/\\.local\\/share\\/applications\\/waydroid\\.([A-Za-z0-9_.]+)\\.desktop$/.exec(file)
    if (!m)
        return false
    cellaSystemd.typedCall("StartUnit", [
        { "type": "s", "value": "cella-remove@" + m[1] + ".service" },
        { "type": "s", "value": "replace" }
    ], function() {}, function(error) { console.warn("cella: could not remove", m[1], error) })
    return true
}

DBusInterface {
    id: cellaSystemd
    bus: DBus.SessionBus
    service: "org.freedesktop.systemd1"
    path: "/org/freedesktop/systemd1"
    iface: "org.freedesktop.systemd1.Manager"
}

"""


def patch_text(text):
    """The launcher's QML with cella's route in, or None if it doesn't fit exactly."""
    if text.startswith(MARK) or text.count(CALL) != 1:
        return None
    anchors = list(ANCHOR.finditer(text))
    if len(anchors) != 1:
        return None
    indent = anchors[0].group(1)
    added = "".join(indent + line if line.strip() else line for line in ADDED.splitlines(True))
    at = anchors[0].start()
    text = text[:at] + added + text[at:]
    return MARK + text.replace(CALL, "cellaRemove(desktopFile) || " + CALL)


def mounted():
    with open("/proc/self/mountinfo") as f:
        return any(line.split()[4] == TARGET for line in f)


def booted():
    """A running system, not an image build's chroot or a container, where %post runs too."""
    try:
        init, root = os.stat("/proc/1/root"), os.stat("/")
    except OSError:
        return False
    same_root = (init.st_dev, init.st_ino) == (root.st_dev, root.st_ino)
    return same_root and os.path.isdir("/run/systemd/system")


def mount():
    if mounted():
        return
    if not booted():
        print("launcher-patch: not a booted system, not mounted", file=sys.stderr)
        return
    try:
        with open(TARGET, encoding="utf-8") as f:
            patched = patch_text(f.read())
    except OSError as e:
        print("launcher-patch: {}: {}".format(TARGET, e), file=sys.stderr)
        return
    if patched is None:
        print("launcher-patch: the launcher's code changed, not patched: its uninstall won't "
              "remove cella's apps", file=sys.stderr)
        return
    os.makedirs(COPY_DIR, mode=0o755, exist_ok=True)
    tmp = COPY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(patched)
    os.chmod(tmp, 0o644)
    os.replace(tmp, COPY)
    subprocess.run(["mount", "--bind", COPY, TARGET], check=True)
    print("launcher-patch: mounted", file=sys.stderr)


def umount():
    for _ in range(8):  # stacked mounts, one per round
        if not mounted():
            return
        subprocess.run(["umount", TARGET], check=True)
    print("launcher-patch: still mounted", file=sys.stderr)


def lock():
    """Held until the process exits."""
    try:
        os.makedirs(os.path.dirname(LOCK), mode=0o755, exist_ok=True)
        fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    except OSError:
        return  # not root (check): nothing to serialize
    fcntl.flock(fd, fcntl.LOCK_EX)


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    if booted():
        lock()  # not in an image build's chroot: it would leave the lock file in the image's /run
    if command == "mount":
        mount()
    elif command == "umount":
        umount()
    elif command == "remount":
        umount()
        mount()
    elif command == "check":
        if mounted():
            print("mounted")
            return 0
        try:
            with open(TARGET, encoding="utf-8") as f:
                print("fits" if patch_text(f.read()) is not None else "doesn't fit")
        except OSError as e:
            print("launcher-patch: {}: {}".format(TARGET, e), file=sys.stderr)
            return 1
    else:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
