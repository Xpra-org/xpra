#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import ssl
import shutil
import socket
import tempfile
import unittest
import subprocess
from types import SimpleNamespace
from threading import Thread
from unittest.mock import patch
from time import monotonic

from xpra.net.tls.common import SSLVerifyFailure, SSL_VERIFY_SELF_SIGNED
from xpra.os_util import OPENBSD
from xpra.net.tls.socket import ssl_handshake, ssl_retry, warn_certificate_changed
from xpra.config import InitExit
from xpra.exit_codes import ExitCode


class TestSSLHandshakeTimeout(unittest.TestCase):

    @staticmethod
    def wrap(sock, server_side: bool):
        if server_side:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        else:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        # `do_wrap_socket` leaves the socket in blocking mode:
        sock.setblocking(True)
        return context.wrap_socket(sock, server_side=server_side, do_handshake_on_connect=False)

    def _check_silent_peer(self, server_side: bool) -> None:
        # the peer never sends anything, so the handshake can never complete:
        sock, peer = socket.socketpair()
        try:
            ssl_sock = self.wrap(sock, server_side)
            start = monotonic()
            with self.assertRaises(InitExit) as cm:
                ssl_handshake(ssl_sock, 0.5)
            elapsed = monotonic() - start
            self.assertIn("timed out", str(cm.exception))
            self.assertLess(elapsed, 5)
            # the original timeout (blocking) must be restored:
            self.assertIsNone(ssl_sock.gettimeout())
            ssl_sock.close()
        finally:
            sock.close()
            peer.close()

    def test_client_side_timeout(self) -> None:
        self._check_silent_peer(False)

    def test_server_side_timeout(self) -> None:
        self._check_silent_peer(True)

    def _check_closed_peer(self, server_side: bool, read_first: bool) -> None:
        # the peer closes the connection without completing the handshake:
        sock, peer = socket.socketpair()

        def close_peer() -> None:
            if read_first:
                peer.recv(4096)
            peer.close()
        closer = Thread(target=close_peer, daemon=True)
        try:
            ssl_sock = self.wrap(sock, server_side)
            closer.start()
            if not read_first:
                closer.join()
            with self.assertRaises(InitExit) as cm:
                ssl_handshake(ssl_sock, 5)
            self.assertEqual(cm.exception.status, ExitCode.SSL_FAILURE)
            self.assertIn("closed during the SSL handshake", str(cm.exception))
            ssl_sock.close()
        finally:
            closer.join(5)
            sock.close()

    def test_client_side_closed(self) -> None:
        # the server hangs up after receiving the `ClientHello`:
        self._check_closed_peer(False, True)

    def test_client_side_closed_before_hello(self) -> None:
        self._check_closed_peer(False, False)

    def test_server_side_closed(self) -> None:
        # ie: a port scanner or a health check
        self._check_closed_peer(True, False)


OPENSSL = shutil.which("openssl")


