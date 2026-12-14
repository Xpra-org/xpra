#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import zlib
import struct
import unittest
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from xpra.codecs.pillow import decoder
from xpra.util.objects import typedict


def png_data(mode: str, pixel: tuple[int, ...]) -> bytes:
    image = Image.new(mode, (1, 1), pixel)
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def png_claiming(width: int, height: int) -> bytes:
    """ a 1x1 PNG whose header claims another size, without the memory it would take to decode it """
    data = png_data("L", (0, ))
    # the `IHDR` chunk comes right after the 8 bytes signature and its 4 bytes length:
    ihdr = b"IHDR" + struct.pack(">II", width, height) + data[24:29]
    return data[:12] + ihdr + struct.pack(">I", zlib.crc32(ihdr)) + data[33:]


class PillowDecoderTest(unittest.TestCase):

    def test_open_only_size_limit(self) -> None:
        # `open_only` only parses the header, and checks the size it finds there:
        self.assertEqual(decoder.open_only(png_claiming(100, 100), max_pixels=100 * 100).size, (100, 100))
        with self.assertRaisesRegex(ValueError, "exceeds"):
            decoder.open_only(png_claiming(101, 100), max_pixels=100 * 100)
        # the default limit is `MAX_IMAGE_PIXELS`:
        self.assertEqual(decoder.open_only(png_claiming(8192, 8192)).size, (8192, 8192))
        with self.assertRaisesRegex(ValueError, "exceeds"):
            decoder.open_only(png_claiming(8193, 8192))

    def test_requested_bgra(self) -> None:
        data = png_data("RGBA", (100, 50, 25, 128))
        rgb_format, pixels, width, height, rowstride = decoder.decompress(
            "png", data, typedict({"rgb_format": "BGRA"}),
        )
        self.assertEqual(rgb_format, "BGRA")
        self.assertEqual(bytes(pixels), bytes((25, 50, 100, 128)))
        self.assertEqual((width, height, rowstride), (1, 1, 4))

    def test_requested_bgrx(self) -> None:
        data = png_data("RGBA", (100, 50, 25, 128))
        rgb_format, pixels, width, height, rowstride = decoder.decompress(
            "png", data, typedict({"rgb_format": "BGRX"}),
        )
        self.assertEqual(rgb_format, "BGRX")
        self.assertEqual(bytes(pixels[:3]), bytes((25, 50, 100)))
        self.assertEqual((width, height, rowstride), (1, 1, 4))

    def test_add_alpha_for_requested_bgra(self) -> None:
        data = png_data("RGB", (100, 50, 25))
        rgb_format, pixels, width, height, rowstride = decoder.decompress(
            "png", data, typedict({"rgb_format": "BGRA"}),
        )
        self.assertEqual(rgb_format, "BGRA")
        self.assertEqual(bytes(pixels), bytes((25, 50, 100, 255)))
        self.assertEqual((width, height, rowstride), (1, 1, 4))

    def test_unsupported_requested_format(self) -> None:
        data = png_data("RGBA", (100, 50, 25, 128))
        with patch.object(decoder, "log") as log:
            rgb_format, pixels, width, height, rowstride = decoder.decompress(
                "png", data, typedict({"rgb_format": "ARGB"}),
            )
        log.warn.assert_called_once()
        self.assertEqual(rgb_format, "RGBA")
        self.assertEqual(bytes(pixels), bytes((100, 50, 25, 128)))
        self.assertEqual((width, height, rowstride), (1, 1, 4))

    @unittest.skipUnless("webp" in decoder.get_encodings(), "Pillow WebP support is unavailable")
    def test_requested_webp_bgra(self) -> None:
        image = Image.new("RGBA", (1, 1), (100, 50, 25, 128))
        buffer = BytesIO()
        image.save(buffer, "WEBP", lossless=True)
        rgb_format, pixels, width, height, rowstride = decoder.decompress(
            "webp", buffer.getvalue(), typedict({"rgb_format": "BGRA"}),
        )
        self.assertEqual(rgb_format, "BGRA")
        self.assertEqual(bytes(pixels), bytes((25, 50, 100, 128)))
        self.assertEqual((width, height, rowstride), (1, 1, 4))


if __name__ == "__main__":
    unittest.main()
