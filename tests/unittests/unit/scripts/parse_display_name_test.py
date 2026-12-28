#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# This file is part of Xpra.
# Copyright (C) 2020 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
import unittest.mock

from xpra.os_util import WIN32, POSIX
from xpra.util.objects import AdHocStruct
from xpra.scripts.parsing import parse_display_name


def _get_test_socket_dir():
    return tempfile.gettempdir()


def _test_opts():
    socket_dir = _get_test_socket_dir()
    opts = AdHocStruct()
    opts.socket_dirs = [socket_dir]
    opts.socket_dir = socket_dir
    opts.exit_ssh = False
    opts.ssh = "ssh -v "
    opts.remote_xpra = "xpra"
    opts.username = ""
    opts.password = ""
    opts.password_file = None
    opts.ssl = "auto"
    opts.ssl_upgrade = None
    opts.ssl_server_hostname = ""
    opts.ssl_cert = ""
    opts.ssl_key = ""
    opts.ssl_ca_certs = "default"
    opts.ssl_ca_data = ""
    opts.ssl_ciphers = "DEFAULT"
    opts.ssl_protocol = "TLSv1_2"
    opts.ssl_client_verify_mode = "optional"
    opts.ssl_server_verify_mode = "required"
    opts.ssl_verify_flags = "X509_STRICT"
    opts.ssl_check_hostname = True
    opts.ssl_server_hostname = ""
    opts.ssl_options = "ALL,NO_COMPRESSION"
    return opts


def _test_parse_display_name(s, e=None):
    opts = _test_opts()
    r = parse_display_name(opts, s)
    if e:
        for k, v in e.items():
            actual = r.get(k)
            if actual != v:
                raise ValueError(f"expected {v!r} but got {actual!r} for {k!r}"
                                 f" from parse_display_name({s!r})={r!r}, expected {e!r}")
    return r


