# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Dict, List, Optional, Union

import asyncio
from aioquic.asyncio import QuicConnectionProtocol
from aioquic.asyncio.server import QuicServer
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.logger import QuicLogger
from aioquic.h0.connection import H0_ALPN, H0Connection
from aioquic.h3.connection import H3_ALPN, H3Connection
from aioquic.h3.events import (
    DatagramReceived,
    DataReceived,
    H3Event,
    HeadersReceived,
    WebTransportStreamDataReceived,
)
from aioquic.quic.events import DatagramFrameReceived, ProtocolNegotiated, QuicEvent

from xpra.net.quic.common import MAX_DATAGRAM_FRAME_SIZE
from xpra.net.quic.connection import XpraQuicConnection
from xpra.net.quic.http import HttpRequestHandler
from xpra.net.quic.websocket import ServerWebSocketConnection
from xpra.net.quic.webtransport import WebTransportHandler
from xpra.net.quic.session_ticket_store import SessionTicketStore
from xpra.net.quic.asyncio_thread import get_threaded_loop
from xpra.net.websockets.protocol import WebSocketProtocol
from xpra.scripts.config import InitExit
from xpra.exit_codes import ExitCode
from xpra.util import ellipsizer, envint
from xpra.log import Logger
log = Logger("quic")

quic_logger = QuicLogger()
MAX_SESSIONS = envint("XPRA_QUIC_MAX_SESSIONS", 2)

HttpConnection = Union[H0Connection, H3Connection]
Handler = Union[HttpRequestHandler, ServerWebSocketConnection, WebTransportHandler]


class HttpServerProtocol(QuicConnectionProtocol):
    def __init__(self, *args, **kwargs) -> None:
        self._xpra_server = kwargs.pop("xpra_server", None)
        self.socket_options = dict(kwargs.pop("socket_options", {}))
        log(f"HttpServerProtocol({args}, {kwargs}) xpra-server={self._xpra_server}")
        super().__init__(*args, **kwargs)
        self._handlers: Dict[int, Handler] = {}
        self._http: Optional[HttpConnection] = None

    def connection_lost(self, exc: Optional[Exception]) -> None:
        for handler in self._handlers.values():
            if isinstance(handler, WebTransportHandler):
                self._xpra_server.unregister_untracked_quic_session(handler)
        self._handlers.clear()
        super().connection_lost(exc)

    def quic_event_received(self, event: QuicEvent) -> None:
        log("hsp:quic_event_received(%s)", ellipsizer(event))
        if isinstance(event, ProtocolNegotiated):
            if event.alpn_protocol in H3_ALPN:
                self._http = H3Connection(self._quic, enable_webtransport=True)
            elif event.alpn_protocol in H0_ALPN:
                self._http = H0Connection(self._quic)
        elif isinstance(event, DatagramFrameReceived) and event.data == b"quack":
            self._quic.send_datagram_frame(b"quack-ack")
        #  pass event to the HTTP layer
        log(f"hsp:quic_event_received(..) http={self._http}")
        if self._http is not None:
            for http_event in self._http.handle_event(event):
                self.http_event_received(http_event)

    def http_event_received(self, event: H3Event) -> None:
        hid = event.flow_id if isinstance(event, DatagramReceived) else event.stream_id
        handler = self._handlers.get(hid)
        log(f"hsp:http_event_received(%s) handler {hid}: {handler}", ellipsizer(event))
        if isinstance(event, HeadersReceived) and not handler:
            handler = self.new_http_handler(event)
            if handler:
                handler.xpra_server = self._xpra_server
                self._handlers[event.stream_id] = handler
            #asyncio.ensure_future(handler.run_asgi(self.app))
            #return
        if isinstance(event, (DataReceived, HeadersReceived)) and handler:
            handler.http_event_received(event)
        elif isinstance(event, DatagramReceived):
            handler = self._handlers.get(event.flow_id)
            if handler:
                handler.http_event_received(event)
        elif isinstance(event, WebTransportStreamDataReceived):
            handler = self._handlers.get(event.session_id)
            if handler:
                handler.http_event_received(event)
        if getattr(event, "stream_ended", False):
            handler = self._handlers.pop(hid, None)
            if isinstance(handler, WebTransportHandler):
                self._xpra_server.unregister_untracked_quic_session(handler)
            if isinstance(handler, XpraQuicConnection) and not isinstance(handler, ServerWebSocketConnection):
                handler.close()

    def too_many_sessions(self) -> bool:
        sessions = sum(1 for h in self._handlers.values()
                       if isinstance(h, XpraQuicConnection) and not h.closed)
        if sessions < MAX_SESSIONS:
            return False
        log.warn("Warning: refused a new session, this QUIC connection already has %i", sessions)
        return True

    def refuse(self, stream_id:int, status:int) -> None:
        self._http.send_headers(stream_id=stream_id,
                                headers=[(b":status", b"%i" % status)], end_stream=True)
        self.transmit()

    def new_http_handler(self, event) -> Optional[Handler]:
        authority = None
        headers = []
        raw_path = b""
        method = ""
        protocol = None
        for header, value in event.headers:
            if header == b":authority":
                authority = value
                headers.append((b"host", value))
            elif header == b":method":
                method = value.decode()
            elif header == b":path":
                raw_path = value
            elif header == b":protocol":
                protocol = value.decode()
            elif header and not header.startswith(b":"):
                headers.append((header, value))
        if b"?" in raw_path:
            path_bytes, query_string = raw_path.split(b"?", maxsplit=1)
        else:
            path_bytes, query_string = raw_path, b""
        path = path_bytes.decode()

        # FIXME: add a public API to retrieve peer address
        client_addr = self._http._quic._network_paths[0].addr

        einfo = {}
        for k in ("peername", "sockname", "compression", "cipher", "peercert", "sslcontext"):
            v = self._transport.get_extra_info(k)
            if v:
                einfo[k] = v

        scope = {
            "client": (client_addr[0], client_addr[1]),
            "headers": headers,
            "http_version": "0.9" if isinstance(self._http, H0Connection) else "3",
            "method": method,
            "path": path,
            "query_string": query_string,
            "raw_path": raw_path,
            "transport-info" : einfo,
        }
        if method == "CONNECT" and protocol == "websocket":
            if self.too_many_sessions() or self._xpra_server.too_many_connections("quic"):
                self.refuse(event.stream_id, 503)
                return None
            subprotocols: List[str] = []
            for header, value in event.headers:
                if header == b"sec-websocket-protocol":
                    subprotocols = [x.strip() for x in value.decode().split(",")]
            scope.update({
                "subprotocols"  : subprotocols,
                "type"          : "websocket",
                "scheme"        : "wss",
                })
            wsc = ServerWebSocketConnection(connection=self._http, scope=scope,
                                    stream_id=event.stream_id,
                                    transmit=self.transmit,
                                    options=dict(self.socket_options))
            self._xpra_server.make_protocol("quic", wsc, wsc.options, protocol_class=WebSocketProtocol)
            return wsc

        if method == "CONNECT" and protocol == "webtransport":
            if self.too_many_sessions() or self._xpra_server.too_many_connections("webtransport"):
                self.refuse(event.stream_id, 503)
                return None
            scope.update({
                "scheme"        : "https",
                "type"          : "webtransport",
            })
            log.info("WebTransport request at %s", path)
            handler = WebTransportHandler(connection=self._http, scope=scope,
                                          stream_id=event.stream_id,
                                          transmit=self.transmit,
                                          options=dict(self.socket_options))
            self._xpra_server.register_untracked_quic_session(handler)
            return handler
        #extensions: Dict[str, Dict] = {}
        #if isinstance(self._http, H3Connection):
        #    extensions["http.response.push"] = {}
        scope.update({
            "scheme": "https",
            "type": "http",
        })
        return HttpRequestHandler(xpra_server=self._xpra_server,
                                  authority=authority, connection=self._http,
                                  protocol=self,
                                  scope=scope,
                                  stream_id=event.stream_id,
                                  transmit=self.transmit)


