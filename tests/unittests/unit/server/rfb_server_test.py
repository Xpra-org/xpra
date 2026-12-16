#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.common import noop
from xpra.config.defaults import make_defaults_struct
from xpra.net.socket_util import SocketListener
from xpra.server import features
from xpra.server.rfb.server import RFBServer


def listener(socktype: str, port: int, **options) -> SocketListener:
    return SocketListener(socktype, None, ("0.0.0.0", port), options, noop, noop)


class TestRFBSecurityWarnings(unittest.TestCase):

    def warnings(self, sockets, rfb_upgrade=5, **auth_classes) -> str:
        server = SimpleNamespace(subsystems={
            "network": SimpleNamespace(sockets=sockets),
            "auth": SimpleNamespace(auth_classes=auth_classes),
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

    def test_socket_type_auth(self):
        # without a per-socket `auth` option, RFB connections use the modules for their socket type:
        file_auth = (("file", None, object, {}), )
        w = self.warnings([listener("tcp", 10000)], tcp=file_auth)
        self.assertNotIn("are not authenticated", w)
        self.assertIn("DES", w)
        w = self.warnings([listener("tcp", 10000)], rfb=file_auth)
        self.assertIn("are not authenticated", w)

    def test_vnc_authentication(self):
        w = self.warnings([listener("rfb", 5900, auth="file(filename=password.txt)")])
        self.assertNotIn("are not authenticated", w)
        self.assertIn("DES", w)
        w = self.warnings([listener("rfb", 5900)], rfb=(("file", None, object, {}), ))
        self.assertNotIn("are not authenticated", w)
        self.assertIn("DES", w)


class TestRFBConnection(unittest.TestCase):

    def test_socket_type_auth(self):
        # a `tcp` connection upgraded to rfb uses `tcp-auth`, a `bind-rfb` connection uses `rfb-auth`:
        for socktype in ("tcp", "rfb"):
            requested = []
            server = SimpleNamespace(session_name="test", subsystems={
                "auth": SimpleNamespace(make_authenticators=lambda st, _remote, _conn: requested.append(st) or ()),
                "network": SimpleNamespace(get_ssl_socket_options=lambda _options: {},
                                           do_make_protocol=lambda _st, conn, _opts, pclass: pclass(conn) and Mock()),
            })
            rfb = RFBServer(server)
            conn = SimpleNamespace(socktype=socktype, socktype_wrapped=socktype, options={}, target="test")
            with self.subTest(socktype=socktype), patch.object(RFBServer, "_get_rfb_desktop_model", object):
                rfb.handle_rfb_connection(conn)
                self.assertEqual(requested, [socktype])

    def test_multiple_modules_refused(self):
        made = []
        server = SimpleNamespace(session_name="test", subsystems={
            "auth": SimpleNamespace(make_authenticators=lambda *_args: (object(), object())),
            "network": SimpleNamespace(do_make_protocol=lambda *args: made.append(args)),
        })
        conn = SimpleNamespace(socktype="rfb", socktype_wrapped="rfb", options={}, close=Mock())
        with patch.object(RFBServer, "_get_rfb_desktop_model", object), patch("xpra.server.rfb.server.log"):
            RFBServer(server).handle_rfb_connection(conn)
        conn.close.assert_called_once_with()
        self.assertEqual(made, [])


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
