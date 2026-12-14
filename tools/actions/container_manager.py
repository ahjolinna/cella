# Copyright 2021 Erfan Abdi
# SPDX-License-Identifier: GPL-3.0-or-later

import grp
import json
import logging
import os
import glob
import shutil
import signal
import subprocess
import tempfile
import threading
import tools.cella
import tools.config
import tools.actions.store_manager
from contextlib import suppress
from shutil import which
from tools import helpers
from tools import services
from tools import actions
import dbus
import dbus.service
import dbus.exceptions
from gi.repository import GLib

# Settings > cella shows the image's Android version from here: read at each container start, so it
# is there while Android is stopped too.
ANDROID_INFO_FILE = tools.config.defaults["work"] + "/cella-android-info.json"
# Group of Sailfish OS's device owner (Settings runs with it; other users and sandboxed apps don't).
OWNER_GROUP = "sailfish-system"


def _caller_is_owner(conn, sender):
    dbus_info = dbus.Interface(conn.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus/Bus", False),
                               "org.freedesktop.DBus")
    if int(dbus_info.GetConnectionUnixUser(sender)) == 0:
        return True
    try:
        gid = str(grp.getgrnam(OWNER_GROUP).gr_gid)
    except KeyError:
        return False
    pid = int(dbus_info.GetConnectionUnixProcessID(sender))
    try:
        with open("/proc/{}/status".format(pid)) as f:
            for line in f:
                if line.startswith("Groups:"):
                    return gid in line.split()[1:]
    except OSError:
        pass
    return False


def save_android_info(rootfs):
    try:
        with open(os.path.join(rootfs, "system", "build.prop"), errors="replace") as f:
            info = tools.cella.android_info(f.read())
        temp = ANDROID_INFO_FILE + ".new"
        with open(temp, "w") as f:
            json.dump(info, f)
        os.chmod(temp, 0o644)
        os.replace(temp, ANDROID_INFO_FILE)
    except OSError as err:
        logging.debug("Android version info: %s", err)


def _image_info_stale(images_path):
    """The system image, if the saved info is older than it (or missing)."""
    system = os.path.join(images_path or "", "system.img")
    if not images_path or not os.path.exists(system):
        return None
    try:
        if os.path.getmtime(ANDROID_INFO_FILE) >= os.path.getmtime(system):
            return None
    except OSError:
        pass
    return system


