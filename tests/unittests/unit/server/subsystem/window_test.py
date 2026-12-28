#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from time import monotonic
from unittest.mock import Mock, patch

from xpra.constants import MAX_WINDOW_SIZE
from xpra.net.common import Packet, BACKWARDS_COMPATIBLE
from xpra.net.packet_type import WINDOW_REFRESH
from xpra.util.objects import AdHocStruct, typedict
from unit.server.subsystem.servermixintest_util import ServerMixinTest
from unit.server.window.refresh_test_util import FakeClock, FakeScheduler
from unit.test_util import stubbable


class WebcamMixinTest(ServerMixinTest):

    def test_batch_delay_limits(self):
        from xpra.server.source.window import WindowsConnection
        from xpra.server.subsystem.window import WindowServer
        from xpra.server.window.batch_config import DamageBatchConfig

        batch = DamageBatchConfig()
        source = WindowsConnection()
        source.init_state()
        source.window_sources[1] = Mock(batch_config=batch)
        server = AdHocStruct()
        server.get_server_source = lambda _proto: source
        manager = WindowServer(server)
        manager._id_to_window[1] = Mock(is_managed=Mock(return_value=True))
        proto = object()

        keys = ("min_delay", "max_delay", "timeout_delay", "delay")
        for value, expected in ((-1, 0), (0, 0), (50, 50), (100000, 100000), (100001, 100000)):
            with self.subTest(value=value):
                options = {"refresh-now": False, "batch": dict.fromkeys(keys, value)}
                manager._process_refresh(proto, Packet(WINDOW_REFRESH, 1, 0, 100, options, {}))
                self.assertEqual([getattr(batch, key) for key in keys], [expected] * len(keys))

    def test_auto_refresh_control_uses_milliseconds(self):
        from xpra.server.subsystem.window import WindowServer

        window_server = stubbable(WindowServer)(self)
        sources = (Mock(), Mock())
        window_server._ws_from_args = Mock(return_value=sources)
        for seconds, milliseconds in ((0.5, 500), ("0.15", 150), (0, 0)):
            with self.subTest(seconds=seconds):
                result = window_server.control_command_auto_refresh(seconds, 1, 2)
                window_server._ws_from_args.assert_called_with(1, 2)
                for source in sources:
                    source.set_auto_refresh_delay.assert_called_once_with(milliseconds)
                    source.reset_mock()
                self.assertEqual(result, f"auto-refresh delay set to {milliseconds}ms for windows (1, 2)")

    def test_check_geometry(self):
        from xpra.server.subsystem.window import check_geometry

        self.assertEqual(check_geometry((-10, 20, 0, 100)), (-10, 20, 0, 100))
        self.assertEqual(check_geometry((0, 0, 2**20, 100)), (0, 0, MAX_WINDOW_SIZE, 100))
        self.assertEqual(check_geometry((0, 0, 100, MAX_WINDOW_SIZE + 1)), (0, 0, 100, MAX_WINDOW_SIZE))
        self.assertEqual(check_geometry((-10, 20, 0, 100), 1), (-10, 20, 1, 100))
        for geometry in ((0, 0, -1, 100), (0, 0, 100, -1)):
            with self.subTest(geometry=geometry), self.assertRaises(ValueError):
                check_geometry(geometry)

    def test_size_constraints(self):
        # the readonly clients must not change the size of the session's windows
        from xpra.server.subsystem.window import WindowServer

        def source(readonly: bool, min_size: tuple[int, int], max_size: tuple[int, int]) -> Mock:
            ss = Mock(window_min_size=min_size, window_max_size=max_size)
            ss.effective_readonly.return_value = readonly
            return ss

        server = AdHocStruct()
        server.subsystems = {}
        manager = stubbable(WindowServer)(server)
        manager.window_min_size = 10, 20
        manager.window_max_size = 4000, 3000
        manager.update_size_constraints = Mock()
        viewer = source(True, (900, 700), (60, 50))
        owner = source(False, (120, 1), (2000, 0))
        for sources, expected in (
                ((viewer, ), (10, 20, 4000, 3000)),
                ((viewer, owner), (120, 20, 2000, 3000)),
                ((owner, viewer), (120, 20, 2000, 3000)),
        ):
            manager.window_sources = lambda s=sources: s
            manager.update_size_constraints.reset_mock()
            manager.add_new_client(sources[-1], typedict())
            manager.update_size_constraints.assert_called_once_with(*expected)

    def test_x11_configure_modifiers(self):
        from xpra.x11.desktop.window import DesktopWindowServer
        from xpra.x11.subsystem.window import SeamlessWindowServer

        cases = (
            ({"modifiers": ["shift"]}, {}, ("shift",)),
            ({}, {"modifiers": ["control"]}, ("control",)),
            ({"modifiers": ["shift"]}, {"modifiers": ["control"]}, ("shift",)),
            ({"modifiers": []}, {"modifiers": ["control"]}, ()),
            ({"modifiers": []}, {}, ()),
            ({}, {"modifiers": []}, ()),
            ({}, {}, None),
        )
        for manager_class in (SeamlessWindowServer, DesktopWindowServer):
            source = Mock(uuid="driver")
            source.effective_readonly.return_value = False
            source.is_window_hidden.return_value = False
            pointer = Mock()
            pointer.may_move_pointer.return_value = True
            server = AdHocStruct()
            server.ui_driver = source.uuid
            server.get_server_source = lambda _proto: source
            server.subsystems = {"pointer": pointer}
            manager = manager_class(server)
            window = Mock()
            window.is_OR.return_value = False
            window.is_tray.return_value = False
            manager._id_to_window[1] = window
            for focused, readonly, pointer_moved in (
                    (True, False, True), (False, False, True), (True, True, True), (True, False, False),
            ):
                server.readonly = readonly
                if manager_class is SeamlessWindowServer:
                    manager._has_focus = 1 if focused else 2
                pointer.process_configure_pointer.return_value = (10, 20) if pointer_moved else None
                for config_modifiers, pointer_modifiers, expected in cases:
                    with self.subTest(manager=manager_class.__name__, config=config_modifiers, pointer=pointer_modifiers,
                                      focused=focused, readonly=readonly, pointer_moved=pointer_moved):
                        pointer.reset_mock()
                        config = {
                            "pointer": {"wid": 1, "position": (10, 20), **pointer_modifiers},
                            **config_modifiers,
                        }
                        proto = object()
                        manager._process_configure(proto, Packet("window-configure", 1, config))
                        if expected is not None and not readonly and pointer_moved \
                                and (focused or manager_class is DesktopWindowServer):
                            pointer._update_modifiers.assert_called_once_with(proto, 1, expected)
                        else:
                            pointer._update_modifiers.assert_not_called()

    def test_window_stacking_packet(self):
        from xpra.server.subsystem.window import WindowServer

        window_server = stubbable(WindowServer)(self)
        window_server.update_window_stacking = Mock()
        origin = Mock()
        recorder = Mock(window_sync_stacking=True)
        regular = Mock(window_sync_stacking=False)
        window_server.get_server_source = Mock(return_value=origin)
        window_server.window_sources = Mock(return_value=(recorder, regular))
        window_server._process_stacking(object(), Packet("window-stacking", [3, 1, 2]))
        window_server.update_window_stacking.assert_called_once_with((3, 1, 2))
        window_server.window_sources.assert_called_once_with(exclude=origin)
        recorder.send_window_stacking.assert_called_once_with((3, 1, 2))
        regular.send_window_stacking.assert_not_called()

    def test_configure_rejects_negative_geometry_sizes(self):
        from xpra.server.subsystem.window import WindowServer

        window_server = stubbable(WindowServer)(self)
        window_server.is_readonly = lambda _proto: False
        window_server.do_process_window_configure = Mock()
        proto = object()

        geometry = (-10, 20, 0, 100)
        window_server._process_configure(proto, Packet("window-configure", 1, {"geometry": geometry}))
        window_server.do_process_window_configure.assert_called_once_with(proto, 1, typedict({"geometry": geometry}))
        window_server.do_process_window_configure.reset_mock()

        for geometry in ((0, 0, -1, 100), (0, 0, 100, -1)):
            with self.subTest(geometry=geometry), self.assertRaises(ValueError):
                window_server._process_configure(proto, Packet("window-configure", 1, {"geometry": geometry}))
        window_server.do_process_window_configure.assert_not_called()

    @unittest.skipUnless(BACKWARDS_COMPATIBLE, "legacy packets disabled")
    def test_legacy_configure_accepts_negative_resize_counter(self):
        from xpra.x11.desktop.window import DesktopWindowServer

        window_server = stubbable(DesktopWindowServer)(self)
        window = Mock()
        window.is_OR.return_value = False
        window_server.is_readonly = lambda _proto: False
        window_server.get_window = Mock(return_value=window)
        window_server.do_process_window_configure = Mock()
        # the legacy packet has no monitor information, the geometry must still be resolved:
        window_server.resolve_monitor_geometry = Mock(return_value=(1922, 3, 0, 65535))
        proto = object()
        packet = Packet("configure-window", 1, 2, 3, 0, 65535, {}, -1)
        window_server._process_configure_window(proto, packet)
        config = window_server.do_process_window_configure.call_args.args[2]
        self.assertEqual(config.intget("resize-counter"), -1)
        window_server.resolve_monitor_geometry.assert_called_once_with(proto, (2, 3, 0, 65535), typedict())
        self.assertEqual(config.inttupleget("geometry"), (1922, 3, 1, MAX_WINDOW_SIZE))

    def test_x11_window_stacking_filter(self):
        from xpra.x11.subsystem.window import SeamlessWindowServer

        def window(xid: int, override_redirect=False, tray=False):
            model = Mock()
            model.is_OR.return_value = override_redirect
            model.is_tray.return_value = tray
            model.get_property.return_value = xid
            return model

        manager = SeamlessWindowServer(AdHocStruct())
        manager._wm = Mock()
        manager._id_to_window = {
            1: window(0x101),
            2: window(0x102, override_redirect=True),
            3: window(0x103, tray=True),
            4: window(0x104),
        }
        manager.update_window_stacking((4, 2, 99, 1, 3, 4))
        manager._wm.update_window_stacking.assert_called_once_with([0x104, 0x101])

    def test_x11_grab_sent_to_ui_driver(self):
        from xpra.x11.subsystem.window import SeamlessWindowServer

        def source(uuid: str, readonly=False):
            return Mock(uuid=uuid, effective_readonly=Mock(return_value=readonly))

        driver, other, observer = source("driver"), source("other"), source("observer", True)
        server = AdHocStruct()
        server.ui_driver = "driver"
        manager = stubbable(SeamlessWindowServer)(server)
        manager.window_sources = lambda: (driver, other, observer)
        manager.get_wid = lambda _window: 5
        manager._window_grab(object(), object())
        driver.window_grab.assert_called_once_with(5)
        other.window_grab.assert_not_called()
        observer.window_grab.assert_not_called()
        # ungrabs go to everyone:
        manager._window_ungrab(object(), object())
        for ss in (driver, other, observer):
            ss.window_ungrab.assert_called_once_with(5)

        # without a ui driver, only the clients that can interact with the session grab:
        server.ui_driver = None
        for ss in (driver, other, observer):
            ss.reset_mock()
        manager._window_grab(object(), object())
        driver.window_grab.assert_called_once_with(5)
        other.window_grab.assert_called_once_with(5)
        observer.window_grab.assert_not_called()

    def test_x11_popup_grab(self):
        # the client must keep its grab on the focused window when a popup grabs (#5197)
        from xpra.x11.subsystem import window as x11_window

        def grabs(keep: bool, focused: int, *wids) -> list[int]:
            """ the grabs forwarded when the windows grab one after the other, 5 is a toplevel and the others are popups """
            source = Mock(uuid="driver")
            server = AdHocStruct()
            server.ui_driver = "driver"
            manager = stubbable(x11_window.SeamlessWindowServer)(server)
            manager.window_sources = lambda: (source, )
            manager.get_wid = lambda window: window.wid
            manager._has_focus = focused
            with patch.object(x11_window, "KEEP_FOCUS_GRAB", keep):
                for wid in wids:
                    manager._window_grab(Mock(wid=wid, is_OR=Mock(return_value=wid != 5)), object())
            # a popup which was not given the grab can still release it:
            manager._window_ungrab(Mock(wid=wids[-1]), object())
            source.window_ungrab.assert_called_once_with(wids[-1])
            self.assertEqual(manager._has_grab, 0)
            return [args.args[0] for args in source.window_grab.call_args_list]

        self.assertEqual(grabs(True, 5, 5, 6, 7), [5])
        self.assertEqual(grabs(False, 5, 5, 6, 7), [5, 6, 7])
        # without a focused window holding the grab, the popup still needs it:
        self.assertEqual(grabs(True, 0, 6), [6])
        self.assertEqual(grabs(True, 5, 6), [6])
        self.assertEqual(grabs(True, 0, 5, 6), [5, 6])

    def test_x11_grab_follows_ui_driver(self):
        from xpra.x11.subsystem.window import SeamlessWindowServer

        first, second = Mock(uuid="first"), Mock(uuid="second")
        for ss in (first, second):
            ss.effective_readonly.return_value = False
        server = AdHocStruct()
        server.ui_driver = "first"
        manager = stubbable(SeamlessWindowServer)(server)
        manager.window_sources = lambda: (first, second)
        # no grab, nothing to move:
        manager._new_ui_driver(server, second)
        first.window_ungrab.assert_not_called()
        second.window_grab.assert_not_called()

        manager._has_grab = 7
        server.ui_driver = "second"
        manager._new_ui_driver(server, second)
        first.window_ungrab.assert_called_once_with(7)
        first.window_grab.assert_not_called()
        second.window_grab.assert_called_once_with(7)
        second.window_ungrab.assert_not_called()

    def test_x11_window_stacking_capability(self):
        from xpra.server.base import ServerBase
        from xpra.x11.server.seamless import SeamlessServer

        server = SeamlessServer.__new__(SeamlessServer)
        server.subsystems = {"window": object()}
        with patch.object(ServerBase, "get_server_features", return_value={}):
            features = SeamlessServer.get_server_features(server)
        self.assertTrue(typedict(features).boolget("window.stacking"))
        self.assertTrue(typedict(features).boolget("window.dismiss"))

    def test_monitor_relative_geometry(self):
        from xpra.x11.subsystem.window import SeamlessWindowServer
        source = AdHocStruct()
        source.get_monitor_position = lambda index, position: (100, 1250) if (index, position) == (0, (100, 50)) else None
        source.get_display_origin = lambda: (0, 0)
        server = AdHocStruct()
        server.get_server_source = lambda _proto: source
        geometry =SeamlessWindowServer.resolve_monitor_geometry(
            server, object(), (32000, 50, 800, 600),
            typedict({"index": 0, "position": (100, 50)}),
        )
        self.assertEqual(geometry, (100, 1250, 800, 600))
        fallback = SeamlessWindowServer.resolve_monitor_geometry(
            server, object(), (10, 20, 800, 600),
            typedict({"index": 99, "position": (100, 50)}),
        )
        self.assertEqual(fallback, (10, 20, 800, 600))
        # `sharing=combine`: without usable monitor information,
        # the position is still relative to the client's area of the display:
        source.get_display_origin = lambda: (1920, 0)
        for monitor in ({}, {"index": 99, "position": (100, 50)}):
            geometry = SeamlessWindowServer.resolve_monitor_geometry(server, object(), (-220, 200, 800, 600), typedict(monitor))
            self.assertEqual(geometry, (1700, 200, 800, 600))

    def test_seamless_map_and_configure_geometry(self):
        # must be refused before it is recorded: the window keeps it after the client has gone
        from xpra.server.source.display import DisplayConnection
        from xpra.x11.subsystem.window import SeamlessWindowServer
        display = DisplayConnection()
        display.init_state()
        display.set_monitors({0: {"geometry": (0, 0, 1920, 1080)}, 1: {"geometry": (1920, 0, 1920, 1080)}})
        source = Mock(uuid="driver")
        source.effective_readonly.return_value = False
        source.is_window_hidden.return_value = False
        source.follows_window_positions.return_value = False
        source.is_stale_configure.return_value = False
        source.get_monitor_position = display.get_monitor_position
        source.get_display_origin = display.get_display_origin
        server = AdHocStruct()
        server.readonly = False
        server.ui_driver = source.uuid
        server.get_server_source = lambda _proto: source
        server.subsystems = {}
        manager = stubbable(SeamlessWindowServer)(server)
        window = Mock()
        window.is_OR.return_value = False
        window.is_tray.return_value = False
        window.get_property.return_value = ()
        manager._id_to_window[1] = window
        for method in ("client_configure_window", "_set_client_properties", "refresh_window_area",
                       "repaint_root_overlay", "schedule_configure_damage"):
            setattr(manager, method, Mock())

        def configure(geometry, monitor=None) -> None:
            manager._process_configure("proto", Packet("window-configure", 1, {"geometry": geometry, "monitor": monitor or {}}))

        def map_window(geometry, monitor=None) -> None:
            manager._process_map("proto", Packet("window-map", 1, *geometry, {}, {}, monitor or {}))

        size = (800, 600)
        for send, geometry, position, expected in (
            (configure, (10, 20, *size), (), (10, 20, *size)),
            (configure, (-32000, -32000, 1, 1), (), (-32000, -32000, 1, 1)),
            # ie: downscaled by 10, the size is clamped:
            (configure, (-320000, 327670, 76800, 21600), (), (-320000, 327670, MAX_WINDOW_SIZE, 21600)),
            (configure, (2**20, -2**20, 2**20, 0), (), (2**20, -2**20, MAX_WINDOW_SIZE, 1)),
            # X11 windows cannot be empty, and windows recorded as 0x0 are not sent to new clients:
            (configure, (10, 20, 0, 0), (), (10, 20, 1, 1)),
            (map_window, (10, 20, 0, 0), (), (10, 20, 1, 1)),
            (map_window, (0, 0, 800, 65535), (), (0, 0, 800, MAX_WINDOW_SIZE)),
            (configure, (0, 0, *size), (100, 50), (2020, 50, *size)),
            (map_window, (0, 0, *size), (100, 50), (2020, 50, *size)),
        ):
            with self.subTest(send=send.__name__, geometry=geometry, position=position):
                manager.client_configure_window.reset_mock()
                send(geometry, {"index": 1, "position": position})
                source.map_window.assert_called_with(1, window, expected)
                manager.client_configure_window.assert_called_once_with(window, expected)
        for send, geometry, position in (
            (configure, (2**20 + 1, 0, *size), ()),
            (configure, (0, -2**20 - 1, *size), ()),
            (configure, (0, 0, 2**20 + 1, 600), ()),
            (configure, (0, 0, 800, 2**20 + 1), ()),
            (configure, (0, 0, -1, 600), ()),
            (configure, (0, 0, 800, -1), ()),
            (configure, (0, 0, 800), ()),
            # the position within the monitor replaces the one from the geometry:
            (configure, (0, 0, *size), (3000000000, 0)),
            (configure, (0, 0, *size), (0, -3000000000)),
            (map_window, (0, 0, *size), (3000000000, 0)),
            (map_window, (0, 0, *size), (0, -3000000000)),
        ):
            source.map_window.reset_mock()
            manager.client_configure_window.reset_mock()
            with self.subTest(send=send.__name__, geometry=geometry, position=position):
                with self.assertRaises(ValueError):
                    send(geometry, {"index": 1, "position": position})
                source.map_window.assert_not_called()
                manager.client_configure_window.assert_not_called()

    def test_moved_by_another_client(self):
        # a client following the window as another client moves it only echoes the position back,
        # applying it would make the clients fight over the window position
        from xpra.x11.subsystem.window import SeamlessWindowServer, CLIENT_CONFIGURE_TIMEOUT

        def source(uuid: str, follows=True):
            ss = AdHocStruct()
            ss.uuid = uuid
            ss.follows_window_positions = lambda: follows
            return ss

        manager = SeamlessWindowServer(AdHocStruct())
        mover, follower = source("mover"), source("follower")
        self.assertFalse(manager.is_moved_by_another_client(follower, 1))
        manager.window_movers[1] = "mover", monotonic()
        self.assertTrue(manager.is_moved_by_another_client(follower, 1))
        self.assertFalse(manager.is_moved_by_another_client(mover, 1))
        self.assertFalse(manager.is_moved_by_another_client(follower, 2))
        # clients that are not sent the new positions are not echoing them:
        self.assertFalse(manager.is_moved_by_another_client(source("other", False), 1))
        # once the other client has stopped moving it, this client can move it again:
        manager.window_movers[1] = "mover", monotonic() - CLIENT_CONFIGURE_TIMEOUT - 1
        self.assertFalse(manager.is_moved_by_another_client(follower, 1))

    def test_stale_render_size(self):
        # the render size of a configure packet sent before the client received the latest window size
        # is for the previous size, ie: 1x1 for a window that is now 360x380
        from xpra.server.source.window import WindowsConnection
        from xpra.server.subsystem.window import WindowServer
        source = WindowsConnection()
        source.init_state()
        server = AdHocStruct()
        server.get_server_source = lambda _proto: source
        server.subsystems = {}
        manager = WindowServer(server)

        def get_properties(counter: int) -> dict:
            config = typedict({
                "resize-counter": counter,
                "properties": {"encoding.render-size": (1, 1), "encoding.full_frames_only": True},
            })
            return manager.get_configure_client_properties("proto", 1, config)

        window = Mock()
        source.can_send_window = lambda _window: True
        source.update_window_visibility = Mock()
        source.to_client_position = lambda x, y: (x, y)
        source.send = Mock()
        # the window is mapped at 1x1, then resized to 360x380 with counter 3:
        source.resize_window(1, window, 1, 1)
        self.assertEqual(source.send.call_args.args[-1], 2)
        source.resize_window(1, window, 360, 380)
        self.assertEqual(source.send.call_args.args[-1], 3)
        # then only moved, with counter 4:
        source.move_resize_window(1, window, 10, 20, 360, 380)
        self.assertEqual(source.send.call_args.args[-1], 4)
        for counter, stale in (
            (2, True),
            (1, True),
            (3, False),
            # a move does not make the render size stale:
            (4, False),
            # the client does not use the counters:
            (0, False),
        ):
            with self.subTest(counter=counter):
                properties = get_properties(counter)
                self.assertTrue(properties["encoding.full_frames_only"])
                self.assertEqual("encoding.render-size" not in properties, stale)
        # no properties:
        self.assertEqual(manager.get_configure_client_properties("proto", 1, typedict({"resize-counter": 1})), {})

    def test_hidden_window_guard(self):
        # `sharing=combine`: the inbound packet handlers ignore the windows
        # that a client cannot see, this is the weak dependency they use
        from xpra.x11.subsystem.window import is_window_hidden
        window = object()
        # a source without the `WindowsConnection` mixin never hides anything:
        self.assertFalse(is_window_hidden(AdHocStruct(), window))
        source = AdHocStruct()
        source.is_window_hidden = lambda w: w is window
        self.assertTrue(is_window_hidden(source, window))
        self.assertFalse(is_window_hidden(source, object()))

    def test_monitor_relative_pointer(self):
        from xpra.x11.server import pointer
        from xpra.server.subsystem.pointer import PointerManager
        from xpra.x11.subsystem.pointer import X11PointerManager

        self.assertEqual(
            PointerManager.get_pointer_window_position(
                (32000, 50), {"window-position": (10, 20)},
            ),
            (10, 20),
        )
        self.assertEqual(
            PointerManager.get_pointer_window_position((32000, 50, 30, 40)),
            (30, 40),
        )
        source = AdHocStruct()
        source.get_monitor_position = lambda index, position: (100, 1250) if (index, position) == (0, (100, 50)) else None
        server = AdHocStruct()
        server.idle_add = lambda *args: None
        server.timeout_add = lambda *args: None
        server.source_remove = lambda *args: None
        server.subsystems = {}
        server.get_server_source = lambda _proto: source
        manager = pointer.X11SeamlessPointerManager(server)
        target = manager.get_pointer_target(
            object(), 1, (32000, 50),
            {"monitor": {"index": 0, "position": (100, 50)}},
        )
        self.assertEqual(target, (100, 1250))
        generic = X11PointerManager(server)
        self.assertEqual(
            generic.get_pointer_target(
                object(), 1, (32000, 50),
                {"monitor": {"index": 0, "position": (100, 50)}},
            ),
            (32000, 50),
        )

    def test_window_relative_pointer(self):
        from xpra.x11.server.pointer import X11SeamlessPointerManager

        source = AdHocStruct()
        source.get_monitor_position = lambda *_args: (400, 500)
        model = Mock()
        windows = AdHocStruct()
        windows.get_window = lambda wid: model if wid == 1 else None
        server = AdHocStruct()
        server.subsystems = {"window": windows}
        server.get_server_source = lambda _proto: source
        manager = X11SeamlessPointerManager(server)
        monitor = {"index": 0, "position": (400, 500)}

        # A Wayland client's root coordinates can disagree with the position
        # inside the window. The window position must win, including at (0, 0).
        for origin in ((0, 0), (26, 55)):
            model.get_geometry.return_value = (*origin, 800, 600)
            for relative in ((0, 0), (20, 30)):
                for position, props in (
                        ((400, 500), {"window-position": relative, "monitor": monitor}),
                        ((400, 500, *relative), {"monitor": monitor}),
                ):
                    with self.subTest(origin=origin, position=position, props=props):
                        self.assertEqual(
                            manager.get_pointer_target(object(), 1, position, props),
                            (origin[0] + relative[0], origin[1] + relative[1]),
                        )
        # Global events and events without relative coordinates still use the monitor.
        self.assertEqual(manager.get_pointer_target(object(), 0, (10, 20, 1, 2), {"monitor": monitor}), (400, 500))
        self.assertEqual(manager.get_pointer_target(object(), 1, (10, 20), {"monitor": monitor}), (400, 500))

    def test_windowserver(self):
        from xpra.server.subsystem.window import WindowServer
        opts = AdHocStruct()
        opts.border = ""
        opts.min_size = "10x10"
        opts.max_size = "16384x8192"

        def load_existing_windows():
            pass

        def _WindowServer(server):
            ws = stubbable(WindowServer)(server)
            ws.load_existing_windows = load_existing_windows
            return ws
        self._test_mixin_class(_WindowServer, opts)
        self.assertIn("window-stacking", self.mixin.get_packet_types())
        self.assertFalse(typedict(self.mixin.get_server_features(None)).boolget("window.stacking"))

    def test_power_events_cleanup_video_encoders(self):
        from xpra.server.subsystem.window import WindowServer

        window_server = stubbable(WindowServer)(self)
        window_server.update_size_constraints = lambda *_args: None
        window_server.load_existing_windows = lambda: None
        window_server.add_window_control_commands = lambda: None

        source = AdHocStruct()
        source.cleanup_video_encoders = Mock()
        window_server.window_sources = lambda: (source,)
        with patch("xpra.server.subsystem.window.add_handler") as add_handler, \
                patch("xpra.server.subsystem.window.remove_handler") as remove_handler:
            window_server.setup()
            add_handler.assert_any_call("suspend", window_server.suspend_event)
            add_handler.assert_any_call("resume", window_server.resume_event)
            window_server.suspend_event()
            window_server.resume_event()
            self.assertEqual(source.cleanup_video_encoders.call_count, 2)
            window_server.cleanup()
            remove_handler.assert_any_call("suspend", window_server.suspend_event)
            remove_handler.assert_any_call("resume", window_server.resume_event)


