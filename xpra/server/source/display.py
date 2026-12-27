# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Any
from collections.abc import Iterable, Sequence

from xpra.util.env import first_time, envint
from xpra.util.str_fn import bytestostr, single_line, truncate
from xpra.util.objects import typedict
from xpra.util.rectangle import rectangle
from xpra.util.screen import get_screen_info, MonitorLayout
from xpra.net.common import BACKWARDS_COMPATIBLE
from xpra.net.packet_type import DISPLAY_RESIZED, DISPLAY_SHOW_DESKTOP
from xpra.util.parsing import validated_monitor_data
from xpra.server.source.stub import StubClientConnection, is_recording_allowed
from xpra.log import Logger

log = Logger("display")
sharinglog = Logger("sharing")

MIN_DPI: int = envint("XPRA_MIN_DPI", 10)
MAX_DPI: int = envint("XPRA_MAX_DPI", 500)
MAX_DESKTOP_NAMES = 64
MAX_DESKTOP_NAME = 64
MAX_REFRESH_RATE = 1000


def get_desktop_size(c: typedict, key: str) -> tuple[int, int]:
    """ the client's desktop size, or `(0, 0)` if it is missing or invalid """
    w, h = c.intpair(key)
    if (w, h) == (0, 0):
        return 0, 0
    if w <= 0 or h <= 0 or w >= 32768 or h >= 32768:
        log.warn("ignoring invalid desktop dimensions: %sx%s", w, h)
        return 0, 0
    return w, h


