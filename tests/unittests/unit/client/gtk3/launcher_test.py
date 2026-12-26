#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
from unittest.mock import patch

from xpra.client.gtk3 import launcher
from xpra.config import InitExit


class LauncherTest(unittest.TestCase):

    def load(self, contents: str):
        app = launcher.ApplicationWindow()
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "session.xpra")
            with open(filename, "w", encoding="utf8") as f:
                f.write(contents)
            app.update_options_from_file(filename)
        return app

    def get_connection(self, app) -> dict:
        with patch.object(app, "start_client") as start_client, patch.object(launcher, "configure_network"), \
                patch.object(launcher, "configure_env"), patch.object(launcher, "configure_logging"):
            app.connect_builtin()
        return start_client.call_args[0][0]

    def test_url(self):
        for url, expected in (
            ("tcp://host:10000", {"mode": "tcp", "host": "host", "port": 10000}),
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

    def test_url_encryption(self):
        key = os.urandom(32).hex()
        app = launcher.ApplicationWindow()
        app.update_options_from_url(f"xpra+tcp://host:10000/?keydata={key}&padding=16")
        params = self.get_connection(app)
        self.assertEqual({k: params.get(k) for k in ("encryption", "encryption-keydata", "padding")},
                         {"encryption": "AES", "encryption-keydata": key, "padding": "16"})
        app = launcher.ApplicationWindow()
        app.update_options_from_url("ws://user:foo@host:10000/?encryption=AES")
        params = self.get_connection(app)
        self.assertEqual((params["encryption"], params["password"]), ("AES", "foo"))
        for query in ("encryption=", "encryption=other", "keydata=weak", "encryption=no&keydata=" + key):
            with self.subTest(query=query), self.assertRaises(InitExit):
                launcher.ApplicationWindow().update_options_from_url("tcp://host:10000/?" + query)

    def test_encryption(self):
        for mode in ("tcp", "ws"):
            base = f"mode={mode}\nhost=host\nport=10000\n"
            params = self.get_connection(self.load(base))
            self.assertNotIn("encryption", params)
            self.assertNotIn("encryption-keyfile", params)
            params = self.get_connection(self.load(base + "encryption=AES\nencryption-keyfile=./key.txt\n"))
            self.assertEqual(params["type"], mode)
            self.assertEqual(params["encryption"], "AES")
            self.assertEqual(params["encryption-keyfile"], "./key.txt")
            params = self.get_connection(self.load(base + "encryption-keyfile=./key.txt\n"))
            self.assertEqual(params["encryption-keyfile"], "./key.txt")

    def test_encryption_modes(self):
        app = self.load("mode=tcp\nhost=host\nport=10000\nencryption=AES\nencryption-keyfile=./key.txt\n")
        modes = launcher.get_connection_modes()
        for mode in ("tcp", "ws"):
            self.assertIn(mode, modes)
            app.set_mode(f"{mode} + aes")
            self.assertEqual((app.config.mode, app.config.encryption), (mode, "AES"))
            self.assertEqual(app.config.encryption_keyfile, "./key.txt")
            self.assertIn(f"{mode} + aes", modes)
        app.set_mode("ws")
        self.assertEqual((app.config.mode, app.config.encryption, app.config.encryption_keyfile), ("ws", "", ""))
        self.assertNotIn("encryption", self.get_connection(app))
        # not shown in the list, so this must not be lost:
        app = self.load("mode=ssl\nhost=host\nencryption=AES\n")
        app.set_mode("ssl")
        self.assertEqual(app.config.encryption, "AES")
        app.set_mode("wss")
        self.assertEqual(app.config.encryption, "")

    def test_encryption_password(self):
        params = self.get_connection(self.load("mode=tcp\nhost=host\nport=10000\nencryption=AES\npassword=foo\n"))
        self.assertEqual(params["password"], "foo")

    def test_save_encryption(self):
        self.assertIn("encryption", launcher.SAVED_FIELDS)
        self.assertIn("encryption-keyfile", launcher.SAVED_FIELDS)
        app = self.load("mode=tcp\nhost=host\nencryption=AES\nencryption-keyfile=./key.txt\n")
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "saved.xpra")
            launcher.save_config(filename, app.config, app.config_keys, extras_types=launcher.LAUNCHER_OPTION_TYPES)
            with open(filename, encoding="utf8") as f:
                lines = f.read().splitlines()
        self.assertIn("encryption=AES", lines)
        self.assertIn("encryption-keyfile=./key.txt", lines)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
