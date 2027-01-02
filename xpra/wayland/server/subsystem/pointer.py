# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from collections.abc import Sequence

from xpra.net.common import Packet
from xpra.server.subsystem.pointer import PointerManager
from xpra.log import Logger

log = Logger("server", "wayland")


class WaylandPointerManager(PointerManager):
    __slots__ = ("pointer_position", )
    # the compositor tracks its own cursor position,
    # and every event needs the `flush()` that comes with a move:
    SKIP_REDUNDANT_MOVES = False

    def __init__(self, server=None):
        super().__init__(server)
        # the pointer device only knows the position relative to the window,
        # this one is absolute, as found in the last pointer event:
        self.pointer_position: tuple[int, int] = (0, 0)

    def get_pointer_position(self) -> tuple[int, int]:
        return self.pointer_position

    def make_pointer_device(self):
        return self.server.compositor.get_pointer_device()

    def cleanup(self) -> None:
        super().cleanup()
        if device := self.pointer_device:
            device.cleanup()
            self.pointer_device = None
        self.pointer_device_map = {}

    def set_pointer_focus(self, wid: int, pointer: Sequence) -> None:
        server = self.server
        window = server.subsystems["window"]
        log("set_pointer_focus(%i, %s)", wid, pointer)
        if window.pointer_focus == wid:
            log(" focus unchanged")
            return
        log(" current focus=%i", window.pointer_focus)
        if window.pointer_focus and wid == 0:
            self.pointer_device.leave_surface()
            window.pointer_focus = 0
            return
        surface = window.get_surface(wid)
        log("surface(%i)=%s", wid, surface)
        if surface and len(pointer) >= 2 and (ptr := surface.xdg_surface_ptr):
            x, y = pointer[:2]
            if self.pointer_device.enter_surface(ptr, x, y):
                window.pointer_focus = wid
        server.compositor.flush()

    def _adjust_pointer(self, proto, device_id: int, wid: int, pointer):
        pointer = super()._adjust_pointer(proto, device_id, wid, pointer)
        self.pointer_position = pointer[0], pointer[1]
        return pointer

    def get_pointer_target(self, proto, wid: int, pos, props=None, *, device_id=-1, start_drag=False) -> tuple[int, int]:
        # wayland surfaces are fed coordinates relative to the window,
        # and entering the surface is what makes them meaningful:
        position = self.get_pointer_window_position(pos, props)
        self.set_pointer_focus(wid, position or ())
        return position or (pos[0], pos[1])

    def _move_pointer(self, device_id: int, wid: int, pos, props=None) -> None:
        try:
            super()._move_pointer(device_id, wid, pos, props)
        finally:
            self.server.compositor.flush()

    def _update_modifiers(self, proto, wid: int, modifiers: Sequence[str]) -> None:
        if keyboard := self.server.subsystems.get("keyboard"):
            keyboard.update_keyboard_modifiers(modifiers)
        super()._update_modifiers(proto, wid, modifiers)

    def button_action(self, device_id: int, wid: int, button: int, pressed: bool, props: dict) -> None:
        try:
            super().button_action(device_id, wid, button, pressed, props)
        finally:
            self.server.compositor.flush()

    def _process_wheel(self, proto, packet: Packet) -> None:
        try:
            super()._process_wheel(proto, packet)
        finally:
            self.server.compositor.flush()
