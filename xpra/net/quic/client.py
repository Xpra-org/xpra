# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import re
import os
import ssl
import asyncio
import socket
import ipaddress
from queue import SimpleQueue
from threading import Lock
from typing import cast
from collections.abc import Callable

from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.events import QuicEvent
from aioquic.quic.packet import QuicErrorCode
from aioquic.h3.connection import H3_ALPN
from aioquic.h3.connection import H3Connection
from aioquic.h3.events import (
    DatagramReceived,
    DataReceived,
    H3Event,
    HeadersReceived,
    WebTransportStreamDataReceived,
)
from aioquic.quic.connection import QuicConnection
from aioquic.asyncio.protocol import QuicConnectionProtocol

from xpra.os_util import POSIX
from xpra.config import InitExit
from xpra.exit_codes import ExitCode
from xpra.net.common import pretty_socket
from xpra.net.http.common import format_http_host
from xpra.net.socket_util import create_udp_socket
from xpra.net.tls.parsing import parse_ssl_verify_mode
from xpra.net.tls.socket import get_trust_anchors
from xpra.net.aio.thread import get_threaded_loop
from xpra.net.quic.connection import XpraQuicConnection
from xpra.net.quic.common import USER_AGENT, MAX_DATAGRAM_FRAME_SIZE, binary_headers
from xpra.net.quic.congestion import CONGESTION_CONTROL_ALGORITHM
from xpra.net.quic.protocol import XpraQuicConnectionProtocol
from xpra.net.quic.websocket import WebSocketConnection
from xpra.util.str_fn import csv, Ellipsizer
from xpra.util.env import envbool
from xpra.log import Logger

log = Logger("quic")

IPV6 = socket.has_ipv6 and envbool("XPRA_IPV6", True)
PREFER_IPV6 = IPV6 and envbool("XPRA_PREFER_IPV6", POSIX)
HOSTS_PREFER_IPV4 = os.environ.get("XPRA_HOSTS_PREFER_IPV4", "localhost,127.0.0.1").split(",")
FAST_OPEN = envbool("XPRA_QUIC_FAST_OPEN", True)

WS_HEADERS: dict[str, str | int] = {
    ":method": "CONNECT",
    ":scheme": "https",
    ":protocol": "websocket",
    "sec-websocket-version": 13,
    "sec-websocket-protocol": "xpra",
    "user-agent": USER_AGENT,
}

WT_HEADERS: dict[str, str] = {
    ":method": "CONNECT",
    ":scheme": "https",
    ":protocol": "webtransport",
    "user-agent": USER_AGENT,
}


class ClientWebSocketConnection(WebSocketConnection):
    CLIENT = True

    def __init__(self, connection: H3Connection, stream_id: int, transmit: Callable[[], None],
                 host: str, port: int, info=None, options=None):
        super().__init__(connection, stream_id, transmit, host, port, "wss", info, options)
        self.write_buffer: SimpleQueue | None = SimpleQueue()
        self.write_buffer_lock = Lock()

    def flush_writes(self) -> None:
        with self.write_buffer_lock:
            buffer, self.write_buffer = self.write_buffer, None
            if buffer is not None:
                while not buffer.empty():
                    self.stream_write(*buffer.get_nowait())

    def write(self, buf, packet_type: str = "") -> int:
        log(f"write(%s, %s) {len(buf)} bytes", Ellipsizer(buf), packet_type)
        return self.buffered_write(buf, packet_type)

    def write_with_callback(self, buf: bytes, packet_type: str, on_written: Callable[[], None]) -> None:
        self.buffered_write(buf, packet_type, on_written)

    def buffered_write(self, buf, packet_type: str, on_written: Callable[[], None] | None = None) -> int:
        with self.write_buffer_lock:
            if self.write_buffer is not None:
                self.write_buffer.put((buf, packet_type, on_written))
                return len(buf)
        return self.stream_write(buf, packet_type, on_written)

    def http_event_received(self, event: H3Event) -> None:
        log("http_event_received(%s)", Ellipsizer(event))
        if isinstance(event, HeadersReceived):
            for header, value in event.headers:
                if header == b"sec-websocket-protocol":
                    subprotocols = value.decode().split(",")
                    if "xpra" not in subprotocols:
                        message = f"unsupported websocket subprotocols {subprotocols}"
                        log.warn(f"Warning: {message}")
                        self.close(QuicErrorCode.APPLICATION_ERROR, message)
                        return
                    self.accepted = True
                    self.flush_writes()
            return
        super().http_event_received(event)


