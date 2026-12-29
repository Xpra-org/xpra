# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
from typing import Any
from collections.abc import Sequence
from xpra.util.objects import typedict
from xpra.util.str_fn import repr_ellipsized
from xpra.util.env import envbool, envint
from xpra.os_util import get_machine_id, gi_import
from xpra.util.thread import is_main_thread
from xpra.auth.auth_helper import AuthDef
from xpra.net.printer_packet import parse_printers
from xpra.server.source.stub import StubClientConnection
from xpra.log import Logger

GLib = gi_import("GLib")

log = Logger("printing")

ADD_LOCAL_PRINTERS = envbool("XPRA_ADD_LOCAL_PRINTERS", False)
PRINTER_LOCATION_STRING = os.environ.get("XPRA_PRINTER_LOCATION_STRING", "via xpra")
MAX_PRINTERS = envint("XPRA_MAX_PRINTERS", 10)


def makeabs(filename: str) -> str:
    # convert to an absolute path since the backend may run as a different user:
    return os.path.abspath(os.path.expanduser(filename))


def find_auth_password_file(auth_defs: Sequence[AuthDef]) -> str:
    for auth in auth_defs:
        try:
            name, _, authclass, authoptions = auth
            filename = authoptions.get("file")
            log(f"file for {name} / {authclass} : {filename!r}")
            if filename:
                return filename
        except RuntimeError as e:
            log.error("Error locating authentication password file for printer backend:")
            log.error(f" attributes: {auth}")
            log.estr(e)
    return ""


