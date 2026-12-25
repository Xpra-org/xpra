#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import struct
import threading
import unittest
from inspect import signature
from unittest.mock import patch

from xpra.net.websockets.common import OPCODE
from xpra.net.websockets.header import encode_hybi_header
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.net.websockets.protocol import WebSocketProtocol, ClosePhase, MAX_SMALL_FRAMES


def frame(opcode, payload=b"", fin=True):
    return encode_hybi_header(opcode, len(payload), fin=fin) + payload


def protocol():
    p = object.__new__(WebSocketProtocol)
    p.ws_data = bytearray()
    p.ws_payload = bytearray()
    p.ws_xpra_data = []
    p.ws_payload_opcode = 0
    p.ws_mask = False
    p.ws_small_frames = 0
    p.ws_small_frames_packet = 0
    p.input_packetcount = 1
    p.max_packet_size = 1024
    p._closed = False
    p._conn = "test"
    p.secure_channel = None
    p._threading_lock = threading.RLock()
    p._write_lock = threading.Lock()
    p._close_phase = ClosePhase.OPEN
    p._close_message = ""
    p.writes = []
    p.losses = []

    def raw_write(*args, **kwargs):
        # bind the arguments the way the real `raw_write` would receive them:
        bound = signature(SocketProtocol.raw_write).bind(p, *args, **kwargs).arguments
        p.writes.append((bound.get("packet_type", ""), bound["items"]))

    p.raw_write = raw_write

    def close():
        p._closed = True
        p.losses.append(p._close_message)

    p.close = close
    p.idle_add = lambda fn: fn()
    p._queue_close = lambda data: p.writes.append(("ws-close", (data,)))
    return p


