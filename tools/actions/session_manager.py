# Copyright 2021 Erfan Abdi
# SPDX-License-Identifier: GPL-3.0-or-later
import logging
import os
import signal
import sys
import time
import tools.cella
import tools.config
import tools.helpers.ipc
from tools import services
import dbus
import dbus.service
import dbus.exceptions
from gi.repository import GLib
import copy

# Set when launch runs before the session object is on the bus.
foreground_request = None
# This process's session object, and whether this process owns the session's bus name. A process
# must not call its own bus name synchronously: the call can't be answered while it blocks, and
# it failed after D-Bus's 25 s timeout ("Introspect error ... NoReply") at every launch that
# started the session.
_manager = None
_owns_session = False
# Android's user is unlocked in this process's session (IsReady).
_ready = False

def request_foreground(package):
    global foreground_request
    foreground_request = package
    if _manager is not None:
        _manager._arm(package)
        return
    if _owns_session:
        # The session object is not on the bus yet. Its __init__ picks up foreground_request.
        return
    try:
        tools.helpers.ipc.DBusSessionService().SetForeground(package)
    except dbus.DBusException:
        pass

class DbusSessionManager(dbus.service.Object):
    def __init__(self, looper, bus, object_path, args):
        self.args = args
        self.looper = looper
        self.package = None
        self.seen = False
        self.misses = 0
        self.armed_at = 0
        self.watch_id = None
        self.idle_id = None
        self.idle_seconds = 0
        # Commands using the session (install, remove): D-Bus name -> watch for its exit.
        self.jobs = {}
        self.bus = bus
        dbus.service.Object.__init__(self, bus, object_path)
        global _manager
        _manager = self
        if foreground_request:
            self._arm(foreground_request)

    @dbus.service.method("id.waydro.SessionManager", in_signature='', out_signature='')
    def Stop(self):
        do_stop(self.args, self.looper)
        stop_container(quit_session=False)

    @dbus.service.method("id.waydro.SessionManager", in_signature='s', out_signature='')
    def SetForeground(self, package):
        self._arm(package)

    @dbus.service.method("id.waydro.SessionManager", in_signature='', out_signature='b')
    def IsReady(self):
        return _ready

    @dbus.service.method("id.waydro.SessionManager", in_signature='', out_signature='',
                         sender_keyword="sender")
    def Busy(self, sender):
        """A command (install, remove) uses the session: no idle stop until it calls Idle or
        exits. Several may use it at once; after the last one the session idles (_idle)."""
        if sender in self.jobs:
            return
        if self.idle_id is not None:
            GLib.source_remove(self.idle_id)
            self.idle_id = None
        # Called at once with the current owner, and with "" when the command exits.
        self.jobs[sender] = self.bus.watch_name_owner(
            sender, lambda owner, name=sender: owner or GLib.idle_add(self._job_done, name))

    @dbus.service.method("id.waydro.SessionManager", in_signature='', out_signature='',
                         sender_keyword="sender")
    def Idle(self, sender):
        self._job_done(sender)

    def _job_done(self, name):
        watch = self.jobs.pop(name, None)
        if watch is not None:
            watch.cancel()
            self._idle()
        return False  # also a GLib source

    def _arm(self, package):
        global foreground_request
        if not tools.cella.valid_package(package):
            logging.error("Not a package name: {}".format(package))
            return
        # The app opened before stays open, with its card: each Android app has one.
        foreground_request = package
        if self.idle_id is not None:
            GLib.source_remove(self.idle_id)
            self.idle_id = None
            logging.info("Opening {} in the idle session".format(package))
        self.package = package
        self.seen = False
        self.misses = 0
        self.armed_at = time.monotonic()
        if self.watch_id is None:
            self.watch_id = GLib.timeout_add_seconds(tools.cella.WATCH_SECONDS, self._watch)

    def _watch(self):
        package = self.package
        if not package:
            self.watch_id = None
            return False
        alive = False
        try:
            container = tools.helpers.ipc.DBusContainerService()
            try:
                # Any app: the one opened last may be closed while others are open.
                alive = bool(container.AnyAppOpen())
            except dbus.DBusException as err:
                if err.get_dbus_name() != "org.freedesktop.DBus.Error.UnknownMethod":
                    raise
                # A container service from before AnyAppOpen (not restarted since an update).
                alive = bool(container.AppAlive(package))
        except dbus.DBusException:
            alive = False
        seen, misses, action = tools.cella.watch_tick(
            self.seen, self.misses, time.monotonic() - self.armed_at, alive)
        self.seen = seen
        self.misses = misses
        if action == "stop":
            self.package = None
            self.watch_id = None
            logging.info("No Android app is open ({} was the last opened)".format(package))
            self._idle()
            return False
        return True

    def _idle(self):
        """No app open and no command using the session: keep Android for keep_running s (the
        countdown), until stopped, or stop now. An app or a command still using it decides later."""
        if self.package is not None or self.jobs or self.idle_id is not None:
            return
        # Read now: a change in Settings applies the next time the session idles.
        idle = tools.cella.idle_seconds(tools.cella.read_setting("keep_running"),
                                        tools.cella.read_setting("start_at_boot"))
        if idle is None:
            logging.info("Nothing open: keeping Android until it is stopped")
        elif idle > 0:
            logging.info("Nothing open: keeping Android for {} s".format(idle))
            self.idle_seconds = idle
            self.idle_id = GLib.timeout_add_seconds(idle, self._idle_stop)
        else:
            logging.info("Nothing open: stopping the session")
            do_stop(self.args, self.looper)
            stop_container(quit_session=False)

    def _idle_stop(self):
        self.idle_id = None
        logging.info("No app opened for {} s: stopping the session".format(self.idle_seconds))
        do_stop(self.args, self.looper)
        stop_container(quit_session=False)
        return False

