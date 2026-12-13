# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""cella setup (cella-setup.service): carry out the setup wizard's choices.

The wizard's page (sfos/wizard) writes the choices under /apps/cella/setup/ and starts this.
cella-boot.service starts it again at each login until it is done.

The container service installs what the user chose (store_manager): microG's defaults for its
online services, then microG, Aurora Store and F-Droid. This waits for a network first: the wizard
lets the user skip it. Whatever isn't installed is tried again RETRY_SECONDS later, and the
request stays (pending) until all of it is, so cella-boot picks it up again at the next login.
Then it starts Android once, so the apps show up in the app grid. Android stops again by itself
once it has been idle for a while.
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


def _network_state():
    try:
        manager = dbus.Interface(dbus.SystemBus().get_object("net.connman", "/"),
                                 "net.connman.Manager")
        return str(manager.GetProperties().get("State", ""))
    except dbus.DBusException as err:
        logging.debug("connman: %s", err)
        return ""


def _wait_online():
    """Until connman has a connection, however long that takes."""
    if tools.cella.network_up(_network_state()):
        return
    logging.info("Waiting for a network connection")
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
    services_done = False
    while True:
        if wanted:
            _wait_online()
        container = _container()
        if container is None:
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
        time.sleep(RETRY_SECONDS)
    subprocess.run(["dconf", "write", tools.cella.SETUP_PATH + "pending", "false"], check=False)
    logging.info("Setup done; starting Android once")
    subprocess.run(["systemctl", "--user", "start", "--no-block", "cella-session.service"],
                   check=False)
