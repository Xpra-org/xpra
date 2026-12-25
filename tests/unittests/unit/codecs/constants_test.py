#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import gc
import os
import unittest
from unittest.mock import patch

from xpra.codecs.constants import (
    CodecSpec,
    VideoSpec,
    check_plane_buffer,
    get_profile,
    get_sample_size,
    get_subsampling_divs,
    get_x264_preset,
    get_x264_quality,
)
from xpra.util.objects import typedict


class Codec:
    pass


class CodecConstantsTest(unittest.TestCase):

    def test_video_spec_preserves_requested_quality(self):
        spec = VideoSpec(codec_class=Codec, codec_type="test")
        for quality in (-1, 0, 50, 100):
            for width, height in ((128, 128), (3840, 2160)):
                with self.subTest(quality=quality, size=(width, height)):
                    self.assertEqual(spec.get_effective_quality(quality, width, height), quality)

    def test_pixel_format_and_x264_boundaries(self):
        self.assertEqual(get_subsampling_divs("YUV420P10"), ((1, 1), (2, 2), (2, 2)))
        for pixel_format, sample_size in (("YUV420P", 1), ("NV12", 1), ("YUV420P10", 2),
                                          ("YUV420P16", 2), ("GBRP9LE", 2)):
            with self.subTest(pixel_format=pixel_format):
                self.assertEqual(get_sample_size(pixel_format), sample_size)
        with self.assertRaises(ValueError):
            get_subsampling_divs("invalid")
        self.assertEqual(get_x264_quality(100, "high444"), 0)
        self.assertEqual(get_x264_quality(-1), 50)
        self.assertEqual(get_x264_preset(100), 0)
        self.assertGreater(get_x264_preset(0), get_x264_preset(99))

    def test_planar_buffer_bounds(self):
        # A final row only needs its visible samples, even with row padding.
        check_plane_buffer(19, 4, 4, 5, 1, "Y")
        for size, width, height, stride, bpp in (
            (16, 4, 4, 3, 1),  # rowstride is too short
            (3, 2, 2, 2, 1),  # 8-bit plane is too short
            (7, 2, 2, 4, 2),  # 16-bit plane is too short
        ):
            with self.subTest(size=size, stride=stride, bpp=bpp):
                with self.assertRaises(ValueError):
                    check_plane_buffer(size, width, height, stride, bpp)

    def test_profile_precedence(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(get_profile(typedict()), "main")
            self.assertEqual(get_profile(typedict({"h264.profile": "general"})), "general")
            options = typedict({"h264.YUV420P.profile": "specific", "h264.profile": "general"})
            self.assertEqual(get_profile(options), "specific")
        environment = {
            "XPRA_H264_PROFILE": "environment-general",
            "XPRA_H264_YUV420P_PROFILE": "environment-specific",
        }
        with patch.dict(os.environ, environment, clear=True):
            self.assertEqual(get_profile(typedict()), "environment-specific")
            self.assertEqual(get_profile(typedict({"h264.profile": "option"})), "option")

    def test_codec_spec_lifecycle_and_serialization(self):
        spec = CodecSpec(codec_class=Codec, codec_type="test", max_instances=2)
        self.assertEqual(spec.get_runtime_factor(), 1.0)
        instance = spec.make_instance()
        self.assertEqual(spec.get_instance_count(), 1)
        self.assertEqual(spec.get_runtime_factor(), 0.75)
        data = spec.to_dict("codec_class")
        self.assertNotIn("instances", data)
        self.assertNotIn("codec_class", data)
        second = spec.make_instance()
        self.assertEqual(spec.get_runtime_factor(), 0)
        del instance, second
        gc.collect()
        self.assertEqual(spec.get_instance_count(), 0)


if __name__ == "__main__":
    unittest.main()
