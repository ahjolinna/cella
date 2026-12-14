# SPDX-License-Identifier: GPL-3.0-or-later
"""The Sailfish OS keyboard for Android apps.

Android's input method is cella's keyless keyboard app (sfos/keyboard). It
tells this service, over binder, which text field has focus and what is in it.
This service speaks Maliit's protocol to maliit-server, the way a Qt app's input
context does, so the Sailfish keyboard opens; its text and keys go back to the
app. The keyboard's paste key commits the Sailfish clipboard as text.

Binder protocol (both sides oneway unless marked):
  host  "cellakeyboard", cella.keyboard.IHost
    1 attach(IBinder client)
    2 focusIn(int hints, int enterKeyType, String text, int cursor, int anchor, int rotation)
    3 update(String text, int cursor, int anchor, int rotation)
    4 show()   5 hide()   6 focusOut()
  client  cella.keyboard.IClient (the app's binder)
    1 commit(String text, int replaceStart, int replaceLength, int cursorPos)
    2 preedit(String text, int cursorPos, int replaceStart, int replaceLength)
    3 key(int type, int qtKey, int qtModifiers, String text)
    4 setSelection(int start, int length)
    5 hideRequested()
    6 area(int x, int y, int width, int height)
    7 selection() -> String, two-way
"""
import logging
import os
import threading
import dbus
import dbus.service
import gbinder
import tools.cella
from tools import helpers
from gi.repository import GLib

SERVICE_NAME = "cellakeyboard"
HOST_INTERFACE = "cella.keyboard.IHost"
CLIENT_INTERFACE = "cella.keyboard.IClient"

TRANSACTION_attach = 1
TRANSACTION_focusIn = 2
TRANSACTION_update = 3
TRANSACTION_show = 4
TRANSACTION_hide = 5
TRANSACTION_focusOut = 6

CLIENT_commit = 1
CLIENT_preedit = 2
CLIENT_key = 3
CLIENT_setSelection = 4
CLIENT_hideRequested = 5
CLIENT_area = 6
CLIENT_selection = 7

GBINDER_TX_FLAG_ONEWAY = 1
# Maliit::EventRequestType: a key only for the input context's own signal, not the app.
EVENT_REQUEST_SIGNAL_ONLY = 1

MALIIT_SERVICE = "org.maliit.server"
MALIIT_ADDRESS_PATH = "/org/maliit/server/address"
MALIIT_ADDRESS_INTERFACE = "org.maliit.Server.Address"
SERVER_PATH = "/com/meego/inputmethod/uiserver1"
SERVER_INTERFACE = "com.meego.inputmethod.uiserver1"
CONTEXT_PATH = "/com/meego/inputmethod/inputcontext"
CONTEXT_INTERFACE = "com.meego.inputmethod.inputcontext1"

stopping = False
# stopping and the creation of args.keyboardLoop, between start's thread and stop().
_loop_lock = threading.Lock()
# CELLA_KEYBOARD_TRACE=1 in the session's environment logs each call between Android, this
# service and maliit-server: names and text lengths only, never the text.
TRACE = bool(os.environ.get("CELLA_KEYBOARD_TRACE"))


def trace(what, *values):
    if TRACE:
        logging.info("keyboard: %s %s", what, " ".join(
            "len=%d" % len(v) if isinstance(v, str) else repr(v) for v in values))


class KeyboardClient:
    """The keyboard app's binder: what the Sailfish keyboard does goes there."""

    def __init__(self, remote):
        self.remote = remote
        self.client = gbinder.Client(remote, CLIENT_INTERFACE)

    def _send(self, code, *values):
        trace("-> android", code, *values)
        try:
            request = self.client.new_request()
            for value in values:
                if isinstance(value, str):
                    request.append_string16(value)
                else:
                    # gbinder-python takes the int32 as unsigned; Android reads it back signed.
                    request.append_int32(int(value) & 0xFFFFFFFF)
            self.client.transact(code, GBINDER_TX_FLAG_ONEWAY, request,
                                 lambda *args: None, lambda *args: None)
        except Exception as err:  # maliit-server would drop it without a word
            logging.error("Sending call %d to the keyboard app failed: %s", code, err)

    def commit(self, text, replace_start, replace_length, cursor_pos):
        self._send(CLIENT_commit, text, replace_start, replace_length, cursor_pos)

    def preedit(self, text, cursor_pos, replace_start, replace_length):
        self._send(CLIENT_preedit, text, cursor_pos, replace_start, replace_length)

    def key(self, key_type, key, modifiers, text):
        self._send(CLIENT_key, key_type, key, modifiers, text)

    def set_selection(self, start, length):
        self._send(CLIENT_setSelection, start, length)

    def hide_requested(self):
        self._send(CLIENT_hideRequested)

    def area(self, x, y, width, height):
        self._send(CLIENT_area, x, y, width, height)

    def selection(self):
        """The selected text, or None. Asks the app and waits for it."""
        reply, status = self.client.transact_sync_reply(CLIENT_selection, self.client.new_request())
        if status:
            return None
        reader = reply.init_reader()
        _, exception = reader.read_int32()
        return reader.read_string16() if exception == 0 else None


