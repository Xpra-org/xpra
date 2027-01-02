#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.server.source import encoding
from xpra.server.source.window import WindowsConnection


def window_source(geometry=(0, 0, 800, 600), **overrides):
    values = dict(wid=0, mapped_at=geometry, suspended=False, iconic=False, has_alpha=False, has_shape=False, opacity=-1,
                  fullscreen=False, maximized=False, batch_config=SimpleNamespace(last_updated=0),
                  statistics=Mock(), calculate_batch_delay=Mock(), reconfigure=Mock(), cleanup=Mock(),
                  subsurface_added=Mock())
    values.update(overrides)
    source = SimpleNamespace(**values)
    source.map = lambda coords: setattr(source, "mapped_at", coords)
    source.unmap = lambda: setattr(source, "mapped_at", None)
    return source


class WindowConnectionTest(unittest.TestCase):

    @staticmethod
    def connection():
        source = WindowsConnection()
        source.init_state()
        source.window_sources = {1: window_source((100, 100, 200, 200)), 2: window_source()}
        return source

    @staticmethod
    def encoding_connection():
        class Connection(WindowsConnection, encoding.EncodingsConnection):
            pass

        source = Connection()
        WindowsConnection.init_state(source)
        encoding.EncodingsConnection.init_state(source)
        source.window_sources = {1: window_source((100, 100, 200, 200)), 2: window_source(maximized=True)}
        source.get_focus = lambda: 2
        source.statistics = None
        source.protocol = SimpleNamespace(is_closed=lambda: False, _conn=SimpleNamespace(output_bytecount=0))
        return source

    def test_idle(self):
        # must not require `IdleConnection`, which is only used with an idle timeout:
        source = self.connection()
        windows = tuple(source.window_sources.values())
        for ws in windows:
            ws.go_idle = Mock()
            ws.no_idle = Mock()
        source.no_idle()
        source.go_idle()
        source.go_idle()
        for ws in windows:
            ws.no_idle.assert_not_called()
            ws.go_idle.assert_called_once_with()
        source.no_idle()
        for ws in windows:
            ws.no_idle.assert_called_once_with()

    def test_suspend_includes_the_subsurfaces(self):
        source = self.connection()
        source.subsurface_sources = {3: window_source()}
        sources = (*source.window_sources.values(), *source.subsurface_sources.values())
        for ws in sources:
            ws.suspend = Mock()
            ws.resume = Mock()
        source.suspend_window_sources()
        for ws in sources:
            ws.suspend.assert_called_once_with()
            ws.resume.assert_not_called()
        source.resume_window_sources()
        for ws in sources:
            ws.resume.assert_called_once_with()

    def test_recalculate_includes_the_subsurfaces(self):
        source = self.encoding_connection()
        source.window_sources = {1: window_source(wid=1), 2: window_source(wid=2)}
        source.subsurface_sources = {3: window_source(wid=3, parent_wid=1), 4: window_source(wid=4, parent_wid=2)}
        source.get_focus = lambda: 1
        # the clients only know about the windows:
        source.calculate_window_ids.add(1)
        source.recalculate_delays()
        for ws in source.all_window_sources():
            expected = int(ws.wid in (1, 3))
            for method in (ws.statistics.update_averages, ws.calculate_batch_delay, ws.reconfigure):
                self.assertEqual(method.call_count, expected, f"for window {ws.wid}")
            if expected:
                # focused, like its window:
                self.assertTrue(ws.calculate_batch_delay.call_args.args[0])

    def test_settings_include_the_subsurfaces(self):
        source = self.encoding_connection()
        source.subsurface_sources = {3: window_source(parent_wid=1)}
        for setting in ("min_quality", "max_quality", "quality", "min_speed", "max_speed", "speed"):
            for ws in source.all_window_sources():
                setattr(ws, f"set_{setting}", Mock())
            getattr(source, f"set_{setting}")(50)
            for ws in source.all_window_sources():
                getattr(ws, f"set_{setting}").assert_called_once_with(50)

    def test_bandwidth_includes_the_subsurfaces(self):
        # pylint: disable=import-outside-toplevel
        from xpra.server.source.bandwidth import BandwidthConnection

        class Connection(WindowsConnection, BandwidthConnection):
            pass

        def sized(wid: int, w: int, h: int, **kwargs):
            ws = window_source(wid=wid, window_dimensions=(w, h), bandwidth_limit=0, **kwargs)
            ws.statistics.get_damage_pixels.return_value = 0
            return ws

        source = Connection()
        WindowsConnection.init_state(source)
        source.bandwidth_server_limit = 0
        source.bandwidth_detection = True
        BandwidthConnection.init_state(source)
        source.statistics = SimpleNamespace(avg_congestion_send_speed=8000000)
        source.bandwidth_limit = 0
        source.window_sources = {1: sized(1, 100, 100)}
        source.subsurface_sources = {3: sized(3, 100, 300, parent_wid=1)}
        with patch("xpra.server.source.bandwidth.BANDWIDTH_DETECTION", True):
            source.update_bandwidth_limits()
        self.assertEqual(source.window_sources[1].bandwidth_limit, 2000000)
        self.assertEqual(source.subsurface_sources[3].bandwidth_limit, 6000000)

    def test_cleanup_includes_the_subsurfaces(self):
        source = self.connection()
        source.subsurface_sources = {3: window_source(parent_wid=1)}
        sources = source.all_window_sources()
        self.assertEqual(len(sources), 3)
        source.cleanup()
        for ws in sources:
            ws.cleanup.assert_called_once_with()
        self.assertEqual(source.all_window_sources(), ())

    def test_new_subsurface_of_a_suspended_window(self):
        for suspended in (True, False):
            with self.subTest(suspended=suspended):
                source = Mock(protocol=None, window_sources={1: window_source(suspended=suspended)}, subsurface_sources={})
                subsurface = Mock(get_dimensions=lambda: (20, 10))
                with patch("xpra.server.window.subsurface_source.SubsurfaceWindowSource") as source_class:
                    ws = WindowsConnection.make_subsurface_source(source, 3, 1, 0, 0, subsurface, 20, 10, 20, 10)
                self.assertIs(ws, source_class.return_value)
                self.assertEqual(ws.suspended, suspended)
                # the window can no longer use `scroll` or video:
                source.window_sources[1].subsurface_added.assert_called_once_with()

    @staticmethod
    def subsurface_source(connection, wid: int, parent_wid: int, x: int, y: int, w: int, h: int):
        # pylint: disable=import-outside-toplevel
        from xpra.server.window.subsurface_source import SubsurfaceWindowSource
        ws = object.__new__(SubsurfaceWindowSource)
        ws.update_geometry(parent_wid, x, y, w, h)
        # sending the pixels again paints over the subsurfaces found above this one:
        ws.repaint = Mock(side_effect=lambda: connection.repaint_subsurfaces(parent_wid, wid, x, y, w, h))
        return ws

    def test_repaint_subsurfaces(self):
        source = self.connection()
        for args in (
                (12, 1, 0, 0, 20, 20),      # at the bottom, but was created last
                (10, 1, 10, 10, 20, 20),    # overlaps the one above and the one below
                (11, 1, 25, 25, 20, 20),    # at the top
                (13, 1, 100, 100, 20, 20),  # somewhere else in the window
                (14, 2, 0, 0, 20, 20),      # in another window
        ):
            source.subsurface_sources[args[0]] = self.subsurface_source(source, *args)
        source.stack_subsurfaces((14, 12, 10, 11, 13))
        for area, expected in {
            (1, 0, 0, 0, 200, 200): (12, 10, 11, 13),
            # 10 is in this area, so 11 will be painted over too:
            (1, 0, 21, 21, 2, 2): (10, 11),
            (1, 0, 50, 50, 10, 10): (),
            (1, 10, 10, 10, 20, 20): (11, ),
            (1, 11, 25, 25, 20, 20): (),
            (2, 0, 0, 0, 200, 200): (14, ),
        }.items():
            with self.subTest(area=area):
                source.repaint_subsurfaces(*area)
                repainted = []
                for wid, ws in source.subsurface_sources.items():
                    if ws.repaint.call_count:
                        ws.repaint.assert_called_once_with()
                        repainted.append(wid)
                    ws.repaint.reset_mock()
                self.assertEqual(tuple(repainted), expected)

    def test_sources_share_the_draw_sequence_of_the_window(self):
        # the client only sees one stream of draw packets for each window
        # pylint: disable=import-outside-toplevel
        from xpra.server.window.compress import DrawSequence
        source = self.connection()
        source.window_sources = {}

        def add(sources: dict, wid: int, parent_wid: int):
            sources[wid] = window_source(parent_wid=parent_wid, draw_sequence=DrawSequence())
            source.share_draw_sequence(sources[wid], parent_wid)
            return sources[wid].draw_sequence

        # the subsurfaces can be created before the source of their window:
        sub1 = add(source.subsurface_sources, 10, 1)
        sub2 = add(source.subsurface_sources, 11, 1)
        window = add(source.window_sources, 1, 1)
        sub3 = add(source.subsurface_sources, 12, 1)
        self.assertTrue(sub1 is sub2 is window is sub3)
        self.assertIsNot(add(source.window_sources, 2, 2), window)

    def test_acknowledge_subsurface_packets(self):
        source = self.connection()
        source.may_recalculate = Mock()
        source.statistics = Mock()

        def painting(pending, **kwargs):
            return window_source(statistics=SimpleNamespace(damage_ack_pending=pending), damage_packet_acked=Mock(), **kwargs)

        window = source.window_sources[1] = painting({5: ()})
        sub = source.subsurface_sources[10] = painting({6: ()}, parent_wid=1)
        other = source.subsurface_sources[11] = painting({7: ()}, parent_wid=2)
        for sequence, expected in {
            5: window,
            6: sub,
            # this one belongs to another window:
            7: window,
            # may have been acknowledged already, or never sent:
            8: window,
        }.items():
            source.client_ack_damage(sequence, 1, 20, 10, 1000, "")
            for ws in (window, sub, other):
                self.assertEqual(ws.damage_packet_acked.call_count, int(ws is expected), f"for {sequence=}")
                ws.damage_packet_acked.reset_mock()

    def test_repaint_only_when_needed(self):
        # pylint: disable=import-outside-toplevel
        from xpra.server.window.subsurface_source import SubsurfaceWindowSource
        ws = object.__new__(SubsurfaceWindowSource)
        ws.window = SimpleNamespace(get_dimensions=lambda: (20, 10))
        ws.encoding = "auto"
        ws.do_send_regions = Mock()
        for suspended, delayed, sent in (
            (False, None, 1),
            # the client does not show this window:
            (True, None, 0),
            # the new contents will be sent instead:
            (False, Mock(), 0),
        ):
            ws.suspended = suspended
            ws._damage_delayed = delayed
            ws.repaint()
            self.assertEqual(ws.do_send_regions.call_count, sent)
            ws.do_send_regions.reset_mock()

    def test_window_filters(self):
        from xpra.server.subsystem.window import WindowServer
        from xpra.util.objects import typedict

        class Window:
            @staticmethod
            def is_tray():
                return False

            @staticmethod
            def get_property(_name):
                return "title"

        def connect(uuid, *filters):
            source = self.connection()
            source.window_sources = {}
            source.uuid = uuid
            source.hello_sent = True
            source.window_filters = server.window_filters
            source.parse_client_caps(typedict({"window": {"enabled": True}, "window-filters": filters}))
            return source

        server = WindowServer()
        shared = server.window_filters
        other = connect("other")
        # clients cannot hide windows from the other clients:
        client = connect("client", ("window", "title", "!=", "foo"))
        self.assertEqual(shared, [])
        self.assertTrue(other.can_send_window(Window()))
        # but the server can (ie: `command-start` for a command that is not shared):
        client.add_window_filter("window", "title", "=", "title")
        self.assertTrue(client.can_send_window(Window()))
        self.assertFalse(other.can_send_window(Window()))
        # resetting must not detach the sources from the shared list:
        client.reset_window_filters()
        self.assertEqual(shared, [])
        other.add_window_filter("window", "title", "=", "bar")
        server.reset_window_filters()
        self.assertEqual(shared, [])
        for obj in (server, client, other):
            self.assertIs(obj.window_filters, shared)

    def test_batch_delay_limits(self):
        from xpra.util.objects import typedict
        source = self.connection()
        batch = source.window_sources[1].batch_config
        for value, expected in ((0, 0), (50, 50), (100000, 100000), (2 ** 40, 100000), (-1, 0)):
            keys = ("min_delay", "max_delay", "timeout_delay", "delay")
            source.update_batch(1, None, typedict(dict.fromkeys(keys, value)))
            self.assertEqual([getattr(batch, key) for key in keys], [expected] * 4)

    def test_window_size_limits(self):
        from xpra.util.objects import typedict
        source = self.connection()
        for value, expected in (
                ((120, 1), (120, 1)), ((32767, 32767), (32767, 32767)), ((0, 0), (0, 0)),
                ((32768, 1), (0, 0)), ((-1, 10), (0, 0)), (("9" * 70, "9" * 70), (0, 0)),
                ((1, ), (0, 0)), ((1, 2, 3), (0, 0)), (None, (0, 0)),
        ):
            with self.subTest(value=value):
                source.parse_client_caps(typedict({"window": {"min-size": value, "max-size": value}}))
                self.assertEqual(source.window_min_size, expected)
                self.assertEqual(source.window_max_size, expected)

    def test_coverage_uses_client_stacking_and_geometry(self):
        source = self.connection()
        self.assertIsNone(source.get_window_coverage(1))
        source.set_window_stacking((1, 99, 2, 1))
        self.assertEqual(source.window_stacking, (1, 99, 2))
        self.assertTrue(source.get_window_coverage(1))
        self.assertFalse(source.get_window_coverage(2))
        self.assertIsNone(source.get_window_coverage(99))
        for geometry in ((100, 100, 200, 200), (-500, -500, 1000, 1000)):
            source.window_sources[2].mapped_at = geometry
            self.assertTrue(source.get_window_coverage(1))
        source.window_sources[2].opacity = 0xffffffff
        self.assertTrue(source.get_window_coverage(1))
        for geometry in ((200, 100, 200, 200), (1920, 0, 1920, 1080), (100, 100, 0, 0)):
            source.window_sources[2].mapped_at = geometry
            self.assertFalse(source.get_window_coverage(1))
        source.window_sources[2].mapped_at = (0, 0, 800, 600)
        source.set_window_stacking((2, 1))
        self.assertFalse(source.get_window_coverage(1))
        source.set_window_stacking((1,))
        self.assertFalse(source.get_window_coverage(1))

    def test_lost_window_before_hello(self):
        # the client drops the connection if any other packet comes before the hello
        source = self.connection()
        source.send = Mock()
        source.hello_sent = 0.0
        source.lost_window(1, Mock())
        source.send.assert_not_called()
        source.hello_sent = 1.0
        source.lost_window(2, Mock())
        source.send.assert_called_once_with("window-destroy", 2)

    def test_unsuitable_covering_windows_are_ignored(self):
        source = self.connection()
        source.set_window_stacking((1, 2))
        for overrides in (dict(has_alpha=True), dict(has_shape=True), dict(suspended=True), dict(iconic=True),
                          dict(opacity=0), dict(opacity=0x80000000),
                          dict(mapped_at=None), dict(mapped_at=(0, 0))):
            with self.subTest(overrides=overrides):
                source.window_sources[2] = window_source(**overrides)
                self.assertFalse(source.get_window_coverage(1))
        source.window_sources.pop(2)
        self.assertFalse(source.get_window_coverage(1))

    def test_unknown_target_geometry_falls_back(self):
        source = self.connection()
        source.set_window_stacking((1, 2))
        for geometry in (None, (0, 0), (0, 0, 0, 100), (0, 0, 100, -1)):
            source.window_sources[1].mapped_at = geometry
            self.assertIsNone(source.get_window_coverage(1))
        source.window_sources[1] = window_source(suspended=True)
        self.assertIsNone(source.get_window_coverage(1))

    def test_stacking_is_per_client_and_schedules_recalculation(self):
        first, second = self.connection(), self.connection()
        first.may_recalculate = Mock()
        first.set_window_stacking((1, 2))
        first.may_recalculate.assert_any_call(1, 0, force=True)
        first.may_recalculate.assert_any_call(2, 0, force=True)
        first.may_recalculate.reset_mock()
        first.set_window_stacking((1, 2))
        first.may_recalculate.assert_not_called()
        second.set_window_stacking((2, 1))
        self.assertTrue(first.get_window_coverage(1))
        self.assertFalse(second.get_window_coverage(1))

    def test_stacking_reaches_delay_worker_without_damage(self):
        source = self.encoding_connection()
        with patch.object(encoding, "add_work_item") as enqueue:
            source.set_window_stacking((1, 2))
            self.assertEqual(source.calculate_window_ids, {1, 2})
            self.assertEqual(source.calculate_window_pixels, {1: 0, 2: 0})
            enqueue.assert_called_with(source.recalculate_delays)
        source.recalculate_delays()
        source.window_sources[1].calculate_batch_delay.assert_called_once_with(False, False, True, True)
        source.window_sources[2].calculate_batch_delay.assert_called_once_with(True, False, False, False)
        self.assertFalse(source.calculate_window_ids)
        for ws in source.window_sources.values():
            ws.reconfigure.assert_called_once_with()

    @patch.object(encoding, "monotonic", return_value=100)
    def test_geometry_changes_recalculate_coverage_without_damage(self, _monotonic):
        source = self.encoding_connection()
        source.window_stacking = (1, 2)
        source.can_send_window = lambda _window: True
        target = source.window_sources[1]
        covering = source.window_sources[2]
        window = object()
        cases = (
            ("move away", lambda: source.map_window(2, window, (1920, 0, 800, 600)), False),
            ("move back", lambda: source.map_window(2, window, (0, 0, 800, 600)), True),
            ("shrink", lambda: source.map_window(2, window, (0, 0, 200, 200)), False),
            ("expand", lambda: source.map_window(2, window, (0, 0, 800, 600)), True),
            ("move target out", lambda: source.map_window(1, window, (1000, 100, 200, 200)), False),
            ("move target back", lambda: source.map_window(1, window, (100, 100, 200, 200)), True),
            ("unmap", lambda: source.unmap_window(2, window), False),
            ("map again", lambda: source.map_window(2, window, (0, 0, 800, 600)), True),
            ("remove", lambda: source.remove_window(2, window), False),
        )
        for name, action, covered in cases:
            with self.subTest(name=name), patch.object(encoding, "add_work_item") as enqueue:
                source.calculate_last_time = 0
                target.calculate_batch_delay.reset_mock()
                action()
                enqueue.assert_called_with(source.recalculate_delays)
                self.assertIn(1, source.calculate_window_ids)
                self.assertEqual(source.calculate_window_pixels[1], 0)
                source.recalculate_delays()
                self.assertEqual(target.calculate_batch_delay.call_args.args[-1], covered)
                self.assertEqual(source.window_stacking, (1, 2))
        covering.cleanup.assert_called_once_with()

    def test_unchanged_geometry_and_missing_stacking_do_not_schedule(self):
        source = self.connection()
        source.window_stacking = (1, 2)
        source.may_recalculate = Mock()
        window = object()
        source.map_window(2, window, (0, 0, 800, 600))
        source.unmap_window(99, window)
        source.may_recalculate.assert_not_called()
        source.unmap_window(2, window)
        source.may_recalculate.assert_any_call(1, 0, force=True)
        source.may_recalculate.reset_mock()
        source.unmap_window(2, window)
        source.may_recalculate.assert_not_called()
        source.window_stacking = ()
        source.map_window(2, window, (1920, 0, 800, 600))
        source.unmap_window(2, window)
        source.may_recalculate.assert_not_called()

    @patch.object(encoding, "monotonic", return_value=100)
    def test_repeated_geometry_changes_share_the_pending_recalculation(self, _monotonic):
        source = self.encoding_connection()
        source.window_stacking = (1, 2)
        source.calculate_last_time = 100
        with patch.object(encoding.GLib, "timeout_add", return_value=1) as timeout:
            source.map_window(2, object(), (1920, 0, 800, 600))
            source.map_window(2, object(), (10, 10, 800, 600))
            timeout.assert_called_once()
            self.assertEqual(source.calculate_window_ids, {1, 2})
        source.recalculate_delays()
        source.window_sources[1].calculate_batch_delay.assert_called_once_with(False, False, True, True)


if __name__ == "__main__":
    unittest.main()
