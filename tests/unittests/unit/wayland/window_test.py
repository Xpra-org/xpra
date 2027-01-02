#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from types import ModuleType
from unittest.mock import Mock, patch

from xpra.common import is_covered_by_opaque_region
from xpra.constants import MAX_WINDOW_SIZE, MoveResize, SOURCE_INDICATION_NORMAL
from xpra.util.objects import typedict
from xpra.net.common import Packet
from xpra.codecs.image import ImageWrapper
# `load_window_server_class` restores `sys.modules` wholesale, which drops every
# module imported inside it - including `gi.repository.GObject`, which cannot be
# imported a second time. So anything needing it has to be imported before that:
from xpra.wayland.server.models.subsurface_window import SubsurfaceWindow
from xpra.wayland.server.models.window import Window
from xpra.wayland.server.models import window as window_model
from xpra.wayland.server.models import frame as frame_model
from xpra.wayland.server.subsystem.pointer import WaylandPointerManager
from xpra.server.window.compress import WindowSource


def load_window_server_class():
    modules = {}
    for module_name, class_name in (
            ("xpra.wayland.server.popup", "Popup"),
            ("xpra.wayland.server.subsurface", "Subsurface"),
            ("xpra.wayland.server.surface", "Surface"),
    ):
        module = ModuleType(module_name)
        setattr(module, class_name, type(class_name, (), {}))
        modules[module_name] = module
    with patch.dict(sys.modules, modules):
        from xpra.wayland.server.subsystem.window import (
            PER_SURFACE_EVENTS, WaylandWindowServer,
        )
    return WaylandWindowServer, PER_SURFACE_EVENTS


WaylandWindowServer, PER_SURFACE_EVENTS = load_window_server_class()


class FakeGLib:
    """ enough of GLib to see which timers a model arms and cancels """

    def __init__(self):
        self.timers: dict[int, tuple[int, object]] = {}
        self.counter = 0

    def timeout_add(self, delay: int, callback, *args) -> int:
        self.counter += 1
        self.timers[self.counter] = (delay, lambda: callback(*args))
        return self.counter

    def source_remove(self, timer: int) -> None:
        assert timer in self.timers, f"removing unknown timer {timer}"
        del self.timers[timer]

    def fire(self, timer: int):
        delay, callback = self.timers.pop(timer)
        return callback()


class WaylandWindowFrameTest(unittest.TestCase):

    def setUp(self):
        self.glib = FakeGLib()
        patcher = patch.object(frame_model, "GLib", self.glib)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.surface = Mock()
        self.display = Mock()
        self.window = window_model.Window({"surface": self.surface, "display": self.display})
        self.window.setup()

    def assertAcknowledged(self, count: int) -> None:
        self.assertEqual(self.surface.frame_done.call_count, count)
        self.assertEqual(self.display.flush_clients.call_count, count)

    def test_app_id_is_dynamic_metadata(self):
        changes = []
        self.assertIn("app-id", self.window.get_dynamic_property_names())
        self.window.connect(
            "notify::app-id",
            lambda window, _pspec: changes.append(window.get_property("app-id")))

        self.window._updateprop("app-id", "com.example.Application")

        self.assertEqual(changes, ["com.example.Application"])

    def only_timer(self):
        self.assertEqual(len(self.glib.timers), 1)
        timer, (delay, _callback) = tuple(self.glib.timers.items())[0]
        return timer, delay

    def test_an_empty_commit_is_answered_at_the_pacing_delay(self):
        # answering from the dispatch which delivered the commit would let the client
        # commit again immediately: this server has no output refresh to pace it
        self.window.schedule_empty_acknowledgement()
        self.assertAcknowledged(0)
        timer, delay = self.only_timer()
        self.assertEqual(delay, frame_model.EMPTY_ACK_DELAY)

        self.assertFalse(self.glib.fire(timer), "the answer must not repeat")

        self.assertAcknowledged(1)
        self.assertFalse(self.glib.timers)

    def test_repeated_empty_commits_share_one_answer(self):
        for _ in range(5):
            self.window.schedule_empty_acknowledgement()
        timer, _delay = self.only_timer()
        self.glib.fire(timer)
        self.assertAcknowledged(1)

    def test_damage_cancels_an_answer_already_scheduled(self):
        # otherwise it would fire while the damage is still in the batch queue
        # and drain that frame's callback with it:
        self.window.schedule_empty_acknowledgement()
        self.window.mark_damage_frame_pending()
        timer, delay = self.only_timer()
        self.assertEqual(delay, frame_model.FRAME_TIMEOUT, "the empty answer should be gone")
        self.assertAcknowledged(0)
        self.window.acknowledge_changes()
        self.assertAcknowledged(1)
        self.assertFalse(self.glib.timers)

    def test_a_frame_we_have_not_sent_holds_back_the_empty_acknowledgement(self):
        # `frame_done` drains every callback queued on the surface, so answering an empty
        # commit now would release the client for the damage we have not sent yet:
        self.window.mark_damage_frame_pending()
        self.window.schedule_empty_acknowledgement()
        self.assertAcknowledged(0)
        self.assertEqual(self.only_timer()[1], frame_model.FRAME_TIMEOUT,
                         "an empty commit must not schedule anything while we owe a frame")
        # the ordinary acknowledgement, from `send_delayed_regions`:
        self.window.acknowledge_changes()
        self.assertAcknowledged(1)
        self.assertFalse(self.glib.timers, "the timeout should have been cancelled")
        # and the guard is gone, so the next empty commit schedules its answer:
        self.window.schedule_empty_acknowledgement()
        self.glib.fire(self.only_timer()[0])
        self.assertAcknowledged(2)

    def test_a_frame_which_is_never_sent_is_acknowledged_by_the_timeout(self):
        self.window.mark_damage_frame_pending()
        timer, delay = self.only_timer()
        self.assertEqual(delay, frame_model.FRAME_TIMEOUT)

        self.assertFalse(self.glib.fire(timer), "the timeout must not repeat")

        self.assertAcknowledged(1)
        self.assertFalse(self.glib.timers)
        # firing must clear the timer id before acknowledging,
        # or the cancellation would remove a source which is already gone:
        self.assertEqual(self.window._damage_frame_timer, 0)

    def test_later_damage_does_not_push_the_deadline_back(self):
        # a client which renders on its own timer rather than waiting for the callbacks
        # would otherwise keep the deadline out of reach and never recover:
        self.window.mark_damage_frame_pending()
        armed = tuple(self.glib.timers)
        for _ in range(5):
            self.window.mark_damage_frame_pending()
        self.assertEqual(tuple(self.glib.timers), armed)

    def test_the_timeout_is_dropped_with_the_window(self):
        self.window.mark_damage_frame_pending()
        self.window.unmanage()
        self.assertFalse(self.glib.timers, "a pending timeout would keep the model alive")
        self.assertAcknowledged(0)