class ClientWebTransportConnection(XpraQuicConnection):

    def __init__(self, connection: H3Connection, stream_id: int, transmit: Callable[[], None],
                 host: str, port: int, info=None, options=None):
        super().__init__(connection, stream_id, transmit, host, port, "webtransport", info, options)
        # like the server side (see `ServerWebTransportConnection`), datagrams are not used:
        self.datagram = False
        self.write_buffer: SimpleQueue | None = SimpleQueue()

    def flush_writes(self) -> None:
        try:
            while self.write_buffer.qsize():
                self.stream_write(*self.write_buffer.get())
        finally:
            self.write_buffer = None

    def write(self, buf, packet_type: str = "") -> int:
        log(f"wt.write(%s, %s) {len(buf)} bytes", Ellipsizer(buf), packet_type)
        if self.write_buffer is not None:
            self.write_buffer.put((buf, packet_type))
            return len(buf)
        return super().write(buf, packet_type)

    def http_event_received(self, event: H3Event) -> None:
        log("wt.client.http_event_received(%s)", Ellipsizer(event))
        if isinstance(event, HeadersReceived):
            status = dict(event.headers).get(b":status", b"")
            if status != b"200":
                self.close(QuicErrorCode.APPLICATION_ERROR, f"unexpected status {status!r}")
                return
            self.accepted = True
            self.flush_writes()
            return
        if isinstance(event, WebTransportStreamDataReceived):
            self.read_queue.put(event.data)
            return
        super().http_event_received(event)


class WebTransportClient(XpraQuicConnectionProtocol):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # WebTransport needs datagrams, which QUIC only accepts with a `MAX_DATAGRAM_FRAME_SIZE`:
        enable_webtransport = bool(self.quic_connection.configuration.max_datagram_frame_size)
        self._http: H3Connection = H3Connection(self.quic_connection, enable_webtransport=enable_webtransport)
        self._sessions: dict[int, ClientWebTransportConnection] = {}

    def open(self, host: str, port: int, path: str) -> ClientWebTransportConnection:
        log(f"WebTransportClient.open({host}, {port}, {path})")
        stream_id = self.quic_connection.get_next_available_stream_id()
        conn = ClientWebTransportConnection(self._http, stream_id, self.transmit, host, port)
        self._sessions[stream_id] = conn
        headers = {":authority": format_http_host(host), ":path": path}
        headers.update(WT_HEADERS)
        log("open: sending http headers for webtransport connect")
        self._http.send_headers(stream_id=stream_id, headers=binary_headers(headers))
        self.transmit()
        return conn

    def quic_event_received(self, event: QuicEvent) -> None:
        super().quic_event_received(event)
        for http_event in self._http.handle_event(event):
            self.http_event_received(http_event)

    def http_event_received(self, event: H3Event) -> None:
        if isinstance(event, WebTransportStreamDataReceived):
            session = self._sessions.get(event.session_id)
        else:
            stream_id = getattr(event, "stream_id", None)
            session = self._sessions.get(stream_id) if stream_id is not None else None
        if session:
            session.http_event_received(event)
        else:
            log("WebTransportClient: no session for %s", event)


