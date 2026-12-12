#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import socket
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from xpra.net import socket_util
from xpra.net.socket_util import create_sockets, parse_bind_ip, socket_connect, socket_fast_read
from xpra.scripts.config import InitException


class TestParseBindIp(unittest.TestCase):

    def test_default_port_below_minimum(self):
        bind = ["0.0.0.0:"]
        with self.assertRaises(InitException):
            parse_bind_ip(bind, default_port=80, min_port=1024)
        self.assertIn(("0.0.0.0", 80), parse_bind_ip(bind, default_port=80, min_port=0))
        self.assertIn(("0.0.0.0", 14500), parse_bind_ip(bind, default_port=14500, min_port=1024))
        self.assertIn(("0.0.0.0", 0), parse_bind_ip(bind, default_port=0, min_port=1024))


class TestCreateSockets(unittest.TestCase):

    def test_rejects_default_port_before_socket_setup(self):
        opts = SimpleNamespace(
            bind_tcp=[], bind_ssl=[], bind_ssh=[], bind_ws=[], bind_wss=[],
            bind_rfb=[], bind_quic=["127.0.0.1:"], bind_vsock=[],
            min_port=20001, ssh_upgrade=False,
        )
        with patch.object(socket_util, "setup_quic_socket") as setup_quic_socket:
            with self.assertRaisesRegex(InitException, "default port 20000.*minimum port 20001"):
                create_sockets(opts, self.fail)
        setup_quic_socket.assert_not_called()


class TestSocketConnect(unittest.TestCase):

    def test_invalid_port(self):
        for port in (-1, 0, 65536, 100000):
            with self.assertRaises(InitException):
                socket_connect("localhost", port)


class TestSocketFastRead(unittest.TestCase):

    def test_legacy_socket_timeout_retries(self):
        class LegacySocketTimeout(OSError):
            pass

        class Connection:
            def __init__(self):
                self._socket = self
                self.can_retry = self.retry
                self.read_count = 0

            def retry(self, _error):
                return True

            def settimeout(self, _timeout):
                pass

            def read(self, _size):
                self.read_count += 1
                if self.read_count == 1:
                    raise LegacySocketTimeout()
                return b"x"

        conn = Connection()
        original_can_retry = conn.can_retry
        with patch.object(socket_util.socket, "timeout", LegacySocketTimeout):
            self.assertEqual(socket_fast_read(conn), b"x")
        self.assertEqual(conn.read_count, 2)
        self.assertIs(conn.can_retry, original_can_retry)

    def test_returns_none_when_no_data(self):
        # the peer is connected but silent: this must be distinguishable from
        # a closed connection, or slow clients get dropped (see `handle_new_connection`)
        from xpra.net.bytestreams import SocketConnection
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.connect(("127.0.0.1", port))
        accepted, _ = server.accept()
        conn = SocketConnection(client, client.getsockname(), ("127.0.0.1", port), ("127.0.0.1", port), "tcp")
        try:
            assert socket_fast_read(conn, timeout=0.02) is None
        finally:
            accepted.close()
            client.close()
            server.close()

    def test_returns_empty_when_closed(self):
        from xpra.net.bytestreams import SocketConnection
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.connect(("127.0.0.1", port))
        accepted, _ = server.accept()
        accepted.close()
        server.close()
        conn = SocketConnection(client, client.getsockname(), ("127.0.0.1", port), ("127.0.0.1", port), "tcp")
        try:
            assert socket_fast_read(conn, timeout=1) == b""
        finally:
            client.close()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
