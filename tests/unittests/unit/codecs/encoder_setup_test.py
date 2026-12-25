#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.codecs import loader
from xpra.codecs.constants import CodecStateException
from xpra.util.objects import typedict


class EncoderSetupTest(unittest.TestCase):
    """
    The callers fall back to another codec when they catch a `RuntimeError` or `ValueError`,
    any other exception type would prevent that.
    """

    def test_x264_open_failure(self) -> None:
        enc_mod = loader.load_codec("enc_x264")
        if not enc_mod:
            self.skipTest("no x264 encoder")
        encoder = enc_mod.Encoder()
        with self.assertRaises(CodecStateException):
            encoder.init_context("h264", 0, 0, "YUV420P", typedict())
        encoder.clean()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
