# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from time import monotonic
from typing import Any
from collections.abc import Sequence

from xpra.net.common import FULL_INFO
from xpra.net.constants import ConnectionMessage
from xpra.os_util import valid_uuid
from xpra.server.common import is_readonly_source
from xpra.server.subsystem.stub import StubSubsystem
from xpra.util.background_worker import add_work_item
from xpra.util.env import envbool
from xpra.util.objects import typedict, merge_dicts
from xpra.log import Logger

log = Logger("server")
netlog = Logger("network")
READ_AHEAD = envbool("XPRA_SESSION_READ_AHEAD", False)


class ClientSessionServer(StubSubsystem):
    """
    Owns accepted Xpra client sources and their UI-session lifecycle.
    """
    __slots__ = ("sources", "ui_driver")
    PREFIX = "client-session"

    def __init__(self, server=None):
        super().__init__(server)
        self.sources: dict = {}
        self.ui_driver = None

    def _lookup_server_source(self, proto):
        return self.sources.get(proto)

    def get_sources_by_type(self, atype=object, exclude=None) -> Sequence:
        return tuple(
            ss for ss in self.sources.values()
            if isinstance(ss, atype) and (exclude is None or ss.uuid != exclude.uuid)
        )

    def is_authenticated(self, proto) -> bool:
        return proto in self.sources

    @staticmethod
    def get_client_connection_class(caps: typedict) -> type:
        from xpra.server.source.factory import get_client_connection_class
        return get_client_connection_class(caps)

    def hello_oked(self, proto, caps: typedict) -> bool:
        if self.get_server_source(proto):
            log.warn("Warning: received another 'hello' packet")
            log.warn(" from an existing connection: %s", proto)
            return True
        if not self.server.sanity_checks(proto, caps):
            log("client failed sanity checks")
            return True

        def drop_client(reason="unknown", *args) -> None:
            self.network.disconnect_client(proto, reason, *args)

        cc_class = self.get_client_connection_class(caps)
        ss = cc_class(proto, drop_client, self.server, self.server.setting_changed)
        log("process_hello clientconnection=%s", ss)
        try:
            ss.parse_hello(caps)
        except Exception:
            ss.close()
            raise
        self.sources[proto] = ss
        self.network.accept_protocol(proto, caps)
        self.idle_add(self.process_hello_ui, ss, caps)
        return True

    def process_hello_ui(self, ss, caps: typedict) -> None:
        if ss.is_closed():
            # the connection was lost and cleaned up before this callback ran:
            log("process_hello_ui: %s is already closed", ss)
            return

        def reject(*args) -> None:
            if proto := ss.protocol:
                self.network.disconnect_client(proto, *args)

        def closing() -> None:
            reject(ConnectionMessage.CONNECTION_ERROR, "server is shutting down")

        try:
            if self.server._closing:
                closing()
                return
            if err := self.server.parse_hello(ss, caps):
                reject(*err.split(":"))
                return
            self.server.send_hello(ss)
            log.info("Handshake complete; enabling connection")
            self.server.server_event("handshake-complete")
            self.server.notify_new_user(ss)
            self.server.add_new_client(ss, caps)
            self.server.send_initial_data(ss)
            self.server.client_startup_complete(ss)
            if self.server._closing:
                closing()
        except Exception:
            log("process_hello_ui%s", (ss, caps))
            log.error("Error: processing new connection from %s:", ss.protocol or ss, exc_info=True)
            reject("error accepting new connection")

    def client_startup_complete(self, ss) -> None:
        if READ_AHEAD:
            from xpra.net.protocol.socket_handler import SocketProtocol
            proto = ss.protocol
            # No read-ahead for initial protocol negotiation, proxies or framed transports.
            if type(proto) is SocketProtocol and getattr(proto, "socket_type", "") in ("socket", "tcp"):
                proto.read_ahead = min(8192, proto.read_buffer_size)
        ss.startup_complete()
        self.server.server_event("startup-complete", ss.uuid)

    def cleanup_client_protocol(self, protocol):
        if source := self.sources.pop(protocol, None):
            self.server.cleanup_source(source)
            if ssh_agent := self.get_subsystem("ssh-agent"):
                ssh_agent.may_update_agent_symlinks(source)
            if mdns := self.get_subsystem("mdns"):
                add_work_item(mdns.mdns_update)
        return source

    def do_cleanup_source(self, source) -> None:
        ptype = "xpra"
        if FULL_INFO > 0:
            ptype = getattr(source, "client_type", "") or "xpra"
        self.server.server_event("connection-lost", source.uuid)
        self.server.emit("client-exited", source)
        remaining_sources = tuple(self.sources.values())
        if self.ui_driver == source.uuid:
            # we may be running in the network thread,
            # but the `new-ui-driver` handlers may access the display (ie: clipboard):
            self.idle_add(self.replace_ui_driver, source.uuid)
        source.close()
        netlog("cleanup_source(%s) remaining sources: %s", source, remaining_sources)
        netlog.info("%s client %i disconnected.", ptype, source.counter)
        if not remaining_sources:
            self.idle_add(self.server.last_client_exited)

    def replace_ui_driver(self, uuid: str) -> None:
        """ the client that was driving the session has gone,
            hand it over to the remaining client if there is only one,
            readonly clients cannot drive the session """
        if self.ui_driver != uuid:
            log("replace_ui_driver(%s) another client has taken over: %s", uuid, self.ui_driver)
            return
        remaining_sources = tuple(self.sources.values())
        if any(ss.uuid == uuid for ss in remaining_sources):
            # the same client has already reconnected:
            log("replace_ui_driver(%s) client has reconnected", uuid)
            return
        candidates = tuple(ss for ss in remaining_sources if not is_readonly_source(ss))
        self.set_ui_driver(candidates[0] if len(candidates) == 1 else None)

    def last_client_exited(self) -> None:
        sharing = self.get_subsystem("sharing")
        exit_with_client = bool(sharing and sharing.exit_with_client)
        netlog("last_client_exited() exit_with_client=%s", exit_with_client)
        self.server.emit("last-client-exited")
        if exit_with_client and not self.server._closing:
            netlog.info("Last client has disconnected, terminating")
            self.server.clean_quit(False)

    def sanity_checks(self, proto, caps: typedict) -> bool:
        for attr in ("uuid", "session-id"):
            # these are used as identifiers everywhere, including in filenames:
            value = caps.strget(attr)
            if value and not valid_uuid(value):
                # don't echo the value back
                log.warn(f"Warning: rejecting client with an invalid {attr!r} value")
                self.network.send_disconnect(proto, f"invalid {attr!r} value")
                return False
        if server_uuid := caps.strget("server_uuid"):
            if server_uuid == self.server.subsystems["id"].uuid:
                self.network.send_disconnect(proto, "cannot connect a client running on the same display"
                                             " that the server it connects to is managing - this would create a loop!")
                return False
            log.warn("Warning: this client is running nested")
            log.warn(f" in the Xpra server session {server_uuid!r}")
        return True

    def set_ui_driver(self, source) -> None:
        if source and self.ui_driver == source.uuid:
            return
        log("new ui driver: %s", source)
        self.ui_driver = source.uuid if source else None
        self.server.emit("new-ui-driver", source)

    def disconnect_all(self) -> None:
        protocols = self.network.get_all_protocols()
        log("disconnect_all() all protocols=%s", protocols)
        for protocol in protocols:
            self.network.disconnect_client(protocol, ConnectionMessage.DETACH_REQUEST)

    def get_sources_info(self, proto, client_uuids: Sequence[str] = ()) -> dict[str, Any]:
        log("ClientSessionServer.get_sources_info%s", (proto, client_uuids))
        start = monotonic()
        server_sources = tuple(self.sources.values())
        if client_uuids:
            server_sources = tuple(ss for ss in server_sources if ss.uuid in client_uuids)
        pending = tuple(p for p in self.network._potential_protocols if not p.disconnecting)
        info: dict[str, Any] = {
            "clients": {
                "": sum(1 for p in self.sources if p != proto),
                "unauthenticated": sum(
                    1 for p in pending
                    if p is not proto and p not in self.sources
                ),
            },
        }
        log("unauthenticated protocols:")
        for i, p in enumerate(pending):
            log(f"{i:3} : {p}={p.get_info()}")
        cinfo = {}
        for i, ss in enumerate(server_sources):
            sinfo = ss.get_info()
            sinfo["ui-driver"] = self.ui_driver == ss.uuid
            cinfo[i] = sinfo
        merge_dicts(info, {"client": cinfo})
        log("ClientSessionServer.get_sources_info took %ims", (monotonic() - start) * 1000)
        return info
