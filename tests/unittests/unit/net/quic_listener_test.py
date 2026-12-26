#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from aioquic.asyncio import QuicConnectionProtocol
from aioquic.h3.events import DataReceived, HeadersReceived

from xpra.net.quic.listener import HttpServerProtocol, MAX_SESSIONS
from xpra.net.quic.webtransport import WebTransportHandler
from xpra.net.quic.listener import listen_quic
from xpra.scripts.config import InitExit
from xpra.exit_codes import ExitCode


class QuicListenerTest(unittest.TestCase):

    def test_required_client_certificates_are_rejected(self):
        server = MagicMock()
        server.get_ssl_socket_options.return_value = {"client_verify_mode": "required"}
        with self.assertRaises(InitExit) as failure:
            listen_quic(object(), server, {})
        self.assertEqual(failure.exception.status, ExitCode.SSL_FAILURE)

    def make_protocol(self):
        protocol = HttpServerProtocol.__new__(HttpServerProtocol)
        protocol._xpra_server = MagicMock()
        protocol.socket_options = {}
        protocol._xpra_server.too_many_connections.return_value = False
        protocol._handlers = {}
        protocol._http = MagicMock()
        protocol._http._quic._network_paths = [SimpleNamespace(addr=("127.0.0.1", 1234))]
        protocol._transport = MagicMock()
        protocol._transport.get_extra_info.return_value = None
        protocol.transmit = MagicMock()
        return protocol

    def connect_event(self, protocol_name):
        return HeadersReceived(headers=[
            (b":method", b"CONNECT"),
            (b":path", b"/"),
            (b":protocol", protocol_name.encode()),
            (b":authority", b"localhost"),
        ], stream_id=1, stream_ended=False)

    def test_global_connection_limit_refuses_quic_streams(self):
        for protocol_name, socket_type in (("websocket", "quic"),
                                           ("webtransport", "webtransport")):
            with self.subTest(protocol=protocol_name):
                protocol = self.make_protocol()
                protocol._xpra_server.too_many_connections.return_value = True
                event = self.connect_event(protocol_name)
                protocol.http_event_received(event)
                protocol._xpra_server.too_many_connections.assert_called_once_with(socket_type)
                protocol._http.send_headers.assert_called_once_with(
                    stream_id=event.stream_id, headers=[(b":status", b"503")], end_stream=True)
                protocol.transmit.assert_called_once_with()
                protocol._xpra_server.make_protocol.assert_not_called()
                self.assertEqual(protocol._handlers, {})

    def test_session_limit_and_stream_cleanup(self):
        protocol = self.make_protocol()
        handlers = [MagicMock(spec=WebTransportHandler) for _ in range(MAX_SESSIONS)]
        for handler in handlers:
            handler.closed = False
        protocol._handlers = {100 + i: handler for i, handler in enumerate(handlers)}
        self.assertTrue(protocol.too_many_sessions())
        for protocol_name in ("websocket", "webtransport"):
            with self.subTest(protocol=protocol_name):
                protocol.new_http_handler(self.connect_event(protocol_name))
                protocol._http.send_headers.assert_called_with(
                    stream_id=1, headers=[(b":status", b"503")], end_stream=True)
                protocol._xpra_server.make_protocol.assert_not_called()
                protocol._http.send_headers.reset_mock()
        protocol.http_event_received(DataReceived(data=b"", stream_id=100, stream_ended=True))
        handlers[0].close.assert_called_once_with()
        protocol._xpra_server.unregister_untracked_quic_session.assert_called_once_with(handlers[0])
        self.assertNotIn(100, protocol._handlers)
        self.assertFalse(protocol.too_many_sessions())

    def test_below_limit_creates_websocket(self):
        protocol = self.make_protocol()
        handler = protocol.new_http_handler(self.connect_event("websocket"))
        self.assertIsNotNone(handler)
        protocol._xpra_server.make_protocol.assert_called_once()

    def test_listener_options_follow_each_stream(self):
        protocol = self.make_protocol()
        protocol.socket_options = {"auth": "file:filename=users.txt"}
        websocket = protocol.new_http_handler(self.connect_event("websocket"))
        self.assertEqual(websocket.options, protocol.socket_options)
        self.assertIsNot(websocket.options, protocol.socket_options)
        self.assertIs(protocol._xpra_server.make_protocol.call_args.args[2], websocket.options)
        websocket.options["auth"] = "none"
        self.assertEqual(protocol.socket_options["auth"], "file:filename=users.txt")

        webtransport = protocol.new_http_handler(self.connect_event("webtransport"))
        self.assertEqual(webtransport.options, protocol.socket_options)
        self.assertIsNot(webtransport.options, protocol.socket_options)

    def test_webtransport_is_registered_and_released_on_disconnect(self):
        from unittest.mock import patch
        protocol = self.make_protocol()
        handler = protocol.new_http_handler(self.connect_event("webtransport"))
        protocol._xpra_server.register_untracked_quic_session.assert_called_once_with(handler)
        protocol._handlers[1] = handler
        with patch.object(QuicConnectionProtocol, "connection_lost"):
            protocol.connection_lost(None)
        protocol._xpra_server.unregister_untracked_quic_session.assert_called_once_with(handler)
        self.assertEqual(protocol._handlers, {})


if __name__ == "__main__":
    unittest.main()
