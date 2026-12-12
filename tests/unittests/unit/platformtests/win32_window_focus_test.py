#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
Override-redirect windows (menus, tooltips) must never be activated:
the parent window would lose the focus, and the application would close the popup.
These tests are skipped on non-Windows platforms.
"""

import unittest
from contextlib import ExitStack
from types import SimpleNamespace, MethodType
from unittest.mock import patch

from xpra.os_util import WIN32


@unittest.skipUnless(WIN32, "the win32 client is only available on MS Windows")
class Win32WindowFocusTest(unittest.TestCase):

    def setUp(self) -> None:
        from xpra.client.win32 import window as native
        self.calls = []
        self.stack = ExitStack()
        for name in ("ShowWindow", "SetWindowPos", "SetForegroundWindow", "UpdateWindow"):
            self.stack.enter_context(patch.object(native, name, self.recorder(name)))

    def tearDown(self) -> None:
        self.stack.close()

    def recorder(self, name: str):
        def record(*args):
            self.calls.append((name, *args))
            return True
        return record

    @staticmethod
    def make_window(override_redirect: bool, minimized=False):
        from xpra.client.win32.window import ClientWindow
        window = SimpleNamespace(hwnd=1, minimized=minimized, _above=False, _below=False,
                                 metadata={"override-redirect": override_redirect},
                                 ensure_titlebar_onscreen=lambda: None)
        for name in ("is_OR", "show_all", "present", "set_metadata"):
            setattr(window, name, MethodType(getattr(ClientWindow, name), window))
        return window

    def names(self) -> list[str]:
        return [call[0] for call in self.calls]

    def test_show_all(self) -> None:
        import win32con
        for override_redirect, show in (
            (True, win32con.SW_SHOWNA),
            (False, win32con.SW_SHOW),
        ):
            with self.subTest(override_redirect=override_redirect):
                self.calls = []
                self.make_window(override_redirect).show_all()
                self.assertIn(("ShowWindow", 1, show), self.calls)

    def test_present_override_redirect(self) -> None:
        import win32con
        self.make_window(True).present()
        self.assertEqual(self.calls, [("ShowWindow", 1, win32con.SW_SHOWNA)])

    def test_present(self) -> None:
        import win32con
        for minimized, show in (
            (False, win32con.SW_SHOW),
            (True, win32con.SW_RESTORE),
        ):
            with self.subTest(minimized=minimized):
                self.calls = []
                self.make_window(False, minimized).present()
                self.assertEqual(self.calls, [("ShowWindow", 1, show), ("SetForegroundWindow", 1)])

    def test_zorder_metadata(self) -> None:
        import win32con
        from xpra.util.objects import typedict
        for override_redirect in (True, False):
            for key, value, after in (
                ("above", True, win32con.HWND_TOPMOST),
                ("above", False, win32con.HWND_NOTOPMOST),
                ("below", True, win32con.HWND_BOTTOM),
            ):
                with self.subTest(override_redirect=override_redirect, key=key, value=value):
                    self.calls = []
                    self.make_window(override_redirect).set_metadata(typedict({key: value}))
                    self.assertEqual(self.names(), ["SetWindowPos"])
                    _name, hwnd, insert_after, *_coords, flags = self.calls[0]
                    self.assertEqual((hwnd, insert_after), (1, after))
                    self.assertTrue(flags & win32con.SWP_NOACTIVATE)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
