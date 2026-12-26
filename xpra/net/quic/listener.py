# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import asyncio
from collections.abc import Callable

from aioquic.asyncio.server import QuicServer
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.logger import QuicLogger
from aioquic.h3.connection import H3_ALPN, H3Connection
from aioquic.h3.events import (
    H3Event,
    HeadersReceived,
    ResetReceived,
    WebTransportStreamDataReceived,
)
from aioquic.quic.events import HandshakeCompleted, ProtocolNegotiated, QuicEvent

from xpra.net.http.common import DEFAULT_HTTP_HOSTS, check_origin, http_host_allowed, parse_http_authority
from xpra.net.quic.common import MAX_DATAGRAM_FRAME_SIZE
from xpra.net.quic.congestion import CONGESTION_CONTROL_ALGORITHM
from xpra.net.quic.connection import XpraQuicConnection
from xpra.net.quic.protocol import XpraQuicConnectionProtocol
from xpra.net.quic.http import HttpRequestHandler
from xpra.net.quic.websocket import ServerWebSocketConnection
from xpra.net.quic.webtransport import ServerWebTransportConnection
from xpra.net.quic.session_ticket_store import SessionTicketStore
from xpra.net.aio.thread import get_threaded_loop
from xpra.net.websockets.protocol import WebSocketProtocol
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.config import InitExit
from xpra.exit_codes import ExitCode
from xpra.util.str_fn import Ellipsizer, std
from xpra.util.env import envint
from xpra.log import Logger

log = Logger("quic")

quic_logger = QuicLogger()

# how many xpra sessions (websocket or WebTransport) a single QUIC connection can have open at the same time:
MAX_SESSIONS = envint("XPRA_QUIC_MAX_SESSIONS", 2)

Handler = HttpRequestHandler | ServerWebSocketConnection | ServerWebTransportConnection


