# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from xpra.util.objects import typedict
from xpra.x11.subsystem.pointer import X11PointerManager
from xpra.log import Logger

log = Logger("pointer")


class X11SeamlessPointerManager(X11PointerManager):
    """Resolve seamless X11 pointer positions, preferring window-relative coordinates."""

    __slots__ = ("drag_offsets",)

    # The target window must be raised even when the pointer position is unchanged,
    # so `_move_pointer` is always called, and it skips the redundant device motion itself.
    SKIP_REDUNDANT_MOVES = False

    def __init__(self, server=None):
        super().__init__(server)
        self.drag_offsets: dict[int, tuple[object, int, int, int]] = {}

    def _move_pointer(self, device_id: int, wid: int, pos, props=None) -> None:
        if window := self.get_subsystem("window"):
            window.raise_window_under_pointer(wid)
        # X11 delivers a zero-distance XTest motion as a real `MotionNotify`,
        # which applications see as a drag when a button is held down:
        target = tuple(pos[:2])
        # query_pointer() returns (-1, -1) when the pointer is on another X screen.
        if target != (-1, -1) and self.is_pointer_at(device_id, target):
            log("pointer already at %s", target)
            return
        super()._move_pointer(device_id, wid, pos, props)

    def get_pending_move(self, proto, wid: int, props=None) -> tuple[int, int] | None:
        """
        The position inside the window is relative to where the client was showing it.
        If the application has moved its window since, the pointer must not move with it:
        the application would see that as a drag and may move the window again, see #1941.
        """
        counter = (props or {}).get("resize-counter")
        if not isinstance(counter, int):
            return None
        ss = self.get_server_source(proto)
        if not hasattr(ss, "get_pending_move"):
            return None
        return ss.get_pending_move(wid, counter)

    def get_pointer_target(self, proto, wid: int, pos, props=None, *, device_id=-1, start_drag=False) -> tuple[int, int]:
        if start_drag:
            self.drag_offsets.pop(device_id, None)
        if self.get_pointer_window_position(pos, props) is not None:
            windows = self.get_subsystem("window")
            if windows and windows.get_window(wid):
                # Hit-test against the live window. During a drag, compensate
                # for changes in the pending move offset since the press.
                x, y = super().get_pointer_target(proto, wid, pos, props)
                pending = self.get_pending_move(proto, wid, props)
                if pending is not None:
                    dx, dy = pending
                    if start_drag:
                        self.drag_offsets[device_id] = (proto, wid, dx, dy)
                    elif device_id in self.buttons_pressed and (drag := self.drag_offsets.get(device_id)):
                        drag_proto, drag_wid, press_dx, press_dy = drag
                        if drag_proto is proto and drag_wid == wid:
                            return x + press_dx - dx, y + press_dy - dy
                return x, y
        ss = self.get_server_source(proto)
        monitor_value = (props or {}).get("monitor", {})
        monitor = typedict(monitor_value if isinstance(monitor_value, dict) else {})
        if ss and hasattr(ss, "get_monitor_position") and monitor:
            index = monitor.intget("index", -1)
            position = monitor.inttupleget("position")
            if len(position) == 2 and (resolved := ss.get_monitor_position(index, position)):
                log("resolved client monitor %i pointer position %s to %s", index, position, resolved)
                return resolved
        return super().get_pointer_target(proto, wid, pos, props)

    def button_action(self, device_id: int, wid: int, button: int, pressed: bool, props: dict) -> None:
        try:
            super().button_action(device_id, wid, button, pressed, props)
        finally:
            if device_id not in self.buttons_pressed:
                self.drag_offsets.pop(device_id, None)
