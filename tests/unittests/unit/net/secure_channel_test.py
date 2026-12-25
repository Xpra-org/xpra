#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch
from queue import Queue
from secrets import token_bytes
from threading import Thread

from xpra.net import secure_channel
from xpra.net.crypto import MAX_PAD_SIZE
from xpra.net.noise import MESSAGE_SIZE, TAG_SIZE
from xpra.net.protocol.header import pack_header, unpack_header, FLAGS_CIPHER, FLAGS_RENCODEPLUS, HEADER_SIZE
from xpra.net.secure_channel import (
    SecureChannel, ChannelError, ChannelAuthenticationError,
    FIRST_MESSAGE_SIZE, self_test,
)

KEY = token_bytes(32)


class Pipe:
    """ connects the two ends of a handshake, and records what was sent """

    def __init__(self, tamper=None):
        self.queue: Queue[bytes] = Queue()
        self.sent: list[bytes] = []
        self.tamper = tamper

    def send(self, data: bytes) -> None:
        self.sent.append(data)
        if self.tamper:
            data = self.tamper(len(self.sent), data)
        self.queue.put(data)

    def receive(self, size: int) -> bytes:
        data = self.queue.get(timeout=5)
        if len(data) != size:
            raise ChannelError(f"expected {size} bytes, but got {len(data)}")
        return data


def run_handshake(client: SecureChannel, server: SecureChannel, to_server=None, to_client=None) -> tuple[list, Pipe, Pipe]:
    to_server = to_server or Pipe()
    to_client = to_client or Pipe()
    errors: list[Exception | None] = [None, None]

    def run(index: int, channel: SecureChannel, out: Pipe, into: Pipe) -> None:
        try:
            channel.handshake(out.send, into.receive)
        except Exception as e:
            errors[index] = e
            # same as closing the connection:
            out.queue.put(b"")

    threads = (
        Thread(target=run, args=(0, client, to_server, to_client), daemon=True),
        Thread(target=run, args=(1, server, to_client, to_server), daemon=True),
    )
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    return errors, to_server, to_client


def connect(padding=256, **kwargs) -> tuple[SecureChannel, SecureChannel]:
    kwargs = kwargs or {"key": KEY}
    client = SecureChannel(True, padding=padding, **kwargs)
    server = SecureChannel(False, padding=padding, **kwargs)
    errors = run_handshake(client, server)[0]
    assert errors == [None, None], f"handshake failed: {errors}"
    return client, server


def make_header(data: bytes, index=0) -> bytes:
    return pack_header(0 if index else FLAGS_RENCODEPLUS, 0, index, len(data))


