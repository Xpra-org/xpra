#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.util.objects import typedict
from xpra.codecs.image import ImageWrapper


def make_backing(w=100, h=100):
    from xpra.cairo.backing_base import CairoBackingBase

    class TestBacking(CairoBackingBase):
        RGB_MODES = ("BGRA", "BGRX", "BGR", "RGB", "RGBA", "RGBX")

        def _do_paint_rgb(self, *args) -> None:
            self.painted_rgb.append(args)

        def with_gfx_context(self, function, *args) -> None:
            function(None, *args)

        def repaint(self, x, y, w, h) -> None:
            pass

        def update_fps_buffer(self, width, height, pixels) -> None:
            pass

    backing = TestBacking(1, False)
    backing.painted_rgb = []
    backing.border = None
    backing.init(w, h, w, h)
    return backing


class Callbacks(list):

    def __init__(self):
        super().__init__()
        self.results = []
        self.append(lambda success, message="": self.results.append((success, message)))


def rgb_image(w, h, rowstride=0, size=0, pixel_format="BGRX"):
    rowstride = rowstride or w * 4
    return ImageWrapper(0, 0, w, h, (bytes(size or rowstride * h), ), pixel_format, 24, rowstride, 4)


def yuv_image(w, h, planes=3, short=False):
    sizes = (w * h, (w // 2) * (h // 2), (w // 2) * (h // 2))
    pixels = tuple(bytes(size - (1 if short and i == 2 else 0)) for i, size in enumerate(sizes[:planes]))
    strides = (w, w // 2, w // 2)[:planes]
    return ImageWrapper(0, 0, w, h, pixels, "YUV420P", 24, strides, 1, ImageWrapper.PLANAR_3)


class BackingValidationTest(unittest.TestCase):

    def test_rgb_buffer(self):
        backing = make_backing()
        args = (0, 0, 10, 10, 10, 10)
        backing.ui_paint_rgb("rgb", "BGRX", bytes(400), *args, 40, typedict(), Callbacks())
        # rowstride 0 means tightly packed:
        backing.ui_paint_rgb("rgb", "BGRX", bytes(400), *args, 0, typedict(), Callbacks())
        self.assertEqual(len(backing.painted_rgb), 2)
        for rgb_format, size, rowstride in (
            ("BGRX", 399, 40),
            ("BGRX", 400, 36),
            ("RGB", 299, 30),
            ("XYZ", 400, 40),
        ):
            with self.assertRaises(ValueError):
                backing.ui_paint_rgb("rgb", rgb_format, bytes(size), *args, rowstride, typedict(), Callbacks())
        self.assertEqual(len(backing.painted_rgb), 2)

    def test_draw_rgb_validates_decompressed(self):
        from xpra.net import compression
        compression.init_all()
        if "lz4" not in compression.get_enabled_compressors():
            self.skipTest("no lz4")
        backing = make_backing()
        # valid lz4 data, but too short for the update:
        data = compression.get_compressor("lz4")(bytes(100), 1)[1]
        with self.assertRaises(ValueError):
            backing.draw_region(0, 0, 10, 10, "rgb32", data, 40, typedict({"lz4": 1, "rgb_format": "BGRX"}), Callbacks())

    def test_scaled_rgb(self):
        backing = make_backing()
        callbacks = Callbacks()
        options = typedict({"rgb_format": "BGRX", "scaled_size": (5, 4)})
        backing.draw_region(0, 0, 10, 8, "rgb32", bytes(5 * 4 * 4), 20, options, callbacks)
        self.assertEqual(callbacks.results, [(True, "")])
        # x, y, width, height, render width, render height, rowstride:
        self.assertEqual(backing.painted_rgb[0][3:10], (0, 0, 5, 4, 10, 8, 20))

    def test_decoded_image(self):
        backing = make_backing()
        # YUV images go through the csc step, which we don't need here:
        backing.video_painted = []
        backing.do_video_paint = lambda *args: backing.video_painted.append(args)
        callbacks = Callbacks()
        backing.paint_image_wrapper("jpeg", rgb_image(10, 10), 0, 0, 10, 10, typedict(), callbacks)
        backing.paint_image_wrapper("jpeg", yuv_image(10, 10), 0, 0, 10, 10, typedict(), callbacks)
        self.assertEqual(len(backing.painted_rgb), 1)
        self.assertEqual(len(backing.video_painted), 1)
        # the image can be the scaled size:
        backing.paint_image_wrapper("jpeg", rgb_image(5, 5), 0, 0, 10, 10, typedict({"scaled_size": (5, 5)}), callbacks)
        for img, options in (
            (rgb_image(10, 9), {}),
            (rgb_image(5, 5), {"scaled_size": (6, 6)}),
            (rgb_image(10, 10, 36), {}),
            (rgb_image(10, 10, size=399), {}),
            (yuv_image(10, 10, 2), {}),
            (yuv_image(10, 10, short=True), {}),
        ):
            with self.assertRaises(ValueError, msg=f"{img} accepted with {options=}"):
                backing.paint_image_wrapper("jpeg", img, 0, 0, 10, 10, typedict(options), callbacks)
            # the image is freed:
            self.assertTrue(img.freed)

    def test_outside(self):
        backing = make_backing()
        for x, y, w, h, outside in (
            (0, 0, 10, 10, False),
            (95, 95, 10, 10, False),
            (-5, -5, 10, 10, False),
            (100, 0, 10, 10, True),
            (0, 100, 10, 10, True),
            (-10, 0, 10, 10, True),
            (0, -10, 10, 10, True),
        ):
            callbacks = Callbacks()
            backing.painted_rgb = []
            backing.draw_region(x, y, w, h, "rgb32", bytes(w * h * 4), w * 4, typedict({"rgb_format": "BGRX"}), callbacks)
            if outside:
                self.assertEqual(backing.painted_rgb, [], f"{w}x{h} at {x},{y} painted")
                self.assertEqual(callbacks.results, [(-1, "outside the backing")])
            else:
                self.assertEqual(len(backing.painted_rgb), 1, f"{w}x{h} at {x},{y} not painted")
        # not before the backing is sized:
        backing.size = (0, 0)
        self.assertFalse(backing.is_outside(200, 200, 10, 10, typedict()))

    def video_backing(self, img):
        backing = make_backing()
        decoded = []

        class FakeDecoder:
            def get_encoding(self):
                return "h264"

            def get_width(self):
                return 10

            def get_height(self):
                return 10

            def get_colorspace(self):
                return "YUV420P"

            def get_type(self):
                return "fake"

            def decompress_image(self, data, options):
                decoded.append(data)
                return img

            def clean(self):
                pass

        backing._decoder_lock = Lock()
        backing._video_decoder = FakeDecoder()
        backing.video_painted = []
        backing.do_video_paint = lambda *args: backing.video_painted.append(args)
        return backing, decoded

    def test_video_outside_is_decoded(self):
        backing, decoded = self.video_backing(yuv_image(10, 10))
        callbacks = Callbacks()
        backing.paint_with_video_decoder("h264", b"frame", 100, 0, 10, 10, typedict({"frame": 1}), callbacks)
        self.assertEqual(decoded, [b"frame"])
        self.assertEqual(backing.video_painted, [])
        self.assertEqual(callbacks.results, [(-1, "outside the backing")])
        # inside:
        backing.paint_with_video_decoder("h264", b"frame", 0, 0, 10, 10, typedict({"frame": 2}), Callbacks())
        self.assertEqual(len(backing.video_painted), 1)

    def test_video_invalid_image(self):
        for img in (yuv_image(10, 8), yuv_image(10, 10, short=True), yuv_image(10, 10, 2), rgb_image(10, 10, size=399)):
            backing, decoded = self.video_backing(img)
            callbacks = Callbacks()
            backing.paint_with_video_decoder("h264", b"frame", 0, 0, 10, 10, typedict({"frame": 1}), callbacks)
            self.assertEqual(backing.video_painted, [])
            self.assertEqual(len(callbacks.results), 1)
            self.assertFalse(callbacks.results[0][0])
            self.assertIn("invalid decoded image", callbacks.results[0][1])
            # the decoder is discarded:
            self.assertIsNone(backing._video_decoder)
            self.assertTrue(img.freed)

    def test_video_decoder_state_error(self):
        from xpra.codecs.constants import CodecStateException

        def fail(*_args):
            raise CodecStateException("decoder is closed")
        # the server must be told, even if there are more frames queued up:
        for options in ({"frame": 1}, {"frame": 1, "delayed": 1}):
            backing, _ = self.video_backing(None)
            backing._video_decoder.decompress_image = fail
            callbacks = Callbacks()
            backing.paint_with_video_decoder("h264", b"frame", 0, 0, 10, 10, typedict(options), callbacks)
            self.assertEqual(len(callbacks.results), 1)
            self.assertFalse(callbacks.results[0][0])
            self.assertIn("decoder is closed", callbacks.results[0][1])
            self.assertIsNone(backing._video_decoder)

    def test_video_decoder_buffer_errors(self):
        # the exceptions raised by `PyObject_GetBuffer`:
        for error in (TypeError, BufferError):
            with self.subTest(error=error.__name__):
                backing, _ = self.video_backing(None)
                backing._video_decoder.decompress_image = Mock(side_effect=error("bad buffer"))
                callbacks = Callbacks()
                backing.paint_with_video_decoder("h264", b"frame", 0, 0, 10, 10, typedict({"frame": 1}), callbacks)
                self.assertEqual(callbacks.results, [(False, "decoding error: bad buffer")])
                self.assertIsNone(backing._video_decoder)

    def test_choose_hardware_decoder(self):
        from xpra.client.gui.window.backing import choose_decoder
        from xpra.codecs.constants import VideoSpec

        mf = VideoSpec(codec_class=Mock, codec_type="mf", encoding="vp9", setup_cost=50, cpu_cost=0, gpu_cost=100)
        vpx = VideoSpec(codec_class=Mock, codec_type="vpx", encoding="vp9", setup_cost=20)
        candidates = [vpx, mf]
        self.assertIs(choose_decoder(candidates), mf)
        with patch.object(mf, "get_runtime_factor", return_value=0):
            self.assertIs(choose_decoder(candidates), vpx)
        mf.setup_cost += 20
        self.assertIs(choose_decoder(candidates), vpx)
        mf.setup_cost = 50
        self.assertIs(choose_decoder(candidates, max_setup_cost=30), vpx)

    def test_video_decoder_lost(self):
        from xpra.client.gui.window import backing as backing_module
        from xpra.codecs.constants import EncodingNotSupported, VideoSpec

        class LostDecoder:
            def init_context(self, *_args):
                raise EncodingNotSupported("lost")

            def clean(self):
                pass

        spec = VideoSpec(codec_class=LostDecoder, codec_type="lost", encoding="h264",
                         input_colorspace="YUV420P", output_colorspaces=("BGRX", ))
        helper = SimpleNamespace(get_server_full_csc_modes_for_rgb=lambda *_args: {"h264": ["YUV420P"]})
        backing = make_backing()
        changed = []
        backing.on_video_decoders_changed = lambda: changed.append(True)

        def h264_modes():
            return backing.get_encoding_properties()["encoding.full_csc_modes"]["h264"]
        with (
            patch.object(backing_module, "getVideoHelper", return_value=helper),
            patch.dict(backing_module.VIDEO_DECODERS, {"h264": {"YUV420P": [spec]}}, clear=True),
        ):
            self.assertEqual(h264_modes(), ["YUV420P"])
            backing.paint_with_video_decoder("h264", b"frame", 0, 0, 10, 10, typedict(), Callbacks())
            self.assertEqual(changed, [True])
            # the server must not be offered this mode again:
            self.assertEqual(h264_modes(), [])


def main():
    unittest.main()


if __name__ == '__main__':
    main()
