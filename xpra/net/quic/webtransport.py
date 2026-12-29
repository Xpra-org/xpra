# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from queue import SimpleQueue
from typing import Any
from collections.abc import Callable

from aioquic.buffer import Buffer, BufferReadError
from aioquic.h3.connection import H3Connection
from aioquic.h3.events import (
    DatagramReceived,
    DataReceived,
    H3Event,
    WebTransportStreamDataReceived,
)
from aioquic.h3.exceptions import H3Error
from aioquic.quic.packet import QuicErrorCode

from xpra.net.aio.thread import get_threaded_loop
from xpra.net.common import pretty_socket
from xpra.net.quic.connection import XpraQuicConnection
from xpra.net.quic.common import SERVER_NAME, http_date
from xpra.log import Logger

log = Logger("quic")

# the capsule type used for closing a session:
CLOSE_WEBTRANSPORT_SESSION = 0x2843


class ServerWebTransportConnection(XpraQuicConnection):
    def __init__(self, connection: H3Connection, scope: dict, stream_id: int, transmit: Callable[[], None],
                 options: dict):
        super().__init__(connection, stream_id, transmit, *scope["client"], "webtransport", options=options)
        self.http_event_queue: SimpleQueue[DataReceived] = SimpleQueue()
        # self.read_datagram_queue = SimpleQueue()
        # incoming datagrams are ignored (see `http_event_received`):
        self.datagram = False
        self.scope = scope
        # the client's address, ie: for the `ratelimit` authentication module
        self.remote = scope["client"]
        # xpra clients send their packets on the session (`CONNECT`) stream,
        # browsers only send capsules there (RFC 9297) and open another stream for the packets:
        self.session_id = stream_id
        # unknown until some data is received:
        self.session_packets: bool | None = None
        # an incomplete capsule header, and how much of the current capsule's value is still to come:
        self.capsule_header = b""
        self.capsule_remaining = 0

    def __repr__(self):
        try:
            return f"QuicConnection({pretty_socket(self.endpoint)}, {self.stream_id})"
        except AttributeError:
            return f"WebTransportHandler<{self.stream_id}>"

    def http_event_received(self, event: H3Event) -> None:
        log("wt.http_event_received(%s) closed=%s, accepted=%s", event, self.closed, self.accepted)
        if self.closed:
            return
        if self.accepted:
            if isinstance(event, DatagramReceived):
                # self.read_datagram_queue.put(event.data)
                log("datagram ignored")
            elif isinstance(event, DataReceived):
                if self.session_packets is None and event.data:
                    # every xpra packet starts with "P":
                    self.session_packets = event.data.startswith(b"P")
                if self.session_packets:
                    self.read_queue.put(event.data)
                else:
                    self.capsule_data_received(event.data)
            elif isinstance(event, WebTransportStreamDataReceived):
                if event.stream_id != self.stream_id:
                    log(f"switching to stream_id={event.stream_id}")
                    self.stream_id = event.stream_id
                self.read_queue.put(event.data)
        else:
            self.accepted = True
            self.send_accept()
            self.transmit()

    def capsule_data_received(self, data: bytes) -> None:
        # the values are skipped, so at most one header is kept: less than 16 bytes
        buf = Buffer(data=self.capsule_header + data)
        self.capsule_header = b""
        while not buf.eof():
            pos = buf.tell()
            if self.capsule_remaining:
                skip = min(self.capsule_remaining, buf.capacity - pos)
                self.capsule_remaining -= skip
                buf.seek(pos + skip)
                continue
            try:
                capsule_type = buf.pull_uint_var()
                self.capsule_remaining = buf.pull_uint_var()
            except BufferReadError:
                self.capsule_header = buf.data_slice(pos, buf.capacity)
                return
            log("capsule type %#x: %i bytes", capsule_type, self.capsule_remaining)
            if capsule_type == CLOSE_WEBTRANSPORT_SESSION:
                self.close(reason="session closed by the client")
                return

    def do_write(self, stream_id: int, data: bytes) -> None:
        if stream_id == self.session_id:
            super().do_write(stream_id, data)
            return
        # the streams opened by browsers carry raw bytes, not HTTP/3 DATA frames:
        self.connection.quic_connection.send_stream_data(stream_id, data, end_stream=self.closed)
        self.output_bytecount += len(data)
        self.output_writecount += 1

    def send_accept(self) -> None:
        headers: dict[str, Any] = {
            ":status": "200",
            "server": SERVER_NAME,
            "date": http_date(),
            "sec-webtransport-http3-draft": "draft02",
        }
        assert self.stream_id == 0
        self.send_headers(self.stream_id, headers)
        self.transmit()

    def send_close(self, code=QuicErrorCode.NO_ERROR, reason="") -> None:
        if not self.accepted:
            httpcode = 200 if code == QuicErrorCode.NO_ERROR else 500
            self.send_http_close(httpcode, reason)
            super().send_close(code, reason)
            return

        def end_session() -> None:
            # this is the same as sending a `CLOSE_WEBTRANSPORT_SESSION` capsule without an error,
            # and xpra clients just get EOF
            try:
                self.connection.send_data(self.session_id, b"", end_stream=True)
                self.transmit()
            except H3Error as e:
                log("cannot end WebTransport session %s: %s", self.session_id, e)

        get_threaded_loop().call(end_session)

    def send_http_close(self, code: int = 500, reason: str = "") -> None:
        log(f"send_http_close({code}, {reason!r})")
        self.send_headers(0, {":status": code})
        self.transmit()

    def send_datagram(self, data: bytes) -> None:
        log("send_datagram(%i bytes)", len(data))
        self.connection.send_datagram(self.stream_id, data=data)
        self.transmit()

    def read(self, n: int) -> bytes:
        log("WebTransportHandler.read(%s)", n)
        return self.read_queue.get()
