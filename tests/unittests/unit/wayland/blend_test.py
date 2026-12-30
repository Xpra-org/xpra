#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import importlib.util
import unittest

from xpra.codecs.image import ImageWrapper

RED, GREEN, WHITE = (0, 0, 255, 255), (0, 255, 0, 255), (255, 255, 255, 255)
CLEAR, SHADE = (0, 0, 0, 0), (0, 0, 0, 128)


def make_image(width: int, height: int, *colours, pixel_format="BGRA", padding=0) -> ImageWrapper:
    """ each row uses the next colour """
    rows = tuple(bytes(colours[y % len(colours)]) * width + b"\x55" * padding for y in range(height))
    return ImageWrapper(0, 0, width, height, (b"".join(rows), ), pixel_format, 32, width * 4 + padding)


@unittest.skipUnless(importlib.util.find_spec("xpra.wayland.server.blend"), "the wayland server is not built")
class BlendTest(unittest.TestCase):

    def blend(self, layers, *area) -> tuple[str, list]:
        # pylint: disable=import-outside-toplevel
        from xpra.wayland.server.blend import blend
        image = blend(layers, *area)
        self.assertEqual((image.get_target_x(), image.get_target_y(), image.get_width(), image.get_height()), area)
        pixels = bytes(image.get_plane(0))
        stride = image.get_rowstride()
        self.assertEqual(len(pixels), stride * area[3])
        return image.get_pixel_format(), [
            [tuple(pixels[y * stride + x * 4:][:4]) for x in range(area[2])] for y in range(area[3])
        ]

    def test_order_and_position(self):
        below = make_image(4, 4, RED, padding=8), (0, 0, 4, 4)
        above = make_image(2, 2, SHADE), (3, 1, 2, 2)
        dark = (0, 0, 127, 255)
        self.assertEqual(self.blend((below, above), 2, 0, 3, 4), ("BGRA", [
            [RED, RED, CLEAR],
            [RED, dark, SHADE],
            [RED, dark, SHADE],
            [RED, RED, CLEAR],
        ]))
        self.assertEqual(self.blend((above, below), 2, 1, 3, 1), ("BGRA", [[RED, RED, SHADE]]))
        self.assertEqual(self.blend((), 0, 0, 1, 1), ("BGRA", [[CLEAR]]))

    def test_opaque(self):
        # the alpha of the `X` formats is undefined
        below = make_image(4, 2, (0, 0, 255, 0), pixel_format="BGRX"), (0, 0, 4, 2)
        hole = make_image(4, 2, WHITE, CLEAR), (0, 0, 4, 2)
        self.assertEqual(self.blend((below, hole), 1, 0, 2, 2), ("BGRX", [[WHITE] * 2, [RED] * 2]))
        # not entirely covered:
        self.assertEqual(self.blend((below, hole), 3, 1, 2, 1), ("BGRA", [[RED, CLEAR]]))

    def test_pixel_formats(self):
        for pixel_format, expected in {"BGRA": RED, "BGRX": RED, "RGBA": (255, 0, 0, 255), "RGBX": (255, 0, 0, 255)}.items():
            with self.subTest(pixel_format=pixel_format):
                layer = make_image(1, 1, RED, pixel_format=pixel_format), (0, 0, 1, 1)
                self.assertEqual(self.blend((layer, ), 0, 0, 1, 1)[1], [[expected]])

    def test_scaled(self):
        up = make_image(2, 2, GREEN), (0, 0, 7, 5)
        down = make_image(8, 8, WHITE, padding=4), (2, 2, 2, 2)
        pixels = self.blend((up, down), 0, 0, 7, 5)[1]
        # including the edges:
        self.assertEqual(pixels, [
            [WHITE if x in (2, 3) and y in (2, 3) else GREEN for x in range(7)] for y in range(5)
        ])

    def test_invalid(self):
        # pylint: disable=import-outside-toplevel
        from xpra.wayland.server.blend import blend
        area = (0, 0, 4, 4)
        short = ImageWrapper(0, 0, 4, 4, (b"\0" * 63, ), "BGRA", 32, 16)
        narrow = ImageWrapper(0, 0, 4, 4, (b"\0" * 64, ), "BGRA", 32, 12)
        for image in (short, narrow):
            with self.assertRaises(ValueError):
                blend(((image, area), ), *area)
        with self.assertRaises(KeyError):
            blend(((make_image(4, 4, RED, pixel_format="r210"), area), ), *area)
        for size in ((0, 1), (1, 0), (-1, 1), (40000, 1)):
            with self.assertRaises(ValueError):
                blend((), 0, 0, *size)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
