#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch

from xpra.server.source.window import WindowsConnection


class WindowIdleTest(unittest.TestCase):

    def test_suspend_includes_the_subsurfaces(self):
        source = WindowsConnection()
        source.init_state()
        source.window_sources = {1: Mock()}
        source.subsurface_sources = {2: Mock()}
        windows = (*source.window_sources.values(), *source.subsurface_sources.values())
        source.suspend_window_sources()
        for window in windows:
            window.suspend.assert_called_once_with()
            window.resume.assert_not_called()
        source.resume_window_sources()
        for window in windows:
            window.resume.assert_called_once_with()

    def test_new_subsurface_inherits_its_parent_suspension(self):
        for suspended in (True, False):
            with self.subTest(suspended=suspended):
                source = Mock(protocol=None, window_sources={1: Mock(suspended=suspended)}, subsurface_sources={})
                subsurface = Mock(get_dimensions=lambda: (20, 10))
                with patch("xpra.server.window.subsurface_source.SubsurfaceWindowSource") as source_class:
                    window = WindowsConnection.make_subsurface_source(source, 2, 1, 0, 0, subsurface, 20, 10, 20, 10)
                self.assertIs(window, source_class.return_value)
                self.assertEqual(window.suspended, suspended)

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