class WebSocketClient(XpraQuicConnectionProtocol):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._websockets: dict[int, ClientWebSocketConnection] = {}
        quic = self.quic_connection
        # datagrams are only enabled when QUIC accepts them (see `MAX_DATAGRAM_FRAME_SIZE`):
        self._http: H3Connection = H3Connection(quic, enable_datagrams=bool(quic.configuration.max_datagram_frame_size))

    def open(self, host: str, port: int, path: str) -> ClientWebSocketConnection:
        log(f"open({host}, {port}, {path})")
        stream_id = self.quic_connection.get_next_available_stream_id()
        websocket = ClientWebSocketConnection(self._http, stream_id, self.transmit,
                                              host, port)
        self._websockets[stream_id] = websocket
        headers = {
            ":authority": format_http_host(host),
            ":path": path,
        }
        headers.update(WS_HEADERS)
        log("open: sending http headers for websocket upgrade")
        self._http.send_headers(stream_id=stream_id, headers=binary_headers(headers))
        self.transmit()
        return websocket

    def quic_event_received(self, event: QuicEvent) -> None:
        super().quic_event_received(event)
        for http_event in self._http.handle_event(event):
            self.http_event_received(http_event)

    def http_event_received(self, event: H3Event) -> None:
        if not isinstance(event, (HeadersReceived, DataReceived, DatagramReceived)):
            log.warn(f"Warning: unexpected http event type: {event}")
            return
        stream_id = event.stream_id
        websocket: ClientWebSocketConnection | None = self._websockets.get(stream_id)
        if not websocket:
            log.warn(f"Warning: unexpected websocket stream id: {stream_id} in {event}")
            return
        websocket.http_event_received(event)


def create_local_socket(family=socket.AF_INET) -> tuple[socket.socket, tuple[str, int]]:
    if family == socket.AF_INET6:
        local_host = "::"
    else:
        local_host = "0.0.0.0"
    local_port = 0
    sock = create_udp_socket(local_host, local_port, family)
    addr = (local_host, local_port)
    log(f"create_udp_socket({pretty_socket(addr)}, {family})={sock}")
    return sock, addr


async def get_address_options(host: str, port: int) -> tuple:
    if IPV6:
        family = socket.AF_UNSPEC
        family_options = (socket.AF_INET, socket.AF_INET6)
    else:
        family = socket.AF_INET
        family_options = (socket.AF_INET,)
    try:
        tl = get_threaded_loop()
        infos = await tl.loop.getaddrinfo(host, port, family=family, type=socket.SOCK_DGRAM)
        log(f"getaddrinfo({host}, {port}, {family}, SOCK_DGRAM)={infos}")
    except Exception as e:
        log(f"getaddrinfo({host}, {port}, {family}, SOCK_DGRAM)", exc_info=True)
        raise RuntimeError(f"cannot get address information for {pretty_socket((host, port))}: {e}") from None
    if IPV6:
        # we have to filter the results ourselves:
        infos = list(addr_info for addr_info in infos if addr_info[0] in family_options)
    has_ipv6 = any(addr_info[0] == socket.AF_INET6 for addr_info in infos)
    prefer_ipv4 = any(re.match(host_pattern, host) for host_pattern in HOSTS_PREFER_IPV4)
    if prefer_ipv4 and has_ipv6:
        # IPv6 is a waste of time on loopback,
        # and it can cause problems on some addresses,
        # so make sure it comes last in the list:
        infos.sort(key=lambda info: int(info[0] == socket.AF_INET6))
    elif PREFER_IPV6 and not has_ipv6:
        # no ipv6 returned, cook one up:
        ipv4_infos = tuple(addr_info for addr_info in infos if addr_info[0] == socket.AF_INET)
        # ie:( (<AddressFamily.AF_INET: 2>, <SocketKind.SOCK_DGRAM: 2>, 17, '', ('192.168.0.114', 10000)), )
        if ipv4_infos:
            ipv4 = ipv4_infos[0]
            addr = ipv4[4]  # ie: ('192.168.0.114', 10000)
            if len(addr) == 2:
                addr = ("::ffff:" + addr[0], addr[1], 0, 0)
                infos.insert(0, (socket.AF_INET6, socket.SOCK_DGRAM, ipv4[2], ipv4[3], addr))
                log(f"added IPv6 option: {infos[0]}")
    # ensure only the family_options we want are included,
    # (only really needed for AF_UNSPEC)
    return tuple(infos)