def save_image_android_info(system):
    """The same from the system image itself, for an Android that hasn't run since the image came:
    a fresh install, or a new image. Mounted read-only for a moment, in /run."""
    mnt = tempfile.mkdtemp(prefix="cella-info-", dir="/run")
    try:
        subprocess.run(["mount", "-o", "ro,loop", system, mnt], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        try:
            save_android_info(mnt)
        finally:
            subprocess.run(["umount", mnt], check=False, timeout=60)
    except (OSError, subprocess.SubprocessError) as err:
        logging.debug("Android version info from %s: %s", system, err)
    finally:
        with suppress(OSError):
            os.rmdir(mnt)


def _images_path(args):
    try:
        path = tools.config.load(args)["waydroid"]["images_path"]
        if path and os.path.exists(os.path.join(path, "system.img")):
            return path
    except Exception as err:
        logging.debug("Images path: %s", err)
    return actions.initializer.preinstalled_images_path()


def android_info(args=None):
    info = {"release": "", "sdk": "", "security_patch": ""}
    if args is not None and os.geteuid() == 0:
        actions.initializer.auto_init(args)
        system = _image_info_stale(_images_path(args))
        # While Android runs, its start has already saved the info from the mounted image.
        if system and (not actions.initializer.is_initialized(args)
                       or helpers.lxc.status(args) == "STOPPED"):
            save_image_android_info(system)
    try:
        with open(ANDROID_INFO_FILE) as f:
            saved = json.load(f)
        info.update({k: str(v) for k, v in saved.items() if k in info})
    except (OSError, ValueError, AttributeError):
        pass
    bundled = os.path.join(tools.cella.BUNDLED_APPS_DIR, tools.cella.BUNDLED_APPS["dev.local.oneback"])
    info["oneback"] = "true" if os.path.isfile(bundled) else "false"
    return info


class DbusContainerManager(dbus.service.Object):
    def __init__(self, looper, bus, object_path, args):
        self.args = args
        self.looper = looper
        self._session_watch = None
        # Unfreeze calls so far: RefreezeAfter freezes only if none came after its own.
        self._thaws = 0
        dbus.service.Object.__init__(self, bus, object_path)

    def _watch_session(self, conn, sender, session):
        """Stop the container when the session's process leaves the bus without stopping it.

        A session killed by a signal, or crashed, never calls Stop. Without this its Android
        stayed up (frozen, holding its memory) and every later Start was refused.
        """
        if self._session_watch is not None:
            self._session_watch.cancel()
            self._session_watch = None

        def owner_changed(owner):
            if owner:
                return
            if self._session_watch is not None:
                self._session_watch.cancel()
                self._session_watch = None
            if getattr(self.args, "session", None) is session:
                logging.warning("Session %s left without stopping; stopping the container",
                                session.get("pid", "?"))
                stop(self.args, quit_session=False)

        self._session_watch = conn.watch_name_owner(sender, owner_changed)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='a{ss}', out_signature='', sender_keyword="sender", connection_keyword="conn")
    def Start(self, session, sender, conn):
        dbus_info = dbus.Interface(conn.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus/Bus", False), "org.freedesktop.DBus")
        uid = dbus_info.GetConnectionUnixUser(sender)
        if str(uid) not in ["0", session["user_id"]]:
            raise RuntimeError("Cannot start a session on behalf of another user")
        pid = dbus_info.GetConnectionUnixProcessID(sender)
        if str(uid) != "0" and str(pid) != session["pid"]:
            raise RuntimeError("Invalid session pid")
        do_start(self.args, session)
        # Only the session's own process: a root caller may be a short-lived helper.
        if str(pid) == session["pid"]:
            self._watch_session(conn, sender, self.args.session)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='b', out_signature='')
    def Stop(self, quit_session):
        stop(self.args, quit_session)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='')
    def Freeze(self):
        if not actions.initializer.is_initialized(self.args):
            raise RuntimeError("Waydroid is not initialized")
        freeze(self.args)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='u')
    def Unfreeze(self):
        """Thaw Android. Returns this thaw's number, for RefreezeAfter."""
        if not actions.initializer.is_initialized(self.args):
            raise RuntimeError("Waydroid is not initialized")
        unfreeze(self.args)
        self._thaws = (self._thaws + 1) & 0xFFFFFFFF
        return dbus.UInt32(self._thaws)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='u', out_signature='b')
    def RefreezeAfter(self, thaw):
        """Freeze Android again after a short thaw (Unfreeze returned thaw), unless another
        Unfreeze came since: an app launched meanwhile would freeze under it. True if frozen."""
        if not actions.initializer.is_initialized(self.args):
            raise RuntimeError("Waydroid is not initialized")
        if int(thaw) != self._thaws:
            return False
        freeze(self.args)
        return True

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='a{ss}')
    def GetSession(self):
        if not actions.initializer.is_initialized(self.args):
            raise RuntimeError("Waydroid is not initialized")
        try:
            session = self.args.session
            session["state"] = helpers.lxc.status(self.args)
            return session
        except AttributeError:
            return {}

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='a{ss}')
    def GetAndroidInfo(self):
        """Android version, API level and security patch of the image (Settings).

        Sets Android up first if nothing has (auto_init): `cella` commands call this for that.
        """
        return android_info(self.args)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='a{ss}')
    def GetPrivilegedStore(self):
        return tools.actions.store_manager.state(self.args)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='b', out_signature='',
                         sender_keyword="sender", connection_keyword="conn")
    def SetPrivilegedStore(self, enabled, sender, conn):
        """Settings' Aurora Store switch. Only root and the device owner may change it."""
        if not _caller_is_owner(conn, sender):
            raise RuntimeError("Only the device owner can change this")
        tools.actions.store_manager.set_enabled(self.args, bool(enabled))

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='a{sa{ss}}')
    def GetComponents(self):
        """microG, Aurora Store and F-Droid as Settings shows them (store_manager.state)."""
        return {name: tools.actions.store_manager.state(self.args, name)
                for name in tools.cella.COMPONENTS}

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='s', out_signature='a{ss}')
    def GetComponent(self, name):
        if name not in tools.cella.COMPONENTS:
            raise ValueError("unknown component")
        return tools.actions.store_manager.state(self.args, str(name))

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='sb', out_signature='',
                         sender_keyword="sender", connection_keyword="conn")
    def SetComponent(self, name, enabled, sender, conn):
        """Install a component from its own release, or turn it off. Device owner only."""
        if not _caller_is_owner(conn, sender):
            raise RuntimeError("Only the device owner can change this")
        if name not in tools.cella.COMPONENTS:
            raise ValueError("unknown component")
        tools.actions.store_manager.set_enabled(self.args, bool(enabled), str(name))

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='s', out_signature='',
                         sender_keyword="sender", connection_keyword="conn")
    def CheckComponentUpdate(self, name, sender, conn):
        """Look for a newer release of a system app cella installed (GetComponent's latest and
        update); SetComponent(name, True) then downloads it. Device owner only."""
        if not _caller_is_owner(conn, sender):
            raise RuntimeError("Only the device owner can change this")
        if name not in tools.cella.COMPONENTS:
            raise ValueError("unknown component")
        tools.actions.store_manager.check_update(self.args, str(name))

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='a{ss}')
    def GetMicrogServices(self):
        return tools.actions.store_manager.microg_services()

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='bas', out_signature='',
                         sender_keyword="sender", connection_keyword="conn")
    def SetMicrogServices(self, preconfigure, enabled, sender, conn):
        """microG's defaults: the services in enabled on, the others off; none at all without
        preconfigure. Device owner only."""
        if not _caller_is_owner(conn, sender):
            raise RuntimeError("Only the device owner can change this")
        enabled = {str(name) for name in enabled}
        tools.actions.store_manager.set_microg_services(
            self.args, bool(preconfigure),
            {name: name in enabled for name in tools.cella.MICROG_SERVICE_DEFAULTS})

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='')
    def HideLineageShell(self):
        """Disable the launcher, setup wizard, and browser. Missing packages are ignored."""
        for package in tools.cella.SHELL_PACKAGES:
            result = helpers.lxc.attach_exec(
                self.args,
                ["/system/bin/pm", "disable-user", "--user", "0", package],
                unfreeze_if_frozen=True)
            if result is None:
                logging.info("Container is not running, shell packages stay as they are")
                return
            if result.returncode != 0:
                err = result.stderr.decode(errors="replace").strip()
                logging.debug("pm disable-user %s: %s", package, err)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='')
    def InstallBundledApps(self):
        """Install the bundled APKs whose package is missing, in the background.

        The caller is the session's userUnlocked, which Android waits on.
        pm install needs Android to deliver PACKAGE_ADDED to that same session,
        so waiting for it here would deadlock until Android's watchdog restarts
        system_server. This method returns at once."""
        if self._bundled_thread and self._bundled_thread.is_alive():
            return
        self._bundled_thread = threading.Thread(target=self._install_bundled_apps, daemon=True)
        self._bundled_thread.start()

    _bundled_thread = None

    @helpers.logging.log_exceptions
    def _quiet_notifications(self, run):
        """Turn off LineageOS Trust's notifications (tools.cella.LINEAGE_SETTINGS)."""
        for table, name, value in tools.cella.LINEAGE_SETTINGS:
            uri = "content://lineagesettings/" + table
            current = run(["/system/bin/content", "query", "--uri", uri, "--projection", "value",
                           "--where", "name='{}'".format(name)], capture=True)
            if current is None or current.returncode != 0:
                return
            if tools.cella.content_value(current.stdout.decode(errors="replace")) != value:
                run(["/system/bin/content", "insert", "--uri", uri,
                     "--bind", "name:s:" + name, "--bind", "value:s:" + value])
                logging.info("Android notifications: lineage %s %s = %s", table, name, value)

    def _install_bundled_apps(self):
        """pm install returns when the install is done; then the services go on."""
        def run(argv, capture=False):
            result = helpers.lxc.attach_exec(self.args, argv, unfreeze_if_frozen=True,
                                             capture=capture)
            if result is not None and result.returncode != 0:
                err = result.stderr.decode(errors="replace").strip()
                logging.info("%s: %s", " ".join(argv[:3]), err)
            return result

        # What LineageOS's setup wizard would set when it finishes; cella disables that wizard.
        for namespace, key, value in tools.cella.PROVISIONED_SETTINGS:
            current = run(["/system/bin/settings", "get", namespace, key], capture=True)
            if current is None:
                logging.info("Container is not running, bundled apps stay as they are")
                return
            if current.stdout.decode(errors="replace").strip() != value:
                run(["/system/bin/settings", "put", namespace, key, value])
                logging.info("Android counts as set up: %s %s = %s", namespace, key, value)
        self._quiet_notifications(run)

        tmp_dir = os.path.join(self.args.session["waydroid_data"], "waydroid_tmp")
        for package, apk in tools.cella.BUNDLED_APPS.items():
            source = os.path.join(tools.cella.BUNDLED_APPS_DIR, apk)
            if not os.path.isfile(source):
                continue
            listed = run(["/system/bin/pm", "list", "packages", package], capture=True)
            if listed is None:
                logging.info("Container is not running, bundled apps stay as they are")
                return
            if ("package:" + package) in listed.stdout.decode(errors="replace").split():
                continue
            logging.info("Installing bundled app {}".format(package))
            os.makedirs(tmp_dir, exist_ok=True)
            copy = os.path.join(tmp_dir, apk)
            shutil.copyfile(source, copy)
            os.chmod(copy, 0o644)
            try:
                installed = run(["/system/bin/pm", "install", "-r", "/data/waydroid_tmp/" + apk])
            finally:
                os.remove(copy)
            if installed is None or installed.returncode != 0:
                continue
            service = tools.cella.BUNDLED_SERVICES.get(package)
            if service:
                current = run(["/system/bin/settings", "get", "secure",
                               "enabled_accessibility_services"], capture=True)
                enabled = current.stdout.decode(errors="replace").strip() if current else ""
                run(["/system/bin/settings", "put", "secure", "enabled_accessibility_services",
                     tools.cella.with_service(enabled, service)])
                run(["/system/bin/settings", "put", "secure", "accessibility_enabled", "1"])
            ime = tools.cella.BUNDLED_IMES.get(package)
            if ime:
                run(["/system/bin/ime", "enable", ime])
                run(["/system/bin/ime", "set", ime])
        tools.actions.store_manager.after_unlock(self.args, run)

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='s', out_signature='b')
    def AppAlive(self, package):
        if not tools.cella.valid_package(package):
            return False
        # Alive means the process runs and Android's home screen isn't in front: Back on the
        # app's first screen leaves the process cached behind the home screen.
        # A frozen container can't be asked, and nothing in it changes until it thaws: Android
        # suspends (and cella freezes it) when it has no open window, so count the app as alive
        # rather than end the session under it.
        if helpers.lxc.status(self.args) == "FROZEN":
            return True
        result = helpers.lxc.attach_exec(
            self.args, ["/system/bin/sh", "-c", tools.cella.APP_FRONT_SCRIPT, "sh", package],
            capture=True)
        if result is None or result.returncode != 0:
            return False
        return not tools.cella.home_in_front(result.stdout.decode(errors="replace"))

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='', out_signature='b')
    def AnyAppOpen(self):
        """Whether an Android app, any app, is in front: the session runs while one is."""
        # As AppAlive: a frozen Android has no open window and changes nothing until it thaws.
        if helpers.lxc.status(self.args) == "FROZEN":
            return True
        result = helpers.lxc.attach_exec(
            self.args, ["/system/bin/sh", "-c", tools.cella.ANY_APP_FRONT_SCRIPT], capture=True)
        if result is None or result.returncode != 0:
            return False
        return not tools.cella.home_in_front(result.stdout.decode(errors="replace"))

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='s', out_signature='')
    def SyncTime(self, hour_format):
        """Android's clock as Sailfish OS's: the host's time zone, and hour_format ("12" or "24",
        the user's setting; "" leaves Android's). A frozen Android is left alone: the caller
        thaws it, as for Android's settings."""
        zone = tools.cella.time_zone(os.path.realpath(tools.cella.LOCALTIME))
        script = tools.cella.time_script(zone, str(hour_format))
        if not script:
            return
        result = helpers.lxc.attach_exec(self.args, ["/system/bin/sh", "-c", script])
        if result is None or result.returncode != 0:
            logging.info("Could not set Android's clock")
        else:
            logging.info("Android's clock: %s, %s", zone or "time zone unknown",
                         hour_format + "-hour" if hour_format else "its own format")

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='s', out_signature='b',
                         sender_keyword="sender", connection_keyword="conn")
    def RemoveApp(self, package, sender, conn):
        """Uninstall an Android app (`cella remove`, the launcher's uninstall). Device owner only.

        Not the guest's IPlatform.removeApp: that first makes itself the app's installer
        (setInstallerPackageName), which Android refuses with a SecurityException for an app
        another store installed. Root's pm in the container may uninstall any app.
        A frozen container isn't thawed here: the caller does that (and freezes it again)."""
        if not _caller_is_owner(conn, sender):
            raise RuntimeError("Only the device owner can uninstall apps")
        package = str(package)
        if not tools.cella.valid_package(package):
            raise ValueError("invalid package name")
        if tools.cella.settings_managed(package):
            raise ValueError("{} is part of cella: Settings > cella turns it off".format(package))
        result = helpers.lxc.attach_exec(self.args, ["/system/bin/pm", "uninstall", package],
                                         capture=True)
        if result is None:
            return False
        out = result.stdout.decode(errors="replace")
        if not tools.cella.pm_succeeded(out):
            detail = out.strip() or result.stderr.decode(errors="replace").strip()
            logging.error("pm uninstall %s: %s", package, detail[-300:])
            return False
        return True

    @helpers.logging.log_exceptions
    @dbus.service.method("id.waydro.ContainerManager", in_signature='s', out_signature='')
    def ForceStop(self, package):
        if not tools.cella.valid_package(package):
            return
        helpers.lxc.attach_exec(
            self.args,
            ["/system/bin/am", "force-stop", package],
            unfreeze_if_frozen=True)

