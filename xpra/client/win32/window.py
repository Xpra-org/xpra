#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import re
import hashlib
import win32con
from typing import Any
from collections.abc import MutableSequence, Sequence, Callable
from contextlib import suppress
from ctypes.wintypes import HWND, BYTE, HICON, HDC, POINT, MSG, SIZE
from ctypes import byref, sizeof, cast, c_wchar, c_void_p, WinError, get_last_error, POINTER

from xpra.constants import MoveResize, MOVERESIZE_DIRECTION_STRING
from xpra.net.packet_type import WINDOW_CONFIGURE
from xpra.client.gui.window.backing import fire_paint_callbacks, get_backing_client_properties
from xpra.client.gui.window.info import geom_str, hsc, get_backing_info
from xpra.client.win32.gdi_backing import GDIBacking
from xpra.os_util import gi_import
from xpra.platform.win32.wndproc_events import WNDPROC_EVENT_NAMES
from xpra.util.env import envbool
from xpra.util.gobject import n_arg_signal, no_arg_signal
from xpra.util.objects import typedict
from xpra.util.str_fn import csv
from xpra.platform.win32.constants import FLASHW_ALL, FLASHW_TIMERNOFG, FLASHW_STOP
from xpra.platform.win32.gui import (
    _apply_title_bar_theme, pointer_grab, pointer_ungrab,
    set_window_group, GROUP_LEADER, APP_ID,
)
from xpra.client.gui.window.grouping import get_group_ref
from xpra.platform.win32.common import (
    GetModuleHandleA,
    WNDPROC, WNDCLASSEX, RegisterClassExW, UnregisterClassW,
    CreateWindowExW, DestroyWindow, DefWindowProcW,
    CreateCompatibleDC, DeleteDC,
    LoadCursor, SetCursor, GetCursorPos, WindowFromPoint, ScreenToClient, ClientToScreen, GetClientRect,
    ShowWindow, UpdateWindow,
    DestroyIcon,
    AdjustWindowRectEx, SetWindowPos, RECT, GetWindowLongW, GetWindowRect, SendMessageW,
    PostMessageW, ReleaseCapture, SetCapture, GetCapture,
    GetKeyState, ToUnicode, MapVirtualKeyW, GetKeyboardLayout,
    PeekMessageW, GetMessageTime,
    SetWindowTextW,
    InvalidateRect,
    BeginPaint, EndPaint, PAINTSTRUCT,
    SetForegroundWindow, GetForegroundWindow, IsWindowVisible,
    SetWindowLongA, GWLP_HWNDPARENT, SetWindowLongPtrValueW,
    MINMAXINFO, WINDOWPOS, FLASHWINFO, FlashWindowEx,
    MonitorFromWindow, GetMonitorInfo, EnumDisplayMonitors,
    CreateRectRgn, CombineRgn, RGN_OR, SetWindowRgn, DeleteObject,
)
from xpra.keyboard.keysyms import keysym_name
from xpra.platform.win32.keyboard import VK_NAMES, VK_X11_MAP
from xpra.platform.win32.dpi import (
    get_frame_dpi, adjust_window_rect_for_dpi,
    WM_DPICHANGED, WM_GETDPISCALEDSIZE,
)
from xpra.client.win32.altgr import KeyMessage, is_altgr_fake_control, add_altgr_layout, get_alt_r_keyname
from xpra.client.win32.common import WM_MESSAGES, to_signed_coordinate, get_xy_lparam, img_to_hicon
from xpra.client.win32.glib import start_modal_message_pump, stop_modal_message_pump
from xpra.client.gui.size_constraints import (
    get_track_sizes, get_min_track_size, undo_system_min_size, to_server_size,
)
from xpra.client.win32.system_menu import add_system_menu_items, get_command_action, update_checks
from xpra.client.win32.window_state import handle_move, handle_size
from xpra.log import Logger

log = Logger("client", "window")
grablog = Logger("client", "grab")
iconlog = Logger("icon")
drawlog = Logger("draw")
geomlog = Logger("geometry")
keylog = Logger("keyboard")

GObject = gi_import("GObject")
GLib = gi_import("GLib")

# an AppUserModelID is limited to 128 characters, including the terminating NUL:
MAX_APP_ID_LENGTH = 127


def get_app_id(ref: str) -> str:
    """
    Converts a window group ref into an AppUserModelID,
    ie: "class-instance:xterm, XTerm" -> "Xpra.1234.class-instance_xterm_XTerm"
    The client pid is included so that separate client instances do not share taskbar buttons.
    AppUserModelIDs cannot contain spaces and should not have more than 4 dot separated sections.
    """
    prefix = f"{APP_ID or 'Xpra'}.{os.getpid()}."
    key = re.sub(r"[^A-Za-z0-9-]+", "_", ref).strip("_")
    if len(prefix) + len(key) > MAX_APP_ID_LENGTH:
        key = hashlib.sha1(ref.encode(), usedforsecurity=False).hexdigest()
    return (prefix + key)[:MAX_APP_ID_LENGTH]


ACTIVATION: dict[int, str] = {
    win32con.WA_ACTIVE: "active",
    win32con.WA_CLICKACTIVE: "clickactive",
    win32con.WA_INACTIVE: "inactive",
}
MOUSE_VK_MASK: dict[int, str] = {
    win32con.MK_CONTROL: "control",
    win32con.MK_SHIFT: "shift",
}
MK_XBUTTON1 = 0x0020
MK_XBUTTON2 = 0x0040
MOUSE_BUTTON_MASK: dict[int, int] = {
    win32con.MK_LBUTTON: 1,
    win32con.MK_MBUTTON: 2,
    win32con.MK_RBUTTON: 3,
    MK_XBUTTON1: 4,
    MK_XBUTTON2: 5,
}

BUTTON_MAP: dict[int, int] = {
    win32con.WM_LBUTTONDOWN: 1,
    win32con.WM_MBUTTONDOWN: 2,
    win32con.WM_RBUTTONDOWN: 3,
    win32con.WM_LBUTTONUP: 1,
    win32con.WM_MBUTTONUP: 2,
    win32con.WM_RBUTTONUP: 3,
}
WM_NCXBUTTONDOWN = 0x00AB
WM_NCXBUTTONUP = 0x00AC
WM_NCXBUTTONDBLCLK = 0x00AD
WM_MOUSEHWHEEL = 0x020E

# `WM_SYSKEY*` keys we let `DefWindowProc` handle locally:
LOCAL_SYSKEYS = (win32con.VK_F4, win32con.VK_SPACE)

DECORATION_STYLE = win32con.WS_CAPTION | win32con.WS_THICKFRAME | win32con.WS_SYSMENU | win32con.WS_MINIMIZEBOX | win32con.WS_MAXIMIZEBOX
# `WS_EX_WINDOWEDGE | WS_EX_CLIENTEDGE`, `WS_EX_CLIENTEDGE` draws a sunken edge around the window contents:
DECORATION_EXSTYLE = win32con.WS_EX_OVERLAPPEDWINDOW


def get_decoration_styles(style: int, exstyle: int, decorated: bool) -> tuple[int, int]:
    """
    The window style and extended window style, with or without the native decorations.
    Undecorated windows (ie: client-side decorations) must not have the edges either.
    """
    if decorated:
        return style | DECORATION_STYLE, exstyle | DECORATION_EXSTYLE
    return style & ~DECORATION_STYLE, exstyle & ~DECORATION_EXSTYLE

# window-type values (see xpra/client/gtk3/window/common.py) that should be
# treated like "skip-taskbar" on win32 (no clean equivalent to X11 dialog/utility
# window-manager hints, so we just hide them from the taskbar/alt-tab list):
WINDOW_TYPE_TOOLWINDOW = {"UTILITY", "SPLASHSCREEN"}
# only when they have an owner window to stay with,
# an ownerless dialog would be unreachable once it falls behind other windows:
OWNED_WINDOW_TYPE_TOOLWINDOW = {"DIALOG"}


# the `WM_SYSCOMMAND` `wparam` that starts the native move / resize loop
# for each `_NET_WM_MOVERESIZE` direction:
# (`SC_SIZE` takes a `WMSZ_*` edge in its low bits, `SC_MOVE` + `HTCAPTION` drags with the mouse,
# whilst plain `SC_SIZE` / `SC_MOVE` are driven by the keyboard)
WMSZ_LEFT, WMSZ_RIGHT, WMSZ_TOP, WMSZ_TOPLEFT, WMSZ_TOPRIGHT, WMSZ_BOTTOM, WMSZ_BOTTOMLEFT, WMSZ_BOTTOMRIGHT = range(1, 9)
MOVERESIZE_SYSCOMMAND: dict[int, int] = {
    MoveResize.SIZE_TOPLEFT: win32con.SC_SIZE | WMSZ_TOPLEFT,
    MoveResize.SIZE_TOP: win32con.SC_SIZE | WMSZ_TOP,
    MoveResize.SIZE_TOPRIGHT: win32con.SC_SIZE | WMSZ_TOPRIGHT,
    MoveResize.SIZE_RIGHT: win32con.SC_SIZE | WMSZ_RIGHT,
    MoveResize.SIZE_BOTTOMRIGHT: win32con.SC_SIZE | WMSZ_BOTTOMRIGHT,
    MoveResize.SIZE_BOTTOM: win32con.SC_SIZE | WMSZ_BOTTOM,
    MoveResize.SIZE_BOTTOMLEFT: win32con.SC_SIZE | WMSZ_BOTTOMLEFT,
    MoveResize.SIZE_LEFT: win32con.SC_SIZE | WMSZ_LEFT,
    MoveResize.MOVE: win32con.SC_MOVE | win32con.HTCAPTION,
    MoveResize.SIZE_KEYBOARD: win32con.SC_SIZE,
    MoveResize.MOVE_KEYBOARD: win32con.SC_MOVE,
}


