#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
    The trust anchors given with `ssl-ca-certs` replace the CA bundle with QUIC,
    as they do with ssl: these tests use real handshakes and the same certificates.
"""

import asyncio
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from xpra.scripts.config import InitException
from unit.net.tls import trust_anchors_test as tls_test

try:
    import aioquic
except ImportError:
    aioquic = None


@unittest.skipUnless(aioquic, "aioquic not available")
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
    def configure(ca_certs="", verify_mode="required"):
        from xpra.net.quic.client import _make_quic_configuration
        return _make_quic_configuration("", "", "", ca_certs, verify_mode, "127.0.0.1", "127.0.0.1")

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

    def test_invalid(self) -> None:
        # must fail before connecting:
        with self.assertRaises(InitException):
            self.configure(ca_certs="/does/not/exist.pem")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
