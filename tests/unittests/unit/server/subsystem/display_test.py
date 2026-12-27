#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.util.objects import AdHocStruct, typedict
from unit.test_util import stubbable
from unit.server.subsystem.servermixintest_util import ServerMixinTest
from unit.process_test_util import DisplayContext


def make_icc_profile(size: int = 128) -> bytes:
    profile = bytearray(size)
    profile[:4] = size.to_bytes(4, "big")
    profile[36:40] = b"acsp"
    return bytes(profile)


class DisplayMixinTest(ServerMixinTest):

    def test_display(self):
        with DisplayContext():
            self.do_test_display()

    def do_test_display(self):
        from xpra.server.subsystem.display import DisplayManager
        from xpra.server.source.display import DisplayConnection
        opts = AdHocStruct()
        opts.bell = True
        opts.cursors = True
        opts.dpi = 144
        opts.opengl = "no"
        opts.refresh_rate = "auto"
        opts.resize_display = "no"
        opts.sharing = "auto"

        def calculate_workarea(*_args) -> None:
            pass

        def set_desktop_geometry(*_args) -> None:
            pass

        # `set_desktop_geometry` is called on the owning server
        # (`self.server.set_desktop_geometry`), and this test class stands in for it:
        self.set_desktop_geometry = set_desktop_geometry

        def make_display_manager(server):
            dm = stubbable(DisplayManager)(server)
            dm.calculate_workarea = calculate_workarea
            return dm
        # modern clients send their display attributes in the `display` namespace,
        # which `DisplayConnection.parse_client_caps` requires with BC=0
        # (with BC=1 the namespaced form is honoured too):
        caps = {
            "display": {
                "desktop_size": (1024, 768),
                "refresh-rate": 60,
                "resize-events": True,
            },
        }
        self._test_mixin_class(make_display_manager, opts, caps, DisplayConnection)


class RefreshRateTest(unittest.TestCase):

    def setUp(self):
        from xpra.server.subsystem.display import DisplayManager
        from xpra.server.source.display import DisplayConnection
        server = AdHocStruct()
        server.hello_request_handlers = {}
        self.dm = DisplayManager(server)
        self.ss = DisplayConnection()
        self.ss.init_state()

    def test_client_refresh_rate(self):
        from xpra.util.parsing import adjust_monitor_refresh_rate
        monitors = {0: {"refresh-rate": 60000}, 1: {"refresh-rate": 120000}}
        for client_policy, expected in (("30", 30), ("50%", 30), ("20-50", 50), ("auto", 60)):
            for server_policy in ("", "auto", "AUTO", "none", "NONE"):
                with self.subTest(client_policy=client_policy, server_policy=server_policy):
                    self.dm.refresh_rate = server_policy
                    self.ss.parse_client_caps(typedict({"display": {
                        "refresh-rate": 60,
                        "monitors": adjust_monitor_refresh_rate(client_policy, monitors),
                    }}))
                    self.assertEqual(self.dm.get_client_refresh_rate(self.ss), expected)

    def test_server_policy_overrides_client(self):
        self.ss.set_monitors({0: {"refresh-rate": 60000, "refresh-rate.cooked": 15000}})
        for policy, expected in (("40", 40), ("50%", 30), ("20-50", 50)):
            with self.subTest(policy=policy):
                self.dm.refresh_rate = policy
                self.assertEqual(self.dm.get_client_refresh_rate(self.ss), expected)

    def test_raw_monitor_fallback(self):
        self.ss.set_monitors({
            0: {"refresh-rate": 120000, "refresh-rate.cooked": 60000},
            1: {"refresh-rate": 50000},
            2: {"refresh-rate": 75000, "refresh-rate.cooked": 0},
        })
        self.ss.vrefresh = 30
        self.assertEqual(self.dm.get_client_refresh_rate(self.ss), 50)

    def test_fallback_without_monitor_rates(self):
        self.ss.vrefresh = 75
        self.assertEqual(self.dm.get_client_refresh_rate(self.ss), 75)
        self.ss.vrefresh = -1
        self.assertEqual(self.dm.get_client_refresh_rate(self.ss), round(self.dm.DEFAULT_REFRESH_RATE / 1000))


