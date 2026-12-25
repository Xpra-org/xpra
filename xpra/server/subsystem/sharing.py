# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.
# pylint: disable-msg=E1101

from typing import Any
from collections.abc import Callable

from xpra.util.objects import typedict
from xpra.server.subsystem.stub import StubSubsystem
from xpra.net.common import Packet, packet_handler
from xpra.util.parsing import parse_bool_or, parse_sharing, print_bool
from xpra.net.constants import ConnectionMessage
from xpra.net.packet_type import SHARING_LOCK, SHARING_TOGGLE
from xpra.log import Logger

log = Logger("server", "sharing")


def parse_control_value(name: str, value, parser: Callable[[str], bool | None]) -> bool | None:
    """ `None` means "auto": the clients can choose """
    parsed = parser(str(value))
    if parsed is None and str(value).lower().strip() != "auto":
        # don't let a typo unlock the session:
        from xpra.net.control.common import ControlError
        raise ControlError(f"invalid {name} value {value!r}, use 'yes', 'no' or 'auto'")
    return parsed


class SharingServer(StubSubsystem):
    """
    Adds management of sharing and locking of sessions
    """
    __slots__ = ("exit_with_client", "lock", "sharing")
    PREFIX = "sharing"

    def __init__(self, server=None):
        StubSubsystem.__init__(self, server)
        self.sharing: bool | None = None
        self.lock: bool | None = None
        self.exit_with_client = False

    def init(self, opts) -> None:
        # `sync` is just `yes` as far as the server is concerned,
        # the clients decide if they want their window geometry synchronized:
        # (the `combine` value is applied by the display subsystem, which owns the virtual display)
        self.sharing = parse_sharing(opts.sharing)
        self.lock = opts.lock
        self.exit_with_client = opts.exit_with_client

    def setup(self) -> None:
        self.add_sharing_control_commands()

    def add_sharing_control_commands(self) -> None:
        ac = self.args_control
        ac("set-lock", "modify the lock attribute", min_args=1, max_args=1)
        ac("set-sharing", "modify the sharing attribute", min_args=1, max_args=1)
        self.server.hello_request_handlers["detach"] = self._handle_hello_request_detach

    def _handle_hello_request_detach(self, proto, _caps: typedict) -> bool:
        # noinspection PySimplifyBooleanCheck
        if self.lock is True:
            log("cannot detach: session is locked")
            self.network.disconnect_client(proto, ConnectionMessage.SESSION_BUSY, "this session is locked")
            return True
        count = locked = 0
        for p, ss in tuple(self.server._server_sources.items()):
            if p != proto:
                # the clients can only lock the session if the server's `lock` option is `auto`,
                # weak dependency on `SharingConnection` mixin:
                if self.lock is None and getattr(ss, "lock", False):
                    locked += 1
                else:
                    log("handle_sharing: detaching %s", ss)
                    self.network.disconnect_client(p, ConnectionMessage.DETACH_REQUEST)
                    count += 1
        message = f"{count} clients have been disconnected"
        if locked:
            message += f", {locked} still have it locked"
        self.network.disconnect_client(proto, ConnectionMessage.DONE, message)
        return True

    def get_sharing_info(self) -> dict[str, Any]:
        return {
            "sharing": self.sharing is not False,
            "sharing-toggle": self.sharing is None,
            "lock": self.lock is not False,
            "lock-toggle": self.lock is None,
        }

    def get_info(self, _source=None) -> dict[str, Any]:
        return self.get_sharing_info()

    def get_server_features(self, _source) -> dict[str, Any]:
        return self.get_sharing_info()

    def parse_hello(self, source, c: typedict) -> str | ConnectionMessage:
        if not c.boolget("steal", True) and self.server._server_sources:
            return f"{ConnectionMessage.SESSION_BUSY}:this session is already active"

        # If we accept this connection, we may disconnect previous one(s)
        sharing = getattr(source, "share", True)
        uuid = source.uuid

        def drop_older_client() -> None:
            if uuid:
                for p, ss in tuple(self.server._server_sources.items()):
                    if ss != source and ss.uuid == uuid and not p.is_closed():
                        log("uuid %s is the same as %s", uuid, ss)
                        log("existing sources: %s", existing_sources)
                        self.network.disconnect_client(p, ConnectionMessage.NEW_CLIENT, "new connection from the same uuid")

        existing_sources = set(ss for ss in self.server._server_sources.values() if (ss != source and (uuid == "" or ss.uuid != uuid)))
        is_existing_client = uuid and any(ss.uuid == uuid for ss in existing_sources)

        log("checking sharing lock=%s, sharing=%s, existing sources=%s, is existing client=%s",
            self.lock, self.sharing, existing_sources, is_existing_client)
        if not existing_sources:
            log("no sharing conflicts: no other sources")
            drop_older_client()
            return ""

        # there are other clients connected,
        # figure out if we can share or take the session

        all_sharing = all((getattr(ss, "share", True) or not ss.requires_sharing()) for ss in existing_sources)
        if self.sharing is True or (self.sharing is None and sharing and all_sharing):
            log("sharing=%s, all_sharing=%s", self.sharing, all_sharing)
            drop_older_client()
            return ""

        locked = tuple(ss for ss in existing_sources if getattr(ss, "lock", False))
        if self.lock is True or (self.lock is None and locked):
            log("session is locked (lock=%s, locked=%s", self.lock, locked)
            return f"{ConnectionMessage.SESSION_BUSY}:this session is locked"

        # sharing and lock checks have passed, so we will accept this client,
        # but we may need to disconnect other clients first,
        # start by dropping older connections from the same client:
        drop_older_client()
        share_count = 0
        disconnected = []
        req_sharing = source.requires_sharing()
        log("new client: %s.requires_sharing()=%s", source, req_sharing)
        for p, ss in tuple(self.server._server_sources.items()):
            log("sharing, checking %s:", ss)
            if ss == source or uuid and ss.uuid == uuid:
                log("same source: %s", ss)
                continue
            # noinspection PySimplifyBooleanCheck
            if self.sharing is True:
                log("sharing all")
                share_count += 1
            elif self.sharing is False:
                log("not sharing, required by source %s: %s", source, req_sharing)
                if req_sharing:
                    self.network.disconnect_client(p, ConnectionMessage.NEW_CLIENT, "this session does not allow sharing")
                    disconnected.append(ss)
                else:
                    share_count += 1
            else:
                # `None` means "auto"
                assert self.sharing is None
                if ss.requires_sharing() and req_sharing and not sharing:
                    log("auto-sharing %s.sharing=%s, %s.sharing=%s", source, req_sharing, source, sharing)
                    self.network.disconnect_client(p, ConnectionMessage.NEW_CLIENT, "the new client does not wish to share")
                    disconnected.append(ss)
                elif not getattr(ss, "share", True) and req_sharing:
                    log("auto-sharing sharing required but not enabled for %s", ss)
                    self.network.disconnect_client(p, ConnectionMessage.NEW_CLIENT, "this client had not enabled sharing")
                    disconnected.append(ss)
                else:
                    log("auto-sharing for %s", ss)
                    share_count += 1

        log("sharing checked - share_count=%s", share_count)
        # don't accept this connection if we're going to exit-with-client:
        if disconnected and self.exit_with_client:
            live = tuple(ss for ss in self.server._server_sources.values() if ss != source and ss not in disconnected)
            if not live:
                return f"{ConnectionMessage.SERVER_SHUTDOWN}:last client has exited"
        return ""

    @packet_handler(SHARING_TOGGLE)
    def _process_toggle(self, proto, packet: Packet) -> None:
        ss = self.get_server_source(proto)
        if not ss:
            return
        if self.sharing is not None:
            log.warn(f"Warning: ignoring sharing request from client {ss.counter}")
            log.warn(f" sharing is always {'enabled' if self.sharing else 'disabled'} on this server")
            return
        sharing = packet.get_bool(1)
        log("client %i set sharing to %s", ss.counter, sharing)
        ss.share = sharing
        if not sharing:
            # disconnect other users:
            for p, ss in tuple(self.server._server_sources.items()):
                if p != proto:
                    self.network.disconnect_client(p, ConnectionMessage.DETACH_REQUEST,
                                                   f"client {ss.counter} no longer wishes to share the session")

    @packet_handler(SHARING_LOCK)
    def _process_lock(self, proto, packet: Packet) -> None:
        ss = self.get_server_source(proto)
        if not ss:
            return
        if self.lock is not None:
            log.warn(f"Warning: ignoring lock request from client {ss.counter}")
            log.warn(f" locking is always {'enabled' if self.lock else 'disabled'} on this server")
            return
        ss.lock = packet.get_bool(1)
        log("lock set to %s for client %i", ss.lock, ss.counter)

    #########################################
    # Control Commands
    #########################################

    def control_command_set_lock(self, lock) -> str:
        self.lock = parse_control_value("lock", lock, lambda value: parse_bool_or("lock", value))
        self.setting_changed("lock", self.lock is not False)
        self.setting_changed("lock-toggle", self.lock is None)
        return f"lock set to {print_bool('lock', self.lock)}"

    def _sharing_clients(self, exclude=None) -> dict[int, Any]:
        """Returns {counter: proto} for all connected clients that require sharing, excluding `exclude`."""
        return {
            getattr(ss, "counter", 0): proto
            for proto, ss in tuple(self.server._server_sources.items())
            if ss is not exclude and ss.requires_sharing()
        }

    def control_command_set_sharing(self, sharing) -> str:
        sharing = parse_control_value("sharing", sharing, parse_sharing)
        message = f"sharing set to {print_bool('sharing', sharing)}"
        if sharing == self.sharing:
            return message
        self.sharing = sharing
        self.setting_changed("sharing", sharing is not False)
        self.setting_changed("sharing-toggle", sharing is None)
        if sharing is False:
            # keep only the first-connected client that requires sharing
            sharing_clients = self._sharing_clients()
            n = len(sharing_clients)
            if n > 1:
                for c in sorted(sharing_clients)[1:]:
                    self.network.disconnect_client(sharing_clients[c], ConnectionMessage.SESSION_BUSY,
                                                   "this session is no longer shared")
                message += f", disconnected {n - 1} clients"
        return message
