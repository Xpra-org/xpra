#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.codecs import loader
from xpra.codecs.checks import make_test_image
from xpra.util.objects import typedict


class EmptyOptionsTest(unittest.TestCase):
    """
    All the options are optional: the picture encoders must use their defaults,
    an empty `typedict` evaluates to `False` and must not be mishandled.
    """

    def test_encode(self) -> None:
        width, height = 64, 48
        tested = 0
        for enc_name in loader.ENCODER_CODECS:
            enc_mod = loader.load_codec(enc_name)
            if not enc_mod:
                continue
            for encoding in enc_mod.get_encodings():
                for pixel_format in ("BGRX", "BGRA"):
                    with self.subTest(encoder=enc_name, encoding=encoding, pixel_format=pixel_format):
                        image = make_test_image(pixel_format, width, height)
                        result = enc_mod.encode(encoding, image, typedict())
                        self.assertTrue(result, "no data")
                        self.assertGreater(len(result[1]), 0)
                        self.assertEqual(tuple(result[3:5]), (width, height))
                        tested += 1
        if not tested:
            self.skipTest("no picture encoders available")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