def _make_quic_configuration(ssl_cert: str, ssl_key: str, ssl_key_password: str,
                             ssl_ca_certs: str, ssl_ca_data: str, ssl_server_verify_mode: str,
                             ssl_server_name: str, host: str) -> QuicConfiguration:
    configuration = QuicConfiguration(
        alpn_protocols=H3_ALPN,
        is_client=True,
        congestion_control_algorithm=CONGESTION_CONTROL_ALGORITHM,
        max_datagram_frame_size=MAX_DATAGRAM_FRAME_SIZE,
    )
    configuration.verify_mode = parse_ssl_verify_mode(ssl_server_verify_mode)
    if configuration.verify_mode != ssl.CERT_NONE:
        load_trust_anchors(configuration, ssl_ca_certs, ssl_ca_data)
    if ssl_cert:
        from pathlib import Path
        cert_path = Path(ssl_cert)
        key_path = Path(ssl_key) if ssl_key else None
        configuration.load_cert_chain(cert_path, key_path, ssl_key_password or None)
    if ssl_server_name:
        configuration.server_name = ssl_server_name
    else:
        # if host is not an IP address, use it for SNI:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            configuration.server_name = host
    return configuration


def load_trust_anchors(configuration: QuicConfiguration, ssl_ca_certs: str, ssl_ca_data: str) -> None:
    cafile, capath, cadata = get_trust_anchors(ssl_ca_certs, ssl_ca_data)
    if not cafile and not capath and not cadata:
        # no trust anchors specified, use the system's:
        cafile = find_ca_bundle()
    pem = b""
    if cadata:
        # aioquic only accepts PEM, and only parses it during the handshake, so verify it now:
        from cryptography.x509 import load_pem_x509_certificates
        pem = (cadata if isinstance(cadata, str) else ssl.DER_cert_to_PEM_cert(cadata)).encode("ascii")
        try:
            load_pem_x509_certificates(pem)
        except ValueError as e:
            raise InitExit(ExitCode.SSL_FAILURE, f"invalid ssl-ca-data: {e}") from None
    configuration.load_verify_locations(cafile or None, capath or None, pem or None)


def find_ca_bundle() -> str:
    # "default" means "use OS cert store" — handled by ssl.load_default_certs()
    # for TCP+SSL, but aioquic uses pyOpenSSL which has no equivalent.
    # Find the CA bundle ourselves instead.
    # certifi.where() may return a stale build-time path in cx_Freeze frozen
    # builds, so also check relative to the executable.
    ca_candidates = []
    try:
        import certifi
        ca_candidates.append(certifi.where())
    except ImportError:
        pass
    # frozen build: cacert.pem is next to the executable in lib/certifi/
    import sys
    if exe_dir := os.path.dirname(getattr(sys, "executable", "")):
        ca_candidates.append(os.path.join(exe_dir, "lib", "certifi", "cacert.pem"))
    for ca_path in ca_candidates:
        if ca_path and os.path.exists(ca_path):
            log(f"using CA bundle: {ca_path}")
            return ca_path
    log("no CA bundle found, certificate verification may fail")
    return ""


async def _watch_handshake(protocol: XpraQuicConnectionProtocol, conn, timeout: float) -> None:
    # Background watcher for fast-open connects: wait for the QUIC/TLS handshake
    # to complete (or fail) without blocking the caller, so the first user write
    # still rides the same flight as the ClientHello (preserving the fast-open RTT
    # saving). If the handshake fails — either by timeout or by the server sending
    # a CRYPTO_ERROR (e.g. cert hostname mismatch) — we surface a meaningful
    # ExitCode via conn.handshake_failed() so the blocked read() raises InitExit
    # instead of timing out at the higher layer.
    try:
        await asyncio.wait_for(protocol.wait_connected(), timeout=timeout)
        log("fast-open handshake watcher: connected")
        return
    except TimeoutError:
        log("fast-open handshake watcher: timed out")
    except Exception as e:
        log(f"fast-open handshake watcher: wait_connected raised {e!r}")
    if close_event := protocol.connection_terminated:
        err = close_event.error_code
        msg = close_event.reason_phrase or ""
        log(f"fast-open handshake watcher: close_event error=0x{err:x} reason={msg!r}")
        if err & QuicErrorCode.CRYPTO_ERROR:
            conn.handshake_failed(ExitCode.SSL_CERTIFICATE_VERIFY_FAILURE,
                                  msg or "SSL certificate verification failed")
            return
        conn.handshake_failed(ExitCode.CONNECTION_FAILED,
                              msg or f"QUIC connection closed with error 0x{err:x}")
        return
    conn.handshake_failed(ExitCode.CONNECTION_FAILED, "QUIC handshake timed out")


