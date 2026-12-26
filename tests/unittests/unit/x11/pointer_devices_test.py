#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.net.common import Packet
from xpra.util.objects import AdHocStruct
from xpra.os_util import POSIX, OSX


VALID = {
    2: {
        "name": "Virtual core pointer",
        "use": "master pointer",
        "classes": {0: {"type": "button", "buttons": ("Button Left", )}, 1: {"type": "valuator", "mode": 0}},
    },
    7: {"name": "no classes", "use": "slave keyboard"},
    8: {},
}


@unittest.skipUnless(POSIX and not OSX, "x11 only")
class PointerDevicesTest(unittest.TestCase):

    @staticmethod
    def make_manager():
        from xpra.x11.subsystem.pointer import X11PointerManager
        server = AdHocStruct()
        server.connect = lambda *_args: None
        server.subsystems = {}
        server.readonly = False
        server.get_server_source = lambda _proto: None
        manager = X11PointerManager(server)
        manager.pointer_device = object()
        # so that `setup_input_devices` looks at the classes:
        manager.touchpad_device = object()
        return manager

    def test_valid(self) -> None:
        manager = self.make_manager()
        axis = {"mode": 1, "min": 0, "max": 2 ** 24 - 1}
        touchpad = {"name": "touchpad", "use": "slave pointer", "classes": {0: axis, 1: axis}}
        for devices in ({}, VALID, VALID | {9: touchpad}):
            manager._process_devices(None, Packet("pointer-devices", "xi", devices))
            self.assertEqual(manager.input_devices_format, "xi")
            self.assertEqual(manager.input_devices_data, devices)
        self.assertIs(manager.get_pointer_device(9), manager.touchpad_device)
        self.assertIs(manager.get_pointer_device(2), manager.pointer_device)

    def test_invalid(self) -> None:
        manager = self.make_manager()
        manager._process_devices(None, Packet("pointer-devices", "xi", VALID))
        for devices in (
            {-1: "x"},
            {7: ["name"]},
            {7: None},
            {"7": {}},
            VALID | {9: 1},
            {7: {"use": "slave pointer", "classes": "x"}},
            {7: {"use": "slave pointer", "classes": [{}]}},
            {7: {"use": "slave pointer", "classes": {0: "x"}}},
        ):
            with self.subTest(devices=devices):
                with self.assertRaises(ValueError):
                    manager._process_devices(None, Packet("pointer-devices", "bad", devices))
                # the devices we already had are still there, and usable:
                self.assertEqual(manager.input_devices_format, "xi")
                self.assertEqual(manager.input_devices_data, VALID)
                for device_id in (-1, 2, 7):
                    self.assertIs(manager.get_pointer_device(device_id), manager.pointer_device)

    def test_readonly(self) -> None:
        manager = self.make_manager()
        manager._process_devices(None, Packet("pointer-devices", "xi", VALID))
        manager.server.readonly = True
        manager._process_devices(None, Packet("pointer-devices", "other", {}))
        self.assertEqual(manager.input_devices_format, "xi")
        self.assertEqual(manager.input_devices_data, VALID)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
