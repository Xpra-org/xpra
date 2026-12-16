#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from xpra.common import noop
from xpra.config.defaults import make_defaults_struct
from xpra.net.socket_util import SocketListener
from xpra.server import features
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


class TestRFBFeature(unittest.TestCase):

    def test_bind_rfb_without_rfb_upgrade(self):
        saved = {name: value for name, value in vars(features).items() if isinstance(value, bool)}
        for rfb_upgrade, bind_rfb, expected in (
            ("5", [], True),
            ("0", [], False),
            ("0", ["127.0.0.1:5900"], True),
        ):
            opts = make_defaults_struct()
            opts.rfb_upgrade = rfb_upgrade
            opts.bind_rfb = bind_rfb
            with self.subTest(rfb_upgrade=rfb_upgrade, bind_rfb=bind_rfb), patch.dict(vars(features), saved), \
                    patch.dict(os.environ, {"XPRA_ENFORCE_FEATURES": "0"}):
                features.set_server_features(opts, "shadow")
                self.assertEqual(features.rfb, expected)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
