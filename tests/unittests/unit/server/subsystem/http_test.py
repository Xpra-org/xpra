#!/usr/bin/env python3
# This file is part of Xpra.
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from xpra.server.subsystem.http import DISCOVERY_CACHE_TTL, HttpServer


class HttpDiscoveryCacheTest(unittest.TestCase):

    def setUp(self):
        self.server = Mock(subsystems={})
        http = HttpServer(self.server)
        http.init(SimpleNamespace(http_scripts="Sessions,Displays"))
        self.sessions = http.scripts["/Sessions"]
        self.displays = http.scripts["/Displays"]
        self.clock = self.enterContext(patch("xpra.server.subsystem.http.monotonic", return_value=100))

    def test_discovery_expires_per_endpoint(self):
        self.server.get_displays.return_value = {}
        self.server.get_xpra_sessions.return_value = {":1": {"state": "LIVE", "socket-path": "test"}}
        _, headers, body = self.sessions("/Sessions", b"")
        self.assertEqual(json.loads(body), {":1": {"state": "LIVE"}})
        headers.clear()

        self.clock.return_value += DISCOVERY_CACHE_TTL / 2
        self.assertEqual(self.displays("/Displays", b"")[2], b"{}")
        self.assertEqual(self.sessions("/Sessions/extra", b"")[1]["Content-Length"], len(body))
        self.server.get_xpra_sessions.assert_called_once_with()

        self.clock.return_value += DISCOVERY_CACHE_TTL / 2
        self.server.get_xpra_sessions.return_value = {}
        self.assertEqual(self.sessions("/Sessions", b"")[2], b"{}")
        self.assertEqual(self.server.get_xpra_sessions.call_count, 2)
        self.assertEqual(self.displays("/Displays", b"")[2], b"{}")
        self.server.get_displays.assert_called_once_with()

    def test_concurrent_requests_share_a_slow_refresh(self):
        refresh_started = Event()
        finish_refresh = Event()
        second_started = Event()

        def discover():
            refresh_started.set()
            self.assertTrue(finish_refresh.wait(5))
            return {}

        def second_request():
            second_started.set()
            return self.sessions("/Sessions", b"")

        self.server.get_xpra_sessions.side_effect = discover
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(self.sessions, "/Sessions", b"")
            try:
                self.assertTrue(refresh_started.wait(5))
                self.clock.return_value += DISCOVERY_CACHE_TTL * 2
                second = workers.submit(second_request)
                self.assertTrue(second_started.wait(5))
                with self.assertRaises(TimeoutError):
                    second.result(timeout=0.1)
            finally:
                finish_refresh.set()
            self.assertEqual(first.result(timeout=5), second.result(timeout=5))
        self.server.get_xpra_sessions.assert_called_once_with()

    def test_failed_refresh_is_retried_after_expiry(self):
        self.server.get_xpra_sessions.side_effect = (ValueError("failed scan"), {})
        with self.assertRaises(ValueError):
            self.sessions("/Sessions", b"")
        with self.assertRaises(RuntimeError):
            self.sessions("/Sessions", b"")
        self.server.get_xpra_sessions.assert_called_once_with()

        self.clock.return_value += DISCOVERY_CACHE_TTL
        self.assertEqual(self.sessions("/Sessions", b"")[2], b"{}")
        self.assertEqual(self.server.get_xpra_sessions.call_count, 2)


if __name__ == "__main__":
    unittest.main()
