#!/usr/bin/env python3
# ABOUTME: Generates the seed corpus for the fuzz harnesses in this directory,
# ABOUTME: one sub-directory per harness, from valid packets produced by xpra's own encoders.

# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# https://github.com/Xpra-org/xpra/issues/5148

import os
import sys
import struct
from hashlib import sha1
from collections.abc import Iterable

from xpra.net import compression
from xpra.net.rencodeplus.rencodeplus import dumps
from xpra.net.protocol.header import pack_header, FLAGS_RENCODEPLUS, FLAGS_FLUSH
from xpra.net.websockets.header import encode_hybi_header
from xpra.net.websockets.common import OPCODE
from xpra.net.rfb.const import RFBAuth, RFBClientMessage, RFBVeNCrypt
from xpra.net.rdp.const import SecurityProtocol, RDPNegFailure
from xpra.net.rdp.protocol import (
    build_connection_request, build_connection_confirm,
    format_rdp_neg_rsp, format_rdp_neg_failure,
)

PACKETS = (
    ("hello", {"version": "6.5", "uuid": "0123456789abcdef", "encodings": ("rgb", "png", "jpeg")}),
    ("ping", 123456789, 0, ""),
    ("ping_echo", 123456789, 1, 2, 3, 4, "x"),
    ("disconnect", "timeout", "nothing received"),
    ("draw", 1, 0, 0, 64, 64, "rgb24", b"\0" * 64, 1, 256, {"compress": 1}),
    ("map-window", 1, -10, 20, 1920, 1080, {}),
    ("key-action", 1, "a", True, (), 97, "a", 38, 0),
    ("set-clipboard-enabled", False, ""),
    ("nested", [[[[1.5, -2, 2 ** 40, -2 ** 70, None, True]]]]),
)


def encoded_packets() -> Iterable[bytes]:
    for packet in PACKETS:
        yield dumps(packet)


def compressed(data: bytes) -> Iterable[tuple[int, bytes]]:
    for name in compression.get_enabled_compressors():
        if name == "none":
            continue
        level, cdata = compression.COMPRESSION[name].compress(data, 5)
        yield level, bytes(cdata)


def rencodeplus_seeds() -> Iterable[bytes]:
    yield from encoded_packets()


def decompress_seeds() -> Iterable[bytes]:
    # the first byte selects the decompressor, see `decompress_fuzzer.py`:
    algos = ("lz4", "brotli", "zstd")
    for data in encoded_packets():
        for name in compression.get_enabled_compressors():
            if name not in algos:
                continue
            _level, cdata = compression.COMPRESSION[name].compress(data, 5)
            yield bytes((algos.index(name), )) + bytes(cdata)


def datagram_seeds() -> Iterable[bytes]:
    for data in encoded_packets():
        yield pack_header(FLAGS_RENCODEPLUS, 0, 0, len(data)) + data
        for level, cdata in compressed(data):
            yield pack_header(FLAGS_RENCODEPLUS | FLAGS_FLUSH, level, 0, len(cdata)) + cdata


def header_seeds() -> Iterable[bytes]:
    # the first bytes are consumed as `index` and `max_data_size`, see `packet_header_fuzzer.py`:
    for seed in datagram_seeds():
        yield b"\0" + struct.pack("<I", 2 ** 16) + b"junk" + seed[:64]
    yield b"\1" + struct.pack("<I", 2 ** 20) + pack_header(0, 0, 1, 1024) + b"\0" * 16


def websocket_seeds() -> Iterable[bytes]:
    for seed in datagram_seeds():
        for mask in (False, True):
            header = encode_hybi_header(OPCODE.BINARY, len(seed), has_mask=mask)
            yield header + (b"\x12\x34\x56\x78" if mask else b"") + seed
    yield encode_hybi_header(OPCODE.PING, 0)
    yield encode_hybi_header(OPCODE.BINARY, 70000) + b"\0" * 70000


def http_request_seeds() -> Iterable[bytes]:
    yield b"GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
    yield b"HEAD /index.html?echo-headers HTTP/1.0\r\nAccept-Language: en-US\r\n\r\n"
    yield b"POST /Status HTTP/1.1\r\nHost: localhost\r\nContent-Length: 4\r\n\r\ntest"
    yield b"POST /Status HTTP/1.1\r\nContent-Length: " + b"9" * 5000 + b"\r\n\r\n"
    yield b"OPTIONS * HTTP/1.1\r\nHost: localhost\r\n\r\n"


