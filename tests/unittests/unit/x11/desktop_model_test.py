#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from contextlib import ExitStack
from types import SimpleNamespace

from xpra.os_util import POSIX
from xpra.util.env import OSEnvContext
from unit.server_test_util import ServerTestUtil


@unittest.skipUnless(POSIX, "X11 only")
class DesktopModelTest(ServerTestUtil):

    @classmethod
    def setUpClass(cls):
        ServerTestUtil.setUpClass()
        cls.stack = ExitStack()
        cls.display = cls.find_free_display()
        cls.xvfb = cls.start_Xvfb(cls.display)
        cls.stack.enter_context(OSEnvContext())
        os.environ["DISPLAY"] = cls.display
        from xpra.x11.bindings.display_source import X11DisplayContext
        cls.stack.enter_context(X11DisplayContext(cls.display))

    def setUp(self):
        super().setUp()
        os.environ["DISPLAY"] = self.display

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()
        cls.xvfb.terminate()

    def check_geometry(self, model, geometry) -> None:
        from xpra.server.subsystem.window import WindowServer
        # generic server code reads the "geometry" property from every window model,
        # ie: `xpra info` used to fail with "does not have property `geometry'":
        assert model.get_property("geometry") == geometry
        assert WindowServer.get_window_geometry(model) == geometry
        server = SimpleNamespace(_window_to_id={}, client_properties={})
        info = WindowServer.get_window_info(server, model)
        assert info.get("geometry") == geometry, f"expected {geometry} but got {info.get('geometry')}"

    def test_screen_model(self) -> None:
        from xpra.x11.desktop.desktop_model import ScreenDesktopModel
        model = ScreenDesktopModel()
        try:
            model.setup()
            w, h = model.get_dimensions()
            assert w > 1 and h > 1
            self.check_geometry(model, (0, 0, w, h))
        finally:
            model.unmanage()

    def test_monitor_model(self) -> None:
        from xpra.x11.desktop.monitor_model import MonitorDesktopModel
        model = MonitorDesktopModel({"name": "test", "x": 100, "y": 50, "width": 640, "height": 480})
        try:
            model.setup()
            self.check_geometry(model, (100, 50, 640, 480))
            for size, expected in (
                ((800, 600), (800, 600)),
                ((24576, 24576), (8192, 8192)),
                ((800, 24576), (800, 8192)),
                ((1, 1), (640, 350)),
            ):
                model.resize_value = size
                model.do_resize()
                self.check_geometry(model, (100, 50, *expected))
        finally:
            model.unmanage()

    def test_add_monitor_size_limits(self) -> None:
        from xpra.x11.desktop.monitor_server import XpraMonitorServer
        server = SimpleNamespace(subsystems={"window": SimpleNamespace(_id_to_window={})})
        # each dimension has to be within the limits:
        for size in ((800, 100), (100, 480), (9000, 480), (800, 9000)):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "monitor size"):
                XpraMonitorServer.add_monitor(server, *size)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
