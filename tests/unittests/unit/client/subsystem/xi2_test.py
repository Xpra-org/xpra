#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import math
import unittest
from unittest.mock import patch

from xpra.net.common import Packet
from xpra.net.protocol.check import verify_packet


class XI2DevicesTest(unittest.TestCase):

    def test_without_floats(self) -> None:
        from xpra.client.subsystem.xi2 import without_floats
        devices = {
            2: {
                "name": b"touchscreen",
                "use": "slave pointer",
                "classes": {
                    0: {"type": "button", "buttons": ["Button Left", "Button Right"]},
                    1: {"type": "valuator", "number": 0, "min": 0.0, "max": 16777215.0, "value": 640.25,
                        "resolution": 0, "mode": 1, "label": "Abs X"},
                    2: {"type": "scroll", "number": 2, "increment": 15.0},
                },
                "properties": {
                    "Coordinate Transformation Matrix": (0.5, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
                    "Device Node": b"/dev/input/event4",
                    "Some Speed": math.nan,
                },
            },
        }
        with patch("xpra.net.protocol.check.verify_error"):
            self.assertFalse(verify_packet(Packet("pointer-devices", "xi", devices)))
        sent = without_floats(devices)
        self.assertTrue(verify_packet(Packet("pointer-devices", "xi", sent)))
        classes = sent[2]["classes"]
        self.assertEqual(classes[0], devices[2]["classes"][0])
        # servers find absolute pointer devices from these values:
        valuator = classes[1]
        self.assertEqual((valuator["mode"], valuator["label"]), (1, "Abs X"))
        self.assertEqual((valuator["min"], valuator["max"]), (0, 2 ** 24 - 1))
        self.assertIsInstance(valuator["max"], int)
        self.assertEqual(valuator["value"], (640250000, 1000000))
        self.assertEqual(classes[2]["increment"], 15)
        props = sent[2]["properties"]
        self.assertEqual(props["Coordinate Transformation Matrix"], ((500000, 1000000), 0, 0, 0, 1, 0, 0, 0, 1))
        self.assertEqual(props["Device Node"], b"/dev/input/event4")
        self.assertEqual(props["Some Speed"], "nan")


def main():
    unittest.main()


if __name__ == '__main__':
    main()
