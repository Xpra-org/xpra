#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from time import monotonic
from unittest.mock import Mock, patch

from xpra.constants import MAX_WINDOW_SIZE
from xpra.net.common import Packet
from xpra.util.objects import AdHocStruct, typedict
from unit.test_util import stubbable
from unit.server.subsystem.servermixintest_util import ServerMixinTest


class WebcamMixinTest(ServerMixinTest):

    def test_check_geometry_sizes(self):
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
        window_server._id_to_window = {wid: Mock() for wid in (1, 2, 3, 4)}
        origin = Mock(effective_readonly=lambda: False)
        recorder = Mock(window_sync_stacking=True)
        regular = Mock(window_sync_stacking=False)
        window_server.get_server_source = Mock(return_value=origin)
        window_server.window_sources = Mock(return_value=(recorder, regular))
        window_server._process_stacking(object(), Packet("window-stacking", [3, 99, 1, 2, 3, *range(1000, 2000)]))
        window_server.update_window_stacking.assert_called_once_with((3, 1, 2))
        origin.set_window_stacking.assert_called_once_with((3, 1, 2))
        window_server.window_sources.assert_called_once_with(exclude=origin)
        recorder.send_window_stacking.assert_called_once_with((3, 1, 2))
        recorder.set_window_stacking.assert_not_called()
        regular.send_window_stacking.assert_not_called()
        # only record it for the client itself if it is readonly:
        origin.effective_readonly = lambda: True
        window_server._process_stacking(object(), Packet("window-stacking", [1, 2, 3]))
        origin.set_window_stacking.assert_called_with((1, 2, 3))
        window_server.update_window_stacking.assert_called_once_with((3, 1, 2))
        recorder.send_window_stacking.assert_called_once_with((3, 1, 2))

    def test_client_properties_limits(self):
        from xpra.server.subsystem.window import WindowServer, MAX_CLIENT_PROPERTIES

        manager = stubbable(WindowServer)(self)
        source = Mock(uuid="client")
        manager.get_server_source = Mock(return_value=source)

        def update(properties):
            manager._set_client_properties(None, 1, Mock(), properties)
            return manager.client_properties.get(1, {}).get("client", {})

        with patch("xpra.server.subsystem.window.log"):
            self.assertEqual(update({"large": "x" * 1000000, "x" * 1000000: 1, "list": ["x" * 100] * 1000}), {})
            self.assertEqual(update({"foo": 1, "encoding.foo": 2, "event": 3, "none": None}), {"foo": 1})
            many = {f"key{i}": i for i in range(MAX_CLIENT_PROPERTIES)}
            self.assertEqual(update(many), {"foo": 1})
            many.pop("key0")
            self.assertEqual(update(many), many | {"foo": 1})
            # existing properties can still be updated:
            self.assertEqual(update({"foo": 2}), many | {"foo": 2})
        self.assertEqual(source.set_client_properties.call_count, 5)

    def test_x11_refresh_workspace(self):
        from xpra.x11.subsystem.window import SeamlessWindowServer
        for readonly in (False, True):
            with self.subTest(readonly=readonly):
                source = Mock(uuid="client")
                source.effective_readonly.return_value = readonly
                server = AdHocStruct()
                server.readonly = False
                server.get_server_source = lambda _proto, *_args: source
                manager = SeamlessWindowServer(server)
                window = Mock()
                manager._id_to_window[1] = window
                manager._process_refresh("proto", Packet("window-refresh", 1, 0, 100, {}, {"workspace": 3, "other": 1}))
                if readonly:
                    window.move_to_workspace.assert_not_called()
                else:
                    window.move_to_workspace.assert_called_once_with(3)
                # the client's own properties are still updated:
                source.set_client_properties.assert_called_once_with(1, window, {"other": 1})
                source.refresh.assert_called_once()

    def test_x11_frame_size(self):
        from xpra.x11.subsystem.window import SeamlessWindowServer
        for readonly in (False, True):
            with self.subTest(readonly=readonly):
                source = Mock(window_frame_sizes={"frame": (1, 2, 3, 4)}, effective_readonly=lambda: readonly)
                manager = stubbable(SeamlessWindowServer)(AdHocStruct())
                manager._wm = Mock()
                manager.window_sources = lambda: (source, )
                manager.parse_hello_ui_window_settings(source, typedict())
                if readonly:
                    manager._wm.set_default_frame_extents.assert_not_called()
                else:
                    manager._wm.set_default_frame_extents.assert_called_once_with((1, 2, 3, 4))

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

    def test_invalid_geometry(self):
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
                with self.assertRaises((IndexError, ValueError)):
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
        WindowsConnection.__init__(source)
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

        # the window is mapped at 1x1, then resized to 360x380 with counter 3:
        self.assertEqual(source.next_resize_counter(1, (1, 1)), 2)
        self.assertEqual(source.next_resize_counter(1, (360, 380)), 3)
        # then only moved, with counter 4:
        self.assertEqual(source.next_resize_counter(1, (360, 380)), 4)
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

    def test_x11_stale_configure_geometry(self):
        # a configure packet sent before the client received the latest geometry would undo it,
        # and forwarding a geometry to another client must not stop it from configuring the window
        from xpra.server.source.window import WindowsConnection
        from xpra.x11.subsystem import window as window_module
        from xpra.x11.subsystem.window import SeamlessWindowServer

        class FakeWindow:
            def __init__(self):
                self.props = {"client-geometry": (0, 0, 100, 100), "shown": True}

            @staticmethod
            def is_tray() -> bool:
                return False

            @staticmethod
            def is_OR() -> bool:
                return False

            def get_property(self, name: str):
                return self.props.get(name)

            def set_property(self, name: str, value) -> None:
                self.props[name] = value

            def _update_client_geometry(self) -> None:
                pass

        def make_source(uuid: str, sync_position=False):
            source = WindowsConnection()
            WindowsConnection.__init__(source)
            source.init_state()
            source.uuid = uuid
            source.hello_sent = True
            source.window_enabled = True
            source.window_sync_position = sync_position
            source.packets = []
            source.send = lambda *packet: source.packets.append(packet)
            return source

        mover, follower = make_source("mover"), make_source("follower", True)
        protos = {"mover": mover, "follower": follower}

        class TestWindowServer(SeamlessWindowServer):
            def window_sources(self, exclude=None) -> tuple:
                return mover, follower

            def schedule_configure_damage(self, wid: int, delay=0) -> None:
                pass

            def _window_mapped_at(self, proto, wid: int, window, coords=None) -> None:
                pass

        server = AdHocStruct()
        server.ui_driver = "mover"
        server.get_server_source = protos.get
        server.subsystems = {}
        manager = TestWindowServer(server)
        window = FakeWindow()
        manager._id_to_window[1] = window

        def configure(proto: str, geometry, counter: int) -> None:
            config = typedict({"geometry": geometry, "resize-counter": counter})
            manager.do_process_window_configure(proto, 1, config)

        with patch.object(window_module, "CLAMP_WINDOW_TO_ROOT", False):
            # the application moved the window, the mover has not received that yet:
            mover.move_resize_window(1, window, 50, 50, 100, 100)
            window.props["client-geometry"] = (50, 50, 100, 100)
            configure("mover", (10, 10, 100, 100), 0)
            self.assertEqual(window.get_property("client-geometry"), (10, 10, 100, 100), "counter 0 is never stale")
            mover.move_resize_window(1, window, 50, 50, 100, 100)
            window.props["client-geometry"] = (50, 50, 100, 100)
            # sent before receiving that move, or before receiving any (1 is the geometry of the new window):
            for counter in (2, 1):
                configure("mover", (10, 10, 100, 100), counter)
                self.assertEqual(window.get_property("client-geometry"), (50, 50, 100, 100))
            configure("mover", (20, 20, 100, 100), 3)
            self.assertEqual(window.get_property("client-geometry"), (20, 20, 100, 100))
            # the follower is sent each new position with its own counter:
            self.assertEqual([p[-1] for p in follower.packets], [2, 3])
            self.assertEqual(follower.packets[-1], ("window-move-resize", 1, 20, 20, 100, 100, 3))
            # and once the mover is done, the follower can move the window itself:
            manager.window_movers.clear()
            configure("follower", (30, 30, 100, 100), 3)
            self.assertEqual(window.get_property("client-geometry"), (30, 30, 100, 100))
            # the mover does not follow positions, so its counter is unchanged:
            configure("mover", (40, 40, 100, 100), 3)
            self.assertEqual(window.get_property("client-geometry"), (40, 40, 100, 100))

    @staticmethod
    def make_x11_drag_pointer(source, model):
        """ a seamless pointer manager for one client and one window, and where its device put the pointer """
        from xpra.x11.server.pointer import X11SeamlessPointerManager
        server = AdHocStruct()
        server.get_server_source = lambda _proto: source
        server.get_sources_by_type = lambda *_args: ()
        server.subsystems = {"window": Mock(get_window={1: model}.get)}
        pointer = X11SeamlessPointerManager(server)
        device = pointer.pointer_device = Mock()
        position = [0, 0]

        def move(x, y, _props):
            position[:] = x, y

        device.get_position.side_effect = lambda: tuple(position)
        device.move_pointer.side_effect = move
        return pointer, device, position

    def test_x11_pointer_drag_uses_the_press_as_baseline(self):
        # 1 is the geometry the window was created with:
        pending = {1: (200, 0)}
        source = AdHocStruct()
        source.get_pending_move = lambda wid, counter: pending.get(counter, (0, 0))
        model = Mock()
        model.get_geometry.return_value = (300, 100, 100, 100)
        pointer, device, position = self.make_x11_drag_pointer(source, model)
        proto = object()
        press = {"window-position": (10, 10), "resize-counter": 1}
        pointer.process_pointer_button(proto, 0, 1, 1, True, (110, 110), press)
        self.assertEqual(position, [310, 110])
        device.click.assert_called_once_with(1, True, press)

        # A motion at the same client point must stay at the press position.
        device.move_pointer.reset_mock()
        pointer.process_mouse_common(proto, 0, 1, (110, 110), press)
        device.move_pointer.assert_not_called()

        # The app moves the window again, then the client catches up. The
        # pointer's one-pixel motion is independent of both window moves.
        model.get_geometry.return_value = (330, 120, 100, 100)
        pending[1] = (230, 20)
        motion = {"window-position": (11, 11), "resize-counter": 1}
        pointer.process_mouse_common(proto, 0, 1, (111, 111), motion)
        self.assertEqual(position, [311, 111])
        caught_up = {"window-position": (-219, -9), "resize-counter": 2}
        device.move_pointer.reset_mock()
        pointer.process_mouse_common(proto, 0, 1, (111, 111), caught_up)
        pointer.process_pointer_button(proto, 0, 1, 1, False, (111, 111), caught_up)
        device.move_pointer.assert_not_called()
        device.click.assert_called_with(1, False, caught_up)

        # A new click uses the current window even with a pending move.
        pending[2] = (10, 0)
        model.get_geometry.return_value = (340, 120, 100, 100)
        click = {"window-position": (10, 10), "resize-counter": 2}
        pointer.process_pointer_button(proto, 0, 1, 1, True, (340, 130), click)
        pointer.process_pointer_button(proto, 0, 1, 1, False, (340, 130), click)
        self.assertEqual(position, [350, 130])
        self.assertEqual(pointer.drag_offsets, {})

        # A missing or invalid counter still uses ordinary window hit testing.
        for props in ({}, {"resize-counter": "1"}):
            self.assertEqual(pointer.get_pointer_target(proto, 1, (0, 0), {"window-position": (10, 10), **props}), (350, 130))

    def test_x11_pointer_drag_with_configure_from_the_client(self):
        # a client which follows the application's moves:
        # its `window-configure` echo is accepted and clears the moves recorded, in the middle of a drag
        from xpra.server.source.window import WindowsConnection
        source = WindowsConnection()
        WindowsConnection.__init__(source)
        source.init_state()
        source.hello_sent = True
        source.window_enabled = True
        source.send = lambda *_packet: None
        window = AdHocStruct()
        window.is_tray = lambda: False
        model = Mock()
        model.get_geometry.return_value = (300, 100, 100, 100)
        pointer, device, position = self.make_x11_drag_pointer(source, model)
        proto = object()
        press = {"window-position": (10, 10), "resize-counter": 1}
        pointer.process_pointer_button(proto, 0, 1, 1, True, (310, 110), press)
        self.assertEqual(position, [310, 110])
        # the application moves its window, the client has not been told yet:
        model.get_geometry.return_value = (500, 100, 100, 100)
        source.add_pending_move(1, 200, 0)
        pointer.process_mouse_common(proto, 0, 1, (311, 110), {"window-position": (11, 10), "resize-counter": 1})
        self.assertEqual(position, [311, 110])
        # the client is told, moves its window and sends back the new geometry, which clears the moves:
        source.move_resize_window(1, window, 500, 100, 100, 100)
        source.clear_pending_moves(1)
        self.assertEqual(source.get_pending_move(1, 2), (0, 0))
        # the pointer has not moved on the client, but its window has:
        device.move_pointer.reset_mock()
        moved = {"window-position": (-189, 10), "resize-counter": 2}
        pointer.process_mouse_common(proto, 0, 1, (311, 110), moved)
        pointer.process_pointer_button(proto, 0, 1, 1, False, (311, 110), moved)
        device.move_pointer.assert_not_called()
        self.assertEqual(position, [311, 110])
        self.assertEqual(pointer.drag_offsets, {})

    def test_x11_size_notify_timers(self):
        # the geometry notifications are delayed, each window must get its own
        from xpra.x11.subsystem.window import SeamlessWindowServer

        timers = {}

        class TestWindowServer(SeamlessWindowServer):
            def window_sources(self, exclude=None) -> tuple:
                return ()

        def make_window(wid: int):
            props = {"geometry": (0, 0, 10, 10), "client-geometry": (0, 0, 10, 10), "shown": True}
            window = Mock(get_property=props.get)
            manager._id_to_window[wid] = window
            manager._window_to_id[window] = wid
            return window

        def timeout_add(_delay, fn, *args) -> int:
            timer = max(timers, default=0) + 1
            timers[timer] = (fn, args)
            return timer

        manager = TestWindowServer(AdHocStruct())
        manager.timeout_add = timeout_add
        manager.source_remove = timers.pop
        first, second = make_window(1), make_window(2)
        for window in (first, second, first):
            manager._window_resized_signaled(window)
        self.assertEqual([args[0] for _, args in timers.values()], [second, first])
        for fn, args in tuple(timers.values()):
            fn(*args)
        self.assertEqual(manager.snc_timers, {})

    def test_x11_size_notify_geometry(self):
        # which clients are told the new position of a window only depends on the history of that window,
        # and when the application moves its window, all the clients must be told where it is now:
        # a size-only update would leave the window at the old position on the client,
        # and the move discounted from its pointer events would be dropped (the pointer would jump)
        from xpra.server.source.window import WindowsConnection
        from xpra.x11.subsystem import window as window_module
        from xpra.x11.subsystem.window import SeamlessWindowServer

        timers = {}

        def timeout_add(_delay, fn, *args) -> int:
            timer = max(timers, default=0) + 1
            timers[timer] = (fn, args)
            return timer

        def fire_timers() -> None:
            for fn, args in tuple(timers.values()):
                fn(*args)
            timers.clear()

        def make_window(wid: int):
            window = Mock()
            props = {"geometry": (0, 0, 100, 100), "client-geometry": (0, 0, 100, 100), "shown": True}
            window.get_property = props.get
            window.set_property = props.__setitem__
            window.is_tray.return_value = False
            window.is_OR.return_value = False

            def update_client_geometry() -> None:
                # the window is configured as requested, and that is signaled straight away:
                props["geometry"] = props["client-geometry"]
                manager._window_resized_signaled(window)
            window._update_client_geometry = update_client_geometry
            manager._id_to_window[wid] = window
            manager._window_to_id[window] = wid
            return window

        def make_source(uuid: str):
            source = WindowsConnection()
            WindowsConnection.__init__(source)
            source.init_state()
            source.uuid = uuid
            source.hello_sent = True
            source.window_enabled = True
            source.packets = []
            source.send = lambda *packet: source.packets.append(packet)
            source.damage = lambda *_args: None
            return source

        first, second = make_source("first"), make_source("second")

        class TestWindowServer(SeamlessWindowServer):
            def window_sources(self, exclude=None) -> tuple:
                return first, second

            def schedule_configure_damage(self, wid: int, delay=0) -> None:
                pass

            def _window_mapped_at(self, proto, wid: int, window, coords=None) -> None:
                pass

        server = AdHocStruct()
        server.ui_driver = "first"
        server.get_server_source = {"first": first, "second": second}.get
        server.subsystems = {}
        manager = TestWindowServer(server)
        manager.timeout_add = timeout_add
        manager.source_remove = timers.pop
        moved, other = make_window(1), make_window(2)

        def configure(wid: int, x=10, y=10, size=(100, 100), counter=0) -> None:
            config = typedict({"geometry": (x, y, *size), "resize-counter": counter})
            manager.do_process_window_configure("second", wid, config)

        def configure_other() -> None:
            configure(2)
            other.set_property("client-geometry", (0, 0, 100, 100))

        def application_move(x: int, size=(100, 100)) -> None:
            moved.set_property("geometry", (x, 0, *size))
            manager._window_resized_signaled(moved)

        def positions_sent() -> dict:
            # the position each client was sent for the window, `None` if it was only sent the size:
            positions = {}
            for source in (first, second):
                for packet in source.packets:
                    if packet[0] in ("window-move-resize", "window-resized") and packet[1] == 1:
                        positions[source.uuid] = packet[2:4] if packet[0] == "window-move-resize" else None
                source.packets.clear()
            return positions

        with patch.object(window_module, "CLAMP_WINDOW_TO_ROOT", False):
            # another client moved another window just before:
            configure_other()
            fire_timers()
            application_move(200)
            fire_timers()
            self.assertEqual(positions_sent(), {"first": (200, 0), "second": (200, 0)})
            # the move is still discounted until the clients show it:
            self.assertEqual(first.get_pending_move(1, 1), (200, 0))
            # or just after:
            application_move(300)
            configure_other()
            fire_timers()
            self.assertEqual(positions_sent(), {"first": (300, 0), "second": (300, 0)})
            self.assertEqual(first.get_pending_move(1, 1), (300, 0))
            # a client moving this window is the only one told its new position:
            configure(1)
            fire_timers()
            self.assertEqual(positions_sent(), {"first": None, "second": (10, 10)})
            # unless the application moves it again just after:
            configure(1, 20, 20)
            application_move(400)
            fire_timers()
            self.assertEqual(positions_sent(), {"first": (400, 0), "second": (400, 0)})

            # The client catches up, then resizes while it is still showing the old position.
            counter = second.window_resize_counters[1]
            peer_counter = first.window_resize_counters[1]
            configure(1, 400, 0, counter=counter)
            mover = manager.window_movers[1]
            application_move(430)
            configure(1, 400, 0, (120, 110), counter)
            self.assertEqual(moved.get_property("client-geometry"), (430, 0, 120, 110))
            self.assertEqual(manager.window_movers[1], mover)
            self.assertTrue(second.has_unsent_move(1))
            fire_timers()
            self.assertEqual(second.packets[-1][2:6], (430, 0, 120, 110))
            self.assertEqual(second.get_pending_move(1, counter), (30, 0))

            # A resize still works after the move was sent, before the client shows it.
            configure(1, 400, 0, (140, 115), counter)
            self.assertEqual(moved.get_property("client-geometry"), (430, 0, 140, 115))
            fire_timers()
            self.assertEqual(first.packets[-1][:4], ("window-resized", 1, 140, 115))
            self.assertEqual(first.get_pending_move(1, peer_counter), (30, 0))
            self.assertEqual(second.get_pending_move(1, counter), (30, 0))

            # A newer application resize takes precedence both before and after notification.
            application_move(460, (160, 130))
            configure(1, 400, 0, (145, 120), counter)
            self.assertEqual(moved.get_property("client-geometry"), (460, 0, 160, 130))
            fire_timers()
            configure(1, 400, 0, (145, 120), counter)
            self.assertEqual(moved.get_property("client-geometry"), (460, 0, 160, 130))

            # A client that does not use the counters keeps its new size too,
            # unless the application has resized the window since we told it the size:
            application_move(490, (160, 130))
            configure(1, 400, 0, (150, 125))
            self.assertEqual(moved.get_property("client-geometry"), (490, 0, 150, 125))
            fire_timers()
            application_move(520, (170, 140))
            configure(1, 400, 0, (155, 128))
            self.assertEqual(moved.get_property("client-geometry"), (520, 0, 170, 140))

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

    def test_epoch(self):
        # the window ids start again from 1 with every server process:
        from xpra.server.subsystem.window import WindowServer

        def get_epoch() -> str:
            manager = stubbable(WindowServer)(AdHocStruct())
            epoch = typedict(manager.get_server_features(None)).strget("window.epoch")
            self.assertEqual(manager.get_info(None)["window"]["epoch"], epoch)
            return epoch
        epoch = get_epoch()
        self.assertTrue(epoch)
        self.assertNotEqual(epoch, get_epoch())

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


def main():
    unittest.main()


if __name__ == '__main__':
    main()
