# Copyright 2021 Erfan Abdi
# SPDX-License-Identifier: GPL-3.0-or-later
import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
import tools.cella
import tools.config
import tools.helpers.props
import tools.helpers.ipc
from tools.interfaces import IPlatform
from tools.interfaces import IStatusBarService
import dbus
from gi.repository import GLib

def _install_now(args):
    cm = tools.helpers.ipc.DBusContainerService()
    session = cm.GetSession()
    thaw = cm.Unfreeze() if session["state"] == "FROZEN" else None

    tmp_dir = tools.config.session_defaults["waydroid_data"] + "/waydroid_tmp"
    os.makedirs(tmp_dir, exist_ok=True)
    # A name of its own: two installs at once overwrote and removed each other's copy.
    fd, copy = tempfile.mkstemp(prefix="install-", suffix=".apk", dir=tmp_dir)
    try:
        with os.fdopen(fd, "wb") as out, open(args.PACKAGE, "rb") as source:
            shutil.copyfileobj(source, out)
        os.chmod(copy, 0o644)  # Android's package manager reads it as another user
        platformService = IPlatform.get_service(args)
        if platformService:
            platformService.installApp("/data/waydroid_tmp/" + os.path.basename(copy))
        else:
            logging.error("Failed to access IPlatform service")
    finally:
        os.remove(copy)

    if thaw is not None:
        cm.RefreezeAfter(thaw)

def _desktop_entries():
    apps_dir = Path(tools.config.session_defaults["xdg_data_home"]) / "applications"
    try:
        return {p.name: p.stat().st_mtime_ns for p in apps_dir.glob("waydroid.*.desktop")}
    except OSError:
        return {}

def install(args):
    if not os.path.isfile(args.PACKAGE):
        logging.error("Apk not found: {}".format(args.PACKAGE))
        return
    try:
        tools.helpers.ipc.DBusSessionService()
    except dbus.DBusException:
        logging.info("Starting cella to install")

        def install_then_stop():
            # The launcher entry is written when Android reports the new package
            # (packageStateChanged), which this process handles only after this callback returns.
            # Stopping right away lost it: wait for a new or changed entry, at most 15 s.
            before = _desktop_entries()
            try:
                _install_now(args)
            except Exception:
                tools.actions.session_manager.stop_own(args)
                raise
            if not tools.actions.session_manager.owns_session():
                return  # another process started the session meanwhile: it stays
            deadline = time.monotonic() + 15

            def stop_when_listed():
                if _desktop_entries() == before and time.monotonic() < deadline:
                    return True
                tools.actions.session_manager.stop(args)
                return False

            GLib.timeout_add(500, stop_when_listed)

        # background=True asks the guest not to open the Lineage shell on boot.
        tools.actions.session_manager.start(args, install_then_stop, background=True)
        return
    # A session that is still booting has its bus name already, but no Android to install in.
    if not tools.actions.session_manager.wait_ready():
        logging.error("The cella session did not get ready")
        return
    _install_now(args)

def _remove_now(args):
    cm = tools.helpers.ipc.DBusContainerService()
    session = cm.GetSession()
    thaw = cm.Unfreeze() if session["state"] == "FROZEN" else None
    try:
        # The container manager runs pm as root: the guest's IPlatform.removeApp is refused for
        # apps another store installed (container_manager.RemoveApp).
        if not cm.RemoveApp(args.PACKAGE, timeout=120):
            logging.error("Failed to uninstall package: {}".format(args.PACKAGE))
    except dbus.DBusException as e:
        logging.error("Could not uninstall {}: {}".format(args.PACKAGE, e.get_dbus_message()))
    finally:
        if thaw is not None:
            cm.RefreezeAfter(thaw)

def remove(args):
    # The launcher's uninstall (sfos/launcher) runs this through cella-remove@<package>.service,
    # also when Android isn't running: then it starts, removes the app and stops again.
    try:
        tools.helpers.ipc.DBusSessionService()
    except dbus.DBusException:
        logging.info("Starting cella to uninstall")

        def remove_then_stop():
            # As in install(): the launcher entry goes when Android reports the removal, which
            # this process handles after this callback. Stop when it's gone, at most in 15 s.
            entry = "waydroid.{}.desktop".format(args.PACKAGE)
            try:
                _remove_now(args)
            except Exception:
                tools.actions.session_manager.stop_own(args)
                raise
            if not tools.actions.session_manager.owns_session():
                return  # another process started the session meanwhile: it stays
            deadline = time.monotonic() + 15

            def stop_when_gone():
                if entry in _desktop_entries() and time.monotonic() < deadline:
                    return True
                tools.actions.session_manager.stop(args)
                return False

            GLib.timeout_add(500, stop_when_gone)

        tools.actions.session_manager.start(args, remove_then_stop, background=True)
        return
    if not tools.actions.session_manager.wait_ready():
        logging.error("The cella session did not get ready")
        return
    try:
        _remove_now(args)
    except dbus.DBusException:
        logging.error("The cella session stopped")

def maybeLaunchLater(args, launchNow):
    try:
        tools.helpers.ipc.DBusSessionService()
    except dbus.DBusException:
        logging.info("Starting cella session")
        tools.actions.session_manager.start(args, launchNow, background=True)
        return
    # A session that is still booting has its bus name already, but no Android to launch in.
    if not tools.actions.session_manager.wait_ready():
        logging.error("The cella session did not get ready")
        return
    try:
        tools.helpers.ipc.DBusContainerService().Unfreeze()
    except Exception:
        logging.error("Failed to unfreeze container. Trying to launch anyways...")
    launchNow()

