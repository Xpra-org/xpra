# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os.path
from typing import Any

from xpra.os_util import gi_import
from xpra.util.objects import typedict
from xpra.util.env import envbool, IgnoreWarningsContext
from xpra.util.system import is_X11
from xpra.gtk.util import GRAB_STATUS_STRING
from xpra.client.gtk3.window.stub_window import GtkStubWindow
from xpra.platform.gui import pointer_grab, pointer_ungrab
from xpra.log import Logger

Gtk = gi_import("Gtk")
Gdk = gi_import("Gdk")

log = Logger("window", "grab")

AUTOGRAB_MODES = os.environ.get("XPRA_AUTOGRAB_MODES", "shadow,desktop,monitors").split(",")
AUTOGRAB_WITH_POINTER = envbool("XPRA_AUTOGRAB_WITH_POINTER", True)
GRAB_TOPLEVEL_FOCUS_EVENT = envbool("XPRA_GRAB_TOPLEVEL_FOCUS_EVENT", True)
GRAB_ENTER_NOTIFY = envbool("XPRA_GRAB_ENTER_NOTIFY", True)
GRAB_LEAVE_NOTIFY = envbool("XPRA_GRAB_LEAVE_NOTIFY", True)
GRAB_BROKEN_EVENT = envbool("XPRA_GRAB_BROKEN_EVENT", True)

GRAB_EVENT_MASK: Gdk.EventMask = Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
GRAB_EVENT_MASK |= Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.POINTER_MOTION_HINT_MASK
GRAB_EVENT_MASK |= Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
GRAB_EVENT_MASK |= Gdk.EventMask.FOCUS_CHANGE_MASK

WINDOW_GRAB_EVENT_MASK: Gdk.EventMask = Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
WINDOW_GRAB_EVENT_MASK |= Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.POINTER_MOTION_HINT_MASK
WINDOW_GRAB_EVENT_MASK |= Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK


