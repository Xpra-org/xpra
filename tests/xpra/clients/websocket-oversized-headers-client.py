#!/usr/bin/env python3
# Usage: python3 websocket-oversized-headers-client.py HOST PORT [HEADER_COUNT] [VALUE_BYTES]

import base64
import os
import socket
import sys


def read_headers(sock: socket.socket) -> bytes:
    response = bytearray()
    while b"\r\n\r\n" not in response:
        data = sock.recv(4096)
        if not data:
            break
        response += data
        if len(response) > 64 * 1024:
            raise ValueError("HTTP response headers are too large")
    return bytes(response)


def main() -> int:
    if not 3 <= len(sys.argv) <= 5:
        print(f"Usage: {sys.argv[0]} HOST PORT [HEADER_COUNT] [VALUE_BYTES]", file=sys.stderr)
        return 2
    host = sys.argv[1]
    port = int(sys.argv[2])
    header_count = int(sys.argv[3]) if len(sys.argv) >= 4 else 20
    value_bytes = int(sys.argv[4]) if len(sys.argv) == 5 else 4000
    if not 1 <= header_count <= 90:
        raise ValueError("HEADER_COUNT must be between 1 and 90")
    if not 1 <= value_bytes <= 65000:
        raise ValueError("VALUE_BYTES must be between 1 and 65000")

    key = base64.b64encode(os.urandom(16))
    lines = [
        b"GET / HTTP/1.1",
        b"Host: " + host.encode("ascii") + b":" + str(port).encode(),
        b"Upgrade: websocket",
        b"Connection: Upgrade",
        b"Sec-WebSocket-Key: " + key,
        b"Sec-WebSocket-Version: 13",
        b"Sec-WebSocket-Protocol: binary",
    ]
    lines += [f"X-Pad-{i}: ".encode() + b"a" * value_bytes for i in range(header_count)]
    request = b"\r\n".join((*lines, b"", b""))
    print(f"Sending {header_count} padding headers of {value_bytes:,} bytes ({len(request):,} bytes total)")

    try:
        with socket.create_connection((host, port), timeout=10) as sock:
            sock.settimeout(10)
            sock.sendall(request)
            response = read_headers(sock)
    except (BrokenPipeError, ConnectionResetError) as e:
        print(f"Server rejected the oversized HTTP headers: {e}")
        return 0
    except socket.timeout:
        print("Server did not reject the oversized HTTP headers before the timeout (vulnerable)")
        return 1

    status_line = response.split(b"\r\n", 1)[0]
    status = status_line.split(b" ", 2)
    if len(status) >= 2 and status[0].startswith(b"HTTP/") and status[1] == b"431":
        print(f"Server rejected the oversized HTTP headers: {status_line.decode('latin1')}")
        return 0
    if len(status) >= 2 and status[0].startswith(b"HTTP/") and status[1] == b"101":
        print("Server accepted the oversized HTTP headers and upgraded the connection (vulnerable)")
        return 1
    if not status_line:
        print("Server closed the connection after receiving the oversized HTTP headers")
        return 0
    print(f"Unexpected response: {status_line.decode('latin1')}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
