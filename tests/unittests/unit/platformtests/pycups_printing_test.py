#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from unittest.mock import MagicMock, patch

from xpra.util.objects import typedict


class PyCupsPrintingTest(unittest.TestCase):

    def test_add_printer(self):
        # a stand-in module, so this does not require pycups:
        with patch.dict(sys.modules, {"cups": MagicMock()}):
            from xpra.platform import pycups_printing
        for prefix, name, added in (
            # does not replace existing printers:
            ("", "Office", False), ("", "OFFICE", False), ("", "office", False), ("", "Office2", True),
            # the limit is 127 characters, including the prefix:
            ("", "x" * 127, True), ("", "x" * 128, False), ("", "\\\\server\\" + "x" * 120, True),
            ("Xpra:", "x" * 122, True), ("Xpra:", "x" * 123, False),
        ):
            with (
                self.subTest(prefix=prefix, name=name),
                patch.object(pycups_printing, "PRINTER_PREFIX", prefix),
                patch.object(pycups_printing, "get_all_printers", return_value={"Office": {}}),
                patch.object(pycups_printing, "get_printer_definitions", return_value={"application/pdf": ["-m", "pdf"]}),
                patch.object(pycups_printing, "exec_lpadmin") as exec_lpadmin,
            ):
                exit_cb = MagicMock()
                pycups_printing.add_printer(name, typedict(), "info", "location", {}, exit_cb=exit_cb)
                self.assertEqual(exec_lpadmin.called, added)
                if added:
                    # `exec_lpadmin` calls it when `lpadmin` exits:
                    self.assertEqual(exec_lpadmin.call_args.kwargs["exit_cb"], exit_cb)
                    exit_cb.assert_not_called()
                else:
                    # not added, but the caller must not wait forever:
                    exit_cb.assert_called_once_with()

    def test_remove_printer_callback(self):
        with patch.dict(sys.modules, {"cups": MagicMock()}):
            from xpra.platform import pycups_printing
        from xpra.util import child_reaper
        # lpadmin fails if the printer no longer exists:
        for returncode in (0, 1):
            with (
                self.subTest(returncode=returncode),
                patch.object(pycups_printing, "Popen") as popen,
                patch.object(child_reaper, "get_child_reaper") as reaper,
            ):
                popen.return_value.poll.return_value = None
                exit_cb = MagicMock()
                pycups_printing.remove_printer("Office", exit_cb=exit_cb)
                self.assertEqual(popen.call_args.args[0][-2:], ["-x", "Office"])
                exit_cb.assert_not_called()
                popen.return_value.poll.return_value = returncode
                reaper.return_value.add_process.call_args.kwargs["callback"](None)
                exit_cb.assert_called_once_with()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
