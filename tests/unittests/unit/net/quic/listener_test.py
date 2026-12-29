#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2024 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import asyncio
import socket
import unittest
from unittest.mock import MagicMock, patch

from xpra.net.http.common import DEFAULT_HTTP_HOSTS

try:
    from xpra.net.quic import common
    HAVE_AIOQUIC = bool(common)
except ImportError:
    HAVE_AIOQUIC = False

XPRA_SUBPROTOCOL = (b"sec-websocket-protocol", b"xpra")


def _make_protocol(xpra_server=None):
    """Create an HttpServerProtocol bypassing QuicConnectionProtocol.__init__."""
    from xpra.net.quic.listener import HttpServerProtocol
    protocol = HttpServerProtocol.__new__(HttpServerProtocol)
    if xpra_server is None:
        xpra_server = MagicMock()
        xpra_server.too_many_connections.return_value = False
    protocol._xpra_server = xpra_server
    protocol.socket_options = {}
    protocol.http_origin = "auto"
    protocol.http_hosts = DEFAULT_HTTP_HOSTS
    protocol._handlers = {}
    protocol._http = None
    protocol._quic = MagicMock()
    protocol.client_address = ("127.0.0.1", 9999)
    protocol.handshake_completed = False
    protocol.transport = MagicMock()
    protocol.transport.get_extra_info = lambda k: None
    protocol.transmit = MagicMock()
    return protocol


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class TestHttpServerProtocolInit(unittest.TestCase):

    def test_default_state(self):
        p = _make_protocol()
        assert p._handlers == {}
        assert p._http is None

    def test_xpra_server_stored(self):
        server = MagicMock()
        p = _make_protocol(xpra_server=server)
        assert p._xpra_server is server


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class TestHttpServerProtocolEvents(unittest.TestCase):

    def test_quic_event_protocol_negotiated_h3(self):
        from aioquic.h3.connection import H3_ALPN
        from aioquic.quic.events import ProtocolNegotiated
        # WebTransport needs QUIC datagrams:
        for max_datagram_frame_size, enable_webtransport in ((65536, True), (0, False), (None, False)):
            with self.subTest(max_datagram_frame_size=max_datagram_frame_size):
                p = _make_protocol()
                p._quic.configuration.max_datagram_frame_size = max_datagram_frame_size
                with patch("xpra.net.quic.listener.H3Connection") as h3:
                    p.quic_event_received(ProtocolNegotiated(alpn_protocol=H3_ALPN[0]))
                h3.assert_called_once_with(p._quic, enable_webtransport=enable_webtransport)
                assert p._http is h3.return_value


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class TestNewHttpHandler(unittest.TestCase):

    def _make_protocol_with_http(self):
        p = _make_protocol()
        p._http = MagicMock()
        return p

    def _make_headers_event(self, method, path, protocol=None, extra=()):
        event = MagicMock()
        event.stream_id = 1
        headers = [
            (b":method", method.encode()),
            (b":path", path.encode()),
            (b":authority", b"localhost"),
        ]
        if protocol:
            headers.append((b":protocol", protocol.encode()))
        headers.extend(extra)
        event.headers = headers
        return event

    def test_allowed_authority(self):
        for header in (b":authority", b"host"):
            p = self._make_protocol_with_http()
            p.http_hosts = frozenset({"localhost"})
            event = self._make_headers_event("GET", "/")
            event.headers[-1] = (header, b"LOCALHOST:443")
            handler = p.new_http_handler(event)
            assert handler.authority == b"LOCALHOST:443"
            assert handler.scope["headers"] == [(b"host", b"LOCALHOST:443")]

    def test_rejects_bad_authority_before_routing(self):
        cases = (
            ("GET", None, [(b":authority", b"other.example")], b"421"),
            ("CONNECT", "websocket", [(b":authority", b"other.example"), XPRA_SUBPROTOCOL], b"421"),
            ("CONNECT", "webtransport", [(b":authority", b"other.example")], b"421"),
            ("GET", None, [(b":authority", b"localhost"), (b"host", b"other.example")], b"400"),
            ("GET", None, [(b":authority", b"localhost"), (b":authority", b"localhost")], b"400"),
            ("GET", None, [], b"400"),
        )
        for method, protocol, fields, status in cases:
            with self.subTest(method=method, protocol=protocol, fields=fields):
                p = self._make_protocol_with_http()
                p.http_hosts = frozenset({"localhost"})
                event = self._make_headers_event(method, "/", protocol=protocol)
                event.headers = [item for item in event.headers if item[0] != b":authority"] + fields
                assert p.new_http_handler(event) is None
                p._http.send_headers.assert_called_once_with(stream_id=event.stream_id, headers=[(b":status", status)], end_stream=True)
                p._xpra_server.make_protocol.assert_not_called()

    def test_websocket_handler(self):
        from xpra.net.quic.websocket import ServerWebSocketConnection
        p = self._make_protocol_with_http()
        event = self._make_headers_event("CONNECT", "/", protocol="websocket", extra=[XPRA_SUBPROTOCOL])
        handler = p.new_http_handler(event)
        assert isinstance(handler, ServerWebSocketConnection)
        assert p._xpra_server.make_protocol.called

    def test_websocket_close_ends_only_its_stream(self):
        p = self._make_protocol_with_http()
        p._http.quic_connection = p.quic_connection
        p.quic_connection.is_closing.return_value = False
        event = self._make_headers_event("CONNECT", "/", protocol="websocket", extra=[XPRA_SUBPROTOCOL])
        handler = p.new_http_handler(event)
        handler.accepted = True
        with patch("xpra.net.quic.websocket.get_threaded_loop") as loop:
            handler.close()
            p._http.send_data.assert_not_called()
            loop.return_value.call.call_args.args[0]()
        p._http.send_data.assert_called_once_with(event.stream_id, b"", end_stream=True)
        p.quic_connection.close.assert_not_called()

    def test_websocket_subprotocols(self):
        from xpra.net.quic.websocket import ServerWebSocketConnection
        for value in (b"binary, xpra", b"xpra,binary"):
            p = self._make_protocol_with_http()
            event = self._make_headers_event("CONNECT", "/", protocol="websocket",
                                             extra=[(b"sec-websocket-protocol", value)])
            assert isinstance(p.new_http_handler(event), ServerWebSocketConnection)

    def test_websocket_unsupported_subprotocol(self):
        # refused before a protocol is created for it:
        for extra in ([], [(b"sec-websocket-protocol", b"binary")]):
            p = self._make_protocol_with_http()
            event = self._make_headers_event("CONNECT", "/", protocol="websocket", extra=extra)
            assert p.new_http_handler(event) is None
            p._http.send_headers.assert_called_once_with(
                stream_id=event.stream_id,
                headers=[(b":status", b"400")],
                end_stream=True,
            )
            p._xpra_server.make_protocol.assert_not_called()

    def test_websocket_same_origin(self):
        from xpra.net.quic.websocket import ServerWebSocketConnection
        p = self._make_protocol_with_http()
        event = self._make_headers_event(
            "CONNECT", "/", protocol="websocket",
            extra=[(b"origin", b"https://localhost"), XPRA_SUBPROTOCOL],
        )
        handler = p.new_http_handler(event)
        assert isinstance(handler, ServerWebSocketConnection)
        assert p._xpra_server.make_protocol.called

    def test_websocket_cross_origin(self):
        p = self._make_protocol_with_http()
        event = self._make_headers_event(
            "CONNECT", "/", protocol="websocket",
            extra=[(b"origin", b"https://evil.example"), XPRA_SUBPROTOCOL],
        )
        handler = p.new_http_handler(event)
        assert handler is None
        p._http.send_headers.assert_called_once_with(
            stream_id=event.stream_id,
            headers=[(b":status", b"403")],
            end_stream=True,
        )
        p.transmit.assert_called_once()
        p._xpra_server.make_protocol.assert_not_called()

    def test_webtransport_cross_origin(self):
        p = self._make_protocol_with_http()
        event = self._make_headers_event(
            "CONNECT", "/", protocol="webtransport",
            extra=[(b"origin", b"https://evil.example")],
        )
        assert p.new_http_handler(event) is None
        p._http.send_headers.assert_called_once_with(
            stream_id=event.stream_id,
            headers=[(b":status", b"403")],
            end_stream=True,
        )
        p._xpra_server.make_protocol.assert_not_called()

    def test_webtransport_handler(self):
        from xpra.net.quic.webtransport import ServerWebTransportConnection
        p = self._make_protocol_with_http()
        event = self._make_headers_event("CONNECT", "/wt", protocol="webtransport")
        handler = p.new_http_handler(event)
        assert isinstance(handler, ServerWebTransportConnection)
        assert p._xpra_server.make_protocol.called

    def test_socket_options(self):
        # the options of the listening socket apply to its connections, ie: `auth`
        from xpra.server.auth import AuthenticationManager
        options = {"auth": "reject", "readonly": "yes"}
        for protocol, extra in (("websocket", [XPRA_SUBPROTOCOL]), ("webtransport", [])):
            with self.subTest(protocol=protocol):
                p = self._make_protocol_with_http()
                p.socket_options = options
                conn = p.new_http_handler(self._make_headers_event("CONNECT", "/", protocol=protocol, extra=extra))
                assert conn.options == options
                # each connection has its own copy:
                assert conn.options is not options
                assert p._xpra_server.make_protocol.call_args.args[2] == options
                manager = AuthenticationManager(MagicMock())
                # no `--quic-auth`:
                manager.auth_classes = {"quic": ()}
                authenticators = manager.make_authenticators(conn.socktype_wrapped, {}, conn)
                assert [type(a).__module__ for a in authenticators] == ["xpra.auth.reject"]

    def test_client_address(self):
        # the authentication modules need the address of the client, ie: `ratelimit`
        from xpra.auth.ratelimit import Authenticator
        from xpra.auth.otpscreen import get_peer
        from xpra.server.network_util import get_protocol_info
        from xpra.util.objects import typedict
        self.addCleanup(Authenticator.reset)

        def connect(address: tuple, protocol: str, extra: list):
            p = self._make_protocol_with_http()
            p.client_address = address
            return p.new_http_handler(self._make_headers_event("CONNECT", "/", protocol=protocol, extra=extra))

        def ratelimit(conn) -> Authenticator:
            return Authenticator(connection=conn, **{"max-failures": 2, "delay": 0, "verify-username": "no"})

        for protocol, extra in (("websocket", [XPRA_SUBPROTOCOL]), ("webtransport", [])):
            with self.subTest(protocol=protocol):
                Authenticator.reset()
                for port in (5000, 5001):
                    conn = connect(("10.0.0.2", port), protocol, extra)
                    assert get_peer(conn) == f"10.0.0.2:{port}"
                    # used for logging, ie: "Disconnecting quic client 10.0.0.2:5000:"
                    assert get_protocol_info(MagicMock(_conn=conn)) == f" 10.0.0.2:{port}"
                    limiter = ratelimit(conn)
                    assert limiter.authenticate(typedict())
                    limiter.auth_failed()
                assert not ratelimit(connect(("10.0.0.2", 5002), protocol, extra)).authenticate(typedict())
                # other clients are not affected:
                assert ratelimit(connect(("10.0.0.3", 5000), protocol, extra)).authenticate(typedict())

    def test_too_many_connections(self):
        # websocket and WebTransport streams count towards the connection limit:
        for protocol, extra in (("websocket", [XPRA_SUBPROTOCOL]), ("webtransport", [])):
            with self.subTest(protocol=protocol):
                p = self._make_protocol_with_http()
                p._xpra_server.too_many_connections.return_value = True
                event = self._make_headers_event("CONNECT", "/", protocol=protocol, extra=extra)
                assert p.new_http_handler(event) is None
                p._http.send_headers.assert_called_once_with(
                    stream_id=event.stream_id,
                    headers=[(b":status", b"503")],
                    end_stream=True,
                )
                p._xpra_server.make_protocol.assert_not_called()

    def test_too_many_sessions(self):
        # a single QUIC connection can only have `MAX_SESSIONS` open at the same time:
        from xpra.net.quic.listener import MAX_SESSIONS
        from xpra.net.quic.websocket import ServerWebSocketConnection
        from xpra.net.quic.webtransport import ServerWebTransportConnection
        for protocol, extra in (("websocket", [XPRA_SUBPROTOCOL]), ("webtransport", [])):
            with self.subTest(protocol=protocol):
                p = self._make_protocol_with_http()
                sessions = [MagicMock(spec=ServerWebSocketConnection, closed=False) for _ in range(MAX_SESSIONS)]
                p._handlers = {100 + i: session for i, session in enumerate(sessions)}
                event = self._make_headers_event("CONNECT", "/", protocol=protocol, extra=extra)
                assert p.new_http_handler(event) is None
                p._http.send_headers.assert_called_once_with(
                    stream_id=event.stream_id,
                    headers=[(b":status", b"503")],
                    end_stream=True,
                )
                p._xpra_server.make_protocol.assert_not_called()
                # once a session is closed, there is room for another one:
                sessions[0].closed = True
                handler = p.new_http_handler(event)
                assert isinstance(handler, (ServerWebSocketConnection, ServerWebTransportConnection))
                p._xpra_server.make_protocol.assert_called_once()

    def test_http_get_handler(self):
        from xpra.net.quic.http import HttpRequestHandler
        p = self._make_protocol_with_http()
        event = self._make_headers_event("GET", "/index.html")
        handler = p.new_http_handler(event)
        assert isinstance(handler, HttpRequestHandler)
        assert handler.scope["client"] == ("127.0.0.1", 9999)

    def test_query_string_split(self):
        from xpra.net.quic.http import HttpRequestHandler
        p = self._make_protocol_with_http()
        event = self._make_headers_event("GET", "/page?foo=bar")
        handler = p.new_http_handler(event)
        assert isinstance(handler, HttpRequestHandler)
        assert handler.scope.get("query_string") == b"foo=bar"

    def test_non_colon_headers_forwarded(self):
        from xpra.net.quic.http import HttpRequestHandler
        p = self._make_protocol_with_http()
        event = self._make_headers_event(
            "GET", "/",
            extra=[(b"x-custom-header", b"value123")],
        )
        handler = p.new_http_handler(event)
        assert isinstance(handler, HttpRequestHandler)
        headers = handler.scope.get("headers", [])
        assert any(h[0] == b"x-custom-header" for h in headers)

    def test_invalid_utf8(self):
        from aioquic.h3.events import HeadersReceived
        valid = {
            b":method": b"CONNECT",
            b":protocol": b"websocket",
            b":path": b"/",
            b"sec-websocket-protocol": b"xpra",
        }
        for name in valid:
            with self.subTest(header=name):
                p = self._make_protocol_with_http()
                headers = [(b":authority", b"localhost")]
                headers += [(k, v + b"\xff" if k == name else v) for k, v in valid.items()]
                p.http_event_received(HeadersReceived(headers=headers, stream_id=1, stream_ended=False))
                p._http.send_headers.assert_called_once_with(
                    stream_id=1,
                    headers=[(b":status", b"400")],
                    end_stream=True,
                )
                p._xpra_server.make_protocol.assert_not_called()
                assert p._handlers == {}


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class TestClientAddress(unittest.TestCase):
    """
    Uses a real aioquic client which can send from any address,
    but only receives what the server sends to `CLIENT`.
    """
    SERVER = ("10.0.0.1", 10000)
    CLIENT = ("10.0.0.2", 5000)
    SPOOFED = ("10.0.0.3", 6000)

    def connect(self, **kwargs):
        return asyncio.run(self.do_connect(**kwargs))

    async def do_connect(self, first: tuple = CLIENT, last: tuple = CLIENT, request: tuple = CLIENT):
        # the address used for the first datagram, for the end of the handshake and for the request
        from aioquic.h3.connection import H3_ALPN, H3Connection
        from aioquic.quic.configuration import QuicConfiguration
        from aioquic.quic.connection import QuicConnection
        from aioquic.quic.events import HandshakeCompleted
        from xpra.net.quic.listener import HttpServerProtocol
        from unit.net.quic.datagram_test import make_certificate
        now = [1000.0]
        asyncio.get_running_loop().time = lambda: now[0]
        client = QuicConnection(configuration=QuicConfiguration(alpn_protocols=H3_ALPN, is_client=True, verify_mode=0))
        config = QuicConfiguration(alpn_protocols=H3_ALPN, is_client=False)
        config.certificate, config.private_key = make_certificate()
        xpra_server = MagicMock(http_origin="auto", http_hosts=DEFAULT_HTTP_HOSTS)
        xpra_server.too_many_connections.return_value = False
        server = HttpServerProtocol(QuicConnection(
            configuration=config,
            original_destination_connection_id=client.original_destination_connection_id,
        ), xpra_server=xpra_server, socket_options={})
        sent = []
        transport = MagicMock()
        transport.sendto = lambda data, addr: sent.append((data, addr))
        transport.get_extra_info = lambda k: None
        server.connection_made(transport)
        addresses = [first]
        completed = False

        def exchange(address: tuple) -> None:
            nonlocal completed
            for data, _ in client.datagrams_to_send(now=now[0]):
                server.datagram_received(data, addresses.pop() if addresses else address)
            for data, address in sent:
                if address == self.CLIENT:
                    client.receive_datagram(data, self.SERVER, now=now[0])
            sent.clear()
            while event := client.next_event():
                completed |= isinstance(event, HandshakeCompleted)
            # so that lost packets are sent again:
            now[0] += 1
            for quic in (client, server._quic):
                timer = quic.get_timer()
                if timer is not None and timer <= now[0]:
                    quic.handle_timer(now=now[0])
            server.transmit()

        client.connect(self.SERVER, now=now[0])
        while not completed and now[0] < 1010:
            exchange(self.CLIENT)
        if not completed:
            return None
        exchange(last)
        H3Connection(client).send_headers(client.get_next_available_stream_id(), [
            (b":method", b"CONNECT"), (b":protocol", b"websocket"), (b":scheme", b"https"),
            (b":authority", b"localhost"), (b":path", b"/"), XPRA_SUBPROTOCOL,
        ])
        exchange(request)
        for _ in range(5):
            exchange(self.CLIENT)
        xpra_server.make_protocol.assert_called_once()
        return xpra_server.make_protocol.call_args.args[1]

    def test_same_address(self):
        assert self.connect().remote == self.CLIENT

    def test_moved_after_handshake(self):
        # the connection still works, but we keep the address that we know is valid
        assert self.connect(request=self.SPOOFED).remote == self.CLIENT

    def test_spoofed_end_of_handshake(self):
        assert self.connect(last=self.SPOOFED, request=self.SPOOFED).remote == self.CLIENT

    def test_spoofed_first_datagram(self):
        assert self.connect(first=self.SPOOFED) is None


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class TestStreamHandlers(unittest.TestCase):
    """ handlers are only kept while their stream is open """

    def setUp(self):
        self.p = _make_protocol()
        self.p._http = MagicMock()

    @staticmethod
    def headers(method="GET", protocol=b"", extra=()):
        headers = [(b":method", method.encode()), (b":path", b"/"), (b":authority", b"localhost")]
        if protocol:
            headers.append((b":protocol", protocol))
        return headers + list(extra)

    def send(self, event):
        self.p.http_event_received(event)

    def test_request(self):
        from aioquic.h3.events import HeadersReceived
        from xpra.net.quic.http import HttpRequestHandler
        with patch.object(HttpRequestHandler, "http_event_received") as handle:
            for stream_id in range(0, 400, 4):
                self.send(HeadersReceived(headers=self.headers(), stream_id=stream_id, stream_ended=True))
        assert handle.call_count == 100
        assert self.p._handlers == {}

    def test_refused(self):
        from aioquic.h3.events import HeadersReceived
        self.send(HeadersReceived(headers=self.headers("CONNECT", b"websocket"), stream_id=0, stream_ended=False))
        self.p._http.send_headers.assert_called_once()
        assert self.p._handlers == {}

    def test_session_ended(self):
        from aioquic.h3.events import HeadersReceived, DataReceived, ResetReceived
        from xpra.net.quic.websocket import ServerWebSocketConnection
        for end in (DataReceived(data=b"last", stream_id=0, stream_ended=True),
                    ResetReceived(error_code=0, stream_id=0)):
            with self.subTest(end=type(end).__name__):
                self.setUp()
                event = HeadersReceived(headers=self.headers("CONNECT", b"websocket", [XPRA_SUBPROTOCOL]),
                                        stream_id=0, stream_ended=False)
                with patch.object(ServerWebSocketConnection, "close") as close:
                    self.send(event)
                    handler = self.p._handlers[0]
                    assert isinstance(handler, ServerWebSocketConnection)
                    self.send(end)
                assert self.p._handlers == {}
                if isinstance(end, DataReceived):
                    # the last data is still delivered:
                    close.assert_not_called()
                    assert handler.read_queue.get_nowait() == b"last"
                    assert handler.read_queue.get_nowait() == b""
                else:
                    close.assert_called_once()

    def test_unknown_webtransport_session(self):
        from aioquic.h3.events import WebTransportStreamDataReceived
        self.send(WebTransportStreamDataReceived(data=b"x", stream_id=3, stream_ended=False, session_id=8))
        assert self.p._handlers == {}


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class TestDoListen(unittest.TestCase):

    def test_bad_cert_returns_none(self):
        from xpra.net.quic.listener import do_listen
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        try:
            result = asyncio.run(do_listen(sock, MagicMock(), "/nonexistent/cert.pem", None, False, {}))
            assert result is None
        finally:
            sock.close()

    def test_bad_key_returns_none(self):
        from xpra.net.quic.listener import do_listen
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        try:
            result = asyncio.run(do_listen(sock, MagicMock(), "/no/cert.pem", "/no/key.pem", False, {}))
            assert result is None
        finally:
            sock.close()


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class TestListenQuic(unittest.TestCase):

    def test_missing_cert_raises_init_exit(self):
        from xpra.net.quic.listener import listen_quic
        from xpra.config import InitExit
        server = MagicMock()
        server.get_ssl_socket_options = lambda opts: {}
        # find_ssl_cert is imported lazily inside listen_quic; patch it at its source
        with patch("xpra.net.tls.file.find_ssl_cert", return_value=""):
            with self.assertRaises(InitExit):
                listen_quic(MagicMock(), server, {})

    def test_missing_key_raises_init_exit(self):
        from xpra.net.quic.listener import listen_quic
        from xpra.config import InitExit
        server = MagicMock()
        # cert is set via socket options, key comes from find_ssl_cert which returns ""
        server.get_ssl_socket_options = lambda opts: {"cert": "/some/cert.pem"}
        with patch("xpra.net.tls.file.find_ssl_cert", return_value=""):
            with self.assertRaises(InitExit):
                listen_quic(MagicMock(), server, {})

    def test_client_verify_mode(self):
        # client certificates cannot be verified, so we must not listen if they are required:
        from xpra.net.quic import listener
        from xpra.config import InitExit
        from xpra.server.network_util import get_ssl_socket_options
        for global_mode, socket_mode, allowed in (
            ("none", "", True),
            ("optional", "", True),
            ("required", "", False),
            ("REQUIRED", "", False),
            ("none", "required", False),
            ("required", "none", True),
        ):
            with self.subTest(global_mode=global_mode, socket_mode=socket_mode):
                attrs = {"cert": "/some/cert.pem", "key": "/some/key.pem", "client-verify-mode": global_mode}
                server = MagicMock()
                server.get_ssl_socket_options = lambda opts: get_ssl_socket_options(attrs, opts)
                options = {"ssl-client-verify-mode": socket_mode} if socket_mode else {}
                with patch.object(listener, "get_threaded_loop") as loop:
                    # don't leave an un-awaited coroutine behind:
                    loop.return_value.call.side_effect = lambda coro: coro.close()
                    if allowed:
                        listener.listen_quic(MagicMock(), server, options)
                        loop.return_value.call.assert_called_once()
                    else:
                        with self.assertRaises(InitExit) as cm:
                            listener.listen_quic(MagicMock(), server, options)
                        self.assertIn("ssl-client-verify-mode", str(cm.exception))
                        loop.return_value.call.assert_not_called()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
