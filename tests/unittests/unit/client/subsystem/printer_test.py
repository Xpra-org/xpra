#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import MagicMock, patch

from xpra.client.base.printer import Printer
from xpra.platform import printing


class PrinterClientTest(unittest.TestCase):

    def test_device_uri_stays_local(self):
        client = MagicMock()
        printer = Printer(client)
        printers = {
            "Office": {
                "printer-info": "Laser", "printer-state": 3,
                "device-uri": "ipp://10.0.0.1/printers/office",
            },
            "Forwarded": {"device-uri": "xpraforwarder:/tmp?source=uuid"},
            # a null uri must not prevent the other printers from being sent:
            "NoURI": {"printer-info": "Laser", "printer-state": 3, "device-uri": None},
            "Stopped": {"printer-state": 5},
            "\u6253\u5370\u673a": {"printer-info": "Laser"},
        }
        with (
            patch.object(printing, "get_printers", return_value=printers),
            patch.object(printing, "get_mimetypes", return_value=["application/pdf"]),
        ):
            printer.send_printers_thread()
            client.send.assert_called_once_with("printer-devices", {
                "Office": {"printer-info": "Laser", "mimetypes": ("application/pdf", )},
                "NoURI": {"printer-info": "Laser", "mimetypes": ("application/pdf", )},
            })
            # a change to an attribute that we don't send:
            printers["Office"]["printer-state"] = 4
            printer.send_printers_thread()
            client.send.assert_called_once()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
