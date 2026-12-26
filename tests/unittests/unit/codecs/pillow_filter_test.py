#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest

from xpra.util.env import OSEnvContext
from xpra.util.objects import typedict

try:
    from PIL import ImageFilter
    from xpra.codecs.pillow import filter as pillow_filter
except ImportError:
    ImageFilter = pillow_filter = None


@unittest.skipIf(pillow_filter is None, "pillow is not available")
class PillowFilterTest(unittest.TestCase):

    def get_transform(self, env="", **options):
        with OSEnvContext():
            os.environ.pop("XPRA_IMAGEFILTER_TRANSFORM", None)
            if env:
                os.environ["XPRA_IMAGEFILTER_TRANSFORM"] = env
            filt = pillow_filter.Filter()
            filt.init_context(32, 32, "BGRX", 32, 32, "BGRX", typedict(options))
            return filt.transform

    def test_default(self):
        self.assertIs(self.get_transform(), ImageFilter.BLUR)

    def test_environment(self):
        # the server does not set any options:
        self.assertIs(self.get_transform("SHARPEN"), ImageFilter.SHARPEN)
        transform = self.get_transform("GaussianBlur(radius=(10, 0))")
        self.assertIsInstance(transform, ImageFilter.GaussianBlur)
        self.assertEqual(transform.radius, (10, 0))

    def test_option_overrides_environment(self):
        self.assertIs(self.get_transform("SHARPEN", transform="CONTOUR"), ImageFilter.CONTOUR)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
