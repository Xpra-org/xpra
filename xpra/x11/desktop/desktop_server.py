# This file is part of Xpra.
# Copyright (C) 2016 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Any

from xpra.os_util import gi_import
from xpra.x11.desktop.base import DesktopServerBase

GObject = gi_import("GObject")


class XpraDesktopServer(DesktopServerBase):
    """
        A server class for RFB / VNC-like desktop displays,
        used with the `desktop` subcommand.
    """
    __gsignals__ = DesktopServerBase.__common_gsignals__

    def __init__(self):
        super().__init__()
        self.session_type = "X11 desktop"
        self.root_prop_watcher = None

    def get_window_subsystem_class(self) -> type:
        from xpra.x11.desktop.window import XpraDesktopWindowServer
        return XpraDesktopWindowServer

    def get_server_features(self, source=None) -> dict[str, Any]:
        caps = super().get_server_features(source)
        caps["desktop"] = True
        return caps


GObject.type_register(XpraDesktopServer)
