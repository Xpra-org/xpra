#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.util.objects import AdHocStruct, typedict
from xpra.server.subsystem.pointer import PointerManager
from xpra.server.source.pointer import PointerConnection
from unit.test_util import stubbable


def make_server():
    server = AdHocStruct()
    server.signal_callbacks = {}
    server.connect = lambda name, callback: server.signal_callbacks.__setitem__(name, callback)
    server.idle_add = lambda *args: None
    server.timeout_add = lambda *args: None
    server.source_remove = lambda *args: None
    server.subsystems = {}
    server.ui_driver = None
    server.get_server_source = lambda _proto: None
    return server


class RecordingPointerManager(PointerManager):
    """Records which pipeline hooks were called, in order."""

    def __init__(self, server=None):
        super().__init__(server)
        self.calls: list[tuple] = []
        self.pointer_device = AdHocStruct()
        self.pointer_device.get_position = lambda: (0, 0)
        self.pointer_device.click = lambda *args: self.calls.append(("click",) + args)
        self.pointer_device.has_precise_wheel = lambda: False
        self.pointer_device.wheel_motion = lambda *args: self.calls.append(("wheel_motion",) + args)

    def make_pointer_device(self):
        return self.pointer_device

    def is_readonly(self, _proto) -> bool:
        return False

    def _adjust_pointer(self, proto, device_id, wid, pointer):
        self.calls.append(("adjust", wid, tuple(pointer)))
        return pointer

    def get_pointer_target(self, proto, wid, pos, props=None, **kwargs):
        self.calls.append(("target", wid, tuple(pos)))
        return pos[0], pos[1]

    def _move_pointer(self, device_id, wid, pos, props=None) -> None:
        self.calls.append(("move", wid, tuple(pos[:2])))

    def may_record_pointer_event(self, packet_type, *data, exclude=None) -> None:
        self.calls.append(("record", packet_type))


