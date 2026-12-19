#!/usr/bin/env python3
# Usage: python3 stalled-tls-handshake-client.py HOST PORT [DURATION]
#
# Connect to a TLS-enabled Xpra listener (ssl or wss) and start a TLS record
# without sending its body. Before c3a772b0b3458c36ae89481fc7f6c2679c86b21a,
# the server's handshake thread could wait forever for the remaining bytes.
# The fixed server closes the connection after XPRA_SSL_HANDSHAKE_TIMEOUT
# seconds (20 by default). Keep DURATION longer than that timeout.

import select
import socket
import sys
import time


INCOMPLETE_TLS_RECORD = b"\x16\x03\x01\x00\x20"


def main() -> int:
    if not 3 <= len(sys.argv) <= 4:
        print(f"Usage: {sys.argv[0]} HOST PORT [DURATION]", file=sys.stderr)
        return 2
    host = sys.argv[1]
    port = int(sys.argv[2])
    duration = float(sys.argv[3]) if len(sys.argv) == 4 else 25
    if duration <= 0:
        raise ValueError("DURATION must be greater than zero")

    with socket.create_connection((host, port), timeout=10) as sock:
        sock.sendall(INCOMPLETE_TLS_RECORD)
        start = time.monotonic()
        print(f"Sent an incomplete TLS handshake record; waiting up to {duration:g} seconds", flush=True)
        while (remaining := duration - (time.monotonic() - start)) > 0:
            if not select.select((sock,), (), (), remaining)[0]:
                break
            try:
                data = sock.recv(4096)
            except (BrokenPipeError, ConnectionResetError) as e:
                print(f"Server closed the incomplete TLS handshake after {time.monotonic() - start:.1f} seconds: {e}")
                return 0
            if not data:
                print(f"Server closed the incomplete TLS handshake after {time.monotonic() - start:.1f} seconds")
                return 0

    print(f"Server kept the incomplete TLS handshake open for {duration:g} seconds (vulnerable if this exceeds the configured timeout)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
