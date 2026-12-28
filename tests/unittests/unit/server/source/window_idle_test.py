#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock

from xpra.server.source.window import WindowsConnection


class WindowIdleTest(unittest.TestCase):

    def test_without_idle_mixin(self):
        source = WindowsConnection()
        source.init_state()
        windows = (Mock(), Mock())
        source.window_sources = dict(enumerate(windows))

        source.no_idle()
        source.go_idle()
        source.go_idle()
        self.assertTrue(source.idle)
        for window in windows:
            window.go_idle.assert_called_once_with()
            window.no_idle.assert_not_called()

        source.no_idle()
        source.no_idle()
        self.assertFalse(source.idle)
        for window in windows:
            window.no_idle.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
