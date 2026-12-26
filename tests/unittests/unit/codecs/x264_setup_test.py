#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.util import typedict


class X264SetupTest(unittest.TestCase):

    def test_invalid_dimensions(self):
        try:
            from xpra.codecs.x264.encoder import Encoder
        except ImportError as e:
            self.skipTest(str(e))
        encoder = Encoder()
        with self.assertRaisesRegex(RuntimeError, "context initialization failed"):
            encoder.init_context("h264", 0, 0, "YUV420P", typedict())
        encoder.clean()


if __name__ == "__main__":
    unittest.main()
