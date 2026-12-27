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
        ss = Mock()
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
        ss = Mock()
        ss.effective_readonly.return_value = True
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
            "icc": {"global": {"data": b"icc"}},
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
                for caps in ({"display": {"dpi": {"": value, "x": value, "y": value}}}, {"dpi": value}):
                    dm.add_new_client(ss, typedict(caps))
                    self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (120, 144, 0))
                for attrs in ({"dpi": {"x": value, "y": 96}}, {"dpi.x": 96, "dpi.y": value}, {"dpi": value}):
                    dm._process_configure("proto", Packet("display-configure", attrs))
                    self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (120, 144, 0))
        dm.apply_dpi.assert_not_called()

        dm.add_new_client(ss, typedict({"dpi": 10000}))
        self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (10000, 10000, 10000))
        dm._process_configure("proto", Packet("display-configure", {"dpi": 96, "dpi.y": 144}))
        self.assertEqual((dm.xdpi, dm.ydpi, dm.dpi), (96, 144, 120))
        dm.apply_dpi.assert_called_once_with()

    def test_invalid_desktop_sizes(self):
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        ss = DisplayConnection()
        ss.init_state()
        server = Mock(hello_request_handlers={}, subsystems={}, readonly=False)
        server.get_server_source = lambda _proto: ss
        dm = stubbable(DisplayManager)(server)
        dm.apply_refresh_rate = Mock()
        dm._apply_desktop_size = Mock()
        for size in ((3840, 2160), (32768, 2160), (-1, 1080)):
            with self.subTest(size=size):
                dm._process_configure("proto", Packet("display-configure", {"desktop-size": size, "desktop-size-unscaled": size}))
                self.assertEqual(ss.desktop_size, (3840, 2160))
                self.assertEqual(ss.desktop_size_unscaled, (3840, 2160))
        dm._apply_desktop_size.assert_called_once_with(ss, 3840, 2160)

    def test_desktop_client_resize(self):
        # the virtual display of a desktop server does not follow the client's display:
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        try:
            from xpra.x11.desktop.display import XpraDesktopDisplayManager
        except ImportError as e:
            raise unittest.SkipTest(f"x11 desktop display subsystem is not available: {e}") from None
        ss = DisplayConnection()
        ss.init_state()
        ss.desktop_size = (1920, 1080)
        server = Mock(hello_request_handlers={}, subsystems={}, readonly=False)
        server.get_server_source = lambda _proto: ss
        server.set_screen_size.return_value = (2560, 1440)
        dm = stubbable(XpraDesktopDisplayManager)(server)
        dm.randr = True
        dm.get_sources_by_type = lambda *_args: (ss,)
        dm._process_configure("proto", Packet("display-configure", {"desktop-size": (2560, 1440)}))
        self.assertEqual(ss.desktop_size, (2560, 1440))
        server.set_screen_size.assert_not_called()

    def test_monitor_server_layout(self):
        from unittest.mock import Mock, patch
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        try:
            from xpra.x11.desktop import display
        except ImportError as e:
            raise unittest.SkipTest(f"x11 desktop display subsystem is not available: {e}") from None

        def make_source(readonly):
            ss = DisplayConnection()
            ss.init_state()
            ss.effective_readonly = lambda: readonly
            return ss

        for randr, fullscreen, readonly, others, mirrored in (
                (True, True, False, (), True),
                (True, False, False, (), False),
                (True, True, False, (True, ), True),
                (True, True, False, (False, ), False),
                (True, True, True, (), False),
                (True, True, True, (False, ), False),
                (False, True, False, (), False),
        ):
            with self.subTest(randr=randr, fullscreen=fullscreen, readonly=readonly, others=others):
                ss = make_source(readonly)
                ss.desktop_fullscreen = fullscreen
                monitors = {0: {"geometry": (0, 0, 1920, 1080)}, 1: {"name": "no geometry"}}
                ss.set_monitors(monitors)
                sources = (ss, *(make_source(other_readonly) for other_readonly in others))
                if readonly and others:
                    sources[-1].desktop_fullscreen = True
                    sources[-1].set_monitors(monitors)
                server = Mock(hello_request_handlers={}, subsystems={}, readonly=False)
                server.get_server_source.return_value = ss
                dm = stubbable(display.XpraMonitorDisplayManager)(server)
                dm.randr = randr
                dm.get_sources_by_type = lambda *_args: sources
                dm.get_max_screen_size = lambda: (8192, 8192)
                dm.set_screen_size = Mock()
                with patch.object(display, "get_root_size", return_value=(1024, 768)):
                    self.assertEqual(dm.parse_hello(ss, typedict()), "")
                    self.assertEqual(ss.desktop_size_server, (1024, 768))
                    self.assertEqual(server.mirror_monitors.call_count, int(mirrored))
                    updated = {0: {"geometry": (0, 0, 1600, 900)}, 1: monitors[1]}
                    dm._process_configure("proto", Packet("display-configure", {"desktop-size": (1600, 900), "monitors": updated}))
                self.assertEqual(server.mirror_monitors.call_count, 2 * int(mirrored))
                if mirrored:
                    applied = [{i: monitor["geometry"] for i, monitor in call.args[0].items()}
                               for call in server.mirror_monitors.call_args_list]
                    self.assertEqual(applied, [{0: (0, 0, 1920, 1080)}, {0: (0, 0, 1600, 900)}])
                dm.set_screen_size.assert_not_called()
                server.set_screen_size.assert_not_called()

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

    def test_unsupported_size(self):
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.display import DisplayConnection
        from xpra.server.subsystem.display import DisplayManager
        requested = (1920, 1080)
        for applied, expected in (
                ((1280, 1024), (1280, 1024)),
                ((4096, 1024), (1920, 1024)),
                ((4096, 2160), (1920, 1080)),
                (None, (1920, 1080)),
        ):
            with self.subTest(applied=applied):
                ss = DisplayConnection()
                ss.init_state()
                server = Mock(hello_request_handlers={}, subsystems={}, readonly=False)
                server.get_server_source = lambda _proto: ss
                server.set_screen_size.return_value = applied
                dm = stubbable(DisplayManager)(server)
                dm.get_sources_by_type = lambda *_args: (ss,)
                dm.get_max_screen_size = lambda: (8192, 4096)
                dm.apply_refresh_rate = Mock()
                dm._process_configure("proto", Packet("display-configure", {"desktop-size": requested}))
                server.set_desktop_geometry.assert_called_once_with(*expected)
                if applied:
                    server.set_desktop_geometry.reset_mock()
                    dm.configure_best_screen_size = lambda: applied
                    self.assertEqual(dm.parse_screen_info(ss), expected)
                    server.set_desktop_geometry.assert_called_once_with(*expected)

    def test_dpi_is_applied_before_resizing(self):
        # the new DPI is used for the physical dimensions of the resized display,
        # and must also be applied when the display is not resized
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.subsystem.display import DisplayManager
        opts = AdHocStruct()
        opts.dpi = 96
        opts.refresh_rate = "auto"
        opts.sharing = "auto"
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.subsystems = {}
        ss = Mock()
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

    def test_dpi_from_screen_sizes_is_never_zero(self):
        from unittest.mock import patch
        display, dm = self.make_display()
        dm.get_best_screen_size = lambda *_args: (1024, 768)
        # A legacy screen with a vertical DPI below 0.5 exercises the rounding guard.
        ss = AdHocStruct()
        ss.screen_sizes = [("screen", 32768, 196, 10000, 10000, (), 0, 0, 32768, 196)]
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
        server = AdHocStruct()
        server.hello_request_handlers = {}
        server.send_disconnect = Mock()
        dm = stubbable(DisplayManager)(server)
        return dm, server

    def test_image_sent(self):
        from unittest.mock import Mock
        for request in ("screenshot", "icon"):
            with self.subTest(request=request):
                dm, server = self.make_display()
                packet = ("display-" + request, 1, 1, "png", 0, b"image")
                setattr(dm, f"do_make_{request}_packet", lambda p=packet: p)
                proto = Mock()
                self.assertTrue(dm.server.hello_request_handlers[request](proto, typedict()))
                proto.send_now.assert_called_once_with(packet)
                server.send_disconnect.assert_not_called()

    def test_no_image(self):
        # the client must be told, not left waiting for an image that never comes:
        from unittest.mock import Mock
        from xpra.net.constants import ConnectionMessage
        for request in ("screenshot", "icon"):
            with self.subTest(request=request):
                dm, server = self.make_display()
                setattr(dm, f"do_make_{request}_packet", lambda: None)
                proto = Mock()
                self.assertTrue(dm.server.hello_request_handlers[request](proto, typedict()))
                proto.send_now.assert_not_called()
                server.send_disconnect.assert_called_once_with(proto, ConnectionMessage.SERVER_ERROR,
                                                               f"{request} failed")


def main():
    unittest.main()


if __name__ == '__main__':
    main()
