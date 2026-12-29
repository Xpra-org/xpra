# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.


import os
import uuid
from typing import Any
from collections.abc import Callable
from threading import Event

from xpra.util.str_fn import Ellipsizer
from xpra.util.io import is_socket, load_binary_file
from xpra.util.env import envint, osexpand
from xpra.util.objects import typedict
from xpra.util.thread import start_thread
from xpra.util.version import XPRA_VERSION, vparts, protocol_compat_check
from xpra.net.connect import connect_to
from xpra.scripts.parsing import parse_display_name
from xpra.config import InitExit
from xpra.config.defaults import make_defaults_struct
from xpra.net.common import PacketElement, Packet, FULL_INFO, REMOTE_CODEC_PROTOCOL_VERSION, connection_close_info, packet_handler
from xpra.net.dispatch import get_decorated_handler
from xpra.net.packet_type import (
    ENCODING_SET, CONNECTION_LOST, CONNECTION_CLOSE, HELLO, STARTUP_COMPLETE, CONTEXT_COMPRESS, CONTEXT_DATA,
)
from xpra.log import Logger

log = Logger("client")

SERVER_TIMEOUT = envint("XPRA_REMOTE_SERVER_TIMEOUT", 5)
SERVER_SOCKET_TIMEOUT = envint("XPRA_REMOTE_SERVER_SOCKET_TIMEOUT", 1)
RECONNECT_DELAY = envint("XPRA_REMOTE_RECONNECT_DELAY", 2000)
CONNECT_POLL_DELAY = envint("XPRA_REMOTE_CONNECT_POLL_DELAY", 10000)


try:
    from xpra.client.subsystem.mmap import MmapClient as baseclass
except ImportError:
    from xpra.client.base.stub import StubClientSubsystem as baseclass


def get_server_socket_path(session_dir: str, mode="encoder", system_socket_path="") -> str:
    if os.name == "posix" and system_socket_path and os.path.exists(system_socket_path) and is_socket(system_socket_path):
        return system_socket_path
    if not os.path.exists(session_dir) or not os.path.isdir(session_dir):
        return ""
    # there must be a server config:
    config = os.path.join(session_dir, "config")
    if not os.path.exists(config) or not os.path.isfile(config):
        return ""
    # and a socket we can connect to:
    socket = os.path.join(session_dir, "socket")
    if not os.path.exists(socket) or not is_socket(socket):
        return ""
    # verify that the server is an 'encoding' server:
    cdata = load_binary_file(config)
    if not cdata:
        return ""
    for line in cdata.decode("utf8").splitlines():
        if line.startswith("mode="):
            server_mode = line.removeprefix("mode=")
            if server_mode == mode:
                return socket
    return ""


def find_server_uri(sessions_dir: str, mode="encoder", system_socket_path="") -> str:
    session_dir = os.environ.get("XPRA_SESSION_DIR", "")
    log(f"find_server_uri({sessions_dir!r}, {mode!r}, {system_socket_path!r}) {session_dir=!r}")
    encoder_sockets = []
    for sdir in os.listdir(sessions_dir):
        if not sdir.isnumeric():
            continue
        path = os.path.join(sessions_dir, sdir)
        if path == session_dir:
            continue
        if encoder_socket := get_server_socket_path(path, mode, system_socket_path):
            encoder_sockets.append(encoder_socket)
    if not encoder_sockets:
        return ""
    if len(encoder_sockets) > 1:
        # sort them by last modified time:
        times = {}
        for spath in encoder_sockets:
            times[spath] = os.path.getmtime(spath)
        # sort by value:
        times = dict(sorted(times.items(), key=lambda item: - item[1]))
        encoder_sockets = tuple(times.keys())
    encoder = encoder_sockets[0]
    log(f"find_server_uri({sessions_dir!r}, {mode!r}, {system_socket_path!r})=%s, from %i encoders found: %s",
        encoder,len(encoder_sockets), encoder_sockets)
    return encoder