class HttpServerProtocol(XpraQuicConnectionProtocol):
    def __init__(self, *args, **kwargs):
        self._xpra_server = kwargs.pop("xpra_server", None)
        # the options of the listening socket, ie: `auth`
        self.socket_options: dict = kwargs.pop("socket_options")
        log(f"HttpServerProtocol({args}, {kwargs}) xpra-server={self._xpra_server}")
        self.http_origin: str = getattr(self._xpra_server, "http_origin", "auto")
        self.http_hosts: frozenset[str] = getattr(self._xpra_server, "http_hosts", DEFAULT_HTTP_HOSTS)
        super().__init__(*args, **kwargs)
        self._handlers: dict[int, Handler] = {}
        self._http: H3Connection | None = None
        self.transport: asyncio.BaseTransport | None = None
        # the address used for the handshake, even if the client moves to a different one later:
        self.client_address: tuple[str, int] = ("", 0)
        self.handshake_completed = False

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        super().connection_made(transport)
        self.transport = transport

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        # aioquic uses the address of the latest packet before validating it, so it could be spoofed.
        # Clients must not change address during the handshake (RFC 9000 section 9),
        # and they can only complete it if they receive the packets we send to this address:
        address = (addr[0], addr[1])
        if not self.client_address[0]:
            self.client_address = address
        elif address != self.client_address and not self.handshake_completed:
            log("ignoring datagram from %s during the handshake with %s", address, self.client_address)
            return
        super().datagram_received(data, addr)

    def quic_event_received(self, event: QuicEvent) -> None:
        log("hsp:quic_event_received(%s)", Ellipsizer(event))
        super().quic_event_received(event)
        if isinstance(event, HandshakeCompleted):
            self.handshake_completed = True
        if isinstance(event, ProtocolNegotiated) and event.alpn_protocol in H3_ALPN:
            # WebTransport needs datagrams, which QUIC only accepts with a `MAX_DATAGRAM_FRAME_SIZE`:
            enable_webtransport = bool(self.quic_connection.configuration.max_datagram_frame_size)
            self._http = H3Connection(self.quic_connection, enable_webtransport=enable_webtransport)
        #  pass event to the HTTP layer
        log(f"hsp:quic_event_received(..) http={self._http}")
        if self._http is not None:
            for http_event in self._http.handle_event(event):
                self.http_event_received(http_event)

    def http_event_received(self, event: H3Event) -> None:
        hid = event.stream_id
        if isinstance(event, ResetReceived):
            # the peer abandoned the stream:
            self.stream_ended(hid, reset=True)
            return
        handler = self._handlers.get(hid)
        log(f"hsp:http_event_received(%s) handler {hid}: {handler}", Ellipsizer(event))
        if isinstance(event, HeadersReceived) and not handler:
            try:
                handler = self.new_http_handler(event)
            except UnicodeDecodeError:
                # raised before anything is created for the request:
                log("new_http_handler(%s)", Ellipsizer(event), exc_info=True)
                log.warn("Warning: refused an HTTP/3 request, its headers are not valid UTF-8")
                self.refuse(event.stream_id, 400)
            if handler:
                self._handlers[event.stream_id] = handler
        elif isinstance(event, WebTransportStreamDataReceived):
            handler = self._handlers.get(event.session_id)
        log(f"handler for {event} = {handler}")
        if handler:
            handler.http_event_received(event)
        if getattr(event, "stream_ended", False) and hid in self._handlers:
            # nothing more will be received on this stream:
            self.stream_ended(hid)

    def stream_ended(self, stream_id: int, reset=False) -> None:
        handler = self._handlers.pop(stream_id, None)
        log("stream_ended(%i) handler=%s", stream_id, handler)
        if isinstance(handler, XpraQuicConnection) and (reset or not isinstance(handler, ServerWebSocketConnection)):
            # the peer has ended its session:
            handler.close()

    def too_many_sessions(self) -> bool:
        sessions = sum(1 for h in self._handlers.values() if isinstance(h, XpraQuicConnection) and not h.closed)
        if sessions < MAX_SESSIONS:
            return False
        log.warn("Warning: refused a new session, this QUIC connection already has %i", sessions)
        return True

    def refuse(self, stream_id: int, status: int) -> None:
        self._http.send_headers(stream_id=stream_id, headers=[(b":status", b"%i" % status)], end_stream=True)
        self.transmit()

    def new_http_handler(self, event) -> Handler | None:
        authorities = []
        hosts = []
        headers = []
        raw_path = b""
        method = ""
        protocol = None
        for header, value in event.headers:
            if header == b":authority":
                authorities.append(value)
            elif header == b"host":
                hosts.append(value)
            elif header == b":method":
                method = value.decode()
            elif header == b":path":
                raw_path = value
            elif header == b":protocol":
                protocol = value.decode()
            elif header and not header.startswith(b":"):
                headers.append((header, value))
        if (len(authorities) > 1 or len(hosts) > 1 or (authorities and hosts and authorities != hosts)
                or (method == "CONNECT" and not authorities) or not (authorities or hosts)):
            self.refuse(event.stream_id, 400)
            return None
        authority = (authorities or hosts)[0]
        host = authority.decode("latin1")
        try:
            hostname, _port = parse_http_authority(host)
        except ValueError:
            self.refuse(event.stream_id, 400)
            return None
        if not http_host_allowed(hostname, self.http_hosts):
            self.refuse(event.stream_id, 421)
            return None
        headers.append((b"host", authority))
        if b"?" in raw_path:
            path_bytes, query_string = raw_path.split(b"?", maxsplit=1)
        else:
            path_bytes, query_string = raw_path, b""
        path = path_bytes.decode()

        log(f"new_http_handler({event}) {path=}, {query_string=}")
        log(f" {protocol=}, {method=}, {authority=}, {headers=}")

        einfo = {}
        for k in ("peername", "sockname", "compression", "cipher", "peercert", "sslcontext"):
            if v := self.transport.get_extra_info(k):
                einfo[k] = v

        scope = {
            "client": self.client_address,
            "headers": headers,
            "http_version": "3",
            "method": method,
            "path": path,
            "query_string": query_string,
            "raw_path": raw_path,
            "transport-info": einfo,
        }
        if method == "CONNECT" and protocol == "websocket":
            subprotocols: list[str] = []
            origin = ""
            for header, value in event.headers:
                if header == b"sec-websocket-protocol":
                    subprotocols = [x.strip() for x in value.decode().split(",")]
                elif header == b"origin":
                    origin = value.decode("latin1")
            if not check_origin(origin, host, self.http_origin):
                log.warn("Warning: rejected websocket connection")
                log.warn(" from origin %r", std(origin))
                log.warn(" the 'http-origin' option is set to %r", std(self.http_origin))
                log.warn(" add this origin to the 'http-origin' option to allow it")
                self.refuse(event.stream_id, 403)
                return None
            # refuse it before creating a protocol for it:
            if "xpra" not in subprotocols:
                log.warn(f"Warning: unsupported websocket subprotocols {subprotocols}")
                self.refuse(event.stream_id, 400)
                return None
            if self.too_many_sessions() or self._xpra_server.too_many_connections("quic"):
                self.refuse(event.stream_id, 503)
                return None
            scope |= {
                "subprotocols": subprotocols,
                "type": "websocket",
                "scheme": "wss",
            }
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
            scope |= {
                "scheme": "https",
                "type": "webtransport",
            }
            log.info("WebTransport request at %s", path)
            wtc = ServerWebTransportConnection(connection=self._http, scope=scope,
                                               stream_id=event.stream_id,
                                               transmit=self.transmit,
                                               options=dict(self.socket_options))
            self._xpra_server.make_protocol("webtransport", wtc, wtc.options, protocol_class=SocketProtocol)
            return wtc
        scope |= {
            "scheme": "https",
            "type": "http",
        }
        return HttpRequestHandler(xpra_server=self._xpra_server,
                                  authority=authority, connection=self._http,
                                  protocol=self,
                                  scope=scope,
                                  stream_id=event.stream_id,
                                  transmit=self.transmit)