def _quic_connect(create_protocol, host: str, port: int, path: str, fast_open: bool):
    tl = get_threaded_loop()
    log(f"getting the list of address options for {host!r}:{port}")
    addresses = tl.sync(get_address_options, host, port)
    log(f"_quic_connect will try {addresses=}")

    async def connect(addr_info):
        # ie:(AF_INET, SOCK_DGRAM, 0, '', ('192.168.0.10', 10000)
        log(f"connect({addr_info})")
        af = addr_info[0]
        sock, local_addr = create_local_socket(af)
        transport, protocol = await tl.loop.create_datagram_endpoint(create_protocol, sock=sock)
        log(f"{transport=}, {protocol=}")
        protocol = cast(XpraQuicConnectionProtocol, protocol)
        addr = addr_info[4]  # ie: ('192.168.0.10', 10000)
        log(f"connecting from {pretty_socket(local_addr)} to {pretty_socket(addr)} with {fast_open=}")
        if fast_open:
            protocol.connect(addr, transmit=False)
        else:
            protocol.connect(addr)
        log("awaiting connected state")
        try:
            if not fast_open:
                await protocol.wait_connected()
            log(f"{protocol}.open({host!r}, {port}, {path!r})")
            conn = protocol.open(host, port, path)
            log(f"quic connection {conn}")
            if fast_open:
                from xpra.scripts.picker import CONNECT_TIMEOUT
                asyncio.ensure_future(_watch_handshake(protocol, conn, CONNECT_TIMEOUT))
            return conn
        except Exception as e:
            log("connect()", exc_info=True)
            # try to get a more meaningful exception message:
            einfo = str(e)
            if not einfo:
                close_event = protocol.connection_terminated
                log(f"{close_event=}")
                if close_event:
                    err = close_event.error_code
                    msg = close_event.reason_phrase
                    if err & QuicErrorCode.CRYPTO_ERROR:
                        raise InitExit(ExitCode.CONNECTION_FAILED, msg)
                    # if (err & 0xFF)==QuicErrorCode.CONNECTION_REFUSED:
                    #    raise InitExit(ExitCode.CONNECTION_FAILED, msg)
                    raise RuntimeError(close_event.reason_phrase) from None
            raise RuntimeError(str(e)) from None

    # protocol.close()
    # await protocol.wait_closed()
    # transport.close()
    if len(addresses) == 1:
        return tl.sync(connect, addresses[0])

    errors = []
    for address in addresses:
        try:
            return tl.sync(connect, address)
        except Exception as ce:
            log("failed to connect:", exc_info=True)
            estr = str(ce) or type(ce)
            if estr not in errors:
                errors.append(estr)
    raise InitExit(ExitCode.CONNECTION_FAILED, "failed to connect: " + csv(errors))


def quic_connect(host: str, port: int, path: str, fast_open: bool,
                 ssl_cert: str, ssl_key: str, ssl_key_password: str,
                 ssl_ca_certs: str, ssl_ca_data: str, ssl_server_verify_mode: str, ssl_server_name: str,
                 client_class: type[QuicConnectionProtocol] = WebSocketClient):
    if issubclass(client_class, WebTransportClient) and not MAX_DATAGRAM_FRAME_SIZE:
        # without datagrams, the server would not see a WebTransport capable client:
        raise InitExit(ExitCode.UNSUPPORTED,
                       "WebTransport requires QUIC datagrams, `XPRA_MAX_DATAGRAM_FRAME_SIZE` must not be zero")
    configuration = _make_quic_configuration(ssl_cert, ssl_key, ssl_key_password,
                                             ssl_ca_certs, ssl_ca_data, ssl_server_verify_mode,
                                             ssl_server_name, host)

    def create_protocol() -> QuicConnectionProtocol:
        return client_class(QuicConnection(configuration=configuration))

    return _quic_connect(create_protocol, host, port, path, fast_open)
