#!/usr/bin/env python3
"""Serve one window and draw the JPEG from the dimension-overflow reproducer.

Usage: python3 tests/xpra/clients/fake-jpeg-overflow-server.py 127.0.0.1 10000
Connect with: xpra attach tcp://127.0.0.1:10000 --packet-encoders=yaml

An affected client may crash while decoding the JPEG. Use a disposable client.
"""

import argparse
import socket
import struct
import sys
import time
import zlib
from pathlib import Path

import yaml


FLAGS_YAML = 0x04
FLAGS_FLUSH = 0x08
MAX_PACKET_SIZE = 16 * 1024 * 1024
LZ4_FLAG = 0x10
JPEG_FILE = Path(__file__).resolve().parents[1] / "codecs" / "jpeg_dimension_overflow.jpg"


def frame(packet: list) -> bytes:
    payload = yaml.safe_dump(packet).encode("utf-8")
    return struct.pack("!BBBBL", ord("P"), FLAGS_YAML | FLAGS_FLUSH, 0, 0, len(payload)) + payload


def read_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("client disconnected")
        data.extend(chunk)
    return bytes(data)


def read_packet(sock: socket.socket) -> list:
    header = read_exact(sock, 8)
    magic, flags, level, index, size = struct.unpack("!BBBBL", header)
    if magic != ord("P") or not flags & FLAGS_YAML or index or size > MAX_PACKET_SIZE:
        raise ValueError(f"unsupported hello packet header: {header!r}")
    payload = read_exact(sock, size)
    if level:
        if level & 0xF0 == LZ4_FLAG:
            from lz4.block import decompress

            declared_size = struct.unpack_from("<I", payload)[0]
            if declared_size > MAX_PACKET_SIZE:
                raise ValueError(f"decompressed hello is too large: {declared_size:,} bytes")
            payload = decompress(payload)
        elif level & 0xF0 == 0:
            payload = zlib.decompress(payload)
        else:
            raise ValueError(f"unsupported hello compression: {level:#x}")
        if len(payload) > MAX_PACKET_SIZE:
            raise ValueError(f"decompressed hello is too large: {len(payload):,} bytes")
    packet = yaml.safe_load(payload)
    if not isinstance(packet, list):
        raise ValueError(f"expected a list packet, got {type(packet).__name__}")
    return packet


def hello_packet(protocol_version: tuple[int, ...]) -> list:
    major = protocol_version[0]
    return ["hello", {
        "version": f"{major}.0",
        "protocol-version": list(protocol_version),
        "encoders": ["yaml"],
        "chunks": False,
        "display": {
            "name": ":0",
            "desktop_size": [1024, 768],
            "max_desktop_size": [1024, 768],
            "actual_desktop_size": [1024, 768],
        },
        "windows": True,
        "encodings": ["jpeg"],
        "encodings.core": ["jpeg"],
    }]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="address to listen on")
    parser.add_argument("port", type=int, help="TCP port to listen on (0 chooses a free port)")
    args = parser.parse_args()
    jpeg = JPEG_FILE.read_bytes()
    if not jpeg.startswith(b"\xff\xd8"):
        raise ValueError(f"not a JPEG: {JPEG_FILE}")

    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((args.host, args.port))
        listener.listen(1)
        port = listener.getsockname()[1]
        print(f"Listening on {args.host}:{port}", flush=True)
        print(f"Connect with: xpra attach tcp://{args.host}:{port} --packet-encoders=yaml", flush=True)
        with listener.accept()[0] as sock:
            sock.settimeout(10)
            packet = read_packet(sock)
            if len(packet) != 2 or packet[0] != "hello" or not isinstance(packet[1], dict):
                raise ValueError(f"expected a hello packet, got {packet!r}")
            protocol_version = tuple(packet[1].get("protocol-version", (7, 0)))
            client_version = str(packet[1].get("version", "7.0"))
            modern = int(client_version.split(".", 1)[0]) >= 8
            create_type = "window-create" if modern else "new-window"
            draw_type = "window-draw" if modern else "draw"
            sock.sendall(frame(hello_packet(protocol_version)))
            # Let the client finish installing its UI packet handlers.
            time.sleep(1)
            sock.sendall(frame([create_type, 1, 0, 0, 1, 1, {"title": "JPEG dimension overflow"}, {}]))
            sock.sendall(frame([draw_type, 1, 0, 0, 1, 1, "jpeg", jpeg, 1, 0, {}]))
            print(f"Sent {create_type!r} and {draw_type!r} with {len(jpeg)} JPEG bytes", flush=True)
            sock.settimeout(None)
            try:
                while sock.recv(65536):
                    pass
            except (BrokenPipeError, ConnectionResetError):
                pass
            print("Client disconnected", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
