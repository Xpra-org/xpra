#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import socket
import tempfile
import unittest
from unittest.mock import patch

from xpra.os_util import POSIX
from xpra.net.constants import SocketState
from xpra.platform.dotxpra_common import MAX_SOCKET_HOSTNAME, get_socket_hostname

LONG_HOST = "0123456789abcdef" * 2 + ".ipv6.example.com"


class TestSocketHostname(unittest.TestCase):

    def test_unchanged(self):
        for hostname in ("localhost", "host-1.example.com", "under_score", "a" * MAX_SOCKET_HOSTNAME):
            self.assertEqual(get_socket_hostname(hostname), hostname)

    def test_long(self):
        # must not change between releases, or running servers would not be found:
        self.assertEqual(get_socket_hostname(LONG_HOST), "0123456789abcdef0123456789abcdef.ipv6.e-90caedd2")
        # hosts sharing the same long prefix must not use the same filename:
        names = {get_socket_hostname(f"{LONG_HOST}{i}") for i in range(100)}
        self.assertEqual(len(names), 100)
        for name in names:
            self.assertEqual(len(name), MAX_SOCKET_HOSTNAME)

    def test_invalid_characters(self):
        hostnames = ("../../etc/host", "a/b", "a_b/", "a\0b", "a b", "a*", "[ab]", "h\u00f4te", "h\udcffte", "/" * 200)
        names = {get_socket_hostname(hostname) for hostname in hostnames}
        self.assertEqual(len(names), len(hostnames))
        for name in names:
            self.assertRegex(name, r"^[A-Za-z0-9._-]+$")
            self.assertLessEqual(len(name), MAX_SOCKET_HOSTNAME)

    @unittest.skipUnless(POSIX, "uses unix domain sockets")
    def test_socket_found(self):
        from xpra.platform import dotxpra
        with tempfile.TemporaryDirectory(dir="/tmp") as directory, \
                patch.object(dotxpra, "PREFIX", get_socket_hostname(LONG_HOST) + "-"):
            directory = os.path.realpath(directory)
            dx = dotxpra.DotXpra([directory])
            sockpath = dx.socket_path(":10")
            self.assertEqual(os.path.dirname(sockpath), directory)
            with socket.socket(socket.AF_UNIX) as sock:
                sock.bind(sockpath)
                sock.listen(5)
                self.assertEqual(dx.sockets(), [(SocketState.LIVE, ":10")])
                self.assertEqual(dx.socket_paths(matching_display=":10"), [sockpath])
                self.assertEqual(dx.get_display_state(":10"), SocketState.LIVE)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
