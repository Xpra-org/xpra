#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.server.source.display import DisplayConnection, MAX_DESKTOP_NAMES, MAX_DESKTOP_NAME
from xpra.util.objects import typedict


def make_icc_profile(size: int = 128) -> bytes:
    profile = bytearray(size)
    profile[:4] = size.to_bytes(4, "big")
    profile[36:40] = b"acsp"
    return bytes(profile)


class DisplayConnectionTest(unittest.TestCase):

    def test_desktop_names_are_cleaned(self):
        dc = DisplayConnection()
        dc.init_state()
        # a NUL would split the `_NET_DESKTOP_NAMES` list:
        dc.set_desktops(3, ("one\0two", "line1\nline2‮", "x" * 1000))
        self.assertEqual(dc.desktops, 3)
        self.assertEqual(dc.desktop_names[:2], ("onetwo", "line1 line2"))
        self.assertEqual(len(dc.desktop_names[2]), MAX_DESKTOP_NAME)

    def test_desktop_names_are_limited(self):
        dc = DisplayConnection()
        dc.init_state()
        dc.set_desktops(1000, tuple(str(i) for i in range(1000)))
        self.assertEqual(len(dc.desktop_names), MAX_DESKTOP_NAMES)
        self.assertEqual(dc.desktops, MAX_DESKTOP_NAMES)
        for desktops in (0, -1):
            dc.set_desktops(desktops, ())
            self.assertEqual(dc.desktops, 1)

    def test_oversized_integers(self):
        # integers this long cannot be sent, so they would break the info responses:
        from xpra.net.rencodeplus.rencodeplus import dumps
        big = "9" * 70
        for attrs in (
                {"desktop_size.unscaled": (big, big)},
                {"desktop_mode_size": (big, big)},
                {"refresh-rate": big},
                {"desktops": big},
        ):
            with self.subTest(attrs=attrs):
                dc = DisplayConnection()
                dc.init_state()
                dc.parse_client_caps(typedict({"display": {"desktop_size": (1920, 1080)} | attrs}))
                self.assertEqual(dc.desktop_size, (1920, 1080))
                self.assertEqual(dc.desktop_size_unscaled, (0, 0))
                self.assertEqual(dc.desktop_mode_size, (0, 0))
                self.assertEqual(dc.vrefresh, -1)
                self.assertLessEqual(dc.desktops, MAX_DESKTOP_NAMES)
                self.assertTrue(dumps(dc.get_info()))

    def test_valid_sizes_and_rates(self):
        dc = DisplayConnection()
        dc.init_state()
        dc.parse_client_caps(typedict({"display": {
            "desktop_size": (1920, 1080),
            "desktop_size.unscaled": (3840, 2160),
            "desktop_mode_size": (1280, 1024),
            "refresh-rate": 240,
            "desktops": 4,
        }}))
        self.assertEqual(dc.desktop_size_unscaled, (3840, 2160))
        self.assertEqual(dc.desktop_mode_size, (1280, 1024))
        self.assertEqual(dc.vrefresh, 240)
        self.assertEqual(dc.desktops, 4)

    def test_icc_capabilities_are_validated(self):
        dc = DisplayConnection()
        dc.init_state()
        profile = make_icc_profile()
        dc.parse_client_caps(typedict({"display": {
            "icc": {"data": bytearray(profile)},
            "display-icc": {0: {"data": profile}},
        }}))
        self.assertEqual(dc.icc["data"], profile)
        self.assertIsInstance(dc.icc["data"], bytes)
        self.assertEqual(dc.display_icc[0]["data"], profile)

        with self.assertRaises(ValueError):
            dc.parse_client_caps(typedict({"display": {"icc": {"data": b"invalid"}}}))


def main():
    unittest.main()


if __name__ == "__main__":
    main()
