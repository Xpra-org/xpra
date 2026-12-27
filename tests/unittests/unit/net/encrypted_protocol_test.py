#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import socket
import unittest
from importlib.util import find_spec
from queue import Queue
from secrets import token_bytes
from threading import Thread
from time import monotonic, sleep
from unittest.mock import patch

from xpra.exit_codes import ExitCode
from xpra.net import compression, packet_encoding
from xpra.net.bytestreams import SocketConnection
from xpra.net.common import Packet, no_packet
from xpra.net.compression import Compressed
from xpra.net.constants import MAX_PACKET_SIZE
from xpra.net.packet_type import CONNECTION_CLOSE, CONNECTION_LOST, GIBBERISH
from xpra.net.protocol import socket_handler
from xpra.net.protocol.header import pack_header, unpack_header, FLAGS_CIPHER, FLAGS_RENCODEPLUS, HEADER_SIZE
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.net.secure_channel import SecureChannel, FIRST_MESSAGE_SIZE
from xpra.net.noise import MESSAGE_SIZE
from xpra.os_util import gi_import

from unit.test_util import silence_error

TIMEOUT = 10
KEY = token_bytes(32)
LOCAL_PACKETS = (CONNECTION_LOST, GIBBERISH)

GLib = gi_import("GLib")


def read_exact(sock, size: int) -> bytes:
    data = b""
    while len(data) < size:
        buf = sock.recv(size - len(data))
        if not buf:
            return b""
        data += buf
    return data


def read_chunk(sock) -> bytes:
    header = read_exact(sock, HEADER_SIZE)
    return header + read_exact(sock, unpack_header(header)[-1]) if header else b""


