#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from subprocess import TimeoutExpired
from unittest.mock import patch

from xpra.gtk.dialogs import sessions_gui


class SessionsGUIQueryTest(unittest.TestCase):

    def query(self, script: str, fn, *args):
        with patch.object(sessions_gui, "get_nodock_command", return_value=[sys.executable, "-S", "-c", script]), \
             patch.object(sessions_gui, "QUERY_TIMEOUT", 1):
            return fn(*args)

    def test_info(self):
        with patch.object(sessions_gui, "get_session_icon", return_value=None):
            info = self.query("print('uuid=abc')", sessions_gui.get_session_info, "/nope")
        self.assertEqual(info, {"uuid": "abc"})

    def test_info_timeout(self):
        with self.assertRaises(TimeoutExpired):
            self.query("import time; time.sleep(20)", sessions_gui.get_session_info, "/nope")

    def test_icon_timeout(self):
        icon = self.query("import time; time.sleep(20)", sessions_gui.get_session_icon, "/nope", "socket")
        self.assertIsNone(icon)


if __name__ == "__main__":
    unittest.main()
