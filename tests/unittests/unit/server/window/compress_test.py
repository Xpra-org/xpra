#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from math import ceil
from concurrent.futures import ThreadPoolExecutor
from threading import current_thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.codecs.constants import MAX_IMAGE_PIXELS, check_image_size
from xpra.codecs.image import ImageWrapper
from xpra.server.window import compress
from xpra.server.window.compress import WindowSource
from xpra.server.window.refresh import RefreshController
from xpra.util.objects import typedict


class CompressTest(unittest.TestCase):

    @staticmethod
    def make_source(content_types=()) -> WindowSource:
        source = object.__new__(WindowSource)
        source._fixed_speed = -1
        source._fixed_min_speed = 0
        source._fixed_max_speed = 100
        source._current_speed = 50
        source._fixed_quality = -1
        source._quality_hint = -1
        source._fixed_min_quality = 0
        source._fixed_max_quality = 100
        source._current_quality = 80
        source._lossless_threshold_base = 70
        source.statistics = SimpleNamespace(last_packet_time=100)
        source.get_packets_backlog = lambda: 0
        source.content_types = content_types
        source.rgb_formats = ("RGB",)
        source.rgb_lz4 = False
        source.rgb_zstd = False
        source.encoding = "auto"
        source.supports_transparency = True
        source.image_depth = 24
        source._want_alpha = False
        source.is_tray = False
        source._rgb_auto_threshold = 0
        source.has_shape = False
        source.client_bit_depth = 24
        source.client_render_size = (0, 0)
        source.window_dimensions = 3840, 2160
        return source

    @staticmethod
    def make_window(has_alpha=True, frame_has_alpha=True, frame_property=True):
        """ a window model exposing `frame-has-alpha` the way the wayland models do """
        return SimpleNamespace(
            has_alpha=lambda: has_alpha,
            get_internal_property_names=lambda: ["frame-has-alpha"] if frame_property else [],
            get_property=lambda name: {"frame-has-alpha": frame_has_alpha}[name],
        )

    @patch.object(compress, "monotonic", return_value=100)
    def test_coverage_change_recalculates_with_no_damage(self, _monotonic):
        source = self.make_source()
        source.wid = 1
        source.batch_config = SimpleNamespace(locked=False, delay=40, start_delay=50)
        source._mmap = False
        source._batch_covered = None
        source.statistics.last_recalculate = 99
        source.statistics.last_damage_events = ()
        source.is_OR = False
        source.soft_expired = 0
        source.global_statistics = object()
        source.bandwidth_limit = 0
        source.jitter = 0
        source.update_av_sync_frame_delay = Mock()
        with patch.object(compress, "calculate_batch_delay") as calculate:
            for covered in (False, True, False, None):
                source.calculate_batch_delay(False, False, False, covered)
                self.assertEqual(calculate.call_args.args[-1], covered)
                self.assertEqual(source.statistics.last_recalculate, 100)
                calculate.reset_mock()
                # With no further coverage change, the low-activity shortcut still applies.
                source.calculate_batch_delay(False, False, False, covered)
                calculate.assert_not_called()
            source.batch_config.locked = True
            source.calculate_batch_delay(False, False, False, True)
            self.assertEqual(source.batch_config.delay, 40)
            self.assertTrue(source.batch_config.covered)
            calculate.assert_not_called()
            source.batch_config.locked = False
            source.batch_config.min_delay = 16
            source._mmap = True
            source.calculate_batch_delay(False, False, False, True)
            self.assertEqual(source.batch_config.delay, 16)
            self.assertEqual(source.batch_config.effective_min_delay, 16)
            self.assertTrue(source.batch_config.covered)
            calculate.assert_not_called()

    def test_unmap_clears_client_geometry(self):
        source = self.make_source()
        source.mapped_at = (10, 20, 800, 600)
        source.cancel_damage = Mock()
        source.statistics.reset = Mock()
        source.go_idle = Mock()
        source.unmap()
        self.assertIsNone(source.mapped_at)
        source.cancel_damage.assert_called_once_with()
        source.go_idle.assert_called_once_with()

    def make_alpha_source(self, **window_kwargs) -> WindowSource:
        source = self.make_source()
        source.window = self.make_window(**window_kwargs)
        source.is_OR = False
        source.window_type = set()
        source.window_dimensions = 800, 600
        return source

    def test_an_opaque_buffer_gives_up_the_alpha_channel(self) -> None:
        for has_alpha, frame_has_alpha, expected in (
                (True, True, True),
                (True, False, False),
                # the frame can only narrow the capability, never widen it:
                (False, True, False),
                (False, False, False),
        ):
            with self.subTest(has_alpha=has_alpha, frame_has_alpha=frame_has_alpha):
                source = self.make_alpha_source(has_alpha=has_alpha, frame_has_alpha=frame_has_alpha)
                source.update_has_alpha()
                self.assertEqual(source.has_alpha, expected)

    def test_a_window_without_frame_alpha_keeps_its_capability(self) -> None:
        # ie: an x11 window, whose alpha is decided once by its depth
        source = self.make_alpha_source(has_alpha=True, frame_has_alpha=False, frame_property=False)
        source.update_has_alpha()
        self.assertTrue(source.has_alpha)

    def test_wanting_alpha_hides_the_video_selection(self) -> None:
        # `get_transparent_encoding` only ever returns a `TRANSPARENCY_ENCODINGS` value,
        # and it is returned before `get_best_encoding_impl_default` - the one method
        # `WindowVideoSource` overrides to offer video - can be reached at all:
        source = self.make_source()
        source._encoding_hint = ""
        source._encoders = {}
        source._mmap = None
        source.strict = False
        source.common_encodings = ("rgb24", "rgb32", "png", "webp", "h264")
        source._want_alpha = True
        self.assertEqual(source.get_best_encoding_impl(), source.get_transparent_encoding)
        source._want_alpha = False
        self.assertEqual(source.get_best_encoding_impl(), source.get_auto_encoding)

    def test_encoders_are_replaced_at_once(self) -> None:
        source = self.make_source()
        source.update_encoding_selection = Mock()
        for k, v in {
            "wid": 1, "_damage_cancelled": 0, "suspended": False, "_mmap": None, "cuda_device_context": None,
            "server_core_encodings": ("rgb32", ), "encoding_options": typedict(), "full_csc_modes": typedict(),
        }.items():
            setattr(source, k, v)
        image = Mock(**{"get_width.return_value": 10, "get_height.return_value": 10})
        rgb = Mock(**{"get_encodings.return_value": ("rgb32", ), "encode.return_value": None})

        def get_codec(name):
            # encode a frame at each step of the rebuild:
            if source.update_encoding_selection.called:
                source.make_data_packet(0, 0, image, "rgb32", 1, typedict())
            return rgb if name == "enc_rgb" else None

        with patch.object(compress, "get_codec", get_codec):
            source.init_encoders()
            source.init_encoders()
        rgb.encode.assert_called()

    @staticmethod
    def make_cancellable_source() -> WindowSource:
        source = object.__new__(WindowSource)
        source.wid = 1
        source._sequence = 5
        source._damage_cancelled = 0
        source._damage_delayed = None
        source.encode_queue = []
        source.refresh_controller = RefreshController(
            compress.GLib, compress.monotonic, can_refresh=source.can_refresh, on_refresh=source.timer_full_refresh,
        )
        for timer in ("expire_timer", "may_send_timer", "soft_timer",
                      "timeout_timer", "av_sync_timer", "decode_error_refresh_timer"):
            setattr(source, timer, 0)
        source.statistics = SimpleNamespace(encoding_pending={})
        source.window = Mock()
        return source

    def test_update_without_room_in_the_mmap_area(self) -> None:
        # the second area can never hold the 800 bytes of the image:
        for size, refreshed in ((4096, True), (808, False)):
            with (self.subTest(size=size), patch.object(compress, "sleep"),
                  patch.object(compress.GLib, "idle_add") as idle_add):
                source = self.make_cancellable_source()
                source.suspended = False
                source.image_depth = 24
                source.cuda_device_context = None
                source.rgb_formats = ("BGRX", )
                source._encoders = {"mmap": source.mmap_encode}
                source._mmap = Mock(size=size)
                source._mmap.write_data.return_value = ()
                source.window_dimensions = 40, 30
                source.damage = Mock()
                image = ImageWrapper(3, 4, 20, 10, (bytes(800), ), "BGRX", 24, 80)
                self.assertIsNone(source.make_data_packet(0, 0, image, "mmap", 5, typedict()))
                # what the main loop does next:
                for later in idle_add.call_args_list:
                    later.args[0](*later.args[1:])
                self.assertEqual([item.args[:4] for item in source.damage.mock_calls], [(0, 0, 40, 30)] if refreshed else [])

    def test_dropping_a_delayed_region_acknowledges_it(self) -> None:
        # nothing else will: `send_delayed_regions` is never going to run for it,
        # and a wayland client throttles its rendering on that acknowledgement
        source = self.make_cancellable_source()
        source._damage_delayed = "some delayed regions"

        source.cancel_damage()

        self.assertIsNone(source._damage_delayed)
        source.window.acknowledge_changes.assert_called_once_with()

    def test_cancelling_without_a_delayed_region_acknowledges_nothing(self) -> None:
        # anything already extracted was acknowledged before it was extracted,
        # so there is nothing outstanding to answer for here
        source = self.make_cancellable_source()

        source.cancel_damage()

        source.window.acknowledge_changes.assert_not_called()

    def test_network_thread_cancellation_acknowledges_on_the_main_thread(self) -> None:
        for delayed in (False, True):
            with self.subTest(delayed=delayed):
                source = self.make_cancellable_source()
                if delayed:
                    source._damage_delayed = "some delayed regions"
                window = source.window
                ack_threads = []
                window.acknowledge_changes.side_effect = lambda: ack_threads.append(current_thread())

                with patch.object(compress.GLib, "idle_add") as idle_add:
                    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="parse") as executor:
                        executor.submit(source.cancel_damage).result(timeout=5)

                    self.assertIsNone(source._damage_delayed)
                    window.acknowledge_changes.assert_not_called()
                    if not delayed:
                        idle_add.assert_not_called()
                        continue
                    idle_add.assert_called_once_with(window.acknowledge_changes)
                    # Cleanup can clear the source's window before the main loop runs.
                    source.window = None
                    callback = idle_add.call_args.args[0]
                    callback()

                window.acknowledge_changes.assert_called_once_with()
                self.assertEqual(ack_threads, [current_thread()])

    @patch.object(compress, "monotonic", return_value=100)
    def test_automatic_screen_quality_is_promoted(self, _monotonic) -> None:
        for content_types in ((), ("browser",), ("desktop",)):
            with self.subTest(content_types=content_types):
                source = self.make_source(content_types)
                options = {}
                assigned = source.assign_sq_options(options)
                self.assertEqual(assigned["quality"], 100)
                self.assertNotIn("quality", options)

    @patch.object(compress, "monotonic", return_value=100)
    def test_natural_content_quality_is_not_promoted(self, _monotonic) -> None:
        for content_types in (("video",), ("picture",)):
            with self.subTest(content_types=content_types):
                source = self.make_source(content_types)
                assigned = source.assign_sq_options({})
                self.assertEqual(assigned["quality"], 80)

    @patch.object(compress, "monotonic", return_value=100)
    def test_explicit_or_fixed_quality_is_not_promoted(self, _monotonic) -> None:
        source = self.make_source(("browser",))
        assigned = source.assign_sq_options({"quality": 80})
        self.assertEqual(assigned["quality"], 80)

        source._fixed_quality = 80
        assigned = source.assign_sq_options({})
        self.assertEqual(assigned["quality"], 80)

        source._fixed_quality = -1
        source._quality_hint = 80
        assigned = source.assign_sq_options({})
        self.assertEqual(assigned["quality"], 80)

    @patch.object(compress, "monotonic", return_value=100)
    def test_downscaled_quality_is_discounted(self, _monotonic) -> None:
        # ie: a client using `--desktop-scaling=0.2`
        for content_types in ((), ("desktop",), ("video",)):
            with self.subTest(content_types=content_types):
                source = self.make_source(content_types)
                source.client_render_size = 768, 432
                source._current_quality = 100
                assigned = source.assign_sq_options({})
                self.assertEqual(assigned["quality"], 80)

    @patch.object(compress, "monotonic", return_value=100)
    def test_downscaled_idle_bonus_does_not_absorb_the_discount(self, _monotonic) -> None:
        source = self.make_source(("desktop",))
        source.client_render_size = 768, 432
        # idle for 10 seconds: +250
        source.statistics.last_packet_time = 90
        assigned = source.assign_sq_options({})
        self.assertEqual(assigned["quality"], 80)

    @patch.object(compress, "monotonic", return_value=100)
    def test_small_render_size_difference_is_not_downscaled(self, _monotonic) -> None:
        source = self.make_source(("desktop",))
        source.client_render_size = 3830, 2150
        self.assertFalse(source.is_downscaled())
        self.assertEqual(source.assign_sq_options({})["quality"], 100)

    @patch.object(compress, "monotonic", return_value=100)
    def test_stale_render_size_is_not_downscaled(self, _monotonic) -> None:
        # the render size of the window before it was resized, ie: from 1x1:
        source = self.make_source(("desktop",))
        source.client_render_size = 1, 1
        self.assertFalse(source.is_downscaled())
        self.assertEqual(source.assign_sq_options({})["quality"], 100)

    @patch.object(compress, "monotonic", return_value=100)
    def test_downscaled_explicit_quality_is_honoured(self, _monotonic) -> None:
        source = self.make_source(("desktop",))
        source.client_render_size = 768, 432
        self.assertEqual(source.assign_sq_options({"quality": 100})["quality"], 100)

        source._fixed_quality = 100
        self.assertEqual(source.assign_sq_options({})["quality"], 100)

        # `update_quality` copies the hint to the current quality:
        source._fixed_quality = -1
        source._quality_hint = 100
        source._current_quality = 100
        self.assertEqual(source.assign_sq_options({})["quality"], 100)

        source._quality_hint = -1
        source._current_quality = 80
        source._fixed_min_quality = 100
        self.assertEqual(source.assign_sq_options({})["quality"], 100)

    @patch.object(compress, "monotonic", return_value=100)
    def test_auto_encoding_uses_assigned_quality(self, _monotonic) -> None:
        encodings = ("jpeg", "webp")
        source = self.make_source(("browser",))
        options = source.assign_sq_options({})
        self.assertEqual(options["quality"], 100)
        self.assertEqual(source.do_get_auto_encoding(1024, 1024, options, "", encodings), "webp")

        options = source.assign_sq_options({"quality": 80})
        self.assertEqual(options["quality"], 80)
        self.assertEqual(source.do_get_auto_encoding(1024, 1024, options, "", encodings), "jpeg")

    @patch.object(compress, "TRUE_LOSSLESS", False)
    def test_lossless_quality_never_uses_jpeg(self) -> None:
        source = self.make_source()
        options = {"quality": 100, "speed": 50}
        self.assertEqual(source.do_get_auto_encoding(1024, 1024, options, "", ("jpeg", "png")), "png")

        source.supports_transparency = True
        source.common_encodings = ("jpega", "png")
        self.assertEqual(source.get_transparent_encoding(1024, 1024, options, "auto"), "png")

    def test_continuous_tone_encoding(self) -> None:
        encodings = ("jpeg", "webp", "jph")
        cases = (
            (("picture",), 30, 20, False, 640, 360, "jph"),
            (("picture",), 50, 20, False, 640, 360, "jph"),
            (("picture",), 51, 20, False, 640, 360, "webp"),
            (("picture",), 50, 50, False, 640, 360, "webp"),
            (("video",), 30, 20, False, 640, 360, "jph"),
            (("browser",), 30, 20, False, 640, 360, "webp"),
            ((), 30, 20, False, 640, 360, "webp"),
            (("picture",), 30, 20, True, 640, 360, "webp"),
            (("browser",), 30, 20, False, 1024, 1024, "jpeg"),
            (("picture",), 100, 20, False, 640, 360, "webp"),
        )
        for content_types, quality, speed, alpha, width, height, expected in cases:
            with self.subTest(
                content_types=content_types, quality=quality, speed=speed,
                alpha=alpha, size=(width, height),
            ):
                source = self.make_source(content_types)
                source._want_alpha = alpha
                options = {"quality": quality, "speed": speed}
                encoding = source.do_get_auto_encoding(width, height, options, "", encodings)
                self.assertEqual(encoding, expected)

    @patch.object(compress, "TRUE_LOSSLESS", False)
    def test_transparent_lossless_webp_ignores_size_cutoff(self) -> None:
        source = self.make_source(("browser",))
        source.common_encodings = ("webp", "jpega")
        size = (1024, 1024)
        self.assertEqual(source.get_transparent_encoding(*size, {"quality": 100}, "auto"), "webp")
        self.assertEqual(source.get_transparent_encoding(*size, {"quality": 80}, "auto"), "jpega")

    def test_client_properties_preserve_render_size(self) -> None:
        # the client only sends the properties that have changed:
        source = self.make_source()
        source.update_encoding_selection = Mock()
        for k, v in {
            "client_refresh_encodings": (), "client_full_frames": False,
            "window": SimpleNamespace(get=lambda _name, default: default),
            "encodings": ("rgb24", ), "core_encodings": ("rgb24", ), "rgb_formats": ("BGRX", ),
            "decoder_speed": typedict(), "full_csc_modes": typedict(), "_all_encoders": {}, "_encoders": {},
        }.items():
            setattr(source, k, v)
        source.do_set_client_properties(typedict({"encoding.render-size": (640, 480)}))
        self.assertEqual(source.client_render_size, (640, 480))
        source.do_set_client_properties(typedict({"encoding.transparency": False}))
        self.assertEqual(source.client_render_size, (640, 480))
        source.do_set_client_properties(typedict({"encoding.render-size": (800, 600)}))
        self.assertEqual(source.client_render_size, (800, 600))

    def test_scaled_windows_use_full_frames(self) -> None:
        # an area of the window does not match the same area of an image which will be scaled
        source = self.make_source()
        props = {"frame-scaled": True}
        source.window = SimpleNamespace(get=props.get)
        source.client_full_frames = False
        source.update_encoding_options = Mock()
        for scaled in (True, False):
            props["frame-scaled"] = scaled
            source.frame_scaled_changed(source.window)
            self.assertEqual(source.full_frames_only, scaled)
        self.assertEqual(source.update_encoding_options.call_count, 2)
        # the client's own setting is preserved:
        source.client_full_frames = True
        source.frame_scaled_changed(source.window)
        self.assertTrue(source.full_frames_only)

    @staticmethod
    def fake_image(_x: int, _y: int, w: int, h: int):
        return Mock(get_width=lambda: w, get_height=lambda: h)

    def test_large_updates_are_split(self) -> None:
        source = self.make_source()
        window = source.window = Mock()
        window.is_managed.return_value = True
        window.get = {}.get
        window.get_image.side_effect = self.fake_image
        source.wid = 1
        source._sequence = 0
        source.is_cancelled = lambda _sequence=0: False
        source.image_filter = Mock()

        def update(ww: int, wh: int, *area) -> tuple:
            """ returns the areas requested, after checking that the clients accept them """
            source.may_update_window_dimensions = lambda: (ww, wh)
            window.get_image.reset_mock()
            with patch.object(compress, "check_main_thread"):
                source.process_damage_region(0, *(area or (0, 0, ww, wh)), "png", {})
            areas = tuple(call.args for call in window.get_image.call_args_list)
            for _x, _y, w, h in areas:
                check_image_size(w, h)
                self.assertLessEqual(w * h, MAX_IMAGE_PIXELS)
            return areas
        self.assertEqual(update(8192, 8192), ((0, 0, 8192, 8192), ))
        self.assertEqual(update(16384, 200), ((0, 0, 16384, 200), ))
        self.assertEqual(update(20000, 200), ((0, 0, 8192, 200), (8192, 0, 8192, 200), (16384, 0, 3616, 200)))
        self.assertEqual(update(20000, 200, 100, 10, 19000, 50),
                         ((100, 10, 8192, 50), (8292, 10, 8192, 50), (16484, 10, 2616, 50)))
        self.assertEqual(update(9000, 9000),
                         ((0, 0, 8192, 8192), (8192, 0, 808, 8192), (0, 8192, 8192, 808), (8192, 8192, 808, 808)))
        # small updates of large windows do not need it:
        self.assertEqual(update(20000, 200, 19000, 0, 100, 100), ((19000, 0, 100, 100), ))

    def test_partial_images(self) -> None:
        # the image does not cover the areas of the window which only show subsurfaces
        source = self.make_source()
        window = source.window = Mock()
        window.is_managed.return_value = True
        window.get = {"image-area": (40, 30, 300, 200)}.get
        window.get_image.side_effect = self.fake_image
        source.wid = 1
        source._sequence = 0
        source.is_cancelled = lambda _sequence=0: False
        source.painted = lambda *_args: None
        source.image_filter = Mock(process_image=lambda image, callback: callback(image))
        source.may_update_window_dimensions = lambda: (380, 260)
        source.get_transparent_encoding = lambda *_args: "png"

        def update(*area, encoding="jpeg") -> tuple:
            source.process_damage_image = Mock()
            window.get_image.reset_mock()
            with patch.object(compress, "check_main_thread"):
                source.process_damage_region(0, *area, encoding, {})
            calls = [call.args for call in source.process_damage_image.call_args_list]
            # the client only updates its window once it has everything:
            self.assertEqual([args[6] for args in calls], list(reversed(range(len(calls)))))
            for args in calls:
                self.assertNotIn("scaled-damage-size", args[5])
            return tuple(call.args + (args[3], ) for call, args in zip(window.get_image.call_args_list, calls))
        image_only = ((140, 130, 50, 50, "jpeg"), )
        self.assertEqual(update(140, 130, 50, 50), image_only)
        self.assertEqual(update(40, 30, 300, 200), ((40, 30, 300, 200, "jpeg"), ))
        self.assertEqual(update(0, 0, 380, 260), (
            (0, 0, 380, 30, "png"), (0, 30, 40, 200, "png"), (340, 30, 40, 200, "png"), (0, 230, 380, 30, "png"),
            (40, 30, 300, 200, "jpeg"),
        ))
        self.assertEqual(update(30, 40, 20, 10), ((30, 40, 10, 10, "png"), (40, 40, 10, 10, "jpeg")))
        self.assertEqual({encoding for *_, encoding in update(0, 0, 380, 260, encoding="mmap")}, {"mmap"})

    def test_large_scaled_updates_are_split(self) -> None:
        source = self.make_source()
        source.window = Mock()
        source.window.get = {"frame-scaled": True}.get
        source.wid = 1
        source.is_cancelled = lambda _sequence=0: False
        source.painted = lambda *_args: None
        source.image_filter = Mock(process_image=lambda image, callback: callback(image))
        for (ww, wh), (iw, ih), count in (
                ((300, 200), (600, 400), 1),
                # only the window is too big:
                ((12000, 9000), (120, 90), 4),
                # only the image is too big:
                ((300, 300), (9000, 9000), 4),
                ((100, 1), (30000, 1), 4),
                ((8193, 8193), (8192, 8193), 4),
                # we can't use less than one pixel:
                ((1, 1), (20000, 1), 0),
        ):
            with self.subTest(window=(ww, wh), image=(iw, ih)):
                def get_image(x: int, y: int, w: int, h: int):
                    # same as `get_image_area` for Wayland:
                    sizes = (ceil((p + s) * i / t) - p * i // t for p, s, i, t in ((x, w, iw, ww), (y, h, ih, wh)))
                    return Mock(get_width=Mock(return_value=next(sizes)), get_height=Mock(return_value=next(sizes)))
                source._sequence = 0
                source.window.get_image = get_image
                source.may_update_window_dimensions = lambda size=(ww, wh): size
                source.process_damage_image = Mock()
                options = {}
                with patch.object(compress, "check_main_thread"):
                    source.process_damage_region(0, 0, 0, ww, wh, "png", options)
                calls = source.process_damage_image.call_args_list
                self.assertEqual([call.args[-1] for call in calls], list(reversed(range(count))))
                pixels = 0
                for call in calls:
                    image, _coding, _sequence, image_options = call.args[2:6]
                    w, h = image_options.get("scaled-damage-size", (image.get_width(), image.get_height()))
                    pixels += w * h
                    for size in ((w, h), (image.get_width(), image.get_height())):
                        check_image_size(*size)
                        self.assertLessEqual(size[0] * size[1], MAX_IMAGE_PIXELS)
                self.assertEqual(pixels, ww * wh if count else 0)
                # the caller can use the same options for other areas:
                self.assertEqual(options, {})

    def test_flush_of_split_updates(self) -> None:
        source = self.make_source()
        source.window = Mock()
        source.window.get.return_value = False
        source.window.get_image = self.fake_image
        source.wid = 1
        source._sequence = 0
        source.is_cancelled = lambda _sequence=0: False
        source.may_update_window_dimensions = lambda: (20000, 200)
        source.painted = lambda *_args: None
        source.image_filter = Mock(process_image=lambda image, callback: callback(image))
        source.process_damage_image = Mock()
        with patch.object(compress, "check_main_thread"):
            source.process_damage_region(0, 0, 0, 20000, 100, "png", {}, flush=1)
            source.process_damage_region(0, 0, 150, 10, 10, "png", {}, flush=0)
        self.assertEqual([call.args[-1] for call in source.process_damage_image.call_args_list], [3, 2, 1, 0])

    def test_opaque_region_of_a_scaled_image(self) -> None:
        for opaque, pixel_format in {((0, 0, 32, 32), ): "BGRA", ((0, 0, 64, 64), ): "BGRX"}.items():
            source = self.make_source()
            source.has_alpha = True
            source.discard_alpha = False
            source.is_cancelled = lambda _sequence: False
            source.window_dimensions = 64, 64
            source._opaque_region = opaque
            source.do_process_damage_image = Mock()
            # the image is smaller than the window:
            image = ImageWrapper(0, 0, 32, 32, (b"0" * 32 * 32 * 4, ), "BGRA", 32, 32 * 4)
            source.process_damage_image(0, 0, image, "rgb32", 1, {"scaled-damage-size": (64, 64)})
            self.assertEqual(image.get_pixel_format(), pixel_format)

    def test_maximized_follows_window(self) -> None:
        source = self.make_source()
        source.maximized = False
        source.window = SimpleNamespace(get_property=lambda name: {"maximized": True}[name])
        source.reconfigure = Mock()
        source._maximized_changed(source.window)
        self.assertTrue(source.maximized)
        source.reconfigure.assert_called_once_with(True)


class EncodingPolicyWrapperTest(unittest.TestCase):

    def setUp(self):
        self.enterContext(patch.multiple(
            compress, HARDCODED_ENCODING="", WEBP_EFFICIENCY_CUTOFF=512*1024,
            TRANSPARENCY_ENCODINGS=("webp", "png", "rgb32", "jpega"),
        ))

    @staticmethod
    def make_source(**changes):
        source = CompressTest.make_source()
        source.common_encodings = ("rgb24", "rgb32", "webp", "jpeg", "jpega", "png", "png/P", "png/L")
        source._encoders = dict.fromkeys(source.common_encodings)
        source._encoding_hint = ""
        source._mmap = None
        source.strict = False
        source.__dict__.update(changes)
        return source

    def test_strategy_identifiers_bind_existing_methods(self):
        for changes, name in (
            ({"_encoding_hint": "png"}, "encoding_is_hint"),
            ({"_encoding_hint": "missing", "_mmap": True}, "encoding_is_mmap"),
            ({"encoding": "png/L"}, "encoding_is_pngL"),
            ({"encoding": "png/P"}, "encoding_is_pngP"),
            ({"encoding": "rgb", "strict": True}, "encoding_is_rgb24"),
            ({"encoding": "rgb", "_want_alpha": True}, "encoding_is_rgb32"),
            ({"encoding": "png", "strict": True}, "get_strict_encoding"),
            ({"encoding": "grayscale", "_want_alpha": True}, "encoding_is_grayscale"),
            ({"_want_alpha": True}, "get_transparent_encoding"),
            ({}, "get_auto_encoding"),
            ({"encoding": "jpeg"}, "get_current_or_rgb"),
        ):
            with self.subTest(changes=changes):
                source = self.make_source(**changes)
                getter = source.get_best_encoding_impl()
                self.assertEqual(getter, getattr(source, name))
                self.assertEqual(getter.__name__, name)

    def test_selected_getters_read_live_hint_and_override(self):
        source = self.make_source(_encoding_hint="png")
        getter = source.get_best_encoding_impl()
        source._encoding_hint = "jpeg"
        self.assertEqual(getter(), "jpeg")
        with patch.object(compress, "HARDCODED_ENCODING", "png"):
            getter = source.get_best_encoding_impl()
            self.assertEqual(getter, source.hardcoded_encoding)
            with patch.object(compress, "HARDCODED_ENCODING", "jpeg"):
                self.assertEqual(getter(), "jpeg")

    def test_video_source_keeps_default_strategy_hook(self):
        from xpra.server.window.video_compress import WindowVideoSource
        source = object.__new__(WindowVideoSource)
        source.__dict__.update(vars(self.make_source()))
        source.window_type = set()
        source.common_video_encodings = ("h264",)
        source.supports_scrolling = False
        self.assertEqual(source.get_best_encoding_impl(), source.get_best_encoding_video)
        source._want_alpha = True
        self.assertEqual(source.get_best_encoding_impl(), source.get_transparent_encoding)
        source._want_alpha = False
        source.content_types = ("lossless",)
        self.assertEqual(source.get_best_encoding_impl(), source.get_auto_encoding)

    def test_automatic_selection_honors_region_options_and_candidates(self):
        source = self.make_source(_current_quality=100)
        # Missing region quality retains its existing default of zero.
        self.assertEqual(source.get_auto_encoding(1024, 1024, {}), "jpeg")
        self.assertEqual(source.get_auto_encoding(1024, 1024, {"quality": 100}), "webp")
        self.assertEqual(source.do_get_auto_encoding(1024, 1024, {}, "", ("png",)), "png")
        options = {"quality": 80, "speed": 30}
        self.assertEqual(source.get_auto_encoding(1024, 1024, options), "jpeg")
        self.assertEqual(options, {"quality": 80, "speed": 30})

    def test_screen_content_takes_precedence_over_natural_content(self):
        source = self.make_source(common_encodings=("webp", "jpeg", "jph"))
        source.content_types = ("picture",)
        self.assertEqual(source.get_auto_encoding(640, 360, {"quality": 50, "speed": 49}), "jph")
        source.content_types = ("picture", "browser")
        self.assertEqual(source.get_auto_encoding(640, 360, {"quality": 50, "speed": 49}), "webp")

    def test_transparent_selection_uses_current_quality_and_settings(self):
        source = self.make_source(common_encodings=("webp", "jpega", "png"), _current_quality=100)
        self.assertEqual(source.get_transparent_encoding(1024, 1024, {}, "auto"), "webp")
        source._current_quality = 80
        self.assertEqual(source.get_transparent_encoding(1024, 1024, {}, "auto"), "jpega")
        with patch.object(compress, "TRANSPARENCY_ENCODINGS", ("png",)):
            self.assertEqual(source.get_transparent_encoding(1024, 1024, {}, "auto"), "png")
        with patch.object(compress, "WEBP_EFFICIENCY_CUTOFF", 1024*1024):
            self.assertEqual(source.get_transparent_encoding(1024, 1024, {}, "auto"), "webp")
            self.assertEqual(source.get_auto_encoding(1024, 1024, {"quality": 80}), "webp")

    def test_transparent_fallback_delegates_to_automatic_override(self):
        source = self.make_source(common_encodings=("h264",))
        source.get_auto_encoding = Mock(return_value="custom")
        options = {"quality": 80}
        self.assertEqual(source.get_transparent_encoding(640, 480, options, ""), "custom")
        source.get_auto_encoding.assert_called_once_with(640, 480, options, "")
        self.assertIs(source.get_auto_encoding.call_args.args[2], options)

    def test_simple_paths_do_not_need_window_state(self):
        source = object.__new__(WindowSource)
        self.assertEqual(source.get_transparent_encoding(640, 480, {}, "webp"), "webp")
        with self.assertRaisesRegex(ValueError, "no options to choose from"):
            source.do_get_auto_encoding(640, 480, {}, "", ())


if __name__ == "__main__":
    unittest.main()