class GrabWindow(GtkStubWindow):

    # the client subsystems this class looks up:
    SUBSYSTEMS: tuple[str, ...] = ("keyboard", "remote-info", "window")

    def init_window(self, metadata: typedict, client_props: typedict) -> None:
        self.init_grab()

    def get_window_event_mask(self) -> Gdk.EventMask:
        if not GRAB_TOPLEVEL_FOCUS_EVENT:
            log("get_window_event_mask: skipping toplevel focus-change mask")
            return 0
        return Gdk.EventMask.FOCUS_CHANGE_MASK

    def init_grab(self) -> None:
        self.when_realized("init-grab", self.do_init_grab)

    def do_init_grab(self) -> None:
        if GRAB_ENTER_NOTIFY:
            self.connect("enter-notify-event", self.on_enter_notify_event)
        else:
            log("do_init_grab: skipping enter-notify-event handler")
        if GRAB_LEAVE_NOTIFY:
            self.connect("leave-notify-event", self.on_leave_notify_event)
        else:
            log("do_init_grab: skipping leave-notify-event handler")
        if GRAB_BROKEN_EVENT:
            self.connect("grab-broken-event", self.grab_broken)
            # the pointer grab may be on the drawing area, see `get_pointer_grab_window`:
            self.drawing_area.connect("grab-broken-event", self.grab_broken)
        else:
            log("do_init_grab: skipping grab-broken-event handler")

    def get_pointer_grab_window(self) -> Gdk.Window:
        # clicks outside our windows are sent to the window which has the grab,
        # and only the drawing area handles pointer events (see `init_widget_events`):
        if is_X11() and (window := self.drawing_area.get_window()):
            return window
        return self.get_window()

    def do_window_grab(self) -> None:
        """ the native part of the `window` subsystem's `window_grab` """
        gdkwin = self.get_window()
        etime = Gtk.get_current_event_time()
        with IgnoreWarningsContext():
            r = Gdk.pointer_grab(self.get_pointer_grab_window(), True, WINDOW_GRAB_EVENT_MASK, None, None, etime)
            log("pointer_grab(..)=%s", GRAB_STATUS_STRING.get(r, r))
            # also grab the keyboard so the user won't Alt-Tab away:
            r = Gdk.keyboard_grab(gdkwin, False, etime)
            log("keyboard_grab(..)=%s", GRAB_STATUS_STRING.get(r, r))

    def do_window_ungrab(self) -> None:
        """ the native part of the `window` subsystem's `window_ungrab` """
        etime = Gtk.get_current_event_time()
        with IgnoreWarningsContext():
            Gdk.pointer_ungrab(etime)
            Gdk.keyboard_ungrab(etime)
        # `button_pressed` is only defined if we have the `PointerWindow` mixin:
        if getattr(self, "button_pressed", None):
            # applications close their popups on button press, which releases the grab:
            # if the pointer is outside our windows, we will not receive the button release event
            self.start_button_polling()

    def grab_broken(self, win, event) -> None:
        log("grab_broken%s", (win, event))
        self.get_subsystem("window").grab_lost()

    def _focus_change(self, *args) -> None:
        assert not self._override_redirect
        htf = self.has_toplevel_focus()
        log("%s focus_change%s has-toplevel-focus=%s, _been_mapped=%s", self, args, htf, self._been_mapped)
        if self._been_mapped:
            self._focus_latest = htf
            self.schedule_recheck_focus()

    def on_enter_notify_event(self, window, event) -> None:
        log("on_enter_notify_event(%s, %s)", window, event)
        if AUTOGRAB_WITH_POINTER:
            self.may_autograb()

    def on_leave_notify_event(self, window, event) -> None:
        info: dict[str, Any] = {}
        for attr in ("detail", "focus", "mode", "subwindow", "type", "window"):
            info[attr] = getattr(event, attr, None)
        log("on_leave_notify_event(%s, %s) crossing event fields: %s", window, event, info)
        if AUTOGRAB_WITH_POINTER and (event.subwindow or event.detail == Gdk.NotifyType.NONLINEAR_VIRTUAL):
            self.keyboard_ungrab()

    def may_autograb(self) -> bool:
        remoteinfo = self.get_subsystem("remote-info")
        server_mode = remoteinfo.server_mode if remoteinfo else ""
        autograb = bool(AUTOGRAB_MODES) and any(x == "*" or server_mode.find(x) >= 0 for x in AUTOGRAB_MODES)
        log("may_autograb() server-mode=%s, autograb(%s)=%s", server_mode, AUTOGRAB_MODES, autograb)
        if autograb:
            self.keyboard_grab()
        return autograb

    def keyboard_ungrab(self, *args) -> None:
        log("keyboard_ungrab%s", args)
        kb = self.get_subsystem("keyboard")
        if not (kb and kb.grabbed):
            log("keyboard_ungrab: keyboard is not grabbed")
            return
        if gdkwin := self.get_window():
            if d := gdkwin.get_display():
                if seat := d.get_default_seat():
                    seat.ungrab()
                    kb.grabbed = False

    def keyboard_grab(self, *args) -> None:
        log("keyboard_grab%s", args)
        gdkwin = self.get_window()
        r = Gdk.GrabStatus.FAILED
        seat = None
        if gdkwin:
            self.add_events(Gdk.EventMask.ALL_EVENTS_MASK)
            if d := gdkwin.get_display():
                if seat := d.get_default_seat():
                    capabilities = Gdk.SeatCapabilities.KEYBOARD
                    owner_events = True
                    cursor = None
                    event = None
                    r = seat.grab(gdkwin, capabilities, owner_events, cursor, event, None, None)
                    log("%s.grab(..)=%s", seat, r)
        grabbed = r == Gdk.GrabStatus.SUCCESS
        if kb := self.get_subsystem("keyboard"):
            kb.grabbed = grabbed
        log("keyboard_grab%s %s.grab(..)=%s, grabbed=%s",
            args, seat, GRAB_STATUS_STRING.get(r), grabbed)

    def toggle_keyboard_grab(self) -> None:
        keyboard = self.get_subsystem("keyboard")
        grabbed = keyboard.grabbed if keyboard else False
        log("toggle_keyboard_grab() grabbed=%s", grabbed)
        if grabbed:
            self.keyboard_ungrab()
        else:
            self.keyboard_grab()

    def pointer_grab(self, *args) -> None:
        handle = self.get_window_handle()
        # try platform specific variant first:
        if pointer_grab(handle):
            self.get_subsystem("window").pointer_grabbed = self.wid
            log(f"{pointer_grab}({handle:#x}) success")
            return
        gdkwin = self.get_window()
        with IgnoreWarningsContext():
            r = Gdk.pointer_grab(gdkwin, True, GRAB_EVENT_MASK, gdkwin, None, Gdk.CURRENT_TIME)
        if r == Gdk.GrabStatus.SUCCESS:
            self.get_subsystem("window").pointer_grabbed = self.wid
        log("pointer_grab%s Gdk.pointer_grab(%s, True)=%s, pointer_grabbed=%s",
            args, self.get_window(), GRAB_STATUS_STRING.get(r), self.get_subsystem("window").pointer_grabbed)

    def pointer_ungrab(self, *args) -> None:
        handle = self.get_window_handle()
        if pointer_ungrab(handle):
            self.get_subsystem("window").pointer_grabbed = None
            log(f"{pointer_ungrab}({handle:#x}) success")
            return
        log("pointer_ungrab%s pointer_grabbed=%s",
            args, self.get_subsystem("window").pointer_grabbed)
        self.get_subsystem("window").pointer_grabbed = None
        if gdkwin := self.get_window():
            if d := gdkwin.get_display():
                d.pointer_ungrab(Gdk.CURRENT_TIME)

    def toggle_pointer_grab(self) -> None:
        pg = self.get_subsystem("window").pointer_grabbed
        log("toggle_pointer_grab() pointer_grabbed=%s, our id=%s", pg, self.wid)
        if pg == self.wid:
            self.pointer_ungrab()
        else:
            self.pointer_grab()
