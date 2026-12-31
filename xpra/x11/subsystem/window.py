# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.
# pylint: disable-msg=E1101

import os
import signal
from time import monotonic
from collections import deque
from typing import Any
from collections.abc import Sequence, Callable

from xpra.server.common import is_readonly_source
from xpra.server.subsystem.window import WindowServer, check_geometry
from xpra.server.source.window import WindowsConnection
from xpra.util.objects import typedict
from xpra.util.env import envbool, envint
from xpra.common import noop
from xpra.os_util import valid_uuid
from xpra.constants import WORKSPACE_NAMES
from xpra.net.common import Packet, packet_handler
from xpra.net.packet_type import WINDOW_CREATE, WINDOW_METADATA, WINDOW_DISMISS, WINDOW_SIGNAL
from xpra.server import features
from xpra.x11.common import Unmanageable, X11Event, get_pid
from xpra.x11.bindings.core import constants, get_root_xid
from xpra.x11.bindings.window import X11WindowBindings
from xpra.x11.error import xsync, xswallow, xlog, XError
from xpra.x11.dispatch import add_event_receiver, remove_event_receiver
from xpra.x11.xroot_props import root_get, root_set
from xpra.log import Logger

log = Logger("server", "window")
focuslog = Logger("server", "focus")
grablog = Logger("server", "grab")
geomlog = Logger("server", "window", "geometry")
traylog = Logger("server", "tray")
metadatalog = Logger("x11", "metadata")
pointerlog = Logger("x11", "pointer")
windowlog = Logger("server", "window")
workspacelog = Logger("x11", "workspace")
framelog = Logger("x11", "frame")
sharinglog = Logger("sharing")

# the root window property used for preserving the `epoch`:
EPOCH_PROPERTY = "XPRA_WINDOW_EPOCH"

NotifyPointerRoot = constants["NotifyPointerRoot"]
NotifyDetailNone = constants["NotifyDetailNone"]
XNone = constants["XNone"]
SubstructureNotifyMask = constants["SubstructureNotifyMask"]

CONFIGURE_DAMAGE_RATE = envint("XPRA_CONFIGURE_DAMAGE_RATE", 250)
SHARING_SYNC_SIZE = envbool("XPRA_SHARING_SYNC_SIZE", True)
# how long a client configure event is still considered to be the cause of a geometry change:
CLIENT_CONFIGURE_TIMEOUT = envint("XPRA_CLIENT_CONFIGURE_TIMEOUT", 1000) / 1000
CLAMP_WINDOW_TO_ROOT = envbool("XPRA_CLAMP_WINDOW_TO_ROOT", False)
# move the X11 windows we clamp to the visible area, and not just the position we report to the clients:
CLAMP_UPDATE_GEOMETRY = envbool("XPRA_CLAMP_UPDATE_GEOMETRY", True)
ALWAYS_RAISE_WINDOW = envbool("XPRA_ALWAYS_RAISE_WINDOW", False)
# restore a visible window left iconic when the client gives it the focus:
RESTORE_ICONIC_ON_FOCUS = envbool("XPRA_RESTORE_ICONIC_ON_FOCUS", True)
PRE_MAP = envbool("XPRA_PRE_MAP_WINDOWS", True)
PRE_REDIRECT_OR = envbool("XPRA_PRE_REDIRECT_OR", True)
# don't move the client's grab from the focused window to a popup:
KEEP_FOCUS_GRAB = envbool("XPRA_KEEP_FOCUS_GRAB", True)

WINDOW_SIGNALS = os.environ.get(
    "XPRA_WINDOW_SIGNALS",
    "SIGINT,SIGTERM,SIGQUIT,SIGCONT,SIGUSR1,SIGUSR2",
).split(",")


def rindex(alist, avalue) -> int:
    return len(alist) - alist[::-1].index(avalue) - 1


def clamp_to_visible_area(x: int, y: int, w: int, h: int, areas: Sequence) -> tuple[int, int]:
    """
    Returns the position of a window which is not fully contained in the visible `areas`,
    moved to the area it overlaps the most (or to the first one if it overlaps none).
    Windows larger than their area are aligned with its top-left corner.
    """
    from xpra.util.rectangle import rectangle
    w = max(1, w)
    h = max(1, h)
    remaining = [rectangle(x, y, w, h)]
    for area in areas:
        remaining = [rect for r in remaining for rect in r.subtract_rect(area)]
    if not remaining:
        return x, y

    def overlap(area) -> int:
        i = area.intersection(x, y, w, h)
        return i.width * i.height if i else 0
    area = max(areas, key=overlap)
    nx = area.x if w >= area.width else max(area.x, min(x, area.x + area.width - w))
    ny = area.y if h >= area.height else max(area.y, min(y, area.y + area.height - h))
    return nx, ny


def clamp_window(x: int, y: int, w: int, h: int):
    if not CLAMP_WINDOW_TO_ROOT:
        return False, (x, y, w, h)
    with xsync:
        rw, rh = X11WindowBindings().get_root_size()
    # clamp to root window size
    mod = False
    if x + w < 0:
        x = 0
        mod = True
    elif x >= rw:
        x = max(0, min(x, rw - w))
        mod = True
    if y + h < 0:
        y = 0
        mod = True
    elif y >= rh:
        y = max(0, min(y, rh - h))
        mod = True
    return mod, (x, y, w, h)


def set_focused_state(window, focused: bool) -> None:
    """ update the `_NET_WM_STATE_FOCUSED` state of a window model
        (`get` returns the default for the models that have no such property)
    """
    if window is None or window.get("focused", focused) == focused:
        return
    focuslog("focus: setting focused=%s on %s", focused, window)
    window.update_wm_state("focused", focused)


def is_window_hidden(ss, window) -> bool:
    """ is this window outside this client's area of the virtual display? (`sharing=combine`)
        (weak dependency on the `WindowsConnection` mixin) """
    # noinspection none-function-assignment
    return bool(getattr(ss, "is_window_hidden", noop)(window))


