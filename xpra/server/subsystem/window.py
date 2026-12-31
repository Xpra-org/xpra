# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.
# pylint: disable-msg=E1101

from time import monotonic
from typing import Any, NoReturn
from collections.abc import Sequence

from xpra.constants import MAX_WINDOW_SIZE
from xpra.os_util import get_hex_uuid
from xpra.util.objects import typedict
from xpra.util.str_fn import csv
from xpra.server.common import is_readonly_source
from xpra.server.subsystem.stub import StubSubsystem
from xpra.server.source.window import WindowsConnection
from xpra.platform.events import add_handler, remove_handler
from xpra.net.common import Packet, packet_handler
from xpra.net.constants import ConnectionMessage
from xpra.net.packet_values import get_int_tuples
from xpra.net.packet_type import (
    WINDOW_CREATE, WINDOW_CLOSE, WINDOW_STACKING, WINDOW_FOCUS, WINDOW_UNMAP, WINDOW_CONFIGURE, WINDOW_REFRESH, WINDOW_MAP, WINDOW_ACK, WINDOW_ACTION,
)
from xpra.log import Logger

log = Logger("window")
focuslog = Logger("focus")
metalog = Logger("metadata")
geomlog = Logger("geometry")
eventslog = Logger("events")
sharinglog = Logger("sharing")

RENDER_SIZE = "encoding.render-size"
# the clients can send large values when they are downscaling,
# but these must still fit in a C integer once added up (ie: `rectangle`):
MAX_GEOMETRY = 2**20
# the client properties are kept until the window is closed:
MAX_CLIENT_PROPERTIES = 64
MAX_CLIENT_PROPERTY_SIZE = 1024


def check_geometry(geometry: Sequence[int], min_size: int = 0) -> tuple[int, ...]:
    """
    Refuses invalid values, but only clamps the sizes that are too large or smaller than `min_size`:
    a client that is downscaling can legitimately ask for more than we support.
    """
    x, y, w, h = get_int_tuples((geometry, ), "geometry", 4, 1, MAX_GEOMETRY, "window")[0]
    if w < 0 or h < 0:
        raise ValueError(f"invalid window geometry size: {w}x{h}")
    return x, y, max(min_size, min(MAX_WINDOW_SIZE, w)), max(min_size, min(MAX_WINDOW_SIZE, h))


def control_error(*args, **kwargs) -> NoReturn:
    from xpra.net.control.common import ControlError
    raise ControlError(*args, **kwargs)


