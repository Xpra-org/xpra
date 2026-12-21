# This file is part of Xpra.
# Copyright (C) 2011 Serviware (Arthur Huillet, <ahuillet@serviware.com>)
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.
# pylint: disable-msg=E1101

import os.path
from typing import Any
from weakref import WeakKeyDictionary
from collections.abc import Sequence

from xpra.exit_codes import ExitCode
from xpra.server.source.file import FileConnection
from xpra.util.stats import to_std_unit, std_unit
from xpra.os_util import WIN32, POSIX
from xpra.util.str_fn import repr_ellipsized, csv
from xpra.auth.auth_helper import AuthDef
from xpra.util.objects import typedict
from xpra.net.common import Packet, packet_handler
from xpra.net.constants import ConnectionMessage
from xpra.net.file_transfer import FileTransferAttributes
from xpra.server.subsystem.stub import StubSubsystem
from xpra.server.source.printer import PrinterConnection
from xpra.net.packet_type import PRINT_DEVICES, HELLO, PRINTER_FILE
from xpra.log import Logger
from xpra.util.thread import start_thread

log = Logger("printing")

SAVE_PRINT_JOBS = os.environ.get("XPRA_SAVE_PRINT_JOBS", "")
# room for the other `printer-file` packet arguments (filename, title, options, etc):
PRINT_PACKET_OVERHEAD = 64 * 1024


