# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""cella setup (cella-setup.service): carry out the setup wizard's choices.

The wizard's page (sfos/wizard) writes the choices under /apps/cella/setup/ and starts this.
cella-boot.service starts it again at each login until it is done.

The container service installs what the user chose (store_manager): microG's defaults for its
online services, then microG, Aurora Store and F-Droid. This waits for that, network waits
included. Then it starts Android once, so the apps show up in the app grid. Android stops again
by itself once it has been idle for a while.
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
    container = _container()
    if container is None:
        return  # pending stays: the next login tries again
    names = []
    for request in tools.cella.setup_requests(choices):
        try:
            if request[0] == "services":
                container.SetMicrogServices(
                    dbus.Boolean(request[1]),
                    dbus.Array([name for name, on in request[2].items() if on], signature="s"))
            else:
                container.SetComponent(request[1], dbus.Boolean(True))
                names.append(request[1])
        except dbus.DBusException as err:
            logging.error("Setup %s: %s", request[0] if request[0] == "services" else request[1],
                          err.get_dbus_message())
    _wait(container, names)
    subprocess.run(["dconf", "write", tools.cella.SETUP_PATH + "pending", "false"], check=False)
    logging.info("Setup done; starting Android once")
    subprocess.run(["systemctl", "--user", "start", "--no-block", "cella-session.service"],
                   check=False)
