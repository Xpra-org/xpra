#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.net.socket_util import SocketListener
from xpra.server import network_util
from xpra.server.network_util import (
    can_upgrade, get_protocol_type, get_ssl_socket_options, get_socket_info, find_www_dir, wrap_ssl_socket,
)


class TestNetworkUtil(unittest.TestCase):

    def test_can_upgrade_flags(self):
        with patch("xpra.server.network_util.has_websocket_handler", return_value=True):
            assert not can_upgrade("tcp", "ssl", {})
            assert can_upgrade("tcp", "ssl", {}, ssl=True)
            assert can_upgrade("tcp", "wss", {}, ssl=True, websocket=True)
            assert not can_upgrade("tcp", "wss", {}, ssl=True)
            assert can_upgrade("ws", "wss", {}, ssl=True)
            assert can_upgrade("ssl", "wss", {}, websocket=True)
            assert can_upgrade("tcp", "ssh", {}, ssh=True)
            assert can_upgrade("tcp", "rfb", {}, rfb=True)
            assert can_upgrade("tcp", "rdp", {}, rdp=True)
            assert not can_upgrade("udp", "ssl", {}, ssl=True)

    def test_can_upgrade_socket_options_win(self):
        with patch("xpra.server.network_util.has_websocket_handler", return_value=True):
            assert can_upgrade("tcp", "ssl", {"ssl": "yes"})
            assert not can_upgrade("tcp", "ssl", {"ssl": "no"}, ssl=True)
            assert not can_upgrade("tcp", "ssh", {"ssh": "off"}, ssh=True)

    def test_can_upgrade_without_websocket_handler(self):
        with patch("xpra.server.network_util.has_websocket_handler", return_value=False):
            assert not can_upgrade("tcp", "ws", {"ws": "yes"}, websocket=True)

    def test_ssl_socket_options(self):
        attrs = {"cert": "/a.pem", "client-verify-mode": "none"}
        options = {"ssl-cert": "/b.pem", "ssl-key-password": "x", "auth": "none"}
        assert get_ssl_socket_options(attrs, options) == {
            "cert": "/b.pem",
            "client_verify_mode": "none",
            "key_password": "x",
        }
        # the attributes are not modified:
        assert attrs["cert"] == "/a.pem"
        # these are not ssl attributes:
        assert get_ssl_socket_options(attrs, {"ssl-mode": "tcp", "ssl-upgrade": "no"}) == get_ssl_socket_options(attrs, {})
        # but typos must not be ignored:
        assert get_ssl_socket_options(attrs, {"ssl-client-verify-mod": "required"})["client_verify_mod"] == "required"

    def test_ssl_wrap_error_shows_the_certificate_paths(self):
        for attrs, options, expected in (
                # the server's own `ssl-cert` option:
                ({"cert": "/server/cert.pem", "key": "/server/key.pem"}, {}, "'/server/cert.pem', '/server/key.pem'"),
                # just for this socket:
                ({}, {"ssl-cert": "/socket/cert.pem"}, "'/socket/cert.pem'"),
                ({"cert": "/server/cert.pem"}, {"ssl-cert": "/socket/cert.pem"}, "'/socket/cert.pem'"),
                ({}, {}, ""),
        ):
            with self.subTest(attrs=attrs, options=options), \
                    patch("xpra.net.tls.socket.ssl_wrap_socket", side_effect=OSError("cannot load")), \
                    patch.object(network_util, "first_time", return_value=True), \
                    patch.object(network_util, "log") as log:
                sock = Mock()
                self.assertIsNone(wrap_ssl_socket("tcp", sock, options, attrs))
                sock.close.assert_called_once()
                messages = [call.args[0] % call.args[1:] for call in log.error.call_args_list]
                self.assertIn(f" check your certificate paths: {expected}" if expected else " no certificate paths specified", messages)

    def test_socket_info(self):
        sockets = [
            SocketListener("tcp", object(), ("127.0.0.1", 10000), {}, lambda: None, lambda: None),
            SocketListener("socket", object(), "/run/xpra/test", {}, lambda: None, lambda: None),
        ]
        with patch("xpra.net.net_util.import_netifaces", return_value=None):
            si = get_socket_info(sockets, websocket=True, ssl=True)
        assert si["tcp"] == {"listeners": [("127.0.0.1", 10000)], "addresses": [("127.0.0.1", 10000)]}
        assert si["ws"]["addresses"] == [("127.0.0.1", 10000)]
        assert si["wss"]["addresses"] == [("127.0.0.1", 10000)]
        assert si["ssl"]["addresses"] == [("127.0.0.1", 10000)]
        assert "ssh" not in si
        assert si["socket"] == {"listeners": ["/run/xpra/test"]}

    def test_protocol_type(self):
        for protocol_type, conn_type, expected in (
                ("tcp", "tcp", "tcp"),
                ("ssl", "ssl", "ssl"),
                ("wss", "wss", "wss"),
                # quic connections use websockets:
                ("quic", "wss", "quic"),
                ("webtransport", "webtransport", "webtransport"),
                ("socket", "socket", "socket"),
        ):
            with self.subTest(expected=expected):
                conn = SimpleNamespace(socktype=conn_type)
                self.assertEqual(get_protocol_type(SimpleNamespace(socket_type=protocol_type, _conn=conn)), expected)
        # must never fail:
        self.assertEqual(get_protocol_type(SimpleNamespace(_conn=SimpleNamespace(socktype="ws"))), "ws")
        self.assertEqual(get_protocol_type(SimpleNamespace(_conn=None)), "tcp")

    def test_find_www_dir_disabled(self):
        assert find_www_dir(False, "/somewhere") == (False, "", [])

    def test_find_www_dir_missing(self):
        with patch.object(network_util, "httplog"):
            html, www_dir, headers = find_www_dir(True, "/this/path/does/not/exist")
        assert html is False
        assert headers == []
        assert www_dir

    def test_parse_html_option_needs_socket(self):
        opts = SimpleNamespace(html="on", bind=(), bind_tcp=(), bind_ws=(), bind_wss=(), bind_ssl=())
        with patch.object(network_util, "httplog"):
            assert network_util.parse_html_option(opts) == (False, "")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
