#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from importlib import import_module

from xpra.codecs.checks import make_test_image
from xpra.util.objects import typedict


def get_vmsize() -> int:
    # the leaked buffers may never be written to, so they would not show up in the resident size
    with open("/proc/self/statm", encoding="latin1") as f:
        return int(f.read().split()[0]) * os.sysconf("SC_PAGE_SIZE")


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

    @unittest.skipUnless(os.path.exists("/proc/self/statm"), "requires procfs")
    def test_webp_corrupt_data_leak(self):
        decoder = self.get_decoder("webp")
        width, height = 1024, 1024
        data = compress("webp", width, height)
        # the header is valid, but the pixel data is missing:
        truncated = data[:len(data) // 2]
        for decompress, size in (
            (decoder.decompress_to_rgb, width * height * 4),
            (decoder.decompress_to_yuv, width * height * 3 // 2),
        ):
            decompress(data, typedict()).free()

            def fail(count: int) -> None:
                for _ in range(count):
                    with self.assertRaises(RuntimeError):
                        decompress(truncated, typedict())
            fail(5)
            start = get_vmsize()
            fail(50)
            self.assertLess(get_vmsize() - start, 10 * size)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
