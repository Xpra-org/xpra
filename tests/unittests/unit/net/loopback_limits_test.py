#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import socket
import struct
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPResponse
from importlib.util import find_spec
from queue import Queue
from tempfile import TemporaryDirectory
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

from xpra.common import noop
from xpra.net.bytestreams import SocketConnection, TwoFileConnection
from xpra.net.common import Packet
from xpra.os_util import gi_import

TIMEOUT = 5


def connection(sock, socktype):
    peer = sock.getpeername()
    return SocketConnection(sock, sock.getsockname(), peer, peer, socktype)


class TestLoopbackLimits(unittest.TestCase):

    def tcp_pair(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.settimeout(TIMEOUT)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            client = socket.create_connection(listener.getsockname(), timeout=TIMEOUT)
            self.addCleanup(client.close)
            server, _peer = listener.accept()
        server.settimeout(TIMEOUT)
        self.addCleanup(server.close)
        return client, server

    def start_worker(self, target, *args, **kwargs):
        executor = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(executor.shutdown)
        return executor.submit(target, *args, **kwargs)

    def start_http(self, handler, **kwargs):
        client, server = self.tcp_pair()

        def serve():
            with server:
                handler(server, server.getpeername(), http_headers_dirs=(),
                        http_hosts=frozenset({"localhost"}), password="", **kwargs)

        worker = self.start_worker(serve)
        self.addCleanup(client.close)
        return client, worker

    def next_packet(self, packets):
        context = gi_import("GLib").MainContext.default()
        deadline = monotonic() + TIMEOUT
        while packets.empty() and monotonic() < deadline:
            context.iteration(False)
            sleep(0.001)
        self.assertFalse(packets.empty(), "no packet received on the loopback connection")
        return packets.get_nowait()

    def test_http_post_completion_deadline(self):
        from xpra.net.http import handler

        def script(_path, body):
            return 200, {}, body

        request = b"POST /echo HTTP/1.0\r\nHost: localhost\r\nContent-Length: 4\r\n\r\n"
        with patch.object(handler, "REQUEST_TIMEOUT", 1):
            client, worker = self.start_http(handler.HTTPRequestHandler, script_paths={"/echo": script})
            client.sendall(request + b"echo")
            with HTTPResponse(client) as response:
                response.begin()
                self.assertEqual((response.status, response.read()), (200, b"echo"))
            worker.result(TIMEOUT)

            client, worker = self.start_http(handler.HTTPRequestHandler, script_paths={"/echo": script})
            client.sendall(request + b"ec")
            worker.result(3)
            self.assertEqual(client.recv(1), b"")

    def test_websocket_upgrade_header_budget(self):
        from xpra.net.http import handler
        from xpra.net.websockets.handler import WebSocketRequestHandler
        from unit.net.websocket_handler_test import upgrade_request

        request = upgrade_request()
        for limit, status in ((len(request), 101), (len(request) - 1, 431)):
            with self.subTest(limit=limit), patch.object(handler, "MAX_HEADER_SIZE", limit):
                upgrades = []
                client, worker = self.start_http(WebSocketRequestHandler, new_websocket_client=upgrades.append)
                client.sendall(request)
                with HTTPResponse(client) as response:
                    response.begin()
                    self.assertEqual(response.status, status)
                worker.result(TIMEOUT)
                self.assertEqual(len(upgrades), int(status == 101))

    def xpra_protocols(self, protocol_class, client_class, socktype, client_callback=noop):
        from xpra.net import compression, packet_encoding
        from xpra.server.subsystem.network import NetworkServer

        packet_encoding.init_encoders("none", "rencodeplus")
        compression.init_compressors("none", "lz4")
        client, server = self.tcp_pair()
        received = Queue()
        network = NetworkServer(SimpleNamespace(
            process_packet=lambda _proto, packet: received.put(packet), subsystems={},
        ))
        server_proto = network.make_protocol(socktype, connection(server, socktype), {}, protocol_class=protocol_class)
        client_proto = client_class(connection(client, socktype), client_callback)
        self.addCleanup(network.cancel_verify_connection_accepted, server_proto)
        for protocol in (client_proto, server_proto):
            self.addCleanup(protocol.close)
            protocol.enable_encoder("rencodeplus")
        return client_proto, server_proto, received

    def test_stream_hello_probe_reply_arrives_before_close(self):
        from xpra.net.protocol.socket_handler import SocketProtocol

        self.check_hello_probe_replies(SocketProtocol, SocketProtocol)

    def test_websocket_hello_probe_reply_arrives_before_close(self):
        if not find_spec("xpra.net.websockets.mask"):
            self.skipTest("WebSocket masking extension is unavailable")
        from xpra.net.websockets.protocol import ClientWebSocketProtocol, WebSocketProtocol

        self.check_hello_probe_replies(WebSocketProtocol, ClientWebSocketProtocol)

    def check_hello_probe_replies(self, server_class, client_class):
        from xpra.net import compression, packet_encoding
        from xpra.net.packet_type import CONNECTION_LOST, HELLO
        from xpra.server.core import ServerCore

        packet_encoding.init_encoders("none", "rencodeplus")
        compression.init_compressors("none")
        for request, key in (("connect_test", "connect_test_response"), ("version", "version"), ("id", "session-name")):
            with self.subTest(request=request):
                server_core = ServerCore()
                server_core.session_name = "probe test"
                server_core.init_packet_handlers()
                replies = Queue()
                token = "0123456789abcdef" * 2
                client_read, server_write = os.pipe()
                server_read, client_write = os.pipe()
                client_conn = TwoFileConnection(self.enterContext(os.fdopen(client_write, "wb")),
                                                self.enterContext(os.fdopen(client_read, "rb")), socktype="pipe")
                server_conn = TwoFileConnection(self.enterContext(os.fdopen(server_write, "wb")),
                                                self.enterContext(os.fdopen(server_read, "rb")), socktype="pipe")
                server = server_core.network.make_protocol(
                    "pipe", server_conn, {}, protocol_class=server_class,
                )
                client = client_class(client_conn, lambda _proto, packet: replies.put(packet))
                self.addCleanup(server_core.network.cancel_verify_connection_accepted, server)
                self.addCleanup(server.close)
                self.addCleanup(client.close)
                client.enable_encoder("rencodeplus")
                client.start()
                client.send_now(Packet(HELLO, {"request": request, "connect_test_request": token}))
                reply = self.next_packet(replies)
                self.assertEqual(reply.get_type(), HELLO)
                value = reply.get_dict(1)[key]
                self.assertTrue(value)
                if request == "connect_test":
                    self.assertEqual(value, token)
                if request == "id":
                    self.assertEqual(value, server_core.session_name)
                self.assertEqual(self.next_packet(replies).get_type(), CONNECTION_LOST)
                self.assertNotIn(server, server_core.network.socket_verify_timer)

    def test_compressed_hello_initial_limit(self):
        from xpra.net import compression, packet_encoding
        from xpra.net.packet_type import GIBBERISH, HELLO
        from xpra.net.protocol import socket_handler

        compression.init_compressors("lz4")
        if not compression.use("lz4"):
            self.skipTest("lz4 encoder is unavailable")
        packet_encoding.init_encoders("rencodeplus")
        hello = Packet(HELLO, {"session-name": "loopback " * 128})
        encoded, _flags = packet_encoding.get_encoder("rencodeplus")(hello)
        for limit, packet_type in ((len(encoded), HELLO), (len(encoded) - 1, GIBBERISH)):
            with self.subTest(limit=limit), patch.object(socket_handler, "INITIAL_DECOMPRESSED_SIZE", limit):
                protocol_class = socket_handler.SocketProtocol
                client, server, received = self.xpra_protocols(protocol_class, protocol_class, "tcp")
                client.enable_compressor("lz4")
                client.set_compression_level(1)
                client.send_now(hello)
                packet = self.next_packet(received)
                self.assertEqual(packet.get_type(), packet_type)
                if packet_type == HELLO:
                    self.assertEqual(packet.get_dict(1), hello.get_dict(1))
                    self.assertGreater(server._last_compression, 0)

    def test_websocket_frame_and_ping_limits(self):
        from xpra.net.packet_type import CONNECTION_LOST, HELLO
        from xpra.net.protocol.header import HEADER_SIZE
        from xpra.net.websockets import protocol
        from xpra.net.websockets.common import OPCODE
        from xpra.net.websockets.header import control_frame

        hello = Packet(HELLO, {"session-name": "loopback"})
        for ping_count, frame_slack, packet_type in ((1, 0, HELLO), (2, 0, CONNECTION_LOST), (1, -1, CONNECTION_LOST)):
            with self.subTest(ping_count=ping_count, frame_slack=frame_slack), patch.object(protocol, "MAX_SMALL_FRAMES", 1):
                client, server, received = self.xpra_protocols(
                    protocol.WebSocketProtocol, protocol.ClientWebSocketProtocol, "ws",
                )
                _flags, _index, _level, payload = client.encode(hello)[0]
                server.max_packet_size = HEADER_SIZE + len(payload) + frame_slack
                for _ in range(ping_count):
                    frame = control_frame(OPCODE.PING, b"test", masked=True)
                    self.assertEqual(client._conn.write(frame), len(frame))
                client.send_now(hello)
                packet = self.next_packet(received)
                self.assertEqual(packet.get_type(), packet_type)
                if packet_type == HELLO:
                    self.assertEqual(packet.get_dict(1), hello.get_dict(1))
                    self.assertEqual(server.ws_small_frames, 1)

    def test_rfb_framebuffer_size_limit(self):
        from xpra.client.base import rfb_protocol
        from xpra.net.packet_type import HELLO, INVALID
        from xpra.server.rfb.protocol import RFBServerProtocol

        for limit, packet_type in ((64, HELLO), (63, INVALID)):
            with self.subTest(limit=limit), patch.object(rfb_protocol, "MAX_WINDOW_SIZE", limit):
                client, server = self.tcp_pair()
                received = Queue()
                client_proto = rfb_protocol.RFBClientProtocol(connection(client, "rfb"), lambda _p, packet: received.put(packet))
                server_proto = RFBServerProtocol(
                    connection(server, "rfb"), None, noop,
                    lambda: (64, 48, 32, 24, False, True, 255, 255, 255, 16, 8, 0),
                )
                self.addCleanup(client_proto.close)
                self.addCleanup(server_proto.close)
                client_proto.start()
                server_proto.start()
                server_proto.send_protocol_handshake()
                self.assertEqual(self.next_packet(received).get_type(), packet_type)
                self.assertEqual(client_proto.dimensions, (64, 48) if packet_type == HELLO else (0, 0))
                if packet_type == HELLO:
                    self.assertEqual(self.next_packet(received).get_type(), "window-create")
                    self.check_rfb_updates(server_proto, received)

    def check_rfb_updates(self, server, received):
        from xpra.client.base import rfb_protocol
        from xpra.net.packet_type import CLIPBOARD_DATA, INVALID
        from xpra.net.rfb.const import RFBEncoding
        from xpra.net.rfb.encode import make_header, tight_header
        from unit.net.rfb.rfb_client_test import zlib_stream

        updates = (
            (make_header(RFBEncoding.RAW, 60, 44, 4, 4) + bytes(64), "window-draw"),
            (make_header(RFBEncoding.CURSOR, 0, 0, 2, 2) + bytes(16) + b"\xc0\xc0", "cursor-data"),
            (make_header(RFBEncoding.DESKTOPSIZE, 0, 0, 64, 60), "window-metadata"),
        )
        for update, packet_type in updates:
            server.send(update)
            self.assertEqual(self.next_packet(received).get_type(), packet_type)
        self.assertEqual(self.next_packet(received).get_type(), "window-move-resize")

        pixels = zlib_stream(bytes(4 * 4 * 3))
        server.send(tight_header(RFBEncoding.TIGHT, 0, 0, 4, 4, 0, len(pixels)) + pixels)
        self.assertEqual(self.next_packet(received).get_type(), "window-draw")

        text = b"loopback"
        cut_text = struct.pack("!B3xI", 3, len(text)) + text
        for budget, packet_type in ((len(text), CLIPBOARD_DATA), (len(text) - 1, INVALID)):
            with patch.object(rfb_protocol, "MAX_CUT_TEXT_SIZE", budget):
                server.send(cut_text)
                self.assertEqual(self.next_packet(received).get_type(), packet_type)

    def test_ssh_authentication_with_a_receive_budget(self):
        try:
            import paramiko
        except ImportError:
            self.skipTest("paramiko is unavailable")
        from xpra.server import ssh

        with TemporaryDirectory() as directory:
            host_key = str(Path(directory) / "ssh_host_rsa_key")
            paramiko.RSAKey.generate(2048).write_private_key_file(host_key)
            for budget in (1, 16 * 1024):
                with self.subTest(budget=budget), patch.object(ssh, "MAX_PREAUTH_SIZE", budget):
                    client, server = self.tcp_pair()
                    worker = self.start_worker(
                        ssh.make_ssh_server_connection, connection(server, "ssh"),
                        {"ssh-host-key": host_key}, none_auth=True,
                    )
                    self.addCleanup(client.close)
                    with paramiko.Transport(client) as transport:
                        if budget == 1:
                            with self.assertRaises((ConnectionResetError, EOFError, paramiko.SSHException)):
                                transport.start_client(timeout=TIMEOUT)
                        else:
                            transport.start_client(timeout=TIMEOUT)
                            transport.auth_none("loopback")
                            self.assertTrue(transport.is_authenticated())
                    self.assertIsNone(worker.result(TIMEOUT))

    def test_client_image_packets_from_a_loopback_peer(self):
        from xpra.client.subsystem import cursor
        from xpra.client.subsystem.notification import NotificationClient
        from xpra.client.subsystem.window.window_icon import WindowIcon
        from xpra.net.protocol.socket_handler import SocketProtocol
        from xpra.notification import common
        from unit.client.subsystem.notification_icons_test import FakeClient, FakeEncodings, FakeNotifier, png

        wire_packets = Queue()
        client, server, _received = self.xpra_protocols(
            SocketProtocol, SocketProtocol, "tcp", lambda _proto, packet: wire_packets.put(packet),
        )
        client.start()
        ui = FakeClient()
        ui.subsystems["encoding"] = FakeEncodings()
        cursors = cursor.CursorClient(ui)
        cursors.enabled = True
        cursors.server_enabled = True
        notifications = NotificationClient(client=ui)
        notifications.enabled = True
        notifications.notifier = notifier = FakeNotifier()

        class WindowIcons(WindowIcon):
            __slots__ = ("overlay_image", )

        window_icons = WindowIcons()
        window_icons.client = ui
        image = png(3, 2)
        with patch.object(cursor, "MAX_CURSOR_DIMENSION", 2), patch.object(common, "MAX_ICON_PIXELS", 4):
            server.send_now(Packet("cursor-data", "png", 2, 2, 0, 0, 1, image, "left_ptr"))
            with self.assertRaisesRegex(ValueError, "exceeds the 4 pixels limit"):
                cursors._process_data(self.next_packet(wire_packets))

            server.send_now(Packet("window-icon", 1, 2, 2, "png", image))
            with self.assertRaisesRegex(ValueError, "window icon dimensions do not match"):
                window_icons._process_icon(self.next_packet(wire_packets))

            icon = ("png", 2, 2, image)
            server.send_now(Packet("notification-show", "", 1, "app", 0, "", "summary", "body", 1000,
                                   icon, (), {"app-icon-data": icon, "image-data": icon}))
            notifications._process_show(self.next_packet(wire_packets))
        self.assertEqual(notifier.shown, [(1, {}, None)])


if __name__ == "__main__":
    unittest.main()
