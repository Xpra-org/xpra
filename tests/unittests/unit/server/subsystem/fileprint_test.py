#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from xpra.net.packet_type import FILE_DATA_RESPONSE
from xpra.net.common import Packet
from xpra.net.control.common import ControlError
from xpra.exit_codes import ExitCode
from xpra.util.objects import AdHocStruct, typedict
from xpra.os_util import POSIX
from unit.test_util import silence_info
from unit.server.subsystem.servermixintest_util import ServerMixinTest


class FileMixinTest(ServerMixinTest):

    def create_test_sockets(self):
        if not POSIX:
            return ()
        # socktype, socket, sockpath, cleanup_socket
        return [
            ("socket", None, "/fake/path", None)
        ]

    def test_fileprint(self):
        from xpra.server.subsystem import file as filesubsystem
        opts = AdHocStruct()
        opts.file_transfer = "yes"
        opts.file_size_limit = "10"
        opts.printing = "yes"
        opts.open_files = "no"
        opts.open_url = "yes"
        opts.open_command = ""
        opts.lpadmin = "/usr/sbin/lpadmin"
        opts.lpinfo = "/usr/sbin/lpinfo"
        opts.add_printer_options = ""
        opts.postscript_printer = ""
        opts.pdf_printer = ""
        with silence_info(filesubsystem):
            self._test_mixin_class(filesubsystem.FileServer, opts)