class ShadowRefreshRateTest(unittest.TestCase):

    def test_fastest_client_is_used(self):
        # the clients share the same capture, a slow one must not slow down the others
        from unittest.mock import Mock, patch
        from xpra.server.shadow.display import ShadowDisplayManager
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        sources = []
        server = Mock(hello_request_handlers={}, subsystems={})
        dm = stubbable(ShadowDisplayManager)(server)
        dm.get_sources_by_type = lambda *_args: sources
        dm.idle_add = lambda fn, *args: fn(*args)

        def add_client(rate: int) -> DisplayConnection:
            ss = DisplayConnection()
            ss.init_state()
            ss.vrefresh = rate
            sources.append(ss)
            server.set_refresh_delay.reset_mock()
            self.assertEqual(dm.apply_refresh_rate(ss), rate)
            return ss

        add_client(20)
        server.set_refresh_delay.assert_called_once_with(50)
        fast = add_client(50)
        server.set_refresh_delay.assert_called_once_with(20)
        add_client(1)
        server.set_refresh_delay.assert_called_once_with(20)
        # recalculated when a client leaves:
        with patch.object(DisplayManager, "setup"):
            dm.setup()
        signal, callback = server.connect.call_args[0]
        self.assertEqual(signal, "client-exited")
        sources.remove(fast)
        server.set_refresh_delay.reset_mock()
        callback(server, fast)
        server.set_refresh_delay.assert_called_once_with(50)
        # nobody left, keep the current value:
        sources.clear()
        server.set_refresh_delay.reset_mock()
        callback(server, None)
        server.set_refresh_delay.assert_not_called()


