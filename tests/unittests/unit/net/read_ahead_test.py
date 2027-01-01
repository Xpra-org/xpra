# This file is part of Xpra.
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.server.subsystem import client_session


class StreamTests(unittest.TestCase):
    @staticmethod
    def protocol(data, limit=8192, ahead=64):
        # Use the actual receive, short read and handover implementations.
        def receive(view):
            n = min(len(data), len(view), limit)
            view[:n] = data[:n]
            del data[:n]
            return n

        p = SocketProtocol.__new__(SocketProtocol)
        p._closed = False
        p._pre_read = []
        p.read_ahead = ahead
        p._conn = SimpleNamespace(recv_into=receive, set_active=Mock())
        p.input_raw_packetcount = 0
        p.terminate_queue_threads = Mock()
        return p

    def test_split_frames_and_retained_views(self):
        original = bytes(range(251)) * 5
        for limit in (1, 3, 8, 17, 63, 64, 1024):
            with self.subTest(limit=limit):
                p = self.protocol(bytearray(original), limit)
                parts = [p.read_exact(size) for size in (8, 30, 0, 8, 600, 8, 1, 8, 36, 64, 492)]
                self.assertEqual(b"".join(parts), original)
                self.assertIsNone(p.read_exact(8))

    def test_burst_and_partial_eof(self):
        p = self.protocol(bytearray(range(50)))
        self.assertEqual(bytes(p.read_exact(8)), bytes(range(8)))
        self.assertEqual(bytes(p.read_exact(39)), bytes(range(8, 47)))
        self.assertEqual(p.input_raw_packetcount, 1)
        self.assertIsNone(p.read_exact(8))

    def test_disabled(self):
        p = self.protocol(bytearray(range(20)), ahead=0)
        p.read_exact(8)
        p.read_exact(8)
        self.assertEqual(p.input_raw_packetcount, 2)
        self.assertFalse(p._pre_read)

    def test_pre_read_and_handover(self):
        p = self.protocol(bytearray(b"0123456789"))
        p._pre_read = [b"abc", b"defghi"]
        self.assertEqual(bytes(p.read_exact(6)), b"abcdef")
        self.assertEqual(bytes(p.read_exact(5)), b"ghi01")
        self.assertEqual(bytes(p.read_exact(2)), b"23")
        pending = []
        p.steal_connection(pending.append)
        self.assertEqual(b"".join(pending), b"456789")

    def test_session_gate(self):
        server = Mock()
        for kind, setting, expected in (
            ("socket", None, 8192),
            ("tcp", None, 8192),
            ("ssl", None, 0),
            ("ws", None, 0),
            ("socket", "0", 0),
            ("tcp", "0", 0),
            ("socket", "1", 8192),
        ):
            with self.subTest(kind=kind, setting=setting), patch.dict(os.environ):
                os.environ.pop("XPRA_SESSION_READ_AHEAD", None)
                if setting is not None:
                    os.environ["XPRA_SESSION_READ_AHEAD"] = setting
                p = self.protocol(bytearray(), ahead=0)
                p.socket_type = kind
                p.read_buffer_size = 65536
                ss = SimpleNamespace(protocol=p, startup_complete=Mock(), uuid="test")
                client_session.ClientSessionServer.client_startup_complete(server, ss)
                ss.startup_complete.assert_called_once()
                self.assertEqual(p.read_ahead, expected)

    def test_transport_subclass(self):
        class FramedProtocol(SocketProtocol):
            pass

        p = FramedProtocol.__new__(FramedProtocol)
        p.socket_type = "tcp"
        p.read_buffer_size = 65536
        p.read_ahead = 0
        ss = SimpleNamespace(protocol=p, startup_complete=Mock(), uuid="test")
        with patch.dict(os.environ, XPRA_SESSION_READ_AHEAD="1"):
            client_session.ClientSessionServer.client_startup_complete(Mock(), ss)
        self.assertEqual(p.read_ahead, 0)


if __name__ == "__main__":
    unittest.main()
