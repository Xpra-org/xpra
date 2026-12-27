# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
from contextlib import contextmanager
from typing import Any
from collections.abc import Sequence

from xpra.net.constants import ConnectionMessage
from xpra.net.icc import validate_icc_data
from xpra.os_util import POSIX, OSX
from xpra.util.rectangle import rectangle

from xpra.server.common import is_readonly_source
from xpra.server.source.display import DisplayConnection, get_desktop_size
from xpra.util.objects import typedict
from xpra.net.common import Packet, packet_handler
from xpra.util.parsing import get_refresh_rate_for_value, parse_sharing_layout, DEFAULT_REFRESH_RATE
from xpra.server.subsystem.stub import StubSubsystem
from xpra.net.packet_type import DISPLAY_CONFIGURE, DISPLAY_REQUEST_ICON, DISPLAY_REQUEST_SCREENSHOT
from xpra.log import Logger

log = Logger("screen")
sharinglog = Logger("sharing")

MAX_DPI = 10000


def get_display_type() -> str:
    if POSIX and not OSX:
        from xpra.util.system import is_Wayland
        if is_Wayland():
            return "Wayland"
        return "X11"
    return "Main"


def is_display_connection(ss) -> bool:
    try:
        from xpra.server.source.display import DisplayConnection
    except ImportError:
        return False
    return isinstance(ss, DisplayConnection)


def get_desktop_size_capability(server_source, root_w: int, root_h: int) -> tuple[int, int]:
    if not server_source or not is_display_connection(server_source):
        return root_w, root_h
    client_size = server_source.desktop_size
    log("client resolution is %s, current server resolution is %sx%s", client_size, root_w, root_h)
    if client_size == (0, 0):
        # client did not specify size, just return what we have
        return root_w, root_h
    client_w, client_h = client_size
    w = min(client_w, root_w)
    h = min(client_h, root_h)
    return w, h


def get_client_dpi(dpi_caps: typedict, key: str, default: int = 0) -> int:
    """ the client's DPI value, or the default if it is missing or invalid """
    dpi = dpi_caps.intget(key, default)
    if 0 <= dpi <= MAX_DPI:
        return dpi
    log.warn("ignoring invalid DPI value")
    return default


def set_window_refresh_rate(ss, rrate: int):
    if hasattr(ss, "default_batch_config"):
        ss.default_batch_config.match_vrefresh(rrate)
    if hasattr(ss, "global_batch_config"):
        ss.global_batch_config.match_vrefresh(rrate)
    if hasattr(ss, "all_window_sources"):
        for window_source in ss.all_window_sources():
            if bc := window_source.batch_config:
                bc.match_vrefresh(rrate)


