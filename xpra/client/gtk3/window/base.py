# This file is part of Xpra.
# Copyright (C) 2026 Netflix, Inc.
# Copyright (C) 2011 Serviware (Arthur Huillet, <ahuillet@serviware.com>)
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os.path
from collections import deque
from time import monotonic
from typing import Any, NamedTuple
from collections.abc import Callable, Sequence

from cairo import RectangleInt, Region

from xpra.net.packet_type import WINDOW_MAP, WINDOW_UNMAP, WINDOW_CONFIGURE
from xpra.os_util import gi_import, WIN32, OSX, POSIX
from xpra.util.objects import typedict
from xpra.util.str_fn import bytestostr
from xpra.util.env import envint, envbool, first_time, ignorewarnings, IgnoreWarningsContext
from xpra.util.gobject import no_arg_signal
from xpra.util.thread import check_main_thread
from xpra.gtk.info import get_monitor_plug_name
from xpra.gtk.util import get_default_root_window
from xpra.gtk.window import set_visual
from xpra.gtk.cursors import new_cursor, make_cursor, get_default_cursor
from xpra.gtk.pixbuf import get_pixbuf_from_data
from xpra.common import (
    force_size_constraint, noop, is_covered_by_opaque_region,
)
from xpra.constants import MoveResize, MOVERESIZE_DIRECTION_STRING, SOURCE_INDICATION_STRING
from xpra.net.common import PacketElement
from xpra.client.gui.window_base import ClientWindowBase, NOT_REQUESTED
from xpra.client.gui.size_constraints import to_local_limit, to_server_size
from xpra.client.gtk3.frame_extents import get_frame_extents, get_window_frame_sizes, request_frame_extents
from xpra.client.gtk3.window.common import (
    use_x11_bindings, is_awt, is_popup, mask_buttons,
    WINDOW_NAME_TO_HINT, ALL_WINDOW_TYPES, BUTTON_MASK,
)
from xpra.platform.gui import (
    set_fullscreen_monitors, set_shaded,
    add_window_hooks, remove_window_hooks, set_window_opaque,
)
from xpra.log import Logger

Gtk = gi_import("Gtk")
Gdk = gi_import("Gdk")
Gio = gi_import("Gio")

focuslog = Logger("focus")
log = Logger("window")
iconlog = Logger("icon")
metalog = Logger("metadata")
statelog = Logger("state")
eventslog = Logger("events")
geomlog = Logger("geometry")
cursorlog = Logger("gtk", "client", "cursor")
alphalog = Logger("alpha")

HAS_X11_BINDINGS = False

prop_get = array_get = None
prop_set = prop_del = noop
X11Window = X11Core = None


if use_x11_bindings():
    try:
        from xpra.x11.error import xlog, verify_sync
        from xpra.x11.prop import array_get, prop_get, prop_set, prop_del
        from xpra.x11.bindings.core import X11CoreBindings, set_context_check, constants, get_root_xid
        from xpra.x11.bindings.window import X11WindowBindings

        X11Window = X11WindowBindings()
        X11Core = X11CoreBindings()
    except ImportError as x11e:
        log("x11 bindings", exc_info=True)
        # gtk util should have already logged a detailed warning
        log("cannot import the X11 bindings:")
        log(" %s", x11e)
    except RuntimeError as e:
        log("x11", exc_info=True)
        log.error(f"Error loading X11 bindings: {e}")
    else:
        set_context_check(verify_sync)
        HAS_X11_BINDINGS = True

        SubstructureNotifyMask = constants["SubstructureNotifyMask"]
        SubstructureRedirectMask = constants["SubstructureRedirectMask"]

AWT_DIALOG_WORKAROUND = envbool("XPRA_AWT_DIALOG_WORKAROUND", WIN32)
BREAK_MOVERESIZE = os.environ.get("XPRA_BREAK_MOVERESIZE", "Escape").split(",")
MOVERESIZE_GUESS_BUTTON = envbool("XPRA_MOVERESIZE_GUESS_BUTTON", True)
MOVERESIZE_X11 = envbool("XPRA_MOVERESIZE_X11", POSIX and not OSX)
MOVERESIZE_GDK = envbool("XPRA_MOVERESIZE_GDK", True)
# marks the buttons of a moveresize as not recorded yet,
# compared by identity since an empty list (no buttons pressed) is a valid value:
BUTTONS_NOT_RECORDED: list[int] = [-1]
MOVERESIZE_POLLING_DELAY = envint("XPRA_MOVERESIZE_POLLING_DELAY", 20)
DISPLAY_HAS_SCREEN_INDEX = POSIX and os.environ.get("DISPLAY", "").split(":")[-1].find(".") >= 0
# how long to wait for a window to show up where the server asked for it:
MOVE_TIMEOUT = envint("XPRA_MOVE_TIMEOUT", 500)
# only the newest moves matter, see `_shown_at`:
MAX_PENDING_MOVES = 1024
CLAMP_WINDOW_TO_SCREEN = envbool("XPRA_CLAMP_WINDOW_TO_SCREEN", True)
REPAINT_MAXIMIZED = envint("XPRA_REPAINT_MAXIMIZED", 0)
REFRESH_MAXIMIZED = envbool("XPRA_REFRESH_MAXIMIZED", True)
ICONIFY_LATENCY = envint("XPRA_ICONIFY_LATENCY", 150)
# how long to wait for the window manager to honour a deiconify request,
# before re-mapping the window instead (ie: muffin ignores them):
DEICONIFY_TIMEOUT = envint("XPRA_DEICONIFY_TIMEOUT", 250)

WINDOW_OVERFLOW_TOP = envbool("XPRA_WINDOW_OVERFLOW_TOP", False)
AWT_RECENTER = envbool("XPRA_AWT_RECENTER", True)


class PendingMove(NamedTuple):
    """ a move the server asked for, which is not known to be on screen yet """
    counter: int
    position: tuple[int, int]
    # when we stop waiting for it, see `MOVE_TIMEOUT`:
    deadline: float