class TestMain(unittest.TestCase):

    def test_parse_display_name(self):
        socket_dir = _get_test_socket_dir()
        if WIN32:
            fd = _test_parse_display_name("named-pipe://FOO")["named-pipe"]
            sd = _test_parse_display_name("FOO")["named-pipe"]
        else:
            fd = _test_parse_display_name("socket:///FOO")
            sd = _test_parse_display_name("/FOO")
        assert sd == fd, f"expected {fd} but got {sd}"
        t = _test_parse_display_name

        def e(s):
            try:
                t(s)
            except Exception:
                pass
            else:
                raise Exception(f"parse_display_name should fail for {s}")

        if POSIX:
            e("ZZZZZZ")
            t("10", {"display_name": ":10", "local": True, "type": "socket"})
            t(socket_dir + "/thesocket", {"display_name": "socket://" + socket_dir + "/thesocket"})
            t("socket:" + socket_dir + "/thesocket", {"display_name": "socket:" + socket_dir + "/thesocket"})
        e("tcp://host:NOTANUMBER/")
        e("tcp://host:-1/")
        e("tcp://host:65536/")
        t("tcp://username@host/", {"username": "username", "password": None})
        for socktype in ("tcp", "ws", "wss", "ssl", "ssh"):
            # e(socktype+"://a/b/c/d")
            t(socktype + "://username:password@host:10000/DISPLAY?key1=value1", {
                "type": socktype,
                "display": "DISPLAY",
                "key1": "value1",
                "username": "username",
                "password": "password",
                "port": 10000,
                "host": "host",
                "local": False,
            })
        t("tcp://fe80::c1:ac45:7351:ea69:14500", {"host": "fe80::c1:ac45:7351:ea69", "port": 14500})
        t("tcp://fe80::c1:ac45:7351:ea69%eth1:14500", {"host": "fe80::c1:ac45:7351:ea69%eth1", "port": 14500})
        t("tcp://[fe80::c1:ac45:7351:ea69]:14500", {"host": "fe80::c1:ac45:7351:ea69", "port": 14500})
        t("tcp://host/100,key1=value1", {"key1": "value1"})
        t("tcp://host/key1=value1", {"key1": "value1"})
        try:
            # pylint: disable=import-outside-toplevel
            from xpra.net.vsock import CID_ANY, PORT_ANY
        except ImportError:
            pass
        else:
            t("vsock://any:any/", {"vsock": (CID_ANY, PORT_ANY)})
            t("vsock://10:2000/", {"vsock": (10, 2000)})
        t("vnc+ssh://host/0")
        t("tcp://localhost:10000/", {"host": "localhost", "port": 10000, "type": "tcp"})

    def test_percent_encoded_path(self):
        # the path can be a session name, which may need percent-encoding:
        r = _test_parse_display_name("ssh://host/my%20session")
        self.assertEqual(r.get("display"), "my session")
        self.assertEqual(r.get("display_as_args", [])[:1], ["my session"])
        # "," and "=" are consumed as option separators,
        # so they have to be escaped to be part of the session name:
        self.assertEqual(_test_parse_display_name("ssh://host/a%2Cb").get("display"), "a,b")
        self.assertEqual(_test_parse_display_name("ssh://host/x%3Dy").get("display"), "x=y")
        # unencoded paths are unchanged:
        self.assertEqual(_test_parse_display_name("ssh://host/plain").get("display"), "plain")

    def test_percent_encoded_credentials(self):
        # see #5260
        for scheme in ("tcp", "ssl", "ssh", "socket"):
            for userinfo, username, password in (
                ("bob:a%2Fb%3Fc%23d%40e%3Af", "bob", "a/b?c#d@e:f"),
                ("bob%40domain:secret", "bob@domain", "secret"),
                ("bob%3A1:secret", "bob:1", "secret"),
                ("bob:a:b@c", "bob", "a:b@c"),
                # only decoded once:
                ("bob:ab%252Fcd", "bob", "ab%2Fcd"),
                # not an escape sequence:
                ("bob:100%", "bob", "100%"),
                ("bob:a+b", "bob", "a+b"),
            ):
                uri = f"{scheme}://{userinfo}@/path" if scheme == "socket" else f"{scheme}://{userinfo}@host/"
                with self.subTest(uri=uri):
                    r = _test_parse_display_name(uri)
                    self.assertEqual((r.get("username"), r.get("password")), (username, password))

    def test_regenerated_uri_escapes_the_credentials(self):
        # `xpra start` generates a new URI when it has to reconnect
        from xpra.net.connect import display_desc_to_uri
        self.assertEqual(display_desc_to_uri(_test_parse_display_name("ssh://bob:secret@host/10")),
                         "ssh://bob:secret@host/10")
        for userinfo in (
            "bob:a%2Fb%3Fc%23d%40e%3Af", "bob%40domain:secret", "bob%3A1:secret",
            "bob:ab%252Fcd", "bob:100%", "bob:a+b", "bob", ":secret",
        ):
            for scheme in ("tcp", "ssl", "ssh"):
                uri = f"{scheme}://{userinfo}@host/10"
                with self.subTest(uri=uri):
                    expected = _test_parse_display_name(uri)
                    actual = _test_parse_display_name(display_desc_to_uri(expected))
                    for key in ("username", "password", "host", "port", "display"):
                        self.assertEqual(actual.get(key), expected.get(key), key)

    def test_display_from_query_string(self):
        # the empty path after the port does not name a display,
        # so the query string can:
        for uri in ("tcp://host:14500/?display=demo", "tcp://host:14500?display=demo", "tcp://host:14500/demo"):
            self.assertEqual(_test_parse_display_name(uri).get("display"), "demo", uri)
        self.assertNotIn("display", _test_parse_display_name("tcp://host:14500/"))
        # but it still cannot override the one from the path:
        self.assertEqual(_test_parse_display_name("tcp://host:14500/demo?display=other").get("display"), "demo")

    def test_query_string_not_strict_by_default(self):
        # by default (XPRA_PARSING_STRICT off) any query option is accepted,
        # including ones that are not in the URL allow-list:
        r = _test_parse_display_name("tcp://host/?proxy-host=evil.com&proxy-port=1080")
        self.assertEqual(r.get("proxy-host"), "evil.com")
        self.assertEqual(r.get("proxy-port"), "1080")

    def test_query_string_strict_uses_allow_list(self):
        # with XPRA_PARSING_STRICT on, only allow-listed options are kept,
        # so a malicious proxy override cannot smuggle in a MITM:
        os.environ["XPRA_PARSING_STRICT"] = "1"
        try:
            r = _test_parse_display_name("tcp://host/?proxy-host=evil.com&proxy-port=1080&encoding=rgb")
        finally:
            del os.environ["XPRA_PARSING_STRICT"]
        self.assertNotIn("proxy-host", r)
        self.assertNotIn("proxy-port", r)
        # allow-listed options still pass through:
        self.assertEqual(r.get("encoding"), "rgb")

    def test_tcp_with_accepted_ssl_upgrade_certificate(self):
        from xpra.net.tls.common import CERT_FILENAME
        from xpra.net.tls.file import save_ssl_config_file
        with tempfile.TemporaryDirectory() as tmpdir:
            env = {"XPRA_SSL_HOSTS_CONFIG_DIRS": os.path.join(tmpdir, "ssl", "hosts")}
            with unittest.mock.patch.dict(os.environ, env):

                def parse(s, ssl_upgrade="yes"):
                    opts = _test_opts()
                    opts.ssl_upgrade = ssl_upgrade
                    return parse_display_name(opts, s)

                # nothing accepted yet: wait for the server's upgrade offer
                r = parse("tcp://localhost:14500/")
                self.assertEqual(r["type"], "tcp")
                self.assertNotIn("ssl-upgrade-pin", r)
                self.assertTrue(save_ssl_config_file("localhost", 14500, CERT_FILENAME, "certificate", b"cert"))
                r = parse("tcp://localhost:14500/")
                self.assertEqual(r["type"], "ssl")
                self.assertTrue(r["ssl-upgrade-pin"])
                # the certificate is specific to the host and port:
                self.assertEqual(parse("tcp://localhost:14501/")["type"], "tcp")
                self.assertEqual(parse("tcp://otherhost:14500/")["type"], "tcp")
                # only when ssl upgrades are enabled:
                for ssl_upgrade in (None, "no", False):
                    self.assertEqual(parse("tcp://localhost:14500/", ssl_upgrade)["type"], "tcp")
                # and only for tcp:
                for socktype in ("ws", "ssl"):
                    self.assertNotIn("ssl-upgrade-pin", parse(f"{socktype}://localhost:14500/"))


def main():
    unittest.main()


if __name__ == '__main__':
    main()
