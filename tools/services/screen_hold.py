# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps the display on while Android holds the screen: video playback, mostly.

Android's window manager takes a screen wake lock while a window with FLAG_KEEP_SCREEN_ON shows
and tells the host through IHardware.setScreenHold. The guest composer turns the same request
into a Wayland idle inhibitor, but lipstick offers no idle-inhibit protocol, so mce would dim,
blank and lock the screen in the middle of a video. Instead we ask mce for a blanking pause, the
call libkeepalive's DisplayBlanking makes for native apps, and renew it before mce's 60 s end.

Only while an Android card is the compositor's topmost window: with a video playing, the
composer keeps Android awake behind the home screen too, and that must not keep the display on.
Between Android's own cards no check is needed: Android counts only uncovered windows, so its
hold drops when another card comes to the front.

Runs in the container service. The binder callback, lipstick's signal and the timer all run on
its GLib default context, so there is no locking. That service outlives Android, so mce never
sees our bus connection close: reset() cancels the pause whenever Android stops, sleeps or
restarts.
"""
import logging

import tools.cella

try:
    from dbus.exceptions import DBusException
except ImportError:  # the unit tests run without dbus-python
    DBusException = Exception

MCE_NAME = "com.nokia.mce"
MCE_PATH = "/com/nokia/mce/request"
MCE_IFACE = "com.nokia.mce.request"
COMPOSITOR_NAME = "org.nemomobile.compositor"
COMPOSITOR_PATH = "/"
COMPOSITOR_IFACE = "org.nemomobile.compositor"
RENEW_SECONDS = 30  # mce ends a pause after 60 s


class ScreenHold:
    """bus_factory gives the system bus (dbus.SystemBus), glib has timeout_add_seconds and
    source_remove (gi.repository.GLib)."""

    def __init__(self, bus_factory, glib, in_container=tools.cella.in_container):
        self._bus_factory = bus_factory
        self._bus = None
        self._glib = glib
        self._in_container = in_container
        self._held = False     # Android holds the screen
        self._front = False    # an Android card is the topmost window
        self._pausing = False  # mce has our blanking pause
        self._timer = 0
        self._watch = None

    def set_held(self, held):
        held = bool(held)
        if held == self._held:
            return
        self._held = held
        logging.info("Android %s the screen", "holds" if held else "releases")
        if held:
            self._watch_front()
        else:
            self._unwatch_front()
            self._front = False
        self._update()

    def reset(self):
        """Android stopped, went to sleep or restarts: its hold is gone."""
        self.set_held(False)

    def _watch_front(self):
        bus = self._system_bus()
        if bus is None:
            return
        try:
            self._watch = bus.add_signal_receiver(
                self._front_changed, signal_name="privateTopmostWindowProcessIdChanged",
                dbus_interface=COMPOSITOR_IFACE, bus_name=COMPOSITOR_NAME, path=COMPOSITOR_PATH)
            topmost = bus.get_object(COMPOSITOR_NAME, COMPOSITOR_PATH, introspect=False) \
                .get_dbus_method("privateTopmostWindowProcessId", COMPOSITOR_IFACE)
            topmost(reply_handler=self._front_changed,
                    error_handler=self._failed("lipstick's topmost window"))
        except DBusException as e:
            logging.warning("Cannot follow lipstick's topmost window: %s", e)

    def _unwatch_front(self):
        if self._watch is not None:
            self._watch.remove()
            self._watch = None

    def _front_changed(self, pid):
        if not self._held:
            return  # the reply to a query that the release overtook
        front = self._in_container(int(pid))
        if front != self._front:
            self._front = front
            self._update()

    def _update(self):
        want = self._held and self._front
        if want == self._pausing:
            return
        self._pausing = want
        if want:
            self._mce("req_display_blanking_pause")
            self._timer = self._glib.timeout_add_seconds(RENEW_SECONDS, self._renew)
        else:
            if self._timer:
                self._glib.source_remove(self._timer)
                self._timer = 0
            self._mce("req_display_cancel_blanking_pause")
        logging.info("Display blanking %s", "paused for Android" if want else "allowed again")

    def _renew(self):
        if not self._pausing:
            self._timer = 0
            return False
        self._mce("req_display_blanking_pause")
        return True

    def _mce(self, method):
        bus = self._system_bus()
        if bus is None:
            return
        try:
            call = bus.get_object(MCE_NAME, MCE_PATH, introspect=False) \
                .get_dbus_method(method, MCE_IFACE)
            call(reply_handler=lambda *reply: None, error_handler=self._failed("mce " + method))
        except DBusException as e:
            logging.warning("mce %s: %s", method, e)

    def _failed(self, what):
        return lambda error: logging.warning("%s failed: %s", what, error)

    def _system_bus(self):
        if self._bus is None:
            try:
                self._bus = self._bus_factory()
            except DBusException as e:
                logging.warning("No system bus for the screen hold: %s", e)
                return None
        return self._bus