def snap_to_increment(w: int, h: int, hints: dict, nearest: bool = False) -> tuple[int, int]:
    """snap dimensions to the resize increment grid: base + increment * N"""
    inc_w = hints.get("width_inc", 0)
    inc_h = hints.get("height_inc", 0)
    base_w = hints.get("base_width", 0)
    base_h = hints.get("base_height", 0)
    if inc_w > 1:
        ew = max(w - base_w, 0)
        if nearest:
            w = base_w + ((ew + inc_w // 2) // inc_w) * inc_w
        else:
            w -= ew % inc_w
    if inc_h > 1:
        eh = max(h - base_h, 0)
        if nearest:
            h = base_h + ((eh + inc_h // 2) // inc_h) * inc_h
        else:
            h -= eh % inc_h
    return w, h


def calculate_moveresize_data(direction: int | MoveResize, wx: int, wy: int, ww: int, wh: int,
                              dx: int, dy: int, minw: int, minh: int,
                              maxw: int, maxh: int) -> tuple[tuple, int, int]:
    if direction in (MoveResize.SIZE_BOTTOMRIGHT, MoveResize.SIZE_BOTTOM, MoveResize.SIZE_BOTTOMLEFT):
        # height will be set to: wh+dy
        dy = max(minh - wh, dy)
        dy = min(maxh - wh, dy)
    elif direction in (MoveResize.SIZE_TOPRIGHT, MoveResize.SIZE_TOP, MoveResize.SIZE_TOPLEFT):
        # height will be set to: wh-dy
        dy = min(wh - minh, dy)
        dy = max(wh - maxh, dy)
    if direction in (MoveResize.SIZE_BOTTOMRIGHT, MoveResize.SIZE_RIGHT, MoveResize.SIZE_TOPRIGHT):
        # width will be set to: ww+dx
        dx = max(minw - ww, dx)
        dx = min(maxw - ww, dx)
    elif direction in (MoveResize.SIZE_BOTTOMLEFT, MoveResize.SIZE_LEFT, MoveResize.SIZE_TOPLEFT):
        # width will be set to: ww-dx
        dx = min(ww - minw, dx)
        dx = max(ww - maxw, dx)
    if direction == MoveResize.MOVE:
        data = (wx + dx, wy + dy), ()
    elif direction == MoveResize.SIZE_BOTTOMRIGHT:
        data = (), (ww + dx, wh + dy)
    elif direction == MoveResize.SIZE_BOTTOM:
        data = (), (ww, wh + dy)
    elif direction == MoveResize.SIZE_BOTTOMLEFT:
        data = (wx + dx, wy), (ww - dx, wh + dy)
    elif direction == MoveResize.SIZE_RIGHT:
        data = (), (ww + dx, wh)
    elif direction == MoveResize.SIZE_LEFT:
        data = (wx + dx, wy), (ww - dx, wh)
    elif direction == MoveResize.SIZE_TOPRIGHT:
        data = (wx, wy + dy), (ww + dx, wh - dy)
    elif direction == MoveResize.SIZE_TOP:
        data = (wx, wy + dy), (ww, wh - dy)
    elif direction == MoveResize.SIZE_TOPLEFT:
        data = (wx + dx, wy + dy), (ww - dx, wh - dy)
    else:
        data = ()
    return data, dx, dy


GDK_MOVERESIZE_MAP = {int(d): we for d, we in {
    MoveResize.SIZE_TOPLEFT: Gdk.WindowEdge.NORTH_WEST,
    MoveResize.SIZE_TOP: Gdk.WindowEdge.NORTH,
    MoveResize.SIZE_TOPRIGHT: Gdk.WindowEdge.NORTH_EAST,
    MoveResize.SIZE_RIGHT: Gdk.WindowEdge.EAST,
    MoveResize.SIZE_BOTTOMRIGHT: Gdk.WindowEdge.SOUTH_EAST,
    MoveResize.SIZE_BOTTOM: Gdk.WindowEdge.SOUTH,
    MoveResize.SIZE_BOTTOMLEFT: Gdk.WindowEdge.SOUTH_WEST,
    MoveResize.SIZE_LEFT: Gdk.WindowEdge.WEST,
    # MOVERESIZE_SIZE_KEYBOARD,
}.items()}

# the cursor to use whilst we are dragging the window ourselves,
# matching the names that gdk's win32 backend uses for the same purpose:
MOVERESIZE_CURSOR_MAP: dict[int, str] = {int(d): name for d, name in {
    MoveResize.SIZE_TOPLEFT: "nw-resize",
    MoveResize.SIZE_TOP: "n-resize",
    MoveResize.SIZE_TOPRIGHT: "ne-resize",
    MoveResize.SIZE_RIGHT: "e-resize",
    MoveResize.SIZE_BOTTOMRIGHT: "se-resize",
    MoveResize.SIZE_BOTTOM: "s-resize",
    MoveResize.SIZE_BOTTOMLEFT: "sw-resize",
    MoveResize.SIZE_LEFT: "w-resize",
    MoveResize.MOVE: "move",
    MoveResize.MOVE_KEYBOARD: "move",
}.items()}


def make_window_cursor(cursor_data: Sequence, display=None) -> Gdk.Cursor | None:
    """
    The Gdk cursor for the cursor data the server sent us, scaled for the `display` subsystem,
    the default cursor if we fail to create it, or `None` to reset the cursor when there is no data.
    """
    if not cursor_data:
        return None
    cursor = None
    try:
        xscale, yscale = (display.xscale, display.yscale) if display else (1, 1)
        cursor = make_cursor(cursor_data, xscale, yscale)
        cursorlog(f"make_cursor(..)={cursor}")
    except Exception as e:
        cursorlog.warn("error creating cursor: %s (using default)", e, exc_info=True)
    return cursor or get_default_cursor()


def get_follow_window_types() -> Sequence[Gdk.WindowTypeHint]:
    types_strs: list[str] = os.environ.get(
        "XPRA_FOLLOW_WINDOW_TYPES",
        "DIALOG,MENU,TOOLBAR,DROPDOWN_MENU,POPUP_MENU,TOOLTIP,COMBO,DND"
    ).upper().split(",")
    if "*" in types_strs or "ALL" in types_strs:
        return ALL_WINDOW_TYPES
    types: list[Gdk.WindowTypeHint] = []
    for v in types_strs:
        if hint := WINDOW_NAME_TO_HINT.get(v, ""):
            types.append(hint)
        else:
            log.warn(f"Warning: invalid follow window type specified {v!r}")
    return tuple(types)


FOLLOW_WINDOW_TYPES = get_follow_window_types()


# noinspection PyTestUnpassedFixture
def noop_destroy() -> None:
    log.warn("Warning: window destroy called twice!")


def _get_monitor_index(monitor) -> int:
    display = monitor.get_display()
    for i in range(display.get_n_monitors()):
        if display.get_monitor(i) == monitor:
            return i
    return -1


class GTKClientWindowBase(ClientWindowBase, Gtk.Window):
    # the client subsystems this class looks up:
    SUBSYSTEMS: tuple[str, ...] = ("display", "keyboard", "ping", "pointer", "window")

    __gsignals__ = {
        "state-updated": no_arg_signal,
    }

    # maximum size of the actual window:
    MAX_VIEWPORT_DIMS = 16 * 1024, 16 * 1024
    # maximum size of the backing pixel buffer:
    MAX_BACKING_DIMS = 16 * 1024, 16 * 1024

    def init_window(self, metadata: typedict, client_props: typedict) -> None:
        # the size the server last asked for, in server pixels: see `get_known_server_size`
        self._requested_server_size: tuple[int, int] | None = None
        self.init_max_window_size()
        if self._override_redirect or is_popup(metadata):
            window_type = Gtk.WindowType.POPUP
        else:
            window_type = Gtk.WindowType.TOPLEVEL
        self.on_realize_cb = {}
        Gtk.Window.__init__(self, type=window_type)
        self.set_app_paintable(True)
        self.init_drawing_area()
        self.set_decorated(self._is_decorated(metadata))
        self._window_state = {}
        # the server counts the geometries it sends us from 1, for the geometry the window is created with:
        self._resize_counter = 1
        # the counter of the last geometry known to be on screen, see `get_shown_counter`
        self._shown_counter = 1
        # where the window is shown while the moves we asked for are pending, see `get_configure_counter`
        self._shown_position: tuple[int, int] | None = None
        # (the oldest ones are dropped if the window never shows up where we asked for, ie: Wayland)
        self._pending_moves: deque[PendingMove] = deque(maxlen=MAX_PENDING_MOVES)
        self._current_frame_extents = None
        self._monitor = None
        self._frozen: bool = False
        self._ondeiconify: list[Callable] = []
        self._follow = None
        self._follow_handler = 0
        self._follow_position = None
        self._follow_configure = None
        self.window_state_timer: int = 0
        self.send_iconify_timer: int = 0
        self.deiconify_timer: int = 0
        self._remapping = False
        self._server_iconify_pending = False
        self.remove_pointer_overlay_timer: int = 0
        self.show_pointer_overlay_timer: int = 0
        self.moveresize_timer: int = 0
        self.moveresize_polling_timer: int = 0
        # the buttons whose release we must not forward, because their press ended a moveresize:
        self.moveresize_swallow: set[int] = set()
        self.moveresize_event: tuple[int, int, int, int, list[int], int, int, int, int] | tuple = ()
        self.moveresize_data: tuple[tuple, tuple] | tuple = ()
        self.moveresize_cursor: str = ""
        # only set this initially:
        # (so the server can't make us kill just any pid!)
        watcher_pid = metadata.intget("watcher-pid", 0)
        if watcher_pid and HAS_X11_BINDINGS:
            def set_watcher_pid() -> None:
                log("using watcher pid=%i for wid=%#x", watcher_pid, self.wid)
                self.do_set_x11_property("_NET_WM_PID", "u32", watcher_pid)
            self.when_realized("watcher", set_watcher_pid)
        # add platform hooks
        self.connect_after("realize", self.on_realize)
        self.connect("unrealize", self.on_unrealize)
        self.connect("key-press-event", self.key_may_break_moveresize)
        self.connect("focus-out-event", self.focus_may_break_moveresize)
        self.add_events(self.get_window_event_mask())
        ClientWindowBase.init_window(self, metadata, client_props)

    def init_drawing_area(self) -> None:
        widget = Gtk.DrawingArea()
        widget.set_app_paintable(True)
        widget.set_size_request(*self._size)
        widget.show()
        self.drawing_area = widget
        self.init_widget_events(widget)
        self.add(widget)

    def repaint(self, x: int, y: int, w: int, h: int) -> None:
        if OSX:
            self.queue_draw_area(x, y, w, h)
            return
        widget = self.drawing_area
        # log("repaint%s widget=%s", (x, y, w, h), widget)
        if widget:
            widget.queue_draw_area(x, y, w, h)

    # can't be static because of method dispatch
    def get_window_event_mask(self) -> Gdk.EventMask:
        return Gdk.EventMask.STRUCTURE_MASK | Gdk.EventMask.PROPERTY_CHANGE_MASK

    def init_widget_events(self, widget) -> None:
        widget.add_events(self.get_window_event_mask())

        def motion(_w, event) -> bool:
            if self.moveresize_event:
                self.motion_moveresize(event.x_root, event.y_root, event.state)
            # must return False so the other handlers will run
            # ie: the `PointerWindow` also uses this signal
            return False

        widget.connect("motion-notify-event", motion)

        def configure_event(_w, event) -> bool:
            geomlog("widget configure_event: new size=%ix%i", event.width, event.height)
            if self._override_redirect or self._iconified or not self._been_mapped:
                return True
            x, y = self.get_drawing_area_geometry()[:2]
            geometry = x, y, max(1, event.width), max(1, event.height)
            if self._pos != (x, y) or self._size != geometry[2:4]:
                self.update_configure_geometry("widget configure event", geometry)
            return True

        widget.connect("configure-event", configure_event)
        widget.connect("draw", self.draw_widget)

    def draw_widget(self, widget, context) -> bool:
        raise NotImplementedError()

    def get_drawing_area_geometry(self) -> tuple[int, int, int, int]:
        raise NotImplementedError()

    def get_window_info(self) -> dict[str, Any]:
        # the data shown by the "Window Information" dialog:
        from xpra.client.gtk3.window.window_info import get_gtk_window_info
        return get_gtk_window_info(self)

    def init_max_window_size(self) -> None:
        """ used by GL windows to enforce a hard limit on window sizes """
        saved_mws = self.max_window_size
        # don't bother if the new limit is 16k or more,
        # except for OpenGL windows: 16k is the `GL_MAX_TEXTURE_SIZE` of most drivers
        # (the default limits of the other windows are 16k, they should not get a size hint from them)
        no_limit = 16 * 1024 + int(self.is_GL())

        def clamp_to(maxw: int, maxh: int):
            if maxw >= no_limit and maxh >= no_limit:
                return
            # only take into account the current max-window-size if non-zero:
            mww, mwh = self.max_window_size
            if mww > 0:
                maxw = min(mww, maxw)
            if mwh > 0:
                maxh = min(mwh, maxh)
            self.max_window_size = maxw, maxh

        # viewport is easy, measured in window pixels:
        clamp_to(*self.MAX_VIEWPORT_DIMS)
        # backing dimensions are harder,
        # we have to take scaling into account (if any):
        clamp_to(*to_local_limit(self, self.MAX_BACKING_DIMS))
        if self.max_window_size != saved_mws:
            log("init_max_window_size(..) max-window-size changed from %s to %s",
                saved_mws, self.max_window_size)
            log(" because of max viewport dims %s and max backing dims %s",
                self.MAX_VIEWPORT_DIMS, self.MAX_BACKING_DIMS)

    def _is_decorated(self, metadata: typedict) -> bool:
        # decide if the window type is POPUP or NORMAL
        # (show window decorations or not)
        if self._override_redirect:
            return False
        return metadata.boolget("decorations", True)

    def set_decorated(self, decorated: bool) -> None:
        was_decorated = self.get_decorated()
        if self._fullscreen and was_decorated and not decorated:
            # fullscreen windows aren't decorated anyway!
            # calling set_decorated(False) would cause it to get unmapped! (why?)
            pass
        else:
            Gtk.Window.set_decorated(self, decorated)
        if WIN32:
            # workaround for new window offsets:
            # keep the window contents where they were and adjust the frame
            # this generates a configure event which ensures the server has the correct window position
            wfs = get_window_frame_sizes()
            if wfs and decorated and not was_decorated:
                geomlog("set_decorated(%s) re-adjusting window location using %s", decorated, wfs)
                normal = wfs.get("normal")
                fixed = wfs.get("fixed")
                if normal and fixed:
                    nx, ny = normal
                    fx, fy = fixed
                    x, y = self.get_position()
                    Gtk.Window.move(self, max(0, x - nx + fx), max(0, y - ny + fy))

    def setup_window(self, *args) -> None:
        log("setup_window%s OR=%s", args, self._override_redirect)
        self.set_alpha()

        self.connect("property-notify-event", self.property_changed)
        self.connect("window-state-event", self.window_state_updated)

        # the window is created with the size the server asked for:
        self._requested_server_size = tuple(args[:2])
        # this will create the backing:
        ClientWindowBase.setup_window(self, *args)

        # try to honour the initial position
        geomlog("setup_window() position=%s, set_initial_position=%s, OR=%s, decorated=%s",
                self._pos, self._set_initial_position, self.is_OR(), self.get_decorated())
        # honour "set-initial-position"
        if self._set_initial_position or self.is_OR():
            requested = self._requested_position
            self.set_initial_position(self._pos if requested == NOT_REQUESTED else requested)
        self.set_default_size(*self._size)

    def set_initial_position(self, pos) -> None:
        x, y = self.adjusted_position(*pos)
        w, h = self._size
        if self.is_OR():
            # make sure OR windows are mapped on screen
            display = self.get_subsystem("display")
            if display and display.screen_sizes:
                self.window_offset = self.calculate_window_offset(x, y, w, h)
                geomlog("OR offsets=%s", self.window_offset)
                if self.window_offset:
                    x += self.window_offset[0]
                    y += self.window_offset[1]
        elif self.get_decorated():
            # try to adjust for window frame size if we can figure it out:
            # Note: we cannot just call self.get_window_frame_size() here because
            # the window is not realized yet, and it may take a while for the window manager
            # to set the frame-extents property anyway
            if wfs := get_window_frame_sizes():
                geomlog("setup_window() window frame sizes=%s", wfs)
                if v := wfs.get("offset"):
                    dx, dy = v
                    x = max(32 - w, x - dx)
                    y = max(32 - h, y - dy)
                    self._pos = x, y
                    geomlog("setup_window() adjusted initial position=%s", self._pos)
        self.move(x, y)

    def finalize_window(self) -> None:
        if not self.is_tray():
            self.setup_following()

    def setup_following(self) -> None:
        # find a parent window we should follow when it moves:
        follow = self.find_related_window("transient-for") or self.find_related_window("parent")
        log("setup_following() follow=%s", follow)
        if not follow or not isinstance(follow, Gtk.Window):
            return
        type_hint = self.get_type_hint()
        log("setup_following() type_hint=%s, FOLLOW_WINDOW_TYPES=%s", type_hint, FOLLOW_WINDOW_TYPES)
        if not self._override_redirect and type_hint not in FOLLOW_WINDOW_TYPES:
            return

        def follow_configure_event(window, event) -> bool:
            follow = self._follow
            rp = self._follow_position
            log("follow_configure_event(%s, %s) follow=%s, relative position=%s",
                window, event, follow, rp)
            if not follow or not rp:
                return False
            fpos = getattr(follow, "_pos", None)
            log("follow_configure_event: %s moved to %s", follow, fpos)
            if not fpos:
                return False
            fx, fy = fpos
            rx, ry = rp
            x, y = self.get_position()
            newx, newy = fx + follow.sx(rx), fy + follow.sy(ry)
            log("follow_configure_event: new position from %s: %s", self._pos, (newx, newy))
            if newx != x or newy != y:
                # don't update the relative position on the next configure event,
                # since we're generating it
                self._follow_configure = monotonic(), (newx, newy)
                self.move(newx, newy)
            return True

        self.cancel_follow_handler()
        self._follow = follow

        def follow_unmapped(window) -> None:
            log("follow_unmapped(%s)", window)
            self._follow = None
            self.cancel_follow_handler()

        follow.connect("unmap", follow_unmapped)
        self._follow_handler = follow.connect_after("configure-event", follow_configure_event)
        log("setup_following() following %s", follow)

    def cancel_follow_handler(self) -> None:
        f = self._follow
        fh = self._follow_handler
        if f and fh:
            f.disconnect(fh)
            self._follow_handler = 0
            self._follow = None

    def new_backing(self, bw: int, bh: int):
        # the server size may be too large for an OpenGL backing:
        # at 0.5, 16385 server pixels are shown as 8192 window pixels, which is within the window size limit
        bw, bh = self.clamp_backing_size((bw, bh))
        b = ClientWindowBase.new_backing(self, bw, bh)
        # soft dependency on `PointerWindow`:
        if cursor_data := getattr(self, "cursor_data", ()):
            # call via idle_add so that the backing has time to be realized too:
            self.when_realized("cursor", self.idle_add, self._backing.set_cursor_data, cursor_data)
        return b

    def adjusted_position(self, ox, oy) -> tuple[int, int]:
        if AWT_RECENTER and is_awt(self._metadata):
            display = self.get_subsystem("display")
            ss = display.screen_sizes if display else ()
            if ss and len(ss) == 1:
                screen0 = ss[0]
                monitors = screen0[5]
                if monitors and len(monitors) > 1:
                    monitor = monitors[0]
                    mw = monitor[3]
                    mh = monitor[4]
                    w, h = self._size
                    # adjust for window centering on monitor instead of screen java
                    screen = self.get_screen()
                    sw = screen.get_width()
                    sh = screen.get_height()
                    # re-center on first monitor if the window is within
                    # tolerance of the center of the screen:
                    tolerance = 10
                    # center of the window:
                    cx = ox + w // 2
                    cy = oy + h // 2
                    if abs(sw // 2 - cx) <= tolerance:
                        x = mw // 2 - w // 2
                    else:
                        x = ox
                    if abs(sh // 2 - cy) <= tolerance:
                        y = mh // 2 - h // 2
                    else:
                        y = oy
                    geomlog("adjusted_position(%i, %i)=%i, %i", ox, oy, x, y)
                    return x, y
        return ox, oy

    def calculate_window_offset(self, wx: int, wy: int, ww: int, wh: int) -> tuple[int, int] | None:
        display = self.get_subsystem("display")
        ss = display.screen_sizes if display else ()
        if not ss:
            return None
        if len(ss) != 1:
            geomlog("cannot handle more than one screen for OR offset")
            return None
        screen0 = ss[0]
        monitors = screen0[5]
        if not monitors:
            geomlog("screen %s lacks monitors information: %s", screen0)
            return None
        try:
            from xpra.util.rectangle import rectangle
        except ImportError as e:
            geomlog("cannot calculate offset: %s", e)
            return None
        wrect = rectangle(wx, wy, ww, wh)
        rects = [wrect]
        pixels_in_monitor = {}
        for i, monitor in enumerate(monitors):
            plug_name, x, y, w, h = monitor[:5]
            new_rects = []
            for rect in rects:
                new_rects += rect.subtract(x, y, w, h)
            geomlog("after removing areas visible on %s from %s: %s", plug_name, rects, new_rects)
            rects = new_rects
            if not rects:
                # the whole window is visible
                return None
            # keep track of how many pixels would be on this monitor:
            if inter := wrect.intersection(x, y, w, h):
                pixels_in_monitor[inter.width * inter.height] = i
        # if we're here, then some of the window would land on an area
        # not show on any monitors
        # choose the monitor that had most of the pixels and make it fit:
        geomlog("pixels in monitor=%s", pixels_in_monitor)
        if not pixels_in_monitor:
            i = 0
        else:
            best = max(pixels_in_monitor.keys())
            i = pixels_in_monitor[best]
        monitor = monitors[i]
        plug_name, x, y, w, h = monitor[:5]
        geomlog("calculating OR offset for monitor %i: %s", i, plug_name)
        if ww > w or wh >= h:
            geomlog("window %ix%i is bigger than the monitor %i: %s %ix%i, not adjusting it",
                    ww, wh, i, plug_name, w, h)
            return None
        dx = 0
        dy = 0
        if wx < x:
            dx = x - wx
        elif wx + ww > x + w:
            dx = (x + w) - (wx + ww)
        if wy < y:
            dy = y - wy
        elif wy + wh > y + h:
            dy = (y + h) - (wy + wh)
        assert dx != 0 or dy != 0
        geomlog("calculate_window_offset%s=%s", (wx, wy, ww, wh), (dx, dy))
        return dx, dy

    def when_realized(self, identifier: str, callback: Callable, *args) -> None:
        if self.get_realized():
            callback(*args)
        else:
            self.on_realize_cb[identifier] = callback, args

    def on_realize(self, widget) -> None:
        eventslog("on_realize(%s) gdk window=%s", widget, self.get_window())
        add_window_hooks(self)
        cb = self.on_realize_cb
        self.on_realize_cb = {}
        for callback, args in cb.values():
            with eventslog.trap_error(f"Error on realize callback {callback} for window {self.wid:#x}"):
                callback(*args)
        if HAS_X11_BINDINGS:
            # request frame extents if the window manager supports it
            request_frame_extents(self)
        if self.group_leader:
            self.get_window().set_group(self.group_leader)

    def on_unrealize(self, widget) -> None:
        eventslog("on_unrealize(%s)", widget)
        self.cancel_follow_handler()
        remove_window_hooks(self)

    def set_alpha(self) -> None:
        # try to enable alpha on this window if needed,
        # and if the backing class can support it:
        bc = self.get_backing_class()
        alphalog("set_alpha() has_alpha=%s, %s.HAS_ALPHA=%s, realized=%s",
                 self._has_alpha, bc, bc.HAS_ALPHA, self.get_realized())
        # note: the rgb formats are not set here,
        # `setup_window` runs after this and overwrites them
        # with the ones the backing instance can really paint with
        # only set the visual if we need to enable alpha:
        # (breaks the headerbar otherwise!)
        if not self.get_realized() and self._has_alpha:
            if set_visual(self, True):
                self._window_alpha = self._has_alpha
            else:
                alphalog("failed to set RGBA visual")
                self._has_alpha = False
                self._client_properties["encoding.transparency"] = False
        if not self._has_alpha or not bc.HAS_ALPHA:
            self._client_properties["encoding.transparency"] = False

    def send_control_refresh(self, suspend_resume: bool, client_properties=None, refresh=False) -> None:
        log("send_control_refresh%s", (suspend_resume, client_properties, refresh))
        # we can tell the server using a "buffer-refresh" packet instead
        # and also take care of tweaking the batch config
        options = {"refresh-now": refresh}  # no need to refresh it
        self.get_subsystem("window").control_refresh(self.wid, suspend_resume,
                                                     refresh=refresh, options=options, client_properties=client_properties)

    def freeze(self) -> None:
        self._frozen = True
        self.iconify()

    def unfreeze(self) -> None:
        if not self._frozen or not self._iconified:
            return
        log("unfreeze() wid=%#x, frozen=%s, iconified=%s", self.wid, self._frozen, self._iconified)
        if not self._frozen or not self._iconified:
            # has been deiconified already
            return
        self._frozen = False
        self.deiconify()

    def deiconify(self) -> None:
        functions = tuple(self._ondeiconify)
        self._ondeiconify = []
        for function in functions:
            try:
                function()
            except Exception as e:
                log("deiconify()", exc_info=True)
                log.error(f"Error calling {function} on {self} during deiconification:")
                log.estr(e)
        Gtk.Window.deiconify(self)

    def set_iconic(self, iconified: bool) -> None:
        self.cancel_deiconify_timer()
        if not iconified:
            self._server_iconify_pending = False
            self.cancel_send_iconifiy_timer()
            if self._iconified and DEICONIFY_TIMEOUT > 0:
                self.deiconify_timer = self.timeout_add(DEICONIFY_TIMEOUT, self.verify_deiconified)
        elif not self._iconified:
            # The base method updates _iconified before GTK confirms it.
            # Keep that event so we can release focus and notify the server.
            self._server_iconify_pending = True
        ClientWindowBase.set_iconic(self, iconified)

    def cancel_deiconify_timer(self) -> None:
        if dt := self.deiconify_timer:
            self.deiconify_timer = 0
            self.source_remove(dt)

    def verify_deiconified(self) -> None:
        """
        Some window managers ignore deiconify requests (ie: muffin),
        because the iconified window is still mapped.
        Withdrawing the window and mapping it again works with all of them.
        """
        self.deiconify_timer = 0
        gdkwin = self.get_window()
        if self._iconified or not gdkwin or not (gdkwin.get_state() & Gdk.WindowState.ICONIFIED):
            return
        statelog("window %#x is still iconified, re-mapping it", self.wid)
        # this is not an unmap the server needs to know about:
        self._remapping = True
        # don't steal the focus, this is not a new window:
        focus_on_map = self.get_focus_on_map()
        self.set_focus_on_map(False)
        gdkwin.withdraw()
        gdkwin.show()
        self.set_focus_on_map(focus_on_map)

    def window_state_updated(self, widget, event) -> None:
        statelog("%s.window_state_updated(%s, %s) changed_mask=%s, new_window_state=%s",
                 self, widget, repr(event), event.changed_mask, event.new_window_state)
        state_updates: dict[str, bool] = {}
        for flag in ("fullscreen", "above", "below", "sticky", "iconified", "maximized", "focused"):
            wstate = int(getattr(Gdk.WindowState, flag.upper()))  # ie: Gdk.WindowState.FULLSCREEN
            if event.changed_mask & wstate:
                state_updates[flag] = bool(event.new_window_state & wstate)
        self.update_window_state(state_updates)

    def update_window_state(self, state_updates: dict[str, bool]):
        if self.is_readonly():
            log("update_window_state(%s) ignored in readonly mode", state_updates)
            return
        if state_updates.get("maximized") is False or state_updates.get("fullscreen") is False:
            # if we unfullscreen or unmaximize, re-calculate offsets if we have any:
            w, h = self._backing.render_size
            ww, wh = self.get_size()
            log("update_window_state(%s) unmax or unfullscreen", state_updates)
            log("window_offset=%s, backing render_size=%s, window size=%s",
                self.window_offset, (w, h), (ww, wh))
            if self._backing.offsets != (0, 0, 0, 0):
                self.center_backing(w, h)
                self.repaint(0, 0, ww, wh)
        # decide if this is really an update by comparing with our local state vars:
        # (could just be a notification of a state change we already know about)
        actual_updates: dict[str, bool] = {}
        for state, value in state_updates.items():
            var = "_" + state.replace("-", "_")  # ie: "skip-pager" -> "_skip_pager"
            cur = getattr(self, var)  # ie: self._maximized
            if cur != value:
                setattr(self, var, value)  # ie: self._maximized = True
                actual_updates[state] = value
                statelog("%s=%s (was %s)", var, value, cur)
        if self._server_iconify_pending and "iconified" in state_updates:
            self._server_iconify_pending = False
            if state_updates["iconified"]:
                actual_updates["iconified"] = True
        server_updates: dict[str, bool] = {k: v for k, v in actual_updates.items()
                                           if k in self.get_subsystem("window").server_window_states}
        # iconification is handled a bit differently...
        iconified = server_updates.pop("iconified", None)
        if iconified is not None:
            statelog("iconified=%s", iconified)
            # handle iconification as map events:
            if iconified:
                # usually means it is unmapped
                # provided by `FocusWindow`:
                getattr(self, "_unfocus", noop)()
                if not self._override_redirect and not self.send_iconify_timer:
                    # tell server, but wait a bit to try to prevent races:
                    self.schedule_send_iconify()
            else:
                self.cancel_send_iconifiy_timer()
                self._frozen = False
                self.process_map_event()
        statelog("window_state_updated(..) state updates: %s, actual updates: %s, server updates: %s",
                 state_updates, actual_updates, server_updates)
        if "maximized" in state_updates:
            if REPAINT_MAXIMIZED > 0:
                def repaint_maximized() -> None:
                    if not self._backing:
                        return
                    ww, wh = self.get_size()
                    self.repaint(0, 0, ww, wh)

                self.timeout_add(REPAINT_MAXIMIZED, repaint_maximized)
            if REFRESH_MAXIMIZED:
                self.get_subsystem("window").send_refresh(self.wid)

        self._window_state.update(server_updates)
        self.emit("state-updated")
        # if we have state updates, send them back to the server using a configure window packet:
        if self._window_state and not self.window_state_timer:
            self.window_state_timer = self.timeout_add(25, self.send_updated_window_state)

    def send_updated_window_state(self) -> None:
        statelog(f"sending configure event with window state={self._window_state}")
        self.window_state_timer = 0
        if self._window_state and self.get_window():
            self.send_configure_event(True)

    def cancel_window_state_timer(self) -> None:
        if wst := self.window_state_timer:
            self.window_state_timer = 0
            self.source_remove(wst)

    def schedule_send_iconify(self) -> None:
        # calculate a good delay to prevent races causing minimize/unminimize loops:
        if self.is_readonly():
            return
        delay = ICONIFY_LATENCY
        if delay > 0:
            ping = self.get_subsystem("ping")
            spl = tuple(ping.server_latency) if ping else ()
            if spl:
                worst = max(x[1] for x in spl)
                delay += int(1000 * worst)
                delay = min(1000, delay)
        statelog("telling server about iconification with %sms delay", delay)
        self.send_iconify_timer = self.timeout_add(delay, self.send_iconify)

    def send_iconify(self) -> None:
        self.send_iconify_timer = 0
        if self._iconified:
            self.send(WINDOW_UNMAP, self.wid, True, self._window_state)
            # we have sent the window-state already:
            self._window_state = {}
            self.cancel_window_state_timer()

    def cancel_send_iconifiy_timer(self) -> None:
        if sit := self.send_iconify_timer:
            self.send_iconify_timer = 0
            self.source_remove(sit)

    def set_command(self, command) -> None:
        self.set_x11_property("WM_COMMAND", "latin1", command)

    def get_window_handle(self) -> int:
        """
        return the native window handle for this window:
        the win32 `HWND` on MS Windows, the X11 `Window` xid on Linux, etc.
        returns 0 if there is no native window (ie: not realized yet)
        """
        gdkwindow = self.get_window()
        if not gdkwindow:
            return 0
        if WIN32:
            from xpra.platform.win32.gtk import get_window_handle
            return get_window_handle(self)
        if OSX:
            # (this returns the `NSView`, the `NSWindow` is its `window` attribute)
            from xpra.platform.darwin.gdk3_bindings import get_nsview_ptr
            return get_nsview_ptr(gdkwindow)
        try:
            return gdkwindow.get_xid()
        except AttributeError:
            return 0

    def set_x11_property(self, prop_name: str, dtype: str, value) -> None:
        if not HAS_X11_BINDINGS:
            return
        self.when_realized("x11-prop-%s" % prop_name, self.do_set_x11_property, prop_name, dtype, value)

    def do_set_x11_property(self, prop_name: str, dtype: str, value) -> None:
        xid = self.get_window().get_xid()
        metalog(f"do_set_x11_property({prop_name!r}, {dtype!r}, {value!r}) xid={xid}")
        if dtype == "latin1":
            value = bytestostr(value)
        if isinstance(value, (list, tuple)) and not isinstance(dtype, (list, tuple)):
            dtype = (dtype,)
        if not dtype and not value:
            # remove prop
            prop_del(xid, prop_name)
        else:
            prop_set(xid, prop_name, dtype, value)

    def set_class_instance(self, wmclass_name, wmclass_class) -> None:
        if not self.get_realized():
            # Warning: window managers may ignore the icons we try to set
            # if the wm_class value is set and matches something somewhere undocumented
            # (if the default is used, you cannot override the window icon)
            ignorewarnings(self.set_wmclass, wmclass_name, wmclass_class)
        elif HAS_X11_BINDINGS:
            xid = self.get_window().get_xid()
            with xlog:
                X11Window.setClassHint(xid, wmclass_class, wmclass_name)
                log("XSetClassHint(%s, %s) done", wmclass_class, wmclass_name)

    def set_bypass_compositor(self, v) -> None:
        if v not in (0, 1, 2):
            v = 0
        self.set_x11_property("_NET_WM_BYPASS_COMPOSITOR", "u32", v)

    def set_strut(self, strut: dict) -> None:
        if not HAS_X11_BINDINGS:
            return
        log("strut=%s", strut)
        d = typedict(strut)
        values: list[int] = []
        for x in ("left", "right", "top", "bottom"):
            v = d.intget(x, 0)
            # handle scaling:
            if x in ("left", "right"):
                v = self.sx(v)
            else:
                v = self.sy(v)
            values.append(v)
        has_partial = False
        for x in (
                "left_start_y", "left_end_y",
                "right_start_y", "right_end_y",
                "top_start_x", "top_end_x",
                "bottom_start_x", "bottom_end_x",
        ):
            if x in d:
                has_partial = True
            v = d.intget(x, 0)
            if x.find("_x"):
                v = self.sx(v)
            elif x.find("_y"):
                v = self.sy(v)
            values.append(v)
        log("setting strut=%s, has partial=%s", values, has_partial)
        if has_partial:
            self.set_x11_property("_NET_WM_STRUT_PARTIAL", "u32", values)
        self.set_x11_property("_NET_WM_STRUT", "u32", values[:4])

    def set_window_type(self, window_types) -> None:
        if self.get_mapped():
            # should only be set before mapping the window, as per the Gtk docs:
            # "This function should be called before the window becomes visible."
            return
        hints = 0
        for window_type in window_types:
            # win32 workaround:
            if AWT_DIALOG_WORKAROUND and window_type == "DIALOG" and self._metadata.boolget("skip-taskbar"):
                wm_class = self._metadata.strtupleget("class-instance")
                if wm_class and len(wm_class) == 2 and wm_class[0] and wm_class[0].startswith("sun-awt-X11"):
                    # replace "DIALOG" with "NORMAL":
                    if "NORMAL" in window_types:
                        continue
                    window_type = "NORMAL"
            if hint := WINDOW_NAME_TO_HINT.get(window_type, 0):
                hints |= hint
            else:
                log("ignoring unknown window type hint: %s", window_type)
        log("set_window_type(%s) hints=%s", window_types, hints)
        if hints:
            self.set_type_hint(hints)

    def set_modal(self, modal: bool) -> None:
        # setting the window as modal would prevent
        # all other windows we manage from receiving input
        # including other unrelated applications
        # what we want is "window-modal"
        # so we can turn this off using the "modal_windows" feature,
        # from the command line and the system tray:
        mw = self.get_subsystem("window").modal_windows
        log("set_modal(%s) modal_windows=%s", modal, mw)
        Gtk.Window.set_modal(self, modal and mw)

    def set_fullscreen_monitors(self, fsm) -> None:
        # platform specific code:
        log("set_fullscreen_monitors(%s)", fsm)

        def do_set_fullscreen_monitors() -> None:
            set_fullscreen_monitors(self.get_window(), fsm)

        self.when_realized("fullscreen-monitors", do_set_fullscreen_monitors)

    def set_shaded(self, shaded: bool) -> None:
        if self._shaded == shaded:
            return
        # platform specific code:
        log("set_shaded(%s)", shaded)

        def do_set_shaded() -> None:
            self._shaded = shaded
            set_shaded(self.get_window(), shaded)

        self.when_realized("shaded", do_set_shaded)

    def restack(self, other_window, above: int = 0) -> None:
        log("restack(%s, %s)", other_window, above)

        def do_restack() -> None:
            other_gdk_window = other_window.get_window() if other_window else None
            self.get_window().restack(other_gdk_window, above)

        self.when_realized("restack", do_restack)

    def set_fullscreen(self, fullscreen: bool) -> None:
        statelog("%s.set_fullscreen(%s)", self, fullscreen)

        def do_set_fullscreen() -> None:
            if self._fullscreen is None or self._fullscreen != fullscreen:
                self._fullscreen = fullscreen
            if fullscreen:
                # we may need to temporarily remove the max-window-size restrictions
                # to be able to honour the fullscreen request:
                w, h = self.max_window_size
                if w > 0 and h > 0:
                    self.set_size_constraints(self.size_constraints, (0, 0))
                self.fullscreen()
            else:
                self.unfullscreen()
                # re-apply size restrictions:
                w, h = self.max_window_size
                if w > 0 and h > 0:
                    self.set_size_constraints(self.size_constraints, self.max_window_size)

        self.when_realized("fullscreen", do_set_fullscreen)

    def set_focused(self, focused: bool) -> None:
        if not HAS_X11_BINDINGS:
            return
        from xpra.platform.posix.gui import _send_client_message
        from xpra.x11.common import _NET_WM_STATE_ADD

        def do_focused() -> None:
            with xlog:
                _send_client_message(self.get_window(), "_NET_WM_STATE", _NET_WM_STATE_ADD, "_NET_WM_STATE_FOCUSED")
        self.when_realized("focused", do_focused)

    def set_attention_requested(self, attention: bool) -> None:
        if attention == self._attention_requested:
            return
        if attention and (self._override_redirect or self.is_tray()):
            # menus, tooltips and trays don't get to ask for attention
            return
        self._attention_requested = attention
        statelog("set_attention_requested(%s) for wid=%#x", attention, self.wid)
        if OSX:
            # gdk-quartz does not implement the urgency hint:
            from xpra.platform.darwin.gui import set_window_attention
            set_window_attention(self.wid, attention)
            return
        # on X11 this sets the `WM_HINTS` urgency flag,
        # and gdk-win32 turns it into a `FlashWindowEx` call:
        self.set_urgency_hint(attention)

    def set_opaque_region(self, rectangles: tuple[tuple[int, int, int, int], ...] = ()) -> None:
        if self._opaque_region == rectangles:
            return
        self._opaque_region = rectangles
        # gtk can only set a single region!
        # noinspection PyArgumentList
        r = Region()
        scaled = []
        for rect in rectangles:
            # "opaque-region", aka "_NET_WM_OPAQUE_REGION" is meant to use unsigned values
            # but some applications use 0xffffffff, so we have to validate it:
            rvalues = tuple((int(v) if v < (2**32-1) else -1) for v in rect)
            srect = self.srect(*rvalues)
            scaled.append(srect)
            r.union(Region(RectangleInt(*srect)))

        def do_set_region() -> None:
            log("set_opaque_region(%s)", r)
            try:
                self.get_window().set_opaque_region(r)
            except KeyError as e:
                if first_time("region-KeyError"):
                    log.warn("Warning: cannot set opaque region %r", r)
                    log.warn(" a package may be missing")
                    log.warn(f" {e}")
            if self._has_alpha:
                set_window_opaque(self, is_covered_by_opaque_region(scaled, *self._size))

        self.when_realized("set-opaque-region", do_set_region)

    def set_locale(self, locale: str) -> None:
        self.set_x11_property("WM_LOCALE_NAME", "latin1", locale)

    def set_xid(self, xid: str) -> None:
        if xid.startswith("0x") and xid.endswith("L"):
            xid = xid[:-1]
        try:
            iid = int(xid, 16)
        except Exception as e:
            log("%s.set_xid(%s) error parsing/setting xid: %s", self, xid, e)
            return
        self.set_x11_property("XID", "u32", iid)

    def xget_u32_property(self, target, name: str, default_value=0) -> int:
        if prop_get:
            v = prop_get(target.get_xid(), name, "u32", ignore_errors=True)
            log("%s.xget_u32_property(%s, %s, %s)=%s", self, target, name, default_value, v)
            if isinstance(v, int):
                return v
        return default_value

    def property_changed(self, widget, event) -> None:
        atom = str(event.atom)
        statelog("property_changed(%s, %s) : %s", widget, event, atom)
        # the remaining handlers need `prop_get`:
        if not prop_get:
            return
        xid = self.get_window().get_xid()
        if atom == "_NET_FRAME_EXTENTS":
            v = array_get(xid, "_NET_FRAME_EXTENTS", "u32", ignore_errors=False)
            statelog("_NET_FRAME_EXTENTS: %s", v)
            if v:
                if v == self._current_frame_extents:
                    # unchanged
                    return
                if not self._been_mapped:
                    # map event will take care of sending it
                    return
                if self.is_OR() or self.is_tray():
                    # we can't do it: the server can't handle configure packets for OR windows!
                    return
                if not self.get_subsystem("window").server_window_frame_extents:
                    # can't send cheap "skip-geometry" packets or frame-extents feature not supported:
                    return
                # tell server about new value:
                self._current_frame_extents = v
                statelog("sending configure event to update _NET_FRAME_EXTENTS to %s", v)
                self._window_state["frame"] = self.crect(*v)
                self.send_configure_event(True)
            return
        if atom == "XKLAVIER_STATE":
            # unused for now, but log it:
            xklavier_state = array_get(xid, "XKLAVIER_STATE", "integer", ignore_errors=False)
            log("XKLAVIER_STATE=%s", [hex(x) for x in (xklavier_state or [])])
            return
        if atom == "_NET_WM_STATE":
            wm_state_atoms = array_get(xid, "_NET_WM_STATE", "atom", ignore_errors=False)
            # code mostly duplicated from xpra/x11/gtk/window.py:
            WM_STATE_NAME = {
                "fullscreen": ("_NET_WM_STATE_FULLSCREEN",),
                "maximized": ("_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ"),
                "shaded": ("_NET_WM_STATE_SHADED",),
                "sticky": ("_NET_WM_STATE_STICKY",),
                "skip-pager": ("_NET_WM_STATE_SKIP_PAGER",),
                "skip-taskbar": ("_NET_WM_STATE_SKIP_TASKBAR",),
                "above": ("_NET_WM_STATE_ABOVE",),
                "below": ("_NET_WM_STATE_BELOW",),
                "focused": ("_NET_WM_STATE_FOCUSED",),
            }
            state_atoms = set(wm_state_atoms or [])
            state_updates = {}
            for state, atoms in WM_STATE_NAME.items():
                var = "_" + state.replace("-", "_")  # ie: "skip-pager" -> "_skip_pager"
                cur_state = getattr(self, var)
                wm_state_is_set = set(atoms).issubset(state_atoms)
                if wm_state_is_set and not cur_state:
                    state_updates[state] = True
                elif cur_state and not wm_state_is_set:
                    state_updates[state] = False
            log("_NET_WM_STATE=%s, state_updates=%s", wm_state_atoms, state_updates)
            if state_updates:
                self.update_window_state(state_updates)

    def toggle_fullscreen(self) -> None:
        geomlog("toggle_fullscreen()")
        if self._fullscreen:
            self.unfullscreen()
        else:
            self.fullscreen()

    def motion_moveresize(self, x: float, y: float, state: int | Gdk.ModifierType) -> None:
        x_root, y_root, direction, button, start_buttons, wx, wy, ww, wh = self.moveresize_event
        dirstr = MOVERESIZE_DIRECTION_STRING.get(direction, direction)
        buttons = mask_buttons(state)
        geomlog("motion_moveresize(%s, %s, %s) direction=%s, buttons=%s", x, y, state, dirstr, buttons)
        if start_buttons is BUTTONS_NOT_RECORDED:
            # first time around, store the buttons
            start_buttons = buttons
            self.moveresize_event = (x_root, y_root, direction, button, start_buttons, wx, wy, ww, wh)
        if (button > 0 and button not in buttons) or (button == 0 and start_buttons != buttons):
            geomlog("%s for window button %i is no longer pressed (buttons=%s) cancelling moveresize",
                    dirstr, button, buttons)
            self.end_moveresize()
        else:
            dx = x - x_root
            dy = y - y_root
            # clamp resizing using size hints,
            # or sane defaults: minimum of (1x1) and maximum of (2*15x2*25)
            minw = self.geometry_hints.get("min_width", 1)
            minh = self.geometry_hints.get("min_height", 1)
            maxw = self.geometry_hints.get("max_width", 2 ** 15)
            maxh = self.geometry_hints.get("max_height", 2 ** 15)
            geomlog("%s: min=%ix%i, max=%ix%i, window=%ix%i, delta=%ix%i",
                    dirstr, minw, minh, maxw, maxh, ww, wh, dx, dy)
            data, dx, dy = calculate_moveresize_data(direction, wx, wy, ww, wh,
                                                     dx, dy, minw, minh, maxw, maxh)
            geomlog("%s for window %ix%i: started at %s, now at %s, delta=%s, button=%s, buttons=%s, data=%s",
                    dirstr, ww, wh, (x_root, y_root), (x, y), (dx, dy), button, buttons, data)
            if data:
                move, resize = data
                if resize:
                    # snap to resize increment grid (ie: terminal character cells)
                    rw, rh = int(resize[0]), int(resize[1])
                    snapped_sw, snapped_sh = self.snap_to_server_grid(self.cx(rw), self.cy(rh))
                    snapped = (self.sx(snapped_sw), self.sy(snapped_sh))
                    if snapped != (rw, rh):
                        # for directions that drag the left or top edge,
                        # adjust position to keep the opposite edge fixed
                        if move:
                            mx, my = move
                            if direction in (MoveResize.SIZE_BOTTOMLEFT, MoveResize.SIZE_LEFT, MoveResize.SIZE_TOPLEFT):
                                mx += rw - snapped[0]
                            if direction in (MoveResize.SIZE_TOPRIGHT, MoveResize.SIZE_TOP, MoveResize.SIZE_TOPLEFT):
                                my += rh - snapped[1]
                            move = (mx, my)
                        data = move, snapped
                # modifying the window is slower than moving the pointer,
                # do it via a timer to batch things together
                self.moveresize_data = data
                if not self.moveresize_timer:
                    self.moveresize_timer = self.timeout_add(20, self.do_moveresize)

    def end_moveresize(self) -> None:
        self.moveresize_event = ()
        self.cancel_moveresize_timer()
        self.cancel_moveresize_polling()
        self.cancel_moveresize_cursor()
        # flush any pending resize so the final size is applied
        if self.moveresize_data:
            self.do_moveresize()

    def initiate_pointer_moveresize(self, direction: int) -> None:
        """
        move or resize the window with the pointer until the next click, without a button held down.
        Used by the window menu, since window managers and GDK may require a button:
        on macOS, GDK only tracks its drags whilst the left button is pressed.
        """
        gdkwin = self.get_window()
        if not gdkwin:
            return
        with IgnoreWarningsContext():
            x, y, mask = self.get_root_window().get_pointer()[-3:]
        wx, wy = gdkwin.get_root_origin()
        ww, wh = self.get_size()
        geomlog("initiate_pointer_moveresize(%s) pointer=%s, window=%s",
                MOVERESIZE_DIRECTION_STRING.get(direction, direction), (x, y), (wx, wy, ww, wh))
        self.moveresize_event = (x, y, direction, 0, mask_buttons(mask), wx, wy, ww, wh)
        self.set_moveresize_cursor(direction)
        # we don't get motion events once the pointer leaves the window, so poll it:
        self.cancel_moveresize_polling()
        self.moveresize_polling_timer = self.timeout_add(MOVERESIZE_POLLING_DELAY, self.poll_moveresize)

    def poll_moveresize(self) -> bool:
        if not self.moveresize_event:
            self.moveresize_polling_timer = 0
            return False
        with IgnoreWarningsContext():
            x, y, mask = self.get_root_window().get_pointer()[-3:]
        if mask_buttons(mask) != self.moveresize_event[4] and self.is_pointer_over(x, y):
            # leave it to `moveresize_click` so the click does not get forwarded to the server
            return True
        self.motion_moveresize(x, y, mask)
        if not self.moveresize_event:
            self.moveresize_polling_timer = 0
            return False
        return True

    def is_pointer_over(self, x: int, y: int) -> bool:
        gdkwin = self.get_window()
        if not gdkwin:
            return False
        ox, oy = gdkwin.get_origin()[-2:]
        return ox <= x < ox + gdkwin.get_width() and oy <= y < oy + gdkwin.get_height()

    def moveresize_click(self, button: int, depressed: bool) -> bool:
        """
        a click ends the moveresize started by `initiate_pointer_moveresize`,
        returns True if the button event must not be forwarded to the server
        """
        if depressed and self.moveresize_polling_timer and self.moveresize_event and button <= 3:
            geomlog("moveresize_click(%i, %s) ending moveresize", button, depressed)
            self.end_moveresize()
            self.moveresize_swallow.add(button)
            return True
        if not depressed and button in self.moveresize_swallow:
            self.moveresize_swallow.discard(button)
            return True
        return False

    def cancel_moveresize_polling(self) -> None:
        if mrp := self.moveresize_polling_timer:
            self.moveresize_polling_timer = 0
            self.source_remove(mrp)

    def cancel_moveresize_timer(self) -> None:
        if mrt := self.moveresize_timer:
            geomlog("cancel_moveresize_timer() timer=%i", mrt)
            self.moveresize_timer = 0
            self.source_remove(mrt)

    def set_moveresize_cursor(self, direction: int) -> None:
        # whilst we drag the window, the cursor belongs to the drag
        # and not to the remote application.
        # (on the platforms where the drag is done with a pointer grab,
        # the grab's cursor wins and this is just a no-op)
        self.moveresize_cursor = ""
        name = MOVERESIZE_CURSOR_MAP.get(direction, "")
        gdkwin = getattr(self, "drawing_area", self).get_window()
        cursor = new_cursor(gdkwin.get_display(), name) if (name and gdkwin) else None
        geomlog("set_moveresize_cursor(%s) name=%r cursor=%s",
                MOVERESIZE_DIRECTION_STRING.get(direction, direction), name, cursor)
        if not cursor:
            # without a cursor of our own to show,
            # there is no reason to hold back the server's:
            return
        self.moveresize_cursor = name
        gdkwin.set_cursor(cursor)

    def cancel_moveresize_cursor(self) -> None:
        if not self.moveresize_cursor:
            return
        geomlog("cancel_moveresize_cursor()")
        self.moveresize_cursor = ""
        # re-apply whatever the server asked for whilst we were dragging:
        # (weak dependency on `PointerWindow`)
        cursor_data = getattr(self, "cursor_data", ())
        self.set_gdk_cursor(make_window_cursor(cursor_data, self.get_subsystem("display")))

    def set_gdk_cursor(self, cursor: Gdk.Cursor | None) -> bool:
        """ show this cursor, returns `False` if there is no gdk window to show it on (yet) """
        # the cursor should only apply to the window contents (aka "drawingarea"),
        # and not the headerbar:
        gdkwin = getattr(self, "drawing_area", self).get_window()
        if not gdkwin:
            return False
        # a local move or resize drag owns the cursor until it ends:
        if not self.moveresize_cursor:
            gdkwin.set_cursor(cursor)
        return True

    def snap_to_server_grid(self, sw: int, sh: int, nearest: bool = False) -> tuple[int, int]:
        """snap server-coordinate dimensions to the application's resize increment grid"""
        sc = self.size_constraints
        inc = sc.intpair("increment")
        if inc == (0, 0):
            return sw, sh
        base = sc.intpair("base-size")
        snapped = snap_to_increment(sw, sh, {
            "width_inc": inc[0], "height_inc": inc[1],
            "base_width": base[0], "base_height": base[1],
        }, nearest=nearest)
        if snapped != (sw, sh):
            geomlog("snap_to_server_grid(%i, %i) inc=%s base=%s nearest=%s -> %s",
                    sw, sh, inc, base, nearest, snapped)
        return snapped

    def do_moveresize(self) -> None:
        self.moveresize_timer = 0
        mrd = self.moveresize_data
        geomlog("do_moveresize() data=%s", mrd)
        if not mrd:
            return
        move, resize = mrd
        x = y = w = h = 0
        if move:
            x, y = int(move[0]), int(move[1])
        if resize:
            w, h = int(resize[0]), int(resize[1])
            self.may_update_metadata(w, h)
        if move and resize:
            self.get_window().move_resize(x, y, w, h)
        elif move:
            self.get_window().move(x, y)
        elif resize:
            self.get_window().resize(w, h)

    def initiate_moveresize(self, x_root: int, y_root: int, direction: int, button: int,
                            source_indication: int) -> None:
        geomlog("initiate_moveresize%s",
                (
                    x_root, y_root, MOVERESIZE_DIRECTION_STRING.get(direction, direction),
                    button, SOURCE_INDICATION_STRING.get(source_indication, source_indication)
                ))
        # the values we get are bogus!
        # x, y = x_root, y_root
        # use the current position instead:
        with IgnoreWarningsContext():
            p = self.get_root_window().get_pointer()[-3:]
        x, y, mask = p
        if MOVERESIZE_GUESS_BUTTON and button <= 0 and direction not in (
                MoveResize.MOVE_KEYBOARD, MoveResize.SIZE_KEYBOARD, MoveResize.CANCEL,
        ):
            # button seems to be missing!
            for bmask, bval in BUTTON_MASK.items():
                if bmask & mask:
                    button = bval
                    log(f"guessed {button=}")
                    break
        if MOVERESIZE_X11 and HAS_X11_BINDINGS:
            self.initiate_moveresize_x11(x, y, direction, button, source_indication)
        elif direction == MoveResize.CANCEL:
            self.moveresize_event = ()
            self.moveresize_data = ()
            self.cancel_moveresize_timer()
            self.cancel_moveresize_polling()
            self.cancel_moveresize_cursor()
        elif MOVERESIZE_GDK:
            if direction in (MoveResize.MOVE, MoveResize.MOVE_KEYBOARD):
                self.begin_move_drag(button, x, y, 0)
            else:
                edge = GDK_MOVERESIZE_MAP.get(direction)
                geomlog("edge(%s)=%s", MOVERESIZE_DIRECTION_STRING.get(direction), edge)
                if direction is not None:
                    etime = Gtk.get_current_event_time()
                    self.begin_resize_drag(edge, button, x, y, etime)
        else:
            # handle it ourselves:
            # use window coordinates (which include decorations)
            wx, wy = self.get_window().get_root_origin()
            ww, wh = self.get_size()
            self.moveresize_event = (x_root, y_root, direction, button, BUTTONS_NOT_RECORDED, wx, wy, ww, wh)
        poll = getattr(self, "start_button_polling", noop)
        poll()
        if direction != MoveResize.CANCEL:
            self.set_moveresize_cursor(direction)

    def initiate_moveresize_x11(self, x_root: int, y_root: int, direction: int,
                                button: int, source_indication: int) -> None:
        statelog("initiate_moveresize_x11%s",
                 (x_root, y_root, MOVERESIZE_DIRECTION_STRING.get(direction, direction),
                  button, SOURCE_INDICATION_STRING.get(source_indication, source_indication)))
        event_mask = SubstructureNotifyMask | SubstructureRedirectMask
        assert HAS_X11_BINDINGS
        xwin = self.get_window().get_xid()
        with xlog:
            root_xid = get_root_xid()
            X11Core.UngrabPointer()
            X11Window.sendClientMessage(root_xid, xwin, False, event_mask, "_NET_WM_MOVERESIZE",
                                        x_root, y_root, direction, button, source_indication)

    def apply_transient_for(self, wid: int) -> None:
        if wid == 0:
            def set_root_transient() -> None:
                # root is a gdk window, so we need to ensure we have one
                # backing our gtk window to be able to call set_transient_for on it
                log("%s.apply_transient_for(%#x) gdkwindow=%s, mapped=%s",
                    self, wid, self.get_window(), self.get_mapped())
                self.get_window().set_transient_for(get_default_root_window())

            self.when_realized("transient-for-root", set_root_transient)
        else:
            # gtk window is easier:
            window = self.get_subsystem("window").get_window(wid)
            log("%s.apply_transient_for(%#x) window=%s", self, wid, window)
            if window and isinstance(window, Gtk.Window):
                self.set_transient_for(window)

    def do_map_event(self, event) -> None:
        log("%s.do_map_event(%s) OR=%s", self, event, self._override_redirect)
        Gtk.Window.do_map_event(self, event)
        self._remapping = False
        if not self._override_redirect:
            # we can get a map event for an iconified window on win32:
            if self._iconified:
                self.deiconify()
            self.process_map_event()
        # use the drawing area to enforce the minimum size:
        # (as this also honoured correctly with CSD,
        # whereas set_geometry_hints is not..)
        minw, minh = self.size_constraints.intpair("minimum-size", (0, 0))
        w, h = self.sp(minw, minh)
        geomlog("do_map_event %s.set_size_request%s", self.drawing_area, (minw, minh))
        self.drawing_area.set_size_request(w, h)

    def get_map_client_properties(self) -> dict[str, Any]:
        return self._client_properties.copy()

    def process_map_event(self) -> None:
        x, y, w, h = self.get_drawing_area_geometry()
        state = self._window_state
        props = self.get_map_client_properties()
        self._client_properties = {}
        self._window_state = {}
        self.cancel_window_state_timer()
        if self.get_subsystem("window").server_window_frame_extents and "frame" not in state:
            wfs = self.get_window_frame_size()
            if wfs and len(wfs) == 4:
                state["frame"] = self.crect(*wfs)
                self._current_frame_extents = wfs
        geomlog("map-window wid=%#x, geometry=%s, client props=%s, state=%s", self.wid, (x, y, w, h), props, state)
        if self._backing is None:
            # we may have cleared the backing, so we must re-create one:
            self._set_backing_size(w, h)
        sx, sy = self.cx(x), self.cy(y)
        sw, sh = self.get_server_size(w, h)
        self._been_mapped = True
        packet = [WINDOW_MAP, self.wid, sx, sy, sw, sh, props, state]
        if monitor := self.get_monitor_position(x, y):
            packet.append(monitor)
        self.send(*packet)
        self._pos = (x, y)
        self._size = (w, h)
        self.update_relative_position()
        if not self._override_redirect:
            htf = self.has_toplevel_focus()
            focuslog("mapped: has-toplevel-focus=%s", htf)
            if htf:
                self.get_subsystem("window").update_focus(self.wid, htf)

    def get_window_frame_size(self) -> Sequence[int]:
        frame = get_frame_extents(self).get("frame", ())
        if not frame:
            # default to global value we may have:
            if wfs := get_window_frame_sizes():
                frame = wfs.get("frame", ())
        return frame

    def get_monitor_position(self, x: int | None = None, y: int | None = None) -> dict[str, Any]:
        monitor = self._monitor
        if monitor is None:
            if gdkwin := self.get_window():
                monitor = gdkwin.get_display().get_monitor_at_window(gdkwin)
        if monitor is None:
            return {}
        index = _get_monitor_index(monitor)
        if index < 0:
            return {}
        if x is None or y is None:
            x, y = self.get_position()
        geometry = monitor.get_geometry()
        return {
            "index": index,
            "position": (self.cx(x - geometry.x), self.cy(y - geometry.y)),
        }

    def monitor_changed(self, monitor) -> None:
        mid = _get_monitor_index(monitor)
        geom = monitor.get_geometry()
        plug_name = get_monitor_plug_name(monitor)
        plug_name += " %ix%i" % (geom.width, geom.height)
        if geom.x or geom.y:
            plug_name += " at %i,%i" % (geom.x, geom.y)
        window_info = self.get_title() or hex(self.wid)
        eventslog.info("window %r has been moved to monitor %i: %s", window_info, mid, plug_name)

    def update_relative_position(self) -> None:
        x, y = self.get_position()
        log("update_relative_position() follow_configure=%s", self._follow_configure)
        if fc := self._follow_configure:
            event_time, event_pos = fc
            # until we see the event we caused by calling move(),
            # or if we timeout (for safety - some platforms may skip events?),
            # don't update the relative position
            if monotonic() - event_time > 0.1 or (x, y) == event_pos:
                # next time we will allow the update:
                self._follow_configure = None
            return
        follow = self._follow
        if not follow:
            return
        # adjust our relative position:
        fpos: tuple[int, int] | None = getattr(follow, "_pos", None)
        if not fpos:
            return
        fx, fy = fpos
        rel_pos = x - fx, y - fy
        self._follow_position = follow.cp(*rel_pos)
        log("update_relative_position() relative position of %s from %s is %s, follow position=%s",
            self._pos, fpos, rel_pos, self._follow_position)

    def apply_relative_position(self, rel_pos: Sequence[int]) -> None:
        # the server has moved this window relative to its parent (ie: a Wayland `xdg_popup` reposition),
        # resolve it against where the parent is on our side, just like when the window was created,
        # so this also works for nested popups: the parent's position already includes its own offset
        parent = self.find_related_window("parent")
        ppos: tuple[int, int] | None = getattr(parent, "_pos", None)
        geomlog("apply_relative_position(%s) parent=%s, parent position=%s", rel_pos, parent, ppos)
        if len(rel_pos) != 2 or not ppos:
            return
        px, py = parent.sp(*rel_pos)
        x, y = ppos[0] + px, ppos[1] + py
        if self._follow is parent:
            self._follow_position = tuple(rel_pos)
            # don't recalculate the follow position from the configure event this move causes:
            self._follow_configure = monotonic(), (x, y)
        if self.get_position() != (x, y):
            self.move(x, y)

    def may_send_client_properties(self) -> None:
        # if there are client properties the server should know about,
        # we currently have no other way to send them to the server:
        if self._client_properties:
            self.send_configure_event(True)

    def send_configure(self) -> None:
        self.send_configure_event()

    def do_configure_event(self, event) -> None:
        eventslog("%s.do_configure_event(%s) OR=%s, iconified=%s",
                  self, event, self._override_redirect, self._iconified)
        Gtk.Window.do_configure_event(self, event)
        if self._override_redirect or self._iconified:
            # don't send configure packet for OR windows or iconified windows
            return
        gdkwin = self.get_window()
        screen = gdkwin.get_screen()
        display = screen.get_display()
        monitor = display.get_monitor_at_window(gdkwin)
        if monitor != self._monitor:
            if self._monitor is not None:
                self.monitor_changed(monitor)
            self._monitor = monitor
        self.update_configure_geometry("configure event")

    def update_configure_geometry(self, source: str,
                                  geometry: tuple[int, int, int, int] | None = None) -> None:
        if geometry is None:
            geometry = self.get_drawing_area_geometry()
        x, y, w, h = geometry
        w = max(1, w)
        h = max(1, h)
        ox, oy = self._pos
        dx, dy = x - ox, y - oy
        skip_geometry = dx == 0 and dy == 0 and self._size == (w, h)
        self._pos = (x, y)
        self.update_relative_position()
        geomlog("%s: current size=%s, new size=%s, moved by=%s, backing=%s, iconified=%s",
                source, self._size, (w, h), (dx, dy), self._backing, self._iconified)
        self._size = (w, h)
        self._set_backing_size(w, h)
        self.send_configure_event(skip_geometry, (x, y, w, h))
        if self._backing and not self._iconified:
            geomlog("%s: queueing redraw", source)
            self.repaint(0, 0, w, h)

    def get_configure_client_properties(self) -> dict[str, Any]:
        return self._client_properties.copy()

    def send_configure_event(self, skip_geometry=False,
                             geometry: tuple[int, int, int, int] | None = None) -> None:
        metalog("send_configure_event(%s)", skip_geometry)
        assert skip_geometry or not self.is_OR()
        if geometry is None:
            x, y, w, h = self.get_drawing_area_geometry()
        else:
            x, y, w, h = geometry
        w = max(1, w)
        h = max(1, h)
        state = self._window_state
        props = self.get_configure_client_properties()
        self._client_properties = {}
        self._window_state = {}
        self.cancel_window_state_timer()
        sx, sy = self.cx(x), self.cy(y)
        sw, sh = self.get_server_size(w, h)
        # snap to server grid so the server doesn't send a correction back;
        # nearest rounding keeps the cx→snap→sx round-trip stable at any scale
        # (skip for maximized/fullscreen — the small border is expected)
        if not self._fullscreen and not self._maximized:
            sw, sh = self.snap_to_server_grid(sw, sh, nearest=sw != w or sh != h)

        config: dict[str, PacketElement] = {}
        if not self.is_readonly():
            if pointer := self.get_subsystem("pointer"):
                position, pointer_props = pointer.split_pointer_position(pointer.get_mouse_position())
                pointer_data = {
                    "wid": self.wid if not self.is_OR() else 0,
                    "position": position,
                    # "device-id": -1,
                }
                if pointer_props:
                    pointer_data["properties"] = pointer_props
                config["pointer"] = pointer_data
            if keyboard := self.get_subsystem("keyboard"):
                config["modifiers"] = keyboard.get_current_modifiers()
        if props:
            config["properties"] = props
        if state:
            config["state"] = state
        if not skip_geometry:
            config["geometry"] = (sx, sy, sw, sh)
            config["resize-counter"] = self.get_configure_counter((x, y))
            if monitor := self.get_monitor_position(x, y):
                config["monitor"] = monitor
        self.send(WINDOW_CONFIGURE, self.wid, config)
        geomlog("sending configure for %i: %s", self.wid, config)

    def clamp_backing_size(self, size: tuple[int, int]) -> tuple[int, int]:
        """ only the OpenGL backings have a size limit, see `GLClientWindowBase` """
        w, h = size
        return w, h

    def clamp_window_size(self, w: int, h: int) -> tuple[int, int]:
        """
        The server may ask for a size larger than `max_window_size`, which is only applied through the geometry hints:
        `Gdk.Window.resize` and `Gdk.Window.move_resize` do not go through them, and the window system may not either.
        """
        mw, mh = self.max_window_size
        return (min(w, mw) if mw > 0 else w), (min(h, mh) if mh > 0 else h)

    def get_known_server_size(self, w: int, h: int) -> tuple[int, int]:
        """
        With fractional scaling, several server sizes map to the same window size,
        and converting the window size back may not give the size the server knows.
        On each axis, use the size the server last asked for if it maps to the window size `w` x `h`,
        otherwise the backing's size: the configure events that follow a resize
        may report the previous window size first, and update the backing with it.
        """
        b = self._backing
        bw, bh = b.size if b else (0, 0)
        rw, rh = self._requested_server_size or (0, 0)
        return (rw if rw > 0 and self.sx(rw) == w else bw), (rh if rh > 0 and self.sy(rh) == h else bh)

    def get_server_size(self, w: int, h: int) -> tuple[int, int]:
        """ the window size `w` x `h` in server pixels, within the backing's size limit """
        return self.clamp_backing_size(to_server_size(self, w, h, self.get_known_server_size(w, h)))

    def update_server_size(self, w: int, h: int, server_size: tuple[int, int] | None) -> None:
        """
        The window size has not changed, but the server size may have:
        ie: from 1193 to 1192 at 0.8, which are both 954 window pixels.
        """
        self._set_backing_size(w, h)
        b = self._backing
        if server_size and b and tuple(b.size) != tuple(server_size) and not self.is_OR():
            # the server asked for a size which is too large,
            # and there is no configure event to tell it:
            geomlog("update_server_size(%i, %i, %s) backing size is %s", w, h, server_size, b.size)
            self.send_configure()

    def _set_backing_size(self, ww: int, wh: int) -> None:
        b = self._backing
        bw, bh = self.get_server_size(ww, wh)
        if max(ww, wh) >= 32000 or min(ww, wh) < 0:
            raise ValueError("invalid window size %ix%i" % (ww, wh))
        if max(bw, bh) >= 32000:
            raise ValueError("invalid window backing size %ix%i" % (bw, bh))
        if b:
            prev_render_size = b.render_size
            b.init(ww, wh, bw, bh)
            if prev_render_size != b.render_size:
                self._client_properties["encoding.render-size"] = b.render_size
        else:
            self.new_backing(bw, bh)

    def may_update_metadata(self, w: int, h: int) -> None:
        if self.is_readonly():
            # change size-constraints first,
            # so the resize can be honoured:
            sc = typedict(force_size_constraint(w, h))
            self._metadata.update(sc)
            self.set_metadata(sc)

    def _chrome_size(self) -> tuple[int, int]:
        """
        Size delta between the toplevel window and the drawing area:
        space taken by CSD chrome (titlebar, borders, padding).
        Returns (0, 0) before allocations are valid.
        """
        da = self.drawing_area
        if da is None:
            return 0, 0
        daw = da.get_allocated_width()
        dah = da.get_allocated_height()
        if daw <= 1 or dah <= 1:
            return 0, 0
        return max(0, self.get_allocated_width() - daw), max(0, self.get_allocated_height() - dah)

    def resize(self, w: int, h: int, resize_counter: int = 0, force: bool = False,
               server_size: tuple[int, int] | None = None) -> None:
        # w, h are drawing-area (server-side) dimensions,
        # `server_size` is the size the server asked for, in server pixels:
        if server_size:
            self._requested_server_size = tuple(server_size)
        w, h = self.clamp_window_size(w, h)
        ww, wh = self.get_drawing_area_geometry()[2:]
        cw, ch = self._chrome_size()
        geomlog("resize(%s, %s, %s, %s) drawing area=%s, chrome=%s, fullscreen=%s, maximized=%s",
                w, h, resize_counter, server_size, (ww, wh), (cw, ch), self._fullscreen, self._maximized)
        self._resize_counter = resize_counter
        if resize_counter and not self._pending_moves:
            # the position is unchanged
            self._shown_counter = resize_counter
        if (w, h) == (ww, wh):
            self._backing.offsets = 0, 0, 0, 0
            self.update_server_size(w, h, server_size)
            self.repaint(0, 0, w, h)
            return
        if not self._fullscreen and not self._maximized:
            self.may_update_metadata(w, h)
            # add chrome so the toplevel ends up at the right size for the drawing area:
            tw, th = w + cw, h + ch
            has_csd = self.get_titlebar() is not None
            if force and not has_csd:
                # use GDK directly to bypass WM geometry hint enforcement;
                # only safe without CSD - with CSD, gdkwin.resize bypasses
                # GTK's titlebar/content relayout and leaves the widgets inconsistent
                if gdkwin := self.get_window():
                    geomlog("resize: drawing(%i, %i) toplevel(%i, %i) using GDK (bypass WM hints)", w, h, tw, th)
                    gdkwin.resize(tw, th)
                else:
                    Gtk.Window.resize(self, tw, th)
            else:
                geomlog("resize: drawing(%i, %i) toplevel(%i, %i) via Gtk.Window.resize", w, h, tw, th)
                Gtk.Window.resize(self, tw, th)
            ww, wh = w, h
            self._backing.offsets = 0, 0, 0, 0
        else:
            self.center_backing(w, h)
        geomlog("backing offsets=%s, window offset=%s", self._backing.offsets, self.window_offset)
        self._set_backing_size(w, h)
        self.repaint(0, 0, ww, wh)
        self.may_send_client_properties()

    def center_backing(self, w, h) -> None:
        ww, wh = self.get_size()
        # align in the middle:
        dw = max(0, ww - w)
        dh = max(0, wh - h)
        ox = dw // 2
        oy = dh // 2
        geomlog("using window offset values %i,%i", ox, oy)
        # some backings use top,left values,
        # (opengl uses left and bottom since the viewport starts at the bottom)
        self._backing.offsets = ox, oy, ox + (dw & 0x1), oy + (dh & 0x1)
        geomlog("center_backing(%i, %i) window size=%ix%i, backing offsets=%s", w, h, ww, wh, self._backing.offsets)
        # adjust pointer coordinates:
        self.window_offset = ox, oy

    def get_shown_counter(self, origin: tuple[int, int]) -> int:
        """
        The `resize_counter` of the geometry that was on screen when a pointer event was generated,
        `origin` is the position of the window according to this event.
        Moves are asynchronous: `_resize_counter` is updated when we request them.
        """
        self._shown_at(origin)
        moves = self._pending_moves
        if moves and not self._waiting_for_move():
            self._shown_counter = moves[-1].counter
            moves.clear()
        return self._shown_counter

    def _waiting_for_move(self) -> bool:
        """
        Whether we still expect the window to move where we asked.
        Not forever: the window manager may have placed it elsewhere,
        or it may not be possible to move it at all (ie: Wayland).
        But always during a drag: giving up would make the pointer jump by as much as the window was meant to move,
        and the server would move the window back.
        """
        moves = self._pending_moves
        return bool(moves) and (bool(self.button_pressed) or monotonic() < moves[-1].deadline)

    def _shown_at(self, position: tuple[int, int]) -> None:
        """ the window is at `position`: the last move we asked for to this position is on screen """
        moves = self._pending_moves
        for i in range(len(moves) - 1, -1, -1):
            if moves[i].position == position:
                self._shown_counter = moves[i].counter
                self._shown_position = position
                # this move and the older ones are done:
                for _ in range(i + 1):
                    moves.popleft()
                return

    def get_configure_counter(self, position: tuple[int, int]) -> int:
        """
        The `resize_counter` to send with a configure packet that shows the window at `position`.
        If we have asked to move the window away from there since, ie: the application has moved it,
        the server must ignore this packet or it would move the window back:
        send the older counter of the geometry it shows, see `_waiting_for_move`.
        """
        self._shown_at(position)
        if position == self._shown_position and self._waiting_for_move():
            return self._shown_counter
        return self._resize_counter

    def move_resize(self, x: int, y: int, w: int, h: int, resize_counter: int = 0,
                    server_size: tuple[int, int] | None = None) -> None:
        geomlog("window %#x move_resize%s", self.wid, (x, y, w, h, resize_counter, server_size))
        if server_size:
            self._requested_server_size = tuple(server_size)
        x, y = self.adjusted_position(x, y)
        w, h = self.clamp_window_size(max(1, w), max(1, h))
        if self.window_offset:
            x += self.window_offset[0]
            y += self.window_offset[1]
            # TODO: check this doesn't move it off-screen!
        self._resize_counter = resize_counter
        self.may_update_metadata(w, h)
        wx, wy = self.get_drawing_area_geometry()[:2]
        if resize_counter:
            if not self._pending_moves:
                # the window stays here until the move takes effect, see `get_configure_counter`:
                self._shown_position = wx, wy
            if (wx, wy) == (x, y) and not self._pending_moves:
                self._shown_counter = resize_counter
            else:
                self._pending_moves.append(PendingMove(resize_counter, (x, y), monotonic() + MOVE_TIMEOUT / 1000))
        if (wx, wy) == (x, y):
            # same location, just resize:
            if self._size == (w, h):
                geomlog("window unchanged")
                self.update_server_size(w, h, server_size)
            else:
                geomlog("unchanged position %ix%i, using resize(%i, %i)", x, y, w, h)
                self.resize(w, h, resize_counter, force=True, server_size=server_size)
            return
        # we have to move:
        if not self.get_realized():
            geomlog("window was not realized yet")
            self.realize()
        # adjust for window frame:
        window = self.get_window()
        ox, oy = window.get_origin()[-2:]
        rx, ry = window.get_root_origin()
        ax = x - (ox - rx)
        ay = y - (oy - ry)
        geomlog("window origin=%ix%i, root origin=%ix%i, actual position=%ix%i", ox, oy, rx, ry, ax, ay)
        # validate against edge of screen (ensure window is shown):
        # note: some window managers apply their own, stricter constraints to application-initiated moves,
        # ie: muffin and mutter shove the window fully onscreen - even with `_NET_MOVERESIZE_WINDOW`
        # and a pager source indication, only user-initiated moves are allowed to leave a window partially offscreen,
        # so with `sharing=combine`, a window overlapping this client's area may end up at the edge of the screen instead
        if CLAMP_WINDOW_TO_SCREEN:
            display = self.get_subsystem("display")
            mw, mh = display.get_root_size() if display else (0, 0)
            if (ax + w) <= 0:
                ax = -w + 1
            elif ax >= mw:
                ax = mw - 1
            if not WINDOW_OVERFLOW_TOP and ay <= 0:
                ay = 0
            elif (ay + h) <= 0:
                ay = -y + 1
            elif ay >= mh:
                ay = mh - 1
            geomlog("validated window position for total screen area %ix%i : %ix%i", mw, mh, ax, ay)
        if self._size == (w, h):
            # just move:
            geomlog("window size unchanged: %ix%i, using move(%i, %i)", w, h, ax, ay)
            # the configure event that follows the move tells the server about the new size, if it changed:
            self._set_backing_size(w, h)
            window.move(ax, ay)
            return
        # resize:
        self._size = (w, h)
        # add chrome so the toplevel ends up at the right size for the drawing area:
        cw, ch = self._chrome_size()
        tw, th = w + cw, h + ch
        geomlog("%s.move_resize%s drawing=(%i, %i) chrome=(%i, %i)", window, (ax, ay, tw, th), w, h, cw, ch)
        window.move_resize(ax, ay, tw, th)
        # re-init the backing with the new size
        self._set_backing_size(w, h)
        self.repaint(0, 0, w, h)
        self.may_send_client_properties()

    def cleanup(self) -> None:
        self.set_attention_requested(False)
        self._server_iconify_pending = False
        self.cancel_window_state_timer()
        self.cancel_send_iconifiy_timer()
        self.cancel_deiconify_timer()
        self.cancel_moveresize_timer()
        self.cancel_moveresize_polling()
        self.cancel_follow_handler()
        self.on_realize_cb = {}

    def destroy(self) -> None:  # pylint: disable=method-hidden
        ClientWindowBase.destroy(self)
        Gtk.Window.destroy(self)
        self.destroy = noop_destroy

    def do_unmap_event(self, event) -> None:
        self.cancel_follow_handler()
        eventslog("do_unmap_event(%s)", event)
        # provided by `FocusWindow`:
        getattr(self, "_unfocus", noop)()
        if self._remapping:
            eventslog("unmap caused by re-mapping the window, not telling the server")
            return
        if not self._override_redirect:
            self.send(WINDOW_UNMAP, self.wid, False)

    def do_delete_event(self, event) -> bool:
        # Gtk.Window.do_delete_event(self, event)
        eventslog("do_delete_event(%s)", event)
        self.get_subsystem("window").window_close_event(self.wid)
        return True

    def focus_may_break_moveresize(self, _window, _event) -> bool:
        # keyboard initiated drags have no button to release,
        # so the cursor could get stuck if the drag ends by losing the focus:
        if self.moveresize_cursor:
            geomlog("focus lost during moveresize")
            self.cancel_moveresize_cursor()
        # let the event propagate to the next handler:
        return False

    def key_may_break_moveresize(self, _window, event) -> bool:
        check_main_thread()
        keyval = event.keyval
        keyname = Gdk.keyval_name(keyval) or ""
        if keyname in BREAK_MOVERESIZE:
            # `gdk` handles the key itself for the drags it started,
            # we only have to give the cursor back:
            self.cancel_moveresize_cursor()
            if self.moveresize_event:
                # cancel move resize if there is one:
                self.moveresize_event = ()
                self.cancel_moveresize_timer()
                self.cancel_moveresize_polling()
                return True
        # let the event propagate to the next handler
        return False

    def update_icon(self, img) -> None:
        self._current_icon = img
        has_alpha = img.mode == "RGBA"
        width, height = img.size
        rowstride = width * (3 + int(has_alpha))
        pixbuf = get_pixbuf_from_data(img.tobytes(), has_alpha, width, height, rowstride)
        iconlog("%s.set_icon(%s)", self, pixbuf)
        self.set_icon(pixbuf)
