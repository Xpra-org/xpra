#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch

from xpra.server.server_core import ServerCore


class CoreConnectionTest(unittest.TestCase):

    def test_quic_admission_uses_connection_limit(self):
        server = ServerCore.__new__(ServerCore)
        server._potential_protocols = [object(), object()]
        server._untracked_quic_sessions = set()
        server._max_connections = 2
        self.assertTrue(server.too_many_connections("quic"))
        self.assertTrue(server.too_many_connections("webtransport"))
        self.assertFalse(server.too_many_connections("socket"))
        server._potential_protocols.pop()
        self.assertFalse(server.too_many_connections("quic"))
        handler = object()
        server.register_untracked_quic_session(handler)
        self.assertTrue(server.too_many_connections("quic"))
        server.unregister_untracked_quic_session(handler)
        self.assertFalse(server.too_many_connections("quic"))

    def test_http_handover_releases_admission_slot(self):
        server = ServerCore.__new__(ServerCore)
        server._rfb_upgrade = 0
        server._html = False
        server._ssl_attributes = {}
        server.cancel_verify_connection_accepted = Mock()
        server.cancel_upgrade_to_rfb_timer = Mock()
        server.force_close_connection = Mock()
        conn = object()
        proto = Mock(input_packetcount=0)
        proto.steal_connection.return_value = conn
        server._potential_protocols = [proto]
        with patch("xpra.server.server_core.guess_packet_type", return_value="http"):
            server.invalid_header(proto, b"GET / HTTP/1.1\r\n")
        self.assertEqual(server._potential_protocols, [])
        server.force_close_connection.assert_called_once_with(conn)


if __name__ == "__main__":
    unittest.main()