async def do_listen(sock, xpra_server, cert: str, key: str | None, retry: bool, socket_options: dict):
    log(f"do_listen({sock}, {xpra_server}, {cert}, {key}, {retry}, {socket_options})")

    def create_protocol(*args, **kwargs):
        return HttpServerProtocol(*args, xpra_server=xpra_server, socket_options=socket_options, **kwargs)

    configuration = QuicConfiguration(
        alpn_protocols=H3_ALPN,
        is_client=False,
        congestion_control_algorithm=CONGESTION_CONTROL_ALGORITHM,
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
        log(f"quic {configuration=}")
        session_ticket_store = SessionTicketStore()

        def create_server() -> QuicServer:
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


def listen_quic(sock, xpra_server, socket_options: dict) -> Callable[[], None]:
    from ssl import CERT_REQUIRED
    from xpra.net.tls.file import find_ssl_cert
    from xpra.net.tls.common import CERT_FILENAME, KEY_FILENAME
    from xpra.net.tls.parsing import parse_ssl_verify_mode
    log(f"listen_quic({sock}, {xpra_server}, {socket_options})")
    ssl_socket_options = xpra_server.get_ssl_socket_options(socket_options)
    if parse_ssl_verify_mode(ssl_socket_options.get("client_verify_mode") or "none") == CERT_REQUIRED:
        # aioquic servers cannot verify client certificates, so we would accept every client:
        raise InitExit(ExitCode.SSL_FAILURE, "QUIC does not support `ssl-client-verify-mode=required`")
    cert = ssl_socket_options.get("cert", "") or find_ssl_cert(CERT_FILENAME)
    key = ssl_socket_options.get("key", "") or find_ssl_cert(KEY_FILENAME)
    if not cert:
        raise InitExit(ExitCode.SSL_FAILURE, "missing ssl certificate")
    if not key:
        raise InitExit(ExitCode.SSL_FAILURE, "missing ssl key")
    retry = socket_options.get("retry", False)
    t = get_threaded_loop()
    endpoint = None
    closing = False

    def close_endpoint() -> None:
        nonlocal endpoint, closing
        closing = True
        if not endpoint:
            return
        transport, protocol = endpoint
        endpoint = None
        log(f"closing QUIC listener {protocol}")
        with log.trap_error(f"Error closing QUIC listener {protocol}"):
            protocol.close()
        if not transport.is_closing():
            transport.close()

    async def start_listener() -> None:
        nonlocal endpoint
        endpoint = await do_listen(sock, xpra_server, cert, key, retry, socket_options)
        if closing:
            close_endpoint()

    def cleanup() -> None:
        t.call(close_endpoint)

    t.call(start_listener())
    return cleanup