class RemoteServerAdapter(baseclass):
    """
    This type of client is designed to be embedded in another application,
    typically another server.
    This class handles re-connecting and basic packet handling.
    """
    __slots__ = (
        "_ordinary_packets", "connect_event", "connect_poll_delay", "connect_timer", "connecting",
        "protocol", "reconnect_delay", "server_socket_timeout", "server_timeout", "sessions_dir",
        "system_socket_path", "uri", "logged_errors",
    )
    SYSTEM_SOCKET_PATH = ""
    MODE = "invalid"

    def __init__(self, options: dict):
        super().__init__()
        log(f"RemoteCodecClient({options})")
        to = typedict(options)
        self.uri = to.strget("uri", "")
        self.server_timeout = to.intget("timeout", SERVER_TIMEOUT)
        self.server_socket_timeout = to.intget("socket-timeout", SERVER_SOCKET_TIMEOUT)
        self.reconnect_delay = to.intget("reconnect-delay", RECONNECT_DELAY)
        self.connect_poll_delay = to.intget("connect-poll-delay", CONNECT_POLL_DELAY)
        self.system_socket_path = to.strget("system-socket", self.SYSTEM_SOCKET_PATH)   # NOSONAR @SuppressWarnings("python:S1845")
        # `options` only contains the codec options, ie: "remote:uri=...,mmap=...",
        # everything else comes from the defaults:
        opts = make_defaults_struct()
        self.sessions_dir = osexpand(to.strget("sessions-dir", opts.sessions_dir))
        opts.mmap = to.strget("mmap", opts.mmap)
        opts.mmap_group = to.strget("mmap-group", opts.mmap_group)
        self.connect_timer = 0
        self.connecting = False
        self.protocol = None
        self._ordinary_packets = []
        self.connect_event = Event()
        # we reconnect when the connection fails, only log each error once:
        self.logged_errors: set[str] = set()
        self.init(opts)

    def cleanup(self) -> None:
        self.cancel_schedule_connect()
        super().cleanup()

    def init(self, opts) -> None:
        # we want bidirectional mmap by default:
        if opts.mmap == "auto":
            opts.mmap = "both"
            opts.mmap_group = ""
        super().init(opts)

    def cancel_schedule_connect(self) -> None:
        if ct := self.connect_timer:
            self.connect_timer = 0
            self.source_remove(ct)

    def schedule_connect(self, delay: int) -> None:
        connected = self.is_connected()
        log(f"schedule_connect({delay}) {connected=}, timer={self.connect_timer}, connecting={self.connecting}")
        if connected or self.connect_timer or self.connecting:
            return
        self.connect_timer = self.timeout_add(delay, self.scheduled_connect, delay)

    def scheduled_connect(self, delay: int) -> bool:
        self.connect_timer = 0
        # do_connect() does I/O, so we have to use a separate thread to call it:
        start_thread(self.threaded_scheduled_connect, "encoder-server-connect", True, (delay, ))
        return False

    def threaded_scheduled_connect(self, delay: int) -> None:
        if self.is_connected() or self.connecting:
            return
        if not self.do_connect():
            # try again:
            self.schedule_connect(delay)

    def open_connection(self) -> None:
        if self.is_connected() or self.connecting:
            log("already connected / connecting")
            return
        if self.connect_timer:
            log("connect timer is already due")
            return
        if not self.do_connect():
            self.schedule_connect(self.connect_poll_delay)

    def do_connect(self) -> bool:
        uri = self.uri or find_server_uri(self.sessions_dir, self.MODE, self.system_socket_path)
        if not uri:
            log("no encoder server found")
            return False
        try:
            self.connecting = True
            opts = make_defaults_struct()
            desc = parse_display_name(opts, uri)
            if "timeout" not in desc:
                desc["timeout"] = self.server_socket_timeout
            desc["quiet"] = True
            log(f"EncoderClient.do_connect() server desc={desc!r}")
            conn = connect_to(desc)
            # the mmap areas are freed when we lose the connection, so create new ones for each connection:
            self.load()
            super().setup_connection(conn)
            self.protocol = self.make_protocol(conn)
            self.send_hello()
        except InitExit as e:
            log("failed to connect: %s", e)
            return False
        except OSError:
            log("failed to connect", exc_info=True)
            return False
        finally:
            self.connecting = False
        return True

    def make_protocol(self, conn):
        from xpra.net.packet_encoding import init_all
        init_all()
        from xpra.net.compression import init_all
        init_all()
        from xpra.net.protocol.factory import get_client_protocol_class
        protocol_class = get_client_protocol_class(conn.socktype)
        protocol = protocol_class(conn, self._process_packet, self._next_packet)
        protocol.enable_default_encoder()
        protocol.enable_default_compressor()
        protocol._log_stats = False
        protocol.large_packets += [ENCODING_SET, CONTEXT_COMPRESS, CONTEXT_DATA]
        # self.add_packet_handler("setting-change", noop)
        # if conn.timeout > 0:
        #    self.timeout_add((conn.timeout + conn.connection_delay) * 1000, self.verify_connected)
        return protocol

    def is_connected(self) -> bool:
        p = self.protocol
        return bool(p) and not p.is_closed()

    def send(self, packet_type: str, *parts: PacketElement) -> None:
        packet = (packet_type, *parts)
        self._ordinary_packets.append(packet)
        self.protocol.source_has_more()

    # we dispatch our own packets in `_process_packet` below,
    # so the decorated handlers must not be registered with a subsystem table:
    def init_packet_handlers(self) -> None:
        """ nothing to register """

    def init_authenticated_packet_handlers(self) -> None:
        """ nothing to register """

    def _process_packet(self, proto, packet: Packet) -> None:
        packet_type = packet.get_type()
        if fn := get_decorated_handler(self, packet_type):
            fn(packet)
        else:
            log.warn(f"Warning: received unexpected {packet_type!r} from encoder server connection {proto}")

    def make_hello(self) -> dict[str, Any]:
        return {
            "version": vparts(XPRA_VERSION, FULL_INFO + 1),
            # the minimum version we are willing to talk to:
            "protocol-version": REMOTE_CODEC_PROTOCOL_VERSION,
            # "client_type": "encode",
            "uuid": uuid.uuid4().hex,
        }

    def send_hello(self) -> None:
        caps = self.make_hello()
        caps.update(super().get_caps())
        from xpra.net.net_util import get_network_caps
        caps.update(get_network_caps(0))
        log(f"sending hello={caps!r}")
        self.send(HELLO, caps)
        self.connect_event.clear()
        self.protocol.start()
        self.connect_event.wait(self.server_timeout)

    @packet_handler(HELLO)
    def _process_hello(self, packet: Packet) -> None:
        caps = packet.get_dict(1)
        log("got hello: %s", Ellipsizer(caps))
        tcaps = typedict(caps)
        version = tcaps.strget("version")
        # the encoder server must only use the modern packets, and it may require a more recent client:
        if err := protocol_compat_check(tcaps.inttupleget("protocol-version"), REMOTE_CODEC_PROTOCOL_VERSION):
            self.log_once(log.error, f"Error: incompatible encoder server version {version!r}", err)
            self.disconnect()
            # don't wait for `startup-complete`:
            self.connect_event.set()
            return
        if not super().parse_server_capabilities(tcaps):
            raise RuntimeError("failed to parse capabilities")
        if protocol := self.protocol:
            protocol.lift_initial_limits()
        log.info("connected to encoder server version %s", version)

    def log_once(self, logfn: Callable, message: str, *details: str) -> None:
        key = "\n".join((message, *details))
        if key in self.logged_errors:
            log("%s", key)
            return
        self.logged_errors.add(key)
        logfn("%s", message)
        for detail in details:
            logfn(" %s", detail)

    @packet_handler(CONNECTION_CLOSE)
    def _process_connection_close(self, packet: Packet) -> None:
        log("disconnected from server %s: %s", self.protocol, packet)
        if info := connection_close_info(packet):
            self.log_once(log.warn, "Warning: the encoder server closed the connection:", *info)
        self.server_connection_cleanup()

    @packet_handler(CONNECTION_LOST)
    def _process_connection_lost(self, _packet: Packet) -> None:
        log("connection-lost for server %s", self.protocol)
        self.server_connection_cleanup()

    def server_connection_cleanup(self) -> None:
        self.protocol = None
        super().cleanup()
        self.schedule_connect(self.reconnect_delay)

    @packet_handler(STARTUP_COMPLETE)
    def _process_startup_complete(self, packet: Packet) -> None:
        log(f"{packet!r}")
        self.connect_event.set()

    def _next_packet(self) -> tuple[Any, bool, bool]:
        if not self._ordinary_packets:
            return Packet("none"), True, False
        return self._ordinary_packets.pop(0), True, bool(self._ordinary_packets)

    def disconnect(self) -> None:
        if p := self.protocol:
            self.protocol = None
            p.close()
