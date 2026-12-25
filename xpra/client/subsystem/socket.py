# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.
# pylint: disable-msg=E1101

import os
import sys
from time import sleep
from typing import Any

from xpra.util.thread import start_thread
from xpra.util.version import version_str, XPRA_NUMERIC_VERSION
from xpra.util.objects import typedict
from xpra.util.str_fn import csv
from xpra.util.env import envint, envfloat
from xpra.net.constants import ConnectionMessage
from xpra.os_util import get_machine_id, getuid, getgid, POSIX, OSX
from xpra.net.bytestreams import log_new_connection
from xpra.net.crypto import ENCRYPTION_OPTIONS
from xpra.net.socket_util import (
    create_sockets, add_listen_socket, accept_connection, setup_local_sockets,
    close_sockets, SocketListener, parse_bind_options,
)
from xpra.net.net_util import get_network_caps
from xpra.net.digest import get_caps as get_digest_caps
from xpra.net.common import is_request_allowed, Packet, FULL_INFO
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.net.packet_type import CONNECTION_LOST, GIBBERISH, HELLO
from xpra.exit_codes import ExitCode, ExitValue
from xpra.client.base.stub import StubClientSubsystem
from xpra.config import InitExit
from xpra.log import Logger

log = Logger("network")

SOCKET_TIMEOUT = envfloat("XPRA_CLIENT_SOCKET_TIMEOUT", 0.1)
MAX_CONCURRENT_CONNECTIONS = envint("XPRA_MAX_CONCURRENT_CONNECTIONS", 5)
REQUEST_TIMEOUT = envint("XPRA_CLIENT_REQUEST_TIMEOUT", 10)


