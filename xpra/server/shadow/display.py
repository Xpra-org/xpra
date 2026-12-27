# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys

from xpra.net.packet_type import DISPLAY_SCREENSHOT
from xpra.net.compression import Compressed
from xpra.server.common import make_icon_packet, find_session_icon_filename
from xpra.server.source.display import DisplayConnection
from xpra.server.subsystem.display import DisplayManager
from xpra.util.system import get_platform_icon_name
from xpra.log import Logger

log = Logger("shadow")


class ShadowDisplayMixin:
    # shadow servers mirror an existing display, they cannot re-arrange it
    # to give each client an area of its own (`sharing=combine`):
    SHARING_LAYOUT_SUPPORTED = False

    def setup(self) -> None:
        super().setup()
        # this signal fires from the network thread, the refresh timer belongs to the main thread:
        self.server.connect("client-exited", lambda *_args: self.idle_add(self.update_refresh_delay))

    def parse_screen_info(self, ss):
        if ss.desktop_size != (0, 0):
            log.info(" client root window size is %sx%s", *ss.desktop_size)
        else:
            log.info(" unknown client desktop size")
        self.apply_refresh_rate(ss)
        return self.get_display_size()

    def _apply_desktop_size(self, ss, width: int, height: int) -> None:
        log("ignoring client resize request from %s: %sx%s (shadow server)", ss, width, height)

    def apply_dpi(self) -> None:
        log("not changing the physical dimensions of the shadowed display")

    def apply_refresh_rate(self, ss) -> int:
        rrate = super().apply_refresh_rate(ss)
        self.update_refresh_delay()
        return rrate

    def update_refresh_delay(self) -> None:
        """ the capture is shared by all the clients, so it has to match the fastest one """
        rates = tuple(self.get_client_refresh_rate(ss) for ss in self.get_sources_by_type(DisplayConnection))
        log("update_refresh_delay() client refresh rates=%s", rates)
        rrate = max(rates, default=0)
        if rrate > 0:
            self.server.set_refresh_delay(1000 // rrate)

    def do_make_screenshot_packet(self) -> tuple[str, int, int, str, int, Compressed] | None:
        models = self.get_subsystem("window").models()
        assert len(models) == 1, "multi root window screenshot not implemented yet"
        rwm = models[0]
        screenshot = rwm.take_screenshot()
        if not screenshot:
            log.warn("Warning: no screenshot available from %s", rwm)
            return None
        w, h, encoding, rowstride, data = screenshot
        assert encoding == "png"  # use fixed encoding for now
        return DISPLAY_SCREENSHOT, w, h, encoding, rowstride, Compressed(encoding, data)

    def do_make_icon_packet(self) -> tuple[str, int, int, str, int, Compressed]:
        return make_icon_packet(
            find_session_icon_filename(self.server),
            get_platform_icon_name(sys.platform), "shadow.png", "server.png", "xpra.png",
        )

    def get_display_description(self) -> str:
        descr = super().get_display_description()
        try:
            models = self.get_subsystem("window").models()
        except (AttributeError, KeyError) as e:
            log(f"no screen info: {e}")
            return descr
        if len(models) > 1:
            descr += f"\n with {len(models)} monitors:"
            for window in models:
                title = window.get_property("title")
                x, y, w, h = window.geometry
                descr += "\n  %-16s %4ix%-4i at %4i,%-4i" % (title, w, h, x, y)
        return descr


class ShadowDisplayManager(ShadowDisplayMixin, DisplayManager):
    """
    Display subsystem for shadow servers.
    """
