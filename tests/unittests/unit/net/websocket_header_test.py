#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2020 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.net.websockets.common import OPCODE
from xpra.net.websockets.header import (
    encode_hybi_header, decode_hybi_header, decode_hybi, close_packet, MAX_CONTROL_FRAME_SIZE,
)
from xpra.log import Logger

log = Logger("network")


class WebsocketHeaderTest(unittest.TestCase):

    def test_round_trip(self):
        def rt(opcode, payload, has_mask=False, fin=True):
            h = encode_hybi_header(opcode, len(payload), has_mask, fin)
            wsdata = h + payload
            ropcode, rpayload, rlen, rfin = decode_hybi(wsdata)
            assert opcode == ropcode
            assert rpayload == payload
            assert rlen > len(payload)
            assert fin == rfin
        for l in (0, 10, 125, 126, 65535, 65536):
            rt(0, b"\0"*l)

    def test_invalid_decode(self):
        for l in (0, 10, 125, 126, 65535, 65536):
            for has_mask in (True, False):
                payload = b"\0"*l
                h = encode_hybi_header(0, len(payload), has_mask, True)
                if has_mask:
                    wsdata = h + b"9"*4 + payload
                else:
                    wsdata = h + payload
                v = decode_hybi(wsdata)
                assert v
                v = decode_hybi(wsdata[:-1])
                assert v is None
                v = decode_hybi(wsdata[:int(has_mask)*4])
                assert v is None, "got %s" % (v,)
                if l>0:
                    for i in range(5):
                        v = decode_hybi(wsdata[:int(has_mask)*4+i])
                        assert v is None, "got %s" % (v,)

    def test_decode_header(self):
        header = encode_hybi_header(OPCODE.BINARY, 2 ** 40, fin=False)
        self.assertEqual(decode_hybi_header(header), (OPCODE.BINARY, False, False, 10, 2 ** 40))
        self.assertIsNone(decode_hybi_header(header[:-1]))
        self.assertIsNone(decode_hybi(header))

    def test_decode_at_offset(self):
        for has_mask in (False, True):
            for size in (0, 10, 126, 65536):
                header = encode_hybi_header(OPCODE.BINARY, size, has_mask)
                data = header + (b"1234" if has_mask else b"") + bytes(i & 0xff for i in range(size))
                opcode, payload, length, fin = decode_hybi(data)
                for prefix in (b"x", b"previous frames"):
                    buf = bytearray(prefix + data)
                    offset = len(prefix)
                    self.assertEqual(decode_hybi_header(buf, offset), decode_hybi_header(data))
                    ropcode, rpayload, rlength, rfin = decode_hybi(buf, offset)
                    self.assertEqual((ropcode, bytes(rpayload), rlength, rfin), (opcode, bytes(payload), length, fin))
                    self.assertIsNone(decode_hybi(buf[:-1], offset))
                    self.assertIsNone(decode_hybi_header(buf[:offset + 1], offset))

    def test_close_packet_size(self):
        for reason in ("", "short", "x" * 200, "\u00e9" * 100):
            opcode, payload, _, fin = decode_hybi(close_packet(1000, reason))
            self.assertEqual((opcode, fin), (OPCODE.CLOSE, True))
            self.assertLessEqual(len(payload), MAX_CONTROL_FRAME_SIZE)
            text = payload[2:].decode("utf-8")
            self.assertTrue(reason.startswith(text))

    def test_invalid_opcode(self):
        self.assertRaises(ValueError, encode_hybi_header, 0xFF, 0)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
