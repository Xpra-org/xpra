#!/usr/bin/env python3
# Usage: python3 fake-yaml-server.py HOST PORT [TEST]
# Connect with: xpra attach tcp://HOST:PORT --packet-encoders=yaml

import argparse
import socket
import struct
import sys
import time
import zlib

import yaml


FLAGS_YAML = 0x04
FLAGS_FLUSH = 0x08
MAX_PACKET_SIZE = 16 * 1024 * 1024


def png_claiming(width: int, height: int) -> bytes:
    """Return a tiny PNG whose IHDR claims the supplied dimensions."""

    def chunk(name: bytes, data: bytes) -> bytes:
        body = name + data
        return struct.pack("!I", len(data)) + body + struct.pack("!I", zlib.crc32(body))

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 0, 0, 0, 0)
    # One filter byte and one grayscale pixel: enough data for a 1x1 image, but
    # deliberately nowhere near enough for the dimensions claimed in IHDR.
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\0\0")) + chunk(b"IEND", b"")


ICON_PNG = png_claiming(1025, 1024)
WINDOW_ICON_PNG = png_claiming(8193, 8192)


def notification_packet(icon=(), hints=None) -> list:
    packet = [
        "notification-show", "fake-yaml-server", 1, "Image limit test", 0, "",
        "Oversized image test", "The oversized image in this notification should be discarded.", 10000, icon,
    ]
    if hints is not None:
        packet += [[], hints]
    return packet


TEST_PACKETS = {
    "cursor": [["cursor-data", "png", 1, 1, 0, 0, 1, ICON_PNG, "oversized PNG"]],
    "window-icon": [["window-icon", 1, 1, 1, "png", WINDOW_ICON_PNG]],
    "notification-icon": [notification_packet(["png", 1, 1, ICON_PNG])],
    "notification-app-icon": [notification_packet(hints={"app-icon-data": ["png", 1, 1, ICON_PNG]})],
    "notification-image": [notification_packet(hints={"image-data": ["png", 1, 1, ICON_PNG]})],
}
TEST_PACKETS["all"] = [packet for name, packets in TEST_PACKETS.items() for packet in packets if name != "all"]


def frame(packet) -> bytes:
    payload = yaml.safe_dump(packet).encode("utf-8")
    return struct.pack("!BBBBL", ord("P"), FLAGS_YAML | FLAGS_FLUSH, 0, 0, len(payload)) + payload


def read_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("client disconnected")
        data += chunk
    return bytes(data)


def read_packet(sock: socket.socket):
    header = read_exact(sock, 8)
    magic, flags, level, index, size = struct.unpack("!BBBBL", header)
    if magic != ord("P"):
        raise ValueError(f"invalid Xpra packet header: {header!r}")
    if not flags & FLAGS_YAML:
        raise ValueError("client did not use YAML; connect with --packet-encoders=yaml")
    if level or index:
        raise ValueError(f"compressed or chunked hello packet is not supported: level={level}, index={index}")
    if size > MAX_PACKET_SIZE:
        raise ValueError(f"hello packet is too large: {size:,} bytes")
    return yaml.safe_load(read_exact(sock, size))


def hello_packet() -> list:
    return ["hello", {
        "version": "7.0",
        "protocol-version": [7, 0],
        "encoders": ["yaml"],
        "chunks": False,
        "display": {
            "name": ":0",
            "desktop_size": [1024, 768],
            "max_desktop_size": [1024, 768],
            "actual_desktop_size": [1024, 768],
        },
        "windows": True,
        "cursor": {"enabled": True},
        "notification": True,
        "encodings": ["png", "rgb32"],
        "encodings.core": ["png", "rgb32"],
    }]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="minimal YAML Xpra server for oversized image packet tests")
    parser.add_argument("host", help="address to listen on")
    parser.add_argument("port", type=int, help="TCP port to listen on (0 chooses a free port)")
    parser.add_argument("test", nargs="?", default="all", choices=tuple(TEST_PACKETS), help="test case to send (default: all)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((args.host, args.port))
        listener.listen(1)
        port = listener.getsockname()[1]
        print(f"Listening on {args.host}:{port} for the {args.test!r} test", flush=True)
        print(f"Connect with: xpra attach tcp://{args.host}:{port} --packet-encoders=yaml", flush=True)
        with listener.accept()[0] as sock:
            sock.settimeout(10)
            packet = read_packet(sock)
            if not isinstance(packet, list) or len(packet) != 2 or packet[0] != "hello" or not isinstance(packet[1], dict):
                raise ValueError(f"expected a hello packet, got {packet!r}")
            sock.sendall(frame(hello_packet()))
            # Give the UI thread time to process the hello and install its
            # authenticated packet handlers before these packets arrive.
            time.sleep(1)
            packets = TEST_PACKETS[args.test]
            for packet in packets:
                print(f"Sending {packet[0]!r}")
                sock.sendall(frame(packet))
            print(f"Sent {len(packets)} test packet(s); ignoring client packets (Ctrl-C to stop)")
            sock.settimeout(None)
            try:
                while sock.recv(65536):
                    pass
            except (BrokenPipeError, ConnectionResetError):
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
