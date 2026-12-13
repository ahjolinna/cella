# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""cella setup (cella-setup.service): carry out the setup wizard's choices.

The wizard's page (sfos/wizard) writes the choices under /apps/cella/setup/ and starts this.
cella-boot.service starts it again at each login until it is done.

Android itself needs no network: `cella setup` asks the container service first (tools.main's
ensure_initialized), which sets Android up from the preinstalled images. When the tablet is
offline (the wizard lets the user skip the network), Android is started once right away, so it
and its apps are in the app grid, and only the downloads wait.

The container service installs what the user chose (store_manager): microG's defaults for its
online services, then microG, Aurora Store and F-Droid. Whatever isn't installed is tried again
RETRY_SECONDS later, and the request stays (pending) until all of it is, so cella-boot picks it
up again at the next login. Then it starts Android once (if it isn't running), so the apps show
up in the app grid. Android stops again by itself once it has been idle for a while.

/apps/cella/setup/status tells Settings > cella what it is doing (tools.cella.SETUP_STATUS), and
a notification says so while it waits for a network.
"""
import logging
import subprocess
import time

import dbus

import tools.cella
from tools.helpers import ipc

WAIT_SECONDS = 3 * 3600
POLL_SECONDS = 5
CONTAINER_WAIT_SECONDS = 60
NETWORK_POLL_SECONDS = 30
RETRY_SECONDS = 15 * 60


def _set_status(status):
    subprocess.run(["dconf", "write", tools.cella.SETUP_PATH + "status", "'{}'".format(status)],
                   check=False)


def _notifications():
    return dbus.Interface(dbus.SessionBus().get_object("org.freedesktop.Notifications",
                                                       "/org/freedesktop/Notifications"),
                          "org.freedesktop.Notifications")


def _notify_waiting(names):
    """A notification for the wait; its id goes to dconf, so the next login replaces it."""
    try:
        old = int(tools.cella.parse_gvariant(
            subprocess.run(["dconf", "read", tools.cella.SETUP_PATH + "notification"],
                           capture_output=True, text=True).stdout) or 0)
    except (TypeError, ValueError, OSError):
        old = 0
    try:
        nid = int(_notifications().Notify(
            "cella", dbus.UInt32(old), "", "Android apps",
            tools.cella.setup_waiting_text(names), dbus.Array([], signature="s"),
            dbus.Dictionary({}, signature="sv"), dbus.Int32(-1)))
    except dbus.DBusException as err:
        logging.debug("Notification: %s", err)
        return
    subprocess.run(["dconf", "write", tools.cella.SETUP_PATH + "notification", "uint32 {}".format(nid)],
                   check=False)


def _close_notification():
    out = subprocess.run(["dconf", "read", tools.cella.SETUP_PATH + "notification"],
                         capture_output=True, text=True).stdout
    try:
        nid = int(tools.cella.parse_gvariant(out) or 0)
    except (TypeError, ValueError):
        nid = 0
    if nid:
        try:
            _notifications().CloseNotification(dbus.UInt32(nid))
        except dbus.DBusException as err:
            logging.debug("Notification: %s", err)
    subprocess.run(["dconf", "reset", tools.cella.SETUP_PATH + "notification"], check=False)


def _start_android():
    subprocess.run(["systemctl", "--user", "start", "--no-block", "cella-session.service"],
                   check=False)


def _network_state():
    try:
        manager = dbus.Interface(dbus.SystemBus().get_object("net.connman", "/"),
                                 "net.connman.Manager")
        return str(manager.GetProperties().get("State", ""))
    except dbus.DBusException as err:
        logging.debug("connman: %s", err)
        return ""


def _wait_online(names):
    """Until connman has a connection, however long that takes."""
    if tools.cella.network_up(_network_state()):
        return
    logging.info("Waiting for a network connection")
    _set_status("network")
    _notify_waiting(names)
    while not tools.cella.network_up(_network_state()):
        time.sleep(NETWORK_POLL_SECONDS)
    logging.info("Online")


def _states(container):
    try:
        return container.GetComponents()
    except dbus.DBusException as err:
        logging.info("Container service: %s", err)
        return {}


def _choices():
    # The wizard's dconf writes can land a moment after it starts this unit.
    deadline = time.monotonic() + 10
    while True:
        choices = tools.cella.read_setup()
        if choices["pending"] or time.monotonic() > deadline:
            return choices
        time.sleep(1)


def _container():
    deadline = time.monotonic() + CONTAINER_WAIT_SECONDS
    while True:
        try:
            container = ipc.DBusContainerService()
            container.GetComponents()
            return container
        except dbus.DBusException as err:
            if time.monotonic() > deadline:
                logging.error("cella's container service does not answer: %s", err)
                return None
            time.sleep(2)


def _wait(container, names):
    if not names:
        return
    deadline = time.monotonic() + WAIT_SECONDS
    while names and time.monotonic() < deadline:
        try:
            states = container.GetComponents()
        except dbus.DBusException as err:
            logging.info("Waiting for the container service: %s", err)
            states = {}
        busy = [n for n in names if str(states.get(n, {}).get("state", "working")) == "working"]
        if not busy:
            for name in names:
                message = str(states.get(name, {}).get("message", ""))
                if message:
                    logging.error("%s: %s", name, message)
            return
        time.sleep(POLL_SECONDS)
    logging.error("Setup did not finish in time: %s", ", ".join(names))


def setup(args):
    choices = _choices()
    if not choices["pending"]:
        logging.info("No setup waits")
        return
    requests = tools.cella.setup_requests(choices)
    wanted = [request[1] for request in requests if request[0] == "component"]
    if wanted and not tools.cella.network_up(_network_state()):
        # Offline: Android (already set up, see above) now, the downloads later.
        logging.info("Offline: starting Android now; %s once online", ", ".join(wanted))
        _start_android()
    services_done = False
    while True:
        if wanted:
            _wait_online(wanted)
        _set_status("installing")
        container = _container()
        if container is None:
            _set_status("")
            return  # pending stays: the next login tries again
        for request in requests:
            if request[0] != "services" or services_done:
                continue
            try:
                container.SetMicrogServices(
                    dbus.Boolean(request[1]),
                    dbus.Array([name for name, on in request[2].items() if on], signature="s"))
                services_done = True
            except dbus.DBusException as err:
                logging.error("Setup services: %s", err.get_dbus_message())
        names = tools.cella.setup_missing(_states(container), wanted)
        for name in list(names):
            try:
                container.SetComponent(name, dbus.Boolean(True))
            except dbus.DBusException as err:
                logging.error("Setup %s: %s", name, err.get_dbus_message())
                names.remove(name)
        _wait(container, names)
        missing = tools.cella.setup_missing(_states(container), wanted)
        if not missing and (services_done or not any(r[0] == "services" for r in requests)):
            break
        logging.warning("Not set up yet: %s; trying again in %d minutes",
                        ", ".join(missing) or "microG's services", RETRY_SECONDS // 60)
        _set_status("retry")
        time.sleep(RETRY_SECONDS)
    subprocess.run(["dconf", "write", tools.cella.SETUP_PATH + "pending", "false"], check=False)
    _set_status("")
    _close_notification()
    # Already running (started offline, or by the user): what was installed counts from
    # Android's next start, and Settings > cella says so.
    logging.info("Setup done; starting Android once")
    _start_android()
