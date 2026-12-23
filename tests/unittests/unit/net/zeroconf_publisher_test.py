#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

try:
    from xpra.net.mdns.zeroconf_publisher import ZeroconfMulticast, get_instance_name
except ImportError:
    ZeroconfMulticast = get_instance_name = None

UUID = "0123456789abcdef" * 2
LONG_HOST = "a" * 32 + ".ipv6.example.com"


@unittest.skipIf(get_instance_name is None, "python-zeroconf is not available")
class TestZeroconfPublisher(unittest.TestCase):

    def test_short_names(self):
        for name, expected in {
            "localhost": "localhost",
            "localhost.localdomain :2 (ssl)": "localhost-2-ssl",
            f"host :10 {UUID} (ssh-2)": f"host-10-{UUID}-ssh-2",
        }.items():
            self.assertEqual(get_instance_name(name), expected)

    def test_long_hostname(self):
        names = set()
        modes = ("", " (ssl)", " (ws)", " (wss)", " (ssh)", " (ssh-2)", " (webtransport)")
        for mode in modes:
            name = get_instance_name(f"{LONG_HOST} :2 {UUID}{mode}")
            self.assertLessEqual(len(name), 63)
            self.assertTrue(name.startswith("aaaa"), name)
            self.assertIn(f"-2-{UUID}", name)
            names.add(name)
        self.assertEqual(len(names), len(modes))

    def test_limits(self):
        # long suffix: keep the end, which has the uuid and mode
        name = get_instance_name(f"host {'d' * 80} {UUID} (ssl)")
        self.assertEqual(len(name), 63)
        self.assertTrue(name.endswith(f"-{UUID}-ssl"))
        # the limit is in bytes, not characters:
        name = get_instance_name("\u00e9" * 40 + f" :2 {UUID}")
        self.assertLessEqual(len(name.encode("utf-8")), 63)
        self.assertTrue(name.endswith(f"\u00e9-2-{UUID}"))

    def test_service_registered(self):
        # only creates the `ServiceInfo`, nothing is published until `start()`:
        for mode in ("", " (ssl)", " (ssh-2)"):
            publisher = ZeroconfMulticast((("192.0.2.1", 10000), ), f"{LONG_HOST} :2 {UUID}{mode}")
            self.assertEqual(len(publisher.services), 1)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