class FileServerBehaviorTest(unittest.TestCase):

    class Owner:

        def __init__(self):
            self.subsystems = {}
            self._server_sources = {}
            self.source = None
            self.packet_handlers = {}
            self.legacy_aliases = {}

        def get_server_source(self, _proto):
            return self.source

        def add_packet_handler(self, packet_type, handler, _main_thread=False):
            self.packet_handlers[packet_type] = handler

        def add_legacy_alias(self, legacy_name, packet_type):
            self.legacy_aliases[legacy_name] = packet_type

    def setUp(self):
        from xpra.server.subsystem.file import FileServer

        self.owner = self.Owner()
        self.server = FileServer(self.owner)
        self.owner.subsystems["file"] = self.server
        self.server.file_transfer.init_attributes("yes", "1G", "yes", "yes", "yes", "")

    @staticmethod
    def make_source(uuid="client", file_size_limit=10**9, **attributes):
        source = SimpleNamespace(
            uuid=uuid,
            client_type="gtk",
            file_size_limit=file_size_limit,
            file_transfer=True,
            remote_file_transfer=True,
            printing=True,
            remote_printing=True,
            # run scheduled file work inline (synchronously) so the tests can assert
            # on `send_file` directly, without a real file worker thread / main loop:
            schedule_file_io=lambda fn, *args: fn(*args),
            send=MagicMock(),
            send_file=MagicMock(),
            send_open_url=MagicMock(return_value=True),
            notify_client=MagicMock(),
            _process_send=MagicMock(),
            _process_ack_chunk=MagicMock(),
            _process_send_chunk=MagicMock(),
            _process_data_request=MagicMock(),
            _process_data_response=MagicMock(),
        )
        for key, value in attributes.items():
            setattr(source, key, value)
        return source

    def test_packet_forwarding(self):
        source = self.make_source()
        self.owner.source = source
        packet = Packet("test")
        routes = (
            ("_process_send", "_process_send"),
            ("_process_ack_chunk", "_process_ack_chunk"),
            ("_process_send_chunk", "_process_send_chunk"),
            ("_process_data_request", "_process_data_request"),
            ("_process_data_response", "_process_data_response"),
        )
        for server_handler, source_handler in routes:
            with self.subTest(server_handler):
                getattr(self.server, server_handler)(object(), packet)
                getattr(source, source_handler).assert_called_once_with(packet)

        self.owner.source = None
        for server_handler, _source_handler in routes:
            with self.subTest(f"missing source: {server_handler}"):
                getattr(self.server, server_handler)(object(), packet)

    def test_packet_registration_and_legacy_aliases(self):
        self.server.init_packet_handlers()
        # `file-*` packets live on the subsystem, which the server's dispatcher routes to:
        self.assertIn("file-request", self.server.get_packet_types())
        self.assertEqual(self.owner.legacy_aliases["send-data-request"], "file-data-request")
        self.assertEqual(self.owner.legacy_aliases["send-data-response"], "file-data-response")

    def test_request_file_feature_is_namespaced(self):
        features = self.server.get_server_features(None)
        self.assertTrue(features["file"]["enabled"])
        self.assertTrue(features["file"]["request-file"])

    def test_request_file_readonly(self):
        for server_readonly, client_readonly in ((True, False), (False, True), (True, True)):
            with self.subTest(server_readonly=server_readonly, client_readonly=client_readonly):
                self.owner.readonly = server_readonly
                source = self.make_source(
                    effective_readonly=lambda: client_readonly,
                    schedule_file_io=MagicMock(),
                )
                self.owner.source = source
                self.server._process_request(object(), Packet("file-request", "~/.ssh/id_ed25519", False, "request-id"))
                source.schedule_file_io.assert_not_called()
                source.send_file.assert_not_called()

    def test_request_file_success(self):
        source = self.make_source()
        self.owner.source = source
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"requested data")
            f.flush()
            self.server._process_request(None, Packet("file-request", f.name, True))
        source.send_file.assert_called_once_with(
            f.name, "", b"requested data", 14, openit=True, send_id="",
            options={"request-file": (f.name, True)},
        )

    def test_request_file_echoes_send_id(self):
        source = self.make_source()
        self.owner.source = source
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"requested data")
            f.flush()
            self.server._process_request(None, Packet("file-request", f.name, False, "send-123"))
        source.send_file.assert_called_once_with(
            f.name, "", b"requested data", 14, openit=False, send_id="send-123",
            options={"request-file": (f.name, False)},
        )

    def test_unicode_filename_request_and_control(self):
        source = self.make_source()
        self.owner.source = source
        self.owner._server_sources = {source.uuid: source}
        filename = "r\u00e9sum\u00e9-\u65e5\u672c\u8a9e-\U0001f4c4.txt"
        data = b"unicode filename"
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, filename)
            with open(path, "wb") as f:
                f.write(data)

            self.server._process_request(None, Packet("file-request", path, False))
            source.send_file.assert_called_once_with(
                path, "", data, len(data), openit=False, send_id="",
                options={"request-file": (path, False)},
            )

            source.send_file.reset_mock()
            self.server.control_command_send_file(path, "false", source.uuid)
            source.send_file.assert_called_once_with(path, "", data, len(data), False, False)

    def test_request_file_missing_and_server_log_unset(self):
        source = self.make_source()
        self.owner.source = source
        with patch("xpra.server.subsystem.file.may_notify_client") as notify:
            self.server._process_request(None, Packet("file-request", "/missing/file", False))
            notify.assert_called_once()
            self.assertEqual(notify.call_args.args[2], "File not found")
            notify.reset_mock()
            with patch.dict(os.environ, {}, clear=True):
                self.server._process_request(
                    None, Packet("file-request", "${XPRA_SERVER_LOG}", False, "log-request"),
                )
            notify.assert_not_called()
        source.send_file.assert_not_called()
        source.send.assert_called_once_with(FILE_DATA_RESPONSE, "log-request", 0)

    def test_request_file_size_limits(self):
        source = self.make_source()
        self.owner.source = source
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"too large")
            f.flush()
            for local_limit, remote_limit in ((3, 100), (100, 3)):
                with self.subTest(local_limit=local_limit, remote_limit=remote_limit), \
                     patch("xpra.server.subsystem.file.may_notify_client") as notify:
                    self.server.file_transfer.file_size_limit = local_limit
                    source.file_size_limit = remote_limit
                    self.server._process_request(None, Packet("file-request", f.name, False))
                    self.assertEqual(notify.call_args.args[2], "File too large")
        source.send_file.assert_not_called()

    def test_request_file_load_failure(self):
        source = self.make_source()
        self.owner.source = source
        with tempfile.NamedTemporaryFile() as f, \
             patch("xpra.server.subsystem.file.load_binary_file", return_value=b""), \
             patch("xpra.server.subsystem.file.may_notify_client") as notify:
            self.server._process_request(None, Packet("file-request", f.name, False))
        source.send_file.assert_not_called()
        self.assertEqual(notify.call_args.args[2], "File cannot be read")

    def test_control_open_url(self):
        accepted = self.make_source("accepted")
        rejected = self.make_source("rejected")
        rejected.send_open_url.return_value = False
        unsupported = SimpleNamespace(uuid="unsupported")
        self.owner._server_sources = {
            accepted.uuid: accepted,
            rejected.uuid: rejected,
            unsupported.uuid: unsupported,
        }
        self.assertEqual(self.server.control_command_open_url("https://example.com"), "url sent to 1 clients")
        accepted.send_open_url.assert_called_once_with("https://example.com")
        rejected.send_open_url.assert_called_once_with("https://example.com")

    def test_control_send_file_filters_clients(self):
        accepted = self.make_source("accepted")
        unsupported = self.make_source("unsupported", remote_file_transfer=False)
        too_small = self.make_source("too-small", file_size_limit=2)
        self.owner._server_sources = {x.uuid: x for x in (accepted, unsupported, too_small)}
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"payload")
            f.flush()
            result = self.server.control_command_send_file(f.name, "false")
            accepted.send_file.assert_called_once_with(f.name, "", b"payload", 7, False, False)
        unsupported.send_file.assert_not_called()
        too_small.send_file.assert_not_called()
        self.assertIn("initiated", result)

    def test_control_print_preserves_job_metadata(self):
        source = self.make_source()
        self.owner._server_sources = {source.uuid: source}
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"print me")
            f.flush()
            self.server.control_command_print(
                f.name, "Office", source.uuid, 0, "Report", "copies=2", "invalid", "=ignored",
            )
            source.send_file.assert_called_once_with(
                f.name, "", b"print me", 8, True, True,
                {"printer": "Office", "title": "Report", "copies": "2"},
            )

    def test_control_file_errors(self):
        source = self.make_source()
        self.owner._server_sources = {source.uuid: source}
        with self.assertRaises(ControlError):
            self.server.control_command_send_file("/missing/file")
        with tempfile.NamedTemporaryFile() as empty:
            with self.assertRaises(ControlError):
                self.server.control_command_send_file(empty.name)
        with tempfile.NamedTemporaryFile() as large:
            large.write(b"large")
            large.flush()
            self.server.file_transfer.file_size_limit = 2
            with self.assertRaises(ControlError):
                self.server.control_command_send_file(large.name)

        self.owner._server_sources = {}
        with self.assertRaises(ControlError):
            self.server.control_command_open_url("https://example.com")


