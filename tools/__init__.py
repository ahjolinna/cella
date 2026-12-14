# Copyright 2021 Oliver Smith
# SPDX-License-Identifier: GPL-3.0-or-later
# PYTHON_ARGCOMPLETE_OK
import sys
import logging
import os
import traceback
import dbus.mainloop.glib
import dbus
import dbus.exceptions

# GLib 2.80 moved the Unix signal API to GLibUnix. PyGObject builds without the
# compatibility override (Sailfish OS 5.3: GLib 2.88, PyGObject 3.50) then have no
# GLib.unix_signal_add. GLibUnix.signal_add takes the same arguments.
from gi.repository import GLib
if not hasattr(GLib, "unix_signal_add"):
    import gi
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix
    GLib.unix_signal_add = GLibUnix.signal_add

from . import actions
from . import config
from . import helpers
from .helpers import logging as tools_logging

def prep_args(args):
    args.cache = {}
    args.work = config.defaults["work"]
    args.config = args.work + "/waydroid.cfg"
    args.log = args.work + "/waydroid.log"
    args.sudo_timer = True
    args.timeout = 1800

def main():
    def actionNeedRoot(action):
        if os.geteuid() != 0:
            raise RuntimeError(
                "Action \"{}\" needs root access".format(action))

    # Wrap everything to display nice error messages
    args = None
    try:
        # Parse arguments, set up logging
        args = helpers.arguments()
        prep_args(args)

        if os.geteuid() == 0:
            if not os.path.exists(args.work):
                os.mkdir(args.work)
        elif not os.path.exists(args.log):
            args.log = "/tmp/tools.log"

        tools_logging.init(args)

        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        dbus.mainloop.glib.threads_init()

        # A fresh install has the images but no configuration: the container service sets
        # Android up from them (ensure_initialized).
        if args.action not in ("init", "container", "log") and \
                not actions.initializer.ensure_initialized(args):
            print('cella is not initialized, run "cella init" as root')
            return 0

        if args.action == "init":
            if args.client:
                actions.remote_init_client(args)
            else:
                actionNeedRoot(args.action)
                actions.init(args)
        elif args.action == "install":
            actions.app_manager.install(args)
        elif args.action == "launch":
            actions.app_manager.launch(args)
        elif args.action == "remove":
            actions.app_manager.remove(args)
        elif args.action == "session":
            actions.app_manager.host_session(args)
        elif args.action == "stop":
            actions.session_manager.stop(args)
        elif args.action == "setup":
            actions.setup_manager.setup(args)
        elif args.action == "container":
            actionNeedRoot(args.action)
            if args.subaction == "start":
                actions.container_manager.start(args)
            elif args.subaction == "stop":
                actions.container_manager.stop(args)
            elif args.subaction == "restart":
                actions.container_manager.restart(args)
            elif args.subaction == "freeze":
                actions.container_manager.freeze(args)
            elif args.subaction == "unfreeze":
                actions.container_manager.unfreeze(args)
            else:
                logging.info("Run cella container -h for usage information.")
        elif args.action == "status":
            actions.status.print_status(args)
        elif args.action == "log":
            if args.clear_log:
                helpers.run.user(args, ["truncate", "-s", "0", args.log])
            try:
                helpers.run.user(
                    args, ["tail", "-n", args.lines, "-F", args.log], output="tui")
            except KeyboardInterrupt:
                pass
        else:
            logging.info("Run cella -h for usage information.")

        #logging.info("Done")

    except KeyboardInterrupt:
        print("\nAborted.")
        return 1
    except Exception as e:
        # Dump log to stdout when args (and therefore logging) init failed
        if not args:
            logging.getLogger().setLevel(logging.DEBUG)

        logging.info("ERROR: " + str(e))
        logging.info("See also: <https://github.com/waydroid>")
        logging.debug(traceback.format_exc())

        if args and args.details_to_stdout:
            return 1

        # Hints about the log file (print to stdout only)
        log_hint = "Run 'cella log' for details."
        if not args or not os.path.exists(args.log) or not args.action == "container":
            log_hint = ("Use '--details-to-stdout' to get more details:\n"
                         f"  {sys.argv[0]} --details-to-stdout {' '.join(sys.argv[1:])}")
        print(log_hint)
        return 1


if __name__ == "__main__":
    sys.exit(main())
