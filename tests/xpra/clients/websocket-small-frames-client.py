#!/usr/bin/env python3
# Usage: python3 websocket-small-frames-client.py HOST PORT [INTERVAL] [DURATION]

import base64
import hashlib
import os
import select
import socket
import sys
import time


def read_headers(sock: socket.socket) -> bytes:
    response = bytearray()
    while b"\r\n\r\n" not in response:
        data = sock.recv(4096)
        if not data:
            raise ConnectionError("server closed the connection during the WebSocket upgrade")
        response += data
        if len(response) > 64 * 1024:
            raise ValueError("WebSocket upgrade response headers are too large")
    return bytes(response)


def main() -> int:
    if not 3 <= len(sys.argv) <= 5:
        print(f"Usage: {sys.argv[0]} HOST PORT [INTERVAL] [DURATION]", file=sys.stderr)
        return 2
    host = sys.argv[1]
    port = int(sys.argv[2])
    interval = float(sys.argv[3]) if len(sys.argv) >= 4 else 1
    duration = float(sys.argv[4]) if len(sys.argv) >= 5 else 15
    if interval <= 0 or duration <= 0:
        raise ValueError("INTERVAL and DURATION must be greater than zero")

    key = base64.b64encode(os.urandom(16))
    request = b"\r\n".join((
        b"GET / HTTP/1.1",
        b"Host: " + host.encode("ascii") + b":" + str(port).encode(),
        b"Upgrade: websocket",
        b"Connection: Upgrade",
        b"Sec-WebSocket-Key: " + key,
        b"Sec-WebSocket-Version: 13",
        b"Sec-WebSocket-Protocol: binary",
        b"",
        b"",
    ))
    # An empty, masked PONG frame. Unsolicited PONG frames are allowed and do
    # not make the server send a response, but still cost a frame to parse.
    small_frame = b"\x8a\x80\0\0\0\0"

    sent = 0
    with socket.create_connection((host, port), timeout=10) as sock:
        sock.sendall(request)
        response = read_headers(sock)
        headers = response.split(b"\r\n\r\n", 1)[0].split(b"\r\n")
        if not headers or not headers[0].startswith(b"HTTP/1.1 101 "):
            raise ConnectionError(f"WebSocket upgrade failed: {headers[0].decode('latin1') if headers else 'empty response'}")
        expected = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        accept = next((line.split(b":", 1)[1].strip() for line in headers[1:] if line.lower().startswith(b"sec-websocket-accept:")), b"")
        if accept != expected:
            raise ConnectionError("WebSocket upgrade returned an invalid Sec-WebSocket-Accept header")

        start = time.monotonic()
        while time.monotonic() - start < duration:
            try:
                sock.sendall(small_frame)
                sent += 1
                if select.select((sock,), (), (), 0)[0] and not sock.recv(4096):
                    elapsed = time.monotonic() - start
                    print(f"Server closed the connection after {sent} small WebSocket frames in {elapsed:.1f} seconds")
                    return 0
            except OSError as e:
                elapsed = time.monotonic() - start
                print(f"Server closed the connection after {sent} small WebSocket frames in {elapsed:.1f} seconds: {e}")
                return 0
            time.sleep(interval)

    print(f"Server kept the connection open after {sent} small WebSocket frames in {duration:.1f} seconds")
    return 1


if __name__ == "__main__":
    sys.exit(main())
