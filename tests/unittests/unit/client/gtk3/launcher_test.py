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