class PointerPipelineTest(unittest.TestCase):

    def make_manager(self) -> RecordingPointerManager:
        return RecordingPointerManager(make_server())

    def test_motion_hook_order(self):
        m = self.make_manager()
        self.assertEqual(m.process_mouse_common(object(), 0, 1, (10, 20)), (10, 20))
        self.assertEqual(m.calls, [
            ("adjust", 1, (10, 20)),
            ("target", 1, (10, 20)),
            ("move", 1, (10, 20)),
            ("record", "pointer-motion"),
        ])

    def test_adjust_can_drop_the_event(self):
        m = self.make_manager()
        m._adjust_pointer = lambda *args: None
        self.assertIsNone(m.process_mouse_common(object(), 0, 1, (10, 20)))
        self.assertEqual(m.calls, [])

    def test_target_can_drop_the_event(self):
        m = self.make_manager()
        m.get_pointer_target = lambda *args, **kwargs: None
        self.assertIsNone(m.process_mouse_common(object(), 0, 1, (10, 20)))
        self.assertEqual(m.calls, [("adjust", 1, (10, 20))])

    def test_readonly_drops_the_event(self):
        m = self.make_manager()
        m.is_readonly = lambda _proto: True
        self.assertIsNone(m.process_mouse_common(object(), 0, 1, (10, 20)))
        self.assertEqual(m.calls, [])

    def test_redundant_move_is_skipped(self):
        m = self.make_manager()
        m.pointer_device.get_position = lambda: (10, 20)
        self.assertEqual(m.process_mouse_common(object(), 0, 1, (10, 20)), (10, 20))
        self.assertNotIn("move", [c[0] for c in m.calls])
        # ..but not when the backend opts out:
        m2 = self.make_manager()
        m2.SKIP_REDUNDANT_MOVES = False
        m2.pointer_device.get_position = lambda: (10, 20)
        m2.process_mouse_common(object(), 0, 1, (10, 20))
        self.assertIn("move", [c[0] for c in m2.calls])

    def test_configure_does_not_move_a_held_pointer(self):
        # #5191: a `configure-window` packet sent during a click must not drag the pointer
        m = self.make_manager()
        m.process_pointer_button(object(), 0, 1, 1, True, (10, 20), {})
        m.calls.clear()
        self.assertIsNone(m.process_configure_pointer(object(), 0, 1, (11, 21)))
        self.assertEqual(m.calls, [])
        m.process_pointer_button(object(), 0, 1, 1, False, (10, 20), {})
        m.calls.clear()
        self.assertEqual(m.process_configure_pointer(object(), 0, 1, (11, 21)), (11, 21))
        self.assertIn(("move", 1, (11, 21)), m.calls)

    def test_redundant_move_check_without_a_device(self):
        m = self.make_manager()
        m.pointer_device = None
        self.assertFalse(m.is_pointer_at(0, (10, 20)))
        m.process_mouse_common(object(), 0, 1, (10, 20))
        self.assertIn("move", [c[0] for c in m.calls])

    def test_button_moves_then_clicks(self):
        m = self.make_manager()
        m.process_pointer_button(object(), 0, 1, 3, True, (10, 20), {})
        self.assertEqual(m.calls, [
            ("adjust", 1, (10, 20)),
            ("target", 1, (10, 20)),
            ("move", 1, (10, 20)),
            ("record", "pointer-motion"),
            ("record", "pointer-button"),
            ("click", 3, True, {}),
        ])

    def test_seamless_button_moves_and_clicks_on_a_device_without_position(self):
        from unittest.mock import Mock, call
        from xpra.x11.server.pointer import X11SeamlessPointerManager

        server = make_server()
        server.get_sources_by_type = lambda *_args: ()
        pointer = X11SeamlessPointerManager(server)
        pointer.input_devices = "uinput"
        device = Mock(spec=["move_pointer", "click"])
        pointer.pointer_device_map[7] = device

        pointer.process_pointer_button(object(), 7, 1, 1, True, (10, 20), {})

        self.assertEqual(device.mock_calls, [call.move_pointer(10, 20, {}), call.click(1, True, {})])

    def test_button_not_clicked_when_event_is_dropped(self):
        m = self.make_manager()
        m._adjust_pointer = lambda *args: None
        m.process_pointer_button(object(), 0, 1, 3, True, (10, 20), {})
        self.assertEqual(m.calls, [])

    def test_readonly_drops_a_tracked_release(self):
        m = self.make_manager()
        m.buttons_pressed[0] = {1}
        m.is_readonly = lambda _proto: True
        m.process_pointer_button(object(), 0, 1, 1, False, (10, 20), {})
        self.assertEqual(m.calls, [])
        self.assertEqual(m.buttons_pressed, {0: {1}})

    def test_button_not_clicked_for_a_window_that_has_gone_away(self):
        m = self.make_manager()
        m.server.subsystems["window"] = AdHocStruct()
        m.server.subsystems["window"].get_window = lambda _wid: None

        m.process_pointer_button(object(), 0, 1, 3, True, (10, 20), {})

        # Keep the motion behavior, but do not turn a stale window ID into a
        # click on the window now underneath the pointer.
        self.assertEqual(m.calls, [
            ("adjust", 1, (10, 20)),
            ("target", 1, (10, 20)),
            ("move", 1, (10, 20)),
            ("record", "pointer-motion"),
        ])

    def test_stale_window_allows_release_of_an_held_button(self):
        m = self.make_manager()
        m.server.subsystems["window"] = AdHocStruct()
        m.server.subsystems["window"].get_window = lambda _wid: None
        m.buttons_pressed[0] = {3}

        m.process_pointer_button(object(), 0, 1, 3, False, (10, 20), {})

        self.assertIn(("click", 3, False, {}), m.calls)
        self.assertNotIn(0, m.buttons_pressed)

    def test_button_props_reach_the_device(self):
        m = self.make_manager()
        props = {"modifiers": (), "window-position": (1, 2)}
        m.process_pointer_button(object(), 0, 1, 3, True, (10, 20), props)
        self.assertIn(("click", 3, True, props), m.calls)

    def test_button_state_tracks_successful_actions(self):
        m = self.make_manager()
        m.button_action(1, 1, 1, True, {})
        m.button_action(1, 1, 3, True, {})
        m.button_action(2, 1, 2, True, {})
        self.assertEqual(m.buttons_pressed, {1: {1, 3}, 2: {2}})
        m.button_action(1, 1, 1, False, {})
        self.assertEqual(m.buttons_pressed, {1: {3}, 2: {2}})

    def test_disconnect_unpresses_all_buttons(self):
        m = self.make_manager()
        m.button_action(1, 1, 1, True, {})
        m.button_action(1, 1, 3, True, {})
        m.button_action(2, 1, 2, True, {})
        m.calls.clear()

        m.unpress_all_buttons(object(), object())

        self.assertEqual(m.buttons_pressed, {})
        self.assertCountEqual(m.calls, (
            ("click", 1, False, {}),
            ("click", 2, False, {}),
            ("click", 3, False, {}),
        ))
        m.calls.clear()
        m.unpress_all_buttons()
        self.assertEqual(m.calls, [])

    @staticmethod
    def make_source(caps=None) -> PointerConnection:
        ss = PointerConnection.__new__(PointerConnection)
        ss.init_state()
        ss.parse_client_caps(typedict(caps or {}))
        return ss

    def test_precise_wheel_reaches_the_device(self):
        m = self.make_manager()
        m.pointer_device.has_precise_wheel = lambda: True
        m.wheel_motion(self.make_source(), -1, 1, 5, -0.4, {})
        self.assertEqual(m.calls, [("wheel_motion", 5, -0.4)])

    def test_wheel_packet_requires_properties(self):
        from xpra.net.common import Packet
        m = self.make_manager()
        ss = self.make_source()
        ss.uuid = "wheel-client"
        m.server.get_server_source = lambda _proto: ss
        m.pointer_device.has_precise_wheel = lambda: True
        fields = ("pointer-wheel", 1, 5, -400, (10, 20), (), ())
        proto = object()
        with self.assertRaises(IndexError):
            m._process_wheel(proto, Packet(*fields))
        with self.assertRaises(TypeError):
            m._process_wheel(proto, Packet(*fields, ()))
        self.assertEqual(m.calls, [])
        m._process_wheel(proto, Packet(*fields, {}))
        self.assertIn(("wheel_motion", 5, -0.4), m.calls)

    def test_wheel_is_emulated_with_button_clicks(self):
        m = self.make_manager()
        ss = self.make_source()
        # a fifth of a click at a time: nothing until they add up to a whole one
        for _ in range(2):
            m.wheel_motion(ss, -1, 1, 5, -0.2, {})
        self.assertEqual(m.calls, [])
        m.wheel_motion(ss, -1, 1, 5, -0.2, {})
        self.assertEqual(m.calls, [("click", 5, True, {}), ("click", 5, False, {})])
        # and the emulated clicks leave no button pressed:
        self.assertEqual(m.buttons_pressed, {})

    def test_wheel_emulation_uses_the_client_scaled_distance(self):
        m = self.make_manager()
        ss = self.make_source()
        # the client scaled this one click of wheel into two:
        m.wheel_motion(ss, -1, 1, 5, -1.0, {"scaled-distance": -2000})
        self.assertEqual(len([c for c in m.calls if c[:2] == ("click", 5)]), 4)

    def test_wheel_emulation_ignores_an_invalid_scaled_distance(self):
        m = self.make_manager()
        ss = self.make_source()
        m.wheel_motion(ss, -1, 1, 5, -1.0, {"scaled-distance": "two thousand"})
        self.assertEqual(len([c for c in m.calls if c[:2] == ("click", 5)]), 2)

    def test_wheel_distance_is_bounded(self):
        from xpra.net.common import Packet
        max_clicks = 100
        limit = max_clicks * 1000
        for precise, distance, props, expected in (
            # emulated with button events, using the scaled distance if there is one:
            (False, limit, {}, max_clicks),
            (False, limit + 1000, {}, max_clicks),
            (False, -limit - 1000, {}, max_clicks),
            (False, -1000, {"scaled-distance": -limit - 1000}, max_clicks),
            (False, -1000, {"scaled-distance": 10 ** 400}, max_clicks),
            (False, limit + 1000, {"scaled-distance": 2000}, 2),
            # sent to the device as it is:
            (True, limit, {}, max_clicks),
            (True, 2 ** 62, {}, max_clicks),
            (True, -2 ** 62, {}, -max_clicks),
        ):
            with self.subTest(precise=precise, distance=distance, props=props):
                m = self.make_manager()
                ss = self.make_source()
                ss.uuid = "wheel-client"
                m.server.get_server_source = lambda _proto, ss=ss: ss
                m.pointer_device.has_precise_wheel = lambda precise=precise: precise
                clicks = []

                def click(_button, pressed, _props, clicks=clicks) -> None:
                    clicks.append(pressed)
                    if len(clicks) > max_clicks * 2:
                        raise RuntimeError("too many clicks")

                m.pointer_device.click = click
                m._process_wheel(object(), Packet("pointer-wheel", 1, 5, distance, (10, 20), (), (), props))
                if precise:
                    self.assertIn(("wheel_motion", 5, float(expected)), m.calls)
                    self.assertEqual(clicks, [])
                else:
                    self.assertEqual(clicks, [True, False] * expected)

    def test_x11_wheel_emulation_syncs_once(self):
        from unittest.mock import Mock, patch
        from xpra.x11 import error
        from xpra.x11.subsystem.pointer import X11PointerManager

        clicks = []

        def click(button, pressed, _props) -> None:
            # like `XTestPointerDevice`:
            with error.xsync:
                clicks.append((button, pressed))

        m = X11PointerManager(make_server())
        m.pointer_device = AdHocStruct()
        m.pointer_device.has_precise_wheel = lambda: False
        m.pointer_device.click = click
        with patch.object(error, "Xexit", Mock(return_value=None)) as xexit:
            m.wheel_motion(self.make_source(), -1, 1, 5, -3.0, {})
        self.assertEqual(clicks, [(5, True), (5, False)] * 3)
        # the clicks are only flushed, the outermost context waits for the X11 server:
        self.assertEqual([c.args for c in xexit.call_args_list], [(False, )] * 6 + [(True, )])

    def test_wheel_emulation_carries_the_remainder_over(self):
        m = self.make_manager()
        ss = self.make_source()
        # one click down, which overshoots and leaves 0.4 of a click owed back:
        m.wheel_motion(ss, -1, 1, 5, -0.6, {})
        self.assertEqual(len([c for c in m.calls if c[:2] == ("click", 5)]), 2)
        m.calls.clear()
        # so the next nudge downwards is swallowed by what is owed:
        m.wheel_motion(ss, -1, 1, 5, -0.3, {})
        self.assertEqual(m.calls, [])
        # but the wheel never scrolls back up on its own:
        m.wheel_motion(ss, -1, 1, 5, -0.9, {})
        self.assertEqual(len([c for c in m.calls if c[:2] == ("click", 5)]), 2)

    def test_client_exit_signal_unpresses_buttons(self):
        m = self.make_manager()
        idle_calls = []

        def idle_add(callback, *args):
            idle_calls.append((callback, args))
            return 0

        m.idle_add = idle_add
        m.setup()
        m.button_action(1, 1, 1, True, {})
        m.calls.clear()

        m.server.signal_callbacks["client-exited"](m.server, object())

        # the signal fires from the network thread,
        # the pointer device must only be accessed from the main thread:
        self.assertEqual(m.calls, [])
        self.assertEqual(idle_calls, [(m.unpress_all_buttons, ())])
        callback, args = idle_calls[0]
        callback(*args)
        self.assertEqual(m.calls, [("click", 1, False, {})])
        self.assertEqual(m.buttons_pressed, {})

    def test_drag_scroll_is_recorded_by_the_window_sources(self):
        from unittest.mock import Mock, create_autospec, patch
        from xpra.net.common import Packet
        from xpra.server import drag_scroll
        from xpra.server.subsystem.window import WindowServer
        for pointer, props in (
            ((395, 300, 295, 100), {}),
            ((395, 300), {"window-position": (295, 100)}),
        ):
            with self.subTest(pointer=pointer, props=props):
                server = make_server()
                source = Mock(uuid="driver")
                server.get_server_source = lambda _proto: source
                server.set_ui_driver = lambda _ss: None
                window_source = Mock()
                window = create_autospec(WindowServer, instance=True)
                window.get_window.return_value.get_geometry.return_value = (100, 200, 300, 400)
                window.window_sources.return_value = [window_source]
                server.subsystems["window"] = window
                m = RecordingPointerManager(server)
                with patch.object(drag_scroll, "DRAG_SCROLL_ENABLED", True), \
                        patch.object(drag_scroll, "monotonic", return_value=1.0) as now:
                    # Legacy clients use different device IDs for press and motion.
                    m._process_button(None, Packet("pointer-button", 0, 1, 1, 1, True, pointer, props))
                    m._process_motion(None, Packet("pointer-motion", -1, 2, 1, (395, 350), {}))
                    window_source.record_scroll_event.assert_called_once_with(1)
                    m._process_button(None, Packet("pointer-button", 0, 3, 1, 1, False, (395, 350), {}))
                    now.return_value = 2.0
                    m._process_motion(None, Packet("pointer-motion", -1, 4, 1, (395, 400), {}))
                    window_source.record_scroll_event.assert_called_once_with(1)

    def test_disconnect_clears_drag_state(self):
        from unittest.mock import patch
        from xpra.server import drag_scroll
        m = self.make_manager()
        with patch.object(drag_scroll, "DRAG_SCROLL_ENABLED", True):
            m.process_pointer_button(None, 0, 1, 1, True, (10, 20), {})
            self.assertTrue(m._drag_scroll._button1_drag)
            m.unpress_all_buttons()
            self.assertEqual(m._drag_scroll._button1_drag, {})

    def test_failed_button_action_is_not_tracked(self):
        m = self.make_manager()

        def fail_click(*_args):
            raise RuntimeError("click failed")

        m.pointer_device.click = fail_click
        with self.assertRaises(RuntimeError):
            m.button_action(1, 1, 1, True, {})
        self.assertEqual(m.buttons_pressed, {})

    def test_disconnect_continues_after_release_failure(self):
        m = self.make_manager()
        m.buttons_pressed = {1: {1, 2}}

        def release(button, pressed, props):
            m.calls.append(("click", button, pressed, props))
            if button == 1:
                raise RuntimeError("release failed")

        m.pointer_device.click = release
        m.unpress_all_buttons()
        self.assertEqual(m.buttons_pressed, {})
        self.assertCountEqual(m.calls, (
            ("click", 1, False, {}),
            ("click", 2, False, {}),
        ))

    def test_negative_coordinates(self):
        # ie: dragging past the top-left corner of the window, onto a monitor left of the primary one
        from xpra.net.common import Packet
        m = self.make_manager()
        # use the real target calculation, from the window-relative position:
        m.get_pointer_target = lambda *args, **kwargs: PointerManager.get_pointer_target(m, *args, **kwargs)
        window = AdHocStruct()
        window.get_geometry = lambda: (100, 200, 300, 400)
        windows = AdHocStruct()
        windows.get_window = lambda wid: window if wid == 1 else None
        m.server.subsystems["window"] = windows
        ss = AdHocStruct()
        ss.uuid = "driver"
        ss.update_mouse = None
        ss.user_event = lambda *_args: None
        proto = object()
        m.server.get_server_source = lambda _proto: ss
        m.server.set_ui_driver = lambda _ss: None
        m._process_motion(proto, Packet("pointer-motion", -1, 1, 1, (-1820, 190, -20, -10), {}))
        self.assertIn(("move", 1, (80, 190)), m.calls)
        m.calls.clear()
        m._process_button(proto, Packet("pointer-button", -1, 2, 1, 1, False, (-1820, 190, -20, -10), {}))
        self.assertIn(("move", 1, (80, 190)), m.calls)
        self.assertIn(("click", 1, False, {}), m.calls)
        # but not garbage:
        m.calls.clear()
        with self.assertRaises(ValueError):
            m._process_motion(proto, Packet("pointer-motion", -1, 3, 1, (-70000, 0, 0, 0), {}))
        self.assertEqual(m.calls, [])

    def test_only_the_ui_driver_moves_the_pointer(self):
        from xpra.net.common import Packet
        from xpra.util.rectangle import rectangle
        m = self.make_manager()
        sources = {}

        def source(uuid: str):
            ss = AdHocStruct()
            ss.uuid = uuid
            ss.update_mouse = None
            ss.user_event = lambda *_args: None
            ss.display_area = None
            proto = object()
            sources[proto] = ss
            return proto, ss

        driver_proto, driver = source("driver")
        other_proto, other = source("other")
        m.server.get_server_source = sources.get
        m.server.ui_driver = driver.uuid
        self.assertTrue(m.may_move_pointer(driver))

        def motion(proto, seq: int) -> None:
            m.calls.clear()
            m._process_motion(proto, Packet("pointer-motion", -1, seq, 1, (10, 20), {}))

        # when sharing the same display, the other clients must not fight over the pointer:
        self.assertFalse(m.may_move_pointer(other))
        motion(other_proto, 1)
        self.assertEqual(m.calls, [])
        motion(driver_proto, 2)
        self.assertIn(("move", 1, (10, 20)), m.calls)
        # `sharing=combine`: a client with an area of its own can move the pointer within it,
        # without becoming the ui driver:
        other.display_area = rectangle(1920, 0, 1280, 1024)
        self.assertTrue(m.may_move_pointer(other))
        motion(other_proto, 3)
        self.assertIn(("move", 1, (10, 20)), m.calls)
        self.assertEqual(m.server.ui_driver, driver.uuid)
        # but not while the ui driver is dragging something:
        m.buttons_pressed = {-1: {1}}
        self.assertFalse(m.may_move_pointer(other))
        self.assertTrue(m.may_move_pointer(driver))
        motion(other_proto, 4)
        self.assertEqual(m.calls, [])
        # without a ui driver, anyone can move it:
        m.buttons_pressed = {}
        other.display_area = None
        m.server.ui_driver = None
        self.assertTrue(m.may_move_pointer(other))


