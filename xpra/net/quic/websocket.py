# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Any
from collections.abc import Callable

from aioquic.h3.connection import ErrorCode
from aioquic.h3.events import DataReceived, HeadersReceived, H3Event
from aioquic.h3.exceptions import H3Error
from aioquic.quic.packet import QuicErrorCode

from xpra.net.common import pretty_socket
from xpra.net.aio.thread import get_threaded_loop
from xpra.net.quic.connection import XpraQuicConnection
from xpra.net.quic.common import SERVER_NAME, http_date
from xpra.util.str_fn import Ellipsizer
from xpra.log import Logger

log = Logger("quic")


class WebSocketConnection(XpraQuicConnection):
    CLIENT = False

    def http_event_received(self, event: H3Event) -> None:
        if self.closed:
            return
        if isinstance(event, DataReceived):
            if event.data:
                self.read_queue.put(event.data)
            if event.stream_ended:
                self.read_queue.put(b"")
            return
        super().http_event_received(event)

    def send_close(self, code=QuicErrorCode.NO_ERROR, reason="") -> None:
        log("end WebSocket stream %s: %s (%s)", self.stream_id, reason, code)

        def finish_stream() -> None:
            quic = self.connection.quic_connection
            if quic.is_closing():
                return
            try:
                if self.accepted:
                    # The WebSocket protocol writes Close before ending the stream.
                    self.connection.send_data(self.stream_id, b"", end_stream=True)
                elif self.CLIENT:
                    quic.reset_stream(self.stream_id, ErrorCode.H3_REQUEST_CANCELLED)
                else:
                    self.connection.send_headers(self.stream_id, [(b":status", b"503")], end_stream=True)
                self.transmit()
            except H3Error as exc:
                log("cannot end WebSocket stream %s: %s", self.stream_id, exc)

        get_threaded_loop().call(finish_stream)


class ServerWebSocketConnection(WebSocketConnection):
    def __init__(self, connection, scope: dict,
                 stream_id: int, transmit: Callable[[], None], options: dict):
        super().__init__(connection, stream_id, transmit, *scope["client"], "wss", info=None, options=options)
        self.scope: dict = scope
        # the client's address, ie: for the `ratelimit` authentication module
        self.remote = scope["client"]

    def get_info(self) -> dict[str, Any]:
        info = super().get_info()
        info.setdefault("quic", {})["scope"] = self.scope
        return info

    def __repr__(self):
        try:
            return f"QuicConnection({pretty_socket(self.endpoint)}, {self.stream_id})"
        except AttributeError:
            return f"ServerWebSocketConnection<{self.stream_id}>"

    def http_event_received(self, event: H3Event) -> None:
        log("ws:http_event_received(%s)", Ellipsizer(event))
        if self.closed:
            return
        if isinstance(event, HeadersReceived):
            # the subprotocol has already been checked by the listener
            log.info("websocket request at %s", self.scope.get("path", "/"))
            self.accepted = True
            self.send_accept(self.stream_id)
            self.transmit()
            return
        super().http_event_received(event)

    def send_accept(self, stream_id: int) -> None:
        self.send_headers(stream_id=stream_id, headers={
            ":status": 200,
            "server": SERVER_NAME,
            "date": http_date(),
            "sec-websocket-protocol": "xpra",
        })