class DisplayManager(StubSubsystem):
    """
    Mixin for servers that handle displays.
    """
    __slots__ = (
        "antialias", "bit_depth", "default_dpi", "display", "display_options", "dpi",
        "original_desktop_display", "refresh_rate", "sharing_layout", "xdpi", "ydpi",
    )
    DEFAULT_REFRESH_RATE = DEFAULT_REFRESH_RATE
    PREFIX = "display"
    # can this server give each client its own area of the virtual display?
    # (`sharing=combine` - only the seamless X11 servers can, and only with RandR 1.6)
    SHARING_LAYOUT_SUPPORTED = False

    # `display-geometry-changed` is emitted on this subsystem (via
    # `SignalEmitter`) when the display geometry changes. Peer subsystems
    # subscribe with `self.get_subsystem("display").connect(...)`.
    __signals__ = ["display-geometry-changed"]

    def __init__(self, server=None):
        StubSubsystem.__init__(self, server)
        self.server.hello_request_handlers["screenshot"] = self._handle_hello_request_screenshot
        self.server.hello_request_handlers["windowshot"] = self._handle_hello_request_windowshot
        self.server.hello_request_handlers["icon"] = self._handle_hello_request_icon
        self.display = os.environ.get("DISPLAY", "")
        self.display_options = ""
        self.default_dpi = 96
        self.bit_depth = 24
        self.dpi = 0
        self.xdpi = 0
        self.ydpi = 0
        self.antialias: dict[str, Any] = {}
        self.refresh_rate = "auto"
        self.original_desktop_display = None
        # how the virtual display is shared between multiple clients:
        # `combine` gives each client its own area of it, anything else mirrors it
        self.sharing_layout = ""

    def init(self, opts) -> None:
        self.default_dpi = int(opts.dpi)
        self.refresh_rate = opts.refresh_rate
        self.sharing_layout = parse_sharing_layout(opts.sharing)
        sharinglog("sharing layout %r from sharing=%r", self.sharing_layout, opts.sharing)

    def setup(self) -> None:
        from xpra.platform.gui import init as gui_init
        log("gui_init()")
        gui_init()
        self.bit_depth = self.get_display_bit_depth()
        self.idle_add(self.print_screen_info)
        if self.sharing_layout and not self.SHARING_LAYOUT_SUPPORTED:
            session_type = getattr(self.server, "session_type", "")
            self.disable_sharing_layout(f"{session_type!r} sessions share a single display between their clients")

    def disable_sharing_layout(self, reason: str) -> None:
        """ fall back to sharing the display as `sharing=yes` would """
        sharinglog.warn("Warning: %r display sharing is not available", self.sharing_layout)
        sharinglog.warn(" %s", reason)
        sharinglog.warn(" the display will be shared as with `sharing=yes`")
        self.sharing_layout = ""

    def print_screen_info(self) -> None:
        for x in self.get_display_description().split("\n"):
            log.info(x)

    def get_display_description(self) -> str:
        dinfo = self.get_display_name()
        dtype = get_display_type()
        if dinfo == "Main":
            dinfo = f"{dtype} display"              #ie: "Main display" on macOS and win32
        else:
            dinfo = f"{dtype} display {dinfo}"      #ie: "X11 display :0"
        if size := self.get_display_size():
            w, h = size
            dinfo += f" size {w}x{h}"
        if bit_depth := self.get_display_bit_depth():
            dinfo += f"\n with {bit_depth} bit colors"
        return dinfo

    def get_display_name(self) -> str:
        return os.environ.get("DISPLAY", "")

    @staticmethod
    def publish_displayfd(display_name: str, fd: int) -> None:
        if OSX or not POSIX or fd <= 0:
            return
        if not display_name.startswith(":"):
            # ie: the "S$PID" placeholder used until we have a real display,
            # which must not be mistaken for display number $PID
            log.error(f"Error: cannot write invalid display name {display_name!r} to fd={fd}")
            return
        try:
            from xpra.platform import displayfd
            display_no = display_name[1:]
            # ensure it is a string containing the number:
            display_no = str(int(display_no))
            log(f"writing display_no={display_no} to displayfd={fd}")
            assert displayfd.write_displayfd(fd, display_no), "timeout"
        except Exception as e:
            log.error("write_displayfd failed", exc_info=True)
            log.error(f"Error: failed to write {display_name} to fd={fd}")
            log.estr(e)

    def get_wm_name(self) -> str:
        return ""

    @staticmethod
    def get_display_bit_depth() -> int:
        return 0

    def get_refresh_rate_for_value(self, invalue) -> int:
        return get_refresh_rate_for_value(self.refresh_rate, invalue)

    def get_session_clients(self, exclude=None) -> Sequence[DisplayConnection]:
        """ the clients that can configure the session's display: all of them except the readonly ones """
        return tuple(ss for ss in self.get_sources_by_type(DisplayConnection, exclude) if not is_readonly_source(ss))

    def parse_hello(self, ss, caps: typedict) -> str | ConnectionMessage:
        if is_display_connection(ss):
            self.parse_screen_info(ss)
        return ""

    def add_new_client(self, ss, c: typedict) -> None:
        if not is_display_connection(ss):
            return
        if display_clients := self.get_sources_by_type(DisplayConnection, ss):
            log.info("sharing with %s other client(s)", len(display_clients))
        if is_readonly_source(ss):
            log("readonly client %s: not using its DPI and antialias settings", ss)
            return
        # a bit of explanation:
        # normally these things are synchronized using xsettings, which we handle already,
        # but non-posix clients have no such thing,
        # and we don't want to expose that as an interface
        # (it's not very nice, and it is very X11 specific)
        # also, clients may want to override what is in their xsettings..
        # so if the client specifies what it wants to use, we patch the xsettings with it
        # (the actual xsettings part is done in `update_all_server_settings` in the X11 specific subclasses)
        antialias = {}
        dpi = xdpi = ydpi = 0
        if not self.get_session_clients(ss):
            display_caps = c.get("display")
            if isinstance(display_caps, dict):
                dcaps = typedict(display_caps)
                dpi_caps = typedict(dcaps.dictget("dpi"))
                dpi = get_client_dpi(dpi_caps, "")
                xdpi = get_client_dpi(dpi_caps, "x", self.xdpi)
                ydpi = get_client_dpi(dpi_caps, "y", self.ydpi)
                antialias = dcaps.dictget("antialias")
        self.dpi = dpi
        self.xdpi = xdpi
        self.ydpi = ydpi
        self.antialias = antialias
        log("dpi=%s, dpi.x=%s, dpi.y=%s, antialias=%s",
            self.dpi, self.xdpi, self.ydpi, self.antialias)

    def get_caps(self, source) -> dict[str, Any]:
        caps: dict[str, Any] = self.get_display_caps(source)
        return {"display": caps}

    def get_display_caps(self, source) -> dict[str, Any]:
        caps: dict[str, Any] = {}
        # with `sharing=combine`, each client only sees its own area of the virtual display:
        if area_size := getattr(source, "get_display_area_size", lambda: ())():
            sharinglog("get_display_caps(%s) using display area size %s", source, area_size)
        if root_size := (area_size or self.get_display_size()):
            caps |= {
                "actual_desktop_size": root_size,
                "root_window_size": root_size,
                "desktop_size": get_desktop_size_capability(source, *root_size),
            }
        if max_size := (area_size or self.get_max_screen_size()):
            caps["max_desktop_size"] = max_size
        if name := self.get_display_name():
            caps["name"] = name
        if self.display:
            caps["address"] = self.display
        return caps

    def get_ui_info(self, proto, **kwargs) -> dict[str, Any]:
        if max_size := self.get_max_screen_size():
            return {"server": {"max_desktop_size": max_size}}
        return {}

    def get_info(self, _proto) -> dict[str, Any]:
        i = {
            "dpi": {
                "default": self.default_dpi,
                "value": self.dpi,
                "x": self.xdpi,
                "y": self.ydpi,
            },
            "antialias": self.antialias,
            "depth": self.bit_depth,
            "refresh-rate": self.refresh_rate,
            "name": self.get_display_name(),
        }
        if self.sharing_layout:
            # only set if this server can actually honour it, see `disable_sharing_layout`
            i["sharing-layout"] = self.sharing_layout
        if self.display:
            i["address"] = self.display
        if self.original_desktop_display:
            i["original-desktop-display"] = self.original_desktop_display
        return {
            "display": i,
        }

    ######################################################################
    # display / screen / root window:
    def get_display_size(self) -> tuple[int, int]:
        return 0, 0

    def set_screen_geometry_attributes(self, w: int, h: int) -> None:
        # by default, use the screen as desktop area:
        self.set_desktop_geometry_attributes(w, h)

    def set_desktop_geometry_attributes(self, w: int, h: int) -> None:
        # `calculate_desktops` / `set_desktop_geometry` are variant-overridable
        # on the server (e.g. `SeamlessServer`), so we route through self.server:
        self.server.calculate_desktops()
        self.calculate_workarea(w, h)
        self.server.set_desktop_geometry(w, h)

    def parse_screen_info(self, ss) -> tuple[int, int]:
        return self.do_parse_screen_info(ss, ss.desktop_size)

    def do_parse_screen_info(self, ss, desktop_size) -> tuple[int, int]:
        log("do_parse_screen_info%s", (ss, desktop_size))
        dw, dh = None, None
        if desktop_size != (0, 0):
            try:
                dw, dh = desktop_size
                log.info(" client total display size is %sx%s", dw, dh)
            except Exception:
                dw, dh = None, None
        if is_readonly_source(ss) and not self.sharing_layout:
            # (with `sharing=combine`, readonly clients also need an area of their own)
            log("readonly client %s: not reconfiguring the display", ss)
            ss.desktop_size_server = self.get_display_size()
            self.apply_refresh_rate(ss)
            return ss.desktop_size_server
        best = self.configure_best_screen_size()
        if not best:
            return desktop_size
        sw, sh = best
        if self.sharing_layout:
            # the display is sized to hold every client, not just this one,
            # and this client is only told about the area it has been given:
            ss.desktop_size_server = ss.get_display_area_size() or (sw, sh)
            self.set_desktop_geometry_attributes(sw, sh)
            self.apply_refresh_rate(ss)
            sharinglog("do_parse_screen_info(%s, %s) combined display is %ix%i, this client gets %s",
                       ss, desktop_size, sw, sh, ss.desktop_size_server)
            return sw, sh
        # we will tell the client about the size chosen in the hello we send back,
        # so record this size as the current server desktop size to avoid change notifications:
        ss.desktop_size_server = sw, sh
        # prefer desktop size, fallback to screen size,
        # which may be smaller if the display does not support the size requested:
        w = min(dw or sw, sw)
        h = min(dh or sh, sh)
        # clamp to max supported:
        if max_size := self.get_max_screen_size():
            maxw, maxh = max_size
            w = min(w, maxw)
            h = min(h, maxh)
        self.set_desktop_geometry_attributes(w, h)
        self.apply_refresh_rate(ss)
        log("do_parse_screen_info(..)=%s", (w, h))
        return w, h

    def notify_screen_changed(self) -> None:
        log("notify_screen_changed()")
        self.emit("display-geometry-changed")
        self.idle_add(self.send_updated_screen_size)

    def send_updated_screen_size(self) -> None:
        root_size = self.get_display_size()
        if not root_size:
            return
        root_w, root_h = root_size
        max_size = self.get_max_screen_size()
        if not max_size:
            return
        max_w, max_h = max_size
        root_w = min(root_w, max_w)
        root_h = min(root_h, max_h)
        count = 0
        display_sources = self.get_sources_by_type(DisplayConnection)
        for ss in display_sources:
            if ss.updated_desktop_size(root_w, root_h, max_w, max_h):
                count += 1
        if count > 0:
            log.info("sent updated screen size to %s clients: %sx%s (max %sx%s)",
                     count, root_w, root_h, max_w, max_h)

    def get_max_screen_size(self) -> tuple[int, int]:
        return self.get_display_size()

    def configure_best_screen_size(self) -> tuple[int, int]:
        return self.get_display_size()

    def apply_refresh_rate(self, ss) -> int:
        rrate = self.get_client_refresh_rate(ss)
        log(f"apply_refresh_rate({ss}) rate={rrate}")
        if rrate > 0:
            set_window_refresh_rate(ss, rrate)
        return rrate

    def get_client_refresh_rate(self, ss) -> int:
        vrefresh = []
        # Monitor rates are in mHz. Honour the client's cooked rates unless an
        # explicit server policy overrides them, using raw rates to avoid applying percentages twice:
        override = self.refresh_rate and self.refresh_rate.lower() not in ("auto", "none")
        if ss.monitors:
            for mdef in ss.monitors.values():
                v = mdef.get("refresh-rate", 0)
                if not override:
                    v = mdef.get("refresh-rate.cooked") or v
                if v:
                    vrefresh.append(v)
        if not vrefresh and getattr(ss, "vrefresh", 0) > 0:
            vrefresh.append(ss.vrefresh * 1000)
        if not vrefresh:
            vrefresh.append(self.DEFAULT_REFRESH_RATE)
        rrate = 0
        if vrefresh:
            rrate = min(vrefresh)
            if self.refresh_rate:
                rrate = get_refresh_rate_for_value(self.refresh_rate, rrate, multiplier=1000)
            rrate = round(rrate / 1000)
        log("get_client_refresh_rate(%s)=%s (from %s)", ss, rrate, vrefresh)
        return rrate

    def set_screen_size(self, width: int, height: int):
        """ subclasses should override this method if they support resizing """

    def update_dpi(self, xdpi: int, ydpi: int) -> None:
        """ a DPI change which does not come from a client, ie: dbus `SetDPI` """
        self.xdpi, self.ydpi = xdpi, ydpi
        self.dpi = round((xdpi + ydpi) / 2)
        log("update_dpi(%i, %i)", xdpi, ydpi)
        self.apply_dpi()
        if xsettings := self.get_subsystem("xsettings"):
            xsettings.update_all_server_settings()

    def apply_dpi(self) -> None:
        """ subclasses that can change the display's physical dimensions should override this method """

    def _apply_desktop_size(self, ss, width: int, height: int) -> None:
        log("client requesting new size: %sx%s", width, height)
        log.info("received updated display dimensions")
        log.info(f"client display size is {width}x{height}")
        if self.sharing_layout:
            # this client is only one part of the display: re-do the whole layout
            # (which also re-assigns the areas, since this client's may have changed size)
            sharinglog("_apply_desktop_size(%s, %i, %i) re-combining the display", ss, width, height)
            width, height = self.configure_best_screen_size()
            if width <= 0 or height <= 0:
                return
        else:
            # one client must not shrink the display of the others,
            # use the largest width and height, as we do when the clients connect:
            for source in self.get_session_clients():
                width = max(width, source.desktop_size[0])
                height = max(height, source.desktop_size[1])
            # variant servers wrap `set_screen_size` (see SeamlessServer); route
            # through self.server so the wrapper fires:
            if size := self.server.set_screen_size(width, height):
                # the display may be smaller if it does not support this size:
                width = min(width, size[0])
                height = min(height, size[1])
        self.calculate_workarea(width, height)
        self.set_desktop_geometry_attributes(width, height)

    @packet_handler(DISPLAY_CONFIGURE, main_thread=True)
    def _process_configure(self, proto, packet: Packet) -> None:
        ss = self.get_server_source(proto, DisplayConnection)
        if ss is None:
            return
        attrs = typedict(packet.get_dict(1))
        iccdata = validate_icc_data(attrs.get("icc")) if "icc" in attrs else {}
        desktop_size = get_desktop_size(attrs, "desktop-size")
        if desktop_size != (0, 0):
            ss.desktop_size = desktop_size
        desktop_size_unscaled = get_desktop_size(attrs, "desktop-size-unscaled")
        if desktop_size_unscaled != (0, 0):
            ss.desktop_size_unscaled = desktop_size_unscaled
        # vrefresh may be overridden in 'monitors' data:
        vrefresh = attrs.intget("vrefresh")
        if 0 < vrefresh < 240 and hasattr(ss, "vrefresh") and getattr(ss, "vrefresh") != vrefresh:
            ss.vrefresh = vrefresh
        if "monitors" in attrs:
            ss.set_monitors(attrs.dictget("monitors"))
        if self.is_readonly(proto):
            # keep track of this client's own display attributes (used for its own window stream),
            # but don't let it reconfigure the session: resolution, DPI, desktops, ICC and xsettings
            log("readonly client %s: not reconfiguring the display", ss)
            self.apply_refresh_rate(ss)
            return
        # the DPI must be updated before resizing, since it is used for the display's physical dimensions:
        tdpi = typedict(attrs.dictget("dpi"))
        dpix = get_client_dpi(tdpi, "x")
        dpiy = get_client_dpi(tdpi, "y")
        dpi_changed = bool(dpix and dpiy and (dpix != self.xdpi or dpiy != self.ydpi))
        if dpi_changed:
            self.xdpi, self.ydpi = dpix, dpiy
            log("new dpi: %ix%i", dpix, dpiy)
            self.dpi = round((dpix + dpiy) / 2)
            # the xsettings are updated with the new value below
        if desktop_size != (0, 0):
            self._apply_desktop_size(ss, *desktop_size)
        if dpi_changed:
            # the display may not have been resized, or not resized to the exact size requested:
            self.apply_dpi()
        if desktop_names := attrs.strtupleget("desktop-names"):
            ss.set_desktops(attrs.intget("desktops", len(desktop_names)), desktop_names)
            self.server.calculate_desktops()
        # soft dependency on ICC:
        if iccdata:
            if icc := self.get_subsystem("icc"):
                icc.process_icc(ss, iccdata)
        self.apply_refresh_rate(ss)
        # ensures that DPI and antialias information gets reset:
        if xsettings := self.get_subsystem("xsettings"):
            xsettings.update_all_server_settings()

    def calculate_desktops(self):
        """ seamless servers can update the desktops """

    def calculate_workarea(self, maxw: int, maxh: int) -> None:
        log("calculate_workarea(%s, %s)", maxw, maxh)
        if not maxw or not maxh:
            raise ValueError("invalid dimensions: %ix%i" % (maxw, maxh))
        workarea = rectangle(0, 0, maxw, maxh)
        display_sources = self.get_sources_by_type(DisplayConnection)
        if self.sharing_layout:
            # the clients occupy distinct areas of the display, so intersecting
            # their workareas would leave nothing usable: the whole display is the workarea
            sharinglog("calculate_workarea(%s, %s) sharing layout %r: using the full display area",
                       maxw, maxh, self.sharing_layout)
            self.server.set_workarea(workarea)
            self.server.set_workareas(self.calculate_workareas(maxw, maxh, display_sources))
            return
        display_sources = self.get_session_clients()
        for ss in display_sources:
            # derived from the `monitors` dict:
            client_workarea = ss.get_client_workarea()
            log("calculate_workarea() workarea(%s)=%s", ss, client_workarea)
            if not client_workarea:
                continue
            common_workarea = workarea.intersection_rect(client_workarea)
            if not common_workarea:
                log.warn("Warning: failed to calculate workarea")
                log.warn(" as intersection of %s and %s", (maxw, maxh), client_workarea)
                workarea = None
                break
            workarea = common_workarea
        # sanity checks:
        log("calculate_workarea(%s, %s) workarea=%s", maxw, maxh, workarea)
        max_dim = 32768 - 8192
        if not workarea or workarea.width == 0 or workarea.height == 0 or workarea.width >= max_dim or workarea.height >= max_dim:
            log.warn("Warning: failed to calculate a common workarea")
            log.warn(f" using the full display area: {maxw}x{maxh}")
            workarea = rectangle(0, 0, maxw, maxh)
        # variant-overridable on the server:
        self.server.set_workarea(workarea)
        self.server.set_workareas(self.calculate_workareas(maxw, maxh, display_sources))

    def calculate_workareas(self, maxw: int, maxh: int, display_sources) -> list[tuple[int, int, int, int]]:
        """ the per-monitor workareas, which can only be honoured for a single display client
            (with more than one, the monitor layouts don't match and there is nothing sensible to export)
            - unless we are combining the clients' displays, in which case they all line up """
        if len(display_sources) != 1 and not self.sharing_layout:
            return []
        screen = rectangle(0, 0, maxw, maxh)
        workareas = []
        for ss in display_sources:
            ox, oy = ss.get_display_origin()
            for client_workarea in ss.get_client_workareas():
                wx, wy, ww, wh = client_workarea
                if common := screen.intersection_rect(rectangle(wx + ox, wy + oy, ww, wh)):
                    workareas.append((common.x, common.y, common.width, common.height))
        log("calculate_workareas(%s, %s) workareas=%s", maxw, maxh, workareas)
        return workareas

    ######################################################################
    # screenshots:
    def _handle_hello_request_screenshot(self, proto, _caps: typedict) -> bool:
        return self.send_hello_image(proto, self.make_screenshot_packet(), "screenshot")

    def _handle_hello_request_windowshot(self, proto, caps: typedict) -> bool:
        try:
            windows = self.get_subsystem("window")
            if not windows:
                raise ValueError("this server does not manage windows")
            window = windows.find_window(caps.strget("window"))
            from xpra.codecs.screenshot import make_windowshot_packet
            with self.windowshot_image(window) as image:
                packet = Packet(*make_windowshot_packet(image))
        except ValueError as e:
            self.network.send_disconnect(proto, ConnectionMessage.SERVER_ERROR, f"windowshot failed: {e}")
        except Exception:
            log.error("Error capturing window pixels", exc_info=True)
            self.network.send_disconnect(proto, ConnectionMessage.SERVER_ERROR, "windowshot failed: cannot capture window pixels")
        else:
            proto.send_now(packet)
        return True

    @contextmanager
    def windowshot_image(self, window):
        if not window.is_managed():
            raise ValueError("window is no longer managed")
        w, h = window.get_property("geometry")[2:4]
        if w <= 0 or h <= 0:
            raise ValueError("window has no pixel area")
        image = window.get_image(0, 0, w, h)
        if image is None:
            raise ValueError("no pixels available for window")
        # Wayland can return its model-owned image. Keep it alive for encoding,
        # without mutating or freeing it. Other models return a new wrapper,
        # which is released when this context drops its reference.
        yield image

    def _handle_hello_request_icon(self, proto, _caps: typedict) -> bool:
        return self.send_hello_image(proto, self.make_icon_packet(), "icon")

    def send_hello_image(self, proto, packet: Packet | None, request: str) -> bool:
        # the client exits once it has the image,
        # so tell it why when there is none instead of leaving it to time out:
        if not packet:
            self.network.send_disconnect(proto, ConnectionMessage.SERVER_ERROR, f"{request} failed")
        else:
            proto.send_now(packet)
        return True

    @packet_handler(DISPLAY_REQUEST_SCREENSHOT, main_thread=True, single=True)
    def _process_request_screenshot(self, proto, _packet: Packet) -> None:
        packet = self.make_screenshot_packet()
        ss = self.get_server_source(proto)
        if packet and ss:
            ss.send(*packet)

    @packet_handler(DISPLAY_REQUEST_ICON, main_thread=True, single=True)
    def _process_request_icon(self, proto, _packet: Packet) -> None:
        packet = self.make_icon_packet()
        ss = self.get_server_source(proto)
        if packet and ss:
            ss.send(*packet)

    def make_screenshot_packet(self) -> Packet:
        with log.trap_error("Error making screenshot packet"):
            return self.do_make_screenshot_packet()

    def do_make_screenshot_packet(self) -> Packet:
        raise NotImplementedError("no screenshot capability in %s" % type(self))

    def make_icon_packet(self) -> Packet:
        with log.trap_error("Error making icon packet"):
            return self.do_make_icon_packet()

    def do_make_icon_packet(self) -> Packet:
        raise NotImplementedError("no icon capability in %s" % type(self))