async def do_listen(sock, xpra_server, cert, key, retry, socket_options):
    log(f"do_listen({sock}, {xpra_server}, {cert}, {key}, {retry}, {socket_options})")
    def create_protocol(*args, **kwargs):
        return HttpServerProtocol(*args, xpra_server=xpra_server, socket_options=socket_options, **kwargs)
    configuration = QuicConfiguration(
        alpn_protocols=H3_ALPN + H0_ALPN + ["siduck"],
        is_client=False,
        max_datagram_frame_size=MAX_DATAGRAM_FRAME_SIZE,
        quic_logger=quic_logger,
    )
    try:
        configuration.load_cert_chain(cert, key)
    except FileNotFoundError as e:
        log(f"load_cert_chain({cert!r}, {key!r}")
        log.error("Error: cannot create QUIC protocol")
        log.estr(e)
        return None
    try:
        log(f"quic configuration={configuration}")
        session_ticket_store = SessionTicketStore()

        def create_server():
            return QuicServer(
                configuration=configuration,
                create_protocol=create_protocol,
                session_ticket_fetcher=session_ticket_store.pop,
                session_ticket_handler=session_ticket_store.add,
                retry=retry,
                )
        loop = asyncio.get_event_loop()
        r = await loop.create_datagram_endpoint(create_server, sock=sock)
        log(f"create_datagram_endpoint({create_server}, {sock})={r}")
        return r
    except Exception:
        log.error(f"Error: listening on {sock}", exc_info=True)
        raise

def listen_quic(sock, xpra_server, socket_options : Dict):
    from ssl import CERT_REQUIRED
    log(f"listen_quic({sock}, {xpra_server}, {socket_options})")
    from xpra.net.socket_util import find_ssl_cert, get_ssl_verify_mode
    ssl_socket_options = xpra_server.get_ssl_socket_options(socket_options)
    if get_ssl_verify_mode(ssl_socket_options.get("client_verify_mode") or "none")==CERT_REQUIRED:
        raise InitExit(ExitCode.SSL_FAILURE, "QUIC does not support `ssl-client-verify-mode=required`")
    cert = ssl_socket_options.get("cert") or find_ssl_cert("cert.pem") or find_ssl_cert("ssl-cert.pem")
    key = ssl_socket_options.get("key") or find_ssl_cert("key.pem")
    if not cert:
        raise InitExit(ExitCode.SSL_FAILURE, "missing ssl certificate")
    if not key:
        raise InitExit(ExitCode.SSL_FAILURE, "missing ssl key")
    retry = socket_options.get("retry", False)
    t = get_threaded_loop()
    t.call(do_listen(sock, xpra_server, cert, key, retry, socket_options))