SIZE_SUBCOMMAND: dict[int, str] = {
    win32con.SIZE_MAXHIDE: "MAXHIDE",
    win32con.SIZE_MAXIMIZED: "MAXIMIZED",
    win32con.SIZE_MAXSHOW: "MAXSHOW",
    win32con.SIZE_MINIMIZED: "MINIMIZED",
    win32con.SIZE_RESTORED: "RESTORED",
}


def get_vk_mask(wparam: int) -> tuple[str]:
    return _vk_mask(wparam, MOUSE_VK_MASK)


def get_vk_buttons(wparam: int) -> tuple[int]:
    return _vk_mask(wparam, MOUSE_BUTTON_MASK)


def _vk_mask(wparam: int, mask: dict) -> tuple:
    values = []
    for mask, value in mask.items():
        if wparam & mask:
            values.append(value)
    return tuple(values)


def system_geometry(x: int, y: int, w: int, h: int, style: int, exstyle: int, has_menu=False,
                    dpi=0) -> tuple[int, int, int, int]:
    """
    Convert the window's internal geometry into system coordinates,
    which include the top bar and borders.
    The frame metrics depend on the DPI of the monitor the window is on,
    without one, the system DPI is used.
    """
    rect = RECT()
    rect.left = x
    rect.top = y
    rect.right = x + w
    rect.bottom = y + h
    if not adjust_window_rect_for_dpi(rect, style, has_menu, exstyle, dpi):
        AdjustWindowRectEx(byref(rect), style, has_menu, exstyle)
    # `RECT` fields are already signed 32-bit values:
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def peek_key_message(hwnd) -> KeyMessage | None:
    # the next key message in the queue for this window, without removing it:
    msg = MSG()
    if not PeekMessageW(byref(msg), hwnd, win32con.WM_KEYFIRST, win32con.WM_KEYLAST, win32con.PM_NOREMOVE):
        return None
    return KeyMessage(msg.message, msg.wParam or 0, msg.lParam or 0, msg.time)


def get_key_strings(vk_code: int) -> tuple[str, str]:
    """
    the character for this key without any modifiers,
    and the one the layout produces with the current `Shift` and `AltGr` state
    """
    keyboard_state = (BYTE * 256)()
    # first retrieve using an empty keyboard state:
    result = (c_wchar * 4)()
    count = ToUnicode(vk_code, 0, keyboard_state, result, 4, 0)
    string = result.value if count > 0 else ""
    # then again, honouring only the modifiers that select a character:
    # `Shift` and `AltGr` - which win32 reports as `Control`+`Alt`.
    # (`Control` on its own is left out on purpose: it would turn
    # ie: `Control`+`q` into the control character `\x11` instead of `q`)
    if GetKeyState(win32con.VK_SHIFT) & 0x8000:
        keyboard_state[win32con.VK_SHIFT] = 0x80
    if GetKeyState(win32con.VK_RMENU) & 0x8000:
        keyboard_state[win32con.VK_CONTROL] = 0x80
        keyboard_state[win32con.VK_MENU] = 0x80
    result = (c_wchar * 4)()
    count = ToUnicode(vk_code, 0, keyboard_state, result, 4, 0)
    local_string = result.value if count > 0 else string
    return string, local_string


def get_keyname(vk_code: int, scancode: int, extended: bool, string: str, local_string: str) -> str:
    """ for now, we still translate to X11 key names """
    keyname = VK_NAMES.get(vk_code, "")
    # use the character the layout actually produces, so that
    # ie: `AltGr`+`q` on a German keyboard is sent as `at` and not as `q`,
    # the `VK_OEM_*` punctuation keys vary with the layout and have no X11 names,
    # ie: `VK_OEM_COMMA` is `comma` or `less` on a US layout, depending on `Shift`:
    if (not keyname or keyname.startswith("VK_OEM_")) and local_string and local_string.isprintable():
        return keysym_name(local_string)
    if keyname.startswith("VK_"):
        keyname = VK_X11_MAP.get(keyname[3:], keyname)
    if string:
        return keyname
    # tell the left and right modifier keys apart:
    if vk_code == win32con.VK_CONTROL:
        return "Control_R" if extended else "Control_L"
    if vk_code == win32con.VK_MENU:
        return get_alt_r_keyname(GetKeyboardLayout(0) or 0) if extended else "Alt_L"
    if vk_code == win32con.VK_SHIFT:
        MAPVK_VSC_TO_VK_EX = 3
        vk = MapVirtualKeyW(scancode, MAPVK_VSC_TO_VK_EX)
        VK_LSHIFT = 0xA0
        VK_RSHIFT = 0xA1
        if vk == VK_LSHIFT:
            return "Shift_L"
        if vk == VK_RSHIFT:
            return "Shift_R"
    return keyname


