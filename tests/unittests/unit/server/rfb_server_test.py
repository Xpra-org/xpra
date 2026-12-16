#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.scripts.config import make_defaults_struct
from xpra.server import features
from xpra.server.rfb.server import RFBServer


class TestRFBConnection(unittest.TestCase):

    def test_socket_type_auth(self):
        def do_make_protocol(_socktype, conn, _options, protocol_class):
            return protocol_class(conn)

        for socktype in ("tcp", "rfb"):
            authenticator = object()
            make_authenticators = Mock(return_value=(authenticator,))
            server = SimpleNamespace(session_name="test", subsystems={
                "auth": SimpleNamespace(make_authenticators=make_authenticators),
            }, do_make_protocol=do_make_protocol)
            rfb = RFBServer(server)
            conn = SimpleNamespace(socktype=socktype, socktype_wrapped=socktype, options={}, target="test")
            with self.subTest(socktype=socktype), patch.object(RFBServer, "_get_rfb_desktop_model", object), \
                    patch("xpra.server.rfb.server.RFBServerProtocol") as protocol_class:
                rfb.handle_rfb_connection(conn)
                make_authenticators.assert_called_once_with(socktype, {}, conn)
                self.assertIs(protocol_class.call_args.args[1], authenticator)
                protocol_class.return_value.send_protocol_handshake.assert_called_once_with()

    def test_multiple_modules_refused(self):
        server = SimpleNamespace(session_name="test", subsystems={
            "auth": SimpleNamespace(make_authenticators=Mock(return_value=(object(), object()))),
        }, do_make_protocol=Mock())
        conn = SimpleNamespace(socktype="rfb", socktype_wrapped="rfb", options={}, close=Mock())
        with patch.object(RFBServer, "_get_rfb_desktop_model", object), patch("xpra.server.rfb.server.log"):
            RFBServer(server).handle_rfb_connection(conn)
        conn.close.assert_called_once_with()
        server.do_make_protocol.assert_not_called()


class TestRFBFeature(unittest.TestCase):

    def test_bind_rfb_without_rfb_upgrade(self):
        for rfb_upgrade, bind_rfb, expected in (
            ("5", [], True),
            ("0", [], False),
            ("0", ["127.0.0.1:5900"], True),
        ):
            opts = make_defaults_struct()
            opts.rfb_upgrade = rfb_upgrade
            opts.bind_rfb = bind_rfb
            with self.subTest(rfb_upgrade=rfb_upgrade, bind_rfb=bind_rfb), patch.dict(vars(features)), \
                    patch.dict(os.environ, {"XPRA_ENFORCE_FEATURES": "0"}):
                features.set_server_features(opts, "shadow")
                self.assertEqual(features.rfb, expected)


if __name__ == "__main__":
    unittest.main()
