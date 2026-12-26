#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
    Drive the real server connection handling code with real sockets and real TLS:
    `accept_connection` then `NetworkServer.handle_new_connection`,
    both for `ssl` sockets and for `tcp` sockets upgraded to `ssl`.
"""

import os
import ssl
import shutil
import socket
import tempfile
import subprocess
import unittest
from time import sleep
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.net.socket_util import SocketListener, accept_connection
from xpra.net.tls import socket as tls_socket
from xpra.net.tls.connection import SSLSocketConnection
from xpra.server.subsystem.network import NetworkServer

OPENSSL = shutil.which("openssl")
# don't wait 20 seconds for clients that never complete the handshake:
HANDSHAKE_TIMEOUT = 1


def make_client_hello() -> bytes:
    # a real `ClientHello`, without completing the handshake:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    ssl_obj = context.wrap_bio(incoming, outgoing)
    try:
        ssl_obj.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return outgoing.read()


@unittest.skipUnless(OPENSSL, "openssl is required to generate a test certificate")
class ServerSSLConnectionTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = tempfile.mkdtemp(prefix="xpra-ssl-connection-")
        cls.cert = os.path.join(cls.tmpdir, "cert.pem")
        cls.key = os.path.join(cls.tmpdir, "key.pem")
        cmd = [
            OPENSSL, "req", "-new", "-x509", "-days", "1", "-nodes",
            "-newkey", "rsa:2048", "-keyout", cls.key, "-out", cls.cert,
            "-subj", "/CN=localhost",
        ]
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if r.returncode != 0 or not os.path.exists(cls.cert):
            shutil.rmtree(cls.tmpdir, ignore_errors=True)
            raise unittest.SkipTest("failed to generate a test certificate: %s" % r.stderr.decode("utf8", "replace"))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self) -> None:
        self.protocols = []
        protocols = self.protocols

        class TestNetworkServer(NetworkServer):
            def make_protocol(self, socktype: str, conn, *_args, **_kwargs):
                protocols.append((socktype, conn))

        server = TestNetworkServer(SimpleNamespace(subsystems={}))
        server._socket_timeout = 5
        server._ssl_attributes = {
            "cert": self.cert,
            "key": self.key,
            "client-verify-mode": "none",
        }
        # only xpra over ssl, no http:
        server.ssl_mode = "tcp"
        server.ssl_upgrade = True
        server.websocket_upgrade = False
        server.rdp_upgrade = False
        server.ssh_upgrade = False
        self.server = server
        # keep track of all the server side ssl sockets:
        self.ssl_sockets = []
        do_wrap_socket = tls_socket.do_wrap_socket

        def record_wrap_socket(*args, **kwargs):
            ssl_sock = do_wrap_socket(*args, **kwargs)
            self.ssl_sockets.append(ssl_sock)
            return ssl_sock
        ssl_handshake = tls_socket.ssl_handshake

        def handshake(ssl_sock, timeout=HANDSHAKE_TIMEOUT, logit=False) -> None:
            # the server uses the default timeout, clients may specify their own:
            ssl_handshake(ssl_sock, timeout, logit)
        for patcher in (
            patch.object(tls_socket, "do_wrap_socket", record_wrap_socket),
            patch.object(tls_socket, "ssl_handshake", handshake),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.clients = []
        self.conns = []

    def tearDown(self) -> None:
        for sock in self.clients:
            sock.close()
        for conn in self.conns:
            conn.close()
        for ssl_sock in self.ssl_sockets:
            ssl_sock.close()

    def listen(self, socktype: str) -> SocketListener:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        return SocketListener(socktype, sock, sock.getsockname(), {}, lambda: None, sock.close)

    def connect(self, listener: SocketListener) -> socket.socket:
        client = socket.create_connection(listener.address, timeout=10)
        self.clients.append(client)
        return client

    def handle(self, listener: SocketListener) -> None:
        conn = accept_connection(listener, self.server._socket_timeout)
        self.assertIsNotNone(conn)
        self.server.handle_new_connection(listener, conn)

    def check_connection(self, socktype: str, delay=0.0) -> None:
        listener = self.listen(socktype)
        client = self.connect(listener)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        ssl_client = context.wrap_socket(client, do_handshake_on_connect=False)
        self.clients.append(ssl_client)

        def client_connect() -> None:
            sleep(delay)
            ssl_client.do_handshake()
            # clients always speak first:
            sleep(delay)
            ssl_client.sendall(b"hello")
        # the client handshake must run concurrently with the server's:
        client_thread = Thread(target=client_connect, daemon=True)
        client_thread.start()
        self.handle(listener)
        client_thread.join(10)
        self.assertEqual(len(self.protocols), 1, "the connection was not handed over to a protocol")
        proto_socktype, conn = self.protocols[0]
        self.conns.append(conn)
        self.assertEqual(proto_socktype, "ssl")
        self.assertEqual(conn.socktype, "ssl")
        # upgraded connections keep the socktype of the listener, which selects the authentication modules:
        self.assertEqual(conn.socktype_wrapped, socktype)
        # the read and write threads need the ssl calls to be serialized, see #4918:
        self.assertIsInstance(conn, SSLSocketConnection)
        self.assertIs(conn._socket, self.ssl_sockets[0])
        # and data can flow both ways over the encrypted connection:
        self.assertEqual(conn.read(1024), b"hello")
        conn.write(b"world")
        self.assertEqual(ssl_client.recv(1024), b"world")

    def test_ssl_socket(self) -> None:
        self.check_connection("ssl")

    def test_tcp_upgraded_to_ssl(self) -> None:
        self.check_connection("tcp")

    def test_late_tcp_upgraded_to_ssl(self) -> None:
        # the client can take longer than the peek timeout to start the handshake, and then to use the connection:
        with patch("xpra.server.network_util.PEEK_TIMEOUT_MS", 50):
            self.check_connection("tcp", 0.3)

    def test_vnc_over_ssl(self) -> None:
        # ie: a VNC client using a TLS tunnel does not send anything after the handshake
        for ssl_mode in ("auto", "tcp"):
            with self.subTest(ssl_mode=ssl_mode):
                self.server.ssl_mode = ssl_mode
                rfb = SimpleNamespace(_rfb_upgrade=1, handle_rfb_connection=Mock())
                self.server.server.subsystems["rfb"] = rfb
                listener = self.listen("tcp")
                client = self.connect(listener)
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                ssl_client = context.wrap_socket(client, do_handshake_on_connect=False)
                self.clients.append(ssl_client)
                client_thread = Thread(target=ssl_client.do_handshake, daemon=True)
                client_thread.start()
                self.handle(listener)
                client_thread.join(10)
                self.assertEqual(self.protocols, [])
                rfb.handle_rfb_connection.assert_called_once()
                conn = rfb.handle_rfb_connection.call_args.args[0]
                self.conns.append(conn)
                self.assertIsInstance(conn, SSLSocketConnection)
                # this selects the authentication modules:
                self.assertEqual(conn.socktype_wrapped, "tcp")
                conn.write(b"RFB 003.008\n")
                self.assertEqual(ssl_client.recv(1024), b"RFB 003.008\n")

    def check_pinned_client(self, ssl_mode: str) -> None:
        # a client connecting to `tcp://` with `--ssl-upgrade=yes`, which has accepted the server's certificate before,
        # goes straight to TLS (see `parse_display_name` and `connect_to_tcp`):
        from xpra.net.connect import connect_to_tcp
        from xpra.net.tls.common import CERT_FILENAME
        from xpra.net.tls.file import save_ssl_config_file
        hosts_dir = os.path.join(tempfile.mkdtemp(prefix="xpra-ssl-hosts-"), "ssl", "hosts")
        self.addCleanup(shutil.rmtree, os.path.dirname(os.path.dirname(hosts_dir)), True)
        env = patch.dict(os.environ, {"XPRA_SSL_HOSTS_CONFIG_DIRS": hosts_dir})
        env.start()
        self.addCleanup(env.stop)
        self.server.ssl_mode = ssl_mode
        listener = self.listen("tcp")
        port = listener.address[1]
        with open(self.cert, "rb") as f:
            self.assertTrue(save_ssl_config_file("localhost", port, CERT_FILENAME, "certificate", f.read()))
        result = {}

        def connect() -> None:
            try:
                conn = connect_to_tcp({
                    "type": "ssl",
                    "display_name": f"tcp://127.0.0.1:{port}/",
                    "host": "127.0.0.1",
                    "port": port,
                    "timeout": 5,
                    "retry": False,
                    "ssl-options": {"server-hostname": "localhost"},
                    "ssl-upgrade-pin": True,
                })
                self.conns.append(conn)
                # the xpra client talks first, which is what the server's peek waits for:
                conn.write(b"hello")
                result["conn"] = conn
            except Exception as e:
                result["error"] = e
        client_thread = Thread(target=connect, daemon=True)
        client_thread.start()
        self.handle(listener)
        client_thread.join(10)
        self.assertNotIn("error", result)
        self.assertEqual(len(self.protocols), 1, "the connection was not handed over to a protocol")
        proto_socktype, conn = self.protocols[0]
        self.conns.append(conn)
        self.assertEqual(proto_socktype, "ssl")
        self.assertEqual(conn.socktype, "ssl")
        self.assertEqual(conn.socktype_wrapped, "tcp")
        self.assertEqual(conn.read(1024), b"hello")
        conn.write(b"world")
        self.assertEqual(result["conn"].read(1024), b"world")

    def test_pinned_client_tcp_mode(self) -> None:
        self.check_pinned_client("tcp")

    def test_pinned_client_auto_mode(self) -> None:
        self.check_pinned_client("auto")

    def assert_closed(self) -> None:
        self.assertEqual(self.protocols, [], "the connection should not have been handed over to a protocol")
        self.assertEqual(len(self.ssl_sockets), 1, "the connection should have been wrapped with ssl")
        # the server must not leave the connection open:
        self.assertEqual(self.ssl_sockets[0].fileno(), -1, "the server did not close the ssl socket")

    def check_closed_during_handshake(self, socktype: str) -> None:
        listener = self.listen(socktype)
        client = self.connect(listener)
        client.sendall(make_client_hello())
        client.close()
        self.handle(listener)
        self.assert_closed()

    def test_ssl_socket_closed_during_handshake(self) -> None:
        self.check_closed_during_handshake("ssl")

    def test_tcp_upgrade_closed_during_handshake(self) -> None:
        self.check_closed_during_handshake("tcp")

    def check_incomplete_handshake(self, socktype: str) -> None:
        listener = self.listen(socktype)
        client = self.connect(listener)
        # start the handshake but never complete it:
        client.sendall(make_client_hello())
        self.handle(listener)
        self.assert_closed()
        # and the client can see that the server has closed the connection:
        client.settimeout(5)
        while data := client.recv(65536):
            self.assertTrue(data)

    def test_ssl_socket_incomplete_handshake(self) -> None:
        self.check_incomplete_handshake("ssl")

    def test_tcp_upgrade_incomplete_handshake(self) -> None:
        self.check_incomplete_handshake("tcp")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
