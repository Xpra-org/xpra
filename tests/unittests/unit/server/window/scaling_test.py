#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import patch

from xpra.server.window import video_compress
from xpra.server.window.scaling import is_stale_render_size
from xpra.server.window.video_compress import WindowVideoSource


@patch.multiple(video_compress, SCALING=True, SCALING_HARDCODED=(), DOWNSCALE=True,
                SCALING_OPTIONS=video_compress.DEFAULT_SCALING_OPTIONS)
class ScalingPolicyTest(unittest.TestCase):

    def setUp(self):
        self.source = WindowVideoSource.__new__(WindowVideoSource)
        self.source.scaling_control = 0
        self.source.client_render_size = (0, 0)

    def test_no_ratio_fits(self):
        self.assertEqual(self.source.calculate_scaling(100000, 1080), (1, 10))
        with patch.object(video_compress, "SCALING_OPTIONS", ((1, 2), (1, 1))):
            self.assertEqual(self.source.calculate_scaling(100000, 1080), (1, 2))

    def test_stale_render_size(self):
        for size, render_size, expected in (
            ((360, 380), (1, 1), (1, 1)),
            ((1920, 1080), (1280, 10), (1, 1)),
            # Encoder limits still apply.
            ((8192, 4096), (1, 1), (1, 2)),
            # Reachable render sizes still constrain the encoder.
            ((1920, 1080), (192, 108), (1, 10)),
        ):
            with self.subTest(size=size, render_size=render_size):
                self.source.client_render_size = render_size
                self.assertEqual(self.source.calculate_scaling(*size), expected)
        self.source.client_render_size = (1, 1)
        with patch.object(video_compress, "SCALING_HARDCODED", (1, 2)):
            self.assertEqual(self.source.calculate_scaling(360, 380), (1, 2))

    def test_upscaling_stays_within_limits(self):
        for width, height, max_width, max_height, scaling, expected in (
            (1920, 1080, 4096, 4096, (2, 1), (2, 1)),
            (2048, 2048, 4096, 4096, (2, 1), (2, 1)),
            (2050, 1080, 4096, 4096, (2, 1), (1, 1)),
            (1920, 1200, 3840, 2160, (2, 1), (1, 1)),
            (1920, 1200, 3840, 2160, (3, 2), (3, 2)),
            (8192, 4096, 4096, 4096, (2, 1), (1, 2)),
        ):
            with self.subTest(size=(width, height), maximum=(max_width, max_height), scaling=scaling):
                with patch.object(video_compress, "SCALING_HARDCODED", scaling):
                    self.assertEqual(self.source.calculate_scaling(width, height, max_width, max_height), expected)

    def test_upscaling_and_client_render_size(self):
        with patch.object(video_compress, "SCALING_HARDCODED", (2, 1)):
            self.source.client_render_size = (1920, 1080)
            self.assertEqual(self.source.calculate_scaling(1920, 1080), (2, 1))
            self.source.client_render_size = (960, 540)
            self.assertEqual(self.source.calculate_scaling(1920, 1080), (1, 2))

    def test_is_stale_render_size(self):
        for window_size, render_size, stale in (
            ((360, 380), (1, 1), True),
            ((360, 380), (36, 38), False),
            ((360, 380), (35, 380), True),
            ((360, 380), (360, 37), True),
            ((360, 380), (360, 380), False),
            # larger than the window: (ie: HiDPI)
            ((360, 380), (720, 760), False),
        ):
            with self.subTest(window_size=window_size, render_size=render_size):
                self.assertEqual(is_stale_render_size(window_size, render_size), stale)
        self.assertTrue(is_stale_render_size((100, 100), (40, 40), options=((1, 2), (1, 1))))


if __name__ == '__main__':
    unittest.main()