class WebSocketProtocolTest(unittest.TestCase):

    def test_binary_text_and_partial_frames(self):
        p = protocol()
        binary = frame(OPCODE.BINARY, b"binary")
        p.parse_ws_frame(binary[:3])
        self.assertEqual(p.ws_data, binary[:3])
        p.parse_ws_frame(binary[3:] + frame(OPCODE.TEXT, b"text"))
        self.assertEqual(p.ws_xpra_data, [b"binary", b"text"])
        self.assertEqual(p.ws_data, b"")

    def test_partial_frame_is_not_copied(self):
        # the data we have not parsed yet is appended to, not copied again on every read:
        p = protocol()
        data = frame(OPCODE.BINARY, bytes(range(256)) * 4)
        buffer = p.ws_data
        for i in range(0, len(data) - 1, 100):
            p.parse_ws_frame(memoryview(data)[i:min(i + 100, len(data) - 1)])
            self.assertIs(p.ws_data, buffer)
        self.assertEqual(p.ws_xpra_data, [])
        p.parse_ws_frame(data[-1:])
        self.assertEqual(p.ws_xpra_data, [bytes(range(256)) * 4])
        self.assertEqual(p.ws_data, b"")

    def test_many_frames_in_one_read(self):
        p = protocol()
        last = frame(OPCODE.BINARY, b"last")
        p.parse_ws_frame(b"".join(frame(OPCODE.BINARY, b"%8i" % i) for i in range(1000)) + last[:3])
        self.assertEqual(p.ws_xpra_data, [b"%8i" % i for i in range(1000)])
        self.assertEqual(p.ws_data, last[:3])
        p.parse_ws_frame(last[3:])
        self.assertEqual(p.ws_xpra_data[-1], b"last")
        self.assertEqual(p.ws_data, b"")

    def test_fragmentation(self):
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.BINARY, b"first", fin=False))
        self.assertEqual(p.ws_payload_opcode, OPCODE.BINARY)
        p.parse_ws_frame(frame(OPCODE.CONTINUE, b"second"))
        self.assertEqual(p.ws_xpra_data, [b"firstsecond"])
        self.assertEqual(p.ws_payload, b"")
        with self.assertRaisesRegex(ValueError, "no fragmented message to continue"):
            protocol().parse_ws_frame(frame(OPCODE.CONTINUE, b"orphan"))
        # the previous message is complete, there is nothing left to continue:
        with self.assertRaises(ValueError):
            p.parse_ws_frame(frame(OPCODE.CONTINUE, b"third"))

    def test_fragments_are_joined_as_they_arrive(self):
        # empty fragments must not pile up, each continuation frame would add them all up again:
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.BINARY, b"a" * 8, fin=False))
        p.parse_ws_frame(frame(OPCODE.CONTINUE, fin=False) * 5 + frame(OPCODE.CONTINUE, b"b" * 8, fin=False))
        self.assertEqual(p.ws_payload, b"a" * 8 + b"b" * 8)
        p.parse_ws_frame(frame(OPCODE.CONTINUE, b"c" * 8))
        self.assertEqual(p.ws_xpra_data, [b"a" * 8 + b"b" * 8 + b"c" * 8])
        # the first fragment can be empty:
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.BINARY, fin=False) + frame(OPCODE.CONTINUE, b"data"))
        self.assertEqual(p.ws_xpra_data, [b"data"])

    def test_control_frames_between_fragments(self):
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.BINARY, b"first", fin=False) + frame(OPCODE.PING, b"hello"))
        self.assertEqual(p.writes[0][1][0], frame(OPCODE.PONG, b"hello"))
        p.parse_ws_frame(frame(OPCODE.PONG, b"pong") + frame(OPCODE.CONTINUE, b"second", fin=False))
        p.parse_ws_frame(frame(OPCODE.CONTINUE, b"third"))
        self.assertEqual(p.ws_xpra_data, [b"firstsecondthird"])
        self.assertEqual(p.ws_payload_opcode, 0)
        p.ws_xpra_data.clear()
        p.parse_ws_frame(frame(OPCODE.TEXT, b"partial", fin=False))
        p.parse_ws_frame(frame(OPCODE.CLOSE, struct.pack("!H", 1001) + b"going away"))
        p._close_written()
        self.assertEqual(p.losses, ["code 1001: going away"])

    def test_invalid_fragment_sequences(self):
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.TEXT, b"partial", fin=False))
        with self.assertRaises(ValueError):
            p.parse_ws_frame(frame(OPCODE.BINARY, b"wrong"))
        with self.assertRaises(ValueError):
            protocol().parse_ws_frame(frame(OPCODE.PING, b"ping", fin=False))

    def test_ping_and_close(self):
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.PING, b"hello"))
        self.assertEqual(p.writes[0][0], "ws-ping")
        self.assertEqual(p.writes[0][1][0], frame(OPCODE.PONG, b"hello"))
        p.parse_ws_frame(frame(OPCODE.CLOSE, struct.pack("!H", 1001) + b"going away"))
        self.assertEqual(p.losses, [])
        self.assertEqual(p.writes[1][1][0], frame(OPCODE.CLOSE, struct.pack("!H", 1001)))
        p._close_written()
        self.assertEqual(p.losses, ["code 1001: going away"])
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.CLOSE, b""))
        self.assertEqual(p.writes[0][1][0], frame(OPCODE.CLOSE))
        # the protocol has been cleaned up, there is no one to reply to:
        p = protocol()
        p._write_lock = None
        p.parse_ws_frame(frame(OPCODE.PING, b"hello"))
        self.assertEqual(p.writes, [])

    def test_empty_pong_unknown_and_invalid_close(self):
        p = protocol()
        p.input_packetcount = 0
        p.parse_ws_frame(b"\r\n" + frame(OPCODE.BINARY) + frame(OPCODE.PONG, b"pong") + frame(3, b"unknown"))
        self.assertEqual(p.ws_xpra_data, [])
        p.parse_ws_frame(frame(OPCODE.CLOSE, struct.pack("!H", 1002) + b"\xff"))
        self.assertEqual(p.writes[0][1][0], frame(OPCODE.CLOSE, struct.pack("!H", 1007)))

    def test_empty_frames_are_not_logged(self):
        # a peer must not be able to make us log a warning for every 2 bytes it sends:
        p = protocol()
        with patch("xpra.net.websockets.protocol.log") as log:
            p.parse_ws_frame(frame(OPCODE.BINARY) * MAX_SMALL_FRAMES)
        log.warn.assert_not_called()
        self.assertEqual(p.ws_xpra_data, [])

    def test_small_frames_limit(self):
        # control frames and data frames too small to hold an xpra packet header:
        for small in (frame(OPCODE.BINARY), frame(OPCODE.BINARY, b"x" * 7), frame(OPCODE.PONG)):
            p = protocol()
            p.parse_ws_frame(small * MAX_SMALL_FRAMES)
            with self.assertRaises(ValueError):
                p.parse_ws_frame(small)
        # sending them slowly does not help:
        p = protocol()
        for _ in range(MAX_SMALL_FRAMES):
            p.parse_ws_frame(frame(OPCODE.PING))
        with self.assertRaises(ValueError):
            p.parse_ws_frame(frame(OPCODE.PING))
        # nor does sending data frames in between:
        p = protocol()
        with self.assertRaises(ValueError):
            p.parse_ws_frame((frame(OPCODE.PONG) * (MAX_SMALL_FRAMES // 2) + frame(OPCODE.BINARY, b"x" * 8)) * 3)

    def test_initial_small_frame_budget(self):
        p = protocol()
        p.input_packetcount = 0
        with patch("xpra.net.websockets.protocol.MAX_SMALL_FRAMES", 2):
            p.parse_ws_frame(frame(OPCODE.PING))
            p.parse_ws_frame(frame(OPCODE.PING))
            self.assertEqual(len(p.writes), 2)
            with self.assertRaisesRegex(ValueError, "too many small websocket frames"):
                p.parse_ws_frame(frame(OPCODE.PING))
        self.assertEqual(len(p.writes), 2)
        self.assertEqual(p.ws_xpra_data, [])

    def test_partial_small_frame_counted_once(self):
        p = protocol()
        data = frame(OPCODE.PING, b"x" * 125)
        for i in range(len(data)):
            p.parse_ws_frame(data[i:i + 1])
        self.assertEqual(p.ws_small_frames, 1)
        self.assertEqual(len(p.writes), 1)

    def test_small_frames_limit_is_per_packet(self):
        p = protocol()
        for _ in range(100):
            p.parse_ws_frame(frame(OPCODE.PONG) * MAX_SMALL_FRAMES)
            # as if the read loop had received a packet:
            p.input_packetcount += 1
        # frames that can hold an xpra packet header are not counted:
        p.parse_ws_frame(frame(OPCODE.BINARY, b"x" * 8) * 1000)
        self.assertEqual(len(p.ws_xpra_data), 1000)

    def test_frame_size_limit(self):
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.BINARY, b"x" * 1024))
        self.assertEqual(p.ws_xpra_data, [b"x" * 1024])
        # rejected as soon as the header is received, without waiting for the payload:
        for size in (1025, 2 ** 62):
            with self.assertRaises(ValueError):
                protocol().parse_ws_frame(encode_hybi_header(OPCODE.BINARY, size))
        p = protocol()
        header = encode_hybi_header(OPCODE.BINARY, 2 ** 20)
        p.parse_ws_frame(header[:1])
        with self.assertRaises(ValueError):
            p.parse_ws_frame(header[1:] + b"x" * 100)

    def test_frame_size_is_checked_before_payload_decode(self):
        p = protocol()
        header = encode_hybi_header(OPCODE.BINARY, p.max_packet_size + 1)
        p.parse_ws_frame(header[:1])
        with patch("xpra.net.websockets.protocol.decode_hybi") as decode, \
                self.assertRaisesRegex(ValueError, "exceeds the .* bytes limit"):
            p.parse_ws_frame(header[1:])
        decode.assert_not_called()
        self.assertEqual(p.ws_xpra_data, [])

    def test_fragmented_message_size_limit(self):
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.BINARY, b"a" * 512, fin=False))
        p.parse_ws_frame(frame(OPCODE.CONTINUE, b"b" * 512))
        self.assertEqual(p.ws_xpra_data, [b"a" * 512 + b"b" * 512])
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.BINARY, b"a" * 1000, fin=False))
        with self.assertRaises(ValueError):
            p.parse_ws_frame(encode_hybi_header(OPCODE.CONTINUE, 100, fin=False))

    def test_control_frame_limits(self):
        p = protocol()
        p.parse_ws_frame(frame(OPCODE.PING, b"p" * 125))
        self.assertEqual(p.writes[0][1][0], frame(OPCODE.PONG, b"p" * 125))
        for opcode in (OPCODE.PING, OPCODE.PONG, OPCODE.CLOSE):
            with self.assertRaises(ValueError):
                protocol().parse_ws_frame(encode_hybi_header(opcode, 126))
            with self.assertRaises(ValueError):
                protocol().parse_ws_frame(frame(opcode, b"\x03\xe8", fin=False))

    def test_frame_header_masking(self):
        p = protocol()
        self.assertEqual(p.make_wsframe_header("test", [b"abcd"]), encode_hybi_header(OPCODE.BINARY, 4))
        items = [b"abcd", b"efgh"]
        p.ws_mask = True
        with patch("xpra.net.websockets.protocol.os.urandom", return_value=b"1234"):
            header = p.make_wsframe_header("test", items)
        self.assertTrue(header[1] & 0x80)
        self.assertEqual(header[-4:], b"1234")
        self.assertNotEqual(items, [b"abcd", b"efgh"])

    def test_frame_masking_unaligned_items(self):
        # the mask applies to the whole payload, even when the items are not 32-bit aligned:
        from xpra.net.websockets.header import decode_hybi
        p = protocol()
        p.ws_mask = True
        for sizes in ((8, 5, 13), (1, 2, 3, 4), (3, 1), (7, 100, 9)):
            items = [bytes((size + i) & 0xff for i in range(size)) for size in sizes]
            payload = b"".join(items)
            header = p.make_wsframe_header("test", items)
            parsed = decode_hybi(header + b"".join(bytes(item) for item in items))
            self.assertIsNotNone(parsed)
            self.assertEqual(bytes(parsed[1]), payload, f"for item sizes {sizes}")


if __name__ == "__main__":
    unittest.main()