class Relay:
    """ Sits between the two ends, `modify` is given each xpra chunk and returns the chunks to forward """

    def __init__(self, source, target, modify=None):
        self.source = source
        self.target = target
        self.modify = modify
        self.seen: list[bytes] = []
        self.thread = Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self) -> None:
        try:
            while data := (read_chunk(self.source) if self.modify else self.source.recv(65536)):
                self.seen.append(data)
                for chunk in self.modify(len(self.seen), data) if self.modify else (data, ):
                    self.target.sendall(chunk)
        except OSError:
            pass
        for sock in (self.source, self.target):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class EncryptedProtocolTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        packet_encoding.init_encoders("none", "rencodeplus")
        compression.init_compressors("none", "lz4")

    def tearDown(self):
        for loop in range(20):
            GLib.MainContext.default().iteration(False)

    def tcp_pair(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            client = socket.create_connection(listener.getsockname(), timeout=TIMEOUT)
            server, _ = listener.accept()
        for sock in (client, server):
            sock.settimeout(TIMEOUT)
            self.addCleanup(sock.close)
        return client, server

    def make_protocol(self, sock, channel, protocol_class=SocketProtocol, socktype="tcp"):
        peer = sock.getpeername()
        conn = SocketConnection(sock, sock.getsockname(), peer, peer, socktype)
        conn.secure_channel = channel
        packets = Queue()
        protocol = protocol_class(conn, lambda _proto, packet: packets.put(packet))
        protocol.enable_encoder("rencodeplus")
        protocol.enable_compressor("lz4")
        protocol.hangup_delay = 0
        # this limit is normally raised once the `hello` has been accepted:
        protocol.max_packet_size = MAX_PACKET_SIZE
        protocol.packets = packets
        self.addCleanup(protocol.close)
        return protocol

    def connect(self, client_channel, server_channel, classes=(SocketProtocol, SocketProtocol), socktype="tcp",
                to_server=None, to_client=None, start=True):
        client_sock, relay_client = self.tcp_pair()
        relay_server, server_sock = self.tcp_pair()
        self.to_server = Relay(relay_client, relay_server, to_server)
        self.to_client = Relay(relay_server, relay_client, to_client)
        client = self.make_protocol(client_sock, client_channel, classes[0], socktype)
        server = self.make_protocol(server_sock, server_channel, classes[1], socktype)
        if start:
            server.start()
            client.start()
        return client, server

    def wait_for(self, condition, timeout=TIMEOUT) -> bool:
        deadline = monotonic() + timeout
        while not condition():
            if monotonic() > deadline:
                return False
            GLib.MainContext.default().iteration(False)
            sleep(0.001)
        return True

    def next_packet(self, protocol) -> Packet:
        assert self.wait_for(lambda: not protocol.packets.empty()), f"no packet received by {protocol}"
        return protocol.packets.get_nowait()

    def send(self, protocol, packet: Packet) -> None:
        assert self.wait_for(lambda: protocol._get_packet_cb == no_packet)
        protocol.send_now(packet)

    def verify_exchange(self, client, server) -> None:
        pixels = b"visible pixels" * 10000
        for sender, receiver in ((client, server), (server, client), (client, server)):
            self.send(sender, Packet("hello", {"secret": "value", "list": (1, 2, 3)}))
            packet = self.next_packet(receiver)
            assert packet.get_type() == "hello" and packet.get_dict(1)["secret"] == "value"
            # with a raw chunk:
            sender.set_compression_level(0)
            self.send(sender, Packet("window-draw", 1, Compressed("rgb", pixels), "visible text"))
            packet = self.next_packet(receiver)
            assert packet.get_type() == "window-draw"
            assert bytes(packet[2]) == pixels
            # compressed:
            sender.set_compression_level(1)
            self.send(sender, Packet("text", "visible text" * 1000))
            packet = self.next_packet(receiver)
            assert packet.get_str(1) == "visible text" * 1000

    def verify_hidden(self) -> None:
        for relay in (self.to_server, self.to_client):
            data = b"".join(relay.seen)
            assert len(data) > 1000
            # shorter strings can be found in random data:
            for text in (b"secret", b"visible", b"window-draw", KEY, b"hunter2"):
                assert text not in data, f"found {text!r} in the data sent"

    def test_tcp(self) -> None:
        for kwargs in ({"key": KEY}, {"password": b"hunter2"}):
            client, server = self.connect(SecureChannel(True, **kwargs), SecureChannel(False, **kwargs),
                                          to_server=lambda _count, chunk: (chunk, ),
                                          to_client=lambda _count, chunk: (chunk, ))
            self.verify_exchange(client, server)
            self.verify_hidden()
            # all that can be seen is the size:
            for relay in (self.to_server, self.to_client):
                for chunk in relay.seen:
                    assert unpack_header(chunk) == (b"P", FLAGS_CIPHER, 0, 0, len(chunk) - HEADER_SIZE)
            for protocol in (client, server):
                info = protocol.get_info()["encryption"]
                assert info["established"] is True
                assert protocol.is_sending_encrypted() and protocol.is_transport_encrypted()

    def test_websocket(self) -> None:
        if not find_spec("xpra.net.websockets.mask"):
            self.skipTest("WebSocket masking extension is unavailable")
        from xpra.net.websockets.protocol import ClientWebSocketProtocol, WebSocketProtocol
        for mask in (True, False):
            for kwargs in ({"key": KEY}, {"password": b"hunter2"}):
                client, server = self.connect(SecureChannel(True, **kwargs), SecureChannel(False, **kwargs),
                                              (ClientWebSocketProtocol, WebSocketProtocol), "ws", start=False)
                client.ws_mask = mask
                client.start()
                server.start()
                self.verify_exchange(client, server)
                if not mask:
                    self.verify_hidden()

    def test_rekey(self) -> None:
        with patch("xpra.net.secure_channel.REKEY_MESSAGES", 2):
            client, server = self.connect(SecureChannel(True, KEY), SecureChannel(False, KEY))
            for _ in range(3):
                self.verify_exchange(client, server)

    def test_nothing_sent_before_handshake(self) -> None:
        client, server = self.connect(SecureChannel(True, KEY), SecureChannel(False, KEY), start=False)
        for protocol in (client, server):
            protocol.send_now(Packet("hello", {"secret": "value"}))
        self.wait_for(lambda: self.to_server.seen or self.to_client.seen, 0.5)
        assert not self.to_server.seen and not self.to_client.seen
        client.start()
        self.wait_for(lambda: self.to_server.seen, 5)
        self.wait_for(lambda: len(self.to_server.seen) > 1, 0.5)
        assert b"".join(self.to_server.seen)[:HEADER_SIZE] == pack_header(FLAGS_CIPHER, 0, 0, FIRST_MESSAGE_SIZE)
        assert len(b"".join(self.to_server.seen)) == HEADER_SIZE + FIRST_MESSAGE_SIZE
        server.start()
        for protocol in (client, server):
            assert self.next_packet(protocol).get_type() == "hello"

    def test_disconnect_before_handshake(self) -> None:
        from xpra.net.websockets.protocol import ClientWebSocketProtocol, WebSocketProtocol
        for classes, socktype in (((SocketProtocol, SocketProtocol), "tcp"), ((ClientWebSocketProtocol, WebSocketProtocol), "ws")):
            client, server = self.connect(SecureChannel(True, KEY), SecureChannel(False, KEY), classes, socktype, start=False)
            done = []
            server.send_disconnect(("visible reason", ), done_callback=lambda: done.append(True))
            assert self.wait_for(lambda: done and server.is_closed())
            client.send_final_packet(Packet("hello", {"secret": "value"}))
            assert self.wait_for(client.is_closed)
            assert self.next_packet(server).get_type() == CONNECTION_LOST
            for relay in (self.to_client, self.to_server):
                relay.thread.join(TIMEOUT)
                # only the websocket close frames:
                assert len(b"".join(relay.seen)) < 10 and b"visible" not in b"".join(relay.seen)

    def verify_failed(self, *protocols) -> None:
        for protocol in protocols:
            assert self.wait_for(protocol.is_closed), f"{protocol} should have been closed"
            packets = []
            while not packets or packets[-1] != CONNECTION_LOST:
                packets.append(self.next_packet(protocol).get_type())
            assert not set(packets) - set(LOCAL_PACKETS), f"packets received: {packets}"

    def test_mismatch(self) -> None:
        for client_args, server_args in (
            ({"key": KEY}, {"key": token_bytes(32)}),
            ({"password": b"hunter2"}, {"password": b"hunter3"}),
            ({"key": KEY}, {"password": b"hunter2"}),
            ({"password": b"hunter2"}, {"key": KEY}),
        ):
            with silence_error(socket_handler):
                client, server = self.connect(SecureChannel(True, **client_args), SecureChannel(False, **server_args))
                client.send_now(Packet("hello", {"secret": "value"}))
                self.verify_failed(client, server)
            assert client.error == ExitCode.ENCRYPTION
            assert b"secret" not in b"".join(self.to_server.seen)

    def test_client_without_encryption(self) -> None:
        with silence_error(socket_handler):
            client, server = self.connect(None, SecureChannel(False, KEY), start=False)
            # closing the connection with unread data can discard the reply:
            server.hangup_delay = 500
            server.start()
            client.start()
            client.send_now(Packet("hello", {}))
            packet = self.next_packet(client)
            assert packet.get_type() == CONNECTION_CLOSE
            assert packet.get_str(1) == "this server requires encryption"
            self.verify_failed(server)

    def test_server_without_encryption(self) -> None:
        with silence_error(socket_handler):
            client, server = self.connect(SecureChannel(True, KEY), None)
            client.send_now(Packet("hello", {"secret": "value"}))
            # the server can reply, but the client must ignore it:
            server.send_now(Packet("hello", {}))
            self.verify_failed(client, server)
        assert client.error == ExitCode.ENCRYPTION
        assert b"secret" not in b"".join(self.to_server.seen)

    def test_http_request(self) -> None:
        # the server needs to see those
        client_sock, server_sock = self.tcp_pair()
        server = self.make_protocol(server_sock, SecureChannel(False, KEY))
        received = []
        server.invalid_header = lambda _proto, data, msg="": received.append(bytes(data))
        server.start()
        for request in (b"GET / HTTP/1.1\r\n", ):
            client_sock.sendall(request)
            assert self.wait_for(lambda: received)
            assert received == [request[:HEADER_SIZE]]

    def test_invalid_handshake(self) -> None:
        for data in (
            pack_header(FLAGS_CIPHER, 0, 0, 2**31) + b"0" * 1000,
            pack_header(FLAGS_CIPHER, 0, 0, FIRST_MESSAGE_SIZE - 1) + bytes(FIRST_MESSAGE_SIZE - 1),
            pack_header(FLAGS_CIPHER, 0, 0, FIRST_MESSAGE_SIZE + 1) + bytes(FIRST_MESSAGE_SIZE + 1),
            pack_header(FLAGS_CIPHER, 0, 1, FIRST_MESSAGE_SIZE) + bytes(FIRST_MESSAGE_SIZE),
            pack_header(FLAGS_CIPHER, 0x11, 0, FIRST_MESSAGE_SIZE) + bytes(FIRST_MESSAGE_SIZE),
            pack_header(FLAGS_CIPHER, 0, 0, FIRST_MESSAGE_SIZE) + b"\1" + bytes(FIRST_MESSAGE_SIZE - 1),
            pack_header(FLAGS_CIPHER, 0, 0, FIRST_MESSAGE_SIZE) + b"\2" + bytes(FIRST_MESSAGE_SIZE - 1),
            pack_header(FLAGS_CIPHER, 0, 0, FIRST_MESSAGE_SIZE) + b"\3" + bytes(FIRST_MESSAGE_SIZE - 1),
            token_bytes(100),
        ):
            for kwargs in ({"key": KEY}, {"password": b"hunter2"}):
                client_sock, server_sock = self.tcp_pair()
                server = self.make_protocol(server_sock, SecureChannel(False, **kwargs))
                with silence_error(socket_handler):
                    server.start()
                    client_sock.sendall(data)
                    self.verify_failed(server)

    def test_invalid_reply(self) -> None:
        for size in (MESSAGE_SIZE - 1, MESSAGE_SIZE, MESSAGE_SIZE + 1, 2**31):
            client_sock, server_sock = self.tcp_pair()
            client = self.make_protocol(client_sock, SecureChannel(True, KEY))
            with silence_error(socket_handler):
                client.start()
                assert self.wait_for(client._read_parser_thread.is_alive)
                read_chunk(server_sock)
                server_sock.sendall(pack_header(FLAGS_CIPHER, 0, 0, size) + bytes(min(size, 1000)))
                self.verify_failed(client)
            assert client.error == ExitCode.ENCRYPTION

    def test_modified_data(self) -> None:
        def flip(chunk: bytes, offset: int) -> bytes:
            data = bytearray(chunk)
            data[offset] ^= 1
            return bytes(data)

        previous = []

        def replay(_count, chunk):
            previous.append(chunk)
            return chunk, chunk

        def reorder(_count, chunk):
            previous.append(chunk)
            return tuple(reversed(previous)) if len(previous) == 2 else ()

        plaintext = pack_header(FLAGS_RENCODEPLUS, 0, 0, 100) + bytes(100)
        oversized = pack_header(FLAGS_CIPHER, 0, 0, 2**31)
        for name, modify, delivered in (
            ("header", lambda _count, chunk: (flip(chunk, 7), ), 0),
            ("flags", lambda _count, chunk: (flip(chunk, 1), ), 0),
            ("first byte", lambda _count, chunk: (flip(chunk, 0), ), 0),
            ("data", lambda _count, chunk: (flip(chunk, HEADER_SIZE), ), 0),
            ("tag", lambda _count, chunk: (flip(chunk, -1), ), 0),
            ("truncated", lambda _count, chunk: (pack_header(FLAGS_CIPHER, 0, 0, len(chunk) - HEADER_SIZE - 1) + chunk[HEADER_SIZE:-1], ), 0),
            ("replay", replay, 1),
            ("reorder", reorder, 0),
            ("plaintext injection", lambda _count, chunk: (plaintext, chunk), 0),
            ("http injection", lambda _count, chunk: (b"GET / HTTP/1.1\r\n\r\n", chunk), 0),
            ("oversized", lambda _count, chunk: (oversized, chunk), 0),
        ):
            previous.clear()

            def to_server(count: int, chunk: bytes, modify=modify):
                # don't touch the handshake:
                return modify(count, chunk) if count > 1 else (chunk, )

            with self.subTest(name), silence_error(socket_handler):
                client, server = self.connect(SecureChannel(True, KEY), SecureChannel(False, KEY), to_server=to_server)
                upgrades = []
                server.invalid_header = lambda *args: upgrades.append(args)
                for _ in range(2):
                    self.send(client, Packet("hello", {"secret": "value"}))
                for _ in range(delivered):
                    assert self.next_packet(server).get_type() == "hello"
                self.verify_failed(server)
                assert server.error == ExitCode.ENCRYPTION
                # an established connection must never be handed over to something else:
                assert not upgrades

    def test_size_limit(self) -> None:
        for size, valid in ((60000, True), (70000, False)):
            with silence_error(socket_handler):
                client, server = self.connect(SecureChannel(True, KEY), SecureChannel(False, KEY), start=False)
                server.max_packet_size = 65536
                client.start()
                server.start()
                self.send(client, Packet("data", token_bytes(size)))
                if valid:
                    assert self.next_packet(server).get_type() == "data"
                else:
                    self.verify_failed(server)

    def test_state_cannot_be_copied(self) -> None:
        client = self.connect(SecureChannel(True, KEY), SecureChannel(False, KEY))[0]
        with self.assertRaises(RuntimeError):
            client.save_state()


def main() -> None:
    unittest.main()


if __name__ == "__main__":
    main()
