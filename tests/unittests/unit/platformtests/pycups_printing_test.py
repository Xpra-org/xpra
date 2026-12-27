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

    def test_does_not_replace_existing_printers(self):
        # a stand-in module, so this does not require pycups:
        with patch.dict(sys.modules, {"cups": MagicMock()}):
            from xpra.platform import pycups_printing
        for name, added in (("Office", False), ("OFFICE", False), ("office", False), ("Office2", True)):
            with (
                self.subTest(name=name),
                patch.object(pycups_printing, "get_all_printers", return_value={"Office": {}}),
                patch.object(pycups_printing, "get_printer_definitions", return_value={"application/pdf": ["-m", "pdf"]}),
                patch.object(pycups_printing, "exec_lpadmin") as exec_lpadmin,
            ):
                pycups_printing.add_printer(name, typedict(), "info", "location", {})
                self.assertEqual(exec_lpadmin.called, added)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