class DisplayConnection(StubClientConnection):
    """
    Store information and manage events related to the client's display
    """
    PREFIX = "display"

    @classmethod
    def is_needed(cls, caps: typedict) -> bool:
        if isinstance(caps.get(DisplayConnection.PREFIX), (str, dict)):
            return True
        # legacy clients flattened display attributes at the top level:
        return BACKWARDS_COMPATIBLE and any(k in caps for k in ("desktop_size", "screen_sizes", "monitors", "vrefresh", "refresh-rate"))

    def cleanup(self) -> None:
        self.init_state()

    def init_state(self) -> None:
        self.vrefresh: int = -1
        self.icc: dict = {}
        self.display_icc: dict = {}
        self.desktop_size: tuple[int, int] = (0, 0)
        self.desktop_mode_size: tuple[int, int] = (0, 0)
        self.desktop_size_unscaled: tuple[int, int] = (0, 0)
        self.desktop_size_server: tuple[int, int] = (0, 0)
        self.desktop_fullscreen: bool = False
        self.screen_sizes: list = []
        self.monitors: dict[int, Any] = {}
        self.monitor_layout = MonitorLayout()
        # does this client attach a `monitor` descriptor to its window and pointer packets?
        # (required for `sharing=combine`, assumed when we don't support older clients)
        self.monitor_relative = not BACKWARDS_COMPATIBLE
        # the area of the server's virtual display that belongs to this client,
        # only used by `sharing=combine` - `None` means the whole display:
        self.display_area: rectangle | None = None
        self.desktops: int = 1
        self.desktop_names: Sequence[str] = ()
        self.show_desktop_allowed: bool = False
        self.opengl_props: dict[str, Any] = {}
        self.display_record = False
        self.resize_events = True

    def get_info(self) -> dict[str, Any]:
        info = {
            "vertical-refresh": self.vrefresh,
            "desktop_size": self.desktop_size if self.desktop_size != (0, 0) else "",
            "desktops": self.desktops,
            "desktop_names": self.desktop_names,
            "opengl": self.opengl_props,
            "monitors": self.monitors,
            "monitor-relative": self.monitor_relative,
            "screens": len(self.screen_sizes),
            "screen": get_screen_info(self.screen_sizes),
        }
        if area := self.display_area:
            info["area"] = (area.x, area.y, area.width, area.height)
        if self.desktop_mode_size != (0, 0):
            info["desktop_mode_size"] = self.desktop_mode_size
        if self.desktop_size_unscaled != (0, 0):
            info["desktop_size"] = {"unscaled": self.desktop_size_unscaled}
        return info

    def requires_sharing(self) -> bool:
        return not self.display_record

    def parse_client_caps(self, c: typedict) -> None:
        if isinstance(c.get("display"), str):
            # we can't use a string for anything
            if not BACKWARDS_COMPATIBLE:
                log.info("legacy `display` caps not supported")
                return
        else:
            display_caps = c.dictget("display")
            if not BACKWARDS_COMPATIBLE and not display_caps:
                raise ValueError("missing display capabilities")
            self.resize_events = typedict(display_caps).boolget("resize-events", True)
            c = typedict(display_caps or c)
        default_vrefresh = c.intget("vrefresh", -1) if BACKWARDS_COMPATIBLE else -1
        vrefresh = c.intget("refresh-rate", default_vrefresh)
        self.vrefresh = vrefresh if 0 < vrefresh <= MAX_REFRESH_RATE else -1
        self.desktop_size = get_desktop_size(c, "desktop_size")
        self.desktop_mode_size = get_desktop_size(c, "desktop_mode_size")
        self.desktop_size_unscaled = get_desktop_size(c, "desktop_size.unscaled")
        self.desktop_fullscreen = c.boolget("desktop-fullscreen")
        self.set_screen_sizes(c.tupleget("screen_sizes"))
        self.set_monitors(c.dictget("monitors"))
        self.monitor_relative = c.boolget("monitor-relative", not BACKWARDS_COMPATIBLE)
        desktop_names = tuple(str(x) for x in c.tupleget("desktop.names"))
        self.set_desktops(c.intget("desktops", 1), desktop_names)
        self.show_desktop_allowed = c.boolget("show-desktop")
        self.icc = c.dictget("icc")
        self.display_icc = c.dictget("display-icc")
        self.opengl_props = c.dictget("opengl")
        self.display_record = c.boolget("record", False) and is_recording_allowed(self, "display")

    def set_monitors(self, monitors: dict[int, dict]) -> None:
        self.monitors = validated_monitor_data(monitors)
        self.monitor_layout = MonitorLayout(self.monitors)
        log("set_monitors(%s) monitors=%s", monitors, self.monitors)

    def set_display_area(self, area: rectangle | None) -> None:
        """ which part of the server's virtual display this client occupies (`sharing=combine`) """
        sharinglog("set_display_area(%s) was %s", area, self.display_area)
        self.display_area = area

    def get_display_origin(self) -> tuple[int, int]:
        """ where this client's display area starts on the server's virtual display """
        if area := self.display_area:
            return area.x, area.y
        return 0, 0

    def get_display_area_size(self) -> tuple[int, ...]:
        """ the size of the display as this client sees it,
            empty unless this client has been given an area of its own """
        if area := self.display_area:
            return area.width, area.height
        return ()

    def get_monitor_position(self, index: int, position: Sequence[int], normalized: bool = True) -> tuple[int, int] | None:
        if len(position) != 2:
            return None
        pos = self.monitor_layout.position(index, int(position[0]), int(position[1]), normalized)
        if pos is None:
            return None
        # the client's monitor layout is placed at the origin of its display area:
        ox, oy = self.get_display_origin()
        return pos[0] + ox, pos[1] + oy

    def set_screen_sizes(self, screen_sizes: Iterable) -> None:
        log("set_screen_sizes(%s)", screen_sizes)
        self.screen_sizes = list(screen_sizes)

        # validate dpi / screen size in mm
        # (ticket 2480: GTK3 on macos can return bogus values)

        def dpi(size_pixels, size_mm) -> int:
            if size_mm == 0:
                return 0
            return round(size_pixels * 25.4 / size_mm)

        for i, screen in enumerate(list(screen_sizes)):
            if len(screen) < 10:
                continue
            sw, sh, wmm, hmm, monitors = screen[1:6]
            xdpi = dpi(sw, wmm)
            ydpi = dpi(sh, hmm)
            if xdpi < MIN_DPI or xdpi > MAX_DPI or ydpi < MIN_DPI or ydpi > MAX_DPI:
                warn = first_time(f"invalid-screen-size-{wmm}x{hmm}")
                if warn:
                    log.warn("Warning: ignoring invalid screen size %ix%i mm", wmm, hmm)
                if monitors:
                    # [plug_name, xs(geom.x), ys(geom.y), xs(geom.width), ys(geom.height), wmm, hmm]
                    wmm = round(sum(monitor[5] for monitor in monitors))
                    hmm = round(sum(monitor[6] for monitor in monitors))
                    xdpi = dpi(sw, wmm)
                    ydpi = dpi(sh, hmm)
                if xdpi < MIN_DPI or xdpi > MAX_DPI or ydpi < MIN_DPI or ydpi > MAX_DPI:
                    # still invalid, generate one from DPI=96
                    wmm = round(sw * 25.4 / 96)
                    hmm = round(sh * 25.4 / 96)
                if warn:
                    log.warn(" using %ix%i mm", wmm, hmm)
                screen = list(screen)
                # make sure values are integers:
                screen[1] = round(sw)
                screen[2] = round(sh)
                screen[3] = wmm
                screen[4] = hmm
                self.screen_sizes[i] = tuple(screen)
        log("client validated screen sizes: %s", self.screen_sizes)

    def set_desktops(self, desktops: int, desktop_names) -> None:
        self.desktops = max(1, min(MAX_DESKTOP_NAMES, desktops))
        # these end up in the `_NET_DESKTOP_NAMES` of the session:
        names = tuple(desktop_names or ())[:MAX_DESKTOP_NAMES]
        self.desktop_names = tuple(truncate(single_line(str(d)), MAX_DESKTOP_NAME) for d in names)

    def updated_desktop_size(self, root_w: int, root_h: int, max_w: int, max_h: int) -> bool:
        log("updated_desktop_size%s desktop_size=%s", (root_w, root_h, max_w, max_h), self.desktop_size)
        if not self.hello_sent or not self.resize_events:
            return False
        if area_size := self.get_display_area_size():
            # this client only sees its own area of the virtual display:
            sharinglog("updated_desktop_size: %s only sees its %s area", self, area_size)
            root_w, root_h = area_size
            max_w, max_h = area_size
        if self.desktop_size_server != (root_w, root_h):
            self.desktop_size_server = root_w, root_h
            self.send(DISPLAY_RESIZED, root_w, root_h, max_w, max_h)
            return True
        return False

    def show_desktop(self, show) -> None:
        if self.show_desktop_allowed and self.hello_sent:
            self.send_async(DISPLAY_SHOW_DESKTOP, show)

    def get_monitor_definitions(self) -> dict[int, Any] | None:
        if self.monitors or not BACKWARDS_COMPATIBLE:
            return self.monitors or {}
        # no? try to extract it from the legacy "screen_sizes" data:
        # (ie: pre v4.4 clients)
        log(f"screen sizes for {self}: {self.screen_sizes}")
        if not self.screen_sizes or len(self.screen_sizes[0]) <= 6:
            return None
        monitors = self.screen_sizes[0][5]
        mdef = {}
        for i, m in enumerate(monitors):
            monitor = {
                "name": bytestostr(m[0]),
                # "primary"?
                # "automatic" : True?
                "geometry": (round(m[1]), round(m[2]), round(m[3]), round(m[4])),
                "width-mm": round(m[5]),
                "height-mm": round(m[6]),
            }
            if len(m) >= 11:
                # the workarea is optional: (work_x, work_y, work_width, work_height)
                monitor["workarea"] = tuple(round(v) for v in m[7:11])
            mdef[int(i)] = monitor
        return mdef

    def get_normalized_monitor_definitions(self) -> dict[int, Any] | None:
        monitors = self.get_monitor_definitions()
        if not monitors:
            return monitors
        layout = self.monitor_layout if self.monitors else MonitorLayout(monitors)
        return layout.normalized_monitors(monitors)

    def get_client_workarea(self):
        """ the usable area of the client's display (excluding panels / taskbars), as a single rectangle.
            modern clients: the bounding box of the per-monitor workareas (the `monitors` dict);
            legacy clients: the screen-wide workarea from `screen_sizes`. """
        from xpra.util.rectangle import rectangle
        rects = self.get_client_workareas()
        if rects:
            x = min(r[0] for r in rects)
            y = min(r[1] for r in rects)
            w = max(r[0] + r[2] for r in rects) - x
            h = max(r[1] + r[3] for r in rects) - y
            return rectangle(x, y, w, h)
        # legacy "screen_sizes" data (pre-monitors clients): one screen-wide workarea
        for display in self.screen_sizes:
            if isinstance(display, (list, tuple)) and len(display) >= 10 and display[8] > 0 and display[9] > 0:
                return rectangle(*display[6:10])
        return None

    def get_client_workareas(self) -> list[tuple[int, int, int, int]]:
        """ the usable area of each of the client's monitors, in the normalized coordinate space
            used for the monitor geometries - this is what `_GTK_WORKAREAS_D#` expects.
            Empty if the client did not provide any. """
        rects = []
        for mdef in (self.get_normalized_monitor_definitions() or {}).values():
            wa = mdef.get("workarea")
            if wa and len(wa) == 4 and wa[2] > 0 and wa[3] > 0:
                rects.append(tuple(wa))
        return rects
