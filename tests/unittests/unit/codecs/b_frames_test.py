#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from importlib import import_module
from unittest.mock import patch

from xpra.codecs.checks import make_test_image
from xpra.codecs.constants import EncodingNotSupported, VideoSpec
from xpra.util.objects import typedict

WIDTH, HEIGHT = 640, 480


class BFramesTest(unittest.TestCase):

    def load(self, name: str):
        try:
            return import_module(f"xpra.codecs.{name}")
        except ImportError:
            self.skipTest(f"{name} is not available")

    def test_libva_refuses_delayed_streams(self):
        # this is verified before accessing the device, so this does not need a GPU:
        decoder = self.load("libva.decoder").Decoder()
        self.addCleanup(decoder.clean)
        for options in ({"delayed": 2}, {"delayed": 2, "b-frames": True}):
            with self.assertRaisesRegex(EncodingNotSupported, "out of order"):
                decoder.init_context("h264", WIDTH, HEIGHT, "YUV420P", typedict(options))

    def test_libva_accepts_late_frames(self):
        decoder = self.load("libva.decoder").Decoder()
        self.addCleanup(decoder.clean)
        try:
            decoder.init_context("h264", WIDTH, HEIGHT, "YUV420P", typedict({"delayed": 2, "b-frames": False}))
        except (EncodingNotSupported, RuntimeError) as e:
            # there may not be a usable device
            self.assertNotIn("out of order", str(e))

    def test_x264_b_frames_option(self):
        encoder_class = self.load("x264.encoder").Encoder
        for b_frames in (False, True):
            encoder = encoder_class()
            self.addCleanup(encoder.clean)
            options = typedict({"b-frames": b_frames, "content-types": ("video", ), "speed": 30, "quality": 50})
            encoder.init_context("h264", WIDTH, HEIGHT, "YUV420P", options)
            packets = []
            for _ in range(20):
                data, client_options = encoder.compress_image(make_test_image("YUV420P", WIDTH, HEIGHT), options)
                if data:
                    packets.append(client_options)
            self.assertTrue(packets)
            if packets[0].get("delayed", 0) > 0:
                self.assertEqual(packets[0].get("b-frames"), b_frames)
            for client_options in packets[1:]:
                self.assertNotIn("b-frames", client_options)

    def test_x264_flush(self):
        # the server flushes the encoder using the number of the last packet it received,
        # and it can continue using the same encoder afterwards:
        encoder_class = self.load("x264.encoder").Encoder
        decoder_class = self.load("openh264.decoder").Decoder
        image = make_test_image("YUV420P", WIDTH, HEIGHT)
        for b_frames in (False, True):
            encoder = encoder_class()
            self.addCleanup(encoder.clean)
            options = typedict({"b-frames": b_frames, "content-types": ("video", ), "speed": 30, "quality": 50})
            encoder.init_context("h264", WIDTH, HEIGHT, "YUV420P", options)
            for burst in (12, 7, 12):
                with self.subTest(b_frames=b_frames, burst=burst):
                    packets = []
                    for _ in range(burst):
                        data, client_options = encoder.compress_image(image, options)
                        if data:
                            packets.append((data, client_options))
                    self.assertGreater(client_options.get("delayed", 0), 0)
                    frame = client_options["frame"]
                    while client_options.get("delayed", 0) > 0:
                        data, client_options = encoder.flush(frame)
                        self.assertTrue(data)
                        packets.append((data, client_options))
                    self.assertEqual(len(packets), burst)
                    # the client uses a new decoder for each new stream:
                    self.assertEqual(packets[0][1]["frame"], 0)
                    decoder = decoder_class()
                    self.addCleanup(decoder.clean)
                    decoder.init_context("h264", WIDTH, HEIGHT, "YUV420P", typedict(packets[0][1]))
                    pictures = [decoder.decompress_image(data, typedict(options)) for data, options in packets]
                    if not b_frames:
                        # the frames are late but in order, so the decoder must not hold on to them:
                        self.assertNotIn(None, pictures)
                    # nothing is left behind:
                    self.assertIsNotNone(pictures[-1])

    def test_client_b_frames_encodings(self):
        from xpra.client.subsystem import encoding

        def spec(name: str, b_frames: bool) -> VideoSpec:
            return VideoSpec(codec_class=object, codec_type=name, encoding="h264", b_frames=b_frames)

        yes = spec("yes", True)
        no = spec("no", False)
        for options, expected in (
                ({}, ()),
                ({"h264": {"YUV420P": [yes]}}, ("h264", )),
                ({"h264": {"YUV420P": [no]}}, ()),
                ({"h264": {"YUV420P": [yes, no]}}, ()),
                ({"h264": {"YUV420P": [yes], "YUV444P": [no]}}, ()),
                ({"h264": {"YUV420P": [yes]}, "vp8": {"YUV420P": [no]}}, ("h264", )),
        ):
            with patch.object(encoding, "getVideoHelper") as get_helper:
                helper = get_helper.return_value
                helper.get_decodings.return_value = tuple(options)
                helper.get_decoder_specs.side_effect = options.get
                self.assertEqual(encoding.get_b_frames_encodings(), expected, f"for {options}")
                with patch.object(encoding, "B_FRAMES", False):
                    self.assertEqual(encoding.get_b_frames_encodings(), ())

    def test_decoder_specs(self):
        for spec in self.load("openh264.decoder").get_specs():
            self.assertTrue(spec.b_frames)

    def get_x264_delay(self, frames=12, **kwargs) -> int:
        encoder = self.load("x264.encoder").Encoder()
        self.addCleanup(encoder.clean)
        options = typedict({k.replace("_", "-"): v for k, v in kwargs.items()})
        encoder.init_context("h264", WIDTH, HEIGHT, "YUV420P", options)
        delayed = 0
        for _ in range(frames):
            _, client_options = encoder.compress_image(make_test_image("YUV420P", WIDTH, HEIGHT), options)
            delayed = max(delayed, client_options.get("delayed", 0))
        return delayed

    def test_x264_delayed_frames(self):
        for speed in (0, 30, 59, 60, 100):
            for b_frames in (0, 1):
                for extra in ({}, {"h264.fast-decode": True}, {"bandwidth-limit": 1000 * 1000}):
                    options = {"speed": speed, "quality": 50, "b-frames": b_frames} | extra
                    with self.subTest(**options):
                        video = options | {"content-types": ("video", )}
                        self.assertLessEqual(self.get_x264_delay(**video), 2)
                        self.assertEqual(self.get_x264_delay(**video, max_delayed=0), 0)
                        if not b_frames:
                            text = options | {"content-types": ("text", )}
                            self.assertEqual(self.get_x264_delay(**text), 0)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
