#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
from io import BytesIO
from unittest.mock import patch, ANY

from xpra.codecs.constants import MAX_ICON_PIXELS
from unit.codecs.pillow_decoder_test import png_claiming


def image_data(fmt: str, width: int, height: int) -> bytes:
    from PIL import Image
    buf = BytesIO()
    Image.new("L", (width, height)).save(buf, fmt)
    return buf.getvalue()


def svg_data(width: int, height: int) -> bytes:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
            '<rect width="100%" height="100%" fill="red"/></svg>').encode()


def size(pixbuf) -> tuple[int, int]:
    return pixbuf.get_width(), pixbuf.get_height()


class PixbufTest(unittest.TestCase):

    def test_raster_size_limit(self) -> None:
        from xpra.gtk import pixbuf
        for fmt in ("PNG", "JPEG"):
            self.assertEqual(size(pixbuf.load_pixbuf(image_data(fmt, 64, 32), max_pixels=64 * 32)), (64, 32))
            # rejected from its header, the loader never sees the data:
            with patch.object(pixbuf, "GdkPixbuf") as GdkPixbuf:
                with self.assertRaisesRegex(ValueError, "exceeds"):
                    pixbuf.load_pixbuf(image_data(fmt, 65, 32), max_pixels=64 * 32)
                with self.assertRaisesRegex(ValueError, "exceeds"):
                    pixbuf.load_pixbuf(png_claiming(8193, 8192))
            GdkPixbuf.PixbufLoader.new_with_type.assert_not_called()

    def test_svg_is_scaled_down(self) -> None:
        from xpra.gtk.pixbuf import load_pixbuf
        self.assertEqual(size(load_pixbuf(svg_data(64, 32), max_pixels=64 * 32)), (64, 32))
        for (width, height), max_pixels in (
            ((10000, 10000), MAX_ICON_PIXELS),
            ((4000, 1000), MAX_ICON_PIXELS),
            ((10000, 10), 1000),
        ):
            w, h = size(load_pixbuf(svg_data(width, height), max_pixels=max_pixels))
            self.assertLessEqual(w * h, max_pixels)
            self.assertGreater(w * h, max_pixels * 0.99)
            self.assertAlmostEqual(w / h, width / height, delta=width / height / 100)

    def test_local_files_are_not_limited(self) -> None:
        from xpra.gtk.pixbuf import get_icon_from_file
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(image_data("PNG", 64, 32))
        try:
            with patch("xpra.codecs.pillow.decoder.open_only", side_effect=AssertionError("checked a local file")):
                self.assertEqual(size(get_icon_from_file(f.name)), (64, 32))
        finally:
            os.unlink(f.name)

    def test_menu_icons_use_the_icon_limit(self) -> None:
        from xpra.client.gtk3 import menu_helper
        with patch.object(menu_helper, "load_pixbuf", side_effect=ValueError("rejected")) as load_pixbuf:
            self.assertIsNone(menu_helper.get_appimage("app", svg_data(16, 16), 24, ("svg", )))
        load_pixbuf.assert_called_once_with(ANY, max_pixels=MAX_ICON_PIXELS)

    def test_file_transfer_icons_use_the_icon_limit(self) -> None:
        from xpra.gtk.dialogs import open_requests
        with patch.object(open_requests, "load_pixbuf", return_value="pixbuf") as load_pixbuf, \
                patch.object(open_requests, "scaled_image", return_value="image"):
            self.assertEqual(open_requests.OpenRequestsWindow.icon_image(("png", 16, 16, b"icon")), "image")
        load_pixbuf.assert_called_once_with(b"icon", ("png", ), MAX_ICON_PIXELS)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