class ReadonlyClientTest(unittest.TestCase):
    """ readonly clients must not change the cursor size and double-click settings of the session """

    def connect(self, manager, sources: list, readonly: bool, caps: dict) -> None:
        ss = AdHocStruct()
        ss.effective_readonly = lambda: readonly
        ss.cursor_size = caps.get("cursor", {}).get("default", (0, 0))[0]
        sources.append(ss)
        manager.get_sources_by_type = lambda _type, exclude=None: tuple(x for x in sources if x != exclude)
        manager.add_new_client(ss, typedict(caps))

    def test_double_click(self):
        manager = RecordingPointerManager(make_server())
        sources = []

        def connect(readonly: bool, time: int) -> tuple:
            self.connect(manager, sources, readonly, {"pointer": {"double_click": {"time": time, "distance": (time, time)}}})
            return manager.double_click_time, manager.double_click_distance

        unset = -1, (-1, -1)
        self.assertEqual(connect(True, 100), unset)
        self.assertEqual(connect(False, 200), (200, (200, 200)))
        self.assertEqual(connect(True, 300), (200, (200, 200)))
        # more than one client that can change it:
        self.assertEqual(connect(False, 400), unset)

    def test_invalid_double_click(self):
        big = "9" * 70
        for time, distance, expected in (
                (400, (5, 6), (400, (5, 6))),
                (0, (0, 0), (0, (0, 0))),
                (10000, (1000, 1000), (10000, (1000, 1000))),
                (10001, (1001, 5), (-1, (-1, -1))),
                (-2, (-2, 5), (-1, (-1, -1))),
                (big, (big, big), (-1, (-1, -1))),
                (big, (5, 5), (-1, (5, 5))),
        ):
            with self.subTest(time=time, distance=distance):
                caps = {"pointer": {"double_click": {"time": time, "distance": distance}}}
                manager = RecordingPointerManager(make_server())
                self.connect(manager, [], False, caps)
                self.assertEqual((manager.double_click_time, manager.double_click_distance), expected)
                ss = PointerConnection()
                ss.init_state()
                ss.parse_client_caps(typedict(caps))
                self.assertEqual((ss.double_click_time, ss.double_click_distance), expected)

    def test_cursor_size(self):
        from xpra.server.subsystem.cursor import CursorManager
        server = AdHocStruct()
        server.subsystems = {}
        manager = stubbable(CursorManager)(server)
        sources = []

        def connect(readonly: bool, size: int) -> int:
            self.connect(manager, sources, readonly, {"cursor": {"default": (size, size)}})
            return manager.size

        self.assertEqual(connect(True, 64), 0)
        self.assertEqual(connect(False, 48), 48)
        self.assertEqual(connect(True, 64), 48)
        self.assertEqual(connect(False, 48), 48)
        self.assertEqual(connect(False, 24), 32)


