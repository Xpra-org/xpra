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
from xpra.scripts.config import InitException
from xpra.net.tls.socket import get_ssl_wrap_socket_context, ssl_handshake, ssl_wrap_socket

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
        # a server with a valid certificate for its name, which the user connects to by IP address:
        cls.named_leaf = cls.make_leaf("server.example", cls.public_ca, "DNS:server.example")
        # and anyone with a valid certificate for another name:
        cls.other_leaf = cls.make_leaf("other.example", cls.public_ca, "DNS:other.example")
        # a self-signed certificate, which is not valid for the IP address either:
        cls.self_signed = (os.path.join(cls.tmpdir, "self-signed.pem"), os.path.join(cls.tmpdir, "self-signed.key"))
        cls.run_openssl("req", "-new", "-x509", "-days", "1", "-nodes", "-newkey", "rsa:2048",
                        "-keyout", cls.self_signed[1], "-out", cls.self_signed[0], "-subj", "/CN=localhost")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self) -> None:
        # don't touch the user's ssl host config:
        self.hosts_dir = os.path.join(tempfile.mkdtemp(prefix="xpra-ssl-hosts-"), "ssl", "hosts")
        self.addCleanup(shutil.rmtree, os.path.dirname(os.path.dirname(self.hosts_dir)), True)
        env = patch.dict(os.environ, {
            "SSL_CERT_FILE": self.public_ca[0],
            "SSL_CERT_DIR": self.tmpdir,
            "XPRA_SSL_HOSTS_CONFIG_DIRS": self.hosts_dir,
        })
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

    def test_pem_ca_data(self) -> None:
        # a hex or base64 encoded PEM file, as documented:
        with open(self.private_ca[0], "rb") as f:
            pem = f.read()
        for ca_data in (pem.hex(), "base64:" + b64encode(pem).decode("ascii")):
            with self.subTest(ca_data=ca_data[:10]):
                self.connect(self.serve(self.private_leaf), ca_data=ca_data)
                with self.assertRaises(SSLVerifyFailure):
                    self.connect(self.serve(self.public_leaf), ca_data=ca_data)

    def test_invalid_ca_data(self) -> None:
        # must not fall back to the system store:
        for ca_data in ("!!!", "0xzz", "base64:A"):
            with self.subTest(ca_data=ca_data):
                with self.assertRaises(InitException):
                    get_ssl_wrap_socket_context(ca_data=ca_data, server_side=False)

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

    # the client's "connect anyway" choice, from `parse_display_name` to `connect_to_tcp` and `apply_ssl_retry`:
    def serve_many(self, server_cert: tuple[str, str]) -> int:
        # a server which accepts any number of connections, and whose certificate can be changed:
        self.current_cert = server_cert
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen(5)

        def accept() -> None:
            while True:
                try:
                    conn, _ = listener.accept()
                except OSError:
                    return
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(*self.current_cert)
                try:
                    with context.wrap_socket(conn, server_side=True) as ssl_conn:
                        ssl_conn.recv(1)
                except OSError:
                    pass
                finally:
                    conn.close()
        Thread(target=accept, daemon=True).start()
        return listener.getsockname()[1]

    def parse(self, port: int, *cmdline: str) -> dict:
        from xpra.scripts.config import get_defaults
        from xpra.scripts.parsing import parse_display_name
        from xpra.util.objects import AdHocStruct
        opts = AdHocStruct()
        for k, v in get_defaults().items():
            setattr(opts, k.replace("-", "_"), v)
        for arg in cmdline:
            k, v = arg[2:].split("=", 1)
            setattr(opts, k.replace("-", "_"), v)
        desc = parse_display_name(opts, f"ssl://127.0.0.1:{port}/", ["xpra", "attach"] + list(cmdline))
        return dict(desc, timeout=5, retry=False)

    def connect_desc(self, desc: dict) -> None:
        from xpra.net.connect import connect_to_tcp
        connect_to_tcp(desc).close()

    def retry(self, desc: dict, accept=True) -> bool:
        # connect, which must fail, and let the user choose:
        from xpra.scripts.main import apply_ssl_retry
        with self.assertRaises(SSLVerifyFailure) as cm:
            self.connect_desc(desc)
        with patch("xpra.scripts.pinentry.confirm", return_value=accept) as confirm:
            retry = apply_ssl_retry(cm.exception, desc)
        self.prompts = confirm.call_count
        return retry

    def test_connect_anyway_pins_the_certificate(self) -> None:
        port = self.serve_many(self.named_leaf)
        desc = self.parse(port)
        self.assertTrue(self.retry(desc))
        self.assertEqual(self.prompts, 1)
        self.assertFalse(desc["ssl-options"]["check-hostname"])
        self.connect_desc(desc)
        # the next session uses the saved options:
        self.connect_desc(self.parse(port))

    def test_connect_anyway_rejects_other_certificates(self) -> None:
        port = self.serve_many(self.named_leaf)
        self.assertTrue(self.retry(self.parse(port)))
        # later, someone else answers with a valid certificate for another name:
        self.current_cert = self.other_leaf
        desc = self.parse(port)
        self.assertFalse(desc["ssl-options"]["check-hostname"])
        # it is not accepted silently: the user is warned that the certificate has changed
        self.check_changed(desc)

    def check_changed(self, desc: dict) -> None:
        from xpra.scripts.main import apply_ssl_retry
        with self.assertRaises(SSLVerifyFailure) as cm:
            self.connect_desc(desc)
        with patch("xpra.scripts.pinentry.confirm", return_value=False) as confirm:
            self.assertFalse(apply_ssl_retry(cm.exception, desc))
        confirm.assert_called_once()
        self.assertEqual(confirm.call_args.args[1], "SSL Certificate Changed")
        # and declining keeps the certificate accepted previously:
        with self.assertRaises(SSLVerifyFailure):
            self.connect_desc(self.parse(desc["port"]))

    def test_connect_anyway_declined(self) -> None:
        port = self.serve_many(self.named_leaf)
        self.assertFalse(self.retry(self.parse(port), accept=False))
        self.assertEqual(self.prompts, 1)
        self.assertFalse(os.path.exists(self.hosts_dir))
        self.assertTrue(self.parse(port)["ssl-options"]["check-hostname"])

    def test_connect_anyway_not_offered_with_explicit_ca_certs(self) -> None:
        # the user chose the certificate authorities to trust, and the name does not match:
        port = self.serve_many(self.named_leaf)
        self.assertFalse(self.retry(self.parse(port, f"--ssl-ca-certs={self.public_ca[0]}")))
        self.assertEqual(self.prompts, 0)

    def test_connect_anyway_not_offered_with_explicit_ca_data(self) -> None:
        # the explicitly chosen trust anchor must not be combined with a saved certificate:
        with open(self.public_ca[0], encoding="ascii") as f:
            ca_data = "base64:" + b64encode(ssl.PEM_cert_to_DER_cert(f.read())).decode("ascii")
        port = self.serve_many(self.named_leaf)
        self.assertFalse(self.retry(self.parse(port, f"--ssl-ca-data={ca_data}")))
        self.assertEqual(self.prompts, 0)
        # the same applies when a certificate was accepted on an earlier connection:
        from xpra.net.tls.file import save_ssl_config_file, save_ssl_options
        with open(self.named_leaf[0], "rb") as f:
            cert_file = save_ssl_config_file("127.0.0.1", port, "cert.pem", "certificate", f.read())
        save_ssl_options("127.0.0.1", port, {"ca-certs": cert_file, "check-hostname": False})
        self.assertFalse(self.retry(self.parse(port, f"--ssl-ca-data={ca_data}")))
        self.assertEqual(self.prompts, 0)

    def test_self_signed_then_connect_anyway(self) -> None:
        port = self.serve_many(self.self_signed)
        desc = self.parse(port)
        # accept the self-signed certificate, then connect anyway with the IP address:
        self.assertTrue(self.retry(desc))
        self.assertTrue(self.retry(desc))
        self.assertFalse(desc["ssl-options"]["check-hostname"])
        self.connect_desc(desc)
        self.connect_desc(self.parse(port))
        # a public certificate for another name is not accepted either:
        self.current_cert = self.other_leaf
        self.check_changed(self.parse(port))

    def test_legacy_check_hostname_ignored(self) -> None:
        from xpra.net.tls.file import save_ssl_options
        port = self.serve_many(self.other_leaf)
        # what "connect anyway" used to save:
        save_ssl_options("127.0.0.1", port, {"check-hostname": False})
        desc = self.parse(port)
        self.assertTrue(desc["ssl-options"]["check-hostname"])
        with self.assertRaises(SSLVerifyFailure):
            self.connect_desc(desc)

    def test_saved_check_hostname_ignored_with_cmdline_ca_certs(self) -> None:
        from xpra.net.tls.file import save_ssl_options
        port = self.serve_many(self.other_leaf)
        save_ssl_options("127.0.0.1", port, {"check-hostname": False, "ca-certs": self.named_leaf[0]})
        self.assertFalse(self.parse(port)["ssl-options"]["check-hostname"])
        desc = self.parse(port, f"--ssl-ca-certs={self.public_ca[0]}")
        self.assertTrue(desc["ssl-options"]["check-hostname"])
        with self.assertRaises(SSLVerifyFailure):
            self.connect_desc(desc)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
