#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Hawkynt
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.util.objects import AdHocStruct
from xpra.x11.subsystem.window import SeamlessWindowServer, EPOCH_PROPERTY
from xpra.x11.xroot_props import root_get, root_set
from unit.x11.property_test_util import PropertyTestCase


class WindowEpochTest(PropertyTestCase):

    @staticmethod
    def start_server() -> str:
        manager = SeamlessWindowServer(AdHocStruct())
        manager.init_epoch()
        return manager.epoch

    def test_same_display(self) -> None:
        epoch = self.start_server()
        self.assertTrue(epoch)
        self.assertEqual(root_get(EPOCH_PROPERTY, "latin1"), epoch)
        # the X11 window ids survive the xpra server:
        self.assertEqual(self.start_server(), epoch)

    def test_new_display(self) -> None:
        epoch = self.start_server()
        # a new X11 server does not have any properties:
        self.window.properties.clear()
        self.assertNotEqual(self.start_server(), epoch)

    def test_invalid_property(self) -> None:
        for value in ("../epoch", "with space", "x" * 1024):
            with self.subTest(value=value):
                root_set(EPOCH_PROPERTY, "latin1", value)
                epoch = self.start_server()
                self.assertNotEqual(epoch, value)
                # the invalid value has been replaced:
                self.assertEqual(self.start_server(), epoch)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
