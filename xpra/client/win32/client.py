# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import signal
import win32con
from typing import Any
from ctypes import byref
from ctypes.wintypes import POINT
from collections.abc import Sequence, Callable

from xpra.exit_codes import ExitValue
from xpra.net.packet_type import WINDOW_MAP, WINDOW_UNMAP, WINDOW_CLOSE, WINDOW_CONFIGURE
from xpra.os_util import gi_import
from xpra.util.parsing import TRUE_OPTIONS
from xpra.util.objects import typedict
from xpra.util.gobject import no_arg_signal
from xpra.client.base.gobject import GObjectClientAdapter
from xpra.client.gui.ui_client_base import UIXpraClient
from xpra.client.win32.gtk import is_loaded as gtk_is_loaded, load_gtk
from xpra.client.win32.altgr import has_altgr
from xpra.client.win32.cursor import Win32Cursors
from xpra.client.win32.shortcuts import ShortcutTarget
from xpra.client.win32.subsystem.display import Win32DisplayClient
from xpra.platform.gui import get_xdpi, get_ydpi
from xpra.platform.win32.common import GetCursorPos, MessageBeep, GetKeyState, GetKeyboardLayout, ClientToScreen
from xpra.platform.win32.dpi import physical_point
from xpra.platform.win32.gui import pointer_grab, pointer_ungrab
from xpra.platform.win32.keyboard import VK_NAMES, NATIVE_HELD_VKS, NATIVE_TOGGLED_VKS
from xpra.log import Logger

log = Logger("client")
netlog = Logger("client", "network")
keylog = Logger("client", "keyboard")
grablog = Logger("client", "grab")
cursorlog = Logger("client", "cursor")

# one notch of a standard mouse wheel, in `WM_MOUSEWHEEL` / `WM_MOUSEHWHEEL` units:
WHEEL_DELTA = 120

GLib = gi_import("GLib")
GObject = gi_import("GObject")


BELL_MAP: dict[str, int] = {
    "TerminalBell": win32con.MB_ICONEXCLAMATION,
}


def get_modifiers(scroll_lock_modifier: str = "", altgr_modifier: str = "") -> list[str]:
    """
    `scroll_lock_modifier` is the modifier `Scroll_Lock` is mapped to by the server, if any
    `altgr_modifier` is the modifier `ISO_Level3_Shift` is mapped to by the server, if any
    """
    modifiers = []
    if GetKeyState(win32con.VK_SHIFT) & 0x8000:
        modifiers.append("shift")
    # win32 reports `AltGr` as `Control`+`Alt`:
    # the character it selects has already been resolved client side
    # (see `keysym_name` in `xpra.client.win32.window`),
    # so don't forward those two as modifiers or the server
    # would turn ie: `AltGr`+`q` into `Control`+`Alt`+`@`
    # (the right `Alt` key is only `AltGr` on the layouts that have one, see `xpra.client.win32.altgr`)
    altgr = GetKeyState(win32con.VK_RMENU) & 0x8000 and has_altgr(GetKeyboardLayout(0) or 0)
    if altgr:
        # `AltGr` is sent as `ISO_Level3_Shift`, keep its modifier set on the server:
        if altgr_modifier:
            modifiers.append(altgr_modifier)
    else:
        if GetKeyState(win32con.VK_CONTROL) & 0x8000:
            modifiers.append("control")
        if GetKeyState(win32con.VK_MENU) & 0x8000:
            modifiers.append("mod1")  # Alt = mod1 in X11 terminology
    # Check toggle keys (low bit set when toggled on)
    if GetKeyState(win32con.VK_CAPITAL) & 0x0001:
        modifiers.append("lock")  # Caps Lock
    if GetKeyState(win32con.VK_NUMLOCK) & 0x0001:
        modifiers.append("mod2")  # Num Lock
    if scroll_lock_modifier and GetKeyState(win32con.VK_SCROLL) & 0x0001:
        modifiers.append(scroll_lock_modifier)
    return modifiers


def get_native_modifiers() -> dict[str, list[str]]:
    held: list[str] = []
    for vk in NATIVE_HELD_VKS:
        if GetKeyState(vk) & 0x8000:
            held.append(VK_NAMES.get(vk, f"VK_{vk:#04x}"))
    toggled: list[str] = []
    for vk in NATIVE_TOGGLED_VKS:
        if GetKeyState(vk) & 0x0001:
            toggled.append(VK_NAMES.get(vk, f"VK_{vk:#04x}"))
    return {"held": held, "toggled": toggled}