class InputContext(dbus.service.Object):
    """com.meego.inputmethod.inputcontext1: maliit-server calls these on its client."""

    def __init__(self, connection, bridge):
        super().__init__(connection, CONTEXT_PATH)
        self.bridge = bridge

    def _client(self):
        return self.bridge.client

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="", out_signature="")
    def activationLostEvent(self):
        trace("<- maliit activationLostEvent")
        self.bridge.active = False

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="", out_signature="")
    def imInitiatedHide(self):
        trace("<- maliit imInitiatedHide")
        if self._client():
            self._client().hide_requested()

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="siii", out_signature="")
    def commitString(self, text, replace_start, replace_length, cursor_pos):
        trace("<- maliit commitString", str(text), replace_start, replace_length, cursor_pos,
              self._client() is not None)
        if self._client():
            self._client().commit(str(text), replace_start, replace_length, cursor_pos)

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="sa(iii)iii", out_signature="")
    def updatePreedit(self, text, formats, replace_start, replace_length, cursor_pos):
        trace("<- maliit updatePreedit", str(text), replace_start, replace_length, cursor_pos)
        if self._client():
            self._client().preedit(str(text), cursor_pos, replace_start, replace_length)

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="iiisbiy", out_signature="")
    def keyEvent(self, key_type, key, modifiers, text, auto_repeat, count, request_type):
        trace("<- maliit keyEvent", key_type, key, modifiers, str(text), request_type)
        if self._client() and request_type != EVENT_REQUEST_SIGNAL_ONLY:
            self._client().key(key_type, key, modifiers, str(text))

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="iiii", out_signature="")
    def updateInputMethodArea(self, x, y, width, height):
        trace("<- maliit updateInputMethodArea", x, y, width, height)
        if self._client():
            self._client().area(x, y, width, height)

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="b", out_signature="")
    def setGlobalCorrectionEnabled(self, enabled):
        pass

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="", out_signature="biiii")
    def preeditRectangle(self):
        return False, 0, 0, 0, 0

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="b", out_signature="")
    def setRedirectKeys(self, enabled):
        pass

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="b", out_signature="")
    def setDetectableAutoRepeat(self, enabled):
        pass

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="ii", out_signature="")
    def setSelection(self, start, length):
        if self._client():
            self._client().set_selection(start, length)

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="", out_signature="bs")
    def selection(self):
        text = self._client().selection() if self._client() else None
        return (True, text) if text else (False, "")

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="s", out_signature="")
    def setLanguage(self, language):
        pass

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="isssv", out_signature="")
    def notifyExtendedAttributeChanged(self, attribute_id, target, target_item, attribute, value):
        pass

    @dbus.service.method(CONTEXT_INTERFACE, in_signature="a(sssia(ssibva{sv}))", out_signature="")
    def pluginSettingsLoaded(self, info):
        pass


def _variant_dict(info):
    """updateWidgetInformation's a{sv} with the types Qt's input context uses."""
    out = dbus.Dictionary(signature="sv")
    for key, value in info.items():
        if isinstance(value, bool):
            out[key] = dbus.Boolean(value)
        elif isinstance(value, int):
            out[key] = dbus.Int32(value)
        else:
            out[key] = dbus.String(value)
    return out


class Bridge:
    """Android's focused text field on one side, maliit-server on the other."""

    def __init__(self):
        self.client = None
        self.connection = None
        self.server = None
        self.context = None
        self.active = False
        self.angle = None
        self.focused = None  # (hints, enter key type) while a field has focus

    # maliit-server

    def _connect(self):
        if self.connection is not None:
            return True
        try:
            address = dbus.SessionBus().get_object(MALIIT_SERVICE, MALIIT_ADDRESS_PATH).Get(
                MALIIT_ADDRESS_INTERFACE, "address",
                dbus_interface="org.freedesktop.DBus.Properties")
            connection = dbus.connection.Connection(str(address))
        except dbus.DBusException as err:
            logging.info("No Sailfish keyboard: %s", err)
            return False
        connection.add_signal_receiver(self._disconnected, signal_name="Disconnected",
                                       dbus_interface="org.freedesktop.DBus.Local")
        self.connection = connection
        self.context = InputContext(connection, self)
        self.server = connection.get_object(None, SERVER_PATH, introspect=False)
        self.active = False
        self.angle = None
        return True

    def _disconnected(self):
        logging.info("maliit-server went away; reconnecting at the next text field")
        if self.context is not None:
            self.context.remove_from_connection()
        self.connection = self.server = self.context = None
        self.active = False

    def _call(self, method, *values):
        if not self._connect():
            return
        trace("-> maliit " + method)
        getattr(self.server, method)(*values, dbus_interface=SERVER_INTERFACE,
                                     reply_handler=lambda *args: None,
                                     error_handler=lambda err: logging.info(
                                         "maliit-server %s: %s", method, err))

    def _orientation(self, rotation):
        angle = tools.cella.keyboard_angle(rotation)
        if angle != self.angle:
            self.angle = angle
            self._call("appOrientationChanged", dbus.Int32(angle))

    # The keyboard app

    def attach(self, client):
        trace("<- android attach")
        self.client = client

    def focus_in(self, hints, enter_key_type, text, cursor, anchor, rotation):
        trace("<- android focusIn", hints, enter_key_type, text, cursor, anchor, rotation,
              self.active)
        if not self._connect():
            return
        if not self.active:
            self._call("activateContext")
            self.active = True
        self.focused = (hints, enter_key_type)
        self._orientation(rotation)
        info = tools.cella.keyboard_widget_info(hints, enter_key_type, text, cursor, anchor)
        self._call("updateWidgetInformation", _variant_dict(info), dbus.Boolean(True))
        self._call("setCopyPasteState", dbus.Boolean(cursor != anchor), dbus.Boolean(True))

    def update(self, text, cursor, anchor, rotation):
        trace("<- android update", text, cursor, anchor, rotation)
        if self.focused is None or self.connection is None:
            return
        self._orientation(rotation)
        info = tools.cella.keyboard_widget_info(*self.focused, text, cursor, anchor)
        self._call("updateWidgetInformation", _variant_dict(info), dbus.Boolean(False))
        self._call("setCopyPasteState", dbus.Boolean(cursor != anchor), dbus.Boolean(True))

    def show(self):
        trace("<- android show", self.focused is not None)
        if self.focused is not None:
            self._call("showInputMethod")

    def hide(self):
        trace("<- android hide")
        if self.connection is not None:
            self._call("hideInputMethod")

    def focus_out(self):
        trace("<- android focusOut")
        if self.focused is None:
            return
        self.focused = None
        if self.connection is not None:
            self._call("updateWidgetInformation",
                       _variant_dict({"focusState": False}), dbus.Boolean(True))
            self._call("hideInputMethod")


