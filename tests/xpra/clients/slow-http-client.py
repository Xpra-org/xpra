#!/usr/bin/env python3
# Usage: python3 slow-http-client.py HOST PORT [INTERVAL] [DURATION]

import select
import socket
import sys
import time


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

    sent = 0
    with socket.create_connection((host, port), timeout=10) as sock:
        start = time.monotonic()
        request = b"GET /"
        sock.sendall(request)
        sent += len(request)
        while time.monotonic() - start < duration:
            time.sleep(interval)
            try:
                # Keep the request line incomplete while ensuring that every socket
                # read receives data well within the server's per-read timeout.
                sock.sendall(b"a")
                sent += 1
                if select.select((sock,), (), (), 0)[0] and not sock.recv(1, socket.MSG_PEEK):
                    elapsed = time.monotonic() - start
                    print(f"Server closed the incomplete request after {elapsed:.1f} seconds ({sent} bytes sent)")
                    return 0
            except OSError as e:
                elapsed = time.monotonic() - start
                print(f"Server closed the incomplete request after {elapsed:.1f} seconds ({sent} bytes sent): {e}")
                return 0

    print(f"Server kept the incomplete request open for {duration:.1f} seconds ({sent} bytes sent)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