@unittest.skipUnless(POSIX, "requires POSIX printer forwarding")
class PrinterLandlockTest(unittest.TestCase):

    def get_paths(self, printing="yes", env=None):
        from xpra.server.subsystem.printer import PrinterServer
        printer = PrinterServer(SimpleNamespace(hello_request_handlers={}))
        printer.file_transfer.init_attributes("no", "1M", printing)
        with patch.dict("os.environ", env or {}, clear=True):
            return printer.get_landlock_paths()

    def test_disabled(self):
        self.assertEqual(self.get_paths("no"), {})

    def test_default_socket(self):
        self.assertEqual(self.get_paths(), {"socket": ("/run/cups", )})

    def test_cups_server_socket(self):
        self.assertEqual(self.get_paths(env={"CUPS_SERVER": "/shared/cups/cups.sock"}), {"socket": ("/shared/cups", )})
        # a remote cups server does not use a socket path:
        self.assertEqual(self.get_paths(env={"CUPS_SERVER": "localhost:631"}), {"socket": ("/run/cups", )})


class PrinterReadonlyTest(unittest.TestCase):

    def test_readonly_denies_printing_and_printer_devices(self):
        from xpra.server.subsystem.printer import PrinterServer

        for server_readonly, source_readonly, connection_readonly in (
            (True, False, False), (False, True, False), (False, False, True),
        ):
            with self.subTest(server=server_readonly, source=source_readonly, connection=connection_readonly):
                source = MagicMock()
                source.effective_readonly.return_value = source_readonly
                owner = SimpleNamespace(hello_request_handlers={}, readonly=server_readonly,
                                        get_server_source=lambda _proto: source)
                printer = PrinterServer(owner)
                printer.file_transfer.init_attributes("no", "1M", "yes")
                proto = SimpleNamespace(_conn=SimpleNamespace(options={"readonly": connection_readonly}))
                with patch.object(PrinterServer, "do_print_file") as do_print:
                    self.assertFalse(printer._handle_hello_request_print(proto, AdHocStruct()))
                    printer._process_file(proto, Packet("printer-file"))
                    printer._process_devices(proto, Packet("printer-devices", {}))
                do_print.assert_not_called()
                source.set_printers.assert_not_called()
                if server_readonly:
                    code, _message = printer.do_print_file(Packet("printer-file"))
                    self.assertEqual(code, ExitCode.UNSUPPORTED)

    def test_writable_printing(self):
        from xpra.server.subsystem.printer import PrinterServer

        source = MagicMock()
        source.effective_readonly.return_value = False
        owner = SimpleNamespace(hello_request_handlers={}, readonly=False, subsystems={},
                                get_server_source=lambda _proto: source, send_disconnect=MagicMock())
        printer = PrinterServer(owner)
        printer.file_transfer.init_attributes("no", "1M", "yes")
        proto = MagicMock(_conn=SimpleNamespace(options={"readonly": "no"}))
        with patch.object(PrinterServer, "do_print_file", return_value=(ExitCode.OK, "ok")) as do_print:
            self.assertTrue(printer._handle_hello_request_print(proto, typedict({"print": ("print", "job", b"data")})))
            printer._process_file(proto, Packet("printer-file", "job", b"data"))
        self.assertEqual(do_print.call_count, 2)
        printer._process_devices(proto, Packet("printer-devices", {}))
        source.set_printers.assert_called_once()


