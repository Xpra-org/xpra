#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
from unittest.mock import patch

from aioquic.quic.configuration import QuicConfiguration

from xpra.net.quic import client
from xpra.scripts.config import InitException


class QuicTrustAnchorsTest(unittest.TestCase):

    def test_explicit_file_and_directory(self):
        with tempfile.TemporaryDirectory() as root:
            cert = os.path.join(root, "ca.pem")
            with open(cert, "wb") as f:
                f.write(b"certificate")
            for value, expected in ((cert, (cert, None)), (root, (None, root))):
                with self.subTest(value=value):
                    config = QuicConfiguration(is_client=True)
                    client.load_trust_anchors(config, value)
                    self.assertEqual((config.cafile, config.capath), expected)

    def test_default_and_auto(self):
        with patch.object(client, "find_ca_bundle", return_value="/system/ca.pem"), \
             patch("xpra.net.socket_util.find_ssl_cert", return_value=""):
            for value in ("", "default", "auto"):
                with self.subTest(value=value):
                    config = QuicConfiguration(is_client=True)
                    client.load_trust_anchors(config, value)
                    self.assertEqual(config.cafile, "/system/ca.pem")

    def test_invalid_path(self):
        with self.assertRaises(InitException):
            client.load_trust_anchors(QuicConfiguration(is_client=True), "/does/not/exist.pem")


if __name__ == "__main__":
    unittest.main()
