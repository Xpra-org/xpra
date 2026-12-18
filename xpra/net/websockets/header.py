# This file is part of Xpra.
# This file is based on websockify/websocket.py from the websockify project
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2011 Joel Martin
# Copyright (C) 2016 Pierre Ossman
# Licensed under LGPL version 3 (see docs/LICENSE.LGPL-3)

import os
import struct

from xpra.common import SizedBuffer
from xpra.net.websockets.common import OPCODE
from xpra.net.websockets.mask import hybi_mask, hybi_unmask


# RFC 6455 section 5.5:
MAX_CONTROL_FRAME_SIZE = 125


def close_packet(code: int | None = 1000, reason: str = "", *, masked=False) -> bytes:
    data = b"" if code is None else struct.pack("!H", code)
    if code is not None and reason:
        # control frames are limited to 125 bytes, including the 2 bytes code:
        encoded = reason.encode("utf-8")
        if len(encoded) > MAX_CONTROL_FRAME_SIZE - 2:
            encoded = encoded[:MAX_CONTROL_FRAME_SIZE - 2].decode("utf-8", "ignore").encode("utf-8")
        data += encoded
    return control_frame(OPCODE.CLOSE, data, masked=masked)


def control_frame(opcode: OPCODE, payload: bytes, *, masked=False) -> bytes:
    header = encode_hybi_header(opcode, len(payload), has_mask=masked)
    if masked:
        mask = os.urandom(4)
        return header + mask + (bytes(hybi_mask(mask, payload)) if payload else b"")
    return header + payload


def encode_hybi_header(opcode: OPCODE, payload_len: int, has_mask: bool = False, fin: bool = True) -> bytes:
    """ Encode a HyBi style WebSocket frame """
    if (opcode & 0x0f) != opcode:
        raise ValueError(f"invalid opcode {int(opcode):x}")
    mask_bit = 0x80 * has_mask
    b1 = opcode | (0x80 * fin)
    if payload_len <= 125:
        return struct.pack('>BB', b1, payload_len | mask_bit)
    if payload_len < 65536:
        return struct.pack('>BBH', b1, 126 | mask_bit, payload_len)
    return struct.pack('>BBQ', b1, 127 | mask_bit, payload_len)


def decode_hybi_header(buf: SizedBuffer, offset: int = 0) -> tuple[int, bool, bool, int, int] | None:
    """
    Decode the header of the HyBi style WebSocket frame found at `offset`:
    opcode, fin, masked, header length and payload length
    """
    blen = len(buf) - offset
    hlen = 2
    if blen < hlen:
        # log("decode_hybi_header() buffer too small: %i", blen)
        return None

    b1, b2 = struct.unpack_from(">BB", buf, offset)
    opcode = b1 & 0x0f
    fin = bool(b1 & 0x80)
    masked = bool(b2 & 0x80)
    if masked:
        hlen += 4
        if blen < hlen:
            # log("decode_hybi_header() buffer too small for mask: %i", blen)
            return None

    payload_len = b2 & 0x7f
    if payload_len == 126:
        hlen += 2
        if blen < hlen:
            # log("decode_hybi_header() buffer too small for 126 payload: %i", blen)
            return None
        payload_len = struct.unpack_from('>H', buf, offset + 2)[0]
    elif payload_len == 127:
        hlen += 8
        if blen < hlen:
            # log("decode_hybi_header() buffer too small for 127 payload: %i", blen)
            return None
        payload_len = struct.unpack_from('>Q', buf, offset + 2)[0]

    # log("decode_hybi_header() decoded header '%s': hlen=%i,
    #    payload_len=%i, buffer len=%i", binascii.hexlify(buf[:hlen]), hlen, payload_len, blen)
    return opcode, fin, masked, hlen, payload_len


def decode_hybi(buf: SizedBuffer, offset: int = 0) -> tuple[int, SizedBuffer, int, int] | None:
    """ Decode the HyBi style WebSocket frame found at `offset` """
    header = decode_hybi_header(buf, offset)
    if header is None:
        return None
    opcode, fin, masked, hlen, payload_len = header
    blen = len(buf) - offset
    length = hlen + payload_len
    if blen < length:
        # log("decode_hybi_header() buffer too small for payload: %i (needed %i)", blen, length)
        return None

    start = offset + hlen
    if masked:
        payload = hybi_unmask(buf, start - 4, payload_len)
    else:
        payload = buf[start:start + payload_len]
    # log("decode_hybi_header() payload_len=%i, hlen=%i,
    #    length=%i, fin=%s", payload_len, hlen, length, fin)
    return opcode, payload, length, fin