class PrinterConnection(StubClientConnection):
    """
    Printer forwarding.
    `printing` / `remote_printing` / `remote_printing_ask` and the packets carrying
    the print jobs are all part of the same `FileTransferHandler` state as regular
    file transfers - which `FileConnection` owns, and which it mixes in whenever
    printing is advertised (see `FileConnection.is_needed`).
    So this subsystem has no `FileTransferHandler` of its own,
    it owns only the printer configuration state.
    """

    @classmethod
    def is_needed(cls, caps: typedict) -> bool:
        return bool(caps.dictget("printer"))

    def init_state(self) -> None:
        self.printers: dict[str, dict] = {}
        self.printers_added: set[str] = set()
        # the new printers have to wait for the old ones to be removed, as they may use the same cups queue:
        self.printers_removing: set[str] = set()
        self.printers_pending: dict[str, tuple[dict, dict]] = {}
        # printers whose `lpadmin` add is still in flight, by name:
        # a newer definition for the same cups queue has to wait for the
        # add to complete, then reconcile against `printers_wanted`
        # (the latest definition the client asked for):
        self.printers_adding: dict[str, dict] = {}
        self.printers_wanted: dict[str, dict] = {}
        # duplicated from clientinfo mixin
        self.machine_id = ""

    def cleanup(self) -> None:
        # disconnect cleanup may run in the network thread,
        # where the seccomp filter denies reading the machine-id and running `lpadmin`:
        if is_main_thread():
            self.remove_printers()
        else:
            GLib.idle_add(self.remove_printers)

    def parse_client_caps(self, c: typedict) -> None:
        # `parse_printer_caps` comes from the `FileConnection` half of this instance:
        self.parse_printer_caps(c)
        self.machine_id = c.strget("machine_id")

    def get_info(self) -> dict[str, Any]:
        return {
            "printer": {
                "devices": self.printers,
                "printing": self.printing,
                "printing-ask": self.printing_ask,
            },
        }

    def init_from(self, _protocol, server) -> None:
        # no `init_attributes()` here: the file-transfer attributes are shared with
        # `FileConnection` (same instance), which is the subsystem that owns them
        self.unix_socket_paths: list[str] = server.network.unix_socket_paths
        # `PrinterServer` owns its own copy of the file-transfer attrs
        # (`setup` / `init_printing` may disable `printing` based on local sockets/auth):
        file_transfer = server.subsystems["printer"].file_transfer
        self.printing = file_transfer.printing
        self.printing_ask = file_transfer.printing_ask

    ######################################################################
    # printing:
    def set_printers(self, printers: dict, password_file: Sequence[str], auth_defs: Sequence[AuthDef]) -> None:
        log("set_printers%s for %s", (tuple(printers), password_file, auth_defs), self)
        if len(printers) > MAX_PRINTERS:
            # each printer we add runs `lpadmin`:
            log.warn("Warning: too many printers, only forwarding the first %i out of %i", MAX_PRINTERS, len(printers))
            printers = dict(tuple(printers.items())[:MAX_PRINTERS])
        printers, rejected = parse_printers(printers)
        for name, reason in rejected.items():
            log.warn("Warning: ignoring client printer %s", repr_ellipsized(name))
            log.warn(" %s", reason)
        self.printers_wanted = dict(printers)
        if self.machine_id == get_machine_id() and not ADD_LOCAL_PRINTERS:
            self.printers = printers
            log("local client with identical machine id,")
            log(" not configuring local printers")
            return
        if not self.uuid:
            log.warn("Warning: client did not supply a UUID,")
            log.warn(" printer forwarding cannot be enabled")
            return
        # remove the printers no longer defined
        # or those whose definition has changed (and we will re-add them):
        modified: list[str] = []
        for k in tuple(self.printers.keys()):
            cpd = self.printers.get(k)
            npd = printers.get(k)
            if cpd == npd:
                # unchanged: make sure we don't try adding it again:
                printers.pop(k, None)
                continue
            if npd is None:
                log(f"printer {k} no longer exists")
            else:
                log(f"printer {k} has been modified:")
                log(f" was {cpd}")
                log(f" now {npd}")
            # remove it:
            self.printers.pop(k, None)
            modified.append(k)
        # expand it here so the xpraforwarder doesn't need to import anything xpra:
        attributes = {
            "display": os.environ.get("DISPLAY", ""),
            "source": self.uuid,
        }

        auth_password_file = find_auth_password_file(auth_defs) if auth_defs else ""
        if auth_password_file or password_file:
            attributes["password-file"] = makeabs(auth_password_file or password_file[0])
        # if we can, tell it exactly where to connect:
        if self.unix_socket_paths:
            # prefer sockets in public paths:
            attributes["socket-path"] = self.choose_socket_path()
        log("printer attributes: %s", attributes)
        self.printers_pending = {printer: (props, attributes) for printer, props in printers.items()}
        self.printers_removing.update(modified)
        for k in modified:
            self.remove_printer(k)
        self.add_pending_printers()

    def add_pending_printers(self) -> None:
        if self.printers_removing:
            log("add_pending_printers() waiting for %s", self.printers_removing)
            return
        for printer, (props, attributes) in tuple(self.printers_pending.items()):
            if printer in self.printers:
                self.printers_pending.pop(printer, None)
                continue
            # cups queue names are not case-sensitive, so a printer cannot
            # be added while another definition for the same queue is
            # still being added: it would be skipped as a duplicate
            # and never registered. Wait for the add to complete,
            # it reconciles against the latest wanted definition:
            adding = next((name for name in self.printers_adding if name.lower() == printer.lower()), None)
            if adding is not None:
                if adding == printer and self.printers_adding[adding] == props:
                    # this exact definition is already being added:
                    self.printers_pending.pop(printer, None)
                else:
                    log("add_pending_printers() %s waiting for %s to be added", printer, adding)
                continue
            self.printers_pending.pop(printer, None)
            self.setup_printer(printer, props, attributes)

    def choose_socket_path(self) -> str:
        assert self.unix_socket_paths
        for d in ("/run/", "/var/", "/tmp/"):
            for x in self.unix_socket_paths:
                if x.startswith(d):
                    return x
        return self.unix_socket_paths[0]

    def setup_printer(self, printer: str, props_dict: dict, attributes: dict) -> None:
        from xpra.platform.pycups_printing import add_printer  # pylint: disable=import-outside-toplevel
        props = typedict(props_dict)
        info = props.strget("printer-info")
        attrs = attributes.copy()
        attrs["remote-printer"] = printer
        location = PRINTER_LOCATION_STRING
        if self.hostname:
            location = f"on {self.hostname}"
            if PRINTER_LOCATION_STRING:
                # ie: on FOO (via xpra)
                location = f"on {self.hostname} ({PRINTER_LOCATION_STRING})"
        self.printers_adding[printer] = props_dict
        try:
            def printer_added() -> None:
                self.printers_adding.pop(printer, None)
                if self.printers_wanted.get(printer) != props_dict:
                    # the client changed its mind while this add was in
                    # flight (renamed, modified or removed the printer):
                    # don't register the stale definition, remove the
                    # queue and let the pending printers be added:
                    log.info(f"the remote printer {printer!r} was superseded while it was being added")
                    self.printers_added.add(printer)
                    self.printers_removing.add(printer)
                    self.remove_printer(printer)
                    return
                # once the printer has been added, register it in the list
                # (so it will be removed on exit)
                log.info(f"the remote printer {printer!r} has been configured")
                self.printers[printer] = props_dict
                self.printers_added.add(printer)

            def printer_add_exit() -> None:
                # `lpadmin` has finished, successfully or not:
                self.printers_adding.pop(printer, None)
                self.add_pending_printers()

            add_printer(printer, props, info, location, attrs,
                        success_cb=printer_added, exit_cb=printer_add_exit)
        except Exception as e:
            self.printers_adding.pop(printer, None)
            log.warn(f"Warning: failed to add virtual printer {printer!r}")
            log.warn(" %s", e)
            log("setup_printer(%s, %s, %s)", printer, props, attributes, exc_info=True)
            self.add_pending_printers()

    def remove_printers(self) -> None:
        if self.machine_id == get_machine_id() and not ADD_LOCAL_PRINTERS:
            return
        self.printers = {}
        self.printers_pending = {}
        # any add still in flight is now superseded and will be
        # removed when it completes, see `printer_added`:
        self.printers_wanted = {}
        for k in tuple(self.printers_added):
            self.remove_printer(k)

    def remove_printer(self, printer: str) -> None:
        def printer_removed() -> None:
            self.printers_removing.discard(printer)
            self.add_pending_printers()

        try:
            self.printers_added.remove(printer)
        except KeyError:
            log("not removing printer '%s' - since we didn't add it", printer)
            printer_removed()
        else:
            try:
                from xpra.platform.pycups_printing import remove_printer
                remove_printer(printer, exit_cb=printer_removed)
                log.info(f"removed remote printer {printer!r}")
            except Exception as e:
                log("remove_printer(%s)", printer, exc_info=True)
                log.error(f"Error: failed to remove printer {printer!r}:")
                log.estr(e)
                printer_removed()
