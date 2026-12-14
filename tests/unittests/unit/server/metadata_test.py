#!/usr/bin/env python3
# ABOUTME: Tests for the is_covered_by_opaque_region helper.
# ABOUTME: Verifies opaque-region coverage checks for various rectangle configurations.
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.common import is_covered_by_opaque_region, normalize_opaque_region


class TestNormalizeOpaqueRegion(unittest.TestCase):

    def test_signed_origins(self):
        for origin in (-2**31, -2, -1, 0, 2**31 - 1):
            with self.subTest(origin=origin):
                encoded = origin % 2**32
                expected = ((origin, origin, 0, 0),)
                self.assertEqual(normalize_opaque_region(((encoded, encoded, 0, 0),)), expected)
                self.assertEqual(normalize_opaque_region(expected), expected)

    def test_invalid_dimensions_preserve_other_rectangles(self):
        valid = (1, 2, 3, 4)
        for size in (-1, 2**32):
            with self.subTest(size=size):
                self.assertEqual(normalize_opaque_region(((0, 0, size, 1), (0, 0, 1, size), valid)), (valid,))

    def test_oversized_dimensions_are_clamped(self):
        largest = 2**31 - 1
        for size in (2**31, 0xfffffffe, 0xffffffff):
            with self.subTest(size=size):
                self.assertEqual(normalize_opaque_region(((0, 0, size, 1), (10, 20, 1, size))),
                                 ((0, 0, largest, 1), (10, 20, 1, largest - 20)))
        # "infinite" regions still cover the window:
        region = normalize_opaque_region(((0, 0, 0xffffffff, 0xffffffff),))
        self.assertEqual(region, ((0, 0, largest, largest),))
        self.assertTrue(is_covered_by_opaque_region(region, 1920, 1080))

    def test_scaling(self):
        def double(x, y, w, h):
            return 2 * x, 2 * y, 2 * w, 2 * h

        region = ((0xfffffffe, 0xffffffff, 12, 9), (0, 0, 2**30, 1), (2**30 - 1, 0, 1, 1), (2**30, 0, 1, 1))
        # the far edges are clamped, origins which no longer fit are dropped:
        self.assertEqual(normalize_opaque_region(region, double),
                         ((-4, -2, 24, 18), (0, 0, 2**31 - 1, 2), (2**31 - 2, 0, 1, 2)))


class TestIsCoveredByOpaqueRegion(unittest.TestCase):

    def test_empty_region(self):
        self.assertFalse(is_covered_by_opaque_region((), 1920, 1080))

    def test_single_rect_exact_match(self):
        # opaque region exactly matches window dimensions
        self.assertTrue(is_covered_by_opaque_region(((0, 0, 1920, 1080),), 1920, 1080))

    def test_single_rect_larger_than_window(self):
        # opaque region extends beyond window edges (still covers it)
        self.assertTrue(is_covered_by_opaque_region(((0, 0, 2000, 2000),), 1920, 1080))

    def test_single_rect_too_narrow(self):
        # opaque region doesn't cover full width
        self.assertFalse(is_covered_by_opaque_region(((0, 0, 960, 1080),), 1920, 1080))

    def test_single_rect_too_short(self):
        # opaque region doesn't cover full height
        self.assertFalse(is_covered_by_opaque_region(((0, 0, 1920, 540),), 1920, 1080))

    def test_single_rect_offset_from_origin(self):
        # opaque region starts away from origin, can't cover from (0,0)
        self.assertFalse(is_covered_by_opaque_region(((10, 10, 1920, 1080),), 1920, 1080))

    def test_negative_offset_covers_window(self):
        # opaque region starts before origin but is large enough to cover
        # (e.g. ox=-10, oy=-10, ow=1940, oh=1100 covers from 0,0 to 1920,1080)
        self.assertTrue(is_covered_by_opaque_region(((-10, -10, 1940, 1100),), 1920, 1080))

    def test_negative_offset_too_small(self):
        # starts before origin but not large enough to reach the far edge
        self.assertFalse(is_covered_by_opaque_region(((-10, -10, 1920, 1080),), 1920, 1080))

    def test_multiple_rects_one_covers(self):
        # second rect covers the full window; first doesn't
        self.assertTrue(is_covered_by_opaque_region(
            ((0, 0, 100, 100), (0, 0, 1920, 1080)),
            1920, 1080,
        ))

    def test_multiple_rects_none_covers(self):
        # no single rect covers the full window (even if combined they would)
        self.assertFalse(is_covered_by_opaque_region(
            ((0, 0, 960, 1080), (960, 0, 960, 1080)),
            1920, 1080,
        ))

    def test_zero_size_window(self):
        # degenerate: zero-size window is trivially covered
        self.assertTrue(is_covered_by_opaque_region(((0, 0, 0, 0),), 0, 0))


if __name__ == "__main__":
    unittest.main()
