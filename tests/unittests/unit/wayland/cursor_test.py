#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.codecs.image import ImageWrapper
from xpra.wayland.server.subsystem.cursor import WaylandCursorManager


class WaylandCursorTest(unittest.TestCase):

    def test_pixel_formats(self):
        # two pixels: opaque, and half transparent (premultiplied):
        red, green, blue = 0x80, 0x40, 0x20
        for pixel_format in ("BGRA", "RGBA", "BGRX", "RGBX"):
            opaque = pixel_format.endswith("X")
            values = {"R": red, "G": green, "B": blue, "X": 0}
            pixels = b"".join(bytes((values | {"A": alpha})[c] for c in pixel_format) for alpha in (0xff, 0x80))
            expected = bytes((red, green, blue, 0xff))
            if opaque:
                expected *= 2
            else:
                expected += bytes((red * 255 // 0x80, green * 255 // 0x80, blue * 255 // 0x80, 0x80))
            for padding in (0, 4):
                rowstride = 8 + padding
                rows = (pixels + b"\1" * padding) * 3
                image = ImageWrapper(0, 0, 2, 3, (rows, ), pixel_format, 32, rowstride)
                cursor = WaylandCursorManager.make_cursor_image(image, 5, 1, 10)
                self.assertEqual(cursor[2:7], (2, 3, 1, 1, 10))
                self.assertEqual(bytes(cursor[7]), expected * 3, f"{pixel_format} with {padding=}")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