def set_permissions(args, perm_list=None, mode="777"):
    def chmod(path, mode):
        if os.path.exists(path):
            command = ["chmod", mode, "-R", path]
            tools.helpers.run.user(args, command, check=False)

    # Nodes list
    if not perm_list:
        perm_list = [
            "/dev/ashmem",

            # sw_sync for HWC
            "/dev/sw_sync",
            "/sys/kernel/debug/sync/sw_sync",

            # Media
            "/dev/Vcodec",
            "/dev/MTK_SMI",
            "/dev/mdp_sync",
            "/dev/mtk_cmdq",

            # Graphics
            "/dev/graphics",
            "/dev/pvr_sync",
            "/dev/ion",
        ]

        # DRM render nodes
        perm_list.extend(glob.glob("/dev/dri/renderD*"))
        # Framebuffers
        perm_list.extend(glob.glob("/dev/fb*"))
        # Videos
        perm_list.extend(glob.glob("/dev/video*"))
        # DMA-BUF Heaps
        perm_list.extend(glob.glob("/dev/dma_heap/*"))

    for path in perm_list:
        chmod(path, mode)

def start(args):
    mainloop = GLib.MainLoop()

    def sigint_handler(data):
        with suppress(Exception):
            stop(args)
        mainloop.quit()

    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, sigint_handler, None)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, sigint_handler, None)

    # A fresh install: set Android up before answering anyone (auto_init).
    actions.initializer.auto_init(args)

    initializer = actions.initializer.DbusInitializer(mainloop, dbus.SystemBus(), '/Initializer', args)
    _container_manager = DbusContainerManager(mainloop, dbus.SystemBus(), '/ContainerManager', args)

    try:
        _name = dbus.service.BusName("id.waydro.Container", dbus.SystemBus(), do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        logging.error("Container service is already running")
        return

    mainloop.run()

    if initializer.worker_thread is not None:
        initializer.worker_thread.kill()
        initializer.worker_thread.join()

prepared_drivers = False
def prepare_drivers_once(args):
    global prepared_drivers
    if prepared_drivers:
        return

    # Load binder and ashmem drivers
    cfg = tools.config.load(args)
    if cfg["waydroid"]["vendor_type"] == "MAINLINE":
        if helpers.drivers.probeBinderDriver(args) != 0:
            logging.error("Failed to load Binder driver")
        helpers.drivers.probeAshmemDriver(args)
    helpers.drivers.loadBinderNodes(args)
    set_permissions(args, [
        "/dev/" + args.BINDER_DRIVER,
        "/dev/" + args.VNDBINDER_DRIVER,
        "/dev/" + args.HWBINDER_DRIVER
    ], "666")
    prepared_drivers = True

def do_start(args, session):
    if not actions.initializer.is_initialized(args):
        raise RuntimeError("Waydroid is not initialized")

    if "session" in args:
        if tools.cella.session_process_alive(args.session):
            raise RuntimeError("Already tracking a session")
        logging.warning("Session %s is gone without stopping; stopping its container first",
                        args.session.get("pid", "?"))
        stop(args, quit_session=False)
        if "session" in args:
            del args.session

    prepare_drivers_once(args)

    if tools.cella.tools_config_stale(
            tools.config.defaults["lxc"] + "/waydroid/config",
            tools.config.tools_src + "/data/scripts/waydroid-post-stop.sh",
            args.work + "/waydroid_base.prop", tools.config.version):
        logging.info("The container config is from other tools: rewriting it")
        actions.upgrader.refresh_config(args)

    logging.info("Starting up container for a new session")

    # Networking
    command = [tools.config.tools_src +
               "/data/scripts/waydroid-net.sh", "start"]
    tools.helpers.run.user(args, command)

    # Sensors
    if which("waydroid-sensord"):
        tools.helpers.run.user(
            args, ["waydroid-sensord", "/dev/" + args.HWBINDER_DRIVER], output="background")

    # Cgroup hacks
    if which("start"):
        command = ["start", "cgroup-lite"]
        tools.helpers.run.user(args, command, check=False)

    # Keep schedtune around in case nesting is supported
    if os.path.ismount("/sys/fs/cgroup/schedtune"):
        try:
            os.mkdir("/sys/fs/cgroup/schedtune/probe0")
            os.mkdir("/sys/fs/cgroup/schedtune/probe0/probe1")
        except OSError:
            command = ["umount", "-l", "/sys/fs/cgroup/schedtune"]
            tools.helpers.run.user(args, command, check=False)
        finally:
            if os.path.exists("/sys/fs/cgroup/schedtune/probe0/probe1"):
                os.rmdir("/sys/fs/cgroup/schedtune/probe0/probe1")
            if os.path.exists("/sys/fs/cgroup/schedtune/probe0"):
                os.rmdir("/sys/fs/cgroup/schedtune/probe0")

    #TODO: remove NFC hacks
    if which("stop"):
        command = ["stop", "nfcd"]
        tools.helpers.run.user(args, command, check=False)
    elif which("systemctl") and (tools.helpers.run.user(args, ["systemctl", "is-active", "-q", "nfcd"], check=False) == 0):
        command = ["systemctl", "stop", "nfcd"]
        tools.helpers.run.user(args, command, check=False)

    # Set permissions
    set_permissions(args)

    # Create session-specific LXC config file
    helpers.lxc.generate_session_lxc_config(args, session)
    # Backwards compatibility
    with open(tools.config.defaults["lxc"] + "/waydroid/config") as f:
        if "config_session" not in f.read():
            helpers.mount.bind(args, session["waydroid_data"],
                               tools.config.defaults["data"])

    # Mount rootfs
    cfg = tools.config.load(args)
    tools.actions.store_manager.prepare_overlay(args)
    helpers.images.mount_rootfs(args, cfg["waydroid"]["images_path"], session)
    save_android_info(tools.config.defaults["rootfs"])
    tools.actions.store_manager.container_started(session)

    helpers.protocol.set_aidl_version(args)

    helpers.lxc.start(args)
    services.hardware_manager.start(args)

    session["pid_starttime"] = tools.cella.process_start_time(session["pid"]) or ""
    args.session = session

def stop(args, quit_session=True):
    if not actions.initializer.is_initialized(args):
        raise RuntimeError("Waydroid is not initialized")

    logging.info("Stopping container")

    try:
        services.hardware_manager.stop(args)
        status = helpers.lxc.status(args)
        if status == "FROZEN":
            # Android's idle suspend freezes the container; thaw it so its processes can exit.
            helpers.lxc.unfreeze(args)
        if status != "STOPPED":
            helpers.lxc.stop(args)
            while helpers.lxc.status(args) != "STOPPED":
                pass

        # Networking
        command = [tools.config.tools_src +
                   "/data/scripts/waydroid-net.sh", "stop"]
        tools.helpers.run.user(args, command, check=False)

        #TODO: remove NFC hacks
        if which("start"):
            command = ["start", "nfcd"]
            tools.helpers.run.user(args, command, check=False)
        elif which("systemctl") and (tools.helpers.run.user(args, ["systemctl", "is-enabled", "-q", "nfcd"], check=False) == 0):
            command = ["systemctl", "start", "nfcd"]
            tools.helpers.run.user(args, command, check=False)

        # Sensors
        if which("waydroid-sensord"):
            command = ["pidof", "waydroid-sensord"]
            pid = tools.helpers.run.user(args, command, check=False, output_return=True).strip()
            if pid:
                command = ["kill", "-9", pid]
                tools.helpers.run.user(args, command, check=False)

        # Umount rootfs
        helpers.images.umount_rootfs(args)

        # Backwards compatibility
        with suppress(Exception):
            helpers.mount.umount_all(args, tools.config.defaults["data"])

        if "session" in args:
            # Signal the pid only while it is still the session: a stale number may belong to
            # another process by now, and SIGUSR1 would end that one.
            if quit_session and tools.cella.session_process_alive(args.session):
                logging.info("Terminating session because the container was stopped")
                with suppress(OSError):
                    os.kill(int(args.session["pid"]), signal.SIGUSR1)
            del args.session
    except Exception as e:
        logging.debug("Error while stopping container: %s", e)

def restart(args):
    status = helpers.lxc.status(args)
    if status == "RUNNING":
        helpers.lxc.stop(args)
        helpers.lxc.start(args)
    else:
        logging.error("WayDroid container is {}".format(status))

def freeze(args):
    status = helpers.lxc.status(args)
    if status == "RUNNING":
        helpers.lxc.freeze(args)
        while helpers.lxc.status(args) == "RUNNING":
            pass
    else:
        logging.error("WayDroid container is {}".format(status))

def unfreeze(args):
    status = helpers.lxc.status(args)
    if status == "FROZEN":
        helpers.lxc.unfreeze(args)
        while helpers.lxc.status(args) == "FROZEN":
            pass