class ConfigureDisplayTest(unittest.TestCase):

    def test_dpi_change(self):
        # a DPI change must not prevent the rest of the display configuration from being applied
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        opts = AdHocStruct()
        opts.dpi = 96
        opts.refresh_rate = "auto"
        opts.sharing = "auto"
        xsettings = Mock()
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {"xsettings": xsettings}
        server.calculate_desktops = Mock()
        ss = DisplayConnection()
        ss.init_state()
        ss.set_desktops = Mock()
        server.get_server_source = lambda _proto: ss
        dm = stubbable(DisplayManager)(server)
        dm.init(opts)
        dm.apply_refresh_rate = Mock()
        dm._process_configure(None, Packet("configure-display", {
            "dpi": {"x": 120, "y": 144},
            "desktop-names": ("one", "two"),
        }))
        self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (120, 144, 132))
        ss.set_desktops.assert_called_once_with(2, ("one", "two"))
        server.calculate_desktops.assert_called_once_with()
        dm.apply_refresh_rate.assert_called_once_with(ss)
        xsettings.update_all_server_settings.assert_called_once_with()

    def test_readonly_client(self):
        # a readonly client updates its own display attributes, but does not reconfigure the session
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        opts = AdHocStruct()
        opts.dpi = 96
        opts.refresh_rate = "auto"
        opts.sharing = "auto"
        xsettings = Mock()
        icc = Mock()
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {"xsettings": xsettings, "icc": icc}
        server.calculate_desktops = Mock()
        server.readonly = False
        ss = DisplayConnection()
        ss.init_state()
        ss.effective_readonly = Mock(return_value=True)
        ss.set_monitors = Mock()
        ss.set_desktops = Mock()
        server.get_server_source = lambda _proto: ss
        dm = stubbable(DisplayManager)(server)
        dm.init(opts)
        dm.apply_refresh_rate = Mock()
        dm._apply_desktop_size = Mock()
        dm.apply_dpi = Mock()
        dpi = dm.xdpi, dm.ydpi
        packet = Packet("configure-display", {
            "desktop-size": (1920, 1080),
            "vrefresh": 50,
            "monitors": {0: {"geometry": (0, 0, 1920, 1080)}},
            "dpi": {"x": 120, "y": 144},
            "desktop-names": ("one", "two"),
            "icc": {"global": {"data": make_icc_profile()}},
        })
        dm._process_configure("proto", packet)
        self.assertEqual(ss.desktop_size, (1920, 1080))
        self.assertEqual(ss.vrefresh, 50)
        ss.set_monitors.assert_called_once()
        dm.apply_refresh_rate.assert_called_once_with(ss)
        self.assertEqual((dm.xdpi, dm.ydpi), dpi)
        for mock in (dm._apply_desktop_size, dm.apply_dpi, ss.set_desktops, server.calculate_desktops,
                     icc.process_icc, xsettings.update_all_server_settings):
            mock.assert_not_called()
        # the same packet reconfigures the session once the client is no longer readonly:
        ss.effective_readonly.return_value = False
        dm._process_configure("proto", packet)
        dm._apply_desktop_size.assert_called_once_with(ss, 1920, 1080)
        dm.apply_dpi.assert_called_once_with()
        server.calculate_desktops.assert_called_once_with()
        icc.process_icc.assert_called_once()
        xsettings.update_all_server_settings.assert_called_once_with()

    def test_invalid_desktop_size(self):
        # must be ignored, whether it comes from the `hello` packet or from `display-configure`:
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        server.readonly = False
        ss = DisplayConnection()
        ss.init_state()
        ss.effective_readonly = lambda: False
        server.get_server_source = lambda _proto: ss
        dm = stubbable(DisplayManager)(server)
        dm.apply_refresh_rate = Mock()
        dm._apply_desktop_size = Mock()
        for size in ((1, 1), (32767, 32767)):
            ss.parse_client_caps(typedict({"display": {"desktop_size": size}}))
            self.assertEqual(ss.desktop_size, size)
            ss.desktop_size = (0, 0)
            dm._process_configure("proto", Packet("display-configure", {"desktop-size": size}))
            self.assertEqual(ss.desktop_size, size)
            dm._apply_desktop_size.assert_called_once_with(ss, *size)
            dm._apply_desktop_size.reset_mock()
        for size in ((3000000000, 1), (1, 3000000000), (32768, 1), (1, 32768), (-1, 1080), (1920, -1), (0, 1080), (1920, 0), (0, 0)):
            with self.subTest(size=size):
                ss.parse_client_caps(typedict({"display": {"desktop_size": size}}))
                self.assertEqual(ss.desktop_size, (0, 0))
                # the previous size is kept, and the other attributes are still used:
                ss.desktop_size = (1920, 1080)
                ss.vrefresh = -1
                dm._apply_desktop_size.reset_mock()
                dm._process_configure("proto", Packet("display-configure", {"desktop-size": size, "vrefresh": 50}))
                self.assertEqual(ss.desktop_size, (1920, 1080))
                self.assertEqual(ss.vrefresh, 50)
                dm._apply_desktop_size.assert_not_called()

    def test_invalid_unscaled_size(self):
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        ss = DisplayConnection()
        ss.init_state()
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        server.get_server_source = lambda _proto: ss
        dm = stubbable(DisplayManager)(server)
        dm.apply_refresh_rate = Mock()
        for size in ((3840, 2160), ("9" * 70, "9" * 70), (-1, 1080)):
            dm._process_configure("proto", Packet("display-configure", {"desktop-size-unscaled": size}))
            self.assertEqual(ss.desktop_size_unscaled, (3840, 2160))

    def test_resize_uses_the_largest_size(self):
        # a client must not shrink the display of the others:
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        sources = []
        for size in ((3840, 1080), (1920, 1080)):
            ss = DisplayConnection()
            ss.init_state()
            ss.desktop_size = size
            sources.append(ss)
        server = Mock(hello_request_handlers={}, subsystems={}, readonly=False)
        server.get_server_source = lambda _proto: sources[1]
        server.set_screen_size = Mock(side_effect=lambda w, h: (w, h))
        dm = stubbable(DisplayManager)(server)
        dm.apply_refresh_rate = Mock()
        dm.get_sources_by_type = lambda *_args: sources
        for size, expected in (
                ((1280, 1024), (3840, 1080)),
                ((1920, 1200), (3840, 1200)),
                ((4096, 2160), (4096, 2160)),
        ):
            with self.subTest(size=size):
                server.set_screen_size.reset_mock()
                dm._process_configure("proto", Packet("display-configure", {"desktop-size": size}))
                server.set_screen_size.assert_called_once_with(*expected)
                server.set_desktop_geometry.assert_called_with(*expected)
        # the size of the clients that have left is not used:
        sources.pop(0)
        server.get_server_source = lambda _proto: sources[0]
        server.set_screen_size.reset_mock()
        dm._process_configure("proto", Packet("display-configure", {"desktop-size": (1280, 1024)}))
        server.set_screen_size.assert_called_once_with(1280, 1024)

    def test_invalid_icc_is_rejected_before_display_changes(self):
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {"icc": Mock()}
        ss = DisplayConnection()
        ss.init_state()
        server.get_server_source = lambda _proto: ss
        dm = stubbable(DisplayManager)(server)
        dm.apply_refresh_rate = Mock()
        with self.assertRaises(ValueError):
            dm._process_configure("proto", Packet("configure-display", {
                "desktop-size": (1920, 1080),
                "icc": {"global": {"data": b"not-an-icc-profile"}},
            }))
        self.assertEqual(ss.desktop_size, (0, 0))
        dm.apply_refresh_rate.assert_not_called()
        server.subsystems["icc"].process_icc.assert_not_called()

    def test_invalid_dpi(self):
        # must be ignored, whether it comes from the `hello` packet or from `display-configure`:
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        ss = DisplayConnection()
        ss.init_state()
        server.get_server_source = lambda _proto: ss
        dm = stubbable(DisplayManager)(server)
        dm.get_sources_by_type = lambda *_args: ()
        dm.apply_refresh_rate = Mock()
        dm.apply_dpi = Mock()
        dm.add_new_client(ss, typedict({"display": {"dpi": {"": 132, "x": 120, "y": 144}}}))
        self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (120, 144, 132))
        for value in (-1, 10001, 2**64, 10**30):
            with self.subTest(value=value):
                dm.add_new_client(ss, typedict({"display": {"dpi": {"": value, "x": value, "y": value}}}))
                self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (120, 144, 0))
                dm._process_configure("proto", Packet("display-configure", {"dpi": {"x": value, "y": 96}}))
                self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (120, 144, 0))
                dm.apply_dpi.assert_not_called()

    def test_dpi_is_applied_before_resizing(self):
        # the new DPI is used for the physical dimensions of the resized display,
        # and must also be applied when the display is not resized
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        opts = AdHocStruct()
        opts.dpi = 96
        opts.refresh_rate = "auto"
        opts.sharing = "auto"
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        ss = DisplayConnection()
        ss.init_state()
        server.get_server_source = lambda _proto: ss
        dm = stubbable(DisplayManager)(server)
        dm.init(opts)
        dm.apply_refresh_rate = Mock()
        dpi_used = []
        dm._apply_desktop_size = lambda *_args: dpi_used.append(("resize", dm.xdpi, dm.ydpi))
        dm.apply_dpi = lambda: dpi_used.append(("apply", dm.xdpi, dm.ydpi))
        dm._process_configure(None, Packet("configure-display", {
            "desktop-size": (1920, 1080),
            "dpi": {"x": 120, "y": 144},
        }))
        self.assertEqual(dpi_used, [("resize", 120, 144), ("apply", 120, 144)])
        # DPI only:
        dpi_used.clear()
        dm._process_configure(None, Packet("configure-display", {"dpi": {"x": 96, "y": 96}}))
        self.assertEqual(dpi_used, [("apply", 96, 96)])
        # unchanged DPI:
        dpi_used.clear()
        dm._process_configure(None, Packet("configure-display", {"dpi": {"x": 96, "y": 96}}))
        self.assertEqual(dpi_used, [])

    def test_update_dpi(self):
        # ie: from dbus `SetDPI`, the new value must be used for the xsettings
        from unittest.mock import Mock
        from xpra.server.subsystem.display import DisplayManager
        opts = AdHocStruct()
        opts.dpi = 96
        opts.refresh_rate = "auto"
        opts.sharing = "auto"
        xsettings = Mock()
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {"xsettings": xsettings}
        dm = stubbable(DisplayManager)(server)
        dm.init(opts)
        dm.apply_dpi = Mock()
        dm.update_dpi(120, 144)
        self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (120, 144, 132))
        dm.apply_dpi.assert_called_once_with()
        xsettings.update_all_server_settings.assert_called_once_with()

    def test_x11_apply_dpi(self):
        # the physical dimensions of the display must match the new DPI:
        from unittest.mock import Mock, patch
        try:
            from xpra.x11.subsystem import display
        except ImportError as e:
            raise unittest.SkipTest(f"x11 display subsystem is not available: {e}") from None
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        server.set_dpi = Mock()
        # without randr, so that we don't need an X11 display:
        dm = stubbable(display.X11DisplayManager)(server)
        self.assertFalse(dm.randr)
        with patch.object(display, "get_root_size", return_value=(1920, 1080)):
            dm.update_dpi(120, 144)
        server.set_dpi.assert_called_once_with(120, 144)

    def test_shadow_apply_dpi(self):
        # shadow servers must not modify the display they are shadowing:
        from unittest.mock import Mock, patch
        try:
            from xpra.x11.shadow.display import X11ShadowDisplayManager
            from xpra.x11.subsystem import display
        except ImportError as e:
            raise unittest.SkipTest(f"x11 shadow display subsystem is not available: {e}") from None
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        server.set_dpi = Mock()
        dm = stubbable(X11ShadowDisplayManager)(server)
        with patch.object(display, "get_root_size", return_value=(1920, 1080)):
            dm.update_dpi(120, 144)
        self.assertEqual(dm.dpi, 132)
        server.set_dpi.assert_not_called()


