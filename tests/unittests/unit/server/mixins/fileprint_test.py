#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018-2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from xpra.util import AdHocStruct
from xpra.os_util import POSIX
from unit.test_util import silence_info
from unit.server.mixins.servermixintest_util import ServerMixinTest


class FilePrintMixinTest(ServerMixinTest):

    def test_readonly_print_packets(self):
        from xpra.server.mixins.fileprint import FilePrintServer
        server = SimpleNamespace(
            file_transfer=SimpleNamespace(printing=True),
            is_connection_readonly=Mock(return_value=True),
            get_server_source=Mock(),
        )
        proto = object()
        FilePrintServer._process_print(server, proto, ("print", "file", b"data"))
        FilePrintServer._process_printers(server, proto, ("printers", {}))
        FilePrintServer._process_send_file(server, proto, ("send-file", "file", "", True))
        server.get_server_source.assert_not_called()

    def test_readonly_control_print(self):
        from xpra.server.mixins.controlcommands import ServerBaseControlCommands
        server = SimpleNamespace(readonly=True, do_control_file_command=Mock())
        result = ServerBaseControlCommands.control_command_print(server, "file")
        self.assertIn("denied", result)
        server.do_control_file_command.assert_not_called()

    def create_test_sockets(self):
        if not POSIX:
            return ()
        return [
            #socktype, socket, sockpath, cleanup_socket
            ("socket", None, "/fake/path", None)
            ]

    def test_fileprint(self):
        from xpra.server.mixins import fileprint
        opts = AdHocStruct()
        opts.file_transfer = "yes"
        opts.file_size_limit = 10
        opts.printing = "yes"
        opts.open_files = "no"
        opts.open_url = "yes"
        opts.open_command = ""
        opts.lpadmin = "/usr/sbin/lpadmin"
        opts.lpinfo = "/usr/sbin/lpinfo"
        opts.add_printer_options = ""
        opts.postscript_printer = ""
        opts.pdf_printer = ""
        with silence_info(fileprint, "printlog"):
            self._test_mixin_class(fileprint.FilePrintServer, opts)

def main():
    unittest.main()


if __name__ == '__main__':
    main()