@unittest.skipUnless(OPENSSL, "openssl is required to generate a test certificate")
@unittest.skipIf(OPENBSD, "certificate verification differs with LibreSSL")
class TestSSLVerifyFailure(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = tempfile.mkdtemp(prefix="xpra-ssl-verify-")
        cls.cert = os.path.join(cls.tmpdir, "cert.pem")
        cls.key = os.path.join(cls.tmpdir, "key.pem")
        # the certificate the server switches to:
        cls.new_cert = os.path.join(cls.tmpdir, "new-cert.pem")
        cls.new_key = os.path.join(cls.tmpdir, "new-key.pem")
        for cert, key in ((cls.cert, cls.key), (cls.new_cert, cls.new_key)):
            cmd = [
                OPENSSL, "req", "-new", "-x509", "-days", "1", "-nodes",
                "-newkey", "rsa:2048", "-keyout", key, "-out", cert,
                "-subj", "/CN=localhost",
            ]
            r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
            if r.returncode != 0 or not os.path.exists(cert):
                shutil.rmtree(cls.tmpdir, ignore_errors=True)
                raise unittest.SkipTest(f"failed to generate a test certificate: {r.stderr.decode('utf8', 'replace')}")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self) -> None:
        # don't touch the user's ssl host config, and accept the certificate without a dialog:
        self.hosts_dir = hosts_dir = os.path.join(tempfile.mkdtemp(prefix="xpra-ssl-hosts-"), "ssl", "hosts")
        self.addCleanup(shutil.rmtree, os.path.dirname(os.path.dirname(hosts_dir)), True)
        env = patch.dict(os.environ, {"XPRA_SSL_HOSTS_CONFIG_DIRS": hosts_dir})
        env.start()
        self.addCleanup(env.stop)
        self.confirm = patch("xpra.scripts.pinentry.confirm", return_value=True)
        self.confirm.start()
        self.addCleanup(self.confirm.stop)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(self.listener.close)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.listener.settimeout(10)
        self.use_certificate(self.cert, self.key)

        def serve() -> None:
            while True:
                try:
                    conn, _ = self.listener.accept()
                except OSError:
                    return
                try:
                    with self.server_context.wrap_socket(conn, server_side=True) as ssl_conn:
                        ssl_conn.recv(1)
                except OSError:
                    pass
                finally:
                    conn.close()
        Thread(target=serve, daemon=True).start()
        self.port = self.listener.getsockname()[1]
        self.display_desc = {
            "type": "ssl",
            "host": "127.0.0.1",
            "port": self.port,
            "ssl-options": {"server-hostname": "localhost", "ca-certs": "default"},
        }

    def handshake(self, ca_certs: str = "") -> None:
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        if ca_certs:
            context.load_verify_locations(cafile=ca_certs)
        else:
            context.load_default_certs()
        sock.setblocking(True)
        ssl_sock = context.wrap_socket(sock, server_hostname="localhost", do_handshake_on_connect=False)
        # `connect_to_tcp` closes the socket when the connection setup fails:
        with ssl_sock:
            ssl_handshake(ssl_sock, 5)

    def verify_failure(self) -> SSLVerifyFailure:
        with self.assertRaises(SSLVerifyFailure) as cm:
            self.handshake()
        e = cm.exception
        self.assertEqual(e.status, ExitCode.SSL_CERTIFICATE_VERIFY_FAILURE)
        self.assertEqual(e.verify_code, SSL_VERIFY_SELF_SIGNED)
        return e

    def der(self, pem: str) -> bytes:
        return ssl.PEM_cert_to_DER_cert(pem)

    def test_retry_after_close(self) -> None:
        e = self.verify_failure()
        with open(self.cert, encoding="latin1") as f:
            server_cert = f.read()
        if hasattr(ssl.SSLSocket, "get_unverified_chain"):
            # the certificate that failed is recorded, no need to download it again:
            self.assertEqual(self.der(e.cert_data), self.der(server_cert))
        mods = ssl_retry(e, self.display_desc)
        self.assertEqual(list(mods.keys()), ["ca-certs"])
        with open(mods["ca-certs"], encoding="latin1") as f:
            self.assertEqual(self.der(f.read()), self.der(server_cert))
        # the accepted certificate is enough to connect:
        self.handshake(mods["ca-certs"])

    def test_default_server_certificate_files(self) -> None:
        from xpra.net.tls.common import CERT_FILENAME, KEY_FILENAME
        from xpra.net.tls.socket import get_ssl_wrap_socket_context

        paths = {CERT_FILENAME: self.cert, KEY_FILENAME: self.key}
        with patch("xpra.net.tls.socket.find_ssl_cert", side_effect=paths.get) as find:
            context, kwargs = get_ssl_wrap_socket_context(server_side=True)
        self.assertIsInstance(context, ssl.SSLContext)
        self.assertTrue(kwargs["server_side"])
        self.assertEqual([call.args[0] for call in find.call_args_list], [CERT_FILENAME, KEY_FILENAME])

    def test_validate_certificate_data(self) -> None:
        from xpra.net.tls.file import validate_certificates
        with open(self.key, "rb") as key_file, open(self.cert, "rb") as cert_file:
            certificates = validate_certificates(key_file.read() + b"unrelated\n" + cert_file.read())
        self.assertNotIn(b"PRIVATE KEY", certificates)
        self.assertNotIn(b"unrelated", certificates)
        self.assertEqual(certificates.count(b"-----BEGIN CERTIFICATE-----"), 1)

    def test_upgrade_certificate_pin(self) -> None:
        from xpra.client.base.ssl_upgrade import get_ssl_upgrade_options
        from xpra.net.tls.socket import ssl_wrap_socket

        def handshake_with_pin(certfile: str) -> None:
            with open(certfile, "rb") as f:
                options = get_ssl_upgrade_options({"ssl-options": {"server-hostname": "localhost"}}, f.read())
            sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
            ssl_sock = ssl_wrap_socket(sock, **options)
            self.assertIsNotNone(ssl_sock)
            with ssl_sock:
                ssl_handshake(ssl_sock, 5)

        handshake_with_pin(self.cert)
        with self.assertRaises(SSLVerifyFailure):
            handshake_with_pin(self.new_cert)

    def test_upgrade_certificate_first_use_confirmation(self) -> None:
        from xpra.client.base.ssl_upgrade import get_ssl_upgrade_options, get_ssl_upgrade_pin
        from xpra.net.tls.file import find_ssl_config_file
        from xpra.net.tls.socket import ssl_wrap_socket

        with open(self.cert, "rb") as cert_file:
            cert_data = cert_file.read()
        conn = SimpleNamespace(options={
            "host": "127.0.0.1",
            "port": self.port,
            "ssl-options": {"server-hostname": "localhost"},
        })
        self.assertFalse(find_ssl_config_file("localhost", self.port))
        pin_data = get_ssl_upgrade_pin(conn, cert_data, confirm=True)
        self.assertTrue(find_ssl_config_file("localhost", self.port))
        self.assertEqual(ssl.PEM_cert_to_DER_cert(pin_data.decode("ascii")), ssl.PEM_cert_to_DER_cert(cert_data.decode("ascii")))

        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        ssl_sock = ssl_wrap_socket(sock, **get_ssl_upgrade_options(conn.options, pin_data))
        self.assertIsNotNone(ssl_sock)
        with ssl_sock:
            ssl_handshake(ssl_sock, 5)

    def check_download(self, display_desc: dict) -> None:
        e = self.verify_failure()
        # what older Python versions give us, which have no `get_unverified_chain()`:
        e.cert_data = ""
        with patch("ssl.get_server_certificate", side_effect=AssertionError("must not bypass the connection path")):
            mods = ssl_retry(e, display_desc)
        with open(self.cert, encoding="latin1") as f:
            server_cert = f.read()
        with open(mods["ca-certs"], encoding="latin1") as f:
            self.assertEqual(self.der(f.read()), self.der(server_cert))

    def test_retry_download(self) -> None:
        self.check_download(self.display_desc)

    def test_retry_download_via_proxy(self) -> None:
        # the destination is only reachable through the proxy:
        display_desc = dict(self.display_desc, host="unreachable.invalid", **{"proxy-host": "127.0.0.1"})
        port = self.port

        def proxy_connect(options: dict) -> socket.socket:
            self.assertEqual((options["host"], options["port"]), ("unreachable.invalid", port))
            return socket.create_connection(("127.0.0.1", port), timeout=5)
        with patch("xpra.net.connect.proxy_connect", side_effect=proxy_connect) as pc:
            self.check_download(display_desc)
        pc.assert_called_once()

    def test_retry_download_with_client_certificate(self) -> None:
        # the server only accepts clients that present a certificate,
        # so the download must use the configured one:
        self.server_context.verify_mode = ssl.CERT_REQUIRED
        self.server_context.load_verify_locations(cafile=self.cert)
        # with TLS 1.3, the client completes its handshake before the server rejects it:
        self.server_context.maximum_version = ssl.TLSVersion.TLSv1_2
        ssl_options = dict(self.display_desc["ssl-options"], cert=self.cert, key=self.key)
        self.check_download(dict(self.display_desc, **{"ssl-options": ssl_options}))

    def use_certificate(self, cert: str, key: str) -> None:
        self.server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.server_context.load_cert_chain(cert, key)

    def check_changed(self, ssl_options: dict, accept: bool) -> None:
        from xpra.scripts.clients import apply_ssl_retry
        display_desc = dict(self.display_desc, **{"ssl-options": ssl_options})
        with (
            patch("xpra.scripts.pinentry.confirm", return_value=accept) as confirm,
            patch("xpra.net.tls.socket.warn_certificate_changed", wraps=warn_certificate_changed) as warn,
        ):
            # connect the way the client does, retrying for as long as `apply_ssl_retry` says we should:
            for _ in range(5):
                ca_certs = display_desc["ssl-options"]["ca-certs"]
                try:
                    self.handshake("" if ca_certs == "default" else ca_certs)
                    connected = True
                    break
                except SSLVerifyFailure as e:
                    error = e
                    if not apply_ssl_retry(e, display_desc):
                        connected = False
                        break
            else:
                self.fail("the retries never stopped")
        # the user is asked once, and the warning is logged once:
        confirm.assert_called_once()
        self.assertIn("replace", confirm.call_args.args[2])
        warn.assert_called_once()
        self.assertEqual(connected, accept)
        with open(self.new_cert if accept else self.cert, encoding="latin1") as f:
            expected = self.der(f.read())
        with open(self.saved_cert, encoding="latin1") as f:
            self.assertEqual(self.der(f.read()), expected)
        if not accept:
            # the error tells the user why we stopped:
            self.assertIn("does not match the one accepted previously", str(error))

    def accept_and_change(self) -> dict:
        # start from scratch: nothing saved, and the server uses its original certificate:
        shutil.rmtree(self.hosts_dir, ignore_errors=True)
        self.use_certificate(self.cert, self.key)
        mods = ssl_retry(self.verify_failure(), self.display_desc)
        self.saved_cert = mods["ca-certs"]
        self.use_certificate(self.new_cert, self.new_key)
        return mods

    def test_changed_certificate(self) -> None:
        for accept in (False, True):
            with self.subTest(accept=accept):
                mods = self.accept_and_change()
                # the client loads the saved options, which use the certificate we accepted:
                self.check_changed(dict(self.display_desc["ssl-options"], **mods), accept)

    def test_changed_certificate_without_saved_options(self) -> None:
        for accept in (False, True):
            with self.subTest(accept=accept):
                # only the certificate is found, ie: the options file was removed:
                self.accept_and_change()
                self.check_changed(dict(self.display_desc["ssl-options"]), accept)

    def test_changed_certificate_unrecorded(self) -> None:
        # what older Python versions give us, which have no `get_unverified_chain()`:
        with patch("xpra.net.tls.socket.get_peer_cert_data", return_value=""):
            self.test_changed_certificate()

    def test_changed_certificate_unrecorded_without_saved_options(self) -> None:
        with patch("xpra.net.tls.socket.get_peer_cert_data", return_value=""):
            self.test_changed_certificate_without_saved_options()

    def test_retry_only_with_new_options(self) -> None:
        from xpra.scripts.clients import apply_ssl_retry
        e = self.verify_failure()
        self.assertTrue(apply_ssl_retry(e, self.display_desc))
        self.assertNotEqual(self.display_desc["ssl-options"]["ca-certs"], "default")
        # failing again with the certificate we accepted must not retry forever:
        self.assertFalse(apply_ssl_retry(e, self.display_desc))
        # and errors other than certificate verification failures are not retried:
        self.assertFalse(apply_ssl_retry(InitExit(ExitCode.SSL_FAILURE, "test"), self.display_desc))

    def pinned_desc(self, port: int = 0) -> dict:
        # what `parse_display_name` gives us for `tcp://` with `--ssl-upgrade=yes` and a saved certificate:
        port = port or self.port
        return dict(self.display_desc, **{
            "port": port,
            "display_name": f"tcp://127.0.0.1:{port}/",
            "timeout": 5,
            "retry": False,
            "ssl-upgrade-pin": True,
        })

    def save_pin(self, cert: str, port: int = 0) -> None:
        from xpra.net.tls.common import CERT_FILENAME
        from xpra.net.tls.file import save_ssl_config_file
        with open(cert, "rb") as f:
            self.assertTrue(save_ssl_config_file("localhost", port or self.port, CERT_FILENAME, "certificate", f.read()))

    def test_pinned_tcp_connection(self) -> None:
        from xpra.net.connect import connect_to_tcp
        self.save_pin(self.cert)
        conn = connect_to_tcp(self.pinned_desc())
        try:
            self.assertEqual(conn.socktype, "ssl")
        finally:
            conn.close()

    def test_pinned_tcp_connection_without_pin(self) -> None:
        from xpra.net.connect import connect_to_tcp
        with self.assertRaises(InitExit) as cm:
            connect_to_tcp(self.pinned_desc())
        self.assertEqual(cm.exception.status, ExitCode.SSL_FAILURE)

    def test_pinned_tcp_connection_ignores_system_cas(self) -> None:
        # the pin replaces the `ca-certs`, even if they would trust the server:
        from xpra.net.connect import connect_to_tcp
        self.save_pin(self.new_cert)
        desc = self.pinned_desc()
        desc["ssl-options"] = dict(desc["ssl-options"], **{"ca-certs": self.cert})
        with self.assertRaises(SSLVerifyFailure):
            connect_to_tcp(desc)

    def test_pinned_tcp_connection_certificate_changed(self) -> None:
        from xpra.net.connect import connect_to_tcp
        from xpra.scripts.clients import apply_ssl_retry
        for accept in (False, True):
            with self.subTest(accept=accept):
                self.save_pin(self.new_cert)
                desc = self.pinned_desc()
                with self.assertRaises(SSLVerifyFailure) as cm:
                    connect_to_tcp(desc)
                with patch("xpra.scripts.pinentry.confirm", return_value=accept) as confirm:
                    self.assertEqual(apply_ssl_retry(cm.exception, desc), accept)
                confirm.assert_called_once()
                if not accept:
                    continue
                # the replaced certificate becomes the new pin:
                conn = connect_to_tcp(desc)
                conn.close()
                # and the old one is no longer trusted:
                self.use_certificate(self.new_cert, self.new_key)
                try:
                    with self.assertRaises(SSLVerifyFailure):
                        connect_to_tcp(self.pinned_desc())
                finally:
                    self.use_certificate(self.cert, self.key)

    def test_pinned_tcp_connection_no_plain_fallback(self) -> None:
        # a server (or anything in the path) that does not speak TLS:
        from xpra.net.connect import connect_to_tcp
        plain = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(plain.close)
        plain.bind(("127.0.0.1", 0))
        plain.listen(1)
        plain.settimeout(10)
        port = plain.getsockname()[1]

        def reject() -> None:
            try:
                conn, _ = plain.accept()
            except OSError:
                return
            conn.close()
        Thread(target=reject, daemon=True).start()
        self.save_pin(self.cert, port)
        with self.assertRaises(InitExit) as cm:
            connect_to_tcp(self.pinned_desc(port))
        self.assertNotIsInstance(cm.exception, SSLVerifyFailure)
        self.assertEqual(cm.exception.status, ExitCode.SSL_FAILURE)
        self.assertIn("--ssl-upgrade=no", str(cm.exception))


def main():
    unittest.main()


if __name__ == "__main__":
    main()