class ReadonlyClientTest(unittest.TestCase):
    """ readonly clients must not configure the session when they connect """

    def make_display(self, dm_class, **kwargs):
        from unittest.mock import Mock
        sources = []
        server = Mock(hello_request_handlers={}, subsystems={}, readonly=False)
        server.set_screen_size = lambda w, h: (w, h)
        dm = stubbable(dm_class)(server)
        dm.get_sources_by_type = lambda _type, exclude=None: [ss for ss in sources if ss != exclude]
        for k, v in kwargs.items():
            setattr(dm, k, v)
        return dm, sources

    def make_source(self, size: tuple[int, int], readonly: bool, dpi: int = 96):
        from xpra.server.source.display import DisplayConnection
        ss = DisplayConnection()
        ss.init_state()
        ss.counter = 1
        ss.uuid = f"{size}"
        ss.effective_readonly = lambda: readonly
        caps = typedict({"display": {
            "desktop_size": size,
            "monitors": {0: {"geometry": (0, 0) + size, "workarea": (0, 0) + size}},
            "dpi": {"": dpi, "x": dpi, "y": dpi},
            "antialias": {"enabled": True},
        }})
        ss.parse_client_caps(caps)
        return ss, caps

    def test_hello(self):
        from unittest.mock import Mock
        from xpra.server.subsystem.display import DisplayManager
        dm, sources = self.make_display(DisplayManager, get_display_size=lambda: (1024, 768))
        dm.configure_best_screen_size = Mock(return_value=(1280, 1024))
        viewer, caps = self.make_source((3840, 2160), True, 192)
        sources.append(viewer)
        dm.parse_hello(viewer, caps)
        dm.add_new_client(viewer, caps)
        dm.configure_best_screen_size.assert_not_called()
        for method in ("calculate_desktops", "set_desktop_geometry", "set_workarea", "set_workareas"):
            getattr(dm.server, method).assert_not_called()
        self.assertEqual(viewer.desktop_size_server, (1024, 768))
        self.assertEqual((dm.dpi, dm.xdpi, dm.ydpi, dm.antialias), (0, 0, 0, {}))
        # the first client which is not readonly is used, even if it isn't the first one to connect:
        owner, caps = self.make_source((1280, 1024), False, 120)
        sources.append(owner)
        dm.parse_hello(owner, caps)
        dm.add_new_client(owner, caps)
        dm.configure_best_screen_size.assert_called_once_with()
        dm.server.set_desktop_geometry.assert_called_once_with(1024, 768)
        self.assertEqual((dm.dpi, dm.xdpi, dm.ydpi, dm.antialias), (120, 120, 120, {"enabled": True}))
        # and its settings are preserved when another viewer connects:
        viewer, caps = self.make_source((800, 600), True, 192)
        sources.append(viewer)
        dm.parse_hello(viewer, caps)
        dm.add_new_client(viewer, caps)
        dm.configure_best_screen_size.assert_called_once_with()
        self.assertEqual((dm.dpi, dm.xdpi, dm.ydpi, dm.antialias), (120, 120, 120, {"enabled": True}))

    def test_combine_includes_readonly_clients(self):
        from unittest.mock import Mock
        from xpra.server.subsystem.display import DisplayManager
        dm, sources = self.make_display(DisplayManager, sharing_layout="combine")
        dm.configure_best_screen_size = Mock(return_value=(1280, 1024))
        viewer, caps = self.make_source((1280, 1024), True)
        sources.append(viewer)
        dm.parse_hello(viewer, caps)
        dm.configure_best_screen_size.assert_called_once_with()

    def test_workarea(self):
        from xpra.server.subsystem.display import DisplayManager
        dm, sources = self.make_display(DisplayManager)
        sources += [self.make_source((800, 600), True)[0], self.make_source((1920, 1080), False)[0]]
        dm.calculate_workarea(1920, 1080)
        workarea = dm.server.set_workarea.call_args[0][0]
        self.assertEqual((workarea.x, workarea.y, workarea.width, workarea.height), (0, 0, 1920, 1080))
        dm.server.set_workareas.assert_called_once_with([(0, 0, 1920, 1080)])

    def test_resize(self):
        from unittest.mock import Mock
        from xpra.server.subsystem.display import DisplayManager
        dm, sources = self.make_display(DisplayManager)
        dm.server.set_screen_size = Mock(return_value=(1920, 1080))
        sources += [self.make_source((3840, 2160), True)[0], self.make_source((1920, 1080), False)[0]]
        dm._apply_desktop_size(sources[1], 1920, 1080)
        dm.server.set_screen_size.assert_called_once_with(1920, 1080)

    def test_unsupported_size(self):
        # the desktop must fit in the display, even if its size could not be changed:
        from unittest.mock import Mock
        from xpra.server.subsystem.display import DisplayManager
        for display, expected in (
                ((1280, 1024), (1280, 1024)),
                ((4096, 1024), (1920, 1024)),
                ((4096, 2160), (1920, 1080)),
                (None, (1920, 1080)),
        ):
            with self.subTest(display=display):
                dm, sources = self.make_display(DisplayManager, get_max_screen_size=lambda: (8192, 4096))
                dm.apply_refresh_rate = Mock()
                dm.server.set_screen_size = Mock(return_value=display)
                ss = self.make_source((1920, 1080), False)[0]
                sources.append(ss)
                dm._apply_desktop_size(ss, 1920, 1080)
                dm.server.set_desktop_geometry.assert_called_once_with(*expected)
                if display:
                    dm.server.set_desktop_geometry.reset_mock()
                    dm.configure_best_screen_size = lambda: display
                    self.assertEqual(dm.parse_screen_info(ss), expected)
                    dm.server.set_desktop_geometry.assert_called_once_with(*expected)

    def test_x11_screen_size(self):
        from unittest.mock import patch
        try:
            from xpra.x11.subsystem import display
        except ImportError as e:
            raise unittest.SkipTest(f"x11 display subsystem is not available: {e}") from None
        dm, sources = self.make_display(display.X11DisplayManager, randr=True)
        with patch.object(display, "get_root_size", return_value=(1024, 768)):
            sources.append(self.make_source((3840, 2160), True)[0])
            self.assertEqual(dm.configure_best_screen_size(), (1024, 768))
            sources.append(self.make_source((1920, 1080), False)[0])
            self.assertEqual(dm.configure_best_screen_size(), (1920, 1080))

    def test_desktop_screen_size(self):
        # a desktop server uses the size of the first client which is not readonly:
        from unittest.mock import patch
        try:
            from xpra.x11.desktop import display
        except ImportError as e:
            raise unittest.SkipTest(f"x11 desktop display subsystem is not available: {e}") from None
        dm, sources = self.make_display(display.XpraDesktopDisplayManager, randr=True)
        dm.set_screen_size = lambda w, h: (w, h)
        for size, readonly, expected in (
                ((3840, 2160), True, (1024, 768)),
                ((1920, 1080), False, (1920, 1080)),
                ((1280, 1024), False, (1024, 768)),
        ):
            ss = self.make_source(size, readonly)[0]
            ss.desktop_mode_size = size
            sources.append(ss)
            with patch.object(display, "get_root_size", return_value=(1024, 768)):
                self.assertEqual(dm.configure_best_screen_size(), expected)

    def test_desktop_client_resize(self):
        # the virtual display of a desktop server does not follow the client's display:
        from unittest.mock import Mock
        from xpra.net.common import Packet
        try:
            from xpra.x11.desktop.display import XpraDesktopDisplayManager
        except ImportError as e:
            raise unittest.SkipTest(f"x11 desktop display subsystem is not available: {e}") from None
        dm, sources = self.make_display(XpraDesktopDisplayManager, randr=True)
        dm.apply_dpi = Mock()
        dm.server.set_screen_size = Mock()
        ss = self.make_source((1920, 1080), False)[0]
        sources.append(ss)
        dm.get_server_source = lambda *_args: ss
        dm.is_readonly = lambda _proto: False
        dm._process_configure(None, Packet("display-configure", {"desktop-size": (2560, 1440)}))
        self.assertEqual(ss.desktop_size, (2560, 1440))
        dm.server.set_screen_size.assert_not_called()

    def test_desktop_initial_resolution(self):
        # only monitor servers can use more than one resolution:
        from unittest.mock import patch
        try:
            from xpra.x11.desktop import display
            from xpra.x11.subsystem.display import X11DisplayManager
        except ImportError as e:
            raise unittest.SkipTest(f"x11 desktop display subsystem is not available: {e}") from None
        one = ((1920, 1080, 60), )
        two = one + ((1280, 1024, 60), )
        for cls, resolutions, expected in (
                (display.XpraDesktopDisplayManager, (), ()),
                (display.XpraDesktopDisplayManager, one, one),
                (display.XpraDesktopDisplayManager, two, one),
                (display.XpraMonitorDisplayManager, two, two),
        ):
            with self.subTest(cls=cls.__name__, resolutions=resolutions):
                dm, _ = self.make_display(cls, initial_resolutions=resolutions)
                with patch.object(X11DisplayManager, "set_initial_resolution") as set_resolution, \
                        patch.object(display, "screenlog"):
                    dm.set_initial_resolution()
                set_resolution.assert_called_once_with()
                self.assertEqual(dm.initial_resolutions, expected)

    def test_monitor_server_layout(self):
        # only follows the layout of a single `desktop-fullscreen` client:
        from unittest.mock import Mock, patch
        try:
            from xpra.x11.desktop import display
        except ImportError as e:
            raise unittest.SkipTest(f"x11 desktop display subsystem is not available: {e}") from None
        for fullscreen, others, mirrored in (
                (True, (), True),
                (False, (), False),
                (True, (True, ), True),
                (True, (False, ), False),
        ):
            with self.subTest(fullscreen=fullscreen, others=others):
                dm, sources = self.make_display(display.XpraMonitorDisplayManager, randr=True)
                dm.server.mirror_monitors = Mock()
                dm.server.set_screen_size = Mock()
                sources += [self.make_source((800, 600), readonly)[0] for readonly in others]
                ss = self.make_source((1920, 1080), False)[0]
                ss.desktop_fullscreen = fullscreen
                ss.set_monitors({0: {"geometry": (0, 0, 1920, 1080)}, 1: {"name": "no geometry"}})
                sources.append(ss)
                with patch.object(display, "get_root_size", return_value=(1024, 768)):
                    self.assertEqual(dm.configure_best_screen_size(), (1024, 768))
                    dm._apply_desktop_size(ss, 1920, 1080)
                self.assertEqual(dm.server.mirror_monitors.call_count, 2 * int(mirrored))
                if mirrored:
                    monitors = dm.server.mirror_monitors.call_args.args[0]
                    self.assertEqual({i: monitor["geometry"] for i, monitor in monitors.items()}, {0: (0, 0, 1920, 1080)})
                dm.server.set_screen_size.assert_not_called()


