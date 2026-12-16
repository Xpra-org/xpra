#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from xpra.common import noop
from xpra.net.socket_util import SocketListener
from xpra.server.rfb.server import RFBServer


def listener(socktype: str, port: int, **options) -> SocketListener:
    return SocketListener(socktype, None, ("0.0.0.0", port), options, noop, noop)


class TestRFBSecurityWarnings(unittest.TestCase):

    def warnings(self, sockets, rfb_auth=(), rfb_upgrade=5) -> str:
        server = SimpleNamespace(subsystems={
            "network": SimpleNamespace(sockets=sockets),
            "auth": SimpleNamespace(auth_classes={"rfb": rfb_auth}),
        })
        rfb = RFBServer(server)
        rfb._rfb_upgrade = rfb_upgrade
        with patch("xpra.server.rfb.server.log") as log:
            rfb.warn_rfb_security()
        return "\n".join(str(c.args[0]) for c in log.warn.call_args_list)

    def test_no_rfb_socket(self):
        self.assertEqual(self.warnings([listener("ws", 10000)]), "")
        self.assertEqual(self.warnings([listener("tcp", 10000)], rfb_upgrade=0), "")

    def test_unauthenticated(self):
        for sock in (listener("rfb", 5900), listener("tcp", 10000)):
            w = self.warnings([sock])
            self.assertIn("are not authenticated", w)
            self.assertNotIn("DES", w)

    def test_tcp_auth_is_not_used_for_rfb(self):
        # without a per-socket `auth` option, RFB connections use `rfb-auth`, not `tcp-auth`:
        self.assertIn("are not authenticated", self.warnings([listener("tcp", 10000)]))

    def test_vnc_authentication(self):
        w = self.warnings([listener("rfb", 5900, auth="file(filename=password.txt)")])
        self.assertNotIn("are not authenticated", w)
        self.assertIn("DES", w)
        w = self.warnings([listener("rfb", 5900), listener("tcp", 10000)], rfb_auth=(("file", None, object, {}), ))
        self.assertNotIn("are not authenticated", w)
        self.assertIn("DES", w)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