def rfb_seeds() -> Iterable[bytes]:
    # the first byte selects the parser, see `rfb_fuzzer.py`:
    yield b"\0RFB 003.008\n"
    yield bytes((1, RFBAuth.NONE))
    yield b"\2\0\2"
    yield b"\3" + struct.pack(b"!I", RFBVeNCrypt.X509NONE)
    yield b"\4" + b"0123456789abcdef"
    yield b"\5\0"
    yield b"\6" + struct.pack(b"!BBHH", RFBClientMessage.PointerEvent, 0, 100, 200)
    yield b"\6" + struct.pack(b"!BBHii", RFBClientMessage.SetEncodings, 0, 2, 0, -223)
    text = b"clipboard text"
    yield b"\6" + struct.pack(b"!BBBBi", RFBClientMessage.ClientCutText, 0, 0, 0, len(text)) + text


def rdp_seeds() -> Iterable[bytes]:
    yield build_connection_request(SecurityProtocol.SSL | SecurityProtocol.HYBRID, b"mstshash=fuzzer")
    yield build_connection_confirm(format_rdp_neg_rsp(SecurityProtocol.SSL))
    yield build_connection_confirm(format_rdp_neg_failure(RDPNegFailure.SSL_REQUIRED_BY_SERVER))


def ssh_seeds() -> Iterable[bytes]:
    # the first byte selects the banner or binary packet parser, see `ssh_fuzzer.py`:
    yield b"\0SSH-2.0-OpenSSH_10.0\r\n"
    # packet length, padding length, SSH_MSG_KEXINIT and ten bytes of padding:
    yield b"\1" + struct.pack(b">IBB", 12, 10, 20) + b"\0" * 10


def image_geometry_seeds() -> Iterable[bytes]:
    for target in range(6):
        for width, height, src_stride, dst_stride, pixels in (
            (1, 1, 4, 4, b"\0" * 4),
            (2, 2, 8, 8, b"\xff" * 16),
            (9, 2, 2, 2, b"\x80\0" * 2),
            (1, 2, 2**32 - 4, 4, b"\0" * 4),
            (2**32 - 1, 1, 4, 4, b"\0" * 4),
        ):
            yield bytes((target,)) + struct.pack("<IIII", width, height, src_stride, dst_stride) + pixels
    yield b"\5" + struct.pack("<IIII", 8, 4, 12, 4) + b"\1"


def libva_parser_seeds():
    # the same frames that the codec self tests use:
    from xpra.codecs.checks import TEST_COMPRESSED_DATA
    for index, encoding in enumerate(("vp8", "vp9", "h264")):
        for samples in TEST_COMPRESSED_DATA[encoding].values():
            for frames in samples.values():
                yield bytes((index, )) + b"\xff\xfe\xfd\xfc".join(frame[0] for frame in frames)


SEEDS = {
    "rencodeplus_fuzzer": rencodeplus_seeds,
    "decompress_fuzzer": decompress_seeds,
    "packet_datagram_fuzzer": datagram_seeds,
    "packet_header_fuzzer": header_seeds,
    "websocket_header_fuzzer": websocket_seeds,
    "http_request_fuzzer": http_request_seeds,
    "rfb_fuzzer": rfb_seeds,
    "rdp_fuzzer": rdp_seeds,
    "ssh_fuzzer": ssh_seeds,
    "image_geometry_fuzzer": image_geometry_seeds,
    "libva_parser_fuzzer": libva_parser_seeds,
}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {argv[0]} OUTPUT_DIRECTORY")
        return 1
    compression.init_compressors("lz4", "brotli", "zstd")
    for name, seeds in SEEDS.items():
        dirname = os.path.join(argv[1], name)
        os.makedirs(dirname, exist_ok=True)
        count = 0
        for seed in seeds():
            with open(os.path.join(dirname, sha1(seed).hexdigest()), "wb") as f:
                f.write(seed)
            count += 1
        print(f"{name}: {count} seeds")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
