#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from importlib import import_module

from xpra.codecs.checks import make_test_image
from xpra.util.objects import typedict


def compress(encoding: str, width: int, height: int) -> bytes:
    encoder = import_module(f"xpra.codecs.{encoding}.encoder")
    image = make_test_image("BGRX", width, height)
    return bytes(encoder.encode(encoding, image, typedict({"quality": 50}))[1].data)


class PictureDecoderErrorsTest(unittest.TestCase):

    def get_decoder(self, encoding: str):
        try:
            import_module(f"xpra.codecs.{encoding}.encoder")
            return import_module(f"xpra.codecs.{encoding}.decoder")
        except ImportError:
            raise unittest.SkipTest(f"{encoding} encoder and decoder are not available") from None

    def test_jpeg_releases_input(self):
        decoder = self.get_decoder("jpeg")
        main = compress("jpeg", 64, 64)
        other = compress("jpeg", 32, 32)
        options = typedict({"alpha-offset": len(main)})
        for decompress in (decoder.decompress_to_yuv, decoder.decompress_to_rgb):
            for alpha, opts in (
                (b"", options),         # no alpha data
                (other, options),       # alpha is not grayscale, and has the wrong size
                (b"invalid", options),
            ):
                data = bytearray(main + alpha)
                with self.assertRaises((ValueError, RuntimeError)):
                    decompress(data, opts)
                # this raises a `BufferError` if the decoder still holds the buffer:
                data.append(0)
            decompress(main, typedict())


def main():
    unittest.main()


if __name__ == "__main__":
    main()
