#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import patch
from xpra.net.common import Packet
from xpra.util.objects import AdHocStruct


class CursorClientTest(unittest.TestCase):

    @staticmethod
    def make_cursor():
        from xpra.client.subsystem.cursor import CursorClient

        class Handler(CursorClient):
            __slots__ = ("queued", )

            def add_decode_work(self, *args) -> None:
                self.queued = args

        cursor = Handler()
        cursor.enabled = True
        cursor.server_enabled = True
        return cursor

    def test_default_size_is_in_server_logical_pixels(self):
        from xpra.client.subsystem.cursor import CursorClient

        display = AdHocStruct()
        display.xscale = display.yscale = 2
        client = AdHocStruct()
        client.subsystems = {"display": display}
        with patch("xpra.platform.gui.get_default_cursor_size",
                   return_value=(24, 24)), \
             patch("xpra.platform.gui.get_max_cursor_size",
                   return_value=(64, 64)):
            cursor = CursorClient()
            cursor.client = client
            caps = cursor.get_caps()["cursor"]

        self.assertEqual(caps["default"], (12, 12))
        self.assertEqual(caps["max"], (64, 64))

    def test_raw_cursor_validation(self):
        cursor = self.make_cursor()
        cursor._process_data(Packet("cursor-data", "raw", 2, 2, 1, 1, 1, b"\0" * 16, "left_ptr"))
        self.assertEqual(cursor.queued[1:6], ("raw", 2, 2, 1, 1))
        with self.assertRaises(ValueError):
            cursor._process_data(Packet("cursor-data", "raw", 2, 2, 1, 1, 1, b"short", "left_ptr"))
        with self.assertRaises(ValueError):
            cursor._process_data(Packet("cursor-data", "raw", 1025, 1, 0, 0, 1, b"", "left_ptr"))

    def test_server_caps(self):
        from xpra.server.subsystem.cursor import CursorManager
        from xpra.util.objects import typedict
        for enabled in (True, False):
            manager = CursorManager()
            manager.enabled = enabled
            caps = manager.get_caps(None)
            cursor = self.make_cursor()
            cursor.client_supports = True
            self.assertTrue(cursor.parse_server_capabilities(typedict(caps)))
            self.assertEqual(cursor.server_enabled, enabled)
            # the server can enable cursors later:
            self.assertTrue(cursor.enabled)
        # older servers don't send the flag:
        for caps, enabled in (({"cursor": {"sizes": {}}}, True), ({"cursor": True}, True), ({}, False)):
            self.assertTrue(cursor.parse_server_capabilities(typedict(caps)))
            self.assertEqual(cursor.server_enabled, enabled)

    def test_disabled_by_server(self):
        cursor = self.make_cursor()
        cursor.queued = ()
        packet = Packet("cursor-data", "raw", 2, 2, 1, 1, 1, b"\0" * 16, "left_ptr")
        with patch.object(type(cursor), "reset_cursor") as reset:
            cursor.server_cursors_changed("cursors", False)
            reset.assert_called_once()
            cursor._process_data(packet)
            self.assertEqual(cursor.queued, ())
            # the user's preference is preserved, so cursors work again when re-enabled:
            self.assertTrue(cursor.enabled)
            cursor.server_cursors_changed("cursors", True)
            reset.assert_called_once()
        cursor._process_data(packet)
        self.assertTrue(cursor.queued)

    def test_png_cursor_size_limit(self):
        from xpra.client.subsystem.cursor import decompress_cursor_data, MAX_CURSOR_DIMENSION
        from unit.client.subsystem.notification_icons_test import png
        self.assertEqual(len(decompress_cursor_data("png", png(2, 2), 1)), 16)
        # rejected from its header, before it is decoded:
        with self.assertRaisesRegex(ValueError, "exceeds"):
            decompress_cursor_data("png", png(MAX_CURSOR_DIMENSION + 1, MAX_CURSOR_DIMENSION, "RGB"), 1)

    def test_png_cursor_packet_uses_decoded_size_limit(self):
        from xpra.client.subsystem import cursor as cursor_module
        from unit.client.subsystem.notification_icons_test import FakeClient, FakeEncodings, png

        cursor = self.make_cursor()
        cursor.client = FakeClient()
        cursor.client.subsystems["encoding"] = FakeEncodings()
        with patch.object(cursor_module, "MAX_CURSOR_DIMENSION", 2), patch.object(cursor, "idle_add") as idle_add:
            cursor._process_data(Packet("cursor-data", "png", 2, 2, 0, 0, 1, png(2, 2), "left_ptr"))
            decode, *args = cursor.queued
            decode(*args)
            idle_add.assert_called_once()
            self.assertEqual(len(idle_add.call_args.args[1][8]), 16)

            idle_add.reset_mock()
            cursor._process_data(Packet("cursor-data", "png", 2, 2, 0, 0, 1, png(3, 2), "left_ptr"))
            decode, *args = cursor.queued
            with self.assertRaisesRegex(ValueError, "exceeds the 4 pixels limit"):
                decode(*args)
            idle_add.assert_not_called()

    def test_cursor_hotspot_is_clamped(self):
        cursor = self.make_cursor()
        pixels = b"\0" * 8
        cursor._process_data(Packet("cursor-data", "raw", 1, 2, 0, 2, 9, pixels, ""))
        self.assertEqual(cursor.queued[1:], ("raw", 1, 2, 0, 1, 9, pixels, ""))
        cursor._process_data(Packet("cursor-data", "raw", 2, 1, 2, 0, 1, pixels, ""))
        self.assertEqual(cursor.queued[1:6], ("raw", 2, 1, 1, 0))


if __name__ == '__main__':
    unittest.main()