class XpraWin32Client(GObjectClientAdapter, UIXpraClient):

    __gsignals__ = {}
    # add signals from super classes (all no-arg signals)
    for signal_name in UIXpraClient.__signals__:
        __gsignals__[signal_name] = no_arg_signal

    @staticmethod
    def get_subsystem_classes() -> dict[str, type]:
        classes = dict(UIXpraClient.get_subsystem_classes())
        classes["display"] = Win32DisplayClient
        if gtk_is_loaded():
            # `--tray=gtk` (or `auto`): reuse the Gtk dialogs rather than
            # leaving every menu entry that opens a window unimplemented
            from xpra.client.gtk3.dialogs import GTKDialogClient
            classes["dialogs"] = GTKDialogClient
        return classes

    def __init__(self):
        GObjectClientAdapter.__init__(self)
        UIXpraClient.__init__(self)
        self.win32_message_source = 0
        self._grab_handle = 0
        self.hcursors = Win32Cursors()
        self.client_type = "win32"
        # connect the win32 window signals + create the native window for each new window:
        if window := self.get_subsystem("window"):
            window.connect("new-window", self._new_window)

    def __repr__(self):
        return "XpraWin32Client"

    def run(self) -> ExitValue:
        UIXpraClient.run(self)
        return GObjectClientAdapter.run(self)

    def run_loop(self) -> None:
        from xpra.client.win32.glib import inject_windows_message_source
        inject_windows_message_source(self.main_loop)
        GObjectClientAdapter.run_loop(self)

    def cleanup(self) -> None:
        if wms := self.win32_message_source:
            self.win32_message_source = 0
            GLib.source_remove(wms)
        UIXpraClient.cleanup(self)
        # the windows are gone by now:
        self.hcursors.cleanup()

    def client_toolkit(self) -> str:
        return "Win32"

    def get_current_modifiers(self) -> Sequence[str]:
        return self.get_modifiers()

    def get_modifiers(self) -> list[str]:
        # only send `Scroll_Lock` if the server has mapped it to a modifier:
        kb = self.get_subsystem("keyboard")
        kh = kb.helper if kb else None
        modifier_keys = kh.keyboard.modifier_keys if kh else {}
        scroll_lock_modifier = modifier_keys.get("Scroll_Lock", "")
        altgr_modifier = modifier_keys.get("ISO_Level3_Shift", "")
        return get_modifiers(scroll_lock_modifier, altgr_modifier)

    def get_mouse_position(self) -> tuple:
        pos = POINT()
        GetCursorPos(byref(pos))
        position = pos.x, pos.y
        if display := self.get_subsystem("display"):
            position = display.cp(*position)
        return position

    def set_windows_cursor(self, windows, cursor_data: Sequence) -> None:
        cursorlog("set_windows_cursor(%s, %i values)", windows, len(cursor_data or ()))
        hcursor = 0
        if cursor_data:
            display = self.get_subsystem("display")
            xscale, yscale = (display.xscale, display.yscale) if display else (1, 1)
            # an invalid cursor gives us 0, which is the default cursor:
            hcursor = self.hcursors.get_hcursor(cursor_data, xscale, yscale)
        cur = self.get_subsystem("cursor")
        for window in windows:
            set_cursor: Callable | None = getattr(window, "set_cursor", None)
            if not set_cursor:
                continue
            # so the `cursor` subsystem can re-apply it, ie: when the scaling changes:
            if cur:
                cur._cursors[window] = cursor_data
            # noinspection calling-non-callable
            set_cursor(hcursor)
        self.hcursors.free_unused(getattr(window, "hcursor", 0) for window in self.get_windows())

    def window_grab(self, wid: int, window) -> None:
        # confine the pointer via ClipCursor, except for popups which may have submenus:
        handle = window.get_window_handle()
        grabbed = not window.is_OR() and pointer_grab(handle)
        grablog("window_grab(%#x, %s) handle=%#x, pointer_grab=%s", wid, window, handle, grabbed)
        self._grab_handle = handle
        # also grab the keyboard so the user can't Alt-Tab / Super away:
        # (the `WH_KEYBOARD_LL` hook swallows Win/Tab keys while `grabbed` and focused)
        if kb := self.get_subsystem("keyboard"):
            kb.grabbed = True
        if w := self.get_subsystem("window"):
            w._window_with_grab = wid

    def window_ungrab(self) -> None:
        grablog("window_ungrab() handle=%#x", self._grab_handle)
        pointer_ungrab(self._grab_handle)
        self._grab_handle = 0
        if kb := self.get_subsystem("keyboard"):
            kb.grabbed = False
        if w := self.get_subsystem("window"):
            w._window_with_grab = 0

    def init(self, opts) -> None:
        UIXpraClient.init(self, opts)

    def get_group_leader(self, wid: int, metadata: typedict, _override_redirect: bool):
        # no group leader windows: each window sets its own AppUserModelID instead,
        # see `ClientWindow.set_app_id`
        return None

    def destroy_window(self, wid: int, window, reinit=False) -> None:
        # `destroy_all_windows()` calls this via `self.client`, so the backend can
        # augment the teardown; win32 has no group leaders (see `get_group_leader`),
        # so we just delegate to the window subsystem, which calls `window.destroy()`
        # (triggering the native `DestroyWindow` + GDI cleanup) and handles grab state:
        if w := self.get_subsystem("window"):
            w.destroy_window(wid, window)

    def get_xdpi(self) -> int:
        xdpi = get_xdpi()
        if xdpi > 0:
            return xdpi
        return 96

    def get_ydpi(self) -> int:
        ydpi = get_ydpi()
        if ydpi > 0:
            return ydpi
        return 96

    def get_gl_client_window_module(self, enable_opengl: str) -> tuple[dict, Any]:
        # the native (Gtk-free) WGL OpenGL backend for this client;
        # the `opengl` subsystem calls this from its `init_opengl`:
        from xpra.client.win32.opengl import get_gl_client_window_module
        return get_gl_client_window_module(enable_opengl)

    def get_client_window_classes(self, _geom, _metadata, _override_redirect) -> Sequence[type]:
        from xpra.client.win32.window import ClientWindow
        gl = self.get_subsystem("opengl")
        gl_window_class = gl.GLClientWindowClass if (gl and gl.enabled) else None
        if gl_window_class:
            # try the OpenGL window first, fall back to the GDI window:
            return gl_window_class, ClientWindow
        return (ClientWindow, )

    @staticmethod
    def get_menu_helper_class():
        if gtk_is_loaded():
            from xpra.client.win32.gtk_menu import Win32GTKTrayMenu
            return Win32GTKTrayMenu
        from xpra.client.win32.menu import TrayMenu
        return TrayMenu

    def _new_window(self, _emitter, window) -> None:
        # the `window` subsystem does the id bookkeeping and fires "new-window";
        # connect the win32 window signals and create the native window:
        window.connect("mapped", self.window_mapped_event)
        window.connect("closed", self.window_closed)
        window.connect("focused", self.window_focused_event)
        window.connect("focus-lost", self.window_focus_lost_event)
        window.connect("minimized", self.window_minimized_event)
        window.connect("maximized", self.window_maximized_event)
        window.connect("moved", self.window_moved_event)
        window.connect("resized", self.window_resized_event)
        window.connect("mouse-move", self.window_mouse_moved_event)
        window.connect("mouse-click", self.window_mouse_clicked_event)
        window.connect("wheel", self.window_wheel_event)
        window.connect("key", self.window_key_event)
        window.connect("menu-action", self.window_menu_action)
        window.create()

    def window_mapped_event(self, window) -> None:
        log("window_mapped_event(%s)", window)
        geometry = (window.x, window.y, window.width, window.height)
        if display := self.get_subsystem("display"):
            geometry = display.crect(*geometry)
            raw_position = geometry[:2]
            geometry = display.get_server_position(raw_position) + geometry[2:]
        else:
            raw_position = geometry[:2]
        # the state updates include `iconified=False` when the window is restored from minimized:
        packet = [WINDOW_MAP, window.wid, *geometry, window.pop_client_properties(), window.state_updates]
        window.state_updates = {}
        monitor = self.get_monitor_position(window)
        monitor["raw-position"] = raw_position
        if monitor:
            packet.append(monitor)
        self.send(*packet)

    def window_closed(self, window) -> None:
        log("window_closed(%s)", window)
        self.send(WINDOW_CLOSE, window.wid)

    def window_focused_event(self, window) -> None:
        log("window_focused_event(%s)", window)
        if not window.is_OR() and (w := self.get_subsystem("window")):
            w.update_focus(window.wid, True)

    def window_focus_lost_event(self, window) -> None:
        log("window_lost_focus(%s)", window)
        if not window.is_OR() and (w := self.get_subsystem("window")):
            w.update_focus(window.wid, False)

    def window_minimized_event(self, window) -> None:
        state = window.state_updates
        window.state_updates = {}
        if self.is_readonly():
            return
        # same as the GTK3 client: `iconified=True` in the state
        self.send(WINDOW_UNMAP, window.wid, True, state)

    def window_maximized_event(self, window) -> None:
        if self.is_readonly():
            window.state_updates = {}
            return
        if not window.state_updates:
            return
        self.send(WINDOW_CONFIGURE, window.wid, {
            "state": window.state_updates,
        })
        # we have consumed it, so we can reset it now:
        window.state_updates = {}

    def window_moved_event(self, window) -> None:
        log("window_moved_event(%s)", window)
        self.send_configure(window)

    def window_resized_event(self, window) -> None:
        log("window_resized_event(%s)", window)
        self.send_configure(window)

    def send_configure(self, window) -> None:
        if self.is_readonly():
            log("send_configure() skipped in read-only mode, state updates dropped: %s", window.state_updates)
            window.state_updates = {}
            return
        geometry = (window.x, window.y, window.width, window.height)
        if display := self.get_subsystem("display"):
            geometry = display.crect(*geometry)
            raw_position = geometry[:2]
            geometry = display.get_server_position(raw_position) + geometry[2:]
        else:
            raw_position = geometry[:2]
        log("send_configure: geometry=%s", geometry)
        config = {
            "state": window.state_updates,
            "geometry": geometry,
            "resize-counter": window.resize_counter,
            "raw-position": raw_position,
        }
        # the backing's encoding properties change with the render size:
        if props := window.pop_client_properties():
            config["properties"] = props
        if monitor := self.get_monitor_position(window):
            config["monitor"] = monitor
        self.send(WINDOW_CONFIGURE, window.wid, config)
        # we have consumed it, so we can reset it now:
        window.state_updates = {}

    def get_monitor_position(self, window) -> dict[str, Any]:
        monitor = window.get_monitor_position()
        if not monitor:
            return {}
        if display := self.get_subsystem("display"):
            monitor["position"] = display.cp(*monitor["position"])
        return monitor

    def _pointer_data(self, window, x: int, y: int) -> tuple[int, int, int, int]:
        hwnd = window.hwnd
        # screen ("root") position of the client-area origin and of the pointer.
        # `ClientToScreen` transforms the POINT in place, so it must be seeded
        # with the client coordinates we want to convert:
        origin = POINT(0, 0)
        ptr = POINT(x, y)
        if hwnd and ClientToScreen(hwnd, byref(origin)) and ClientToScreen(hwnd, byref(ptr)):
            # Layer 2: normalize to true physical device pixels, so the values
            # are correct even if the process somehow ended up with a lower DPI
            # awareness than Per-Monitor-v2 (a no-op when fully aware):
            ox, oy = physical_point(hwnd, int(origin.x), int(origin.y))
            absx, absy = physical_point(hwnd, int(ptr.x), int(ptr.y))
            # window-relative coordinates, normalized the same way:
            x, y = absx - ox, absy - oy
        else:
            absx, absy = window.x + x, window.y + y
        display = self.get_subsystem("display")
        if display:
            absx, absy = display.cp(absx, absy)
            x, y = display.cp(x, y)
        return absx, absy, x, y

    def window_mouse_moved_event(self, window, x: int, y: int, vk: Sequence[str], buttons: Sequence[int]) -> None:
        log("window_mouse_moved_event(%s, %i, %i, %s, %s)", window, x, y, vk, buttons)
        if self.is_readonly():
            return
        device_id = -1
        modifiers = self.get_modifiers()
        props = {}
        pos = self._pointer_data(window, x, y)
        self.get_subsystem("pointer").send_mouse_position(device_id, window.wid, pos, modifiers=modifiers, buttons=buttons, props=props)

    def window_mouse_clicked_event(self, window, button, pressed, x: int, y: int, vk: Sequence[str], buttons: Sequence[int]) -> None:
        log("window_mouse_clicked_event(%s, %i, %s, %i, %i, %s, %s)", window, button, pressed, x, y, vk, buttons)
        device_id = -1
        modifiers = self.get_modifiers()
        props = {}
        pos = self._pointer_data(window, x, y)
        self.get_subsystem("pointer").send_button(device_id, window.wid, button, pressed, pos, modifiers=modifiers, buttons=buttons, props=props)

    def window_wheel_event(self, window, x: int, y: int, vertical: bool, vk: Sequence[str], delta: int) -> None:
        log("window_wheel_event(%s, %i, %i, %s, %s, %s)", window, x, y, vertical, vk, delta)
        if pointer_sub := self.get_subsystem("pointer"):
            # `delta` is in multiples of `WHEEL_DELTA`, with positive values up or right,
            # which is the same convention as the pointer subsystem's wheel deltas:
            clicks = delta / WHEEL_DELTA
            deltax, deltay = (0, clicks) if vertical else (clicks, 0)
            pointer_sub.wheel_event(-1, window.wid, deltax, deltay, self._pointer_data(window, x, y))

    def window_menu_action(self, window, action: str) -> None:
        # one of xpra's window menu items, which are implemented as shortcut actions:
        log("window_menu_action(%s, %r)", window, action)
        getattr(ShortcutTarget(self, window), action)()

    def key_handled_as_shortcut(self, window, keyname: str, pressed: bool, mods: Sequence[str]) -> bool:
        kb = self.get_subsystem("keyboard")
        kh = kb.helper if kb else None
        if not kh:
            return False
        # only the modifiers that are held down,
        # so `Num_Lock` or `Scroll_Lock` being on does not prevent a match:
        held = [mod for mod in mods if mod in ("shift", "control", "mod1")]
        return kh.key_handled_as_shortcut(ShortcutTarget(self, window), keyname, held, pressed)

    def window_key_event(self, window, keyname: str, pressed: bool, vk_code: int, string: str, scancode: int, extended: bool) -> None:
        keylog("window_key_event(%s, %r, %s, %i, %r, %i, %s)", window, keyname, pressed, vk_code, string, scancode, extended)
        mods = self.get_modifiers()
        if self.key_handled_as_shortcut(window, keyname, pressed, mods):
            return
        # Local shortcuts still work when the connection is read-only.
        if self.is_readonly():
            return
        if self.legacy_server():
            keyval = scancode
            keycode = vk_code
            group = 0
            self.send("key-action", window.wid, keyname, pressed, mods, keyval, string, keycode, group)
        else:
            self.send("keyboard-event", window.wid, keyname, pressed, {
                "modifiers": mods,
                "native-modifiers": get_native_modifiers(),
                "string": string,
                "keyval": scancode,
                "keycode": vk_code,
                "scancode": scancode,
                "vk-code": vk_code,
                "extended": extended,
                "backend": "win32",
            })

    # server event
    @staticmethod
    def window_bell(window, device: int, percent: int, pitch: int, duration: int, bell_class,
                    bell_id: int, bell_name: str) -> None:
        # how can we use the bell class to choose the type?
        log("window-bell %s, %i, %s", bell_class, bell_id, bell_name)
        bell = BELL_MAP.get(bell_name, win32con.MB_OK)
        MessageBeep(bell)


GObject.type_register(XpraWin32Client)


def make_client(opts) -> XpraWin32Client:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    # `--tray` decides whether Gtk is loaded at all, and that has to be settled
    # before the client is constructed: `get_subsystem_classes` composes the
    # `dialogs` subsystem based on it.
    # "native" and "no" never load Gtk, so they keep this backend Gtk-free:
    mode = str(opts.tray).lower()
    if mode in TRUE_OPTIONS or mode in ("auto", "gtk"):
        if not load_gtk() and mode == "gtk":
            log.warn("Warning: falling back to the native tray menu")
    return XpraWin32Client()
