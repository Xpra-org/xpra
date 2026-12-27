#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import threading
import time
import unittest
from subprocess import TimeoutExpired
from unittest.mock import MagicMock, patch

from xpra.net.constants import SocketState
from xpra.util.thread import is_main_thread
from unit.process_test_util import DisplayContext

SLEEP = "import time; time.sleep(20)"


class SessionsGUITest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # GTK must not be loaded before `DisplayContext` has set up the display
        cls.enterClassContext(DisplayContext())
        from xpra.gtk.dialogs import sessions_gui
        cls.gui = sessions_gui

    def query(self, script: str, fn, *args):
        with patch.object(self.gui, "get_nodock_command", return_value=[sys.executable, "-S", "-c", script]), \
             patch.object(self.gui, "QUERY_TIMEOUT", 1):
            return fn(*args)

    def test_info(self):
        with patch.object(self.gui, "get_session_icon", return_value=None):
            info = self.query("print('uuid=abc')", self.gui.get_session_info, "/nope")
        self.assertEqual(info, {"uuid": "abc"})

    def test_info_timeout(self):
        with self.assertRaises(TimeoutExpired):
            self.query(SLEEP, self.gui.get_session_info, "/nope")

    def test_icon_timeout(self):
        self.assertIsNone(self.query(SLEEP, self.gui.get_session_icon, "/nope", "socket"))

    def iterate_until(self, condition) -> None:
        from xpra.os_util import gi_import
        context = gi_import("GLib").MainContext.default()
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            if not context.iteration(False):
                time.sleep(0.01)

    def test_slow_query_does_not_block(self):
        release = threading.Event()
        queried_from_main = []

        def slow_query(_sockpath: str) -> dict:
            queried_from_main.append(is_main_thread())
            release.wait(10)
            return {"uuid": "abc", "display": ":10", "session-name": "test"}

        dotxpra = MagicMock()
        dotxpra.socket_details.return_value = {"/run": [(SocketState.LIVE, ":10", "/run/10")]}
        with patch.object(self.gui, "get_session_info", side_effect=slow_query), \
             patch.object(self.gui, "DotXpra", return_value=dotxpra), \
             patch.object(self.gui, "force_focus"):
            # the constructor must return even though the query is blocked:
            window = self.gui.SessionsGUI(MagicMock(socket_dirs=[]))
            try:
                thread = window.poll_thread
                self.assertTrue(thread.is_alive())
                self.assertFalse(window.polled)
                # polls must not overlap:
                self.assertTrue(window.update())
                self.assertIs(window.poll_thread, thread)
                release.set()
                self.iterate_until(lambda: window.polled)
                self.assertEqual([endpoint.address for endpoint in window.endpoints], ["/run/10"])
                thread.join(5)
                # the session goes away:
                dotxpra.socket_details.return_value = {}
                self.assertTrue(window.update())
                self.iterate_until(lambda: not window.endpoints)
                self.assertEqual(queried_from_main, [False])
            finally:
                release.set()
                window.destroy()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