class WaylandSubsurfaceFrameTest(unittest.TestCase):

    def setUp(self):
        self.glib = FakeGLib()
        patcher = patch.object(frame_model, "GLib", self.glib)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.surface = Mock()
        self.display = Mock()
        self.facade = SubsurfaceWindow(320, 240, surface=self.surface, display=self.display)

    def test_a_subsurface_answers_its_own_surface(self):
        # `wlr_surface_send_frame_done` drains the callbacks of the surface it is given,
        # and nothing walks the tree, so the parent cannot answer for the child:
        parent_surface = Mock()
        self.facade.acknowledge_changes()
        self.surface.frame_done.assert_called_once_with()
        self.display.flush_clients.assert_called_once_with()
        parent_surface.frame_done.assert_not_called()

    def test_a_window_source_can_acknowledge_a_subsurface_frame(self):
        # `send_delayed_regions` calls this on every damage it sends, and the facade
        # used to have no `acknowledge_changes` at all - it raised `AttributeError`:
        source = Mock()
        source.window = self.facade
        WindowSource.send_delayed_regions(source, Mock())
        self.surface.frame_done.assert_called_once_with()

    def test_dropping_a_subsurface_cancels_its_frame_timeout(self):
        self.facade.mark_damage_frame_pending()
        self.assertTrue(self.glib.timers)
        self.facade.unmanage()
        self.assertFalse(self.glib.timers, "a pending timeout would keep the facade alive")
        self.assertFalse(self.facade.is_managed())


class FakeWindowSource:
    """ enough of WindowSource to see if the pixels would be sent """

    def __init__(self, window=None, parent_wid=0):
        self.window = window
        self.parent_wid = parent_wid
        self.suspended = False
        self.sent = 0

    def suspend(self) -> None:
        self.suspended = True

    def resume(self) -> None:
        self.suspended = False

    def damage(self, *_args) -> None:
        self.sent += int(not self.suspended)