class SeamlessWindowServer(WindowServer):
    """
    X11 seamless window subsystem.

    Owns the connection to the window manager (`Wm`), all per-window
    state, packet handlers, and the WM signal callbacks. The seamless
    variant server (`xpra.x11.server.seamless.SeamlessServer`) wires up
    the GObject signals and the root overlay rendering, but everything
    that touches actual window models and packet dispatch lives here.
    """
    MIN_WINDOW_SIZE = 1
    __slots__ = (
        "_exit_with_windows", "_focus_history", "_has_focus", "_has_grab", "_wm",
        "configure_damage_timers", "last_raised", "pre_redirect_or", "root_event_xid", "snc_timers", "wm_name", "window_movers",
    )
    __signals__ = (
        "x11-child-map-event",
        "x11-child-create-event",
        "x11-child-destroy-event",
        "x11-child-reparent-event",
    )

    def __init__(self, server=None):
        WindowServer.__init__(self, server)
        self._wm = None
        self.wm_name = ""
        self._focus_history: deque[int] = deque(maxlen=100)
        self._has_grab = 0
        self._has_focus = 0
        self.last_raised = 0
        self._exit_with_windows = False
        self.configure_damage_timers: dict[int, int] = {}
        # the client that last moved or resized each window, and when:
        self.window_movers: dict[int, tuple[str, float]] = {}
        self.snc_timers: dict[int, int] = {}
        # the root window we receive events from, if `receive_root_events` was called:
        self.root_event_xid = 0
        # redirect override-redirect windows as soon as they are created:
        self.pre_redirect_or = False

    def init(self, opts) -> None:
        super().init(opts)
        self.wm_name = opts.wm_name
        self._exit_with_windows = opts.exit_with_windows

    def setup(self) -> None:
        super().setup()
        self.server.connect("new-ui-driver", self._new_ui_driver)

    def _new_ui_driver(self, _server, source) -> None:
        """
        If a window currently holds a grab, move it to the new ui driver:
        the client which was driving the session must not be left with its local input grabbed.
        """
        if not self._has_grab:
            return
        grab_sources = self.grab_sources()
        grablog("new ui driver %s, moving grab of %#x to %s", source, self._has_grab, grab_sources)
        for ss in self.window_sources():
            if ss not in grab_sources:
                ss.window_ungrab(self._has_grab)
        for ss in grab_sources:
            ss.window_grab(self._has_grab)

    def cleanup(self) -> None:
        # there may not be any X11 display to talk to if the server failed to start:
        if xid := self.root_event_xid:
            self.root_event_xid = 0
            remove_event_receiver(xid, self)
            if self.pre_redirect_or:
                self.pre_redirect_or = False
                from xpra.x11.composite import cancel_all_pre_redirects
                cancel_all_pre_redirects()
        super().cleanup()

    def get_visible_areas(self, screen_w: int, screen_h: int) -> list:
        """
        The parts of the screen that the client can see:
        its monitors if there is a single display client, otherwise the whole screen.
        """
        from xpra.util.rectangle import rectangle
        from xpra.server.source.display import DisplayConnection
        screen = rectangle(0, 0, screen_w, screen_h)
        sources = self.get_sources_by_type(DisplayConnection)
        areas = []
        if len(sources) == 1:
            monitors = sources[0].get_normalized_monitor_definitions() or {}
            for index in sorted(monitors):
                geometry = monitors[index].get("geometry")
                if geometry and len(geometry) == 4:
                    # the screen may be smaller than the client's monitors:
                    if area := screen.intersection(*geometry):
                        areas.append(area)
        return areas or [screen]

    def clamp_windows_to_screen(self, screen_w: int, screen_h: int) -> None:
        """
        Move every non-tray, non-OR window which is not fully visible after a resize
        into the client monitor it overlaps the most.
        Only relevant in seamless mode: desktop/monitor/shadow window models don't carry
        a `client-geometry` property.
        """
        areas = self.get_visible_areas(screen_w, screen_h)
        for window in tuple(self._id_to_window.values()):
            if window.is_tray() or window.is_OR():
                continue
            geometry = window.get_property("client-geometry")
            if not geometry:
                continue
            x, y, w, h = geometry
            nx, ny = clamp_to_visible_area(x, y, w, h, areas)
            if (nx, ny) == (x, y):
                continue
            geomlog("clamped window %s from %s to %s using visible areas %s", window, (x, y), (nx, ny), areas)
            window.set_property("client-geometry", (nx, ny, w, h))
            # hidden windows are configured when they are shown again:
            if CLAMP_UPDATE_GEOMETRY and window.get_property("shown"):
                window._update_client_geometry()

    # --------------------------------------------------------------------
    # WM lifecycle - the seamless server creates the `Wm` instance, calls
    # `init_wm` once it has the X11 connection ready (see SeamlessServer.setup)
    # --------------------------------------------------------------------

    def init_epoch(self) -> None:
        """
        Our window ids are the X11 window ids: they remain valid for as long as the X11 server is running,
        even if the xpra server is upgraded or restarted, so keep the epoch with the X11 server.
        """
        with xlog:
            epoch = root_get(EPOCH_PROPERTY, "latin1") or ""
            # any X11 client can change this property:
            if valid_uuid(epoch):
                self.epoch = epoch
            else:
                root_set(EPOCH_PROPERTY, "latin1", self.epoch)
        log("init_epoch() epoch=%s", self.epoch)

    def get_wid(self, model) -> int:
        # reverse lookup: window model -> window id. Returns -1 if the
        # model is not registered.
        return self._window_to_id.get(model, -1)

    def load_existing_windows(self) -> None:
        log(f"load_existing_windows() wm={self._wm}")
        if not self._wm:
            return

        windows = self._wm.get_windows()
        log(f"found {len(windows)} windows: {windows}")
        for window in windows:
            self._add_new_window(window)

        X11Window = X11WindowBindings()
        try:
            with xsync:
                rxid = get_root_xid()
                children = X11Window.get_children(rxid)
        except XError:
            log("load_existing_windows()", exc_info=True)
            log("trying again")
            with xsync:
                children = X11Window.get_children(rxid)
        for xid in children:
            can_add = False
            with xlog:
                can_add = X11Window.is_override_redirect(xid) and X11Window.is_mapped(xid)
            if can_add:
                self._add_new_or_window(xid)
        # from now on, new windows will trigger this callback:
        self._wm.connect("new-window", self._new_window_signaled)

    def update_size_constraints(self, minw: int, minh: int, maxw: int, maxh: int) -> None:
        if wm := self._wm:
            wm.set_size_constraints(minw, minh, maxw, maxh)
        elif features.window:
            # update the static default so the Wm instance will use it
            # when we do instantiate it:
            from xpra.constants import MAX_WINDOW_SIZE
            from xpra.x11 import wm as wm_module
            wm_module.DEFAULT_SIZE_CONSTRAINTS = (0, 0, MAX_WINDOW_SIZE, MAX_WINDOW_SIZE)

    def parse_hello_ui_window_settings(self, ss, _caps) -> None:
        if is_readonly_source(ss):
            framelog("readonly client %s: not changing the default frame size", ss)
            return
        # FIXME: with multiple users, don't set any frame size?
        frame = None
        if ss in self.window_sources():
            window_frame_sizes = ss.window_frame_sizes
            framelog("parse_hello_ui_window_settings: client window_frame_sizes=%s", window_frame_sizes)
            if window_frame_sizes:
                frame = typedict(window_frame_sizes).inttupleget("frame", (0, 0, 0, 0), 4, 4)
        if self._wm:
            self._wm.set_default_frame_extents(frame)

    # --------------------------------------------------------------------
    # window discovery / lifecycle
    # --------------------------------------------------------------------

    def _new_window_signaled(self, _wm, window) -> None:
        self.last_raised = 0
        self._add_new_window(window)

    def receive_root_events(self) -> None:
        # Do this before creating the Wm object, to avoid clobbering its
        # selecting SubstructureRedirect.
        rxid = get_root_xid()
        X11Window = X11WindowBindings()
        with xsync:
            event_mask = X11Window.getEventMask(rxid) | SubstructureNotifyMask
            X11Window.setEventMask(rxid, event_mask)
        self.connect("x11-child-map-event", self._on_x11_child_map_event)
        if PRE_REDIRECT_OR:
            try:
                # this import fails without the XComposite extension:
                import xpra.x11.composite  # noqa: F401
            except ImportError as e:
                windowlog("no pre-redirection of override-redirect windows: %s", e)
            else:
                self.pre_redirect_or = True
                self.connect("x11-child-create-event", self._on_x11_child_create_event)
                self.connect("x11-child-destroy-event", self._on_x11_child_destroy_event)
                self.connect("x11-child-reparent-event", self._on_x11_child_reparent_event)
        add_event_receiver(rxid, self)
        self.root_event_xid = rxid

    def _on_x11_child_map_event(self, _emitter, event: X11Event) -> None:
        self.do_x11_child_map_event(event)

    def do_x11_child_map_event(self, event: X11Event) -> None:
        windowlog("do_x11_child_map_event(%s)", event)
        if event.override_redirect:
            self._add_new_or_window(event.window)
        if self.pre_redirect_or:
            # if the window was pre-redirected and nothing claimed it,
            # (no longer override-redirect, ignored, or failed to manage): undo it
            from xpra.x11.composite import cancel_pre_redirect
            cancel_pre_redirect(event.window)

    # override-redirect windows are redirected as soon as they are created,
    # so that their backing pixmap is allocated when they are mapped and no contents are lost:
    def _on_x11_child_create_event(self, _emitter, event: X11Event) -> None:
        windowlog("x11_child_create_event(%s)", event)
        if event.override_redirect:
            from xpra.x11.composite import pre_redirect
            pre_redirect(event.window)

    def _on_x11_child_destroy_event(self, _emitter, event: X11Event) -> None:
        # the redirection is freed with the window, just forget about it:
        from xpra.x11.composite import cancel_pre_redirect
        cancel_pre_redirect(event.window, False)

    def _on_x11_child_reparent_event(self, _emitter, event: X11Event) -> None:
        # we won't see the `MapNotify` or `DestroyNotify` events for this window anymore:
        if event.parent != self.root_event_xid:
            from xpra.x11.composite import cancel_pre_redirect
            cancel_pre_redirect(event.window)

    def _add_new_window_common(self, window) -> int:
        windowlog("adding window %s", window)
        wid = super()._add_new_window_common(window)
        window.managed_connect("client-contents-changed", self._contents_changed)
        window.managed_connect("unmanaged", self._lost_window)
        window.managed_connect("grab", self._window_grab)
        window.managed_connect("ungrab", self._window_ungrab)
        if bell := self.get_subsystem("bell"):
            window.managed_connect("bell", bell._bell_signaled)
        if pointer := self.get_subsystem("pointer"):
            window.managed_connect("motion", pointer._motion_signaled)
        window.managed_connect("x11-property-changed", self._x11_property_changed)
        if not window.is_tray():
            window.managed_connect("restack", self._restack_window)
            window.managed_connect("initiate-moveresize", self._initiate_moveresize)
        return wid

    def _x11_property_changed(self, window, event) -> None:
        # name, dtype, dformat, value = event
        metadata = {"x11-property": event}
        wid = self.get_wid(window)
        if wid < 0:
            return
        for ss in self.window_sources():
            ms = getattr(ss, "window_metadata_supported", ())
            if "x11-property" in ms:
                ss.send(WINDOW_METADATA, wid, metadata)

    def allocate_wid(self, window) -> int:
        if "xid" in window.get_property_names():
            return window.get_property("xid")
        return super().allocate_wid(window)

    def _add_new_window(self, window) -> None:
        wid = self._add_new_window_common(window)
        geometry = window.get_property("geometry")
        log("Discovered new ordinary window: %s (geometry=%s)", window, geometry)
        window.managed_connect("notify::geometry", self._window_resized_signaled)
        self._send_new_window_packet(window)
        if PRE_MAP:
            # pre-map the window if any client will be showing it
            if window_sources := self.get_sources_by_type(WindowsConnection):
                log("pre-mapping window %#x for %s at %s", wid, window_sources, geometry)
                geometry = clamp_window(*geometry)[1]
                self.client_configure_window(window, geometry)
                window.show()
                for s in window_sources:
                    s.map_window(wid, window, geometry)
                self.schedule_configure_damage(wid, 0)

    def _window_resized_signaled(self, window, *args) -> None:
        x, y, nw, nh = window.get_property("geometry")[:4]
        geom = window.get_property("client-geometry")
        geomlog("XpraServer._window_resized_signaled(%s,%s) geometry=%s, desktop manager geometry=%s",
                window, args, (x, y, nw, nh), geom)
        window.set_property("client-geometry", (x, y, nw, nh))
        if not window.get_property("shown"):
            self.size_notify_clients(window)
            return
        wid = self.get_wid(window)
        if not wid:
            return
        if geom and tuple(geom[:2]) != (x, y):
            # the clients' own changes are recorded in `client-geometry` first,
            # so this is the application moving its window:
            for ss in self.window_sources():
                ss.add_pending_move(wid, x - geom[0], y - geom[1])
        if timer := self.snc_timers.pop(wid, 0):
            self.source_remove(timer)
        # TODO: find a better way to choose the timer delay
        configure_time = self.window_movers.get(wid, ("", 0.0))[1]
        delay = max(100, min(250, 250 + round(1000 * (configure_time - monotonic()))))
        self.snc_timers[wid] = self.timeout_add(int(delay), self.size_notify_clients, window, configure_time)

    def size_notify_clients(self, window, last_configure_time=-1.0) -> None:
        geomlog("size_notify_clients(%s, %s)", window, last_configure_time)
        wid = self.get_wid(window)
        if not wid:
            geomlog("size_notify_clients: window is gone")
            return
        self.snc_timers.pop(wid, 0)
        x, y, nw, nh = window.get_property("client-geometry")
        sources = self.window_sources()
        # only this window's own history matters here, not the other windows configured by the clients:
        mover, configure_time = self.window_movers.get(wid, ("", 0.0))
        if 0 < last_configure_time < configure_time:
            geomlog("size_notify_clients: client %r has configured the window since", mover)
            for ss in sources:
                ss.clear_pending_moves(wid)
            return
        # if this geometry change was caused by a client configure event,
        # the position must only be sent to the client that caused it,
        # and to the clients that have asked to follow the window positions (`sharing=sync`).
        # But if the application has moved its own window since the clients were last told where it is,
        # all the clients must follow, or the move would never be shown:
        moved_by_application = any(ss.has_unsent_move(wid) for ss in sources)
        recent = monotonic() - configure_time < CLIENT_CONFIGURE_TIMEOUT
        client_driven = bool(mover) and recent and not moved_by_application
        for ss in sources:
            sync_position = not client_driven or ss.uuid == mover or ss.follows_window_positions()
            geomlog("size_notify_clients: sending to %s, sync-position=%s", ss, sync_position)
            if sync_position:
                ss.move_resize_window(wid, window, x, y, nw, nh)
            else:
                ss.resize_window(wid, window, nw, nh, preserve_pending_moves=True)
            ss.damage(wid, window, 0, 0, nw, nh)

    def _add_new_or_window(self, xid: int) -> None:
        log("_add_new_or_window(%#x)", xid)
        if self._wm and xid == self._wm.get_focus_window():
            # this one is mapped, unlike the other windows the window manager owns:
            windowlog("ignoring the focus sink window %#x", xid)
            return
        root_overlay = self.get_subsystem("root-overlay")
        if root_overlay and root_overlay.is_overlay_window(xid):
            windowlog("ignoring root overlay window %#x", xid)
            return
        pid = 0
        with xswallow:
            pid = get_pid(xid)
        if pid == os.getpid():
            # one of our own windows (ie: a gtk menu or dialog):
            # the only ones we do want to manage are the system tray corral windows
            from xpra.x11.tray import get_tray_window
            if not get_tray_window(xid):
                windowlog("ignoring our own window %#x", xid)
                return
        if window := self.get_window(xid):
            if window.is_managed():
                windowlog("found existing window model %s for %#x, will refresh it", type(window), xid)
                ww, wh = window.get_dimensions()
                self.refresh_window_area(window, 0, 0, ww, wh, options={"min_delay": 50})
                return
            windowlog("found existing model %s (but no longer managed!) for %#x", type(window), xid)
            self._lost_window(window)
        try:
            with xsync:
                geom = X11WindowBindings().getGeometry(xid)
                if not geom:
                    windowlog(f"Window {xid:x} vanished")
                    return
                windowlog("Discovered new override-redirect window: %#x X11 geometry=%s", xid, geom)
        except Exception as e:
            windowlog("Window error (vanished already?): %s", e)
            return
        try:
            # pylint: disable=import-outside-toplevel
            from xpra.x11.tray import get_tray_window
            tray_xid: int = get_tray_window(xid)
            if tray_xid:
                tray_subsystem = self.get_subsystem("systray")
                assert tray_subsystem
                from xpra.x11.models.systray import SystemTrayWindowModel
                window = SystemTrayWindowModel(tray_xid, xid)
                wid = self._add_new_window_common(window)
                window.call_setup()
                self._send_new_tray_window_packet(wid, window)
            else:
                from xpra.x11.models.or_window import OverrideRedirectWindowModel
                window = OverrideRedirectWindowModel(xid)
                self._add_new_window_common(window)
                window.call_setup()
                window.managed_connect("notify::geometry", self._or_window_geometry_changed)
                packet_type = "window-create"
                self._do_send_new_window_packet(packet_type, window, window.get_property("geometry"))
                self.refresh_window(window)
        except Unmanageable as e:
            if window:
                windowlog("window %s is not manageable: %s", window, e)
                window.setup_failed(e)
                if self.get_wid(window) >= 0:
                    self._lost_window(window, False)
            else:
                windowlog.warn("cannot add window %#x: %s", xid, e)

    def _or_window_geometry_changed(self, window, _pspec=None) -> None:
        geom = window.get_property("geometry")
        x, y, w, h = geom
        if w >= 32768 or h >= 32768:
            geomlog.error("Error: not sending new invalid window dimensions: %ix%i !", w, h)
            return
        geomlog("or_window_geometry_changed: %s (window=%s)", geom, window)
        wid = self.get_wid(window)
        for ss in self.window_sources():
            ss.or_window_geometry(wid, window, x, y, w, h)

    def _show_desktop(self, wm, show) -> None:
        log("show_desktop(%s, %s)", wm, show)
        for ss in self.window_sources():
            ss.show_desktop(show)

    # --------------------------------------------------------------------
    # focus
    # --------------------------------------------------------------------

    def _restore_iconic_on_focus(self, wid: int) -> bool:
        if not RESTORE_ICONIC_ON_FOCUS or not wid:
            return False
        window = self.get_window(wid)
        # do not map hidden windows or alter trays / override-redirect windows:
        if (window is None or not window.is_managed() or window.is_OR() or window.is_tray()
                or not window.get_property("shown") or not window.get_property("iconic")):
            return False
        focuslog("restoring stale iconic state on focused window %#x: %s", wid, window)
        window.show()
        return True

    def _focus(self, server_source, wid: int, modifiers) -> None:
        focuslog("focus wid=%#x has_focus=%#x", wid, self._has_focus)
        # a repeated focus packet must also repair a stale minimized state:
        self._restore_iconic_on_focus(wid)
        if self.last_raised != wid:
            self.last_raised = 0
        if self._has_focus == wid == 0:
            return
        if self._has_focus != wid:
            self._focus_history.append(wid)
        hfid = self._has_focus
        had_focus = self.get_window(hfid)

        def reset_focus() -> None:
            focuslog("reset_focus() %#x / %s had focus", hfid, had_focus)
            keyboard = self.get_subsystem("keyboard")
            clear_keys_pressed: Callable[[], None] = getattr(keyboard, "clear_keys_pressed", noop)
            clear_keys_pressed()
            set_focused_state(had_focus, False)
            if wm := self._wm:
                # X11 has no state we can use to mean "no window has the focus",
                # so park it on the window manager's focus sink instead:
                # without this, the window that just lost the focus
                # would still be receiving all the key events we inject
                wm.reset_x_focus()
            self._has_focus = 0

        if wid == 0:
            reset_focus()
            return
        window = self.get_window(wid)
        if not window:
            reset_focus()
            return
        if window.is_OR():
            focuslog("cannot focus OR window: %s", window)
            return
        if not window.is_managed():
            focuslog.warn("Warning: window %s is no longer managed!", window)
            return
        with xswallow:
            self.last_raised = wid
            window.raise_window()
            # Another window may have covered it without changing the input focus.
            if self._has_focus == wid:
                return
            focuslog("focus: giving focus to %s", window)
            window.give_client_focus()
        # EWMH: activating a window also clears its demands-attention state
        # (`get` returns the default for the models that have no such property)
        if window.get("attention-requested", False):
            focuslog("focus: clearing the attention request of %s", window)
            window.update_wm_state("attention-requested", False)
        set_focused_state(had_focus, False)
        set_focused_state(window, True)
        if server_source and modifiers is not None:
            make_keymask_match = getattr(server_source, "make_keymask_match", noop)
            focuslog("focus: will set modifier mask to %s using %s", modifiers, make_keymask_match)
            make_keymask_match(modifiers)
        self._has_focus = wid

    def get_focus(self) -> int:
        return self._has_focus

    def _send_new_window_packet(self, window) -> None:
        self._do_send_new_window_packet(WINDOW_CREATE, window, window.get_property("geometry"))

    def _send_new_tray_window_packet(self, wid: int, window) -> None:
        # trays are just `window-create` packets carrying `tray=True` in their metadata:
        self._do_send_new_window_packet(WINDOW_CREATE, window, window.get_property("geometry"))
        self.refresh_window(window)

    def _lost_window(self, window, wm_exiting=False) -> None:
        wid = self.get_wid(window)
        # Reset focus before sending WINDOW_DESTROY.
        # The window may only be withdrawn: if it still had the focused state,
        # we would pick it up again when the application maps it again.
        if self._has_focus == wid:
            self.reset_focus()
        elif not wm_exiting:
            self.restore_active_window(window)
        wid = self._remove_window(window)
        self.cancel_configure_damage(wid)
        self.window_movers.pop(wid, None)
        if self._exit_with_windows and not self.models():
            log.info("no more windows to manage, exiting")
            self.server.clean_quit()
        elif not wm_exiting:
            self.repaint_root_overlay()

    def restore_active_window(self, window) -> None:
        """
        A window can become `_NET_ACTIVE_WINDOW` without being given the input focus,
        ie: a short-lived transient window which sends a `_NET_ACTIVE_WINDOW` client message.
        When it goes away, the property must go back to the window which does have the focus,
        otherwise the toolkits which rely on it consider that window inactive.
        """
        with xswallow:
            if root_get("_NET_ACTIVE_WINDOW", "u32") != window.xid:
                return
            focused = self.get_window(self._has_focus)
            xid = focused.xid if focused else XNone
            focuslog("restore_active_window(%s) giving it back to %#x", window, xid)
            root_set("_NET_ACTIVE_WINDOW", "u32", xid)

    def _x11_focus_in_event(self, wm, event: X11Event) -> None:
        """Clear server focus when X11 falls back to the root window.

        Focus packets are generated by the client, so do not synthesize an
        unfocus packet here: that could race with the client's window removal
        and focus transition.
        """
        if event.window == get_root_xid() and event.detail in (NotifyPointerRoot, NotifyDetailNone):
            focuslog("root focus (%s), clearing server focus %#x", event.detail, self._has_focus)
            self.reset_focus()

    def _contents_changed(self, window, event) -> None:
        if window.is_OR() or window.is_tray() or window.get_property("shown"):
            options = {"damage": True}
            if getattr(event, "more", False):
                options["more"] = True
            self.refresh_window_area(window, event.x, event.y, event.width, event.height, options=options)

    def _window_grab(self, window, event) -> None:
        grab_id = self.get_wid(window)
        grablog("window_grab(%s, %s) has_grab=%#x, has focus=%#x, grab window=%s",
                window, event, self._has_grab, self._has_focus, grab_id)
        if grab_id < 0 or self._has_grab == grab_id:
            return
        if KEEP_FOCUS_GRAB and self._has_grab and self._has_grab == self._has_focus and window.is_OR():
            # X11 tells the focused window about every keyboard grab, whichever window it is for,
            # so the client has already grabbed its input for the focused window.
            # Grabbing again for the popup would make the client think that it has lost the focus (#5197)
            grablog("the focused window already has the grab, not moving it to %s", window)
            return
        self._has_grab = grab_id
        for ss in self.grab_sources():
            ss.window_grab(self._has_grab)

    def grab_sources(self) -> tuple:
        """
        The clients that should grab their local pointer and keyboard when an X11 window grabs them:
        the client driving the session - its input is almost always what triggered the grab.
        If there is no ui driver, all the clients that are allowed to interact with the session.
        """
        sources = self.window_sources()
        ui_driver = self.server.ui_driver
        if ui_driver:
            if driver := tuple(ss for ss in sources if ss.uuid == ui_driver):
                return driver
        return tuple(ss for ss in sources if not is_readonly_source(ss))

    def _window_ungrab(self, window, event) -> None:
        grab_id = self.get_wid(window)
        grablog("window_ungrab(%s, %s) has_grab=%#x, has focus=%#x, grab window=%s",
                window, event, self._has_grab, self._has_focus, grab_id)
        if not self._has_grab:
            return
        self._has_grab = 0
        # sending an ungrab to a client which does not hold the grab is harmless,
        # and this ensures that no client is left holding a stale grab:
        for ss in self.window_sources():
            ss.window_ungrab(grab_id)

    def _initiate_moveresize(self, window, event) -> None:
        geomlog("initiate_moveresize(%s, %s)", window, event)
        if len(event.data) != 5:
            geomlog.warn("Warning: ignoring invalid _NET_WM_MOVERESIZE message")
            geomlog.warn(" expected 5 values but got %i: %s", len(event.data), event.data)
            return
        wid = self.get_wid(window)
        wsources = self.window_sources()
        if not wsources:
            return
        driversources = [ss for ss in wsources if self.server.ui_driver == ss.uuid]
        source = driversources[0] if driversources else wsources[0]
        source.initiate_moveresize(wid, window, *event.data)

    def _restack_window(self, window, detail, sibling) -> None:
        wid = self.get_wid(window)
        focuslog("restack window(%s) wid=%#x, current focus=%s", (window, detail, sibling), wid, self._has_focus)
        if self.last_raised != wid:
            self.last_raised = 0
        if detail == 0 and self._has_focus == wid:
            return
        for ss in self.window_sources():
            ss.restack_window(wid, window, detail, sibling)

    def _set_window_state(self, wid: int, window, new_window_state: dict) -> Sequence[str]:
        if not new_window_state:
            return ()
        nws = typedict(new_window_state)
        metadatalog("set_window_state%s", (wid, window, new_window_state))
        changes: dict[str, Any] = {}
        if "frame" in new_window_state:
            frame = nws.inttupleget("frame", (0, 0, 0, 0))
            window.set_property("frame", frame)
        if "iconified" in new_window_state:
            iconified = nws.boolget("iconified")
            if window.is_OR():
                log("ignoring iconified=%s on OR window %s", iconified, window)
            else:
                if window.get_property("iconic") != bool(iconified):
                    window.set_property("iconic", iconified)
                    changes["iconified"] = bool(iconified)
        # a focus update may arrive without an explicit iconified=False update,
        # an explicit minimize request in the same packet still takes precedence:
        if nws.boolget("focused") and not nws.boolget("iconified"):
            if self._restore_iconic_on_focus(wid):
                changes["iconified"] = False
        for k in (
                "maximized", "above",
                "below", "fullscreen",
                "sticky", "shaded",
                "skip-pager", "skip-taskbar", "focused",
        ):
            if k not in nws:
                continue
            new_state = nws.boolget(k)
            cur_state = bool(window.get_property(k))
            if cur_state != new_state:
                window.update_wm_state(k, new_state)
                changes[k] = new_state
        metadatalog("set_window_state: changes=%s", changes)
        return tuple(changes.keys())

    @staticmethod
    def get_window_position(window) -> tuple[int, int] | None:
        if window is None or window.is_OR() or window.is_tray():
            return None
        pos = window.get_property("client-geometry")
        if not pos:
            pos = window.get_property("geometry")
            if not pos:
                return None
        return pos[0], pos[1]

    @staticmethod
    def get_window_geometry(window) -> tuple[int, int, int, int]:
        # the client-geometry is where the window is meant to be,
        # which is what the clients should agree on:
        if not (window.is_OR() or window.is_tray()):
            geometry = window.get_property("client-geometry")
            if geometry and len(geometry) == 4:
                return tuple(geometry)
        return WindowServer.get_window_geometry(window)

    def resolve_monitor_geometry(self, proto, geometry: Sequence[int], monitor: typedict) -> tuple[int, ...]:
        if not (ss := self.get_server_source(proto)) or not hasattr(ss, "get_monitor_position"):
            return tuple(geometry)
        index = monitor.intget("index", -1) if monitor else -1
        position = monitor.inttupleget("position") if monitor else ()
        resolved = ss.get_monitor_position(index, position) if index >= 0 and len(position) == 2 else None
        if not resolved:
            # no usable monitor information (ie: the client did not send any),
            # the position is still relative to this client's area of the display (`sharing=combine`):
            ox, oy = ss.get_display_origin()
            if ox or oy:
                geomlog("translated client position %s by its display origin %s", geometry[:2], (ox, oy))
            return geometry[0] + ox, geometry[1] + oy, geometry[2], geometry[3]
        x, y = resolved
        geomlog("resolved client monitor %i position %s to %s", index, position, resolved)
        return x, y, geometry[2], geometry[3]

    def update_window_stacking(self, wids: Sequence[int]) -> None:
        if not self._wm:
            return
        stacking = []
        seen = set()
        for wid in wids:
            window = self.get_window(wid)
            if not window or window.is_OR() or window.is_tray():
                continue
            xid = window.get_property("xid")
            if xid not in seen:
                seen.add(xid)
                stacking.append(xid)
        focuslog("client window stacking order: %s", stacking)
        self._wm.update_window_stacking(stacking)

    @staticmethod
    def client_configure_window(win, geometry) -> None:
        log("client_configure_window(%s, %s)", win, geometry)
        old_geom = win.get_property("client-geometry")
        update_geometry = geometry != old_geom
        if update_geometry:
            win.set_property("client-geometry", geometry)
        if not win.get_property("shown"):
            win.show()
            return
        if update_geometry:
            win._update_client_geometry()

    def get_info(self, proto) -> dict[str, Any]:
        info = super().get_info(proto)
        info.setdefault("window", {}).update({
            "focused": self._has_focus,
            "grabbed": self._has_grab,
        })
        return info

    def get_window_info(self, window) -> dict[str, Any]:
        info = super().get_window_info(window)
        info |= {
            "focused": bool(self._has_focus and self.get_wid(window) == self._has_focus),
            "grabbed": bool(self._has_grab and self.get_wid(window) == self._has_grab),
        }
        if not (window.is_OR() or window.is_tray()):
            info["shown"] = window.get_property("shown")
            if cg := window.get_property("client-geometry"):
                info["client-geometry"] = cg
        return info

    # --------------------------------------------------------------------
    # packet handlers
    # --------------------------------------------------------------------

    def _process_map(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        if not (ss := self.get_server_source(proto)):
            return  # should not happen
        wid = packet.get_wid()
        x = packet.get_i16(2)
        y = packet.get_i16(3)
        w = packet.get_u16(4)
        h = packet.get_u16(5)
        window = self.get_window(wid)
        if not window:
            windowlog("cannot map window %#x: not found, already removed?", wid)
            return
        if window.is_OR():
            windowlog.warn("Warning: received map event on OR window %s", wid)
            return
        monitor = typedict(packet.get_dict(8) if len(packet) >= 9 else {})
        x, y, w, h = check_geometry(self.resolve_monitor_geometry(proto, (x, y, w, h), monitor), self.MIN_WINDOW_SIZE)
        geomlog("client %s mapped window %#x - %s, at: %s", ss, wid, window, (x, y, w, h))
        if is_window_hidden(ss, window):
            # `sharing=combine`: this window does not belong on this client's area,
            # the user must have un-minimized it - put it back out of the way:
            sharinglog("ignoring map of hidden window %#x from %s", wid, ss)
            if update := getattr(ss, "update_window_visibility", None):
                # noinspection calling-non-callable
                update(wid, window, force=True)
            return
        self._window_mapped_at(proto, wid, window, (x, y, w, h))
        cp = {}
        if len(packet) >= 7:
            cp = packet.get_dict(6)
        cp["event"] = "map"
        self._set_client_properties(proto, wid, window, cp)
        if not self.server.ui_driver:
            self.server.set_ui_driver(ss)
        if self.server.ui_driver == ss.uuid or not window.get_property("shown"):
            if len(packet) >= 8:
                state = packet.get_dict(7)
                self._set_window_state(wid, window, state)
            geometry = self.client_clamp_window(proto, wid, window, x, y, w, h)
            self.client_configure_window(window, geometry)
            if self.get_window_geometry(window)[2:4] == (w, h):
                ss.record_client_size(wid, (w, h))
        self.refresh_window_area(window, 0, 0, w, h)

    def _process_unmap(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        wid = packet.get_wid()
        window = self.get_window(wid)
        if not window:
            log("cannot unmap window %#x: not found, already removed?", wid)
            return
        assert not window.is_OR()
        ss = self.get_server_source(proto)
        if ss is None:
            return
        self._window_mapped_at(proto, wid, window)
        if is_window_hidden(ss, window):
            # `sharing=combine`: this client is only echoing the iconification
            # we asked it for, the window is still shown by the other clients:
            sharinglog("ignoring unmap of hidden window %#x from %s", wid, ss)
            return
        if len(packet) >= 4:
            state = packet.get_dict(3)
            self._set_window_state(wid, window, state)
        if window.get_property("shown"):
            geomlog("client %s unmapped window %#x - %s", ss, wid, window)
            for ss in self.window_sources():
                ss.unmap_window(wid, window)
            window.unmap()
            iconified = len(packet) >= 3 and packet.get_bool(2)
            if iconified and not window.get_property("iconic"):
                window.set_property("iconic", True)
            window.hide()
            self.repaint_root_overlay()

    def client_clamp_window(self, proto, wid: int, window, x: int, y: int, w: int, h: int):
        if not CLAMP_WINDOW_TO_ROOT:
            return x, y, w, h
        ss = self.get_server_source(proto)
        if ss and is_window_hidden(ss, window):
            # this client cannot see this window, sending it a correction would be meaningless
            sharinglog("not clamping hidden window %#x for %s", wid, ss)
            return x, y, w, h
        mod, geom = clamp_window(x, y, w, h)
        if mod and ss:
            x, y, w, h = geom
            ss.move_resize_window(wid, window, x, y, w, h)
        return geom

    def do_process_window_configure(self, proto, wid, config: typedict) -> None:
        if self.is_readonly(proto):
            return
        window = self.get_window(wid)
        if not window:
            geomlog("cannot configure window %#x: not found, already removed?", wid)
            return
        ss = self.get_server_source(proto)
        if not ss:
            return

        if not self.server.ui_driver and config.boolget("drive", True):
            self.server.set_ui_driver(ss)
        is_ui_driver = self.server.ui_driver == ss.uuid

        if properties := self.get_configure_client_properties(proto, wid, config):
            metadatalog("window client properties updates: %s", properties)
            self._set_client_properties(proto, wid, window, properties)

        if is_window_hidden(ss, window):
            # `sharing=combine`: this window is not on this client's area of the display,
            # so its geometry and state are none of this client's business:
            sharinglog("ignoring configure of hidden window %#x from %s", wid, ss)
            config = typedict({k: v for k, v in config.items() if k in ("pointer", "modifiers")})

        if geometry := config.inttupleget("geometry"):
            geomlog("window %i at %s for %s", wid, geometry, proto)
            self._window_mapped_at(proto, wid, window, geometry)

        pointer = self.get_subsystem("pointer")
        if "pointer" in config and pointer and pointer.may_move_pointer(ss) and features.pointer and not self.is_readonly(proto):
            pointer_data = typedict(config.dictget("pointer"))
            pointerlog("configure pointer data: %s", pointer_data)
            pwid = pointer_data.intget("wid", 0)
            position = pointer_data.inttupleget("position")
            device_id = pointer_data.intget("device-id")
            props = pointer_data.dictget("properties")
            if pwid == wid and window.is_OR():
                pwid = 0
            if pointer.process_configure_pointer(proto, device_id, pwid, position, props):
                modifiers_data = config if "modifiers" in config else pointer_data
                if self._has_focus == pwid and "modifiers" in modifiers_data:
                    modifiers = modifiers_data.strtupleget("modifiers")
                    pointer._update_modifiers(proto, pwid, modifiers)

        if window.is_tray():
            if geometry and is_ui_driver and not self.is_readonly(proto):
                traylog(f"systray {window} configured to: %s", geometry)
                with xlog:
                    window.move_resize(*geometry)
            self.schedule_configure_damage(wid)
            return

        if "state" in config and is_ui_driver:
            state = config.dictget("state")
            self._set_window_state(wid, window, state)

        if geometry and self.is_moved_by_another_client(ss, wid):
            # this client is following the window as another client moves it,
            # so this is just an echo of the position we sent it,
            # which may not be exact (ie: window frame adjustments) - and would be sent back:
            sharinglog("ignoring geometry %s for window %#x from %s: another client is moving it", geometry, wid, ss)
            geometry = ()

        if not geometry or window.is_OR() or self.is_readonly(proto):
            return
        damage = not window.get_property("shown")
        x, y, w, h = geometry
        ocg = window.get_property("client-geometry") or ()
        counter = config.intget("resize-counter", 0)
        stale_position = ss.is_stale_configure(wid, counter)
        if stale_position:
            old_size = tuple(ocg[2:4])
            if len(old_size) != 2 or (w, h) == old_size or not ss.is_current_configure_size(wid, counter, old_size):
                geomlog("ignoring stale geometry %s for window %#x from %s at revision %i", geometry, wid, ss, counter)
                return
            # Apply the resize at the current position. The geometry notification will
            # carry the new size along with any application move that is still queued.
            geometry = (*ocg[:2], w, h)
        else:
            ss.clear_pending_moves(wid)
            geometry = self.client_clamp_window(proto, wid, window, x, y, w, h)
        geomlog("new geometry: %s", geometry)
        self.client_configure_window(window, geometry)
        ncg = window.get_property("client-geometry") or ()
        if tuple(ncg[2:4]) == (w, h):
            ss.record_client_size(wid, (w, h))
        if ocg != ncg:
            self.repaint_root_overlay()
            damage = True
            if not stale_position:
                self.window_movers[wid] = ss.uuid, monotonic()
                if len(ncg) == 4:
                    nx, ny, nw, nh = ncg
                    resized = ocg[2:4] != ncg[2:4]
                    for s in self.window_sources():
                        if s == ss:
                            continue
                        if s.follows_window_positions():
                            # this client also wants to follow the window position:
                            s.move_resize_window(wid, window, nx, ny, nw, nh)
                        elif resized and SHARING_SYNC_SIZE:
                            s.resize_window(wid, window, nw, nh)
        if damage:
            self.schedule_configure_damage(wid)

    def is_moved_by_another_client(self, ss, wid: int) -> bool:
        if not ss.follows_window_positions():
            return False
        uuid, when = self.window_movers.get(wid, ("", 0.0))
        return bool(uuid) and uuid != ss.uuid and monotonic() - when < CLIENT_CONFIGURE_TIMEOUT

    def schedule_configure_damage(self, wid: int, delay=CONFIGURE_DAMAGE_RATE) -> None:
        if self.configure_damage_timers.get(wid):
            return

        def damage() -> None:
            self.configure_damage_timers.pop(wid, None)
            window = self.get_window(wid)
            if window and window.is_managed():
                self.refresh_window(window)

        self.configure_damage_timers[wid] = self.timeout_add(delay, damage)

    def cancel_configure_damage(self, wid: int) -> None:
        if timer := self.configure_damage_timers.pop(wid, None):
            self.source_remove(timer)

    def cancel_all_configure_damage(self) -> None:
        timers = tuple(self.configure_damage_timers.values())
        self.configure_damage_timers = {}
        for timer in timers:
            self.source_remove(timer)

    def _set_client_properties(self, proto, wid: int, window, new_client_properties: dict) -> None:
        """
        Override so we can update the workspace on the window directly,
        instead of storing it as a client property
        """
        workspace = typedict(new_client_properties).intget("workspace", -1)

        def wn(w) -> str:
            return WORKSPACE_NAMES.get(w) or str(w)

        workspacelog("workspace from client properties %s: %s", new_client_properties, wn(workspace))
        if workspace >= 0:
            if not self.is_readonly(proto):
                window.move_to_workspace(workspace)
            new_client_properties.pop("workspace", None)
        super()._set_client_properties(proto, wid, window, new_client_properties)

    def raise_window_under_pointer(self, wid: int) -> None:
        """
        Called by the pointer subsystem when the pointer moves,
        so we can raise the window under the cursor
        (gtk raise does not change window stacking, just focus).
        """
        if wid <= 0 or (self.last_raised == wid and not ALWAYS_RAISE_WINDOW):
            return
        window = self.get_window(wid)
        if not window:
            pointerlog("raise_window_under_pointer(%s) invalid window id", wid)
            return
        self.last_raised = wid
        pointerlog("raising %s", window)
        with xswallow:
            window.raise_window()

    @packet_handler(WINDOW_DISMISS, main_thread=True)
    def _process_dismiss(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        ss = self.get_server_source(proto)
        if ss is None:
            return
        wid = packet.get_wid()
        window = self.get_window(wid)
        if not window or not window.is_OR() or window.is_tray() or is_window_hidden(ss, window):
            return
        # XUngrabPointer / XUngrabKeyboard cannot release another X11 client's grabs.
        # Making the grab window unviewable releases them in the X server, without
        # relying on the application to handle Escape or WM_DELETE_WINDOW.
        windowlog("dismissing popup %#x: %s", wid, window)
        with xswallow:
            X11WindowBindings().Unmap(window.get_property("xid"))

    def _process_close(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        wid = packet.get_wid()
        window = self.get_window(wid)
        windowlog("client closed window %s - %s", wid, window)
        if window:
            window.request_close()
        else:
            windowlog("cannot close window %s: it is already gone!", wid)
        self.repaint_root_overlay()

    @packet_handler(WINDOW_SIGNAL, main_thread=True)
    def _process_signal(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        wid = packet.get_wid()
        sig = packet.get_str(2)
        if sig not in WINDOW_SIGNALS:
            log.warn(f"Warning: window signal {sig!r} not handled")
            return
        w = self.get_window(wid)
        if not w:
            log.warn(f"Warning: window {wid:#x} not found")
            return
        pid = w.get_property("pid")
        log("window-signal %s for wid=%#x, pid=%s", sig, wid, pid)
        if not pid:
            log.warn(f"Warning: no pid found for window {wid:#x}, cannot send {sig}")
            return
        try:
            sigval = getattr(signal, sig)
            os.kill(pid, sigval)
            log.info(f"sent signal {sig!r} to pid {pid} for window {wid:#x}")
        except Exception as e:
            log("_process_signal(%s, %s)", proto, packet, exc_info=True)
            log.error(f"Error: failed to send signal {sig!r} to pid {pid} for window {wid:#x}")
            log.estr(e)

    def refresh_window_area(self, window, x: int, y: int, width: int, height: int, options=None) -> None:
        super().refresh_window_area(window, x, y, width, height, options)
        if root_overlay := self.get_subsystem("root-overlay"):
            root_overlay.update_window(window, x, y, width, height)
