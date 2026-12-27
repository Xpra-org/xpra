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

    def make_monitor_server(self, *sizes):
        """ a monitor server with real models, but which does not modify the display """
        from unittest.mock import Mock
        from xpra.x11.desktop.monitor_server import XpraMonitorServer
        from xpra.x11.desktop.window import MonitorWindowServer
        source = Mock()
        server = SimpleNamespace(reconfigure_timer=0, setting_changed=Mock(), window_sources=lambda: (source, ))
        window = MonitorWindowServer(server)
        window.window_sources = server.window_sources
        window.get_subsystem = lambda _name: None
        server.subsystems = {
            "window": window,
            "display": SimpleNamespace(dpi=96, xdpi=0, ydpi=0, refresh_rate="auto"),
        }
        server.get_window = window.get_window
        for name in (
            "_adjust_monitors", "add_monitor", "remove_monitor", "get_monitor_config", "validate_monitors",
            "monitor_resized", "reconfigure_monitors", "restore_monitors", "send_new_monitor",
            "mirror_monitors", "update_models",
        ):
            if method := getattr(XpraMonitorServer, name, None):
                setattr(server, name, method.__get__(server))
        x = 0
        for i, (w, h) in enumerate(sizes):
            window.add_monitor_model(i + 1, {"name": f"VFB-{i}", "x": x, "y": 0, "width": w, "height": h})
            x += w
        self.addCleanup(lambda: [model.unmanage() for model in window.models()])
        return server, source

    @staticmethod
    def get_geometries(server) -> dict:
        return {i: mdef["geometry"] for i, mdef in server.get_monitor_config().items()}

    def test_add_and_remove_monitor(self) -> None:
        from unittest.mock import patch
        from xpra.x11.desktop import monitor_server
        server, source = self.make_monitor_server((1920, 1080))
        with patch.object(monitor_server, "apply_monitor_config", return_value=True), \
                patch.object(monitor_server, "get_sources_by_type", return_value=(source, )):
            server.add_monitor(1280, 1024)
            self.assertEqual(self.get_geometries(server), {0: (0, 0, 1920, 1080), 1: (1920, 0, 1280, 1024)})
            self.assertEqual(source.new_window.call_args.args[1], 2)
            server.remove_monitor(1)
            self.assertEqual(self.get_geometries(server), {1: (0, 0, 1280, 1024)})
            self.assertEqual(source.remove_window.call_args.args[0], 1)

    def test_refused_monitor_configuration(self) -> None:
        from unittest.mock import patch
        from xpra.x11.desktop import monitor_server
        original = {0: (0, 0, 1920, 1080), 1: (1920, 0, 1280, 1024)}

        def resize(server) -> None:
            model = server.get_window(1)
            model.resize_value = 1600, 1200
            model.do_resize()

        for name, change, resized in (
                ("resize", resize, {1: (1920, 1080), 2: (1280, 1024)}),
                ("add", lambda server: server.add_monitor(800, 600), {1: (1920, 1080), 2: (1280, 1024)}),
                ("remove", lambda server: server.remove_monitor(1), {2: (1280, 1024)}),
        ):
            with self.subTest(name=name):
                server, source = self.make_monitor_server((1920, 1080), (1280, 1024))
                applied = []

                def apply_config(defs) -> bool:
                    applied.append({i: mdef["geometry"] for i, mdef in defs.items()})
                    return len(applied) > 1

                with patch.object(monitor_server, "apply_monitor_config", apply_config), \
                        patch.object(monitor_server, "screenlog"), \
                        patch.object(monitor_server, "get_sources_by_type", return_value=(source, )):
                    change(server)
                self.assertEqual(self.get_geometries(server), original)
                self.assertNotEqual(applied[0], original)
                self.assertEqual(applied[1:], [original])
                # the clients are only told about the original configuration:
                self.assertEqual({call.args[0]: call.args[2:] for call in source.resize_window.call_args_list}, resized)
                (setting, defs), = [call.args for call in server.setting_changed.call_args_list]
                self.assertEqual((setting, {i: mdef["geometry"] for i, mdef in defs.items()}), ("monitors", original))
                # a monitor that could not be removed must be sent again:
                self.assertEqual([call.args[1] for call in source.new_window.call_args_list], [1] if name == "remove" else [])

    def test_mirror_monitors(self) -> None:
        from unittest.mock import patch
        from xpra.x11.desktop import monitor_server
        original = {0: (0, 0, 1920, 1080), 1: (1920, 0, 1280, 1024)}
        one = {0: (0, 0, 2560, 1440)}
        three = {0: (0, 0, 1600, 900), 1: (1600, 0, 1024, 768), 2: (2624, 0, 800, 600)}
        for name, layout, accepted, applied, expected in (
                ("fewer", one, True, [one], one),
                ("more", three, True, [three], three),
                ("same", original, True, [original], original),
                ("refused", one, False, [one, original], original),
                ("too small", {0: (0, 0, 320, 200)}, True, [], original),
                ("too big", {0: (0, 0, 16384, 1080)}, True, [], original),
                ("empty", {}, True, [], original),
        ):
            with self.subTest(name=name):
                server, source = self.make_monitor_server((1920, 1080), (1280, 1024))
                configs = []

                def apply_config(defs) -> bool:
                    configs.append({i: mdef["geometry"] for i, mdef in defs.items()})
                    return accepted

                monitors = {i: {"geometry": geometry, "refresh-rate": 50000} for i, geometry in layout.items()}
                with patch.object(monitor_server, "apply_monitor_config", apply_config), \
                        patch.object(monitor_server, "screenlog"), \
                        patch.object(monitor_server, "get_sources_by_type", return_value=(source, )):
                    self.assertEqual(server.mirror_monitors(monitors), expected == layout)
                self.assertEqual(configs, applied)
                self.assertEqual(self.get_geometries(server), expected)
                # the clients are told about the changes:
                removed = [call.args[0] for call in source.remove_window.call_args_list]
                self.assertEqual(removed, [2] if expected == one else [])
                self.assertEqual([call.args[1] for call in source.new_window.call_args_list], [3] if expected == three else [])
                resized = {call.args[0]: call.args[2:] for call in source.resize_window.call_args_list}
                self.assertEqual(resized, {} if expected == original else {i + 1: expected[i][2:] for i in expected if i < 2})
                self.assertEqual(server.setting_changed.called, expected != original)

    def test_apply_monitor_config(self) -> None:
        from unittest.mock import patch
        from xpra.x11.desktop import monitor_server
        with patch.object(monitor_server, "RandRBindings") as bindings, patch.object(monitor_server, "screenlog"):
            set_config = bindings.return_value.set_crtc_config
            for result, expected in ((True, True), (False, False), (RuntimeError("failed"), False)):
                with self.subTest(result=result):
                    set_config.side_effect = [result]
                    self.assertIs(monitor_server.apply_monitor_config({0: {"width": 1}}), expected)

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
