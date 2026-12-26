#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import ssl
import base64
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from aioquic.quic.configuration import QuicConfiguration
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from xpra.net.quic import client
from xpra.scripts.config import InitException, InitExit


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

    def test_ca_data(self):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-ca")])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - timedelta(minutes=1))
                .not_valid_after(now + timedelta(days=1))
                .sign(key, hashes.SHA256()))
        pem = cert.public_bytes(serialization.Encoding.PEM)
        der = ssl.PEM_cert_to_DER_cert(pem.decode("ascii"))
        for encoded in ("b64:" + base64.b64encode(pem).decode("ascii"), der.hex()):
            with self.subTest(encoded=encoded[:8]):
                config = QuicConfiguration(is_client=True)
                with patch.object(client, "find_ca_bundle", side_effect=AssertionError("system trust must not be used")):
                    client.load_trust_anchors(config, "", encoded)
                self.assertEqual(config.cadata, pem)

    def test_invalid_ca_data(self):
        for encoded in ("not-base64!", "b64:" + base64.b64encode(b"not a certificate").decode("ascii")):
            with self.subTest(encoded=encoded), self.assertRaises((InitException, InitExit)):
                client.load_trust_anchors(QuicConfiguration(is_client=True), "", encoded)


if __name__ == "__main__":
    unittest.main()