class X11ResizeTest(unittest.TestCase):

    def make_display(self):
        from unittest.mock import Mock
        try:
            from xpra.x11.bindings.randr import RandRBindings  # noqa: F401
            from xpra.x11.subsystem import display
        except ImportError as e:
            raise unittest.SkipTest(f"x11 display subsystem is not available: {e}") from None
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        server.set_dpi = Mock()
        dm = stubbable(display.X11DisplayManager)(server)
        dm.randr = True
        return display, dm

    def test_dpi_from_monitors_is_never_zero(self):
        # valid monitor data, but the vertical DPI is less than 0.5:
        from unittest.mock import patch
        from xpra.util.parsing import validated_monitor_data
        display, dm = self.make_display()
        ss = AdHocStruct()
        ss.monitors = validated_monitor_data({0: {"geometry": (0, 0, 32768, 196), "width-mm": 10000, "height-mm": 10000}})
        dm.get_best_screen_size = lambda *_args: (1024, 768)
        with patch.object(display, "get_root_size", return_value=(1024, 768)), \
                patch.object(display, "DUMMY_WIDTH_HEIGHT_MM", False), \
                patch.object(dm, "get_sources_by_type", return_value=[ss]):
            self.assertEqual(dm.set_screen_size(1920, 1080), (1024, 768))
        dm.server.set_dpi.assert_called_once_with(83, 1)

    def test_best_resolution(self):
        _, dm = self.make_display()
        dm.randr_exact_size = False
        sizes = [(4096, 2304), (2560, 1440), (1600, 1440), (1920, 1080), (1024, 768)]
        dm.get_all_screen_sizes = lambda: sizes
        for desired, expected in (
                ((1920, 1080), (1920, 1080)),
                # large enough, even if other sizes have a more similar number of pixels:
                ((1920, 1200), (2560, 1440)),
                ((800, 600), (1024, 768)),
                # nothing is large enough:
                ((1000, 3000), (2560, 1440)),
                ((8192, 4096), (4096, 2304)),
        ):
            with self.subTest(desired=desired):
                self.assertEqual(dm.get_best_screen_size(*desired), expected)

    def test_refused_resolution(self):
        # the X11 error is only raised when the `xsync` context exits
        from contextlib import contextmanager
        from unittest.mock import patch
        from xpra.x11.error import XError
        display, dm = self.make_display()
        dm.randr_exact_size = True
        refused = True

        @contextmanager
        def xsync():
            yield
            if refused:
                raise XError("BadMatch")

        with patch("xpra.x11.bindings.randr.RandRBindings") as bindings, \
                patch.object(display, "xsync", xsync()), patch("time.sleep"):
            bindings.return_value.get_xrr_screen_sizes.return_value = [(8192, 4096), (1920, 1080)]
            bindings.return_value.add_screen_size.return_value = 1
            self.assertEqual(dm.get_best_screen_size(11520, 2160), (8192, 4096))
            self.assertEqual(dm.randr_sizes_added, [])
            refused = False
            with patch.object(display, "xsync", xsync()):
                self.assertEqual(dm.get_best_screen_size(3840, 2160), (3840, 2160))
            self.assertEqual(dm.randr_sizes_added, [(3840, 2160)])


