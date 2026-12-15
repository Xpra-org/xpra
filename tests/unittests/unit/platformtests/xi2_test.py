#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import math
import unittest
from unittest.mock import MagicMock, Mock, patch

from xpra.net.protocol.check import verify_packet
from xpra.platform.posix.gui import ClientExtras


class XI2DevicesTest(unittest.TestCase):

    def test_device_packets_without_floats(self) -> None:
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
                    "Some Limits": [math.inf, -math.inf],
                },
            },
        }
        client = Mock(xsettings_enabled=False, input_devices="xi", server_input_devices="uinput")
        xi2 = Mock()
        xi2.get_devices.return_value = devices
        with patch.object(ClientExtras, "setup_dbus_signals"), \
                patch.object(ClientExtras, "init_x11_filter"), \
                patch.object(ClientExtras, "add_xi2_method_overrides"), \
                patch("xpra.gtk_common.error.xsync", MagicMock()), \
                patch("xpra.platform.posix.gui.X11WindowBindings"), \
                patch("xpra.platform.posix.gui.X11XI2Bindings", return_value=xi2):
            extras = ClientExtras(client, None)
            self.assertFalse(extras.do_setup_xi())
            xi2.connect.assert_called_once_with(0, "XI_HierarchyChanged", extras.do_xi_devices_changed)
            extras.do_xi_devices_changed(None)
        self.assertEqual(client.send_input_devices.call_count, 2)
        for i, (args, _) in enumerate(client.send_input_devices.call_args_list):
            with self.subTest(send=i):
                fmt, sent = args
                self.assertEqual(fmt, "xi")
                with patch("xpra.net.protocol.check.verify_error"):
                    self.assertTrue(verify_packet(("input-devices", fmt, sent)))
                classes = sent[2]["classes"]
                self.assertEqual(classes[0], devices[2]["classes"][0])
                valuator = classes[1]
                self.assertEqual((valuator["mode"], valuator["label"]), (1, "Abs X"))
                self.assertEqual((valuator["min"], valuator["max"]), (0, 2 ** 24 - 1))
                self.assertEqual(valuator["value"], (640250000, 1000000))
                self.assertEqual(classes[2]["increment"], 15)
                props = sent[2]["properties"]
                self.assertEqual(props["Coordinate Transformation Matrix"], ((500000, 1000000), 0, 0, 0, 1, 0, 0, 0, 1))
                self.assertEqual(props["Device Node"], b"/dev/input/event4")
                self.assertEqual(props["Some Speed"], "nan")
                self.assertEqual(props["Some Limits"], ["inf", "-inf"])
        self.assertIsInstance(devices[2]["classes"][1]["max"], float)


if __name__ == "__main__":
    unittest.main()
