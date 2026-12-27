# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys

from xpra.net.common import Packet
from xpra.net.compression import Compressed
from xpra.server.common import make_icon_packet, find_session_icon_filename
from xpra.util.parsing import adjust_monitor_refresh_rate
from xpra.util.system import get_platform_icon_name
from xpra.x11.error import xsync
from xpra.x11.subsystem.display import X11DisplayManager, get_root_size
from xpra.log import Logger

log = Logger("server")
screenlog = Logger("screen")


class XpraDesktopDisplayManager(X11DisplayManager):
    """
    X11 display subsystem for desktop and monitor servers.
    """
    MULTI_MONITOR = False

    def __init__(self, server=None):
        super().__init__(server)
        # Desktop variants expose a fixed virtual monitor meant to match a real
        # display, not the giant seamless canvas used as the X11 default.
        self.default_resolution = "1920x1080"
        self.mirror_client_layout = False

    def set_initial_resolution(self) -> None:
        if len(self.initial_resolutions) > 1 and not self.MULTI_MONITOR:
            first = self.initial_resolutions[0]
            screenlog.warn("Warning: desktop servers only support a single resolution")
            screenlog.warn(f" using {first[0]}x{first[1]}, use a `monitor` server for multiple monitors")
            self.initial_resolutions = (first, )
        super().set_initial_resolution()

    def _apply_desktop_size(self, ss, width: int, height: int) -> None:
        # changes to the client's display do not modify the virtual one
        screenlog("%s now uses %ix%i, the virtual display is unchanged", ss, width, height)

    def parse_screen_info(self, ss):
        return self.do_parse_screen_info(ss, ss.desktop_mode_size)

    def configure_best_screen_size(self) -> tuple[int, int]:
        """For the first client, honour desktop_mode_size if it is set."""
        root_w, root_h = get_root_size()
        if not self.randr:
            screenlog("configure_best_screen_size() no randr")
            return root_w, root_h
        display_sources = self.get_session_clients()
        if len(display_sources) != 1:
            screenlog.info(f"screen used by {len(display_sources)} clients:")
            return root_w, root_h
        ss = display_sources[0]
        requested_size = ss.desktop_mode_size
        if requested_size == (0, 0):
            screenlog("configure_best_screen_size() client did not request a specific desktop mode size")
            return root_w, root_h
        w, h = requested_size
        screenlog("client requested desktop mode resolution is %sx%s (current server resolution is %sx%s)",
                  w, h, root_w, root_h)
        if w <= 0 or h <= 0 or w >= 32768 or h >= 32768:
            screenlog("configure_best_screen_size() client requested an invalid desktop mode size: %s", requested_size)
            return root_w, root_h
        return self.set_screen_size(w, h)

    def notify_dpi_warning(self, body) -> None:
        """ ignore DPI warnings in desktop mode """

    def do_make_screenshot_packet(self) -> Packet:
        log("grabbing screenshot")
        regions = []
        offset_x, offset_y = 0, 0
        for window in sorted(self.get_subsystem("window").models(), key=lambda w: w.get_xid(), reverse=True):
            wid = window.get_xid()
            log("screenshot: window(%s)=%s", wid, window)
            if not window.is_managed():
                log("screenshot: window %s is not/no longer managed", wid)
                continue
            x, y, w, h = window.get_geometry()
            log("screenshot: geometry(%s)=%s", window, (x, y, w, h))
            try:
                with xsync:
                    img = window.get_image(0, 0, w, h)
            except Exception:
                log.warn("screenshot: window %s could not be captured", wid)
                continue
            if img is None:
                log.warn("screenshot: no pixels for window %s", wid)
                continue
            log("screenshot: image=%s, size=%s", img, img.get_size())
            if img.get_pixel_format() not in ("RGB", "RGBA", "XRGB", "BGRX", "ARGB", "BGRA"):
                log.warn("window pixels for window %s using an unexpected rgb format: %s", wid, img.get_pixel_format())
                continue
            regions.append((wid, offset_x + x, offset_y + y, img))
            # tile them horizontally:
            offset_x += w
        from xpra.codecs.screenshot import make_screenshot_packet_from_regions
        return Packet(*make_screenshot_packet_from_regions(regions))

    def do_make_icon_packet(self) -> tuple[str, int, int, str, int, Compressed]:
        return make_icon_packet(
            find_session_icon_filename(self.server),
            get_platform_icon_name(sys.platform), "display.png", "server.png", "xpra.png",
        )


class XpraMonitorDisplayManager(XpraDesktopDisplayManager):
    """
    X11 display subsystem for monitor servers:
    the monitors are only changed to match a client using `desktop-fullscreen`,
    and only if it is the only one which can configure the display.
    """
    MULTI_MONITOR = True

    def configure_best_screen_size(self) -> tuple[int, int]:
        clients = self.get_session_clients()
        screenlog("configure_best_screen_size() clients=%s", clients)
        if self.randr and len(clients) == 1 and clients[0].desktop_fullscreen:
            monitors = clients[0].get_normalized_monitor_definitions() or {}
            monitors = {i: monitor for i, monitor in monitors.items() if monitor.get("geometry")}
            self.server.mirror_monitors(adjust_monitor_refresh_rate(self.refresh_rate, monitors))
        return get_root_size()

    def _apply_desktop_size(self, ss, width: int, height: int) -> None:
        ss.desktop_size_server = self.configure_best_screen_size()