def _systemctl_user(*argv, timeout=30):
    try:
        # Not list(argv): this module's list() is the `cella list` command.
        return subprocess.run(["systemctl", "--user", *argv], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as err:
        logging.info("systemctl --user {}: {}".format(" ".join(argv), err))
        return None

def _start_session_unit():
    """Start the session's user unit (tools.cella.SESSION_UNIT). False: no user manager or unit."""
    result = _systemctl_user("start", "--no-block", tools.cella.SESSION_UNIT)
    if result is None:
        return False
    if result.returncode != 0:
        logging.info("Could not start {}: {}".format(
            tools.cella.SESSION_UNIT, result.stderr.decode(errors="replace").strip()))
        return False
    return True

def _wait_for_session(timeout=30):
    """Wait until the unit's session has its bus name. False if the unit stops first."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            tools.helpers.ipc.DBusSessionService()
            return True
        except dbus.DBusException:
            pass
        result = _systemctl_user("is-active", tools.cella.SESSION_UNIT, timeout=10)
        state = result.stdout.decode(errors="replace").strip() if result else ""
        if state not in ("active", "activating", "reloading"):
            logging.error("The cella session stopped ({})".format(state or "unknown"))
            return False
        time.sleep(0.25)
    logging.error("The cella session did not start within {} s".format(timeout))
    return False

def _wait_until_open(package, timeout=30):
    """Stay until package is in front, so the launcher shows the launch as in progress."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if tools.helpers.ipc.DBusContainerService().AppAlive(package):
                return
        except dbus.DBusException:
            return
        time.sleep(0.5)

def launch(args):
    if not tools.cella.valid_package(args.PACKAGE):
        logging.error("Not a package name: {}".format(args.PACKAGE))
        return
    justLaunch = _launcher(args)
    try:
        tools.helpers.ipc.DBusSessionService()
    except dbus.DBusException:
        if not _start_session_unit():
            # No systemd user manager: host the session in this process, as before.
            maybeLaunchLater(args, justLaunch)
            return
        logging.info("Starting cella session")
        if not _wait_for_session():
            return
    # maybeLaunchLater waits until Android's user is unlocked in a session that is still booting.
    maybeLaunchLater(args, justLaunch)
    _wait_until_open(args.PACKAGE)

def host_session(args):
    """cella session [--launch PACKAGE]: the session's own process (SESSION_UNIT runs it)."""
    if args.PACKAGE and not tools.cella.valid_package(args.PACKAGE):
        logging.error("Not a package name: {}".format(args.PACKAGE))
        return
    justLaunch = _launcher(args) if args.PACKAGE else None
    try:
        tools.helpers.ipc.DBusSessionService()
    except dbus.DBusException:
        tools.actions.session_manager.start(args, justLaunch, background=True)
        return
    # A session runs already (started another way meanwhile): open the app in it.
    if justLaunch:
        maybeLaunchLater(args, justLaunch)

def _launcher(args):
    def justLaunch():
        platformService = IPlatform.get_service(args)
        if not platformService:
            logging.error("Failed to access IPlatform service")
            tools.actions.session_manager.stop_own(args)
            return
        platformService.setprop("waydroid.active_apps", args.PACKAGE)
        platformService.setprop("persist.waydroid.multi_windows",
                                "true" if tools.cella.multi_windows() else "false")
        # Android saves persist.* props and its saved value outranks the boot props: keep it the
        # user's choice. It applies at Android's next boot.
        platformService.setprop("persist.waydroid.forward_notifications",
                                tools.cella.forward_notifications_prop())
        action = tools.cella.launch_action(args.PACKAGE)
        if action:
            platformService.launchIntent(action, "")
        else:
            platformService.launchApp(args.PACKAGE)
        platformService.settingsPutString(2, "policy_control", "immersive.full=*")
        tools.actions.session_manager.request_foreground(args.PACKAGE)
    return justLaunch

def list(args):
    try:
        tools.helpers.ipc.DBusSessionService()

        cm = tools.helpers.ipc.DBusContainerService()
        session = cm.GetSession()
        thaw = cm.Unfreeze() if session["state"] == "FROZEN" else None

        platformService = IPlatform.get_service(args)
        if platformService:
            appsList = platformService.getAppsInfo()
            for app in appsList:
                print("Name: " + app["name"])
                print("packageName: " + app["packageName"])
                print("categories:")
                for cat in app["categories"]:
                    print("\t" + cat)
        else:
            logging.error("Failed to access IPlatform service")

        if thaw is not None:
            cm.RefreezeAfter(thaw)
    except dbus.DBusException:
        logging.error("WayDroid session is stopped")

def showFullUI(args):
    def justShow():
        platformService = IPlatform.get_service(args)
        if platformService:
            platformService.setprop("waydroid.active_apps", "Waydroid")
            platformService.settingsPutString(2, "policy_control", "null*")
            # HACK: Refresh display contents
            statusBarService = IStatusBarService.get_service(args)
            if statusBarService:
                statusBarService.expand()
                time.sleep(0.5)
                statusBarService.collapse()
        else:
            logging.error("Failed to access IPlatform service")
    maybeLaunchLater(args, justShow)

def intent(args):
    def justLaunch():
        platformService = IPlatform.get_service(args)
        if platformService:
            ret = platformService.launchIntent(args.ACTION, args.URI)
            if ret == "":
                return
            pkg = ret if ret != "android" else "Waydroid"
            platformService.setprop("waydroid.active_apps", pkg)
            multiwin = platformService.getprop(
                "persist.waydroid.multi_windows", "false")
            if multiwin == "false":
                platformService.settingsPutString(
                    2, "policy_control", "immersive.status=*")
            else:
                platformService.settingsPutString(
                    2, "policy_control", "immersive.full=*")
        else:
            logging.error("Failed to access IPlatform service")
    maybeLaunchLater(args, justLaunch)