class SharingLayoutTest(unittest.TestCase):

    def test_unsupported_layout_is_disabled(self):
        # only the seamless X11 servers can give each client its own area of the display,
        # everything else must fall back to sharing it as `sharing=yes` would
        from xpra.server.subsystem.display import DisplayManager
        opts = AdHocStruct()
        opts.dpi = 96
        opts.refresh_rate = "auto"
        opts.sharing = "combine"
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.session_type = "test"
        dm = stubbable(DisplayManager)(server)
        dm.init(opts)
        self.assertEqual(dm.sharing_layout, "combine")
        self.assertFalse(DisplayManager.SHARING_LAYOUT_SUPPORTED)
        dm.disable_sharing_layout("testing")
        self.assertEqual(dm.sharing_layout, "")

    def test_no_layout(self):
        from xpra.server.subsystem.display import DisplayManager
        opts = AdHocStruct()
        opts.dpi = 96
        opts.refresh_rate = "auto"
        server = AdHocStruct()
        server.hello_request_handlers = {}
        for sharing in ("yes", "no", "auto", "sync"):
            with self.subTest(sharing=sharing):
                opts.sharing = sharing
                dm = stubbable(DisplayManager)(server)
                dm.init(opts)
                self.assertEqual(dm.sharing_layout, "")

    def test_combine_skips_absolute_clients(self):
        # a client that does not send monitor relative coordinates cannot be given an area,
        # it is left out of the combined layout and sees the whole display instead:
        from unittest.mock import patch
        try:
            from xpra.x11.subsystem import display
        except ImportError as e:
            raise unittest.SkipTest(f"x11 display subsystem is not available: {e}") from None
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        dm = stubbable(display.X11DisplayManager)(server)

        def source(counter: int, monitor_relative: bool, w: int, h: int) -> AdHocStruct:
            ss = AdHocStruct()
            ss.counter = counter
            ss.uuid = f"uuid{counter}"
            ss.monitor_relative = monitor_relative
            ss.desktop_size = (w, h)
            ss.get_normalized_monitor_definitions = lambda: {0: {"geometry": (0, 0, w, h)}}
            return ss

        sources = [source(1, True, 1920, 1080), source(2, False, 2560, 1440), source(3, True, 1280, 1024)]
        with patch.object(dm, "get_sources_by_type", return_value=sources):
            combined, layouts = dm.get_client_monitor_layouts()
        self.assertEqual([ss.counter for ss in combined], [1, 3])
        self.assertEqual([layout[0]["geometry"] for layout in layouts], [(0, 0, 1920, 1080), (0, 0, 1280, 1024)])