class WindowServer(StubSubsystem):
    """
    Mixin for servers that forward windows.
    """
    __slots__ = (
        "_counter", "_id_to_window", "_max_window_id", "_window_to_id", "border", "client_properties",
        "epoch", "window_filters", "window_max_size", "window_min_size",
    )
    PREFIX = "window"
    # the X11 servers use 1, as X11 windows cannot be empty:
    MIN_WINDOW_SIZE = 0

    def __init__(self, server=None):
        StubSubsystem.__init__(self, server)
        # Window id 0 is reserved for "not a window"
        self._max_window_id = 1
        self._window_to_id: dict[Any, int] = {}
        self._id_to_window: dict[int, Any] = {}
        self._counter = 0
        # changes whenever the window ids given out before are no longer valid,
        # unlike the server's uuid which is preserved by upgrades.
        # our counter starts again with every server process, and so does the epoch:
        self.epoch = get_hex_uuid()
        # the default border for the clients that don't specify one:
        self.border = ""
        self.window_filters = []
        self.window_min_size = 0, 0
        self.window_max_size = 2 ** 15 - 1, 2 ** 15 - 1
        # keep properties specific to a client uuid, outside the connection instance
        # so they will survive a re-connection:
        self.client_properties: dict[int, dict] = {}

    def get_models(self) -> dict[Any, int]:
        """
        Live mapping of window model -> window id for every window the server
        currently manages. Callers must not mutate the returned dict.
        Prefer `get_wid(model)` for single-lookup callers.
        """
        return self._window_to_id

    def get_wid(self, model) -> int | None:
        """ window id for `model`, or None if it is not managed """
        return self._window_to_id.get(model)

    def init(self, opts) -> None:
        def parse_window_size(v, default_value=(0, 0)):
            try:
                # split on "," or "x":
                pv = tuple(int(x.strip()) for x in v.replace(",", "x").split("x", 1))
                w, h = pv
                if w <= 0 or h <= 0 or w >= 32768 or h >= 32768:
                    raise ValueError(f"invalid window size {w}x{h}")
                return w, h
            except Exception:
                return default_value

        self.border = opts.border or ""
        self.window_min_size = parse_window_size(opts.min_size, (0, 0))
        self.window_max_size = parse_window_size(opts.max_size, (2 ** 15 - 1, 2 ** 15 - 1))

    def setup(self) -> None:
        minw, minh = self.window_min_size
        maxw, maxh = self.window_max_size
        # `update_size_constraints` / `load_existing_windows` may be
        # overridden by variant subsystem subclasses (SeamlessWindowServer,
        # DesktopWindowServer, ShadowWindowServer); standard MRO will pick
        # the right one.
        self.update_size_constraints(minw, minh, maxw, maxh)
        # when the main loop runs, load the windows:
        self.idle_add(self.load_existing_windows)
        self.server.connect("last-client-exited", self.reset_focus)
        self.add_window_control_commands()
        add_handler("suspend", self.suspend_event)
        add_handler("resume", self.resume_event)

    def add_window_control_commands(self) -> None:
        from xpra.util.parsing import parse_scaling_value, from0to100
        from xpra.net.control.common import parse_boolean_value, parse_4intlist
        ac = self.args_control
        ac("focus", "give focus to the window id", min_args=1, max_args=1, validation=[int])
        ac("map", "maps the window id", min_args=1, max_args=1, validation=[int])
        ac("unmap", "unmaps the window id", min_args=1, max_args=1, validation=[int])
        ac("border", "set the default window border for clients, ie: 'red,10' or 'auto,5:off'", min_args=1, max_args=1)
        ac("show-all-windows", "make all the windows visible", max_args=0)
        ac("suspend", "suspend screen updates", max_args=0)
        ac("resume", "resume screen updates", max_args=0)
        ac("ungrab", "cancels any grabs", max_args=0)
        ac("workspace", "move a window to a different workspace", min_args=2, max_args=2, validation=[int, int])
        ac("close", "close a window", min_args=1, max_args=1, validation=[int])
        ac("delete", "delete a window", min_args=1, max_args=1, validation=[int])
        ac("move", "move a window", min_args=3, max_args=3, validation=[int, int, int])
        ac("resize", "resize a window", min_args=3, max_args=3, validation=[int, int, int])
        ac("moveresize", "move and resize a window", min_args=5, max_args=5, validation=[int, int, int, int, int])
        ac("scaling-control", "set the scaling-control aggressiveness (from 0 to 100)", min_args=1, validation=[from0to100])
        ac("scaling", "set a specific scaling value, ie: '50%', '2/3' or '3/2' - a single number is a divisor: '2' is '1/2'",
           min_args=1, validation=[parse_scaling_value])
        ac("auto-refresh", "set a specific auto-refresh value", min_args=1, validation=[float])
        ac("refresh", "refresh some or all windows", min_args=0)
        ac("encoding", "picture encoding", min_args=2)
        ac("request-update", "request a screen update using a specific encoding", min_args=3)
        ac("video-region-enabled", "enable video region", min_args=2, max_args=2, validation=[int, parse_boolean_value])
        ac("video-region-detection", "enable video detection", min_args=2, max_args=2, validation=[int, parse_boolean_value])
        ac("video-region-exclusion-zones",
           "set window regions to exclude from video regions: 'WID,(x,y,w,h),(x,y,w,h),..', ie: '1 (0,10,100,20),(200,300,20,20)'",
           min_args=2, max_args=2, validation=[int, parse_4intlist])
        ac("video-region", "set the video region", min_args=5, max_args=5, validation=[int, int, int, int, int])
        ac("reset-video-region", "reset video region heuristics", min_args=1, max_args=1, validation=[int])
        ac("lock-batch-delay", "set a specific batch delay for a window", min_args=2, max_args=2, validation=[int, int])
        ac("unlock-batch-delay",
           "let the heuristics calculate the batch delay again for a window (following a 'lock-batch-delay')",
           min_args=1, max_args=1, validation=[int])
        ac("remove-window-filters", "remove all window filters", min_args=0, max_args=0)
        ac("add-window-filter", "add a window filter", min_args=4, max_args=5)
        ac("image-filter", "configure the image filter", min_args=2, max_args=2, validation=[str, str])
        ac("client-property", "set a client property", min_args=4, max_args=5, validation=[int])
        # encoding bits:
        for name in (
                "quality", "min-quality", "max-quality",
                "speed", "min-speed", "max-speed",
        ):
            ac(name, "set encoding %s (from 0 to 100)" % name, min_args=1, validation=[from0to100])

    def cleanup(self) -> None:
        remove_handler("suspend", self.suspend_event)
        remove_handler("resume", self.resume_event)
        for window in tuple(self._window_to_id.keys()):
            window.unmanage()
        # this can cause errors if we receive packets during shutdown:
        # self._window_to_id = {}
        # self._id_to_window = {}

    def suspend_event(self, *_args) -> None:
        self.cleanup_video_encoders()

    def resume_event(self, *_args) -> None:
        self.cleanup_video_encoders()

    def cleanup_video_encoders(self) -> None:
        for source in self.window_sources():
            source.cleanup_video_encoders()

    def load_existing_windows(self) -> None:
        """ this method is overriden by most types of servers """

    def get_server_features(self, _source) -> dict[str, Any]:
        return {
            "windows": True,
            "border": self.border,
            "window": {"epoch": self.epoch},
        }

    def get_info(self, _proto) -> dict[str, Any]:
        count = sum(int(window.is_managed()) for window in tuple(self._id_to_window.values()))
        filter_info = tuple((uuid, repr(f)) for uuid, f in self.window_filters)
        return {
            "window": {
                "count": count,
                "filters": filter_info,
                "border": self.border,
                "epoch": self.epoch,
            }
        }

    def get_ui_info(self, _proto, **kwargs) -> dict[str, Any]:
        """ info that must be collected from the UI thread
            (ie: things that query the display)
        """
        wids = kwargs.get("wids", ())
        return {"windows": self.get_windows_info(wids)}

    def parse_hello(self, ss, caps: typedict) -> str | ConnectionMessage:
        self.parse_hello_ui_window_settings(ss, caps)
        return ""

    def parse_hello_ui_window_settings(self, ss, c: typedict) -> None:
        """
        this method is overriden by the `seamless` server to set frame extents
        """

    def window_sources(self, exclude=None) -> tuple:
        return self.get_sources_by_type(WindowsConnection, exclude=exclude)

    def add_new_client(self, *_args) -> None:
        minw, minh = self.window_min_size
        maxw, maxh = self.window_max_size
        for ss in self.window_sources():
            if is_readonly_source(ss):
                # must not change the size of the session's windows
                continue
            cminw, cminh = ss.window_min_size
            cmaxw, cmaxh = ss.window_max_size
            minw = max(minw, cminw)
            minh = max(minh, cminh)
            if cmaxw > 0:
                maxw = min(maxw, cmaxw)
            if cmaxh > 0:
                maxh = min(maxh, cmaxh)
        maxw = max(1, maxw)
        maxh = max(1, maxh)
        if minw > 0 and minw > maxw:
            maxw = minw
        if minh > 0 and minh > maxh:
            maxh = minh
        self.update_size_constraints(minw, minh, maxw, maxh)

    def get_configure_client_properties(self, proto, wid: int, config: typedict) -> dict:
        """
        The client properties of a `window-configure` packet.
        If the client sent it before it received the latest window size,
        its render size is for the previous size (ie: 1x1 for a window that is now 360x380):
        drop it, the client sends a new one once it has resized the window.
        """
        properties = dict(config.dictget("properties") or {})
        if RENDER_SIZE in properties:
            ss = self.get_server_source(proto)
            counter = config.intget("resize-counter", 0)
            if isinstance(ss, WindowsConnection) and ss.is_stale_size(wid, counter):
                geomlog("ignoring stale render size %s for window %#x at revision %i",
                        properties.pop(RENDER_SIZE), wid, counter)
        return properties

    def _set_client_properties(self, proto, wid: int, window, new_client_properties: dict) -> None:
        """
        Allows us to keep window properties for a client after disconnection.
        (we keep it in a map with the client's uuid as key)
        """
        if ss := self.get_server_source(proto):
            ss.set_client_properties(wid, window, typedict(new_client_properties))
            # filter out encoding properties, which are expected to be set every time:
            ncp = {}
            for k, v in new_client_properties.items():
                if v is None:
                    log.warn("removing invalid None property for %s", k)
                    continue
                k = str(k)
                if k == "event":
                    # event is used as a workaround in _process_map,
                    # it isn't a real client property and should not be stored:
                    continue
                if k.startswith("encoding"):
                    continue
                if len(k) + len(str(v)) > MAX_CLIENT_PROPERTY_SIZE:
                    log.warn("Warning: client property %r is too large", k[:64])
                    continue
                ncp[k] = v
            if ncp:
                log("set_client_properties updating window %#x of source %s with %s", wid, ss.uuid, ncp)
                client_properties = self.client_properties.setdefault(wid, {}).setdefault(ss.uuid, {})
                if len(client_properties.keys() | ncp.keys()) > MAX_CLIENT_PROPERTIES:
                    log.warn("Warning: too many client properties for window %#x", wid)
                    return
                client_properties.update(ncp)

    def update_size_constraints(self, minw: int, minh: int, maxw: int, maxh: int) -> None:
        # subclasses may update the window models
        pass

    def send_initial_data(self, ss) -> None:
        if isinstance(ss, WindowsConnection):
            windows_clients = self.window_sources(ss)
            self.send_initial_windows(ss, len(windows_clients) > 0)

    def is_shown(self, _window) -> bool:
        return True

    def reset_window_filters(self) -> None:
        # modify the existing list object, which is referenced by all the sources:
        self.window_filters[:] = []

    def models(self):
        return tuple(self._id_to_window.values())

    def get_window(self, wid: int):
        return self._id_to_window.get(wid)

    def find_window(self, selector: str):
        """Resolve an ID or title substring to exactly one managed model."""
        kind, sep, value = selector.partition(":")
        if not sep or kind not in ("wid", "xid", "name"):
            value = selector
            if selector.lower().startswith("0x"):
                kind = "xid"
            elif selector.isdecimal():
                kind = "wid"
            else:
                kind = "name"
        if not value:
            raise ValueError("window selector must not be empty")
        identifier = 0
        if kind != "name":
            base = 16 if kind == "xid" and value.lower().startswith("0x") else 10
            try:
                if base == 10 and not value.isdecimal():
                    raise ValueError()
                identifier = int(value, base)
                if identifier <= 0:
                    raise ValueError()
            except ValueError:
                raise ValueError(f"invalid {kind} selector: {value!r}") from None
        matches = []
        for wid, window in tuple(self._id_to_window.items()):
            if not window.is_managed():
                continue
            if kind == "wid":
                match = wid == identifier
            elif kind == "xid":
                match = "xid" in window.get_property_names() and window.get_property("xid") == identifier
            else:
                title = window.get_property("title") if "title" in window.get_property_names() else ""
                match = value in (title or "")
            if match:
                matches.append((wid, window))
        if not matches:
            raise ValueError(f"no managed window matches {selector!r}")
        if len(matches) > 1:
            candidates = ", ".join(f"wid:{wid} ({window.get_property('title')!r})" for wid, window in matches)
            raise ValueError(f"ambiguous window selector {selector!r}: {candidates}")
        return matches[0][1]

    def show_all_windows(self) -> None:
        for w in self._id_to_window.values():
            if show := getattr(w, "show", None):
                # noinspection calling-non-callable
                show()

    def update_windows_visibility(self) -> None:
        """
        Re-evaluate which windows each client should show,
        used when the clients' display areas change (`sharing=combine`).
        """
        sources = self.window_sources()
        sharinglog("update_windows_visibility() %i windows, %i clients",
                   len(self._id_to_window), len(sources))
        for ss in sources:
            for wid, window in tuple(self._id_to_window.items()):
                ss.update_window_visibility(wid, window)

    def clamp_windows_to_screen(self, screen_w: int, screen_h: int) -> None:
        """
        No-op by default. Variants whose window models carry a
        `client-geometry` property (currently only seamless via
        `SeamlessWindowServer`) override this to clamp existing windows
        to a new screen size. Desktop / monitor / shadow models don't
        have that property, so the base does nothing.
        """

    def get_windows_info(self, window_ids=()) -> dict[int, dict[str, Any]]:
        copy = self._id_to_window.copy()
        info: dict[str | int, Any] = {
            "count": len(copy),
            "total": self._counter,
        }
        for wid, window in copy.items():
            if window_ids and wid not in window_ids:
                continue
            info[wid] = self.get_window_info(window)
        return info

    def get_window_info(self, window) -> dict[str, Any]:
        from xpra.server.window.metadata import make_window_metadata
        info = {}
        for prop in window.get_property_names():
            if prop == "icons" or prop is None:
                continue
            metadata = make_window_metadata(window, prop, skip_defaults=False)
            info.update(metadata)
        for prop in window.get_internal_property_names():
            metadata = make_window_metadata(window, prop, skip_defaults=False)
            info.update(metadata)
        info.update({
            "override-redirect": window.is_OR(),
            "tray": window.is_tray(),
            "size": window.get_dimensions(),
            "geometry": WindowServer.get_window_geometry(window),
            "xshm": window.uses_xshm(),
        })
        if wid := self._window_to_id.get(window):
            if wprops := self.client_properties.get(wid):
                info["client-properties"] = wprops
        return info

    def _update_metadata(self, window, pspec) -> None:
        metalog("updating metadata on %s: %s", window, pspec)
        wid = self._window_to_id.get(window)
        if not wid:
            return  # window is already gone
        for ss in self.window_sources():
            ss.window_metadata(wid, window, pspec.name)

    def _remove_window(self, window) -> int:
        wid = self._window_to_id[window]
        self.do_remove_window(wid, window)
        return wid

    def _remove_wid(self, wid: int) -> None:
        window = self._id_to_window[wid]
        self.do_remove_window(wid, window)

    def do_remove_window(self, wid: int, window) -> int:
        log("remove_window: %#x - %s", wid, window)
        for ss in self.window_sources():
            ss.lost_window(wid, window)
        del self._window_to_id[window]
        del self._id_to_window[wid]
        for ss in self.window_sources():
            ss.remove_window(wid, window)
        self.client_properties.pop(wid, None)
        return wid

    def _add_new_window_common(self, window) -> int:
        wid = self.allocate_wid(window)
        if not wid:
            raise RuntimeError(f"failed to get window id for new window {window!r}")
        self.do_add_new_window_common(wid, window)
        return wid

    def allocate_wid(self, _window) -> int:
        wid = self._max_window_id
        self._max_window_id = max(self._max_window_id, wid + 1)
        return wid

    def do_add_new_window_common(self, wid: int, window) -> None:
        props = window.get_dynamic_property_names()
        metalog("add_new_window_common(%s) watching for dynamic properties: %s", window, props)
        for prop in props:
            window.managed_connect("notify::%s" % prop, self._update_metadata)
        self._window_to_id[window] = wid
        self._id_to_window[wid] = window
        self._counter += 1

    def _do_send_new_window_packet(self, ptype: str, window, geometry: Sequence[int]) -> None:
        wid = self._window_to_id[window]
        for ss in self.window_sources():
            wprops = self.client_properties.get(wid, {}).get(ss.uuid, {})
            x, y, w, h = geometry
            # adjust if the transient-for window is not mapped in the same place by the client we send to:
            if "transient-for" in window.get_property_names():
                if transient_for := window.get_property("transient-for"):
                    parent = self._id_to_window.get(transient_for)
                    parent_ws = ss.get_window_source(transient_for)
                    pos = self.get_window_position(parent)
                    geomlog("transient-for=%#x : %s, ws=%s, pos=%s", transient_for, parent, parent_ws, pos)
                    if pos and parent and parent_ws:
                        if mapped_at := parent_ws.mapped_at:
                            wx, wy = pos
                            cx, cy = mapped_at[:2]
                            if wx != cx or wy != cy:
                                dx, dy = cx - wx, cy - wy
                                if dx or dy:
                                    geomlog("adjusting new window position for client window offset: %s", (dx, dy))
                                    x += dx
                                    y += dy
            ss.new_window(ptype, wid, window, x, y, w, h, wprops)

    @packet_handler(WINDOW_ACK, main_thread=True)
    def _process_ack(self, proto, packet: Packet) -> None:
        wid = packet.get_wid()
        width = packet.get_u16(2)
        height = packet.get_u16(3)
        packet_sequence = packet.get_u64(4)
        decode_time = packet.get_i32(5)
        message = packet.get_str(6)
        # ie: the fragments missing from a frame sent as datagrams:
        extra = packet.get_dict(7) if len(packet) > 7 else {}
        self.do_process_window_ack(proto, wid, width, height, packet_sequence, decode_time, message, extra)

    def do_process_window_ack(self, proto, wid: int, width: int, height: int,
                              packet_sequence: int, decode_time: int, message: str, extra: dict | None = None) -> None:
        if ss := self.get_server_source(proto):
            ss.client_ack_damage(packet_sequence, wid, width, height, decode_time, message, extra)

    def refresh_window(self, window) -> None:
        ww, wh = window.get_dimensions()
        self.refresh_window_area(window, 0, 0, ww, wh)

    def refresh_window_area(self, window, x, y, width, height, options=None) -> None:
        wid = self._window_to_id[window]
        for ss in self.window_sources():
            ss.damage(wid, window, x, y, width, height, options)

    @packet_handler(WINDOW_REFRESH, main_thread=True)
    def _process_refresh(self, proto, packet: Packet) -> None:
        """ can be used for requesting a refresh, or tuning batch config, or both """
        wid = packet.get_wid()
        qual = packet.get_u8(3)
        if len(packet) >= 6:
            options = typedict(packet.get_dict(4))
            client_properties = packet.get_dict(5)
        else:
            options = typedict({})
            client_properties = {}
        if wid == 0:
            wid_windows = self._id_to_window
        elif wid in self._id_to_window:
            wid_windows = {wid: self.get_window(wid)}
        else:
            # may have been destroyed since the request was made
            log("invalid window specified for refresh: %#x", wid)
            return
        eventslog("process_buffer_refresh for windows: %s options=%s, client_properties=%s",
                  wid_windows, options, client_properties)
        batch_props = options.dictget("batch")
        if batch_props or client_properties:
            # change batch config and/or client properties
            self.update_batch_config(proto, wid_windows, typedict(batch_props), client_properties)
        # default to True for backwards compatibility:
        if options.get("refresh-now", True):
            refresh_opts = {"quality": qual,
                            "override_options": True}
            self._refresh_windows(proto, wid_windows, refresh_opts)

    def update_batch_config(self, proto, wid_windows, batch_props, client_properties) -> None:
        ss = self.get_server_source(proto)
        if ss is None:
            return
        for wid, window in wid_windows.items():
            if window is None or not window.is_managed():
                continue
            self._set_client_properties(proto, wid, window, client_properties)
            ss.update_batch(wid, window, batch_props)

    def _refresh_windows(self, proto, wid_windows, opts=None) -> None:
        if ss := self.get_server_source(proto):
            self.do_refresh_windows(ss, wid_windows, opts)

    def do_refresh_windows(self, ss, wid_windows, opts=None) -> None:
        for wid, window in wid_windows.items():
            if window is None or not window.is_managed():
                continue
            if not self.is_shown(window):
                log("window is no longer shown, ignoring buffer refresh which would fail")
                continue
            ss.refresh(wid, window, opts)

    def _idle_refresh_all_windows(self, proto) -> None:
        self.idle_add(self._refresh_windows, proto, self._id_to_window, {})

    def refresh_all_windows(self) -> None:
        for ss in self.window_sources():
            self.do_refresh_windows(ss, self._id_to_window)

    def get_window_position(self, _window) -> tuple[int, int] | None:
        # where the window is actually mapped on the server screen:
        return None

    @staticmethod
    def get_window_geometry(window) -> tuple[int, int, int, int]:
        # where the window is on the server's virtual display:
        geometry = window.get_property("geometry")
        if geometry and len(geometry) == 4:
            return tuple(geometry)
        return 0, 0, 0, 0

    def _window_mapped_at(self, proto, wid: int, window, coords=None) -> None:
        # record where a window is mapped by a client
        # (in order to support multiple clients and different offsets)
        ss = self.get_server_source(proto)
        if not ss:
            return
        if coords:
            ss.map_window(wid, window, coords)
        else:
            ss.unmap_window(wid, window)

    @packet_handler(WINDOW_CLOSE, main_thread=True)
    def _process_close(self, proto, packet: Packet) -> None:
        log.warn("Warning: unimplemented packet handler for %r", packet.get_type())

    @packet_handler(WINDOW_MAP, main_thread=True)
    def _process_map(self, proto, packet: Packet) -> None:
        log.warn("Warning: unimplemented packet handler for %r", packet.get_type())

    @packet_handler(WINDOW_UNMAP, main_thread=True)
    def _process_unmap(self, proto, packet: Packet) -> None:
        log.warn("Warning: unimplemented packet handler for %r", packet.get_type())

    @packet_handler(WINDOW_CONFIGURE, main_thread=True)
    def _process_configure(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        wid = packet.get_wid()
        config = typedict(packet.get_dict(2))
        geometry = config.inttupleget("geometry")
        if geometry:
            monitor = typedict(config.dictget("monitor"))
            config["geometry"] = check_geometry(self.resolve_monitor_geometry(proto, geometry, monitor), self.MIN_WINDOW_SIZE)
        self.do_process_window_configure(proto, wid, config)

    def resolve_monitor_geometry(self, proto, geometry: Sequence[int], monitor: typedict) -> tuple[int, ...]:
        """Allow coordinate-aware backends to prefer a monitor-relative position."""
        return tuple(geometry)

    def do_process_window_configure(self, proto, wid, config: typedict) -> None:
        log.warn("Warning: no implementation for window-configure handler in %s", type(self))

    @packet_handler(WINDOW_STACKING, main_thread=True)
    def _process_stacking(self, proto, packet: Packet) -> None:
        # ignore duplicates and the windows that do not exist,
        # as this list is stored and forwarded to other clients:
        stacking = tuple(wid for wid in dict.fromkeys(packet.get_ints(1)) if self.get_window(wid))
        focuslog("process_window_stacking: %s", stacking)
        source = self.get_server_source(proto, WindowsConnection)
        if source:
            # used to find the windows that this client does not need to be sent:
            source.set_window_stacking(stacking)
        if self.is_readonly(proto):
            return
        self.update_window_stacking(stacking)
        for ss in self.window_sources(exclude=source):
            if ss.window_sync_stacking:
                ss.send_window_stacking(stacking)

    def update_window_stacking(self, wids: Sequence[int]) -> None:
        """Variants may use a client's bottom-to-top window stacking order."""

    @packet_handler(WINDOW_ACTION, main_thread=True)
    def _process_action(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        wid = packet.get_wid()
        action = packet.get_str(2)
        window = self.get_window(wid)
        if not window:
            log.warn("Warning: invalid window %#x", wid)
            return
        log.info("received window action %r on window %#x from %s", action, wid, proto)
        window.emit("action", action)

    def send_initial_windows(self, ss, sharing=False) -> None:
        # We send the new-window packets sorted by id because this sorts them
        # from oldest to newest -- and preserving window creation order means
        # that the earliest override-redirect windows will be on the bottom,
        # which is usually how things work.  (I don't know that anyone cares
        # about this kind of correctness at all, but hey, doesn't hurt.)
        log("send_initial_windows(%s, %s) will send: %s", ss, sharing, self._id_to_window)
        for wid in sorted(self._id_to_window.keys()):
            window = self._id_to_window[wid]
            if not window.is_managed():
                # we keep references to windows that aren't meant to be displayed..
                continue
            x, y, w, h = window.get_property("geometry")
            # most of the code here is duplicated from the send functions,
            # so we can send just to the new client and request damage
            # just for the new client too:
            if window.is_tray():
                # code more or less duplicated from _send_new_tray_window_packet:
                if ss.system_tray:
                    # trays are just `window-create` packets carrying `tray=True` in their metadata:
                    wprops = self.client_properties.get(wid, {}).get(ss.uuid, {})
                    ss.new_window(WINDOW_CREATE, wid, window, x, y, w, h, wprops)
                    ss.damage(wid, window, 0, 0, w, h)
                elif not sharing:
                    # park it outside the visible area
                    window.move_resize(-200, -200, w, h)
            else:
                # code more or less duplicated from _send_new_window_packet:
                if w == h == 0:
                    # The Wayland backend registers a 0x0 model before its first
                    # valid commit. Its update_size() path sends the create packet
                    # when that model becomes ready.
                    log("not sending initial window %#x with zero dimensions", wid)
                    continue
                if not sharing and not window.is_OR():
                    window.hide()
                wprops = self.client_properties.get(wid, {}).get(ss.uuid, {})
                packet_type = WINDOW_CREATE
                ss.new_window(packet_type, wid, window, x, y, w, h, wprops)
                ss.damage(wid, window, 0, 0, w, h)

    ######################################################################
    # focus:
    def reset_focus(self, *args) -> None:
        log("reset_focus%s", args)
        self._focus(None, 0, [])

    @packet_handler(WINDOW_FOCUS, main_thread=True)
    def _process_focus(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        ss = self.get_server_source(proto)
        if not ss:
            return
        wid = packet.get_wid()
        focuslog("process_window_focus: wid=%#x", wid)
        modifiers = None
        if len(packet) >= 3:
            modifiers = packet.get_strs(2)
        self._focus(ss, wid, modifiers)
        # if the client focused one of our windows, count this as a user event:
        if wid > 0:
            ss.user_event("focus")
            self.sync_focus(ss, wid)

    def sync_focus(self, ss, wid: int) -> None:
        """ raise the window on the other clients that asked for focus synchronization """
        window = self._id_to_window.get(wid)
        if not window:
            return
        for s in self.window_sources(exclude=ss):
            if s.window_sync_focus:
                focuslog("sync_focus: raising window %#x on %s", wid, s)
                s.raise_window(wid, window)

    def _focus(self, _server_source, wid: int, modifiers) -> None:
        focuslog("_focus(%#x, %s)", wid, modifiers)

    def get_focus(self) -> int:
        # can be overridden by subclasses that do manage focus
        # (ie: not shadow servers which only have a single window)
        # default: no focus
        return -1

    #########################################
    # Control Commands
    #########################################

    def control_command_focus(self, wid: int) -> str:
        if self.server.readonly:
            return "focus request denied by readonly mode"
        if not isinstance(wid, int):
            raise ValueError(f"argument should have been an int, but found {type(wid)}")
        self._focus(None, wid, None)
        return f"gave focus to window {wid:#x}"

    def control_command_border(self, border: str) -> str:
        self.border = border
        log.info(f"changed default window border: {border!r}")
        self.server.setting_changed("border", border)
        return f"default window border set to {border!r}"

    def control_command_show_all_windows(self) -> str:
        self.show_all_windows()
        return "%i windows shown" % len(self._id_to_window)

    def control_command_map(self, wid: int) -> str:
        if self.server.readonly:
            return "map request denied by readonly mode"
        if not isinstance(wid, int):
            raise ValueError(f"argument should have been an int, but found {type(wid)}")
        window = self.get_window(wid)
        if not window:
            control_error(f"window {wid:#x} not found")
        if window.is_tray():
            return f"cannot map tray window {wid:#x}"
        if window.is_OR():
            return f"cannot map override redirect window {wid:#x}"
        window.show()
        # window.set_owner(dm)
        # iconic = window.get_property("iconic")
        # if iconic:
        #    window.set_property("iconic", False)
        # w, h = window.get_geometry()[2:4]
        # self.refresh_window_area(window, 0, 0, w, h)
        self.repaint_root_overlay()
        return "mapped window %s" % wid

    def control_command_unmap(self, wid: int) -> str:
        if self.server.readonly:
            return "unmap request denied by readonly mode"
        if not isinstance(wid, int):
            raise ValueError(f"argument should have been an int, but found {type(wid)}")
        window = self.get_window(wid)
        if not window:
            control_error(f"window {wid:#x} not found")
        if window.is_tray():
            return f"cannot unmap tray window {wid:#x}"
        if window.is_OR():
            return f"cannot unmap override redirect window {wid:#x}"
        window.hide()
        self.repaint_root_overlay()
        return f"unmapped window {wid:#x}"

    def control_command_suspend(self) -> str:
        wss = self.window_sources()
        for csource in wss:
            csource.suspend(True, self._id_to_window)
        return f"suspended {len(wss)} clients"

    def repaint_root_overlay(self) -> None:
        if root_overlay := self.get_subsystem("root-overlay"):
            root_overlay.repaint()

    def control_command_resume(self) -> str:
        wss = self.window_sources()
        for csource in wss:
            csource.resume(True, self._id_to_window)
        return f"resumed {len(wss)} clients"

    def control_command_ungrab(self) -> str:
        wss = self.window_sources()
        for csource in wss:
            csource.window_ungrab(-1)
        return f"ungrabbed {len(wss)} clients"

    def control_command_workspace(self, wid: int, workspace: int) -> str:
        window = self.get_window(wid)
        if not window:
            control_error(f"window {wid:#x} does not exist")
        if "workspace" not in window.get_property_names():
            control_error(f"cannot set workspace on window {window}")
        if workspace < 0:
            control_error(f"invalid workspace value: {workspace}")
        window.set_property("workspace", workspace)
        return f"window {wid:#x} moved to workspace {workspace}"

    def control_command_close(self, wid: int) -> str:
        window = self.get_window(wid)
        if not window:
            control_error(f"window {wid:#x} does not exist")
        window.request_close()
        return f"requested window {window} closed"

    def control_command_delete(self, wid: int) -> str:
        window = self.get_window(wid)
        if not window:
            control_error(f"window {wid:#x} does not exist")
        window.send_delete()
        return f"requested window {window} deleted"

    def control_command_move(self, wid: int, x: int, y: int) -> str:
        window = self.get_window(wid)
        if not window:
            control_error(f"window {wid:#x} does not exist")
        ww, wh = window.get_dimensions()
        count = 0
        for source in self.window_sources():
            source.move_resize_window(wid, window, x, y, ww, wh)
            count += 1
        return f"window {wid:#x} moved to {x},{y} for {count} clients"

    def control_command_resize(self, wid: int, w: int, h: int) -> str:
        window = self.get_window(wid)
        if not window:
            control_error(f"window {wid:#x} does not exist")
        count = 0
        for source in self.window_sources():
            source.resize_window(wid, window, w, h)
            count += 1
        return f"window {wid:#x} resized to {w}x{h} for {count} clients"

    def control_command_moveresize(self, wid: int, x: int, y: int, w: int, h: int) -> str:
        window = self.get_window(wid)
        if not window:
            control_error(f"window {wid:#x} does not exist")
        count = 0
        window_sources = self.window_sources()
        for source in window_sources:
            source.move_resize_window(wid, window, x, y, w, h)
            count += 1
        return f"window {wid:#x} moved to {x},{y} and resized to {w}x{h} for {count} clients"

    def _ws_from_args(self, *args):
        # converts the args to valid window ids,
        # then returns all the window sources for those wids
        from xpra.net.control.common import ControlError, control_get_sources
        if len(args) == 0 or len(args) == 1 and args[0] == "*":
            # default to all if unspecified:
            wids = tuple(self._id_to_window.keys())
        else:
            wids = []
            for x in args:
                try:
                    wid = int(x)
                except ValueError:
                    raise ControlError(f"invalid window id: {x!r}") from None
                if wid in self._id_to_window:
                    wids.append(wid)
                else:
                    log(f"window id {wid:#x} does not exist")
        wss = []
        for csource in tuple(control_get_sources(self.server)):
            for wid in wids:
                ws = csource.window_sources.get(wid)
                window = self.get_window(wid)
                if window and ws:
                    wss.append(ws)
        return wss

    def _set_encoding_property(self, name: str, value, *wids) -> str:
        for ws in self._ws_from_args(*wids):
            fn = getattr(ws, "set_" + name.replace("-", "_"))  # ie: "set_quality"
            fn(value)
        # now also update the defaults:
        window_sources = self.window_sources()
        for csource in window_sources:
            csource.default_encoding_options[name] = value
        return f"{name} set to {value}"

    def control_command_quality(self, quality: int, *wids) -> str:
        return self._set_encoding_property("quality", quality, *wids)

    def control_command_min_quality(self, min_quality: int, *wids) -> str:
        return self._set_encoding_property("min-quality", min_quality, *wids)

    def control_command_max_quality(self, max_quality: int, *wids) -> str:
        return self._set_encoding_property("max-quality", max_quality, *wids)

    def control_command_speed(self, speed: int, *wids) -> str:
        return self._set_encoding_property("speed", speed, *wids)

    def control_command_min_speed(self, min_speed: int, *wids) -> str:
        return self._set_encoding_property("min-speed", min_speed, *wids)

    def control_command_max_speed(self, max_speed: int, *wids) -> str:
        return self._set_encoding_property("max-speed", max_speed, *wids)

    def control_command_auto_refresh(self, auto_refresh, *wids) -> str:
        delay = int(float(auto_refresh) * 1000.0)  # ie: 0.5 -> 500 (milliseconds)
        for ws in self._ws_from_args(*wids):
            ws.set_auto_refresh_delay(delay)
        return f"auto-refresh delay set to {delay}ms for windows {wids}"

    def control_command_refresh(self, *wids) -> str:
        for ws in self._ws_from_args(*wids):
            ws.full_quality_refresh({})
        return f"refreshed windows {wids}"

    def control_command_scaling_control(self, scaling_control, *wids) -> str:
        for ws in tuple(self._ws_from_args(*wids)):
            ws.set_scaling_control(scaling_control)
            ws.refresh()
        return f"scaling-control set to {scaling_control} on windows {wids}"

    def control_command_scaling(self, scaling, *wids) -> str:
        for ws in tuple(self._ws_from_args(*wids)):
            ws.set_scaling(scaling)
            ws.refresh()
        return f"scaling set to {scaling} on windows {wids}"

    def control_command_encoding(self, encoding: str, *args) -> str:
        if encoding in ("add", "remove"):
            cmd = encoding
            if not args:
                control_error(f"the encoding to {cmd} must be specified")
            encoding = args[0]
            wids = args[1:]
            for ws in tuple(self._ws_from_args(*wids)):
                encodings = list(ws.encodings)
                core_encodings = list(ws.core_encodings)
                for enc_list in (encodings, core_encodings):
                    if cmd == "add" and encoding not in enc_list:
                        log(f"adding {encoding} to {enc_list} for {ws}")
                        enc_list.append(encoding)
                    elif cmd == "remove" and encoding in enc_list:
                        log(f"removing {encoding} to {enc_list} for {ws}")
                        enc_list.remove(encoding)
                    else:
                        continue
                ws.encodings = tuple(encodings)
                ws.core_encodings = tuple(core_encodings)
                ws.do_set_client_properties(typedict())
                ws.refresh()
            return ["removed", "added"][cmd == "add"] + " " + encoding

        strict = None  # means no change
        if encoding in ("strict", "nostrict"):
            strict = encoding == "strict"
            encoding = args[0]
            wids = args[1:]
        elif len(args) > 0 and args[0] in ("strict", "nostrict"):
            # remove "strict" marker
            strict = args[0] == "strict"
            wids = args[1:]
        else:
            wids = args
        for ws in tuple(self._ws_from_args(*wids)):
            ws.set_new_encoding(encoding, strict)
            ws.refresh()
        return f"set encoding to {encoding}%s for windows {wids}" % ["", " (strict)"][int(strict or 0)]

    def control_command_request_update(self, encoding: str, geom, *args) -> str:
        wids = args
        now = monotonic()
        options = {
            "auto_refresh": True,
            "av-delay": 0,
        }
        log("request-update using %r, geometry=%s, windows(%s)=%s", encoding, geom, wids, self._ws_from_args(*wids))
        for ws in tuple(self._ws_from_args(*wids)):
            if geom == "all":
                x = y = 0
                w, h = ws.window_dimensions
            else:
                x, y, w, h = (int(x) for x in geom.split(","))
            ws.process_damage_region(now, x, y, w, h, encoding, options)
        return "damage requested"

    def _control_video_subregions_from_wid(self, wid: int) -> list:
        if wid not in self._id_to_window:
            from xpra.net.control.common import ControlError
            raise ControlError(f"invalid window {wid:#x}")
        video_subregions = []
        for ws in self._ws_from_args(wid):
            vs = getattr(ws, "video_subregion", None)
            if not vs:
                log.warn(f"Warning: cannot set video region enabled flag on window {wid:#x}")
                log.warn(f" no video subregion attribute found in {type(ws)}")
                continue
            video_subregions.append(vs)
        # log("_control_video_subregions_from_wid(%s)=%s", wid, video_subregions)
        return video_subregions

    def control_command_video_region_enabled(self, wid: int, enabled: bool) -> str:
        for vs in self._control_video_subregions_from_wid(wid):
            vs.set_enabled(enabled)
        return "video region %s for window %i" % (["disabled", "enabled"][int(enabled)], wid)

    def control_command_video_region_detection(self, wid: int, detection) -> str:
        for vs in self._control_video_subregions_from_wid(wid):
            vs.set_detection(detection)
        return "video region detection %s for window %i" % (["disabled", "enabled"][int(detection)], wid)

    def control_command_video_region(self, wid: int, x: int, y: int, w: int, h: int) -> str:
        for vs in self._control_video_subregions_from_wid(wid):
            vs.set_region(x, y, w, h)
        return "video region set to %s for window %i" % ((x, y, w, h), wid)

    def control_command_video_region_exclusion_zones(self, wid: int, zones) -> str:
        for vs in self._control_video_subregions_from_wid(wid):
            vs.set_exclusion_zones(zones)
        return f"video exclusion zones set to {zones} for window {wid:#x}"

    def control_command_reset_video_region(self, wid: int) -> str:
        for vs in self._control_video_subregions_from_wid(wid):
            vs.reset()
        return f"reset video region heuristics for window {wid:#x}"

    def control_command_lock_batch_delay(self, wid: int, delay: int) -> str:
        for ws in self._ws_from_args(wid):
            ws.lock_batch_delay(delay)
        return f"batch delay locked to {delay}"

    def control_command_unlock_batch_delay(self, wid: int) -> str:
        for ws in self._ws_from_args(wid):
            ws.unlock_batch_delay()
        return "batch delay unlocked"

    def control_command_remove_window_filters(self) -> str:
        # modify the existing list object,
        # which is referenced by all the sources
        count = len(self.window_filters)
        self.window_filters[:] = []
        return f"removed {count} window-filters"

    def control_command_add_window_filter(self, object_name: str, property_name: str, operator: str, value,
                                          client_uuids="") -> str:
        from xpra.server.window import filters  # pylint: disable=import-outside-toplevel
        window_filter = filters.get_window_filter(object_name, property_name, operator, value)
        # log("%s%s=%s", filters.get_window_filter, (object_name, property_name, operator, value), window_filter)
        if client_uuids == "*":
            # applies to all sources:
            self.window_filters.append(("*", window_filter))
        else:
            for client_uuid in client_uuids.split(","):
                self.window_filters.append((client_uuid, window_filter))
        return f"added window-filter: {window_filter} for client uuids={client_uuids}"

    def control_command_image_filter(self, wid: str, action: str) -> str:
        if action == "status":
            enabled = all(ws.image_filter.enabled for ws in self._ws_from_args(wid))
        else:
            from xpra.util.parsing import TRUE_OPTIONS
            enabled = action.lower() in TRUE_OPTIONS
            for ws in self._ws_from_args(wid):
                ws.image_filter.enabled = enabled
                ws.refresh()
        return "image filter %s" % ("enabled" if enabled else "disabled")

    def control_command_client_property(self, wid: int, uuid, prop: str, value, conv="") -> str:
        wid = int(wid)
        CONVERSIONS = {
            "int": int,
            "float": float,
            "": str,
        }
        conv_fn = CONVERSIONS.get(conv)
        if not conv_fn:
            control_error(f"invalid property type {conv!r}, must be one of: " + csv(x for x in CONVERSIONS if x))
        typeinfo = "%s " % (conv or "string")
        value = conv_fn(value)
        self.client_properties.setdefault(wid, {}).setdefault(uuid, {})[prop] = value
        return f"property {prop!r} set to {typeinfo} value {value!r} for window {wid:#x}, client {uuid}"
