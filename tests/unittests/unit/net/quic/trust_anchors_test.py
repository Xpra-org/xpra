#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
    The trust anchors given with `ssl-ca-certs` or `ssl-ca-data` replace the CA bundle with QUIC,
    as they do with ssl: these tests use real handshakes and the same certificates.
"""

import asyncio
import os
import shutil
import ssl
import tempfile
import unittest
from base64 import b64encode
from unittest.mock import patch

from xpra.scripts.config import InitException, InitExit
from unit.net.tls import trust_anchors_test as tls_test

try:
    # also raises ImportError if aioquic is too old:
    from xpra.net.quic import common as quic_common
except ImportError:
    quic_common = None


@unittest.skipUnless(quic_common, "aioquic is missing or too old")
@unittest.skipUnless(tls_test.OPENSSL, "openssl is required to generate test certificates")
class QuicTrustAnchorsTest(unittest.TestCase):
    run_openssl = tls_test.TrustAnchorsTest.__dict__["run_openssl"]
    make_ca = tls_test.TrustAnchorsTest.__dict__["make_ca"]
    make_leaf = tls_test.TrustAnchorsTest.__dict__["make_leaf"]
    setUpClass = tls_test.TrustAnchorsTest.__dict__["setUpClass"]
    tearDownClass = tls_test.TrustAnchorsTest.__dict__["tearDownClass"]

    def setUp(self) -> None:
        from xpra.net.quic import client
        bundle = patch.object(client, "find_ca_bundle", return_value=self.public_ca[0])
        bundle.start()
        self.addCleanup(bundle.stop)

    @staticmethod
    def configure(ca_certs="", ca_data="", verify_mode="required"):
        from xpra.net.quic.client import _make_quic_configuration
        return _make_quic_configuration("", "", "", ca_certs, ca_data, verify_mode, "127.0.0.1", "127.0.0.1")

    def accepts(self, server_cert: tuple[str, str], **options) -> bool:
        from aioquic.asyncio.client import connect
        from aioquic.asyncio.server import serve
        from aioquic.h3.connection import H3_ALPN
        from aioquic.quic.configuration import QuicConfiguration
        client_config = self.configure(**options)
        server_config = QuicConfiguration(alpn_protocols=H3_ALPN, is_client=False)
        server_config.load_cert_chain(*server_cert)

        async def handshake() -> bool:
            server = await serve("127.0.0.1", 0, configuration=server_config)
            port = server._transport.get_extra_info("sockname")[1]
            try:
                async with asyncio.timeout(10):
                    async with connect("127.0.0.1", port, configuration=client_config, local_port=0):
                        return True
            except ConnectionError:
                return False
            finally:
                server.close()
        return asyncio.run(handshake())

    def check_private_only(self, **options) -> None:
        self.assertTrue(self.accepts(self.private_leaf, **options))
        self.assertFalse(self.accepts(self.public_leaf, **options))

    def test_default(self) -> None:
        for ca_certs in ("", "default"):
            self.assertTrue(self.accepts(self.public_leaf, ca_certs=ca_certs))
            self.assertFalse(self.accepts(self.private_leaf, ca_certs=ca_certs))

    def test_ca_certs(self) -> None:
        self.check_private_only(ca_certs=self.private_ca[0])

    def test_ca_certs_directory(self) -> None:
        capath = tempfile.mkdtemp(dir=self.tmpdir)
        shutil.copy(self.private_ca[0], os.path.join(capath, "ca.pem"))
        self.run_openssl("rehash", capath)
        self.check_private_only(ca_certs=capath)

    def test_ca_data(self) -> None:
        with open(self.private_ca[0], "rb") as f:
            pem = f.read()
        der = ssl.PEM_cert_to_DER_cert(pem.decode("ascii"))
        for data in (pem, der):
            for ca_data in (data.hex(), "base64:" + b64encode(data).decode("ascii")):
                with self.subTest(ca_data=ca_data[:20]):
                    self.check_private_only(ca_certs="default", ca_data=ca_data)

    def test_ca_certs_and_ca_data(self) -> None:
        with open(self.private_ca[0], "rb") as f:
            ca_data = f.read().hex()
        for cert in (self.public_leaf, self.private_leaf):
            self.assertTrue(self.accepts(cert, ca_certs=self.public_ca[0], ca_data=ca_data))

    def test_invalid(self) -> None:
        # must fail before connecting, and not fall back to the CA bundle:
        for ca_data in ("!!!", "0xzz", b"not a certificate".hex()):
            with self.subTest(ca_data=ca_data):
                with self.assertRaises((InitException, InitExit)):
                    self.configure(ca_data=ca_data)
        with self.assertRaises(InitException):
            self.configure(ca_certs="/does/not/exist.pem")

    def test_connect_to_quic(self) -> None:
        # the option must make it from the display description to the configuration:
        from xpra.net import connect
        from xpra.net.quic import client
        with open(self.private_ca[0], "rb") as f:
            pem = f.read()
        ssl_options = {"ca-certs": "default", "ca-data": pem.hex(), "server-verify-mode": "required"}

        class FakeWebSocketClient:
            def __init__(self, _connection):
                pass

        with patch.object(client, "QuicConnection") as quic_connection, \
                patch.object(client, "WebSocketClient", FakeWebSocketClient), \
                patch.object(client, "_quic_connect", side_effect=lambda create_protocol, *_args: create_protocol()):
            connect.connect_to_quic({"type": "quic", "host": "127.0.0.1", "port": 9, "ssl-options": ssl_options})
        configuration = quic_connection.call_args.kwargs["configuration"]
        self.assertIsNone(configuration.cafile)
        self.assertEqual(ssl.PEM_cert_to_DER_cert(configuration.cadata.decode("ascii")),
                         ssl.PEM_cert_to_DER_cert(pem.decode("ascii")))


def main():
    unittest.main()


if __name__ == "__main__":
    main()