class HelloImageRequestTest(unittest.TestCase):

    def make_display(self):
        from unittest.mock import Mock
        from xpra.server.subsystem.display import DisplayManager
        network = Mock()
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {"network": network}
        dm = stubbable(DisplayManager)(server)
        return dm, network

    def test_image_sent(self):
        from unittest.mock import Mock
        for request in ("screenshot", "icon"):
            with self.subTest(request=request):
                dm, network = self.make_display()
                packet = ("display-" + request, 1, 1, "png", 0, b"image")
                setattr(dm, f"do_make_{request}_packet", lambda p=packet: p)
                proto = Mock()
                self.assertTrue(dm.server.hello_request_handlers[request](proto, typedict()))
                proto.send_now.assert_called_once_with(packet)
                network.send_disconnect.assert_not_called()

    def test_no_image(self):
        # the client must be told, not left waiting for an image that never comes:
        from unittest.mock import Mock
        from xpra.net.constants import ConnectionMessage
        for request in ("screenshot", "icon"):
            with self.subTest(request=request):
                dm, network = self.make_display()
                setattr(dm, f"do_make_{request}_packet", lambda: None)
                proto = Mock()
                self.assertTrue(dm.server.hello_request_handlers[request](proto, typedict()))
                proto.send_now.assert_not_called()
                network.send_disconnect.assert_called_once_with(proto, ConnectionMessage.SERVER_ERROR,
                                                                f"{request} failed")


def main():
    unittest.main()


if __name__ == '__main__':
    main()