class SeamlessGeometryTest(unittest.TestCase):

    def setUp(self):
        from xpra.x11.subsystem.window import SeamlessWindowServer

        self.clock = FakeClock()
        self.scheduler = FakeScheduler()
        self.sources = (self.make_source("first"), self.make_source("second"), self.make_source("follower", follows=True))
        server = AdHocStruct()
        server.ui_driver = "first"
        server.subsystems = {}
        server.get_server_source = {source.uuid: source for source in self.sources}.get
        self.manager = stubbable(SeamlessWindowServer)(server)
        self.manager.window_sources = lambda: self.sources
        self.manager.timeout_add = self.scheduler.timeout_add
        self.manager.source_remove = self.scheduler.source_remove
        self.manager._window_mapped_at = Mock()
        self.manager.schedule_configure_damage = Mock()
        self.manager.repaint_root_overlay = Mock()
        self.enterContext(patch("xpra.x11.subsystem.window.monotonic", self.clock))
        self.enterContext(patch("xpra.x11.subsystem.window.CLAMP_WINDOW_TO_ROOT", False))

    @staticmethod
    def make_source(uuid, follows=False):
        source = Mock(uuid=uuid)
        source.follows_window_positions.return_value = follows
        source.effective_readonly.return_value = False
        source.is_window_hidden.return_value = False
        return source

    def make_window(self, wid):
        properties = {"geometry": (0, 0, 100, 100), "client-geometry": (0, 0, 100, 100), "shown": True}
        window = Mock(get_property=properties.get, set_property=properties.__setitem__)
        window.is_tray.return_value = False
        window.is_OR.return_value = False
        self.manager._id_to_window[wid] = window
        self.manager._window_to_id[window] = wid
        window._update_client_geometry = lambda: self.move(window, *properties["client-geometry"][:2])
        return window

    def fire_timers(self):
        for timer in tuple(self.scheduler.tasks):
            self.scheduler.fire(timer)
        self.assertFalse(self.manager.snc_timers)

    def move(self, window, x, y):
        window.set_property("geometry", (x, y, 100, 100))
        self.manager._window_resized_signaled(window)

    def configure(self, wid):
        self.manager.do_process_window_configure("second", wid, typedict({"geometry": (8, 8, 100, 100), "resize-counter": 3}))

    def test_two_windows_coalesce_independently(self):
        first, second = self.make_window(1), self.make_window(2)
        self.move(first, 10, 10)
        self.move(second, 20, 20)
        self.move(first, 30, 30)
        self.fire_timers()
        for source in self.sources:
            source.move_resize_window.assert_any_call(1, first, 30, 30, 100, 100)
            source.move_resize_window.assert_any_call(2, second, 20, 20, 100, 100)
            self.assertEqual(source.move_resize_window.call_count, 2)

    def test_unrelated_configure_before_application_move(self):
        first = self.make_window(1)
        self.make_window(2)
        self.configure(2)
        self.fire_timers()
        self.move(first, 10, 10)
        self.fire_timers()
        for source in self.sources:
            source.move_resize_window.assert_any_call(1, first, 10, 10, 100, 100)

    def test_unrelated_configure_after_application_move(self):
        first = self.make_window(1)
        self.make_window(2)
        self.move(first, 10, 10)
        self.configure(2)
        self.fire_timers()
        for source in self.sources:
            source.move_resize_window.assert_any_call(1, first, 10, 10, 100, 100)

    def test_client_move_routing(self):
        window = self.make_window(1)
        self.configure(1)
        self.fire_timers()
        first, second, follower = self.sources
        first.move_resize_window.assert_not_called()
        first.resize_window.assert_called_once_with(1, window, 100, 100)
        for source in (second, follower):
            source.move_resize_window.assert_any_call(1, window, 8, 8, 100, 100)

    def test_remove_cancels_only_that_window(self):
        first, second = self.make_window(1), self.make_window(2)
        self.move(first, 10, 10)
        self.move(second, 20, 20)
        timer = self.manager.snc_timers[2]
        self.manager._lost_window(second, wm_exiting=True)
        self.assertNotIn(timer, self.scheduler.tasks)
        self.fire_timers()
        for source in self.sources:
            source.move_resize_window.assert_called_once_with(1, first, 10, 10, 100, 100)

    def test_hidden_window_cancels_prior_notification(self):
        window = self.make_window(1)
        self.manager.window_movers[1] = "second", self.clock()
        self.move(window, 10, 10)
        window.set_property("shown", False)
        self.move(window, 20, 20)
        self.fire_timers()
        for source in self.sources:
            source.move_resize_window.assert_called_once_with(1, window, 20, 20, 100, 100)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
