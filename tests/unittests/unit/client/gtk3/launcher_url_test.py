#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.client.gtk3 import launcher


class LauncherTest(unittest.TestCase):

    def test_url(self):
        for url, expected in (
            ("tcp://host:10000", {"mode": "tcp", "host": "host", "port": 10000}),
            ("xpra+tcp://host:10000/", {"mode": "tcp", "host": "host", "port": 10000, "path": ""}),
            ("xpra+ws://host:10000/", {"mode": "ws", "host": "host", "port": 10000, "path": ""}),
            ("xpra+tcp://user:pass@host:10000/10?quality=20", {
                "mode": "tcp", "host": "host", "port": 10000, "path": "10",
                "username": "user", "password": "pass", "quality": 20,
            }),
        ):
            with self.subTest(url=url):
                app = launcher.ApplicationWindow()
                app.update_options_from_url(url)
                self.assertEqual({k: getattr(app.config, k) for k in expected}, expected)


if __name__ == "__main__":
    unittest.main()
