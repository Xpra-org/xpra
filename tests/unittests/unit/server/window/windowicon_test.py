#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.server.window import windowicon
from xpra.server.window.windowicon import WindowIconSource
from xpra.util.objects import typedict


ICON_48 = (48, 48, "png", b"icon-48")
ICON_64 = (64, 64, "png", b"icon-64")
ICON_256 = (256, 256, "png", b"icon-256")


class WindowIconTest(unittest.TestCase):

    def test_choose_icon(self):
        choose = WindowIconSource.choose_icon
        self.assertIsNone(choose([]))
        self.assertEqual(choose([ICON_48, ICON_64, ICON_256]), ICON_256)
        self.assertEqual(choose([ICON_48, ICON_64, ICON_256], 128, 128), ICON_64)
        self.assertEqual(choose([ICON_48, ICON_64], 64, 64), ICON_64)
        self.assertEqual(choose([ICON_48, ICON_64], 63, 64), ICON_48)
        self.assertEqual(choose([ICON_48, ICON_64], 64, 63), ICON_48)
        self.assertIsNone(choose([ICON_256], 128, 128))

    def test_send_window_icon_at_maximum_size(self):
        with patch.object(windowicon, "PNG_ICONS", True):
            source = WindowIconSource(("png",), typedict({"max_size": (64, 64)}))
        source.window = Mock()
        source.window.get_property.return_value = (ICON_48, ICON_64, ICON_256)
        source.wid = 1
        source.suspended = False
        source.batch_config = SimpleNamespace(delay_per_megapixel=1000)

        with patch.object(windowicon.GLib, "timeout_add", return_value=1) as timeout_add:
            source.send_window_icon()

        self.assertEqual(source.window_icon_data, ICON_64)
        timeout_add.assert_called_once_with(50, source.queue_window_icon)


if __name__ == "__main__":
    unittest.main()
