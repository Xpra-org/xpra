#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2020 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
from io import BytesIO
from unittest.mock import patch

from xpra.notification import common
from unit.test_util import silence_error


class TestCommon(unittest.TestCase):

    def test_validated_hints(self):
        hints = common.validated_hints({
            "urgency": "2", "resident": 1, "category": "email", "unknown": "ignored",
        })
        self.assertEqual(hints, {"urgency": 2, "resident": True, "category": "email"})
        self.assertEqual(common.validated_hints({"x": object()}), {})
        self.assertEqual(common.validated_hints({"urgency": 7}), {"urgency": 2})
        self.assertEqual(common.validated_hints({"urgency": -1}), {"urgency": 0})
        self.assertEqual(common.validated_hints({"category": "im\x00.received\ud800"}), {"category": "im.received?"})
        # a remote application must not be able to claim to be a local one:
        self.assertEqual(common.validated_hints({"desktop-entry": "org.gnome.Settings"}), {})

    def test_strip_unsafe_markup(self):
        strip = common.strip_unsafe_markup
        self.assertEqual(strip("plain text, 1 < 2"), "plain text, 1 < 2")
        self.assertEqual(strip("<b>bold</b> <i>it</i> <u>u</u>"), "<b>bold</b> <i>it</i> <u>u</u>")
        self.assertEqual(strip('see <a href="https://example.com">this</a>'), "see this")
        self.assertEqual(strip("<A HREF='file:///etc'>x</A >"), "x")
        self.assertEqual(strip('<img src="/etc/passwd" alt="x"/>after'), "after")
        self.assertEqual(strip("< img\nsrc=x>"), "")
        # removing a tag must not reveal another one:
        self.assertEqual(strip("<im<img>g src=x>"), "")
        self.assertEqual(strip("<<a>a href=x>y"), "y")
        # not the tags we're looking for:
        self.assertEqual(strip("<abbr>x</abbr> <image>"), "<abbr>x</abbr> <image>")

    def test_image_data_hint_precedence(self):
        hints = {"image-path": "/first", "image_data": (1, 2, 3)}
        with patch.object(common, "parse_image_data", return_value=None) as parse_data, \
                patch.object(common, "parse_image_path", return_value=("png", 1, 1, b"data")) as parse_path:
            self.assertEqual(common.image_data_hint(hints), ("png", 1, 1, b"data"))
            parse_data.assert_called_once_with((1, 2, 3))
            parse_path.assert_called_once_with("/first")
        self.assertNotIn("image_data", hints)
        self.assertNotIn("image-path", hints)

    def test_decompress_image_data(self):
        icon = common.image_data(common.PIL_Image().new("RGBA", (2, 3), (1, 2, 3, 4)))
        result = common.decompress_image_data(icon)
        self.assertEqual(result[:6], (2, 3, 8, True, 8, 4))
        self.assertEqual(len(result[6]), 24)
        with silence_error(common):
            self.assertEqual(common.decompress_image_data(("png", 1, 1, b"invalid")),
                             (0, 0, 0, False, 0, 0, bytearray()))
            # larger than `MAX_ICON_PIXELS`:
            huge = common.image_data(common.PIL_Image().new("RGB", (1025, 1024)))
            self.assertEqual(common.decompress_image_data(huge), (0, 0, 0, False, 0, 0, bytearray()))

    def test_parse_image_data(self):
        p = common.parse_image_data
        with silence_error(common):
            assert p(None) is None
            assert p((1, 2, 3)) is None
            assert p((1, 2, 3, 4, 5, 6, 7)) is None
        assert p((10, 10, 40, True, 32, 4, b"0"*40*10)) is not None
        assert p((10, 10, 40, False, 24, 4, b"0"*40*10)) is not None
        assert p((10, 10, 30, False, 24, 3, b"0"*30*10)) is not None

    def test_parse_image_data_size(self):
        p = common.parse_image_data
        # the last row does not need to be padded to the rowstride:
        enough = b"0" * (32 * 9 + 30)
        assert p((10, 10, 32, False, 8, 3, enough)) is not None
        Image = common.PIL_Image()
        with silence_error(common), patch.object(Image, "frombytes", wraps=Image.frombytes) as frombytes:
            for invalid in (
                # not enough pixel data:
                (10, 10, 32, False, 8, 3, enough[:-1]),
                (30000, 30000, 90000, False, 8, 3, b"0" * 30),
                # rows too short for the width:
                (10, 10, 29, False, 8, 3, b"0" * 32 * 10),
                (10, 10, -32, False, 8, 3, b"0" * 32 * 10),
                (0, 10, 32, False, 8, 3, b"0" * 32 * 10),
                (10, -1, 32, False, 8, 3, b"0" * 32 * 10),
            ):
                with self.subTest(dimensions=invalid[:3], size=len(invalid[6])):
                    self.assertIsNone(p(invalid))
            # Pillow never got to allocate any of these images:
            frombytes.assert_not_called()
            with patch.object(common, "MAX_IMAGE_PIXELS", 99):
                self.assertIsNone(p((10, 10, 30, False, 8, 3, b"0" * 30 * 10)))
            frombytes.assert_not_called()

    def test_parse_image_data_scaled_down(self):
        Image = common.PIL_Image()
        for (w, h), expected in {
            (256, 256): (256, 256),
            (300, 20): (256, 17),
            (1920, 1080): (256, 144),
            (100, 1000): (26, 256),
            (5000, 1): (256, 1),
        }.items():
            with self.subTest(size=(w, h)):
                icon = common.parse_image_data((w, h, w * 3, False, 8, 3, b"\x80" * w * h * 3))
                self.assertEqual(icon[:3], ("png", *expected))
                with Image.open(BytesIO(icon[3])) as image:
                    self.assertEqual(image.size, expected)
                # and the client does not drop it:
                self.assertEqual(common.sanitize_icon_data(icon)[:3], ("png", *expected))

    def test_parse_image_data_colours(self):
        Image = common.PIL_Image()
        for mode, pixels in (
            ("RGB", bytes((255, 0, 0, 0, 0, 255, 12, 34, 56, 78, 90, 123))),
            ("RGBA", bytes((255, 0, 0, 255, 0, 0, 255, 128, 12, 34, 56, 0, 78, 90, 123, 64))),
        ):
            channels = len(mode)
            row_bytes = 2 * channels
            for padding in (0, 3):
                padded = pixels[:row_bytes] + b"\x99" * padding + pixels[row_bytes:]
                for container in (bytes, list, tuple):
                    with self.subTest(mode=mode, padding=padding, container=container.__name__):
                        icon = common.parse_image_data((2, 2, row_bytes + padding, mode == "RGBA", 8, channels, container(padded)))
                        self.assertIsNotNone(icon)
                        self.assertEqual(icon[:3], ("png", 2, 2))
                        with Image.open(BytesIO(icon[3])) as image:
                            self.assertEqual(image.mode, mode)
                            self.assertEqual(image.tobytes(), pixels)

    def test_parse_image_path(self):
        iconname = "xpra"
        from xpra.platform.paths import get_icon_filename, get_icon_dir
        filename = get_icon_filename(iconname)
        if not filename:
            raise RuntimeError(f"no icon filename found for icon directory {get_icon_dir()} and icon name {iconname!r}")
        if not common.parse_image_path(filename):
            raise RuntimeError(f"failed to parse image path for filename {filename!r}, icon {iconname!r} and icon_dir={get_icon_dir()!r}")
        f = tempfile.NamedTemporaryFile(prefix="test-invalid-file", delete=False)
        try:
            f.file.write(b"0000000000000001111111111111111111111")
            f.file.flush()
            f.close()
            for x in ("", "/invalid-path", f.name):
                with silence_error(common):
                    try:
                        assert common.parse_image_path(x) is None
                    except TypeError:
                        pass
        finally:
            os.unlink(f.name)

    def test_get_notification_icon(self):
        image = common.PIL_Image().new("RGB", (300, 100), (1, 2, 3))
        with patch.object(common, "get_gtk_theme_icon", return_value=image):
            icon = common.get_notification_icon("test-icon")
        self.assertEqual(icon[:3], ("png", 256, 256))
        self.assertTrue(icon[3].startswith(b"\x89PNG"))
        self.assertIsNone(common.get_notification_icon(""))


def main():
    unittest.main()


if __name__ == '__main__':
    main()