class SecureChannelTest(unittest.TestCase):

    def roundtrip(self, sender: SecureChannel, receiver: SecureChannel, data: bytes) -> bytes:
        header = make_header(data)
        outer, sealed = sender.seal(header, data)
        assert len(outer) == HEADER_SIZE
        assert receiver.get_sealed_size(outer) == len(sealed)
        rheader, rdata = receiver.open(outer, sealed)
        assert rheader == header
        assert bytes(rdata) == data
        return sealed

    def test_self_test(self) -> None:
        self_test()

    def test_roundtrip(self) -> None:
        for kwargs in ({"key": KEY}, {"password": b"hunter2"}):
            client, server = connect(**kwargs)
            for data in (b"1", b"hello", token_bytes(100000)):
                self.roundtrip(client, server, data)
                self.roundtrip(server, client, data)
            # the secrets are not needed any more:
            for channel in (client, server):
                assert not channel.key and not channel.password

    def test_buffer_types(self) -> None:
        client, server = connect()
        for data in (b"hello", bytearray(b"hello"), memoryview(b"hello")):
            outer, sealed = client.seal(make_header(data), data)
            # the network layer reads into a buffer:
            assert bytes(server.open(outer, memoryview(bytearray(sealed)))[1]) == b"hello"

    def test_padding(self) -> None:
        for padding in (0, 1, 16, 256, 1000, MAX_PAD_SIZE):
            client, server = connect(padding=padding)
            for size in (1, 2, 100, 240, 248, 249, 256, 4000, 5000):
                sealed = self.roundtrip(client, server, b"x" * size)
                plain = len(sealed) - TAG_SIZE
                if padding:
                    assert plain % padding == 0, f"{plain} is not a multiple of {padding}"
                assert HEADER_SIZE + size <= plain < HEADER_SIZE + size + max(1, padding)
                assert len(sealed) <= size + SecureChannel.MAX_OVERHEAD
        # each side can use a different value:
        client = SecureChannel(True, KEY, padding=0)
        server = SecureChannel(False, KEY, padding=512)
        assert run_handshake(client, server)[0] == [None, None]
        self.roundtrip(client, server, b"hello")
        self.roundtrip(server, client, b"hello")

    def test_hidden_header(self) -> None:
        client = connect()[0]
        outer, sealed = client.seal(make_header(b"pixels", 3), b"pixels")
        assert unpack_header(outer) == (b"P", FLAGS_CIPHER, 0, 0, len(sealed))
        # small packets are indistinguishable:
        assert outer == client.seal(make_header(b"k" * 60), b"k" * 60)[0]

    def test_invalid_arguments(self) -> None:
        for kwargs in (
            {},
            {"key": b"short"},
            {"key": KEY + b"0"},
            {"key": KEY, "padding": -1},
            {"key": KEY, "padding": MAX_PAD_SIZE + 1},
        ):
            with self.assertRaises(ValueError):
                SecureChannel(True, **kwargs)

    def test_not_ready(self) -> None:
        channel = SecureChannel(True, KEY)
        with self.assertRaises(RuntimeError):
            channel.seal(make_header(b"hello"), b"hello")
        with self.assertRaises(RuntimeError):
            channel.open(pack_header(FLAGS_CIPHER, 0, 0, 100), bytes(100))
        client = connect()[0]
        with self.assertRaises(RuntimeError):
            client.handshake(Pipe().send, Pipe().receive)

    def test_repr(self) -> None:
        for kwargs in ({"key": KEY}, {"password": b"hunter2"}):
            for text in (repr(SecureChannel(True, **kwargs)), str(SecureChannel(True, **kwargs))):
                assert "hunter2" not in text and repr(KEY) not in text and KEY.hex() not in text

    def verify_failure(self, client: SecureChannel, server: SecureChannel, client_error, server_error, **kwargs) -> None:
        errors = run_handshake(client, server, **kwargs)[0]
        for error, expected in zip(errors, (client_error, server_error)):
            assert type(error) is expected, f"expected {expected} but got {error!r}"
        for channel, error in ((client, client_error), (server, server_error)):
            if not error:
                continue
            assert not channel.established
            assert not channel.key and not channel.password
            with self.assertRaises(RuntimeError):
                channel.seal(make_header(b"hello"), b"hello")

    def test_mismatch(self) -> None:
        for client_args, server_args in (
            ({"key": KEY}, {"key": token_bytes(32)}),
            ({"password": b"hunter2"}, {"password": b"hunter3"}),
        ):
            server = SecureChannel(False, **server_args)
            server.auth_failed = Mock()
            self.verify_failure(SecureChannel(True, **client_args), server,
                                ChannelError, ChannelAuthenticationError)
            server.auth_failed.assert_called_once_with()

    def test_mode_mismatch(self) -> None:
        for client_args, server_args in (
            ({"key": KEY}, {"password": b"hunter2"}),
            ({"password": b"hunter2"}, {"key": KEY}),
        ):
            server = SecureChannel(False, **server_args)
            server.auth_failed = Mock()
            self.verify_failure(SecureChannel(True, **client_args), server, ChannelError, ChannelError)
            # nothing was guessed:
            server.auth_failed.assert_not_called()

    def test_client_verifies_server(self) -> None:
        # a server without the key can only make things up:
        for kwargs, replies in (
            ({"key": KEY}, (MESSAGE_SIZE,)),
            ({"password": b"hunter2"}, (32, MESSAGE_SIZE)),
        ):
            client = SecureChannel(True, **kwargs)
            into = Pipe()
            for size in replies:
                into.queue.put(token_bytes(size - 1) + b"\0")
            with self.assertRaises(ChannelAuthenticationError):
                client.handshake(Pipe().send, into.receive)

    def test_tampered_handshake(self) -> None:
        def flip(message: int, offset: int):
            def tamper(count: int, data: bytes) -> bytes:
                if count != message:
                    return data
                modified = bytearray(data)
                modified[offset] ^= 1
                return bytes(modified)
            return tamper

        for kwargs, client_messages, server_sizes in (
            ({"key": KEY}, 1, (MESSAGE_SIZE,)),
            ({"password": b"hunter2"}, 2, (32, MESSAGE_SIZE)),
        ):
            for message in range(1, client_messages + 1):
                size = FIRST_MESSAGE_SIZE if message == 1 else MESSAGE_SIZE
                for offset in range(size):
                    errors = run_handshake(SecureChannel(True, **kwargs), SecureChannel(False, **kwargs),
                                           to_server=Pipe(flip(message, offset)))[0]
                    assert all(errors), f"message {message} modified at {offset} was accepted: {errors}"
            for message, size in enumerate(server_sizes, 1):
                for offset in range(size):
                    errors = run_handshake(SecureChannel(True, **kwargs), SecureChannel(False, **kwargs),
                                           to_client=Pipe(flip(message, offset)))[0]
                    # the server is done once it has sent its last message:
                    assert errors[0], f"message {message} modified at {offset} was accepted: {errors}"

    def test_low_order_points(self) -> None:
        # the peer must not be able to force a known shared secret
        zero = bytes(32)
        server = SecureChannel(False, password=b"hunter2")
        into = Pipe()
        into.queue.put(bytes((secure_channel.PASSWORD_MODE, )) + token_bytes(16) + zero)
        with self.assertRaises(ValueError):
            server.handshake(Pipe().send, into.receive)
        client = SecureChannel(True, password=b"hunter2")
        into = Pipe()
        into.queue.put(zero)
        with self.assertRaises(ValueError):
            client.handshake(Pipe().send, into.receive)

    def test_replayed_handshake(self) -> None:
        client, server = SecureChannel(True, KEY), SecureChannel(False, KEY)
        errors, to_server, _ = run_handshake(client, server)
        assert errors == [None, None]
        outer, sealed = client.seal(make_header(b"hello"), b"hello")
        # the server cannot tell that the first message is a replay, but it uses a new ephemeral key:
        replayed = SecureChannel(False, KEY)
        into = Pipe()
        into.queue.put(to_server.sent[0])
        replayed.handshake(Pipe().send, into.receive)
        with self.assertRaises(ChannelError):
            replayed.open(outer, sealed)

    def test_unique_keys(self) -> None:
        # nothing is ever encrypted the same way twice:
        for kwargs in ({"key": KEY}, {"password": b"hunter2"}):
            seen = set()
            for _ in range(3):
                client, server = connect(**kwargs)
                for channel in (client, server):
                    for _ in range(3):
                        seen.add(channel.seal(make_header(b"hello"), b"hello")[1])
            assert len(seen) == 18

    def verify_rejected(self, server: SecureChannel, outer: bytes, sealed: bytes, good: tuple[bytes, bytes]) -> None:
        with self.assertRaises(ChannelError):
            server.open(outer, sealed)
        # and the channel is unusable from there on, even with valid data:
        with self.assertRaises(RuntimeError):
            server.open(*good)

    def test_tampered_data(self) -> None:
        data = b"hello"
        client, server = connect(padding=16)
        outer, sealed = client.seal(make_header(data), data)
        for i in range(len(sealed)):
            client, server = connect(padding=16)
            outer, sealed = client.seal(make_header(data), data)
            modified = bytearray(sealed)
            modified[i] ^= 0x80
            self.verify_rejected(server, outer, bytes(modified), (outer, sealed))

    def test_tampered_header(self) -> None:
        for outer_args in (
            (FLAGS_RENCODEPLUS, 0, 0),
            (FLAGS_CIPHER | FLAGS_RENCODEPLUS, 0, 0),
            (0, 0, 0),
            (FLAGS_CIPHER, 0x11, 0),
            (FLAGS_CIPHER, 0, 1),
        ):
            client, server = connect()
            outer, sealed = client.seal(make_header(b"hello"), b"hello")
            self.verify_rejected(server, pack_header(*outer_args, len(sealed)), sealed, (outer, sealed))

    def test_truncated(self) -> None:
        for size in (0, 1, HEADER_SIZE, TAG_SIZE, HEADER_SIZE + TAG_SIZE, 200):
            client, server = connect()
            outer, sealed = client.seal(make_header(b"hello"), b"hello")
            self.verify_rejected(server, pack_header(FLAGS_CIPHER, 0, 0, size), sealed[:size], (outer, sealed))
            client, server = connect()
            outer, sealed = client.seal(make_header(b"hello"), b"hello")
            self.verify_rejected(server, outer, sealed[:size], (outer, sealed))

    def test_replayed(self) -> None:
        client, server = connect()
        first = client.seal(make_header(b"first"), b"first")
        assert server.open(*first)[1] == b"first"
        second = client.seal(make_header(b"second"), b"second")
        self.verify_rejected(server, *first, second)

    def test_reordered(self) -> None:
        client, server = connect()
        first = client.seal(make_header(b"first"), b"first")
        second = client.seal(make_header(b"second"), b"second")
        self.verify_rejected(server, *second, first)

    def test_reflected(self) -> None:
        client = connect()[0]
        first = client.seal(make_header(b"first"), b"first")
        self.verify_rejected(client, *first, first)

    def test_invalid_inner_size(self) -> None:
        # only a peer that has the key could do this:
        client, server = connect(padding=0)
        bad = client.seal(pack_header(FLAGS_RENCODEPLUS, 0, 0, 6), b"hello")
        self.verify_rejected(server, *bad, bad)

    def test_rekey(self) -> None:
        with patch.object(secure_channel, "REKEY_MESSAGES", 3):
            client, server = connect()
            ciphers = {id(client.sender.cipher.aead)}
            keep = [client.sender.cipher.aead]
            for i in range(10):
                self.roundtrip(client, server, b"message %i" % i)
                keep.append(client.sender.cipher.aead)
                ciphers.add(id(client.sender.cipher.aead))
                # the other direction is independent:
                if i % 3 == 0:
                    self.roundtrip(server, client, b"reply %i" % i)
            assert len(ciphers) == 4, f"found {len(ciphers)} different ciphers"
        with patch.object(secure_channel, "REKEY_BYTES", 1000):
            client, server = connect()
            before = client.sender.cipher.aead
            self.roundtrip(client, server, b"x" * 2000)
            assert client.sender.cipher.aead is before
            self.roundtrip(client, server, b"x" * 2000)
            assert client.sender.cipher.aead is not before


def main() -> None:
    unittest.main()


if __name__ == "__main__":
    main()
