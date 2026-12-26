#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from unittest.mock import patch

from xpra.client.gtk3 import launcher
from xpra.scripts.config import InitException


class LauncherTest(unittest.TestCase):

    def test_url_encryption(self):
        key = os.urandom(32).hex()
        app = launcher.ApplicationWindow()
        app.update_options_from_url(f"xpra+tcp://host:10000/?keydata={key}")
        self.assertEqual((app.config.mode, app.config.encryption, app.config.keydata), ("tcp", "AES", key))
        with patch.object(app, "start_client") as start, \
             patch.object(launcher, "configure_env"), patch.object(launcher, "configure_logging"), \
             patch.object(launcher, "configure_network"), patch.object(launcher, "get_ssl_options", return_value={}):
            app.connect_builtin()
        self.assertEqual((start.call_args.args[0]["encryption"], start.call_args.args[0]["keydata"]), ("AES", key))
        app = launcher.ApplicationWindow()
        app.update_options_from_url("xpraws://user:password@host:10000/?encryption=AES")
        self.assertEqual((app.config.mode, app.config.encryption, app.config.keydata, app.config.password),
                         ("ws", "AES", "", "password"))
        for query in ("encryption=", "keydata=weak", "keyfile=./key.txt", "padding=16"):
            with self.subTest(query=query), self.assertRaises(InitException):
                launcher.ApplicationWindow().update_options_from_url(f"tcp://host:10000/?{query}")

    def test_url(self):
        for url, expected in (
            ("tcp://host:10000", {"mode": "tcp", "host": "host", "port": 10000}),
            ("xpra+tcp://host:10000/", {"mode": "tcp", "host": "host", "port": 10000, "path": ""}),
            ("xpra+ws://host:10000/", {"mode": "ws", "host": "host", "port": 10000, "path": ""}),
            ("xpra+tcp://user:pass@host:10000/10?quality=20", {
                "mode": "tcp", "host": "host", "port": 10000, "path": "10",
                "username": "user", "password": "pass", "quality": 20,
            }),
            ("tcp://user:a:b@host:10000/", {"host": "host", "port": 10000, "username": "user", "password": "a:b"}),
            ("tcp://user%40domain:a%2Fb:c%25@host:10000/", {
                "host": "host", "port": 10000, "username": "user@domain", "password": "a/b:c%",
            }),
        ):
            with self.subTest(url=url):
                app = launcher.ApplicationWindow()
                app.update_options_from_url(url)
                self.assertEqual({k: getattr(app.config, k) for k in expected}, expected)


if __name__ == "__main__":
    unittest.main()
