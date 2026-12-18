#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch

from xpra.net.common import Packet


class TestWindowIconValidation(unittest.TestCase):

    def make_handler(self):
        from xpra.client.subsystem.window.window_icon import WindowIcon

        class Handler(WindowIcon):
            __slots__ = ("overlay_image", "queued")

            def add_decode_work(self, *args) -> None:
                self.queued = args

        return Handler()

    def test_raw_icon_validation(self):
        handler = self.make_handler()
        handler._process_icon(Packet("window-icon", 1, 2, 2, "RGBA", b"\0" * 16))
        self.assertEqual(handler.queued[1:5], (1, 2, 2, "RGBA"))
        with self.assertRaises(ValueError):
            handler._process_icon(Packet("window-icon", 1, 2, 2, "RGBA", b"short"))
        with self.assertRaises(ValueError):
            handler._process_icon(Packet("window-icon", 1, 1025, 1, "RGBA", b""))

    def test_default_icon_cannot_carry_peer_data(self):
        handler = self.make_handler()
        with self.assertRaises(ValueError):
            handler._process_icon(Packet("window-icon", 1, 0, 0, "default", b"data"))

    def test_png_over_the_pixel_limit_is_rejected_before_rendering(self):
        from xpra.codecs.pillow import decoder
        from unit.client.subsystem.notification_icons_test import FakeClient, FakeEncodings, png

        handler = self.make_handler()
        handler.client = FakeClient()
        handler.client.subsystems["encoding"] = FakeEncodings()
        handler.idle_add = Mock()
        handler._process_icon(Packet("window-icon", 1, 2, 2, "png", png(2, 2)))
        decode, *args = handler.queued
        image = Mock(size=(decoder.MAX_IMAGE_PIXELS + 1, 1))
        with patch.object(decoder.Image, "open", return_value=image):
            with self.assertRaisesRegex(ValueError, "exceeds the .* pixels limit"):
                decode(*args)
        image.close.assert_called_once_with()
        handler.idle_add.assert_not_called()


if __name__ == "__main__":
    unittest.main()