class ClientWindow(GObject.GObject):

    # the client subsystems this class looks up:
    SUBSYSTEMS: tuple[str, ...] = ("display", "encoding", "keyboard", "window")

    __gsignals__ = {
        "mapped": no_arg_signal,
        "focused": no_arg_signal,
        "minimized": no_arg_signal,
        "maximized": no_arg_signal,
        "focus-lost": no_arg_signal,
        "moved": no_arg_signal,
        "resized": no_arg_signal,
        "mouse-move": n_arg_signal(4),
        "mouse-click": n_arg_signal(6),
        "wheel": n_arg_signal(5),
        "key": n_arg_signal(6),
        # one of xpra's window menu items was selected, with the shortcut action name:
        "menu-action": n_arg_signal(1),
        "closed": no_arg_signal,
    }

    module_handle = GetModuleHandleA(None)
    log("module-handle=%#x", module_handle)

    def __init__(self, get_subsystem: Callable, is_readonly: Callable, group_leader_window, wid: int, geom, backing_size,
                 metadata: dict, override_redirect, client_properties,
                 border, max_window_size, pixel_depth,
                 headerbar=None, get_xpra_menu=None):
        GObject.GObject.__init__(self)
        # the window is only given what it needs from the client
        # (the system menu is our own, `get_xpra_menu` is not used):
        self.get_subsystem: Callable = get_subsystem
        self.is_readonly: Callable[[], bool] = is_readonly
        self.wid = wid
        self.x = geom[0]
        self.y = geom[1]
        self.width = max(1, geom[2])
        self.height = max(1, geom[3])
        self._backing_size = backing_size
        # the properties to send to the server with the `map-window` packet,
        # the backing adds its encoding properties to them in `update_client_properties`:
        self._client_properties: dict[str, Any] = dict(client_properties or {})
        # GDI paints opaque windows through WM_PAINT. OpenGL uses DWM for per-pixel alpha.
        self.alpha = self.is_GL() and envbool("XPRA_ALPHA", True) and metadata.boolget("has-alpha", False)
        if override_redirect:
            metadata["override-redirect"] = override_redirect
        self.metadata = metadata
        self.pixel_depth = pixel_depth
        self.border = border
        self.max_window_size = max_window_size
        self.wnd_proc = WNDPROC(self.wnd_proc_cb)
        self.wc = self.create_wnd_class()
        self.class_atom = RegisterClassExW(byref(self.wc))
        self.hwnd: HWND = 0
        self.hdc: HDC = 0
        self.pixels = c_void_p()
        self.hicon = 0
        self.last_key_message: KeyMessage | None = None
        self.hicons: set[HICON] = set()
        # the cursor to show over the window contents, owned by the client:
        self.hcursor = 0
        self.style = 0
        # the server counts the geometries it sends us from 1, for the geometry the window is created with:
        self.resize_counter = 1
        # state:
        self.minimized = False
        self.maximized = False
        self.fullscreen = False
        self._pre_fullscreen_geom = None
        self.state_updates = {}
        self.fullscreen_monitors = ()
        self.size_constraints = typedict()
        # the size the server has asked for, until we get it (see `move_resize`):
        self._requested_size: tuple[int, int] | None = None
        # the same size in server pixels, only set while `move_resize` resizes the window:
        self._requested_server_size: tuple[int, int] | None = None
        # the minimum window size, frame included, set from `WM_GETMINMAXINFO`:
        self._min_track_size: tuple[int, int] = (0, 0)
        self._above = False
        self._below = False
        self._releasing_capture = False
        # the buttons we have sent a press for, and not the release yet:
        self._pressed_buttons: set[int] = set()
        self._skip_taskbar = False
        self._window_types: set[str] = set()
        self._owned = False
        self.attention_requested = False
        # the AppUserModelID used for grouping the taskbar buttons:
        self.app_id = ""
        self.backing = None
        log("new window: %#x %s", self.wid, self.metadata)

    def create(self):
        self.hwnd = self.create_window() or 0
        if not self.hwnd:
            log.error("Error creating window")
            log.error(" geometry=%s", (self.x, self.y, self.width, self.height))
            log.error(" alpha=%s", self.alpha)
            log.error(" metadata=%s", self.metadata)
            raise WinError(get_last_error())
        log("hwnd=%s", self.hwnd)
        self.hdc = CreateCompatibleDC(None)
        log("CreateCompatibleDC()=%#x", self.hdc)
        bw, bh = self._backing_size
        self.backing = GDIBacking(self.wid, self.hdc, self.hwnd, bw, bh, self.alpha)
        self.window_created()
        # apply the metadata the window was created with:
        # (`set_metadata()` is otherwise only reached later, via `update_metadata()`,
        # on a subsequent server metadata packet)
        self.set_metadata(typedict(self.metadata))

    def __repr__(self):
        return "Win32ClientWindow(%#x)" % self.wid

    def create_wnd_class(self) -> WNDCLASSEX:
        # we must keep a reference to the WNDPROC wrapper:
        wc = WNDCLASSEX()
        wc.cbSize = sizeof(WNDCLASSEX)
        wc.style = win32con.CS_HREDRAW | win32con.CS_VREDRAW
        wc.lpfnWndProc = self.wnd_proc
        wc.hInstance = self.module_handle
        wc.hCursor = LoadCursor(0, win32con.IDC_ARROW)
        # no class background brush: every pixel of the client area comes from
        # the backing. `hbrBackground` is only ever used by `DefWindowProcW` to
        # answer `WM_ERASEBKGND`, which `wnd_proc_cb` claims as handled without
        # ever falling through, so this brush was already dead - and painting an
        # opaque `COLOR_WINDOW` here is exactly what we do not want for a window
        # with per-pixel alpha.
        wc.hbrBackground = 0
        wc.lpszClassName = "XpraWindowClass%i" % self.wid
        return wc

    def init_backing_props(self) -> None:
        """
        Forward the window-level rendering properties to the backing.
        Only the OpenGL backing actually renders the border (it is drawn as part
        of `do_present_fbo`), the GDI backing simply ignores it.
        """
        if backing := self.backing:
            backing.border = self.border

    def window_created(self) -> None:
        """
        Called once both the native window and its backing are ready:
        the `map-window` packet can only be sent at this point since it carries
        the encoding properties of the backing instance.
        It must be emitted before the metadata is applied,
        so that the server sees the window mapped before any `window-configure`
        triggered by the geometry changes the metadata may cause.
        """
        # WM_CREATE describes the outer frame. Query the drawable once the HWND exists.
        origin = POINT()
        with suppress(OSError):
            if ClientToScreen(self.hwnd, byref(origin)):
                self.x, self.y = origin.x, origin.y
        bw, bh = self._backing_size
        rect = RECT()
        have_rect = False
        with suppress(OSError):
            have_rect = GetClientRect(self.hwnd, byref(rect))
        if have_rect and rect.right > 0 and rect.bottom > 0:
            width, height = rect.right, rect.bottom
            display = self.get_subsystem("display")
            # Preserve requested server pixels on axes the OS didn't resize:
            # fractional scaling need not round-trip.
            if width != self.width:
                bw = max(1, display.cx(width)) if display else width
            if height != self.height:
                bh = max(1, display.cy(height)) if display else height
            self.width, self.height = width, height
        bw, bh = self.clamp_backing_size((bw, bh))
        self.backing.init(self.width, self.height, bw, bh)
        self.init_backing_props()
        self.update_client_properties()
        if not self.is_OR():
            add_system_menu_items(self.hwnd, self.can_show_border())
        self.emit("mapped")

    def update_client_properties(self) -> None:
        """
        Tell the server about the encoding capabilities of this backing instance:
        without them, the server can only use the generic capabilities we sent at
        connection time, which may not be supported by this particular backing.
        """
        if not self.backing:
            return
        enc = self.get_subsystem("encoding")
        encoding_defaults = enc.encoding_defaults if enc else {}
        self._client_properties.update(get_backing_client_properties(self.backing, encoding_defaults))

    def pop_client_properties(self) -> dict[str, Any]:
        """
        Consume the client properties queued for the next
        `map-window` or `window-configure` packet:
        the server keeps them, so they only have to be sent when they change.
        """
        props = self._client_properties
        self._client_properties = {}
        return props

    def update_backing_render_size(self, width: int, height: int) -> None:
        """
        The existing window's on-screen (client) size changed, for example when
        the user dragged/snapped it. Recompute the corresponding server-pixel backing
        size via the display subsystem's scale factor (mirroring the GTK3 backend's
        `_set_backing_size()`) and update the backing's render size accordingly.
        """
        backing = self.backing
        if not backing:
            return
        # when the server resizes the window, it knows the size it asked for,
        # otherwise it knows the backing's size:
        server_size = self._requested_server_size or backing.size
        bw, bh = self.clamp_backing_size(to_server_size(self.get_subsystem("display"), width, height, server_size))
        backing.init(width, height, bw, bh)
        # the render size is part of the encoding properties,
        # queue them for the `window-configure` packet that follows:
        self.update_client_properties()

    def clamp_backing_size(self, size: tuple[int, int]) -> tuple[int, int]:
        """ the GDI backing has no size limit, see the OpenGL window """
        return size

    def get_system_geometry(self, exstyle: int) -> tuple[int, int, int, int]:
        """
        Convert the window's internal geometry into system coordinates,
        which include the top bar and borders.
        """
        return system_geometry(self.x, self.y, self.width, self.height, self.style, exstyle)

    def create_window(self) -> HWND:
        title = self.metadata.strget("title", "")
        dwexstyle = 0
        # `WS_CLIPCHILDREN | WS_CLIPSIBLINGS` are required for OpenGL rendering windows
        # and harmless for the GDI ones.
        # No `WS_VISIBLE`: the window is mapped by `show_all()` once it is set up,
        # which is also when its geometry has been nudged onscreen.
        style = win32con.WS_CLIPCHILDREN | win32con.WS_CLIPSIBLINGS
        if self.is_OR():
            dwexstyle |= win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOPMOST
            style |= win32con.WS_POPUP
        else:
            dwexstyle |= win32con.WS_EX_ACCEPTFILES | win32con.WS_EX_OVERLAPPEDWINDOW | win32con.WS_EX_APPWINDOW
            style |= win32con.WS_OVERLAPPEDWINDOW
        self.style = style
        x, y, w, h = self.get_system_geometry(dwexstyle)
        log("create_window() system-geometry(%s)=%s", (self.x, self.y, self.width, self.height), (x, y, w, h))
        if not self.is_OR() and not self.metadata.boolget("set-initial-position", False):
            x = win32con.CW_USEDEFAULT
            y = win32con.CW_USEDEFAULT
        # `WM_MOVE` and `WM_SIZE` may update the window attributes during `CreateWindowExW`:
        client_geometry = self.x, self.y, self.width, self.height
        hwnd = CreateWindowExW(dwexstyle, self.class_atom, title, style,
                               x, y, w, h,
                               0, 0, self.module_handle, None)
        if hwnd:
            self.fit_frame_to_dpi(hwnd, dwexstyle, client_geometry, x == win32con.CW_USEDEFAULT)
            if not self.is_OR() and not self.metadata.boolget("decorations", True):
                # `CreateWindowExW` adds `WS_CAPTION` to top-level windows that don't have it,
                # so the frame can only be removed once the window exists:
                self.apply_decorations(hwnd, False)
            self.set_app_id(hwnd)
        try:
            _apply_title_bar_theme(hwnd or 0)
        except Exception:
            log("_apply_title_bar_theme(%#x)", hwnd or 0, exc_info=True)
        return hwnd

    def set_app_id(self, hwnd: int) -> None:
        """
        The taskbar groups the windows using their AppUserModelID,
        without one they all share the process one, ie: "Xpra".
        Give each application its own, using the same grouping refs as the GTK client.
        """
        if not GROUP_LEADER or self.is_OR():
            return
        metadata = dict(self.metadata)
        metadata["wid"] = self.wid
        ref = get_group_ref(metadata)
        if not ref:
            return
        app_id = get_app_id(ref)
        log("set_app_id(%#x) ref=%r, app_id=%r", hwnd, ref, app_id)
        try:
            set_window_group(hwnd, app_id)
        except Exception:
            log("set_window_group(%#x, %r)", hwnd, app_id, exc_info=True)
            log.warn("Warning: failed to set the taskbar grouping for window %i", self.wid)
            return
        self.app_id = app_id

    def clear_app_id(self, hwnd: int) -> None:
        # the property is not freed when the window is destroyed:
        if self.app_id:
            self.app_id = ""
            try:
                set_window_group(hwnd, None)
            except Exception:
                log("set_window_group(%#x, None)", hwnd, exc_info=True)

    def fit_frame_to_dpi(self, hwnd: int, exstyle: int, client_geometry: tuple[int, int, int, int],
                         default_position: bool) -> None:
        """
        The frame passed to `CreateWindowExW` was computed before the window existed,
        using the system DPI: if the window landed on a monitor with a different DPI,
        its frame metrics differ and so would its client area.
        Called before `self.hwnd` is set, so the resulting `WM_SIZE` is ignored,
        `window_created()` measures the client area afterwards.
        """
        dpi = get_frame_dpi(hwnd)
        if not dpi:
            return
        x, y, w, h = system_geometry(*client_geometry, self.style, exstyle, dpi=dpi)
        if (x, y, w, h) == system_geometry(*client_geometry, self.style, exstyle):
            # same frame metrics as the ones used for creating it,
            # any difference comes from the size constraints or the OS: leave it
            return
        rect = RECT()
        if not GetWindowRect(hwnd, byref(rect)):
            return
        current = rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        if default_position:
            # the OS chose the position, keep it:
            x, y = current[:2]
        geomlog("fit_frame_to_dpi: dpi=%i, frame=%s, expected=%s", dpi, current, (x, y, w, h))
        if current == (x, y, w, h):
            return
        flags = win32con.SWP_NOACTIVATE | win32con.SWP_NOOWNERZORDER | win32con.SWP_NOZORDER
        SetWindowPos(hwnd, 0, x, y, w, h, flags)

    def get_dpi_scaled_size(self, hwnd: int, dpi: int, lparam) -> bool:
        """
        `WM_GETDPISCALEDSIZE`: the window is about to get a new DPI.
        By default, the OS would scale the whole window by the DPI ratio,
        and the server would have to render it at a different size.
        Keep the client area the same size in physical pixels instead,
        only the frame metrics change.
        Returns `False` to let the OS scale it.
        """
        rect = RECT()
        if not dpi or not GetClientRect(hwnd, byref(rect)):
            return False
        exstyle = GetWindowLongW(hwnd, win32con.GWL_EXSTYLE)
        w, h = system_geometry(0, 0, rect.right, rect.bottom, self.style, exstyle, dpi=dpi)[2:]
        geomlog("WM_GETDPISCALEDSIZE: dpi=%i, client size=%s, frame size=%s", dpi, (rect.right, rect.bottom), (w, h))
        size = cast(lparam, POINTER(SIZE)).contents
        size.cx = w
        size.cy = h
        return True

    def dpi_changed(self, hwnd: int, dpi: int, lparam) -> None:
        """
        `WM_DPICHANGED`: the suggested rectangle has the size from `get_dpi_scaled_size()`,
        and a position chosen by the OS, ie: to keep the window under the pointer while dragging it.
        """
        rect = cast(lparam, POINTER(RECT)).contents
        x, y, w, h = rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        geomlog("WM_DPICHANGED: dpi=%i, suggested frame=%s", dpi, (x, y, w, h))
        if not self.minimized:
            flags = win32con.SWP_NOACTIVATE | win32con.SWP_NOOWNERZORDER | win32con.SWP_NOZORDER
            SetWindowPos(hwnd, 0, x, y, w, h, flags)
        # the scaling of a monitor may have changed, the server may need a new DPI:
        if display := self.get_subsystem("display"):
            display.screen_size_changed()

    def key_message(self, msg: int, vk_code: int, lparam: int) -> bool:
        """
        emits the `key` signal for this key message,
        returns `True` if `DefWindowProc` should not see it
        """
        # `GetMessageTime` is signed, `MSG.time` is not:
        key_message = KeyMessage(msg, vk_code, lparam, GetMessageTime() & 0xffffffff)
        previous_key_message = self.last_key_message
        self.last_key_message = key_message
        # `AltGr` comes with a fake left `Control` (see `xpra.client.win32.altgr`),
        # which is normally followed by the right `Alt` key, but check both neighbours:
        if vk_code == win32con.VK_CONTROL and (
            is_altgr_fake_control(key_message, peek_key_message(self.hwnd))
            or is_altgr_fake_control(key_message, previous_key_message)
        ):
            keylog("dropping the fake Control_L generated by AltGr")
            add_altgr_layout(GetKeyboardLayout(0) or 0)
            return True
        extended = key_message.is_extended()
        scancode = (lparam >> 16) & 0xff
        string, local_string = get_key_strings(vk_code)
        keyname = get_keyname(vk_code, scancode, extended, string, local_string)
        log("vk_code: %d, string=%r, local_string=%r, scancode=%i, extended=%s, keyname=%r",
            vk_code, string, local_string, scancode, extended, keyname)
        pressed = msg in (win32con.WM_KEYDOWN, win32con.WM_SYSKEYDOWN)
        self.emit("key", keyname, pressed, vk_code, local_string, scancode, extended)
        # for `WM_SYSKEY*` messages, the key belongs to the remote application:
        # don't let `DefWindowProc` enter menu mode (`Alt`, `F10`)
        # or close the window locally (`Alt`+`F4`)
        return msg in (win32con.WM_SYSKEYDOWN, win32con.WM_SYSKEYUP)

    def wnd_proc_cb(self, hwnd: int, msg: int, wparam: int, lparam) -> int:
        msg_str = WM_MESSAGES.get(msg, str(msg))
        log("wnd_proc_cb(%i, %s, %i, %#x)", hwnd, msg_str, wparam, lparam)
        try:
            if msg == win32con.WM_SYSCOMMAND and (action := get_command_action(wparam)):
                self.emit("menu-action", action)
                return 0
            if msg == win32con.WM_INITMENUPOPUP and (lparam >> 16) & 0xffff:
                # the system menu is about to be shown, update our checkboxes:
                # (and let `DefWindowProc` update the standard items)
                update_checks(wparam, self.get_menu_states())
            if msg == win32con.WM_GETMINMAXINFO and lparam:
                self.apply_size_constraints(hwnd, lparam)
                return 0
            if msg == WM_GETDPISCALEDSIZE and lparam:
                return int(self.get_dpi_scaled_size(hwnd, wparam, lparam))
            if msg == WM_DPICHANGED and lparam:
                self.dpi_changed(hwnd, wparam & 0xffff, lparam)
                return 0
            if msg == win32con.WM_SETCURSOR and (lparam & 0xffff) == win32con.HTCLIENT and self.hcursor:
                # only over the window contents,
                # `DefWindowProcW` sets the resize cursors over the borders:
                SetCursor(self.hcursor)
                return 1
            if msg in (win32con.WM_ENTERSIZEMOVE, win32con.WM_ENTERMENULOOP):
                # entering a native modal loop (window drag/resize, or system /
                # popup menu tracking): keep GLib serviced for its duration, then
                # let DefWindowProc run the loop:
                self.start_modal_loop()
            if msg in (win32con.WM_EXITSIZEMOVE, win32con.WM_EXITMENULOOP):
                self.stop_modal_loop()
                # the modal loop consumes the button release that ends it:
                self.release_pressed_buttons()
            if msg == win32con.WM_WINDOWPOSCHANGING and lparam:
                wp = cast(lparam, POINTER(WINDOWPOS)).contents
                if self._below:
                    # re-assert "always on bottom" on every pending z-order change
                    # (there is no persistent/"sticky" HWND_BOTTOM, unlike HWND_TOPMOST):
                    wp.hwndInsertAfter = win32con.HWND_BOTTOM
                if not wp.flags & win32con.SWP_NOSIZE:
                    # `DefWindowProcW` ignores a minimum track size smaller than `SM_CXMIN`,
                    # (only `CreateWindowExW` honours it) so a window mapped at 1x1 would be enlarged:
                    requested = wp.cx, wp.cy
                    result = DefWindowProcW(hwnd, msg, wparam, lparam)
                    wp.cx, wp.cy = undo_system_min_size(requested, (wp.cx, wp.cy), self._min_track_size)
                    return result
                # otherwise, falls through to DefWindowProcW
            if msg == win32con.WM_CLOSE:
                self.emit("closed")
                return 0
            if msg == win32con.WM_MOVE:
                x = lparam & 0xffff
                y = (lparam >> 16) & 0xffff
                if x >= 2**15:
                    x = x - 2**16
                if y >= 2**15:
                    y = y - 2**16
                if handle_move(self, x, y):
                    return 0
            if msg == win32con.WM_SIZE:
                width = lparam & 0xffff
                height = (lparam >> 16) & 0xffff
                self._requested_size = None
                log("WM_SIZE %r: %ix%i", SIZE_SUBCOMMAND.get(wparam, str(wparam)), width, height)
                if handle_size(self, wparam, width, height):
                    return 0
            if msg == win32con.WM_SETFOCUS:
                self.emit("focused")
            if msg == win32con.WM_KILLFOCUS:
                self.emit("focus-lost")
            if msg == win32con.WM_ACTIVATE:
                log("%s: %s", msg_str, ACTIVATION.get(wparam, "unknown"))
            if msg == win32con.WM_CAPTURECHANGED and self._releasing_capture:
                # we're the ones releasing it at the end of a drag:
                log("drag capture released")
            elif (msg == win32con.WM_ACTIVATEAPP and not wparam) or msg in (win32con.WM_CAPTURECHANGED, win32con.WM_CANCELMODE):
                # we don't confine the pointer to grabbed popups,
                # so clicking another application must dismiss them:
                # (`WM_ACTIVATEAPP` is sent to all our windows, the first one dismisses the popups)
                if wm := self.get_subsystem("window"):
                    wm.grab_cancelled(msg_str)
            if msg == win32con.WM_MOUSEACTIVATE and GetWindowLongW(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_NOACTIVATE:
                # Deliver the mouse event without activating the popup.
                return win32con.MA_NOACTIVATE
            if msg == win32con.WM_MOUSEMOVE:
                x, y = get_xy_lparam(lparam)
                vkeys = get_vk_mask(wparam)
                buttons = get_vk_buttons(wparam)
                self.emit("mouse-move", x, y, vkeys, buttons)
            if msg in (
                win32con.WM_LBUTTONDBLCLK, win32con.WM_MBUTTONDBLCLK, win32con.WM_RBUTTONDBLCLK,
            ):
                # should be handled as fast clicks and trigger double-clicks on the server
                pass
            if msg in (
                win32con.WM_LBUTTONDOWN, win32con.WM_MBUTTONDOWN, win32con.WM_RBUTTONDOWN,
                win32con.WM_LBUTTONUP, win32con.WM_MBUTTONUP, win32con.WM_RBUTTONUP,
            ):
                button = BUTTON_MAP.get(msg, 0)
                assert button > 0
                pressed = msg in (win32con.WM_LBUTTONDOWN, win32con.WM_MBUTTONDOWN, win32con.WM_RBUTTONDOWN)
                x, y = get_xy_lparam(lparam)
                vkeys = get_vk_mask(wparam)
                buttons = get_vk_buttons(wparam)
                if pressed:
                    self._pressed_buttons.add(button)
                else:
                    self._pressed_buttons.discard(button)
                self.emit("mouse-click", button, pressed, x, y, vkeys, buttons)
                self.update_drag_capture(hwnd, pressed, buttons)
            if msg in (
                # non-client area events:
                win32con.WM_NCLBUTTONDOWN, win32con.WM_NCLBUTTONDBLCLK, win32con.WM_NCLBUTTONUP,
                win32con.WM_NCMBUTTONDOWN, win32con.WM_NCMBUTTONDBLCLK, win32con.WM_NCMBUTTONUP,
                win32con.WM_NCRBUTTONDOWN, win32con.WM_NCRBUTTONDBLCLK, win32con.WM_NCRBUTTONUP,
                WM_NCXBUTTONDOWN, WM_NCXBUTTONDBLCLK, WM_NCXBUTTONUP,
            ):
                log("non-client area event: %s", WNDPROC_EVENT_NAMES.get(msg, msg))
            if msg in (win32con.WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                vertical = msg == win32con.WM_MOUSEWHEEL
                vkeys = get_vk_mask(wparam & 0xffff)
                # signed multiples of `WHEEL_DELTA` (120): positive is up, or right
                delta = to_signed_coordinate((wparam >> 16) & 0xffff)
                # unlike the button messages, the position is in screen coordinates:
                pos = POINT(*get_xy_lparam(lparam))
                ScreenToClient(self.hwnd, byref(pos))
                self.emit("wheel", pos.x, pos.y, vertical, vkeys, delta)
            # like GTK, leave `Alt`+`F4` (close) and `Alt`+`Space` (system menu) to `DefWindowProc`,
            # but not with other modifiers, which may be shortcuts (ie: `Alt`+`Shift`+`F4`):
            local_syskey = (
                msg in (win32con.WM_SYSKEYDOWN, win32con.WM_SYSKEYUP) and wparam in LOCAL_SYSKEYS
                and not (GetKeyState(win32con.VK_SHIFT) & 0x8000)
                and not (GetKeyState(win32con.VK_CONTROL) & 0x8000)
            )
            if msg == win32con.WM_SYSCHAR and wparam != ord(" "):
                # generated by `TranslateMessage` from `WM_SYSKEYDOWN`,
                # `DefWindowProc` would treat it as a menu mnemonic and beep:
                return 0
            # keys pressed while `Alt` is held (and `F10`) arrive as `WM_SYSKEY*` messages:
            key_msgs = (win32con.WM_KEYDOWN, win32con.WM_KEYUP, win32con.WM_SYSKEYDOWN, win32con.WM_SYSKEYUP)
            if msg in key_msgs and not local_syskey and self.key_message(msg, wparam, lparam):
                return 0
            if msg == win32con.WM_ERASEBKGND:
                log("skipped erase background")
                return 1
            if msg == win32con.WM_PAINT:
                ps = PAINTSTRUCT()
                hdc = BeginPaint(self.hwnd, byref(ps))
                backing = self.backing
                log("paint hdc=%#x, backing=%s", hdc, backing)
                if backing:
                    backing.paint(hdc)
                EndPaint(self.hwnd, byref(ps))
                return 0
            if msg == win32con.WM_GETICON:
                if self.hicon:
                    return self.hicon
                return 0
            if msg == win32con.WM_DESTROY:
                # Cleanup GDI resources (bitmaps, DCs, icons)
                # but NOT the window class yet
                log("WM_DESTROY: cleaning up GDI resources")
                self.clear_app_id(hwnd)
                self.cleanup()
                # Don't return 0 here - let DefWindowProc handle it
            if msg == win32con.WM_NCDESTROY:
                # This is the LAST message - window is fully destroyed
                log("WM_NCDESTROY: will unregister window class")
                # Use GLib idle to defer until message handler completes
                GLib.idle_add(self.cleanup_class)
                return 0
        except Exception:
            log.error("Error handling %s message", msg_str, exc_info=True)
        return DefWindowProcW(hwnd, msg, wparam, lparam)

    def update_metadata(self, metadata: typedict):
        self.metadata.update(metadata)
        self.set_metadata(metadata)

    def set_metadata(self, metadata: typedict):
        if "title" in metadata:
            SetWindowTextW(self.hwnd, metadata.strget("title", ""))
        if "size-constraints" in metadata:
            self.size_constraints = typedict(metadata.dictget("size-constraints"))
        if "transient-for" in metadata:
            self.apply_transient_for(metadata.intget("transient-for"))
        if "maximized" in metadata and (maximized := metadata.boolget("maximized")) != self.maximized:
            # set first so that `WM_SIZE` does not send it back,
            # and only when it changes: `SW_RESTORE` would also restore a minimized window
            self.maximized = maximized
            ShowWindow(self.hwnd, win32con.SW_MAXIMIZE if maximized else win32con.SW_RESTORE)
        if "fullscreen-monitors" in metadata:
            self.fullscreen_monitors = metadata.inttupleget("fullscreen-monitors")
        if "fullscreen" in metadata:
            self.set_fullscreen(metadata.boolget("fullscreen"))
        if "iconic" in metadata and (iconic := metadata.boolget("iconic")) != self.minimized:
            # `WM_SIZE` updates `self.minimized` and unmaps / maps the window, as the GTK3 client does,
            # and `SW_RESTORE` must not be used unless minimized: it would also restore a maximized window
            ShowWindow(self.hwnd, win32con.SW_MINIMIZE if iconic else win32con.SW_RESTORE)
        if "decorations" in metadata:
            self.set_decorations(metadata.boolget("decorations", True))

        # a z-order change must not move the focus:
        # the server also sends `above` for override-redirect windows,
        # and activating a popup takes the focus away from its parent, which closes the popup
        zorder_flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
        if "above" in metadata:
            self._above = metadata.boolget("above")
            change = win32con.HWND_TOPMOST if self._above else win32con.HWND_NOTOPMOST
            SetWindowPos(self.hwnd, change, 0, 0, 0, 0, zorder_flags)

        if "below" in metadata:
            self._below = metadata.boolget("below")
            if self._below:
                # the `WM_WINDOWPOSCHANGING` handler in `wnd_proc_cb` re-asserts this
                # on every subsequent z-order change, since there is no persistent
                # "always on bottom" flag equivalent to `HWND_TOPMOST`:
                SetWindowPos(self.hwnd, win32con.HWND_BOTTOM, 0, 0, 0, 0, zorder_flags)
            # clearing `_below` needs no HWND action: the next natural z-order
            # change simply stops being overridden

        if "shaded" in metadata:
            # no win32 equivalent, would need to be reimplemented manually
            # (resize down to the titlebar and restore) - not attempted in this pass
            pass

        if "sticky" in metadata:
            # visible on all virtual desktops: would require the undocumented
            # IVirtualDesktopManager COM interface - not attempted in this pass
            pass

        if "skip-taskbar" in metadata:
            self.set_skip_taskbar(metadata.boolget("skip-taskbar"))

        if "skip-pager" in metadata:
            # no win32 equivalent to an X11 pager / virtual-desktop overview
            pass

        if "window-type" in metadata:
            self.set_window_type(metadata.strtupleget("window-type"))

        if "shape" in metadata:
            self.set_shape(metadata.dictget("shape", {}))

        if "attention-requested" in metadata:
            self.set_attention_requested(metadata.boolget("attention-requested"))

    def apply_transient_for(self, wid: int) -> None:
        if not self.hwnd:
            return
        owner_hwnd = 0
        if wid:
            wm = self.get_subsystem("window")
            owner = wm.get_window(wid) if wm else None
            owner_hwnd = getattr(owner, "hwnd", 0) or 0
        log("apply_transient_for(%#x) owner hwnd=%#x", wid, owner_hwnd)
        SetWindowLongPtrValueW(self.hwnd, GWLP_HWNDPARENT, owner_hwnd)
        self._owned = bool(owner_hwnd)
        self._apply_toolwindow()

    def set_fullscreen(self, fullscreen: bool) -> None:
        if fullscreen == self.fullscreen or not self.hwnd:
            self.fullscreen = fullscreen
            return
        self.fullscreen = fullscreen
        if fullscreen:
            self._pre_fullscreen_geom = (self.x, self.y, self.width, self.height)
            left, top, right, bottom = self._get_fullscreen_rect()
            flags = win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE
            SetWindowPos(self.hwnd, 0, left, top, right - left, bottom - top, flags)
        else:
            geom = self._pre_fullscreen_geom or (self.x, self.y, self.width, self.height)
            self._pre_fullscreen_geom = None
            self.move_resize(*geom)

    def get_server_geometry(self) -> tuple[tuple[int, int, int, int], tuple[int, int]]:
        """ the geometry in server coordinates, and the scaled position before the server offset """
        geometry = (self.x, self.y, self.width, self.height)
        display = self.get_subsystem("display")
        if not display:
            return geometry, geometry[:2]
        raw_position = display.cp(self.x, self.y)
        # the backing has the server size, which may not round-trip with fractional scaling:
        server_size = self.backing.size if self.backing else (0, 0)
        size = self.clamp_backing_size(to_server_size(display, self.width, self.height, server_size))
        return display.get_server_position(raw_position) + size, raw_position

    def get_server_monitor_position(self) -> dict[str, Any]:
        monitor = self.get_monitor_position()
        if monitor and (display := self.get_subsystem("display")):
            monitor["position"] = display.cp(*monitor["position"])
        return monitor

    def send_configure(self) -> None:
        wm = self.get_subsystem("window")
        if not wm:
            return
        if self.is_readonly():
            geomlog("send_configure() skipped in read-only mode, state updates dropped: %s", self.state_updates)
            self.state_updates = {}
            return
        geometry, raw_position = self.get_server_geometry()
        geomlog("send_configure() geometry=%s", geometry)
        config = {
            "state": self.state_updates,
            "geometry": geometry,
            "resize-counter": self.resize_counter,
            "raw-position": raw_position,
        }
        # the backing's encoding properties change with the render size:
        if props := self.pop_client_properties():
            config["properties"] = props
        if monitor := self.get_server_monitor_position():
            config["monitor"] = monitor
        wm.send(WINDOW_CONFIGURE, self.wid, config)
        # we have consumed it, so we can reset it now:
        self.state_updates = {}

    def get_monitor_position(self) -> dict[str, Any]:
        if not self.hwnd:
            return {}
        try:
            hmonitor = MonitorFromWindow(self.hwnd, win32con.MONITOR_DEFAULTTONEAREST)
            index = EnumDisplayMonitors().index(hmonitor)
            left, top = GetMonitorInfo(hmonitor)["Monitor"][:2]
        except (OSError, ValueError):
            geomlog("failed to resolve monitor for window %#x", self.hwnd, exc_info=True)
            return {}
        return {"index": index, "position": (self.x - left, self.y - top)}

    def _get_fullscreen_rect(self) -> tuple[int, int, int, int]:
        # best-effort multi-monitor span: `fullscreen_monitors` is a 4-tuple of
        # monitor indices (top, bottom, left, right); monitor index ordering from
        # `EnumDisplayMonitors()` is not guaranteed to match the server's enumeration,
        # this is an inherent limitation shared with the X11 implementation:
        monitors = self.fullscreen_monitors
        if len(monitors) == 4:
            try:
                handles = EnumDisplayMonitors()
                rects = [GetMonitorInfo(handles[i])["Monitor"] for i in monitors]
                lefts, tops, rights, bottoms = zip(*rects)
                return min(lefts), min(tops), max(rights), max(bottoms)
            except (IndexError, OSError):
                geomlog("invalid fullscreen-monitors %s, using single monitor", monitors, exc_info=True)
        hmonitor = MonitorFromWindow(self.hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        return GetMonitorInfo(hmonitor)["Monitor"]

    def set_decorations(self, decorated: bool) -> None:
        if not self.hwnd or self.is_OR():
            return
        self.apply_decorations(self.hwnd, decorated)

    def apply_decorations(self, hwnd: int, decorated: bool) -> None:
        """
        Add or remove the native frame, and the edges.
        The window contents stay where they are, with the same size:
        only the window frame around them changes.
        """
        exstyle = GetWindowLongW(hwnd, win32con.GWL_EXSTYLE)
        style, new_exstyle = get_decoration_styles(self.style, exstyle, decorated)
        if style == self.style and new_exstyle == exstyle:
            return
        flags = win32con.SWP_NOZORDER | win32con.SWP_NOOWNERZORDER | win32con.SWP_NOACTIVATE | win32con.SWP_FRAMECHANGED
        rect = RECT()
        origin = POINT(0, 0)
        keep_size = not (self.minimized or self.maximized or self.fullscreen)
        keep_size = keep_size and GetClientRect(hwnd, byref(rect)) and ClientToScreen(hwnd, byref(origin))
        geomlog("apply_decorations(%#x, %s) style=%#x, exstyle=%#x, client=%s",
                hwnd, decorated, style, new_exstyle, (origin.x, origin.y, rect.right, rect.bottom))
        self.style = style
        SetWindowLongA(hwnd, win32con.GWL_STYLE, style)
        SetWindowLongA(hwnd, win32con.GWL_EXSTYLE, new_exstyle)
        if not keep_size:
            # the system sets the size and position:
            SetWindowPos(hwnd, 0, 0, 0, 0, 0, flags | win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
            return
        x, y, w, h = system_geometry(origin.x, origin.y, rect.right, rect.bottom, style, new_exstyle,
                                     dpi=get_frame_dpi(hwnd))
        SetWindowPos(hwnd, 0, x, y, w, h, flags)

    def _apply_toolwindow(self) -> None:
        if not self.hwnd:
            return
        if self.is_OR():
            # override-redirect windows keep the styles they were created with:
            return
        want = self._skip_taskbar or self.is_toolwindow_type()
        exstyle = GetWindowLongW(self.hwnd, win32con.GWL_EXSTYLE)
        # `WS_EX_APPWINDOW` takes precedence over `WS_EX_TOOLWINDOW` for the taskbar,
        # so the two bits must be switched together:
        if want:
            new_exstyle = (exstyle | win32con.WS_EX_TOOLWINDOW) & ~win32con.WS_EX_APPWINDOW
        else:
            new_exstyle = (exstyle | win32con.WS_EX_APPWINDOW) & ~win32con.WS_EX_TOOLWINDOW
        if new_exstyle == exstyle:
            return
        exstyle = new_exstyle
        was_focused = self.has_toplevel_focus()
        SetWindowLongA(self.hwnd, win32con.GWL_EXSTYLE, exstyle)
        if not IsWindowVisible(self.hwnd):
            # not mapped yet (ie: metadata applied from `create()`),
            # the taskbar picks up the new style when `show_all()` maps it:
            return
        # the taskbar / alt-tab list doesn't reliably refresh from SWP_FRAMECHANGED alone
        # for this bit, a hide/show cycle is the documented workaround:
        ShowWindow(self.hwnd, win32con.SW_HIDE)
        ShowWindow(self.hwnd, win32con.SW_SHOW if was_focused else win32con.SW_SHOWNOACTIVATE)

    def set_skip_taskbar(self, skip_taskbar: bool) -> None:
        self._skip_taskbar = skip_taskbar
        self._apply_toolwindow()

    def is_toolwindow_type(self) -> bool:
        if self._window_types & WINDOW_TYPE_TOOLWINDOW:
            return True
        return self._owned and bool(self._window_types & OWNED_WINDOW_TYPE_TOOLWINDOW)

    def set_window_type(self, window_types) -> None:
        self._window_types = set(window_types)
        self._apply_toolwindow()

    def set_shape(self, shape: dict) -> None:
        if not self.hwnd:
            return
        rectangles = shape.get("Bounding.rectangles")
        if not rectangles:
            # clear any custom shape, restore the default rectangular region:
            SetWindowRgn(self.hwnd, 0, True)
            return
        x_off, y_off = shape.get("x", 0), shape.get("y", 0)
        combined = 0
        for x, y, w, h in rectangles:
            rgn = CreateRectRgn(x_off + x, y_off + y, x_off + x + w, y_off + y + h)
            if not combined:
                combined = rgn
            else:
                CombineRgn(combined, combined, rgn, RGN_OR)
                DeleteObject(rgn)
        if combined:
            # ownership of `combined` transfers to the HWND on success:
            SetWindowRgn(self.hwnd, combined, True)

    def get_info(self) -> dict[str, Any]:
        attributes = [a for a, v in (
            ("fullscreen", self.fullscreen),
            ("maximized", self.maximized),
            ("minimized", self.minimized),
            ("above", self._above),
            ("below", self._below),
            ("skip-taskbar", self._skip_taskbar),
            ("focused", self.has_toplevel_focus()),
        ) if v]
        return {
            "hwnd": self.hwnd,
            "override-redirect": self.is_OR(),
            "position": (self.x, self.y),
            "size": (self.width, self.height),
            "pixel-depth": self.pixel_depth,
            "has-alpha": self.alpha,
            "attributes": attributes,
        }

    def has_system_menu(self) -> bool:
        return bool(self.style & win32con.WS_SYSMENU)

    def can_show_border(self) -> bool:
        # only the OpenGL backing renders the border:
        return self.border is not None and bool(getattr(self, "is_GL", lambda: False)())

    def get_menu_states(self) -> dict[str, bool]:
        # the state of the checkbox items of xpra's window menu:
        kb = self.get_subsystem("keyboard")
        wm = self.get_subsystem("window")
        return {
            "fullscreen": self.fullscreen,
            "above": self._above,
            "keyboard-grab": bool(kb and kb.grabbed),
            "pointer-grab": bool(wm and wm.pointer_grabbed == self.wid),
            "border": bool(self.border and self.border.shown),
        }

    def get_window_info(self) -> dict[str, Any]:
        # the data shown by the "Window Information" dialog:
        info = self.get_info()
        state = [a for a in info["attributes"] if a != "focused"]
        window_info: dict[str, Any] = {
            "wid": str(self.wid),
            "title": self.metadata.strget("title", ""),
            "override-redirect": self.is_OR(),
            "state": csv(state) or "none",
            "focused": "focused" in info["attributes"],
            "pixel-depth": str(self.pixel_depth or 24),
            "alpha": bool(self.alpha),
            "opengl": bool(getattr(self, "is_GL", lambda: False)()),
            "geometry": geom_str((self.x, self.y, self.width, self.height)),
            "max-size": csv(self.max_window_size or ()),
            "size-constraints": hsc(self.size_constraints),
        }
        rect = RECT()
        if self.hwnd and GetWindowRect(self.hwnd, byref(rect)):
            outer = (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
            window_info["outer-geometry"] = geom_str(outer)
        window_info.update(get_backing_info(self.backing))
        return window_info

    def set_attention_requested(self, attention: bool) -> None:
        if attention == self.attention_requested:
            return
        self.attention_requested = attention
        log("set_attention_requested(%s) hwnd=%s", attention, self.hwnd)
        self.flash_window(attention)

    def flash_window(self, flash: bool) -> None:
        if not self.hwnd:
            return
        fwi = FLASHWINFO()
        fwi.cbSize = sizeof(FLASHWINFO)
        fwi.hwnd = self.hwnd
        # `FLASHW_TIMERNOFG` stops the flashing as soon as the window comes to the foreground:
        fwi.dwFlags = (FLASHW_ALL | FLASHW_TIMERNOFG) if flash else FLASHW_STOP
        fwi.uCount = 0
        fwi.dwTimeout = 0
        FlashWindowEx(byref(fwi))

    def set_alert_state(self, alert_state: bool) -> None:
        if not self.hwnd:
            return
        # don't stop the flashing if the window is still asking for attention:
        self.flash_window(alert_state or self.attention_requested)
        # the OpenGL backing also renders an in-window alert overlay,
        # so it needs a repaint to pick the new state up:
        if (backing := self.backing) and backing.alert_state != alert_state:
            backing.alert_state = alert_state
            self.redraw()

    def draw_region(self, x: int, y: int, width: int, height: int,
                    coding: str, img_data, rowstride: int,
                    options: typedict, callbacks: MutableSequence[Callable]):
        backing = self.backing
        if not backing:
            fire_paint_callbacks(callbacks, False, "window does not have a backing!")
            return
        if coding == "void":
            fire_paint_callbacks(callbacks)
            return
        if options.intget("flush", 0) == 0:
            callbacks.append(self.draw_callback)

        backing.draw_region(x, y, width, height, coding, img_data, rowstride, options, callbacks)

    def draw_callback(self, success: int | bool, message: str):
        if success and self.hwnd:
            GLib.idle_add(self.redraw)

    def redraw(self) -> None:
        InvalidateRect(self.hwnd, None, True)

    def eos(self):
        if backing := self.backing:
            backing.eos()

    def move_resize(self, x: int, y: int, w: int, h: int, resize_counter: int = 0,
                    server_size: tuple[int, int] | None = None) -> None:
        """
        `w` and `h` are in window pixels,
        `server_size` is the size the server asked for, if it is the one resizing the window:
        with fractional scaling, several server sizes map to the same window size.
        """
        if resize_counter:
            # not set for local changes: (ie: `rescale_window`)
            self.resize_counter = resize_counter
        if not self.hwnd:
            return
        # in read-only mode, this is the only size allowed (see `apply_size_constraints`):
        self._requested_size = w, h
        exstyle = GetWindowLongW(self.hwnd, win32con.GWL_EXSTYLE)
        wx, wy, ww, wh = system_geometry(x, y, w, h, self.style, exstyle, dpi=get_frame_dpi(self.hwnd))
        flags = win32con.SWP_NOACTIVATE | win32con.SWP_NOOWNERZORDER | win32con.SWP_NOZORDER
        geomlog("move_resize%s system geometry=%s", (x, y, w, h, resize_counter, server_size), (wx, wy, ww, wh))
        # `WM_SIZE` is sent from within `SetWindowPos`, and uses the server size to update the backing,
        # but it must not be used for any later resize: (ie: by the user)
        self._requested_server_size = server_size
        try:
            SetWindowPos(self.hwnd, 0, wx, wy, ww, wh, flags)
            # this triggers WM_MOVE / WM_SIZE, which update self.x/y/width/height and the backing
            self.update_backing_server_size()
        finally:
            self._requested_server_size = None

    def update_backing_server_size(self) -> None:
        """
        The window size may not change when the server size does,
        ie: from 1193 to 1192 at 0.8, which are both 954 window pixels:
        there is no `WM_SIZE` to update the backing.
        """
        backing = self.backing
        server_size = self._requested_server_size
        if not backing or not server_size:
            return
        display = self.get_subsystem("display")
        size = self.clamp_backing_size(to_server_size(display, self.width, self.height, server_size))
        if size != backing.size:
            geomlog("update_backing_server_size() backing size changed from %s to %s", backing.size, size)
            self.update_backing_render_size(self.width, self.height)

    def resize(self, w: int, h: int, resize_counter: int = 0, server_size: tuple[int, int] | None = None) -> None:
        self.move_resize(self.x, self.y, w, h, resize_counter, server_size)

    def rescale_window(self, new_size_fn: Callable[[int, int], tuple[int, int]]) -> None:
        if not self.hwnd or not self.backing or self.minimized:
            return
        if self.maximized or self.fullscreen:
            self.update_backing_render_size(self.width, self.height)
            self.emit("resized")
            return
        self.resize(*new_size_fn(self.width, self.height))

    def update_drag_capture(self, hwnd: int, pressed: bool, buttons: Sequence[int]) -> None:
        """
        Capture the mouse while a button is held, like an X11 implicit grab:
        the motion and the release events keep coming to this window
        when the pointer leaves it, or when the application moves its window away from the pointer.
        Without the release, the server would think the button is still pressed.
        """
        captured = GetCapture() == hwnd
        if pressed and not captured:
            SetCapture(hwnd)
            log("SetCapture(%#x)", hwnd)
        elif not pressed and not buttons and captured:
            # (the button being released is no longer in `buttons`)
            self._releasing_capture = True
            try:
                ReleaseCapture()
            finally:
                self._releasing_capture = False
            log("ReleaseCapture() for %#x", hwnd)

    def release_pressed_buttons(self) -> None:
        """
        The native move / resize loop started by `initiate_moveresize`
        (and the menu loops) swallow the `WM_?BUTTONUP` message that ends them,
        so we never see the release of the button which started the drag.
        Send it now, otherwise both the pointer subsystem and the server
        would consider the button still pressed, and the next press would be dropped.
        """
        if not self._pressed_buttons or not self.hwnd:
            return
        pos = POINT()
        GetCursorPos(byref(pos))
        ScreenToClient(self.hwnd, byref(pos))
        for button in sorted(self._pressed_buttons):
            self._pressed_buttons.discard(button)
            log("releasing button %i swallowed by the modal loop", button)
            self.emit("mouse-click", button, False, pos.x, pos.y, (), tuple(sorted(self._pressed_buttons)))

    def initiate_moveresize(self, x_root: int, y_root: int, direction: int, button: int,
                            source_indication: int) -> None:
        geomlog("initiate_moveresize%s", (x_root, y_root, MOVERESIZE_DIRECTION_STRING.get(direction, direction),
                                          button, source_indication))
        if not self.hwnd:
            return
        if direction == MoveResize.CANCEL:
            # ends the native move / resize loop, if there is one:
            SendMessageW(self.hwnd, win32con.WM_CANCELMODE, 0, 0)
            return
        command = MOVERESIZE_SYSCOMMAND.get(direction, 0)
        if not command:
            geomlog.warn("Warning: unsupported moveresize direction %r", direction)
            return
        # let the native loop take over the pointer,
        # and use the current position since the server's coordinates may be stale:
        ReleaseCapture()
        pos = POINT()
        GetCursorPos(byref(pos))
        lparam = (pos.x & 0xffff) | ((pos.y & 0xffff) << 16)
        # posted rather than sent, so the modal loop runs from the message pump
        # and not from within this packet handler:
        PostMessageW(self.hwnd, win32con.WM_SYSCOMMAND, command, lparam)

    def apply_size_constraints(self, hwnd: int, lparam) -> None:
        info = cast(lparam, POINTER(MINMAXINFO)).contents
        # (this message is received before `CreateWindowExW` returns the `hwnd`)
        exstyle = GetWindowLongW(hwnd, win32con.GWL_EXSTYLE)
        frame = system_geometry(0, 0, 0, 0, self.style, exstyle, dpi=get_frame_dpi(hwnd))[2:]
        display = self.get_subsystem("display")
        to_local = display.sp if display else None
        fixed_size = None
        if self.is_readonly():
            # the size can only be changed by the server:
            fixed_size = self._requested_size or (self.width, self.height)
        (minw, minh), (maxw, maxh) = get_track_sizes(self.size_constraints, self.max_window_size, frame, to_local,
                                                     fixed_size)
        minw, minh = self._min_track_size = get_min_track_size((minw, minh), frame)
        geomlog("apply_size_constraints: frame=%s, fixed size=%s, min=%s, max=%s",
                frame, fixed_size, (minw, minh), (maxw, maxh))
        info.ptMinTrackSize.x = minw
        info.ptMinTrackSize.y = minh
        if maxw > 0 and maxh > 0:
            info.ptMaxTrackSize.x = maxw
            info.ptMaxTrackSize.y = maxh
        if fixed_size:
            # maximizing does not use the track sizes:
            info.ptMaxSize.x = maxw
            info.ptMaxSize.y = maxh

    def is_tray(self) -> bool:
        return False

    def is_GL(self) -> bool:
        # overridden by `GLWin32ClientWindow`:
        return False

    def is_OR(self) -> bool:
        return self.metadata.get("override-redirect", False)

    def freeze(self) -> None:
        """
        Called by the `window` subsystem on session logoff.
        Nothing to suspend here: iconifying would change the stacking order when restored.
        """

    def unfreeze(self) -> None:
        """
        Called by the `window` subsystem on session logon.
        """

    def get_window_handle(self) -> int:
        # the native window handle is simply our `HWND`:
        return int(self.hwnd) or 0

    def do_window_grab(self) -> None:
        """ the native part of the `window` subsystem's `window_grab` """
        # confine the pointer to the window (via `ClipCursor`),
        # but not for popups: the pointer must be able to reach their sub-menus
        handle = self.get_window_handle()
        if self.is_OR():
            grablog("do_window_grab() handle=%#x, override-redirect: pointer not confined", handle)
        else:
            grabbed = pointer_grab(handle)
            grablog("do_window_grab() handle=%#x, pointer_grab=%s", handle, grabbed)
        # also grab the keyboard so the user can't Alt-Tab / Super away:
        # (the `WH_KEYBOARD_LL` hook swallows Win/Tab keys while `grabbed` and focused)
        if kb := self.get_subsystem("keyboard"):
            kb.grabbed = True

    def do_window_ungrab(self) -> None:
        """ the native part of the `window` subsystem's `window_ungrab` """
        handle = self.get_window_handle()
        grablog("do_window_ungrab() handle=%#x", handle)
        pointer_ungrab(handle)
        if kb := self.get_subsystem("keyboard"):
            kb.grabbed = False

    def show_all(self):
        # the server sends X11-style geometry (the position of the window
        # *contents*); adding native decorations on top can push the title bar
        # above the top of the screen, leaving the window impossible to move.
        # Nudge it back so the title bar stays reachable:
        self.ensure_titlebar_onscreen()
        # `WS_EX_NOACTIVATE` only stops mouse clicks from activating the window,
        # `SW_SHOW` would still activate override-redirect windows:
        ShowWindow(self.hwnd, win32con.SW_SHOWNA if self.is_OR() else win32con.SW_SHOW)
        UpdateWindow(self.hwnd)
        # InvalidateRect(self.hwnd, None, True)

    def start_modal_loop(self) -> None:
        if self.hwnd:
            start_modal_message_pump(self.hwnd)

    def stop_modal_loop(self) -> None:
        if self.hwnd:
            stop_modal_message_pump(self.hwnd)

    # keep at least this many pixels of the window (and its title bar) on-screen:
    MIN_ONSCREEN = 48

    def ensure_titlebar_onscreen(self) -> None:
        # override-redirect windows (menus, tooltips, combos) must stay exactly
        # where the server places them - never nudge those:
        if not self.hwnd or self.is_OR():
            return
        rect = RECT()
        if not GetWindowRect(self.hwnd, byref(rect)):
            return
        # `RECT` fields are signed 32-bit values, read them directly:
        # (unlike the 16-bit packed values in a `WM_MOVE` lparam)
        x1, y1, x2, y2 = rect.left, rect.top, rect.right, rect.bottom
        w, h = x2 - x1, y2 - y1
        if w <= 0 or h <= 0:
            return
        hmonitor = MonitorFromWindow(self.hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        try:
            wl, wt, wr, wb = GetMonitorInfo(hmonitor)["Work"]
        except (KeyError, OSError):
            geomlog("ensure_titlebar_onscreen() no monitor info", exc_info=True)
            return
        m = self.MIN_ONSCREEN
        nx, ny = x1, y1
        # vertical: the title bar is at the very top of the window, so the top
        # edge itself must stay within the work area:
        if y1 < wt:
            ny = wt
        elif y1 > wb - m:
            ny = wb - m
        # horizontal: keep at least `m` pixels of the window visible on each side:
        if x2 < wl + m:
            nx = wl + m - w
        elif x1 > wr - m:
            nx = wr - m
        if (nx, ny) != (x1, y1):
            geomlog("ensure_titlebar_onscreen() moving %s -> %s (work area=%s)",
                    (x1, y1), (nx, ny), (wl, wt, wr, wb))
            flags = win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE | win32con.SWP_NOOWNERZORDER
            SetWindowPos(self.hwnd, 0, nx, ny, 0, 0, flags)

    def has_toplevel_focus(self) -> bool:
        return bool(self.hwnd) and GetForegroundWindow() == self.hwnd

    def present(self) -> None:
        if not self.hwnd:
            return
        if self.is_OR():
            # override-redirect windows never take the focus:
            ShowWindow(self.hwnd, win32con.SW_SHOWNA)
            return
        if self.minimized:
            ShowWindow(self.hwnd, win32con.SW_RESTORE)
        else:
            ShowWindow(self.hwnd, win32con.SW_SHOW)
        SetForegroundWindow(self.hwnd)

    def restack(self, other_window, above: int = 0) -> None:
        if not self.hwnd:
            return
        flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
        other_hwnd = getattr(other_window, "hwnd", 0)
        if above:
            SetWindowPos(self.hwnd, other_hwnd or win32con.HWND_TOP, 0, 0, 0, 0, flags)
        elif other_hwnd:
            # there is no "insert before" in the win32 API,
            # so we place the other window above ourselves instead:
            SetWindowPos(other_hwnd, self.hwnd, 0, 0, 0, 0, flags)
        else:
            SetWindowPos(self.hwnd, win32con.HWND_BOTTOM, 0, 0, 0, 0, flags)

    def set_cursor(self, hcursor: int) -> None:
        """
        Use this cursor over the window contents, or the default one if `hcursor` is 0.
        """
        log("set_cursor(%#x) hwnd=%#x", hcursor, self.hwnd)
        self.hcursor = hcursor
        # `WM_SETCURSOR` only comes with the next pointer event,
        # so update it now if the pointer is already over the window contents:
        if self.hwnd and self.is_pointer_over_contents():
            SetCursor(hcursor or self.wc.hCursor)

    def is_pointer_over_contents(self) -> bool:
        pos = POINT()
        if not GetCursorPos(byref(pos)) or (WindowFromPoint(pos) or 0) != self.hwnd:
            return False
        rect = RECT()
        if not ScreenToClient(self.hwnd, byref(pos)) or not GetClientRect(self.hwnd, byref(rect)):
            return False
        return rect.left <= pos.x < rect.right and rect.top <= pos.y < rect.bottom

    def update_icon(self, img):
        iconlog("update_icon(%s) size=%s", img, img.size)
        self.hicon = img_to_hicon(img)
        iconlog("hicon=%#x", self.hicon)
        for size in (win32con.ICON_SMALL, win32con.ICON_BIG):
            old = SendMessageW(self.hwnd, win32con.WM_SETICON, size, self.hicon)
            if old in self.hicons:
                DestroyIcon(old)
                self.hicons.remove(old)
        self.hicons.add(self.hicon)

    def destroy(self) -> None:
        """Called by the client to initiate window destruction"""
        log("destroy() hwnd=%#x", self.hwnd)
        if hwnd := self.hwnd:
            self.hwnd = 0
            # Just destroy the window - cleanup happens in WM_NCDESTROY
            DestroyWindow(hwnd)
            # The message loop will handle the rest

    def cleanup(self) -> None:
        if backing := self.backing:
            self.backing = None
            backing.close()

        self.hicon = 0
        for hicon in tuple(self.hicons):
            DestroyIcon(hicon)
        self.hicons.clear()
        # the client destroys it once no window uses it anymore:
        self.hcursor = 0

        if hdc := self.hdc:
            self.hdc = 0
            DeleteDC(hdc)

    def cleanup_class(self) -> None:
        ca = self.class_atom
        wc = self.wc
        if ca and wc:
            self.class_atom = 0
            result = UnregisterClassW(wc.lpszClassName, self.module_handle)
            if not result:
                log.warn("UnregisterClassW failed: %s", get_last_error())


GObject.type_register(ClientWindow)
