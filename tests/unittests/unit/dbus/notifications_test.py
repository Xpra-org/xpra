#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import signal
import unittest
from io import BytesIO
from unittest.mock import patch

from xpra.os_util import gi_import
from xpra.util.env import OSEnvContext


class NotificationsForwarderTest(unittest.TestCase):

    def test_image_data_over_dbus(self):
        with OSEnvContext():
            # use our own bus, not the one from the session running the tests:
            for k in tuple(os.environ):
                if k.startswith("DBUS"):
                    del os.environ[k]
            from xpra.server.dbus.start import start_dbus
            dbus_pid, dbus_env = start_dbus("dbus-launch --sh-syntax --close-stderr")
            if not dbus_pid:
                self.skipTest("failed to start a dbus server")
            try:
                os.environ.update(dbus_env)
                self.check_image_data(dbus_env["DBUS_SESSION_BUS_ADDRESS"])
            finally:
                os.kill(dbus_pid, signal.SIGINT)

    def check_image_data(self, address: str) -> None:
        GLib = gi_import("GLib")
        Gio = gi_import("Gio")
        from xpra.dbus import notifications
        width, height = 64, 48
        rowstride = width * 3
        pixels = bytes(i % 251 for i in range(rowstride * height))
        received_pixels = []
        forwarded = []
        parse_dbus_hints = notifications.parse_dbus_hints

        def record_pixels(hints):
            received_pixels.append(hints["image-data"][6])
            return parse_dbus_hints(hints)

        with patch.object(notifications, "parse_dbus_hints", record_pixels):
            forwarder = notifications.register(lambda *args: forwarded.append(args))
            try:
                flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
                conn = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
                ay = GLib.Variant.new_from_bytes(GLib.VariantType("ay"), GLib.Bytes.new(pixels), True)
                image = GLib.Variant.new_tuple(
                    GLib.Variant("i", width), GLib.Variant("i", height), GLib.Variant("i", rowstride),
                    GLib.Variant("b", False), GLib.Variant("i", 8), GLib.Variant("i", 3), ay,
                )
                args = GLib.Variant.new_tuple(
                    GLib.Variant("s", "app"), GLib.Variant("u", 0), GLib.Variant("s", ""),
                    GLib.Variant("s", "summary"), GLib.Variant("s", "body"), GLib.Variant("as", []),
                    GLib.Variant("a{sv}", {"image-data": image}), GLib.Variant("i", 1000),
                )
                loop = GLib.MainLoop()
                replies = []

                def reply(connection, result) -> None:
                    replies.append(connection.call_finish(result).unpack())
                    loop.quit()

                # the forwarder replies from this main loop:
                conn.call(notifications.BUS_NAME, notifications.BUS_PATH, notifications.BUS_NAME, "Notify",
                          args, GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 10000, None, reply)
                GLib.timeout_add(10000, loop.quit)
                loop.run()
                conn.close_sync(None)
            finally:
                forwarder.release()
        self.assertEqual(replies, [(1, )])
        # the pixels arrive as a single `bytes` object, not as one python object per byte:
        self.assertEqual(len(received_pixels), 1)
        ptype = type(received_pixels[0])
        self.assertTrue(issubclass(ptype, bytes), f"pixels received as {ptype}")
        self.assertEqual(len(forwarded), 1)
        icon = forwarded[0][8]["image-data"]
        self.assertEqual(icon[:3], ("png", width, height))
        from PIL import Image
        with Image.open(BytesIO(icon[3])) as img:
            self.assertEqual(img.tobytes(), pixels)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
