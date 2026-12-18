#!/usr/bin/env python3
"""Open an Xpra HTTP/3 session without sending an Xpra hello packet.

Requires aioquic. For a server using a self-signed certificate, for example:
    python3 tests/xpra/clients/quic-client.py 127.0.0.1 14500 --insecure

The server should close the idle session after its accept timeout. To reproduce
#5224, compare the server's parse thread count before and after the timeout:
older servers leave a parse thread blocked even after closing the session.
Use --help for transport, path and timeout options.
"""

import argparse
import asyncio
import ssl

from aioquic.asyncio import QuicConnectionProtocol, connect
from aioquic.h3.connection import H3_ALPN, H3Connection
from aioquic.h3.events import DataReceived, HeadersReceived
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.events import ConnectionTerminated


class Http3Client(QuicConnectionProtocol):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.http = H3Connection(self._quic, enable_webtransport=True)
        self.stream_id = None
        self.response = asyncio.get_running_loop().create_future()
        self.ended = asyncio.get_running_loop().create_future()

    def open_session(self, host, port, path, transport):
        self.stream_id = self._quic.get_next_available_stream_id()
        authority = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        headers = [
            (b":method", b"CONNECT"),
            (b":scheme", b"https"),
            (b":authority", authority.encode("ascii")),
            (b":path", path.encode("ascii")),
            (b":protocol", transport.encode("ascii")),
        ]
        if transport == "websocket":
            headers += [(b"sec-websocket-version", b"13"), (b"sec-websocket-protocol", b"xpra")]
        self.http.send_headers(self.stream_id, headers, end_stream=False)
        self.transmit()

    def quic_event_received(self, event):
        if isinstance(event, ConnectionTerminated):
            if not self.response.done():
                self.response.set_exception(ConnectionError(f"QUIC connection closed: {event}"))
            if not self.ended.done():
                self.ended.set_result(f"QUIC connection closed: {event}")
            return
        for http_event in self.http.handle_event(event):
            if getattr(http_event, "stream_id", None) != self.stream_id:
                continue
            if isinstance(http_event, HeadersReceived) and not self.response.done():
                self.response.set_result(dict(http_event.headers))
            if isinstance(http_event, DataReceived) and http_event.data:
                print(f"received {len(http_event.data)} bytes: {http_event.data.hex()}")
            if getattr(http_event, "stream_ended", False) and not self.ended.done():
                self.ended.set_result("HTTP/3 stream ended")


async def run(args):
    config = QuicConfiguration(is_client=True, alpn_protocols=H3_ALPN, max_datagram_frame_size=65536)
    if args.insecure:
        config.verify_mode = ssl.CERT_NONE
    async with connect(args.host, args.port, configuration=config, create_protocol=Http3Client) as client:
        client.open_session(args.host, args.port, args.path, args.transport)
        headers = await asyncio.wait_for(client.response, args.timeout)
        print(f"response headers: {headers}")
        if headers.get(b":status") != b"200":
            raise RuntimeError("session was rejected")
        print("Session open; waiting for the server to close it without sending a hello packet.")
        try:
            print(await asyncio.wait_for(client.ended, args.timeout))
        except asyncio.TimeoutError:
            print("Session still open after timeout; increase --timeout to allow for the server's accept timeout.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("host")
    parser.add_argument("port", type=int)
    parser.add_argument("--transport", choices=("websocket", "webtransport"), default="websocket")
    parser.add_argument("--path", default="/")
    parser.add_argument("--timeout", type=float, default=60, help="seconds to wait for each server response (default: 60)")
    parser.add_argument("--insecure", action="store_true", help="disable TLS certificate verification")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
