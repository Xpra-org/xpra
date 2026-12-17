#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
    The trust anchors given with `ssl-ca-certs` or `ssl-ca-data` replace the system store,
    which is simulated here with `SSL_CERT_FILE`: a "public" CA that signs certificates for any name.
"""

import os
import ssl
import shutil
import socket
import tempfile
import unittest
import subprocess
from base64 import b64encode
from threading import Thread
from unittest.mock import patch

from xpra.os_util import OPENBSD
from xpra.net.tls.common import SSLVerifyFailure
from xpra.net.tls.socket import ssl_handshake, ssl_wrap_socket

OPENSSL = shutil.which("openssl")


@unittest.skipUnless(OPENSSL, "openssl is required to generate test certificates")
@unittest.skipIf(OPENBSD, "certificate verification differs with LibreSSL")
class TrustAnchorsTest(unittest.TestCase):

    @classmethod
    def run_openssl(cls, *args: str) -> None:
        r = subprocess.run((OPENSSL, ) + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if r.returncode != 0:
            shutil.rmtree(cls.tmpdir, ignore_errors=True)
            raise unittest.SkipTest(f"openssl failed: {r.stderr.decode('utf8', 'replace')}")

    @classmethod
    def make_ca(cls, name: str) -> tuple[str, str]:
        key, cert = os.path.join(cls.tmpdir, f"{name}.key"), os.path.join(cls.tmpdir, f"{name}.pem")
        cls.run_openssl("req", "-x509", "-new", "-nodes", "-newkey", "rsa:2048", "-days", "1",
                        "-keyout", key, "-out", cert, "-subj", f"/CN={name}",
                        "-addext", "basicConstraints=critical,CA:TRUE",
                        "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        return cert, key

    @classmethod
    def make_leaf(cls, name: str, ca: tuple[str, str], san="IP:127.0.0.1") -> tuple[str, str]:
        key, csr, cert = (os.path.join(cls.tmpdir, f"{name}.{ext}") for ext in ("key", "csr", "pem"))
        extfile = os.path.join(cls.tmpdir, f"{name}.ext")
        with open(extfile, "w", encoding="latin1") as f:
            f.write("\n".join((
                f"subjectAltName={san}",
                "authorityKeyIdentifier=keyid,issuer",
                "subjectKeyIdentifier=hash",
                "basicConstraints=CA:FALSE",
                "keyUsage=critical,digitalSignature,keyEncipherment",
                "extendedKeyUsage=serverAuth,clientAuth",
            )) + "\n")
        cls.run_openssl("req", "-new", "-nodes", "-newkey", "rsa:2048", "-keyout", key, "-out", csr, "-subj", f"/CN={name}")
        cls.run_openssl("x509", "-req", "-in", csr, "-CA", ca[0], "-CAkey", ca[1], "-CAcreateserial", "-days", "1",
                        "-out", cert, "-extfile", extfile)
        return cert, key

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = tempfile.mkdtemp(prefix="xpra-ssl-anchors-")
        cls.public_ca = cls.make_ca("public-ca")
        cls.private_ca = cls.make_ca("private-ca")
        # the legitimate server, with a certificate from the private CA:
        cls.private_leaf = cls.make_leaf("private-server", cls.private_ca)
        # anyone with a certificate for the same address from a CA in the system store:
        cls.public_leaf = cls.make_leaf("public-server", cls.public_ca)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self) -> None:
        env = patch.dict(os.environ, {"SSL_CERT_FILE": self.public_ca[0], "SSL_CERT_DIR": self.tmpdir})
        env.start()
        self.addCleanup(env.stop)

    def serve(self, server_cert: tuple[str, str], **server_options) -> int:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(10)
        self.server_error = None

        def accept() -> None:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            try:
                ssl_conn = ssl_wrap_socket(conn, cert=server_cert[0], key=server_cert[1], server_side=True, **server_options)
                with ssl_conn:
                    ssl_handshake(ssl_conn, 5)
                    try:
                        ssl_conn.recv(1)
                    except OSError:
                        # the client hangs up after its handshake
                        pass
            except Exception as e:
                self.server_error = e
            finally:
                conn.close()
        self.server_thread = thread = Thread(target=accept, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        return listener.getsockname()[1]

    def connect(self, port: int, **client_options) -> None:
        options = {"server_side": False, "server_hostname": "127.0.0.1", "check_hostname": True}
        options.update(client_options)
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        ssl_sock = ssl_wrap_socket(sock, **options)
        with ssl_sock:
            ssl_handshake(ssl_sock, 5)

    def test_default_uses_the_system_store(self) -> None:
        self.connect(self.serve(self.public_leaf), ca_certs="default")
        self.connect(self.serve(self.public_leaf), ca_certs="")

    def test_ca_certs_replace_the_system_store(self) -> None:
        self.connect(self.serve(self.private_leaf), ca_certs=self.private_ca[0])
        with self.assertRaises(SSLVerifyFailure):
            self.connect(self.serve(self.public_leaf), ca_certs=self.private_ca[0])

    def test_ca_certs_directory_replace_the_system_store(self) -> None:
        capath = tempfile.mkdtemp(dir=self.tmpdir)
        self.run_openssl("rehash", capath)
        with self.assertRaises(SSLVerifyFailure):
            self.connect(self.serve(self.public_leaf), ca_certs=capath)

    def test_ca_data_replace_the_system_store(self) -> None:
        with open(self.private_ca[0], "rb") as f:
            ca_data = "base64:" + b64encode(ssl.PEM_cert_to_DER_cert(f.read().decode("ascii"))).decode("ascii")
        self.connect(self.serve(self.private_leaf), ca_data=ca_data)
        with self.assertRaises(SSLVerifyFailure):
            self.connect(self.serve(self.public_leaf), ca_data=ca_data)

    def test_leaf_certificate_as_trust_anchor(self) -> None:
        # pinning the server certificate, which is not self-signed and whose CA we don't have:
        self.connect(self.serve(self.private_leaf), ca_certs=self.private_leaf[0])
        with self.assertRaises(SSLVerifyFailure):
            self.connect(self.serve(self.public_leaf), ca_certs=self.private_leaf[0])

    def test_client_certificates(self) -> None:
        # the server side verifies client certificates against its `ssl-ca-certs` only:
        server_options = {"client_verify_mode": "required", "ca_certs": self.private_ca[0]}
        for client_cert, accepted in ((self.private_leaf, True), (self.public_leaf, False)):
            with self.subTest(client_cert=client_cert[0]):
                port = self.serve(self.private_leaf, **server_options)
                try:
                    self.connect(port, ca_certs=self.private_ca[0], cert=client_cert[0], key=client_cert[1])
                except (SSLVerifyFailure, OSError):
                    # with TLS 1.2, the client sees the server's rejection during the handshake,
                    # with TLS 1.3 it may only see it afterwards, or not at all:
                    self.assertFalse(accepted)
                self.server_thread.join(10)
                self.assertFalse(self.server_thread.is_alive())
                if accepted:
                    self.assertIsNone(self.server_error)
                else:
                    self.assertIsNotNone(self.server_error)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
