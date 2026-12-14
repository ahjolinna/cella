import logging
import tools.helpers.props
import tools.helpers.ipc
import dbus

def get(args):
    try:
        tools.helpers.ipc.DBusSessionService()

        cm = tools.helpers.ipc.DBusContainerService()
        session = cm.GetSession()
        thaw = cm.Unfreeze() if session["state"] == "FROZEN" else None

        ret = tools.helpers.props.get(args, args.key)
        if ret:
            print(ret)

        if thaw is not None:
            cm.RefreezeAfter(thaw)
    except (dbus.DBusException, KeyError):
        logging.error("WayDroid session is stopped")

def set(args):
    try:
        tools.helpers.ipc.DBusSessionService()

        cm = tools.helpers.ipc.DBusContainerService()
        session = cm.GetSession()
        thaw = cm.Unfreeze() if session["state"] == "FROZEN" else None

        tools.helpers.props.set(args, args.key, args.value)

        if thaw is not None:
            cm.RefreezeAfter(thaw)
    except (dbus.DBusException, KeyError):
        logging.error("WayDroid session is stopped")