class PrinterDefinitionTest(unittest.TestCase):

    def setUp(self):
        try:
            from xpra.platform import pycups_printing
        except ImportError as e:
            raise unittest.SkipTest(f"pycups is not available: {e}") from None
        self.pycups = pycups_printing

    def add(self, definition):
        with patch.dict(self.pycups.UNPROBED_PRINTER_DEFS, clear=True):
            self.pycups.add_printer_def("application/pdf", definition)
            return dict(self.pycups.UNPROBED_PRINTER_DEFS)

    def test_driver(self):
        self.assertEqual(self.add("drv:///sample.drv/generic.ppd"), {"application/pdf": ["-m", "drv:///sample.drv/generic.ppd"]})

    def test_model(self):
        model = "lsb/usr/cupsfilters/Generic-PDF_Printer-PDF.ppd"
        self.assertEqual(self.add(model), {"application/pdf": ["-m", model]})

    def test_ppd_file(self):
        with tempfile.NamedTemporaryFile(suffix=".ppd") as f:
            self.assertEqual(self.add(f.name), {"application/pdf": ["-P", f.name]})

    def test_missing_ppd_file(self):
        self.assertEqual(self.add("/does/not/exist.ppd"), {})


def main():
    unittest.main()


if __name__ == '__main__':
    main()
