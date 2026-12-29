#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from unittest.mock import patch, MagicMock

from xpra.server.source import printer
from xpra.server.source.printer import PrinterConnection


def setup_printer(name: str, props: dict, hostname="host") -> tuple:
    pc = PrinterConnection()
    pc.init_state()
    pc.hostname = hostname
    # a stand-in module, so this does not require pycups:
    pycups_printing = MagicMock()
    with patch.dict(sys.modules, {"xpra.platform.pycups_printing": pycups_printing}):
        pc.setup_printer(name, props, {})
    add_printer = pycups_printing.add_printer
    add_printer.assert_called_once()
    return add_printer.call_args.args


class PrinterConnectionTest(unittest.TestCase):

    def test_location(self):
        args = setup_printer("printer", {})
        self.assertEqual(args[3], f"on host ({printer.PRINTER_LOCATION_STRING})")
        with patch.object(printer, "PRINTER_LOCATION_STRING", ""):
            args = setup_printer("printer", {})
        self.assertEqual(args[3], "on host")

    def test_printers_are_validated(self):
        pc = PrinterConnection()
        pc.init_state()
        pc.machine_id = "not-this-machine"
        pc.uuid = "client-uuid"
        pc.hostname = "host"
        pc.unix_socket_paths = ()
        pycups_printing = MagicMock()

        def set_printers(printers: dict) -> list:
            pycups_printing.reset_mock()
            with patch.dict(sys.modules, {"xpra.platform.pycups_printing": pycups_printing}):
                pc.set_printers(printers, (), ())
            for call in pycups_printing.add_printer.call_args_list:
                call.kwargs["success_cb"]()
            return [call.args for call in pycups_printing.add_printer.call_args_list]

        uri = "ipp://10.0.0.1/printers/office"
        added = set_printers({
            "Office": {"printer-info": "Laser\x1b[2J\nJet", "device-uri": uri, "mimetypes": ["application/pdf"]},
            "OFFICE": {}, "": {}, "Bad\n": {}, "Other": "not-a-dict",
        })
        self.assertEqual([args[0] for args in added], ["Office"])
        self.assertEqual(added[0][2], "Laser[2J Jet")
        # `lpadmin` arguments are visible to the other users:
        self.assertNotIn(uri, repr(added))
        # nothing we use has changed:
        self.assertEqual(set_printers({
            "Office": {"printer-info": "Laser[2J Jet", "device-uri": "usb://", "mimetypes": ("application/pdf", )},
        }), [])
        pycups_printing.remove_printer.assert_not_called()

    def test_modified_printers_wait_for_removal(self):
        for removal in ("completes", "fails", "is interrupted"):
            with self.subTest(removal=removal):
                pc = PrinterConnection()
                pc.init_state()
                pc.machine_id = "not-this-machine"
                pc.uuid = "client-uuid"
                pc.hostname = "host"
                pc.unix_socket_paths = ()
                pycups_printing = MagicMock()
                add_printer = pycups_printing.add_printer
                remove_printer = pycups_printing.remove_printer
                with patch.dict(sys.modules, {"xpra.platform.pycups_printing": pycups_printing}):
                    pc.set_printers({"Office": {}, "Other": {}}, (), ())
                    for call in add_printer.call_args_list:
                        call.kwargs["success_cb"]()
                    add_printer.reset_mock()
                    if removal == "fails":
                        remove_printer.side_effect = RuntimeError("test")
                    # same cups queue as `Office`:
                    pc.set_printers({"OFFICE": {}, "Other": {}}, (), ())
                    remove_printer.assert_called_once()
                    self.assertEqual(remove_printer.call_args.args, ("Office", ))
                    if removal != "fails":
                        # the client can send another update before the removal has completed:
                        pc.set_printers({"OFFICE": {"printer-info": "Laser"}, "Other": {}}, (), ())
                        remove_printer.assert_called_once()
                        add_printer.assert_not_called()
                        if removal == "is interrupted":
                            pc.remove_printers()
                        for call in remove_printer.call_args_list:
                            call.kwargs["exit_cb"]()
                    expected = [] if removal == "is interrupted" else ["OFFICE"]
                    self.assertEqual([call.args[0] for call in add_printer.call_args_list], expected)

    def test_changed_while_adding(self):
        # the client renames, modifies or removes a printer while its
        # `lpadmin` add is still in flight: cups already lists the queue,
        # so the new definition cannot be added until the first add
        # completes, and the stale definition must not be registered:
        for change, expected in (
            ({"OFFICE": {"printer-info": "new"}}, {"OFFICE": {"printer-info": "new"}}),
            ({"Office": {"printer-info": "new"}}, {"Office": {"printer-info": "new"}}),
            ({}, {}),
        ):
            with self.subTest(change=change):
                pc = PrinterConnection()
                pc.init_state()
                pc.machine_id = "not-this-machine"
                pc.uuid = "client-uuid"
                pc.hostname = "host"
                pc.unix_socket_paths = ()
                pycups_printing = MagicMock()
                queues = {}
                adds = []

                def add_printer(name, _props, _info, _location, _attrs, success_cb=None, exit_cb=None):
                    # like `pycups_printing.add_printer`: a queue that cups
                    # already lists (case-insensitively) is skipped
                    # without calling `success_cb`:
                    if name.lower() in queues:
                        if exit_cb:
                            exit_cb()
                        return
                    queues[name.lower()] = name
                    adds.append((name, success_cb, exit_cb))

                def remove_printer(name, exit_cb=None):
                    queues.pop(name.lower(), None)
                    if exit_cb:
                        exit_cb()

                pycups_printing.add_printer.side_effect = add_printer
                pycups_printing.remove_printer.side_effect = remove_printer
                with patch.dict(sys.modules, {"xpra.platform.pycups_printing": pycups_printing}):
                    pc.set_printers({"Office": {"printer-info": "old"}}, (), ())
                    self.assertEqual(queues, {"office": "Office"})
                    # the add callback has not run yet:
                    pc.set_printers(change, (), ())
                    self.assertEqual(pc.printers, {})
                    # now the first add completes, and any reconciled add after it:
                    while adds:
                        _name, success_cb, exit_cb = adds.pop(0)
                        if success_cb:
                            success_cb()
                        if exit_cb:
                            exit_cb()
                self.assertEqual(pc.printers, expected)
                self.assertEqual(queues, {name.lower(): name for name in expected})

    def test_choose_socket_path(self):
        pc = PrinterConnection()
        pc.unix_socket_paths = ["/runtime/xpra", "/variant/xpra", "/tmp-other/xpra", "/tmp/xpra"]
        self.assertEqual(pc.choose_socket_path(), "/tmp/xpra")
        pc.unix_socket_paths.append("/var/xpra")
        self.assertEqual(pc.choose_socket_path(), "/var/xpra")
        pc.unix_socket_paths.append("/run/xpra/socket")
        self.assertEqual(pc.choose_socket_path(), "/run/xpra/socket")

    def test_too_many_printers(self):
        pc = PrinterConnection()
        pc.init_state()
        pc.machine_id = "not-this-machine"
        pc.uuid = "client-uuid"
        pc.unix_socket_paths = ()
        printers = {f"printer{i}": {} for i in range(printer.MAX_PRINTERS * 4)}
        with patch.object(pc, "setup_printer") as setup:
            pc.set_printers(printers, (), ())
        names = [call.args[0] for call in setup.call_args_list]
        self.assertEqual(names, [f"printer{i}" for i in range(printer.MAX_PRINTERS)])

    def test_cleanup_from_network_thread(self):
        # the network thread's seccomp filter would deny running `lpadmin`,
        # so the printers must be removed from the main thread:
        for main_thread in (True, False):
            pc = PrinterConnection()
            pc.init_state()
            with patch.object(printer, "is_main_thread", return_value=main_thread), \
                    patch.object(printer.GLib, "idle_add") as idle_add, \
                    patch.object(pc, "remove_printers") as remove_printers:
                pc.cleanup()
            if main_thread:
                remove_printers.assert_called_once_with()
                idle_add.assert_not_called()
            else:
                remove_printers.assert_not_called()
                idle_add.assert_called_once_with(remove_printers)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