class WaylandUnmapTest(unittest.TestCase):

    def setUp(self):
        self.window = window_model.Window({"surface": Mock(), "geometry": (0, 0, 100, 80), "iconic": False})
        self.window.setup()
        self.addCleanup(self.window.unmanage)
        self.ws = FakeWindowSource(self.window)
        self.sub_ws = FakeWindowSource(parent_wid=7)
        self.other_sub_ws = FakeWindowSource(parent_wid=8)
        self.source = Mock(
            window_sources={7: self.ws},
            subsurface_sources={9: self.sub_ws, 10: self.other_sub_ws},
            effective_readonly=lambda: False,
        )
        self.source.damage = lambda wid, _window, *args: self.source.window_sources[wid].damage(*args)
        self.manager = WaylandWindowServer(Mock(readonly=False))
        patcher = patch.multiple(
            WaylandWindowServer, _set_client_properties=Mock(),
            get_server_source=Mock(return_value=self.source),
            window_sources=Mock(return_value=(self.source, )),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manager._id_to_window[7] = self.window
        self.manager._window_to_id[self.window] = 7

    def test_new_clients_are_sent_the_subsurfaces(self):
        image = Mock()
        image.get_pixel_format.return_value = "BGRA"
        facades = {wid: SubsurfaceWindow(20, 10) for wid in (2, 3, 4)}
        for facade in facades.values():
            self.addCleanup(facade.unmanage)
        for wid in (2, 3):
            facades[wid].set_image(image)
        self.manager.subsurface_facades = facades
        # 4 has not been drawn yet, 5 does not even have a facade and the window of 6 is gone:
        self.manager.subsurface_info = {
            wid: (8 if wid == 6 else 7, wid, 1, 20, 10, 40, 20, False) for wid in (3, 2, 4, 5, 6)
        }
        for allowed in (True, False):
            with self.subTest(allowed=allowed):
                client = Mock(can_send_window=lambda _window: allowed)
                self.manager.send_initial_windows(client, True)
                calls = [call[0] for call in client.mock_calls]
                # the window does not send them unless they have a source:
                self.assertEqual(calls, ["make_subsurface_source", "stack_subsurfaces"] * 2 * allowed + ["new_window", "damage"])
                self.assertEqual([call.args for call in client.make_subsurface_source.call_args_list],
                                 [(wid, 7, wid, 1, facades[wid], 20, 10, 40, 20) for wid in (3, 2) if allowed])

    def test_moveresize_position(self):
        # this must be the absolute position the client has sent us,
        # not the position relative to the window that the pointer device uses:
        server = self.manager.server
        pointer = WaylandPointerManager(server)
        pointer.pointer_device = Mock(get_position=lambda: (10, 20))
        server.subsystems = {"window": self.manager, "pointer": pointer}
        self.manager.pointer_focus = 7
        pointer._adjust_pointer(Mock(), -1, 7, (150, 270, 10, 20))
        self.manager.move(7, 1)
        self.manager.resize(7, 1, int(MoveResize.SIZE_LEFT))
        self.assertEqual([call.args[2:] for call in self.source.initiate_moveresize.call_args_list], [
            (150, 270, int(direction), 1, SOURCE_INDICATION_NORMAL)
            for direction in (MoveResize.MOVE, MoveResize.SIZE_LEFT)
        ])

    def test_pointer_enters_window(self):
        # clients send the absolute position, and the one relative to the window as a property:
        server = self.manager.server
        pointer = WaylandPointerManager(server)
        pointer.pointer_device = device = Mock()
        server.subsystems = {"window": self.manager, "pointer": pointer}
        server.get_server_source.return_value = self.source
        server.get_sources_by_type.return_value = ()
        pointer.process_mouse_common(Mock(), -1, 7, (150, 270), {"window-position": (10, 20)})
        surface = self.window.get_property("surface")
        device.enter_surface.assert_called_once_with(surface.xdg_surface_ptr, 10, 20)
        self.assertEqual(device.move_pointer.call_args.args[:2], (10, 20))
        self.assertEqual(self.manager.pointer_focus, 7)
        pointer.process_mouse_common(Mock(), -1, 0, (5, 6), {})
        device.leave_surface.assert_called_once_with()
        self.assertEqual(self.manager.pointer_focus, 0)

    def map(self) -> None:
        self.manager._process_map(Mock(), Packet("window-map", 7, 0, 0, 100, 80, {}))

    def unmap(self, wid=7) -> None:
        self.manager._process_unmap(Mock(), Packet("window-unmap", wid, True, {}))

    def suspended(self) -> tuple[bool, ...]:
        return tuple(ws.suspended for ws in (self.ws, self.sub_ws, self.other_sub_ws))

    def test_unmapped_windows_are_not_sent(self):
        # ie: minimized by the client, the application keeps drawing them
        for readonly in (False, True):
            with self.subTest(readonly=readonly):
                self.source.effective_readonly = lambda readonly=readonly: readonly
                self.unmap()
                self.assertEqual(self.suspended(), (True, True, False))
                sent = self.ws.sent
                self.manager.refresh_window(self.window)
                self.assertEqual(self.ws.sent, sent)
                self.map()
                self.assertEqual(self.suspended(), (False, False, False))
                self.assertGreater(self.ws.sent, sent)

    def test_unmapping_a_destroyed_window(self):
        self.unmap(11)
        self.assertEqual(self.suspended(), (False, False, False))

    def test_restoring_a_window_which_its_application_has_minimized(self):
        self.manager.minimize(7)
        # the client has sent this one before it was told:
        self.map()
        self.assertTrue(self.window.get_property("iconic"))
        self.unmap()
        self.map()
        self.assertFalse(self.window.get_property("iconic"))

    def test_readonly_clients_do_not_restore_the_window(self):
        self.source.effective_readonly = lambda: True
        self.manager.minimize(7)
        self.unmap()
        self.map()
        self.assertTrue(self.window.get_property("iconic"))


class WaylandWindowServerCommitTest(unittest.TestCase):

    @staticmethod
    def make_server(window):
        server = Mock()
        server.get_window.return_value = window
        server.get_surface.return_value = Mock()
        server.subsurface_info = {}
        server.subsurface_facades = {}
        server.subsurfaces = {}
        server.get_subsurface_facade = lambda *args: WaylandWindowServer.get_subsurface_facade(server, *args)
        server.commit_damage = lambda *args: WaylandWindowServer.commit_damage(server, *args)
        server.make_subsurface_source = lambda *args: WaylandWindowServer.make_subsurface_source(server, *args)
        server.update_subsurfaces = lambda *args: WaylandWindowServer.update_subsurfaces(server, *args)
        server.window_sources.return_value = ()
        return server

    def test_mapped_empty_damage_acknowledges_after_subsurface_updates(self):
        window = Mock()
        server = self.make_server(window)
        facade = Mock()
        subsource = Mock()
        source = Mock()
        source.subsurface_sources = {2: subsource}
        server.subsurface_facades[2] = facade
        server.window_sources.return_value = (source,)
        subsurface = (2, 3, 4, 5, 6, 10, 12, False)

        def check_subsurface_updates():
            surface = server.get_surface.return_value
            server.track_toplevel.assert_called_once_with(surface)
            server.update_colourspace.assert_called_once_with(window, surface)
            server.update_size.assert_called_once_with(window, (100, 80))
            self.assertEqual(server.subsurface_info[2], (7, 3, 4, 5, 6, 10, 12, False))
            facade.update_dimensions.assert_called_once_with(5, 6)
            subsource.update_geometry.assert_called_once_with(7, 3, 4, 5, 6, 10, 12)

        window.schedule_empty_acknowledgement.side_effect = check_subsurface_updates
        WaylandWindowServer.commit(server, 7, True, (100, 80), (), [subsurface])

        window.schedule_empty_acknowledgement.assert_called_once_with()
        server.refresh_window_area.assert_not_called()

    def test_mapped_damage_refreshes_without_immediate_acknowledgement(self):
        window = Mock()
        server = self.make_server(window)
        refreshes = []
        server.refresh_window_area.side_effect = (
            lambda win, x, y, w, h, options: refreshes.append((win, x, y, w, h, dict(options)))
        )

        WaylandWindowServer.commit(server, 7, True, (100, 80),
                                   ((1, 2, 3, 4), (5, 6, 7, 8)), [])

        self.assertEqual(refreshes, [
            (window, 1, 2, 3, 4, {"damage": True, "more": True}),
            (window, 5, 6, 7, 8, {"damage": True, "more": False}),
        ])
        window.acknowledge_changes.assert_not_called()
        window.mark_damage_frame_pending.assert_called_once_with()

    def test_damage_is_marked_before_it_can_be_sent(self):
        # `refresh_window_area` can send the delayed regions synchronously, which
        # acknowledges the frame - so marking it afterwards would never be cleared:
        window = Mock()
        server = self.make_server(window)
        server.refresh_window_area.side_effect = (
            lambda *_args, **_kwargs: window.mark_damage_frame_pending.assert_called_once_with()
        )

        WaylandWindowServer.commit(server, 7, True, (100, 80), ((1, 2, 3, 4),), [])

        self.assertEqual(server.refresh_window_area.call_count, 1)

    def test_an_unmapped_commit_does_not_wait_for_a_frame_it_will_not_get(self):
        window = Mock()
        server = self.make_server(window)

        WaylandWindowServer.commit(server, 7, False, (100, 80), (), [])

        window.mark_damage_frame_pending.assert_not_called()
        window.schedule_empty_acknowledgement.assert_not_called()
        server.refresh_window_area.assert_not_called()

    def test_commit_exports_surface_opaque_region(self):
        window = Mock()
        server = self.make_server(window)
        surface = server.get_surface.return_value
        surface.get_opaque_region.return_value = ((0, 0, 100, 80),)

        WaylandWindowServer.commit(server, 7, True, (100, 80), (), [])

        server.update_opaque_region.assert_called_once_with(window, surface)
        WaylandWindowServer.update_opaque_region(window, surface)
        window._updateprop.assert_called_with("opaque-region", ((0, 0, 100, 80),))

    def test_commit_exports_surface_content_type(self):
        window = Mock()
        server = self.make_server(window)
        surface = server.get_surface.return_value
        surface.get_content_types.return_value = ("picture",)

        WaylandWindowServer.commit(server, 7, True, (100, 80), (), [])

        server.update_content_types.assert_called_once_with(window, surface)
        WaylandWindowServer.update_content_types(window, surface)
        window._updateprop.assert_called_with("content-types", ("picture",))

    def test_wayland_content_type_mapping(self):
        from xpra.wayland.server.wayland_surface import WAYLAND_CONTENT_TYPE_TO_XPRA
        self.assertEqual(WAYLAND_CONTENT_TYPE_TO_XPRA, {
            "photo": "picture",
            "video": "video",
            "game": "video",
        })

    def test_opaque_source_buffer_uses_x_pixel_format(self):
        from xpra.wayland.server.wayland_surface import get_capture_pixel_format
        xrgb = int.from_bytes(b"XR24", "little")
        xbgr = int.from_bytes(b"XB24", "little")
        argb = int.from_bytes(b"AR24", "little")
        abgr = int.from_bytes(b"AB24", "little")

        # Retain wlroots' channel order, but discard the meaningless alpha.
        self.assertEqual(get_capture_pixel_format(argb, xrgb), "BGRX")
        self.assertEqual(get_capture_pixel_format(abgr, xrgb), "RGBX")
        self.assertEqual(get_capture_pixel_format(argb, xbgr), "BGRX")
        self.assertEqual(get_capture_pixel_format(abgr, xbgr), "RGBX")
        for fourcc in (b"XR30", b"RG16", b"NV12", b"P010"):
            self.assertEqual(get_capture_pixel_format(abgr, int.from_bytes(fourcc, "little")), "RGBX")

        # An alpha-capable source must remain alpha-capable.
        self.assertEqual(get_capture_pixel_format(argb, argb), "BGRA")
        self.assertEqual(get_capture_pixel_format(abgr, argb), "RGBA")

    def test_surface_image_publishes_the_buffer_alpha_before_the_image(self):
        for pixel_format, has_alpha in (
                ("RGBA", True), ("BGRA", True),
                ("RGBX", False), ("BGRX", False),
        ):
            window = Mock()
            server = self.make_server(window)
            server.pending_popups = {}
            image = Mock()
            image.get_pixel_format.return_value = pixel_format

            WaylandWindowServer.surface_image(server, 7, image, (0, 0, 10, 10))

            # `has-alpha` is the capability the client's backing is built from and must
            # not follow the buffers, and the frame value has to be published before the
            # image, so the encoding selection is current when the `commit` becomes damage:
            self.assertEqual(window._updateprop.call_args_list, [
                (("frame-has-alpha", has_alpha), ),
                (("image-area", (0, 0, 10, 10)), ),
                (("image", image), ),
            ], f"unexpected properties published for a {pixel_format!r} buffer")

    def test_window_partial_image(self):
        # the window includes subsurfaces, its own image starts at 4,3
        def pixels(size: int) -> bytes:
            return bytes(range(1, size * 4 + 1))
        for scaled in (False, True):
            # the scaled image has one pixel for every 2x2 area
            iw, ih = (2, 1) if scaled else (4, 2)
            image = ImageWrapper(4, 3, iw, ih, (pixels(iw * ih), ), "BGRX", 24, iw * 4)
            window = Window({"geometry": (0, 0, 10, 8), "image": image, "image-area": (4, 3, 4, 2), "frame-scaled": scaled})

            def check(area: tuple, *expected):
                img = window.get_image(*area)
                self.assertEqual((img.get_target_x(), img.get_target_y(), img.get_width(), img.get_height()), expected)
                return img
            self.assertIs(check((4, 3, 4, 2), 4, 3, iw, ih), image)
            self.assertIs(check((0, 0, 10, 8), 4, 3, iw, ih), image)
            part = check((6, 3, 2, 2), 6, 3, iw // 2, ih)
            self.assertEqual(bytes(part.get_pixels())[:4], pixels(iw * ih)[iw * 2:iw * 2 + 4])
            blank = check((0, 0, 10, 3), 0, 0, 10, 3)
            self.assertEqual((blank.get_pixel_format(), bytes(blank.get_pixels())), ("BGRA", bytes(10 * 3 * 4)))
            # clipped to the window:
            check((8, 0, 10, 20), 8, 0, 2, 8)
            # unchanged:
            self.assertEqual((image.get_target_x(), image.get_target_y()), (4, 3))
        self.assertIsNone(Window({"geometry": (0, 0, 10, 8), "image": None}).get_image(0, 0, 10, 8))

    def test_subsurface_alpha_is_its_own_buffer_and_not_the_parent(self):
        # a translucent parent with an opaque video plane in a subsurface
        # is the canonical use for one, so the child must not inherit its parent:
        facade = SubsurfaceWindow(320, 240, has_alpha=True, depth=32)
        changes = []
        facade.connect("notify::frame-has-alpha",
                       lambda *_args: changes.append(facade.get_property("frame-has-alpha")))
        for pixel_format, has_alpha in (("BGRX", False), ("BGRA", True), ("BGRA", True)):
            image = Mock()
            image.get_pixel_format.return_value = pixel_format
            facade.set_image(image)
            self.assertEqual(facade.get_property("frame-has-alpha"), has_alpha,
                             f"for a {pixel_format!r} buffer")
            # the exported capability must not follow the buffer:
            self.assertTrue(facade.has_alpha())
        # an unchanged format must not notify:
        self.assertEqual(changes, [False, True])

    def test_scaled_subsurface(self):
        facade = SubsurfaceWindow(320, 240)
        # the source uses this to request full frames:
        self.assertIn("frame-scaled", facade.get_internal_property_names())
        self.assertFalse(facade.get("frame-scaled", False))
        image = Mock()
        image.get_pixel_format.return_value = "BGRX"
        image.get_width.return_value = 160
        image.get_height.return_value = 120
        facade.set_image(image)
        self.assertTrue(facade.get("frame-scaled", False))
        # `wp_viewport` can be modified without attaching a new buffer:
        facade.update_dimensions(160, 120)
        self.assertFalse(facade.get("frame-scaled", False))
        facade.update_dimensions(320, 240)
        self.assertTrue(facade.get("frame-scaled", False))

    def test_scaled_image_area(self):
        # pylint: disable=import-outside-toplevel
        from xpra.codecs.image import ImageWrapper
        from xpra.wayland.server.models.frame import get_image_area

        def pixels(*columns) -> bytes:
            return b"".join(bytes((c, c, c, 255)) for c in columns)

        def check(image, w: int, area: tuple, target: int, *columns) -> None:
            sub = get_image_area(image, w, 2, *area)
            self.assertEqual((sub.get_target_x(), sub.get_target_y()), (target, area[1]))
            self.assertEqual(sub.get_width(), len(columns))
            self.assertEqual(bytes(sub.get_pixels())[:len(columns) * 4], pixels(*columns))
            self.assertEqual((image.get_target_x(), image.get_target_y()), (0, 0))
        image = ImageWrapper(0, 0, 4, 2, (pixels(1, 2, 3, 4) * 2, ), "BGRX", 24, 16)
        check(image, 4, (1, 0, 2, 2), 1, 2, 3)
        check(image, 2, (1, 0, 1, 2), 1, 3, 4)
        check(image, 8, (4, 1, 4, 1), 4, 3, 4)
        # partial pixels are included:
        check(image, 8, (3, 0, 2, 2), 3, 2, 3)
        # all the pixels, but not all of the surface:
        check(image, 8, (1, 0, 6, 2), 1, 1, 2, 3, 4)
        # areas are clipped to the size of the surface:
        check(image, 8, (6, 0, 100, 100), 6, 4)
        # ie: `wp_single_pixel_buffer`
        check(ImageWrapper(0, 0, 1, 1, (pixels(9), ), "BGRX", 24, 4), 100, (40, 0, 10, 2), 40, 9)

    def test_window_image_area(self):
        # pylint: disable=import-outside-toplevel
        from xpra.codecs.image import ImageWrapper
        # the image can be smaller than the window without being scaled:
        image = ImageWrapper(0, 0, 40, 20, (b"0" * 40 * 20 * 4, ), "BGRX", 24, 160)
        for scaled, expected in {False: (20, 10, 10, 10), True: (20, 10, 5, 5)}.items():
            window = Window({"geometry": (0, 0, 80, 40), "image": image, "frame-scaled": scaled})
            area = window.get_image(20, 10, 10, 10)
            self.assertEqual((area.get_target_x(), area.get_target_y(), area.get_width(), area.get_height()), expected)

    def test_a_subsurface_empty_commit_answers_its_callback(self):
        # the child committed without damaging anything: no damage will come through
        # to answer its frame callback, so the handler has to do it
        window = Mock()
        # its pixels may never have been captured successfully:
        for captured in (True, False):
            with self.subTest(captured=captured):
                server = self.make_server(window)
                server.subsurface_info[2] = (7, 0, 0, 5, 6, 5, 6, False)
                surface = server.subsurfaces[2] = Mock()
                if captured:
                    image = Mock()
                    image.get_pixel_format.return_value = "BGRA"
                    WaylandWindowServer.subsurface_image(server, 2, image, 5, 6, 5, 6)
                    server.subsurface_facades[2].acknowledge_changes()
                    surface.frame_done.reset_mock()

                WaylandWindowServer.subsurface_empty_commit(server, 2)

                facade = server.subsurface_facades[2]
                self.addCleanup(facade.unmanage)
                surface.frame_done.assert_not_called()
                facade.empty_ack_timeout()
                surface.frame_done.assert_called_once_with()

    def test_a_subsurface_empty_commit_for_an_unknown_child_is_ignored(self):
        window = Mock()
        server = self.make_server(window)
        WaylandWindowServer.subsurface_empty_commit(server, 2)   # must not raise

    def test_subsurface_changes_are_repainted(self):
        window = Mock()
        window.get_dimensions.return_value = (100, 80)
        server = self.make_server(window)
        source = Mock(subsurface_sources={})
        server.window_sources.return_value = (source, )
        server.repaint_areas = lambda *args: WaylandWindowServer.repaint_areas(server, *args)
        server.subsurface_info[9] = (8, 0, 0, 5, 5, 5, 5, False)

        def update(*subsurfaces, below=()) -> set:
            server.refresh_window_area.reset_mock()
            WaylandWindowServer.update_subsurfaces(server, 7, [info + info[-2:] + (info[0] in below, ) for info in subsurfaces])
            return {call.args[1:5] for call in server.refresh_window_area.call_args_list}
        a, b, c = (2, 0, 0, 10, 10), (3, 5, 5, 10, 10), (4, 50, 50, 10, 10)
        # new subsurfaces are sent once they have an image:
        self.assertEqual(update(a, b, c), set())
        self.assertEqual(update(a, b, c), set())
        # moved:
        self.assertEqual(update(a, b, (4, 60, 50, 10, 10)), {(50, 50, 10, 10), (60, 50, 10, 10)})
        # partly, then completely outside the window:
        self.assertEqual(update(a, b, (4, 95, -5, 10, 10)), {(60, 50, 10, 10), (95, 0, 5, 5)})
        self.assertEqual(update(a, b, (4, 40000, 50, 10, 10)), {(95, 0, 5, 5)})
        self.assertEqual(update(a, b, c), {(50, 50, 10, 10)})
        # re-ordered:
        self.assertEqual(update(b, a, c), {(0, 0, 10, 10), (5, 5, 10, 10)})
        # moved below the window, and back:
        self.assertEqual(update(b, a, c, below=(3, )), {(5, 5, 10, 10)})
        self.assertEqual(update(b, a, c, below=(3, )), set())
        self.assertEqual(update(b, a, c), {(5, 5, 10, 10)})
        # hidden:
        server.refresh_window_area.reset_mock()
        WaylandWindowServer.subsurface_unmap(server, 2)
        source.cleanup_subsurface_source.assert_called_once_with(2)
        self.assertEqual([call.args[1:5] for call in server.refresh_window_area.call_args_list], [(0, 0, 10, 10)])
        self.assertEqual(update(b, c), set())
        self.assertEqual(set(server.subsurface_info), {3, 4, 9})
        # the window may be gone already:
        server.get_window.return_value = None
        WaylandWindowServer.subsurface_unmap(server, 3)
        WaylandWindowServer.subsurface_unmap(server, 3)

    def test_subsurface_damage_is_marked_before_it_can_be_sent(self):
        window = Mock()
        server = self.make_server(window)
        facade = Mock()
        server.subsurface_facades[2] = facade
        server.subsurface_info[2] = (7, 0, 0, 5, 6, 5, 6, False)
        source = Mock(is_window_hidden=lambda _window: False)
        server.window_sources.return_value = (source,)
        source.make_subsurface_source.return_value.damage.side_effect = (
            lambda *_args: facade.mark_damage_frame_pending.assert_called_once_with()
        )

        WaylandWindowServer.subsurface_image(server, 2, Mock(), 5, 6, 5, 6)

        source.make_subsurface_source.return_value.damage.assert_called_once()

    def test_subsurface_layers(self):
        # pylint: disable=import-outside-toplevel
        from xpra.codecs.image import ImageWrapper

        def image(pixel_format="BGRX"):
            return ImageWrapper(0, 0, 10, 10, (bytes(400), ), pixel_format, 32, 40)
        window = Window({"geometry": (0, 0, 80, 40), "image": image("BGRA"), "image-area": (0, 5, 80, 35)})
        server = self.make_server(window)
        for wid, below, pixel_format in ((2, True, "BGRX"), (3, True, "BGRA"), (4, True, "BGRX"),
                                         (5, False, "BGRX"), (6, False, "BGRA"), (7, False, "BGRX")):
            facade = WaylandWindowServer.get_subsurface_facade(server, wid, 10, 10)
            self.addCleanup(facade.unmanage)
            facade.set_image(image(pixel_format))
            facade.set_below(below)
            self.assertEqual(facade.is_blended(), below or pixel_format == "BGRA")
            server.subsurface_info[wid] = (1, wid, 0, 10, 10, 10, 10, below)
        # these do not count: another window, and one which has not been drawn yet
        server.subsurface_info[8] = (9, 0, 0, 10, 10, 10, 10, True)
        server.subsurface_info[10] = (1, 0, 0, 10, 10, 10, 10, True)
        images = {id(facade.get_layer()[0]): wid for wid, facade in server.subsurface_facades.items()}

        def layers(wid: int) -> list:
            return [(images.get(id(layer), 1), *area[:2])
                    for layer, area in WaylandWindowServer.get_subsurface_layers(server, wid)]
        self.assertEqual(layers(2), [(2, 0, 0), (3, 1, 0), (4, 2, 0), (1, -2, 5)])
        self.assertEqual(layers(3), [(2, -1, 0), (3, 0, 0), (4, 1, 0), (1, -3, 5)])
        self.assertEqual(layers(4), [(4, 0, 0), (1, -4, 5)])
        self.assertEqual(layers(6), [(2, -4, 0), (3, -3, 0), (4, -2, 0), (1, -6, 5), (5, -1, 0), (6, 0, 0)])
        self.assertEqual(layers(7), [(7, 0, 0)])
        self.assertEqual(layers(11), [])
        server.get_window.return_value = None
        self.assertEqual(layers(6), [])

    def test_blended_subsurfaces_are_not_scaled(self):
        # pylint: disable=import-outside-toplevel
        from xpra.codecs.image import ImageWrapper
        facade = SubsurfaceWindow(20, 20)
        self.addCleanup(facade.unmanage)
        for pixel_format, below, scaled in (("BGRX", False, True), ("BGRX", True, False), ("BGRA", False, False), ("BGRX", False, True)):
            with self.subTest(pixel_format=pixel_format, below=below):
                facade.set_below(below)
                facade.set_image(ImageWrapper(0, 0, 10, 10, (bytes(400), ), pixel_format, 32, 40))
                self.assertEqual(facade.get_property("frame-scaled"), scaled)

    def test_subsurfaces_are_only_sent_with_their_window(self):
        window = Mock()
        server = self.make_server(window)
        server.subsurface_info[2] = (7, 0, 0, 5, 6, 5, 6, False)
        image = Mock()
        image.get_pixel_format.return_value = "BGRA"
        # (allowed by the window filters, hidden from this client): (has a source, is sent the pixels)
        for (allowed, hidden), (made, sent) in {
            (True, False): (True, True),
            (True, True): (True, False),
            (False, False): (False, False),
            (False, True): (False, False),
        }.items():
            with self.subTest(allowed=allowed, hidden=hidden):
                source = Mock()
                source.can_send_window = lambda w: w is window and allowed
                source.is_window_hidden = lambda w: w is window and hidden
                server.window_sources.return_value = (source, )
                WaylandWindowServer.subsurface_image(server, 2, image, 5, 6, 5, 6)
                self.addCleanup(server.subsurface_facades[2].unmanage)
                self.assertEqual(source.make_subsurface_source.called, made)
                self.assertEqual(source.make_subsurface_source.return_value.damage.called, sent)

    def test_unmapped_empty_damage_is_ignored(self):
        window = Mock()
        server = self.make_server(window)

        WaylandWindowServer.commit(server, 7, False, (100, 80), (), [])

        window.acknowledge_changes.assert_not_called()
        server.refresh_window_area.assert_not_called()

    def test_unknown_window_is_ignored(self):
        server = self.make_server(None)

        WaylandWindowServer.commit(server, 7, True, (100, 80), (), [])

        server.get_surface.assert_not_called()
        server.refresh_window_area.assert_not_called()

    def test_surface_metadata_updates_the_window(self):
        window = Mock()
        server = self.make_server(window)

        self.assertIn("title", PER_SURFACE_EVENTS)
        self.assertIn("app-id", PER_SURFACE_EVENTS)

        WaylandWindowServer.title(server, 7, "New title")
        WaylandWindowServer.app_id(server, 7, "com.example.Application")

        self.assertEqual(window._updateprop.call_args_list, [
            (("title", "New title"),),
            (("app-id", "com.example.Application"),),
        ])


class WaylandPopupOpaqueRegionTest(unittest.TestCase):

    def test_popup_publishes_its_opaque_region(self):
        server = Mock()
        server.get_window.return_value = None
        server.pending_popups = {}
        server._popup_parent_window_wid.return_value = 7
        server.update_opaque_region.side_effect = WaylandWindowServer.update_opaque_region
        popup = Mock(wid=9)
        popup.get_client_pid.return_value = 1234
        popup.get_colourspace.return_value = ""
        popup.get_content_types.return_value = ()
        popup.get_opaque_region.return_value = ()
        # the window sources check the region of a new popup before it commits:
        window = WaylandWindowServer._ensure_popup_window(server, 7, popup, (10, 20), (120, 90))
        self.addCleanup(window.unmanage)
        self.assertFalse(is_covered_by_opaque_region(window.get("opaque-region", ()), 120, 90))
        # then an opaque menu commits its opaque region:
        server.get_window.return_value = window
        server.get_surface.return_value.get_opaque_region.return_value = ((0, 0, 120, 90),)
        WaylandWindowServer.popup_commit(server, 9, True, (10, 20), (120, 90), ((0, 0, 120, 90), ))
        self.assertTrue(is_covered_by_opaque_region(window.get("opaque-region", ()), 120, 90))


class WaylandWindowServerConfigureTest(unittest.TestCase):

    @staticmethod
    def make_server(window, surface):
        server = Mock()
        server.get_window.return_value = window
        server.get_surface.return_value = surface

        def get_configure_client_properties(proto, wid, config):
            return WaylandWindowServer.get_configure_client_properties(server, proto, wid, config)
        server.get_configure_client_properties.side_effect = get_configure_client_properties
        return server

    def test_map_readonly(self):
        for readonly in (True, False):
            with self.subTest(readonly=readonly):
                window, surface = object(), Mock()
                server = self.make_server(window, surface)
                server.is_readonly = lambda _proto: readonly
                WaylandWindowServer._process_map(server, "proto", Packet("window-map", 1, 0, 0, 640, 480, {"a": 1}, {}))
                self.assertEqual(surface.resize.call_args_list, [] if readonly else [((640, 480), )])
                self.assertEqual(server._set_client_properties.called, not readonly)
                server.refresh_window.assert_called_once_with(window)

    def test_property_only_configure_updates_client_properties(self):
        proto = Mock()
        window = Mock()
        surface = Mock()
        server = self.make_server(window, surface)
        properties = {"encodings.rgb_formats": ("RGBX",)}

        WaylandWindowServer.do_process_window_configure(
            server, proto, 7, typedict({"properties": properties}),
        )

        server._set_client_properties.assert_called_once_with(proto, 7, window, properties)
        surface.resize.assert_not_called()
        surface.frame_done.assert_not_called()
        server.server.compositor.flush.assert_not_called()

    def test_properties_are_applied_before_geometry(self):
        proto = Mock()
        window = Mock()
        surface = Mock()
        server = self.make_server(window, surface)
        properties = {"encodings.rgb_formats": ("RGBX",)}
        events = []
        server._set_client_properties.side_effect = lambda *_args: events.append("properties")
        surface.resize.side_effect = lambda *_args: events.append("resize")
        surface.frame_done.side_effect = lambda: events.append("frame-done")
        server.server.compositor.flush.side_effect = lambda: events.append("flush")

        WaylandWindowServer.do_process_window_configure(
            server,
            proto,
            7,
            typedict({
                "properties": properties,
                "geometry": (10, 20, 800, 600),
            }),
        )

        self.assertEqual(events, ["properties", "resize", "frame-done", "flush"])
        server._set_client_properties.assert_called_once_with(proto, 7, window, properties)
        surface.resize.assert_called_once_with(800, 600)
        surface.frame_done.assert_called_once_with()
        server.server.compositor.flush.assert_called_once_with()

    def test_missing_window_or_surface_is_ignored(self):
        proto = Mock()
        properties = {"encodings.rgb_formats": ("RGBX",)}
        config = typedict({
            "properties": properties,
            "geometry": (10, 20, 800, 600),
        })
        cases = (
            ("window", None, Mock()),
            ("surface", Mock(), None),
        )

        for missing, window, surface in cases:
            with self.subTest(missing=missing):
                server = self.make_server(window, surface)

                WaylandWindowServer.do_process_window_configure(server, proto, 7, config)

                server._set_client_properties.assert_not_called()
                if surface is not None:
                    surface.resize.assert_not_called()
                    surface.frame_done.assert_not_called()
                server.server.compositor.flush.assert_not_called()


class WaylandWindowServerMapTest(unittest.TestCase):

    def test_map_size(self):
        surface = Mock()
        manager = WaylandWindowServer(Mock(readonly=False, ui_driver=None))
        manager.server.get_server_source.return_value.effective_readonly.return_value = False
        manager._id_to_window[7] = Mock(_gproperties={"surface": surface})
        for size, expected in (((800, 600), (800, 600)), ((65535, 600), (MAX_WINDOW_SIZE, 600))):
            with patch.object(WaylandWindowServer, "refresh_window"):
                manager._process_map(Mock(), Packet("window-map", 7, 0, 0, *size))
            surface.resize.assert_called_with(*expected)
        surface.resize.reset_mock()
        # wlroots aborts the whole server if it is given a negative size:
        for size in ((-5, 100), (100, -5)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                manager._process_map(Mock(), Packet("window-map", 7, 0, 0, *size))
        surface.resize.assert_not_called()

    def test_only_the_driver_resizes_the_windows_it_maps(self):
        driver, other = (Mock(uuid=uuid, effective_readonly=lambda: False) for uuid in ("driver", "other"))
        server = Mock(readonly=False, ui_driver=None)
        server.get_server_source.side_effect = lambda proto, *_args: proto
        server.set_ui_driver.side_effect = lambda ss: setattr(server, "ui_driver", ss.uuid)
        manager = WaylandWindowServer(server)
        surface = Mock()
        window = window_model.Window({"surface": surface, "geometry": (0, 0, 160, 120)})
        window.setup()
        self.addCleanup(window.unmanage)
        manager.do_add_new_window_common(7, window)
        with patch.object(WaylandWindowServer, "window_sources", return_value=(driver, other)):
            for ss, size, expected in ((driver, (640, 480), [((640, 480), )]), (other, (320, 240), [])):
                with self.subTest(client=ss.uuid):
                    surface.resize.reset_mock()
                    other.damage.reset_mock()
                    manager._process_map(ss, Packet("window-map", 7, 0, 0, *size))
                    self.assertEqual(surface.resize.call_args_list, expected)
                    # either way, it needs to be sent the contents:
                    other.damage.assert_called_once_with(7, window, 0, 0, 160, 120, None)
                    self.assertEqual(server.ui_driver, "driver")

    def test_map_refreshes_only_a_live_window(self):
        for destroyed in (False, True):
            with self.subTest(destroyed=destroyed):
                connection = Mock(effective_readonly=lambda: False)
                server = Mock(readonly=False, ui_driver=None)
                server.get_server_source.return_value = connection
                manager = WaylandWindowServer(server)
                surface = Mock()
                window = window_model.Window({"surface": surface, "geometry": (0, 0, 160, 120)})
                window.setup()
                self.addCleanup(window.unmanage)
                if destroyed:
                    # flushing dispatches the pending Wayland events,
                    # which may destroy the window being mapped:
                    server.compositor.flush.side_effect = lambda: manager.destroy(7)
                with patch.object(WaylandWindowServer, "window_sources", return_value=(connection,)):
                    manager.do_add_new_window_common(7, window)
                    manager._process_map(Mock(), Packet("window-map", 7, 0, 0, 160, 120))
                surface.resize.assert_called_once_with(160, 120)
                server.compositor.flush.assert_called_once_with()
                if destroyed:
                    self.assertIsNone(manager.get_window(7))
                    connection.damage.assert_not_called()
                else:
                    connection.damage.assert_called_once_with(7, window, 0, 0, 160, 120, None)


class WaylandWindowRequestsTest(unittest.TestCase):

    def setUp(self):
        self.server = Mock(readonly=False)
        self.manager = WaylandWindowServer(self.server)
        self.surface, self.display = Mock(wid=7), Mock()
        self.window = window_model.Window({"surface": self.surface, "display": self.display})
        self.window.setup()
        self.addCleanup(self.window.unmanage)
        self.manager.do_add_new_window_common(7, self.window)

    def set_readonly(self, readonly: bool) -> None:
        self.server.get_server_source.return_value.effective_readonly = lambda: readonly

    def test_close(self):
        self.set_readonly(True)
        self.manager._process_close(Mock(), Packet("window-close", 7))
        self.surface.close.assert_not_called()
        self.set_readonly(False)
        self.manager._process_close(Mock(), Packet("window-close", 8))
        self.surface.close.assert_not_called()
        self.manager._process_close(Mock(), Packet("window-close", 7))
        self.surface.close.assert_called_once_with()
        self.display.flush_clients.assert_called_once_with()
        self.manager.control_command_close(7)
        self.assertEqual(self.surface.close.call_count, 2)
        # the application may destroy it before we do:
        self.window._internal_set_property("surface", None)
        self.window.request_close()

    def test_action(self):
        actions = []
        self.window.connect("action", lambda _window, action: actions.append(action))
        for readonly, expected in ((True, []), (False, ["test"])):
            self.set_readonly(readonly)
            self.manager._process_action(Mock(), Packet("window-action", 7, "test"))
            self.assertEqual(actions, expected)

    def test_parent_window(self):
        # a dialog, its menu, and a sub-menu:
        dialog = window_model.Window({"surface": Mock(wid=8)})
        dialog.setup()
        self.addCleanup(dialog.unmanage)
        self.manager.do_add_new_window_common(8, dialog)
        self.manager.set_parent(8, 7)
        parents = [dialog]
        for wid in (9, 10):
            popup = Mock(wid=wid)
            popup.get_client_pid.return_value = 1234
            popup.get_colourspace.return_value = ""
            popup.get_content_types.return_value = popup.get_opaque_region.return_value = ()
            popup.get_parent.return_value = Mock(wid=wid - 1)
            with patch.object(WaylandWindowServer, "_do_send_new_window_packet"):
                parents.append(self.manager._ensure_popup_window(wid - 1, popup, (10, 20), (120, 90)))
            self.addCleanup(parents[-1].unmanage)
        self.assertEqual([window.parent_window for window in parents], [self.window, *parents[:-1]])
        self.manager.set_parent(8, 0)
        self.assertIsNone(dialog.parent_window)


class WaylandWindowStateTest(unittest.TestCase):

    def setUp(self):
        self.window = window_model.Window({"surface": Mock(), "geometry": (0, 0, 160, 120), "iconic": False})
        self.window.setup()
        self.addCleanup(self.window.unmanage)
        self.server = Mock(ui_driver=None, readonly=False)
        self.manager = WaylandWindowServer(self.server)
        patcher = patch.multiple(
            WaylandWindowServer, get_window=Mock(return_value=self.window),
            get_server_source=Mock(return_value=Mock(uuid="client", effective_readonly=lambda: False)),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_application_is_told_what_the_user_does(self):
        def configure(**state) -> tuple:
            self.manager.do_process_window_configure(None, 7, typedict({"state": state}))
            return self.window.get_property("maximized"), self.window.get_property("fullscreen")
        self.assertEqual(configure(maximized=True), (True, False))
        self.server.compositor.flush.assert_called_once_with()
        self.assertEqual(configure(fullscreen=True), (True, True))
        # the user of this client is only watching:
        self.server.ui_driver = "another"
        self.assertEqual(configure(maximized=False, fullscreen=False), (True, True))
        # this client has already gone:
        with patch.object(WaylandWindowServer, "get_server_source", return_value=None):
            self.assertEqual(configure(maximized=False, fullscreen=False), (True, True))
        told = self.window.get_property("surface").set_state.call_args_list
        self.assertEqual([tuple(args) for args, _ in told], [(True, False), (True, True)])

    def test_other_states_do_not_configure_the_application(self):
        # ie: the html5 client sends this every time the focus changes
        for state in ({}, {"focused": True}):
            self.manager.do_process_window_configure(None, 7, typedict({"state": state}))
        self.window.get_property("surface").set_state.assert_not_called()
        self.server.compositor.flush.assert_not_called()

    def test_state_of_mapped_windows(self):
        # clients include the state in the `window-map` packet
        surface = self.window.get_property("surface")
        packet = Packet("window-map", 7, 0, 0, 800, 600, {}, {"maximized": True})
        with patch.multiple(WaylandWindowServer, _set_client_properties=Mock(), refresh_window=Mock(), suspend_window=Mock()):
            for attrs in ({"ui_driver": "another"}, {"readonly": True}):
                with self.subTest(**attrs), patch.multiple(self.server, **attrs):
                    self.manager._process_map(Mock(), packet)
                    self.assertFalse(self.window.get_property("maximized"))
                    surface.set_state.assert_not_called()
            self.manager._process_map(Mock(), packet)
        self.assertTrue(self.window.get_property("maximized"))
        surface.set_state.assert_called_once_with(True, False)

    def test_each_application_request_is_answered(self):
        surface = self.window.get_property("surface")
        for maximized in (True, True, False):
            surface.set_state.reset_mock()
            self.manager.maximize(7, maximized)
            self.assertEqual(self.window.get_property("maximized"), maximized)
            surface.set_state.assert_called_once_with(maximized, False)
        self.manager.fullscreen(7, True)
        surface.set_state.assert_called_with(False, True)

    def test_the_application_shows_its_window_again(self):
        self.manager.map(7, "title", "app", (160, 120))
        self.assertFalse(self.window.get_property("iconic"))
        self.manager.unmap(7)
        self.assertTrue(self.window.get_property("iconic"))
        self.manager.map(7, "title", "app", (160, 120))
        self.assertFalse(self.window.get_property("iconic"))

    def test_each_request_to_minimize_is_sent(self):
        # ie: a double click on its minimize button, before the window is gone
        changes = []
        self.window.connect("notify::iconic", lambda window, _pspec: changes.append(window.get_property("iconic")))
        self.manager.minimize(7)
        self.manager.minimize(7)
        self.assertEqual(changes, [True, True])


def main():
    unittest.main()


if __name__ == "__main__":
    main()