def start(args):
    bridge = Bridge()

    local = {}  # the binder object Android calls, once it exists

    def on_main(fn, *values):
        # libgbinder calls response_handler from the default GLib context, the one the
        # session's main loop runs (keyboardLoop below runs it only while that one does not).
        # Handle the call after its reply is sent, in the order the calls came.
        def call():
            fn(*values)
            return False
        GLib.idle_add(call)

    def response_handler(req, code, flags):
        reader = req.init_reader()
        reply = local["object"].new_reply()
        if code == TRANSACTION_attach:
            remote = reader.read_object()
            if remote is not None:
                on_main(bridge.attach, KeyboardClient(remote))
        elif code == TRANSACTION_focusIn:
            hints = reader.read_int32()[1]
            enter_key_type = reader.read_int32()[1]
            text = reader.read_string16() or ""
            cursor = reader.read_int32()[1]
            anchor = reader.read_int32()[1]
            rotation = reader.read_int32()[1]
            on_main(bridge.focus_in, hints, enter_key_type, text, cursor, anchor, rotation)
        elif code == TRANSACTION_update:
            text = reader.read_string16() or ""
            cursor = reader.read_int32()[1]
            anchor = reader.read_int32()[1]
            rotation = reader.read_int32()[1]
            on_main(bridge.update, text, cursor, anchor, rotation)
        elif code == TRANSACTION_show:
            on_main(bridge.show)
        elif code == TRANSACTION_hide:
            on_main(bridge.hide)
        elif code == TRANSACTION_focusOut:
            on_main(bridge.focus_out)
        else:
            return reply, -99999  # unknown to binder: the caller gets a RemoteException
        reply.append_int32(0)
        return reply, 0

    def service_thread():
        helpers.drivers.loadBinderNodes(args)
        try:
            service_manager = gbinder.ServiceManager(
                "/dev/" + args.BINDER_DRIVER, args.SERVICE_MANAGER_PROTOCOL, args.BINDER_PROTOCOL)
        except TypeError:
            service_manager = gbinder.ServiceManager("/dev/" + args.BINDER_DRIVER)

        def binder_presence():
            if service_manager.is_present():
                status = service_manager.add_service_sync(SERVICE_NAME, local["object"])
                if status:
                    logging.error("Failed to add service %s: %s", SERVICE_NAME, status)
                    args.keyboardLoop.quit()

        local["object"] = service_manager.new_local_object(HOST_INTERFACE, response_handler)
        with _loop_lock:
            if stopping:
                return  # stop() came first: it had no loop to quit
            args.keyboardLoop = GLib.MainLoop()
        binder_presence()
        status = service_manager.add_presence_handler(binder_presence)
        if status:
            # A stop() between the check above and here quits a loop that isn't running yet,
            # which GLib forgets. The thread is a daemon and ends with the session's process.
            args.keyboardLoop.run()
            service_manager.remove_handler(status)
        else:
            logging.error("Failed to add presence handler: %s", status)

    def run():
        while not stopping:
            service_thread()

    global stopping
    stopping = False
    args.keyboard_manager = threading.Thread(target=run, daemon=True)
    args.keyboard_manager.start()


def stop(args):
    global stopping
    with _loop_lock:
        stopping = True
        loop = getattr(args, "keyboardLoop", None)
    if loop is not None:
        loop.quit()
    else:
        logging.debug("Keyboard service is not even started")
