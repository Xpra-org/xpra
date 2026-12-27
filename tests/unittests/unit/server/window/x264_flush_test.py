#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from importlib import import_module
from unittest.mock import Mock, patch

from xpra.codecs.codec_checks import make_test_image
from xpra.server.window.window_video_source import WindowVideoSource
from xpra.util import typedict


class X264FlushTest(unittest.TestCase):

    def test_flush_and_restart(self):
        self.run_bursts()

    def test_openh264_paints_last_picture(self):
        self.run_bursts(self.load("openh264.decoder").Decoder)

    def test_ffmpeg_paints_last_picture(self):
        self.run_bursts(self.load("ffmpeg.decoder").Decoder)

    def load(self, module):
        try:
            return import_module(f"xpra.codecs.{module}")
        except ImportError as e:
            self.skipTest(str(e))

    def run_bursts(self, decoder_class=None):
        x264 = self.load("x264.encoder")
        for b_frames in (0, 2):
            with self.subTest(b_frames=b_frames):
                encoder = x264.Encoder()
                self.addCleanup(encoder.clean)
                with patch.multiple(x264, TUNE="film", THREADS=4, MIN_SLICED_THREADS_SPEED=60):
                    self.check_bursts(encoder, b_frames, decoder_class)

    def check_bursts(self, encoder, b_frames, decoder_class):
        options = typedict({
            "b-frames": b_frames, "content-type": "video", "h264.profile": "main",
            "max-delayed": 4, "speed": 30, "quality": 85,
        })
        size = 128
        encoder.init_context("h264", size, size, "YUV420P", options)

        source = WindowVideoSource.__new__(WindowVideoSource)
        source._video_encoder = encoder
        source.video_stream_file = None
        source.b_frame_flush_timer = 0
        source.schedule_video_encoder_timer = Mock()
        source.schedule_video_encoder_flush = Mock()
        source.make_draw_packet = lambda _x, _y, _w, _h, _enc, data, _stride, opts, _options: (data.data, opts)
        timestamp = 0
        for burst in (1, 16, 2, 12):
            with self.subTest(burst=burst):
                packets = []
                source.queue_damage_packet = packets.append
                for i in range(burst):
                    image = make_test_image("YUV420P", size, size, (48 + i * 8, 128, 128))
                    timestamp += 40
                    image.set_timestamp(timestamp)
                    try:
                        data, client_options = encoder.compress_image(image, options)
                    finally:
                        image.free()
                    if data:
                        packets.append((data, client_options))
                if burst == 1 and not b_frames and not client_options.get("delayed"):
                    self.skipTest("x264 does not delay in-order frames on this host")
                self.assertGreater(client_options.get("delayed", 0), 0)
                self.assertLess(len(packets), burst)
                source.start_video_frame = 1
                first_flushed = len(packets)
                source.b_frame_flush_data = (encoder, None, client_options["frame"], 0, 0, None)
                source.do_flush_video_encoder()
                self.assertEqual(len(packets), burst)
                self.assertEqual([opts["frame"] for _, opts in packets], list(range(burst)))
                self.assertTrue(all(opts["flush-encoder"] for _, opts in packets[first_flushed:]))
                self.assertTrue(packets[-1][1]["end-of-stream"])
                self.assertEqual(encoder.get_info()["delayed"], 0)
                self.assertEqual(source.start_video_frame, 0)
                self.assertIsNone(encoder.flush(burst - 1)[0])
                if decoder_class:
                    self.check_decode(decoder_class, packets, size, b_frames, 48 + (burst - 1) * 8)
        source.schedule_video_encoder_flush.assert_not_called()

    def check_decode(self, decoder_class, packets, size, b_frames, last_luma):
        decoder = decoder_class()
        try:
            decoder.init_context("h264", size, size, "YUV420P")
            for i, (data, options) in enumerate(packets):
                image = decoder.decompress_image(data, options)
                if image is None:
                    self.assertTrue(b_frames and i < len(packets) - 1, options)
                    continue
                try:
                    if i == len(packets) - 1:
                        self.assertAlmostEqual(image.get_pixels()[0][0], last_luma, delta=3)
                finally:
                    image.free()
        finally:
            decoder.clean()


if __name__ == "__main__":
    unittest.main()
