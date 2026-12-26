#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import socket
import unittest
from collections import deque
from queue import Queue
from time import monotonic, sleep
from threading import Event, current_thread, main_thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.common import noop
from xpra.config import InitExit
from xpra.exit_codes import ExitCode
from xpra.net import compression, packet_encoding
from xpra.net.bytestreams import SocketConnection
from xpra.net.common import Packet
from xpra.net.constants import ConnectionMessage
from xpra.net.crypto import EncryptionOptions
from xpra.net.packet_type import CONNECTION_CLOSE, GIBBERISH, HELLO, INVALID, SSL_UPGRADE
from xpra.net.protocol.socket_handler import SocketProtocol, INITIAL_DECOMPRESSED_SIZE
from xpra.server.auth import AuthenticationManager
from xpra.server.network_util import init_connection_state
from xpra.server.subsystem.network import NetworkServer
from unit.test_util import silence_error


class FakeNetworkServer:

    def __init__(self):
        self.logged = []
        self.disconnect_protocol = Mock()

    def _disconnect_proto_info(self, _proto) -> str:
        return ""

    def _log_disconnect(self, _proto, fmt, *args) -> None:
        self.logged.append(fmt % args)


class NetworkServerTest(unittest.TestCase):

    def test_http_handoff_releases_old_protocol_slot(self):
        packet_encoding.init_encoders("none")
        compression.init_compressors("none")
        server = SimpleNamespace(subsystems={}, cleanup_protocol=Mock())
        net = NetworkServer(server)
        net._max_connections = 1
        conn = Mock(spec=SocketConnection, secure_channel=None)
        conn.socktype = conn.socktype_wrapped = "tcp"
        conn.remote = ("127.0.0.1", 12345)
        conn.info = conn.options = {}
        proto = SocketProtocol(conn, Mock())
        init_connection_state(proto)
        net._potential_protocols.append(proto)
        self.assertTrue(net.too_many_connections("tcp"))

        with patch("xpra.server.subsystem.network.GLib.idle_add") as idle_add:
            net.invalid_header(proto, b"GET / HT")
        self.assertTrue(proto.is_closed())
        self.assertNotIn(proto, net._potential_protocols)
        # still counted until the http handler takes over:
        self.assertTrue(net.too_many_connections("tcp"))
        callback, *args = idle_add.call_args.args
        with patch("xpra.server.subsystem.network.start_thread", side_effect=RuntimeError("no threads")):
            self.assertRaises(RuntimeError, callback, *args)
        conn.close.assert_called_once()
        self.assertFalse(net.too_many_connections("tcp"))

    def late_http(self, request: bytes, more: bytes = b""):
        """ sends the request to a protocol which is already running, returns what the http handler is given """
        packet_encoding.init_encoders("none")
        compression.init_compressors("none")
        net = NetworkServer(SimpleNamespace(subsystems={}, cleanup_protocol=Mock()))
        client, sock = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(sock.close)
        conn = SocketConnection(sock, "local", ("127.0.0.1", 12345), "target", "tcp")
        proto = SocketProtocol(conn, Mock())
        init_connection_state(proto)
        proto.invalid_header = net.invalid_header
        net._potential_protocols.append(proto)
        client.sendall(request)
        calls = []
        threads = []

        def start_http(*args) -> None:
            threads.append(current_thread())
            calls.append(args)
        with patch.object(NetworkServer, "can_upgrade", return_value=True), \
                patch.object(NetworkServer, "start_http_socket", side_effect=start_http), \
                patch("xpra.server.subsystem.network.has_websocket_handler", return_value=True), \
                patch("xpra.server.network_util.GLib.timeout_add") as timeout_add, \
                patch("xpra.server.subsystem.network.GLib.idle_add") as idle_add:
            proto.do_read_parse_thread_loop()
            # the parse thread has a seccomp filter, new threads must be started from the main thread:
            idle_add.assert_called_once()
            self.assertEqual(calls, [])
            callback, *args = idle_add.call_args.args
            self.assertFalse(callback(*args))
            if more:
                client.sendall(more)
            deadline = monotonic() + 5
            while net._connecting and monotonic() < deadline:
                sleep(0.01)
        self.assertEqual(net._connecting, 0)
        self.assertEqual(len(net._potential_protocols), 0)
        self.assertNotIn(current_thread(), threads)
        return conn, client, calls, timeout_add

    def test_late_http(self):
        request = b"GET /index.html HTTP/1.1\r\nHost: localhost\r\n\r\n"
        for size in (len(request), 8):
            with self.subTest(size=size):
                conn, _, calls, timeout_add = self.late_http(request[:size], request[size:])
                self.assertEqual(calls, [("tcp", conn, conn.options, False, request)])
                timeout_add.assert_not_called()
                # the http handler must see the whole request:
                self.assertEqual(conn._socket.makefile("rb").readline(), request.split(b"\n")[0] + b"\n")
                self.assertEqual(conn.socktype_wrapped, "tcp")

    def test_late_http_incomplete(self):
        for request, more in ((b"GET /ind", b""), (b"GET /ind", b"ex.html\r\n")):
            with self.subTest(request=request, more=more):
                _, client, calls, timeout_add = self.late_http(request, more)
                self.assertEqual(calls, [])
                self.assertIn(b"400", client.recv(1024).splitlines()[0])
                timeout_add.assert_called_once()

    def make_encryption_server(self, **options):
        auth = AuthenticationManager()
        auth.auth_classes["tcp"] = ()
        net = NetworkServer(SimpleNamespace(subsystems={"auth": auth}, process_packet=Mock()))
        conn = Mock(spec=SocketConnection, secure_channel="previous")
        conn.socktype = conn.socktype_wrapped = "tcp"
        conn.remote = ("127.0.0.1", 12345)
        conn.options = options
        return net, conn

    def test_encryption(self):
        encryption = EncryptionOptions(b"0" * 32, 0)
        with patch.object(SocketProtocol, "start") as start, \
                patch.object(NetworkServer, "schedule_verify_connection_accepted"):
            net, conn = self.make_encryption_server()
            proto = net.make_protocol("tcp", conn, conn.options)
            self.assertIsNone(proto.secure_channel)
            start.assert_called_once()
            # some callers do not give us the listener's options:
            for socket_options in (None, {}):
                net, conn = self.make_encryption_server(encryption=encryption)
                proto = net.make_protocol("tcp", conn, conn.options if socket_options is None else socket_options)
                self.assertIsNotNone(proto.secure_channel)
                self.assertIs(proto.secure_channel, conn.secure_channel)
                self.assertFalse(proto.secure_channel.initiator)
            start.reset_mock()
            # protocols which don't use the channel:
            for proto in (SimpleNamespace(), SimpleNamespace(secure_channel=None)):
                net, conn = self.make_encryption_server(encryption=encryption)
                with self.assertRaisesRegex(ValueError, "cannot be used with encryption"):
                    net.do_make_protocol("rfb", conn, {}, Mock(return_value=proto))
                self.assertEqual(list(net._potential_protocols), [])
            # no key and no password:
            net, conn = self.make_encryption_server(encryption=EncryptionOptions(b"", 0), auth="allow")
            with self.assertRaisesRegex(ValueError, "no password"):
                net.make_protocol("tcp", conn, conn.options)
            start.assert_not_called()

    def test_encryption_upgrades(self):
        net, _ = self.make_encryption_server()
        encryption = EncryptionOptions(b"0" * 32, 0)
        for upgrade in ("ssh", "rfb", "rdp"):
            self.assertFalse(net.can_upgrade("tcp", upgrade, {"encryption": encryption, upgrade: "yes"}))

    def test_encryption_password_required(self):
        net, _ = self.make_encryption_server()
        no_key = EncryptionOptions(b"", 0)
        for options, valid in (
            ({}, True),
            ({"encryption": EncryptionOptions(b"0" * 32, 0)}, True),
            ({"encryption": no_key, "auth": "password(value=foo)"}, True),
            ({"encryption": no_key}, False),
            ({"encryption": no_key, "auth": "allow"}, False),
        ):
            with self.subTest(options=options):
                net.sockets = [SimpleNamespace(socktype="tcp", options=options)]
                if valid:
                    net.verify_encryption_passwords()
                    continue
                with self.assertRaisesRegex(InitExit, "requires a key or a password") as cm:
                    net.verify_encryption_passwords()
                self.assertEqual(cm.exception.status, ExitCode.ENCRYPTION)

    def test_connection_close_is_cleaned(self):
        # this packet can be sent before authentication:
        server = FakeNetworkServer()
        proto = object()
        packet = Packet("connection-close", "done\x1b[2J‮", "line1\nline2", "x" * 10000)
        NetworkServer._process_connection_close(server, proto, packet)
        self.assertEqual(len(server.logged), 1)
        msg = server.logged[0]
        self.assertTrue(msg.startswith("client has requested disconnection: done[2J (line1 line2, xxx"))
        self.assertTrue(msg.isprintable())
        self.assertLess(len(msg), 1024)
        server.disconnect_protocol.assert_called_once_with(proto, ConnectionMessage.CLIENT_REQUEST)

    def test_connection_close_without_reason(self):
        server = FakeNetworkServer()
        NetworkServer._process_connection_close(server, None, Packet("connection-close"))
        self.assertEqual(server.logged, ["client has requested disconnection: "])

    def test_disconnect_keeps_pending_slot_until_transport_closes(self):
        from xpra.server.core import ServerCore
        from xpra.server.subsystem import network

        packet_encoding.init_encoders("none")
        compression.init_compressors("none")
        server = ServerCore()
        server.init_packet_handlers()
        net = server.network
        net._max_connections = 1
        conn = Mock(error=0, secure_channel=None, socktype="tcp")
        conn.get_info.return_value = {"endpoint": "test"}
        proto = SocketProtocol(conn, server.process_packet)
        init_connection_state(proto)
        net._potential_protocols.append(proto)
        callbacks = deque()
        handle_hello = Mock()
        server._default_packet_handlers[HELLO] = handle_hello

        with patch.object(proto, "raw_write") as write, patch.object(proto, "timeout_add") as timeout_add, \
                patch.object(proto, "idle_add", side_effect=lambda cb, *args: callbacks.append((cb, args))), \
                patch.object(server, "cleanup_protocol", wraps=server.cleanup_protocol) as cleanup, \
                patch.object(server, "hello_oked") as hello_oked, silence_error(network, "netlog"):
            server.process_packet(proto, Packet(CONNECTION_CLOSE, "done"))
            cleanup.assert_called_once_with(proto)
            self.assertIn(proto, net._potential_protocols)
            self.assertTrue(net.too_many_connections("tcp"))
            conn.close.assert_not_called()
            server.process_packet(proto, Packet(HELLO, {}))
            server.call_hello_oked(proto, {})
            handle_hello.assert_not_called()
            hello_oked.assert_not_called()

            write.call_args.kwargs["on_written"]()
            _, finish = timeout_add.call_args.args
            finish()
            conn.close.assert_called_once_with()
            while callbacks:
                cb, args = callbacks.popleft()
                cb(*args)
            self.assertEqual(cleanup.call_count, 2)
            self.assertNotIn(proto, net.get_all_protocols())
            self.assertFalse(net.too_many_connections("tcp"))

    def test_force_cleanup_closes_draining_pending_protocol(self):
        server = SimpleNamespace(subsystems={}, cleanup_protocol=Mock())
        net = NetworkServer(server)
        proto = Mock(_conn=None, socket_type="tcp")
        init_connection_state(proto)
        proto.is_closed.return_value = False
        net._potential_protocols.append(proto)
        net.disconnect_protocol(proto, ConnectionMessage.CLIENT_REQUEST)
        proto.close.assert_not_called()
        net.cleanup_all_protocols(ConnectionMessage.SERVER_SHUTDOWN, force=True)
        proto.close.assert_called_once_with()

    def test_parser_error_uses_fixed_disconnect_reason(self):
        server = SimpleNamespace(_default_packet_handlers={}, subsystems={}, cleanup_protocol=Mock())
        network = NetworkServer(server)
        network.init_packet_handlers()
        for packet_type in (GIBBERISH, INVALID):
            with self.subTest(packet_type=packet_type):
                proto = Mock(_conn=None, socket_type="tcp")
                init_connection_state(proto)
                proto.is_closed.return_value = False
                message = "parser detail\n\x1b[2J\u202e" + "x" * 10000
                data = b"packet preview\n" + b"x" * 10000
                packet = Packet(packet_type, message, memoryview(data))
                with patch("xpra.server.subsystem.network.netlog") as logger:
                    server._default_packet_handlers[packet_type](proto, packet)
                proto.send_disconnect.assert_called_once_with((ConnectionMessage.PROTOCOL_ERROR,))
                server.cleanup_protocol.assert_called_with(proto)
                logs = [call.args[0] % call.args[1:] for call in logger.call_args_list]
                self.assertTrue(any("parser detail" in line for line in logs))
                self.assertTrue(any("packet preview" in line for line in logs))
                self.assertTrue(all(line.isprintable() and len(line) < 512 for line in logs))

    def test_ssl_upgrade_requires_queued_offer(self):
        from xpra.server.subsystem import network

        net = NetworkServer(SimpleNamespace(_closing=False))
        proto = Mock(_conn=SimpleNamespace(socktype="tcp"))
        init_connection_state(proto)
        proto.is_closed.return_value = False
        proto.send_now.return_value = False
        net._potential_protocols.append(proto)
        with patch.object(network.GLib, "idle_add") as idle_add:
            net.send_ssl_upgrade_offer(proto, b"certificate")
            self.assertFalse(proto.ssl_upgrade_pending)
            net._process_ssl_upgrade(proto, Packet(SSL_UPGRADE, {}))
        proto.send_now.assert_called_once()
        proto.steal_connection.assert_not_called()
        idle_add.assert_not_called()

    def test_ssl_upgrade_handoff_uses_worker(self):
        from xpra.server.subsystem import network

        cases = ((False, True, False), (True, True, False), (False, False, False), (False, True, True))
        for shutdown, io_exited, handshake_timeout in cases:
            with self.subTest(shutdown=shutdown, io_exited=io_exited, handshake_timeout=handshake_timeout):
                server = SimpleNamespace(_closing=False, subsystems={}, cleanup_protocol=Mock())
                net = NetworkServer(server)
                options = {"auth": "mock"}
                conn = SimpleNamespace(socktype="tcp", local=None, remote=None, endpoint="test",
                                       options=options, _socket=object(), close=Mock())
                ssl_sock = Mock()
                ssl_conn = SimpleNamespace(options=options, endpoint=conn.endpoint, close=Mock())
                proto = Mock(_conn=conn)
                init_connection_state(proto)
                proto.is_closed.return_value = False
                proto.send_now.return_value = True
                proto.steal_connection.return_value = conn
                net._potential_protocols.append(proto)
                net._max_connections = 1
                callbacks = Queue()
                waiting = Event()
                release = Event()
                wait_threads = []
                wrap_threads = []
                handshake_threads = []

                def wait_for_io(_timeout):
                    wait_threads.append(current_thread())
                    waiting.set()
                    return release.wait(5) and io_exited

                def wrap(*_args):
                    wrap_threads.append(current_thread())
                    return ssl_sock

                def handshake(_sock):
                    handshake_threads.append(current_thread())
                    if handshake_timeout:
                        raise InitExit(ExitCode.SSL_FAILURE, "SSL handshake timed out")

                proto.wait_for_io_threads_exit.side_effect = wait_for_io

                def run_callback():
                    callback, args = callbacks.get(timeout=5)
                    callback(*args)

                with patch.object(network.GLib, "idle_add", side_effect=lambda cb, *args: callbacks.put((cb, args))), \
                        patch.object(network, "wrap_ssl_socket", side_effect=wrap), \
                        patch("xpra.net.tls.socket.ssl_handshake", side_effect=handshake) as ssl_handshake, \
                        patch("xpra.net.tls.connection.SSLSocketConnection", return_value=ssl_conn), \
                        patch.object(NetworkServer, "make_protocol") as make_protocol, \
                        silence_error(network, "netlog"), silence_error(network, "ssllog"):
                    net.send_ssl_upgrade_offer(proto, b"certificate")
                    net.send_ssl_upgrade_offer(proto, b"certificate")
                    self.assertTrue(proto.ssl_upgrade_pending)
                    net._process_ssl_upgrade(proto, Packet(SSL_UPGRADE, {}))
                    net._process_ssl_upgrade(proto, Packet(SSL_UPGRADE, {}))
                    self.assertFalse(proto.ssl_upgrade_pending)
                    proto.send_now.assert_called_once()
                    proto.steal_connection.assert_called_once()
                    try:
                        run_callback()
                        self.assertTrue(waiting.wait(5))
                        self.assertIsNot(wait_threads[0], main_thread())
                        self.assertTrue(net.too_many_connections("tcp"))
                        make_protocol.assert_not_called()
                    finally:
                        release.set()
                    callback, args = callbacks.get(timeout=5)
                    self.assertEqual(handshake_threads, wait_threads if io_exited else [])
                    if io_exited:
                        ssl_handshake.assert_called_once_with(ssl_sock)
                    else:
                        ssl_handshake.assert_not_called()
                    make_protocol.assert_not_called()
                    if shutdown:
                        server._closing = True
                        net.cleanup_all_protocols(ConnectionMessage.SERVER_SHUTDOWN)
                    callback(*args)

                self.assertEqual(wrap_threads, wait_threads if io_exited else [])
                if not io_exited:
                    conn.close.assert_called_once_with()
                    make_protocol.assert_not_called()
                    server.cleanup_protocol.assert_called_once_with(proto)
                elif handshake_timeout:
                    ssl_sock.close.assert_called_once_with()
                    conn.close.assert_not_called()
                    make_protocol.assert_not_called()
                    server.cleanup_protocol.assert_called_once_with(proto)
                elif shutdown:
                    ssl_conn.close.assert_called_once_with()
                    make_protocol.assert_not_called()
                else:
                    ssl_conn.close.assert_not_called()
                    make_protocol.assert_called_once_with("ssl", ssl_conn, options, SocketProtocol)
                    self.assertEqual(ssl_conn.socktype_wrapped, "tcp")
                self.assertFalse(net.too_many_connections("tcp"))

    def test_new_protocols_are_restricted_until_the_hello_is_accepted(self):
        class FakeProtocol:
            def __init__(self, conn, process_packet_cb):
                self.conn = conn
                self.process_packet_cb = process_packet_cb
                self.large_packets = []
                self.max_decompressed_size = 256 * 1024 * 1024
                self.max_packet_size = 16 * 1024 * 1024
                self.allow_raw_chunks = True

        server = SimpleNamespace(
            server=SimpleNamespace(process_packet=noop),
            do_make_protocol=lambda _socktype, conn, _options, protocol_class, _pre_read: protocol_class(conn),
        )
        proto = NetworkServer.make_protocol(server, "tcp", "conn", {}, protocol_class=FakeProtocol)
        self.assertIsInstance(proto, FakeProtocol)
        self.assertEqual(proto.max_decompressed_size, INITIAL_DECOMPRESSED_SIZE)
        self.assertEqual(proto.max_packet_size, INITIAL_DECOMPRESSED_SIZE)
        self.assertFalse(proto.allow_raw_chunks)

    def test_compressed_input_uses_the_server_initial_limit(self):
        from xpra.net.protocol import socket_handler
        from xpra.net.protocol.header import BROTLI_FLAG, FLAGS_RENCODEPLUS

        compression.init_compressors("none")
        packet_encoding.init_encoders("none")
        process_packet = Mock()
        network = NetworkServer(SimpleNamespace(process_packet=process_packet, subsystems={}))
        conn = Mock(options={})
        data = b"compressed input"
        info = socket_handler.PacketReadInfo(FLAGS_RENCODEPLUS, BROTLI_FLAG | 1, 0, len(data))

        with patch.object(socket_handler.SocketProtocol, "start"), \
                patch.object(NetworkServer, "schedule_verify_connection_accepted"):
            proto = network.make_protocol("tcp", conn, {})

        with patch.object(socket_handler, "decompress", side_effect=ValueError("decompressed size limit")) as decompress, \
                patch.object(proto, "gibberish") as gibberish:
            self.assertFalse(proto.process_payload(socket_handler.ReceiveState(), info, data))
        decompress.assert_called_once_with(data, info.compression_level, INITIAL_DECOMPRESSED_SIZE)
        gibberish.assert_called_once()
        process_packet.assert_not_called()

    def test_connections_being_handled_count_towards_the_limit(self):
        from xpra.server.subsystem import network
        server = NetworkServer(SimpleNamespace(_closing=False))
        server._max_connections = 3
        listener = SimpleNamespace(socktype="tcp")
        handling = []
        closed = []
        # ie: ssh connections that don't authenticate:
        release = Event()

        def handle(_self, _listener, conn) -> None:
            handling.append(conn)
            release.wait(10)

        def wait_for(condition) -> None:
            until = monotonic() + 5
            while not condition() and monotonic() < until:
                sleep(0.01)

        with patch.object(network, "accept_connection", side_effect=lambda *_args: Mock()), \
                patch.object(network, "force_close_connection", side_effect=closed.append), \
                patch.object(NetworkServer, "do_handle_new_connection", handle), \
                silence_error(network, "netlog"):
            for _ in range(5):
                server._new_connection(listener)
            wait_for(lambda: len(handling) == 3)
            self.assertEqual(len(handling), 3)
            self.assertEqual(len(closed), 2)
            release.set()
            wait_for(lambda: server._connecting == 0)
            self.assertEqual(server._connecting, 0)
            # there is room for new connections again:
            server._new_connection(listener)
            wait_for(lambda: len(handling) == 4)
            self.assertEqual(len(handling), 4)
            self.assertEqual(len(closed), 2)

    def test_http_headers_are_not_shared(self):
        # the headers of a websocket client must only be used to authenticate that client
        import socket
        from xpra.net.socket_util import SocketListener, accept_connection
        make_protocol = Mock()
        for options in ({}, {"auth": "http-header(property=X-User,value=bob)"}):
            with self.subTest(options=options), \
                    patch.object(NetworkServer, "make_protocol", make_protocol), \
                    patch.object(NetworkServer, "get_http_scripts", return_value={}):
                make_protocol.reset_mock()
                server = NetworkServer(SimpleNamespace(_closing=False, subsystems={}))
                server._socket_timeout = 5
                sock = socket.create_server(("127.0.0.1", 0))
                self.addCleanup(sock.close)
                listener = SocketListener("ws", sock, sock.getsockname(), dict(options), lambda: None, sock.close)

                def connect(headers: dict):
                    client = socket.create_connection(listener.address, timeout=5)
                    self.addCleanup(client.close)
                    conn = accept_connection(listener, 5)
                    self.addCleanup(conn.close)

                    def handler(_sock, _frominfo, new_websocket_client, *_args, **_kwargs) -> None:
                        new_websocket_client(SimpleNamespace(headers=headers))

                    def start_http_socket(_self, socktype, conn, socket_options, is_ssl=False, _peek_data=b"") -> None:
                        with patch("xpra.net.websockets.handler.WebSocketRequestHandler", side_effect=handler):
                            server.start_http(socktype, conn, socket_options, is_ssl, "ws", b"", conn.remote)

                    client.sendall(b"GET / HTTP/1.1\r\n\r\n")
                    with patch.object(NetworkServer, "start_http_socket", start_http_socket):
                        server.do_handle_new_connection(listener, conn)
                    return conn

                bob = connect({"X-User": "bob"})
                other = connect({})
                self.assertEqual(make_protocol.call_count, 2)
                self.assertEqual(bob.options, options | {"http-headers": {"X-User": "bob"}})
                self.assertEqual(other.options, options | {"http-headers": {}})
                self.assertEqual(listener.options, options)

    def test_local_connections_limit(self):
        from xpra.server.subsystem import network
        server = NetworkServer(SimpleNamespace(_closing=False))
        server._max_connections = 3
        tcp = SimpleNamespace(socktype="tcp")
        local = SimpleNamespace(socktype="socket")
        handling = []
        closed = []
        release = Event()

        def handle(_self, listener, _conn) -> None:
            handling.append(listener.socktype)
            release.wait(10)

        def wait_for(condition) -> None:
            until = monotonic() + 5
            while not condition() and monotonic() < until:
                sleep(0.01)

        with patch.object(network, "accept_connection", side_effect=lambda *_args: Mock()), \
                patch.object(network, "force_close_connection", side_effect=closed.append), \
                patch.object(network, "MAX_CONCURRENT_LOCAL_CONNECTIONS", 2), \
                patch.object(NetworkServer, "do_handle_new_connection", handle), \
                silence_error(network, "netlog"):
            try:
                for _ in range(4):
                    server._new_connection(tcp)
                wait_for(lambda: len(handling) == 3)
                self.assertEqual(handling, ["tcp"] * 3)
                self.assertEqual(len(closed), 1)
                # network connections do not lock out local ones:
                for _ in range(3):
                    server._new_connection(local)
                wait_for(lambda: len(handling) == 5)
                self.assertEqual(handling, ["tcp"] * 3 + ["socket"] * 2)
                # but local connections have a limit too:
                self.assertEqual(len(closed), 2)
            finally:
                release.set()
                wait_for(lambda: server._connecting == 0)
            self.assertEqual(server._connecting, 0)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