class NetworkListener(StubClientSubsystem):
    """
    Mixin for adding listening sockets to the client,
    those can be used for
    - requesting disconnection
    - info request
    - control commands
    """
    __slots__ = (
        "_close_timers", "_potential_protocols", "bind_options", "client_socket_dirs", "local_bind",
        "mmap_group", "socket_permissions", "sockets", "listen_mode", "listening", "connection_handler",
    )
    PREFIX = "listener"

    def __init__(self, client=None):
        StubClientSubsystem.__init__(self, client)
        self.sockets: list[SocketListener] = []
        self._potential_protocols = []
        self._close_timers: dict[Any, int] = {}
        self.bind_options = {}
        self.local_bind = ()
        self.client_socket_dirs = ()
        self.mmap_group = ""
        self.socket_permissions = ""
        self.listen_mode = False
        self.listening = False
        self.connection_handler = self._new_connection

    def init(self, opts) -> None:
        self.bind_options = parse_bind_options(opts)
        self.local_bind = [bind for bind in opts.bind if bind != "auto"] if self.listen_mode else opts.bind
        self.client_socket_dirs = opts.socket_dirs if self.listen_mode else opts.client_socket_dirs
        self.mmap_group = opts.mmap_group
        self.socket_permissions = opts.socket_permissions

    def run(self) -> ExitValue:
        # a listener can only be started once:
        if not self.listening:
            self.listening = True
            start_thread(self.setup_sockets, "setup-sockets", daemon=True)
        return 0

    def cleanup(self) -> None:
        self.cleanup_sockets()

    def cleanup_sockets(self) -> None:
        ct = dict(self._close_timers)
        self._close_timers = {}
        for proto, tid in ct.items():
            self.source_remove(tid)
            proto.close()
        sockets = self.sockets
        close_sockets(sockets)
        self.sockets = []

    def setup_sockets(self) -> None:
        sleep(2)
        self.start_listen_sockets()

    def load(self) -> None:
        self.sockets = create_sockets(self.bind_options)
        log(f"setup_sockets() bind={self.local_bind}, client_socket_dirs={self.client_socket_dirs}")
        try:
            # don't use abstract sockets for clients:
            # (as these may collide with display numbers)
            bind = ["noabstract"] if csv(self.local_bind) == "auto" else self.local_bind
            local_sockets = setup_local_sockets(bind,
                                                self.client_socket_dirs, "",
                                                str(os.getpid()), True,
                                                self.mmap_group, self.socket_permissions,
                                                uid=getuid(), gid=getgid())
        except (OSError, InitExit, ImportError, ValueError) as e:
            log("setup_sockets() bind=%s, client_socket_dirs=%s",
                self.local_bind, self.client_socket_dirs, exc_info=True)
            log.warn("Warning: failed to create the client sockets:")
            log.warn(" %r", e)
        else:
            self.sockets += local_sockets
        if any(option in listener.options for listener in self.sockets for option in ENCRYPTION_OPTIONS):
            self.cleanup_sockets()
            raise InitExit(ExitCode.ENCRYPTION, "encryption cannot be used with the client's sockets")

    def get_info(self) -> dict[str, Any]:
        return {NetworkListener.PREFIX: {
            "sockets": tuple(str(sock) for sock in self.sockets), "listen-mode": self.listen_mode,
        }}

    def start_listen_sockets(self) -> None:
        for listener in self.sockets:
            log("start_listen_sockets() will add %s socket %s (%s)", listener.socktype, listener.socket, listener.address)
            self.idle_add(self.add_listen_socket, listener)

    def add_listen_socket(self, sock: SocketListener) -> None:
        log("add_listen_socket address=%s", sock.address)
        add_listen_socket(sock, None, self.connection_handler)

    def _new_connection(self, listener: SocketListener) -> bool:
        """
            Accept the new connection,
            verify that there aren't too many,
            start a thread to dispatch it to the correct handler.
        """
        log("_new_connection(%s)", listener)
        if self.client.exit_code is not None:
            log("ignoring new connection during shutdown")
            return False
        with log.trap_error(f"Error handling new {listener.socktype} connection"):
            self.handle_new_connection(listener)
        return self.client.exit_code is None

    def handle_new_connection(self, listener: SocketListener) -> None:
        socktype = listener.socktype
        if socktype == "named-pipe":
            from xpra.platform.win32.namedpipes.connection import NamedPipeConnection, log_new_pipe_connection
            conn = NamedPipeConnection(listener.socket.pipe_name, listener.socket.pending_handle, listener.options,
                                       server_side=True)
            log_new_pipe_connection(conn, conn.target)
            self.client.make_protocol(conn)
            return
        conn = accept_connection(listener, SOCKET_TIMEOUT)
        if conn is None:
            return
        # limit number of concurrent network connections:
        if len(self._potential_protocols) >= MAX_CONCURRENT_CONNECTIONS:
            log.error("Error: too many connections (%i)", len(self._potential_protocols))
            log.error(" ignoring new one: %s", conn.endpoint or conn)
            conn.close()
            return
        try:
            sockname = conn._socket.getsockname()
        except (AttributeError, OSError):
            sockname = ""
        log("handle_new_connection(%s) sockname=%s", listener, sockname)
        log_new_connection(conn, listener.address)
        self.accept_protocol(socktype, conn)

    def accept_protocol(self, socktype: str, conn) -> None:
        socktype = socktype.lower()
        protocol = SocketProtocol(conn, self.process_network_packet)
        # protocol.large_packets.append(b"info-response")
        protocol.socket_type = socktype
        self._potential_protocols.append(protocol)
        protocol.authenticators = ()
        protocol.start()
        # self.schedule_verify_connection_accepted(protocol, self._accept_timeout)

    def process_network_packet(self, proto, packet: Packet) -> None:
        log("process_network_packet: %s", packet)
        packet_type = packet.get_type()

        def close() -> None:
            if t := self._close_timers.pop(proto, 0):
                self.source_remove(t)
                proto.close()
            try:
                self._potential_protocols.remove(proto)
            except ValueError:
                pass

        if packet_type == HELLO:
            caps = typedict(packet.get_dict(1))
            proto.parse_remote_caps(caps)
            proto.enable_compressor_from_caps(caps)
            proto.enable_encoder_from_caps(caps)
            if request := caps.strget("request"):
                if not self.handle_hello_request(proto, request, caps):
                    log.info(f"{request!r} requests are not handled by this client")
                    proto.send_disconnect([ConnectionMessage.PROTOCOL_ERROR])
                return
        elif packet_type in (CONNECTION_LOST, GIBBERISH):
            close()
            return
        else:
            log.info("packet %r is not handled by this client", packet_type)
            proto.send_disconnect([ConnectionMessage.PROTOCOL_ERROR])
        # make sure the connection is closed:
        tid = self.timeout_add(REQUEST_TIMEOUT * 1000, close)
        self._close_timers[proto] = tid

    def handle_hello_request(self, proto, request: str, caps: typedict) -> bool:
        def hello_reply(data) -> None:
            proto.send_now(Packet(HELLO, data))

        if not is_request_allowed(proto, request):
            log.info("request %r is not handled by this client", request)
            proto.send_disconnect([ConnectionMessage.PROTOCOL_ERROR])
            return True

        if request == "info":
            def send_info() -> None:
                from xpra.platform.gui import get_session_type
                from xpra.util.system import platform_name
                info = self.client.get_info()
                info["network"] = get_network_caps()
                info["authentication"] = get_digest_caps()
                info["session-type"] = (get_session_type() or platform_name()) + " client"
                display = os.environ.get("WAYLAND_DISPLAY", "") or os.environ.get("DISPLAY", "")
                if display and POSIX and not OSX:
                    info["display"] = display
                hello_reply(info)

            # run in UI thread:
            self.idle_add(send_info)
            return True
        if request == "id":
            hello_reply(self.get_id_info())
            return True
        if request == "detach":
            def protocol_closed() -> None:
                self.client.disconnect_and_quit(ExitCode.OK, "network request")

            proto.send_disconnect([ConnectionMessage.DETACH_REQUEST], done_callback=protocol_closed)
            return True
        if request == "version":
            hello_reply({"version": version_str()})
            return True
        if request in ("show-menu", "show-about", "show-session-info"):
            fn = getattr(self.client, request.replace("-", "_"), None)
            if not fn:
                hello_reply({"error": "%s not found" % request})
            else:
                log.info(f"calling {fn}")
                self.idle_add(fn)
                hello_reply({})
            return True
        if request == "connect_test":
            hello_reply({})
            return True
        if request == "command":
            command = caps.strtupleget("command_request")
            log("command request: %s", command)

            def process_control() -> None:
                try:
                    if control := self.get_subsystem("control"):
                        code, response = control.process_control_command(proto, *command)
                    else:
                        code = ExitCode.UNSUPPORTED
                        response = "the control channel is disabled, start the client with --control=yes to enable it"
                except Exception as e:
                    code = ExitCode.FAILURE
                    response = str(e)
                hello_reply({"command_response": (int(code), response)})

            self.idle_add(process_control)
            return True
        return False

    def get_caps(self) -> dict[str, Any]:
        return {}

    def get_id_info(self) -> dict[str, Any]:
        # minimal information for identifying the session
        return {
            "session-type": "client",
            "session-name": self.client.session_name,
            "platform": sys.platform,
            "pid": os.getpid(),
            "machine-id": get_machine_id(),
            "version": XPRA_NUMERIC_VERSION[:FULL_INFO+1],
        }
