#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
The html5 client fetches the desktop background before authentication.
These tests are skipped on non-Windows platforms.
"""

import os
import sys
import unittest
from unittest.mock import patch, MagicMock

WIN32 = sys.platform == "win32"

USER_WALLPAPER = "C:\\Users\\someone\\Pictures\\holidays.jpg"


@unittest.skipUnless(WIN32, "the win32 platform code is only available on MS Windows")
class DesktopBackgroundTest(unittest.TestCase):

    @staticmethod
    def get_paths(system_wallpaper=False, system_account=False) -> list[str]:
        from xpra.platform.win32 import paths, security
        with (
            patch.object(paths, "SYSTEM_WALLPAPER", system_wallpaper),
            patch.object(security, "is_system_account", return_value=system_account),
            patch("winreg.OpenKey", MagicMock()),
            patch("winreg.QueryValueEx", return_value=(USER_WALLPAPER, 1)),
        ):
            return paths.do_get_desktop_background_paths()

    @staticmethod
    def system_wallpaper() -> str:
        return os.path.join(os.environ["SYSTEMROOT"], "Web", "Wallpaper", "Windows", "img0.jpg")

    def test_user_wallpaper(self):
        self.assertEqual(self.get_paths(), [USER_WALLPAPER])

    def test_system_account(self):
        self.assertEqual(self.get_paths(system_account=True), [self.system_wallpaper()])

    def test_system_wallpaper_option(self):
        self.assertEqual(self.get_paths(system_wallpaper=True), [self.system_wallpaper()])
        self.assertEqual(self.get_paths(system_wallpaper=True, system_account=True), [self.system_wallpaper()])

    def test_unknown_account(self):
        from xpra.platform.win32 import paths, security
        with (
            patch.object(paths, "SYSTEM_WALLPAPER", False),
            patch.object(security, "is_system_account", side_effect=OSError(5, "Access is denied")),
        ):
            self.assertTrue(paths.use_system_wallpaper())


def main():
    unittest.main()


if __name__ == '__main__':
    main()
