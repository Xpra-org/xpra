#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
Undecorated win32 windows (ie: client-side decorations) have no frame and no edges,
and adding or removing the decorations does not move or resize the window contents.
The native windows are real, but never shown.
These tests are skipped on non-Windows platforms.
"""

import unittest
from ctypes import byref

from xpra.os_util import WIN32


@unittest.skipUnless(WIN32, "the win32 client is only available on MS Windows")
class Win32WindowDecorationsTest(unittest.TestCase):

    def setUp(self) -> None:
        self.windows = []

    def tearDown(self) -> None:
        from xpra.platform.win32.common import DestroyWindow
        for window in self.windows:
            if hwnd := window.hwnd:
                window.hwnd = 0
                DestroyWindow(hwnd)
            window.cleanup_class()

    def make_window(self, size, decorated: bool):
        from xpra.util.objects import typedict
        from xpra.client.win32.window import ClientWindow
        metadata = typedict({"decorations": decorated, "set-initial-position": True})
        window = ClientWindow(lambda name: None, lambda: False, None, len(self.windows) + 1, (300, 300, *size), size,
                              metadata, False, {}, None, (0, 0), 32)
        self.windows.append(window)
        # never mapped: `create_window` does not set `WS_VISIBLE`
        window.hwnd = window.create_window()
        self.assertTrue(window.hwnd)
        return window

    def get_state(self, window) -> tuple[bool, bool, tuple[int, int], tuple[int, int, int, int]]:
        """ has a caption, has a client edge, the frame size, and the geometry of the window contents """
        import win32con
        from xpra.platform.win32.common import (
            POINT, RECT, GetWindowRect, GetClientRect, ClientToScreen, GetWindowLongW, IsWindowVisible,
        )
        hwnd = window.hwnd
        self.assertFalse(IsWindowVisible(hwnd))
        wr, cr = RECT(), RECT()
        origin = POINT(0, 0)
        self.assertTrue(GetWindowRect(hwnd, byref(wr)) and GetClientRect(hwnd, byref(cr)))
        self.assertTrue(ClientToScreen(hwnd, byref(origin)))
        style = GetWindowLongW(hwnd, win32con.GWL_STYLE)
        exstyle = GetWindowLongW(hwnd, win32con.GWL_EXSTYLE)
        # the style used for all the geometry calculations must be the real one:
        self.assertEqual(style & win32con.WS_CAPTION, window.style & win32con.WS_CAPTION)
        frame = (wr.right - wr.left) - cr.right, (wr.bottom - wr.top) - cr.bottom
        return (bool(style & win32con.WS_CAPTION), bool(exstyle & win32con.WS_EX_CLIENTEDGE),
                frame, (origin.x, origin.y, cr.right, cr.bottom))

    def assert_undecorated(self, window, size) -> None:
        self.assertEqual(self.get_state(window), (False, False, (0, 0), (300, 300, *size)))

    def assert_decorated(self, window, size) -> None:
        caption, edge, frame, geometry = self.get_state(window)
        self.assertTrue(caption and edge)
        self.assertGreater(frame[0], 0)
        self.assertGreater(frame[1], 0)
        self.assertEqual(geometry, (300, 300, *size))

    def test_styles(self) -> None:
        import win32con
        from xpra.client.win32.window import get_decoration_styles
        style, exstyle = get_decoration_styles(win32con.WS_OVERLAPPEDWINDOW, win32con.WS_EX_OVERLAPPEDWINDOW, False)
        self.assertEqual(style & (win32con.WS_CAPTION | win32con.WS_THICKFRAME), 0)
        self.assertEqual(exstyle & (win32con.WS_EX_CLIENTEDGE | win32con.WS_EX_WINDOWEDGE), 0)
        self.assertEqual(get_decoration_styles(style, exstyle, True),
                         (win32con.WS_OVERLAPPEDWINDOW, win32con.WS_EX_OVERLAPPEDWINDOW))

    def test_created(self) -> None:
        for size in ((200, 100), (1, 1)):
            with self.subTest(size=size):
                self.assert_decorated(self.make_window(size, True), size)
                self.assert_undecorated(self.make_window(size, False), size)

    def test_toggle(self) -> None:
        size = (200, 100)
        window = self.make_window(size, False)
        window.set_decorations(True)
        self.assert_decorated(window, size)
        window.set_decorations(False)
        self.assert_undecorated(window, size)
        # no change:
        window.set_decorations(False)
        self.assert_undecorated(window, size)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