def _save_print_job(filename: str, file_data: bytes) -> None:
    save_filename = os.path.join(SAVE_PRINT_JOBS, os.path.basename(filename))
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(save_filename, flags, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(file_data)
        log.info("saved print job to: %s", save_filename)
    except Exception as e:
        log.error("Error: failed to save print job to %s", save_filename)
        log.estr(e)


class PrinterServer(StubSubsystem):
    """
    Mixin for servers that can handle forwarded printers.
    Printer forwarding is only supported on Posix servers with the cups backend script.
    """
    __slots__ = (
        "add_printer_options", "file_transfer", "lpadmin", "lpinfo", "pdf_printer",
        "postscript_printer", "print_requests",
    )
    PREFIX = "printer"

    def __init__(self, server=None):
        StubSubsystem.__init__(self, server)
        self.lpadmin: str = ""
        self.lpinfo: str = ""
        self.add_printer_options = []
        # PrinterServer maintains its own FileTransferAttributes so that
        # `init_printing` can disable `printing` based on local conditions
        # (available sockets, configured auth) without affecting FileServer's
        # copy. Source classes look it up via the subsystem (see
        # source/printer.py).
        self.file_transfer = FileTransferAttributes()
        # the connections which have made a `print` request and may now send us the `printer-file`:
        self.print_requests: WeakKeyDictionary[Any, int] = WeakKeyDictionary()
        self.server.hello_request_handlers["print"] = self._handle_hello_request_print

    def init(self, opts) -> None:
        self.file_transfer.init_opts(opts, can_ask=False)
        self.lpadmin = opts.lpadmin
        self.lpinfo = opts.lpinfo
        self.add_printer_options = opts.add_printer_options
        # server-side printer handling is only for posix via pycups for now:
        self.postscript_printer = opts.postscript_printer
        self.pdf_printer = opts.pdf_printer

    def setup(self) -> None:
        # verify we have a local socket for printing:
        sockets = self.network.sockets
        unixsockets = [sock.address for sock in sockets if sock.socktype == "socket"]
        log("local unix domain sockets we can use for printing: %s", unixsockets)
        if not unixsockets and self.file_transfer.printing:
            if not WIN32:
                log.warn("Warning: no local sockets defined,")
                log.warn(" disabling printer forwarding")
            log("printer forwarding disabled")
            self.file_transfer.printing = False
        start_thread(self.init_printing, "init-printing", daemon=True)

    def get_landlock_paths(self) -> dict[str, Sequence[str]]:
        if not self.file_transfer.printing or not POSIX:
            return {}
        # `lpadmin` and `lpinfo` inherit the Landlock policy and connect to the cups server's socket,
        # which may be re-created, so allow its directory - which may be shared with another container:
        cups_server = os.environ.get("CUPS_SERVER", "")
        socket_dir = os.path.dirname(cups_server) if cups_server.startswith("/") else "/run/cups"
        return {"socket": (socket_dir, )}

    def get_server_features(self, source) -> dict[str, Any]:
        f = self.file_transfer.get_printer_features()
        if self.is_readonly() or getattr(source, "effective_readonly", lambda: False)():
            f["printing"] = False
        f["attributes"] = ("printer-info", "device-uri")
        return {PrinterServer.PREFIX: f}

    def get_info(self, _proto) -> dict[str, Any]:
        info = {}
        if POSIX:
            info.update({
                "lpadmin": self.lpadmin,
                "lpinfo": self.lpinfo,
                "add-printer-options": self.add_printer_options,
            })
        if self.file_transfer.printing:
            from xpra.platform.printing import get_info
            info.update(get_info())
        return {PrinterServer.PREFIX: info}

    def init_printing(self) -> None:
        printing = self.file_transfer.printing
        if not printing or WIN32:
            return
        try:
            from xpra.platform import pycups_printing
            pycups_printing.set_lpadmin_command(self.lpadmin)
            pycups_printing.set_lpinfo_command(self.lpinfo)
            pycups_printing.set_add_printer_options(self.add_printer_options)
            if self.postscript_printer:
                pycups_printing.add_printer_def("application/postscript", self.postscript_printer)
            if self.pdf_printer:
                pycups_printing.add_printer_def("application/pdf", self.pdf_printer)
            printer_definitions = pycups_printing.get_printer_definitions()
            printing = bool(printer_definitions)
            if printing:
                log.info("printer forwarding enabled using %s", " and ".join(
                    x.replace("application/", "") for x in printer_definitions))
            else:
                log.warn("Warning: no printer definitions found,")
                log.warn(" cannot enable printer forwarding")
        except ImportError as e:
            log("printing module is not installed: %s", e)
            printing = False
        except Exception:
            log.error("Error: failed to set lpadmin and lpinfo commands", exc_info=True)
            printing = False
        # verify that we can talk to the socket
        auth = self.get_subsystem("auth")
        socket_auth_classes: Sequence[AuthDef] = auth.auth_classes.get("socket", ()) if auth else ()
        if printing and socket_auth_classes:
            fail: list[str] = []
            for auth_class in socket_auth_classes:
                try:
                    # this should be the name of the auth module:
                    auth_name = auth_class[0]
                except (TypeError, IndexError):
                    auth_name = str(auth_class)
                if auth_name not in ("allow", "file", "hosts", "none", "peercred"):
                    fail.append(auth_name)
            if fail:
                log.warn("Warning: printer forwarding is not supported")
                log.warn(" with sockets using authentication modules %s", csv(fail))
                printing = False
        # update file transfer attributes since printing nay have been disabled here
        self.file_transfer.printing = printing
        log("init_printing() printing=%s", printing)

    def _handle_hello_request_print(self, proto, caps: typedict) -> bool:
        """
        The file itself follows in a `printer-file` packet, once we have replied:
        it would not fit in the hello packet (see `MODERN_INITIAL_PACKET_SIZE`).
        """
        size = typedict(caps.dictget("print")).intget("size")
        code, message = self.check_print_request(proto, size)
        if code != ExitCode.OK:
            self.send_print_hello(proto, {"code": int(code), "info": message})
            self.network.send_disconnect(proto, ConnectionMessage.DONE)
            return True
        # make room for the file:
        proto.max_packet_size = max(proto.max_packet_size, size + PRINT_PACKET_OVERHEAD)
        self.print_requests[proto] = size
        self.send_print_hello(proto, {"ready": True})
        return True

    def check_print_request(self, proto, size: int) -> tuple[ExitCode, str]:
        if not self.file_transfer.printing:
            return ExitCode.UNSUPPORTED, "printing is not enabled"
        if size <= 0:
            return ExitCode.PACKET_FAILURE, "invalid file size"
        limit = self.file_transfer.file_size_limit
        if (limit and size > limit) or size + PRINT_PACKET_OVERHEAD > proto.abs_max_packet_size:
            return ExitCode.FILE_TOO_BIG, "the file is too large: %sB" % std_unit(size)
        return ExitCode.OK, ""

    @staticmethod
    def send_print_hello(proto, printer: dict[str, Any]) -> None:
        # minimal hello:
        from xpra.net.packet_encoding import get_packet_encoding_caps
        hello = get_packet_encoding_caps()
        hello[PrinterServer.PREFIX] = printer
        proto.send_now(Packet(HELLO, hello))

    # registered in the pre-authentication "default" table, see `init_packet_handlers`:
    @packet_handler(PRINTER_FILE, manual=True)
    def _process_file(self, proto, packet: Packet) -> None:
        # this connection has no client source: it only made a `print` request
        try:
            expected_size = self.print_requests.pop(proto)
        except KeyError:
            log.warn("Warning: unexpected 'printer-file' packet from %s", proto)
            self.network.send_disconnect(proto, ConnectionMessage.PROTOCOL_ERROR, "unexpected 'printer-file' packet")
            return
        try:
            packet.check_len(3, 9)
            file_size = len(packet.get_bytes(2, expected_size))
            if file_size != expected_size:
                raise ValueError(f"print job is {file_size} bytes, expected {expected_size}")
        except (TypeError, ValueError) as e:
            message = f"invalid 'printer-file' packet: {e}"
            log.warn("Warning: %s", message)
            self.network.send_disconnect(proto, ConnectionMessage.PROTOCOL_ERROR, message)
            return
        code, message = self.do_print_file(packet)
        if code != ExitCode.OK:
            log.warn(message)
            self.network.send_disconnect(proto, ConnectionMessage.SERVER_ERROR, message)
            return
        self.network.send_disconnect(proto, ConnectionMessage.DONE, message)

    def do_print_file(self, packet: Packet) -> tuple[ExitCode, str]:
        # ie: from the xpraforwarder we call this command:
        # command = ["xpra", "print", "socket:/path/tosocket",
        #           filename, mimetype, source, title, printer, no_copies, print_options]
        assert self.file_transfer.printing
        # log("_process_print(%s, %s)", proto, packet)
        if len(packet) < 3:
            log.error("Error: invalid print packet, only %i arguments", len(packet))
            log.error(" %s", [repr_ellipsized(x) for x in packet])
            return ExitCode.PACKET_FAILURE, "invalid print packet format"
        filename = packet.get_str(1)
        file_data = packet.get_bytes(2)
        mimetype, source_uuid, title, printer, no_copies, print_options = "", "*", "unnamed document", "", 1, ""
        if len(packet) >= 4:
            mimetype = packet.get_str(3)
        if len(packet) >= 5:
            source_uuid = packet.get_str(4)
        if len(packet) >= 6:
            title = packet.get_str(5)
        if len(packet) >= 7:
            printer = packet.get_str(6)
        if len(packet) >= 8:
            no_copies = packet.get_u16(7)
        if len(packet) >= 9:
            print_options = packet.get_str(8)
        # parse and validate:
        if len(mimetype) >= 128:
            log.error("Error: invalid mimetype in print packet:")
            log.error(" %s", repr_ellipsized(mimetype))
            return ExitCode.UNSUPPORTED, "invalid mimetype"
        if not isinstance(print_options, dict):
            s = str(print_options)
            print_options = {}
            for x in s.split(" "):
                parts = x.split("=", 1)
                if len(parts) == 2:
                    print_options[parts[0]] = parts[1]
        log("process_print: %s", (filename, mimetype, "%s bytes" % len(file_data),
                                  source_uuid, title, printer, no_copies, print_options))
        log("process_print: got %s bytes for file %s", len(file_data), filename)
        # `do_send_file` computes the sha256 itself (per client), so we don't hash here:
        options = {
            "printer": printer,
            "title": title,
            "copies": no_copies,
            "options": print_options,
        }
        log("parsed printer options: %s", options)
        if SAVE_PRINT_JOBS:
            # a debug aid, off by default: this write stays on the calling thread
            _save_print_job(filename, file_data)

        sent = 0
        file_sources = self.get_sources_by_type(FileConnection)
        log("will try to send to %i clients: %s", len(file_sources), file_sources)
        for ss in file_sources:
            if source_uuid not in ("*", ss.uuid):
                log("not sending to %s (uuid=%s, wanted uuid=%s)", ss, ss.uuid, source_uuid)
                continue
            if not ss.printing:
                if source_uuid != '*':
                    log.warn("Warning: printing is not enabled for:")
                    log.warn(" %s", ss)
                else:
                    log("printing is not enabled for %s", ss)
                continue
            if not ss.printers:
                log.warn("Warning: client %s does not have any printers", ss.uuid)
                continue
            if printer not in ss.printers:
                log.warn("Warning: client %s does not have a '%s' printer", ss.uuid, printer)
                continue
            log("'%s' scheduled to %s for printing on '%s'", title or filename, ss, printer)
            # hash and compress the job on the client's file worker thread, off the
            # network parse thread (each client gets its own copy of the options):
            ss.schedule_file_io(ss.send_file, filename, mimetype, file_data, len(file_data),
                                True, True, dict(options))
            sent += 1
        unit_str, v = to_std_unit(len(file_data), unit=1024)
        message = "'%s' (%i%sB) scheduled to %i clients for printing" % (title or filename, v, unit_str, sent)
        log(message)
        return ExitCode.OK if sent > 0 else ExitCode.REMOTE_ERROR, message

    # `printer-devices` configures virtual printers (spawns `lpadmin`), so it
    # runs on the main thread rather than inline on the network parse thread:
    @packet_handler(PRINT_DEVICES, main_thread=True, enabled=lambda self: self.file_transfer.printing)
    def _process_devices(self, proto, packet: Packet) -> None:
        if not self.file_transfer.printing or WIN32:
            log.error("Error: received printer definitions data")
            log.error(" but this server does not support printer forwarding")
            return
        if self.is_readonly(proto):
            log.warn("Warning: printer devices denied by readonly mode")
            return
        ss = self.get_server_source(proto, PrinterConnection)
        if ss is None:
            return
        printers = packet.get_dict(1)
        auth = self.get_subsystem("auth")
        auth_class: Sequence[AuthDef] = auth.auth_classes.get("socket", ()) if auth else ()
        password_file: Sequence[str] = auth.password_file if auth else ()
        ss.set_printers(printers, password_file, auth_class)

    def init_packet_handlers(self) -> None:
        super().init_packet_handlers()
        if self.file_transfer.printing:
            # sent by `xpra print` connections, which have no client source,
            # so this cannot be one of our subsystem's (authenticated) packet handlers:
            self.server._default_packet_handlers[PRINTER_FILE] = self._process_file