class DesktopPointerTest(unittest.TestCase):

    def setUp(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, patch
        from xpra.x11.desktop.pointer import XpraDesktopPointerManager

        server = make_server()
        server.get_sources_by_type = lambda *_args: ()
        server.subsystems["display"] = Mock(get_display_size=lambda: (200, 100))
        window = Mock(get_dimensions=lambda: (100, 100))
        server.subsystems["window"] = Mock(get_window={1: window}.get)
        self.pointer = XpraDesktopPointerManager(server)
        self.device = Mock(get_position=lambda: (0, 0))
        self.pointer.pointer_device = self.device
        self.enterContext(patch("xpra.x11.desktop.pointer.xsync", nullcontext()))

    def test_root_pointer_move(self):
        self.pointer._move_pointer(-1, 0, (150, 50))
        self.device.move_pointer.assert_called_once_with(150, 50, {})

    def test_root_button_uses_display_bounds(self):
        proto = object()
        self.pointer.process_pointer_button(proto, 0, 0, 1, True, (200, 50), {})
        self.device.move_pointer.assert_not_called()
        self.device.click.assert_not_called()

        self.pointer.process_pointer_button(proto, 0, 0, 1, True, (150, 50), {})
        self.device.move_pointer.assert_called_once_with(150, 50, {})
        self.device.click.assert_called_once_with(1, True, {})

    def test_release_outside_desktop_allows_configure_to_move_pointer_again(self):
        proto = object()
        self.pointer.process_pointer_button(proto, 0, 1, 1, True, (50, 50), {})
        self.assertIsNone(self.pointer.process_configure_pointer(proto, 0, 1, (60, 60)))
        self.device.reset_mock()

        self.pointer.process_pointer_button(proto, 0, 1, 3, False, (100, 50), {})
        self.device.click.assert_not_called()
        self.pointer.process_pointer_button(proto, 0, 1, 1, False, (100, 50), {})
        self.device.click.assert_called_once_with(1, False, {})
        self.device.move_pointer.assert_not_called()
        self.assertEqual(self.pointer.buttons_pressed, {})

        self.assertEqual(self.pointer.process_configure_pointer(proto, 0, 1, (60, 60)), (60, 60))
        self.device.move_pointer.assert_called_once_with(60, 60, {})


def main():
    unittest.main()


if __name__ == '__main__':
    main()