def handle_disconnect(args, looper):
    do_stop(args, looper)
    stop_container(quit_session=False)

def service(args, looper):
    bus = dbus.SessionBus()
    bus.set_exit_on_disconnect(False)
    bus.add_signal_receiver(lambda: handle_disconnect(args, looper),
                            signal_name='Disconnected',
                            dbus_interface='org.freedesktop.DBus.Local')
    _session_manager = DbusSessionManager(looper, dbus.SessionBus(), '/SessionManager', args)
    looper.run()

def start(args, unlocked_cb=None, background=True):
    try:
        _name = dbus.service.BusName("id.waydro.Session", dbus.SessionBus(), do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        # Another process runs the session, and it may still be booting Android: the callback
        # waits for it. It must leave that session running (stop_own).
        if not unlocked_cb:
            logging.error("Session is already running")
        elif wait_ready():
            unlocked_cb()
        else:
            logging.error("The cella session did not get ready")
        return
    global _owns_session
    _owns_session = True

    session = copy.copy(tools.config.session_defaults)

    # TODO: also support WAYLAND_SOCKET?
    wayland_display = session["wayland_display"]
    if wayland_display == "None" or not wayland_display:
        logging.warning('WAYLAND_DISPLAY is not set, defaulting to "wayland-0"')
        wayland_display = session["wayland_display"] = "wayland-0"

    if os.path.isabs(wayland_display):
        wayland_socket_path = wayland_display
    else:
        xdg_runtime_dir = session["xdg_runtime_dir"]
        if xdg_runtime_dir == "None" or not xdg_runtime_dir:
            logging.error("XDG_RUNTIME_DIR is not set; please don't start a Waydroid session with 'sudo'!")
            sys.exit(1)
        wayland_socket_path = os.path.join(xdg_runtime_dir, wayland_display)
    if not os.path.exists(wayland_socket_path):
        logging.error(f"Wayland socket '{wayland_socket_path}' doesn't exist; are you running a Wayland compositor?")
        sys.exit(1)

    waydroid_data = session["waydroid_data"]
    if not os.path.isdir(waydroid_data):
        os.makedirs(waydroid_data)

    dpi = tools.helpers.props.host_get(args, "ro.sf.lcd_density")
    if dpi == "":
        dpi = os.getenv("GRID_UNIT_PX")
        if dpi is not None:
            dpi = str(int(dpi) * 20)
        else:
            dpi = "0"
    session["lcd_density"] = dpi

    session["background_start"] = "true" if background else "false"
    # Android's WayDroidService forwards notifications only when this is set at its boot.
    session["forward_notifications"] = tools.cella.forward_notifications_prop()
    # Live or picture covers, at Android's boot; user_manager follows changes.
    session["live_covers"] = tools.cella.live_covers_prop()

    mainloop = GLib.MainLoop()

    def sigint_handler(data):
        do_stop(args, mainloop)
        stop_container(quit_session=False)

    def sigusr_handler(data):
        do_stop(args, mainloop)

    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGHUP, sigint_handler, None)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, sigint_handler, None)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, sigint_handler, None)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGUSR1, sigusr_handler, None)
    # Before Start: the container's mounts are made from the session.
    services.audio_manager.start(args, session)
    try:
        tools.helpers.ipc.DBusContainerService().Start(session)
    except dbus.DBusException as e:
        logging.debug(e)
        if e.get_dbus_name().startswith("org.freedesktop.DBus.Python"):
            logging.error(e.get_dbus_message().splitlines()[-1])
        else:
            logging.error("WayDroid container is not listening")
        services.audio_manager.stop(args)
        # Non-zero, so cella-session.service shows the failure.
        sys.exit(1)

    def on_unlocked():
        global _ready
        _ready = True
        if unlocked_cb:
            unlocked_cb()

    services.user_manager.start(args, session, on_unlocked)
    services.clipboard_manager.start(args)
    services.notification_manager.start(args, session)
    services.keyboard_manager.start(args)
    service(args, mainloop)

def wait_ready(timeout=90):
    """Wait until the running session (another process's) has Android's user unlocked."""
    if _owns_session:
        return _ready
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if bool(tools.helpers.ipc.DBusSessionService().IsReady()):
                return True
        except dbus.DBusException:
            # The session owns its bus name while Android boots, but exports /SessionManager only
            # once it runs: until then IsReady is an UnknownMethod.
            pass
        time.sleep(0.5)
    return False

def do_stop(args, looper):
    services.user_manager.stop(args)
    services.clipboard_manager.stop(args)
    services.notification_manager.stop(args)
    services.keyboard_manager.stop(args)
    services.audio_manager.stop(args)
    looper.quit()

def stop(args):
    if _owns_session:
        # Called in the session's own process (an install or a launch that started the session).
        # Calling our own bus name would wait 25 s for NoReply (see _manager), and it blocked the
        # binder callbacks meanwhile. Stop from the main loop once the current callback returns.
        GLib.idle_add(_stop_own_session)
        return
    try:
        tools.helpers.ipc.DBusSessionService().Stop()
    except dbus.DBusException:
        stop_container(quit_session=True)

def owns_session():
    """True in the process that runs the session (it holds the bus name id.waydro.Session)."""
    return _owns_session

def stop_own(args):
    """Stop the session only if this process runs it. For callbacks of a command that started
    the session: when another process won that race, the session is that process's."""
    if _owns_session:
        stop(args)

def _stop_own_session():
    if _manager is not None:
        do_stop(_manager.args, _manager.looper)
    stop_container(quit_session=False)
    return False

def stop_container(quit_session):
    try:
        tools.helpers.ipc.DBusContainerService().Stop(quit_session)
    except dbus.DBusException:
        pass
