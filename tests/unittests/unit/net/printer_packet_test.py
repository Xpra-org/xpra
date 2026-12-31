#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.net.printer_packet import (
    MAX_PRINTER_INFO, MAX_PRINTER_MIMETYPES, MAX_PRINTER_NAME,
    parse_printer, parse_printers,
)


class PrinterPacketTest(unittest.TestCase):

    def test_only_keeps_what_we_use(self):
        props = parse_printer("Office", {
            "printer-info": "Laser",
            "device-uri": "ipp://10.0.0.1/printers/office",
            "printer-location": "2nd floor",
            "mimetypes": ["application/pdf", "application/postscript"],
        })
        self.assertEqual(props, {
            "printer-info": "Laser",
            "mimetypes": ("application/pdf", "application/postscript"),
        })
        # both are optional:
        self.assertEqual(parse_printer("Office", {}), {})
        # the definition does not change when it is validated again by the peer:
        self.assertEqual(parse_printer("Office", props), props)

    def test_info(self):
        info = parse_printer("Office", {"printer-info": "Laser\x1b[2J\nJet\u202e" + "x" * 1000})["printer-info"]
        self.assertTrue(info.startswith("Laser[2J Jet"))
        self.assertTrue(info.isprintable())
        self.assertLessEqual(len(info), MAX_PRINTER_INFO)

    def test_names(self):
        for name in (
            "Office", "HP LaserJet (2nd floor)", "\\\\server\\Office", "B\xfcro", "x" * MAX_PRINTER_NAME,
            # only the cups queue name is limited to 127 characters:
            "\\\\server\\" + "x" * 120,
            # text direction marks:
            "\u200fHP LaserJet\u200e", "\u202bHP LaserJet\u202c",
        ):
            with self.subTest(name=name):
                parse_printer(name, {})
        # wrong types: `TypeError` when cythonized, `ValueError` from the validation otherwise:
        for name in (b"Office", 1):
            with self.subTest(name=name):
                self.assertRaises((TypeError, ValueError), parse_printer, name, {})
        # the last two would be empty once sanitized for cups:
        for name in (
            "", "Office\n", "Office\u2028", "Office\x1b[2J", "Office\x85", "Office\ud800",
            "x" * (MAX_PRINTER_NAME + 1), "\u6253\u5370\u673a", "//",
        ):
            with self.subTest(name=name):
                self.assertRaises(ValueError, parse_printer, name, {})

    def test_invalid_attributes(self):
        # wrong types: `TypeError` when cythonized, `ValueError` from the validation otherwise:
        for attributes in (None, "Office", ["printer-info"]):
            with self.subTest(attributes=attributes):
                self.assertRaises((TypeError, ValueError), parse_printer, "Office", attributes)
        for attributes in (
            {"mimetypes": "application/pdf"},
            {"mimetypes": ()},
            {"mimetypes": (1, )},
            {"mimetypes": ("", )},
            {"mimetypes": ("application/pdf\n", )},
            {"mimetypes": ("application/pdf\u200e", )},
            {"mimetypes": ("x" * 128, )},
            {"mimetypes": ("application/pdf", ) * (MAX_PRINTER_MIMETYPES + 1)},
        ):
            with self.subTest(attributes=attributes):
                self.assertRaises(ValueError, parse_printer, "Office", attributes)

    def test_invalid_printers(self):
        # not a dict: `TypeError` when cythonized, `AttributeError` on `.items()` otherwise:
        for printers in (None, "Office", [("Office", {})]):
            with self.subTest(printers=printers):
                self.assertRaises((TypeError, AttributeError), parse_printers, printers)
        # invalid names and definitions are rejected, not fatal:
        valid, rejected = parse_printers({1: {}, "Office": "not-a-dict", "Other": {}})
        self.assertEqual(tuple(valid), ("Other", ))
        self.assertEqual(tuple(rejected), (1, "Office"))

    def test_rejects_colliding_names(self):
        # these would all use the same cups queue:
        valid, rejected = parse_printers({"My Office": {}, "my-office": {}, "My/ Office": {}, "Other": {}, "": {}})
        self.assertEqual(tuple(valid), ("My Office", "Other"))
        self.assertEqual(tuple(rejected), ("my-office", "My/ Office", ""))


def main():
    unittest.main()


if __name__ == "__main__":
    main()
