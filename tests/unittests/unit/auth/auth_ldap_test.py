#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import socket
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from xpra.os_util import POSIX
from xpra.platform.info import get_username
from xpra.auth.ldap import Authenticator


OPT_REFERRALS = 1
OPT_X_TLS_CACERTFILE = 2
OPT_X_TLS_CACERTDIR = 3
OPT_X_TLS_REQUIRE_CERT = 4
OPT_X_TLS_DEMAND = 5
OPT_X_TLS_NEWCTX = 6
OPT_NETWORK_TIMEOUT = 7
OPT_DESC = 8
# the sockets used by the fake connections:
SOCKETS: list[socket.socket] = []


class LDAPError(Exception):
    pass


def getpwnam(name: str) -> SimpleNamespace:
    # every username has a local account, except "mallory":
    if not name or name == "mallory":
        raise KeyError(name)
    return SimpleNamespace(pw_name=name, pw_uid=1001, pw_gid=2001)


def make_authenticator(**kwargs) -> Authenticator:
    if not POSIX:
        return Authenticator(**kwargs)
    with patch("pwd.getpwnam", getpwnam):
        return Authenticator(**kwargs)


def make_ldap_modules(global_options: dict | None = None) -> dict[str, ModuleType]:
    ldap = ModuleType("ldap")
    # the connection's socket:
    ldap.socketpair = socket.socketpair()
    SOCKETS.extend(ldap.socketpair)
    connection = Mock()
    connection.get_option = Mock(side_effect=lambda option: ldap.socketpair[0].fileno() if option == OPT_DESC else None)
    ldap.initialize = Mock(return_value=connection)
    ldap.get_option = Mock(side_effect=lambda option: (global_options or {}).get(option))
    ldap.LDAPError = LDAPError
    ldap.INVALID_CREDENTIALS = type("INVALID_CREDENTIALS", (LDAPError,), {})
    ldap.SERVER_DOWN = type("SERVER_DOWN", (LDAPError,), {})
    for name in ("OPT_REFERRALS", "OPT_X_TLS_CACERTFILE", "OPT_X_TLS_CACERTDIR",
                 "OPT_X_TLS_REQUIRE_CERT", "OPT_X_TLS_DEMAND", "OPT_X_TLS_NEWCTX", "OPT_NETWORK_TIMEOUT", "OPT_DESC"):
        setattr(ldap, name, globals()[name])
    ldap.__path__ = []

    ldap_dn = ModuleType("ldap.dn")
    ldap_dn.escape_dn_chars = Mock(side_effect=lambda value: value)
    return {"ldap": ldap, "ldap.dn": ldap_dn}


class LDAPAuthenticatorTest(unittest.TestCase):

    def tearDown(self):
        while SOCKETS:
            SOCKETS.pop().close()

    def test_bind_dn_escapes_username(self):
        modules = make_ldap_modules()
        ldap_dn = modules["ldap.dn"]
        ldap_dn.escape_dn_chars = Mock(return_value=r"alice\,ou\=admins\+uid\=root")
        auth = make_authenticator(username="alice,ou=admins+uid=root")
        with patch.dict(sys.modules, modules), patch("xpra.auth.ldap.socket.getfqdn", return_value="host.example.test"):
            self.assertTrue(auth.check_password("secret"))

        ldap_dn.escape_dn_chars.assert_called_once_with("alice,ou=admins+uid=root")
        connection = modules["ldap"].initialize.return_value
        connection.simple_bind.assert_called_once_with(r"cn=alice\,ou\=admins\+uid\=root, o=example.test", b"secret")

    def test_bind_dn_does_not_expand_username_as_template(self):
        modules = make_ldap_modules()
        auth = make_authenticator(username="%domain")
        with patch.dict(sys.modules, modules), patch("xpra.auth.ldap.socket.getfqdn", return_value="host.example.test"):
            self.assertTrue(auth.check_password("secret"))

        connection = modules["ldap"].initialize.return_value
        connection.simple_bind.assert_called_once_with(r"cn=%domain, o=example.test", b"secret")

    def test_requires_tls(self):
        with self.assertRaises(ValueError):
            make_authenticator(username="alice", tls="0")
        for kwargs in ({}, {"tls": "1"}):
            modules = make_ldap_modules()
            with patch.dict(sys.modules, modules):
                self.assertTrue(make_authenticator(username="alice", **kwargs).check_password("secret"))
            modules["ldap"].initialize.assert_called_once()
            self.assertEqual(modules["ldap"].initialize.call_args.args[0], "ldaps://localhost:636")

    def test_verifies_certificate(self):
        conf_cacert = {OPT_X_TLS_CACERTFILE: "/etc/ssl/ca.pem", OPT_X_TLS_CACERTDIR: "/etc/ssl/certs"}
        for kwargs, global_options, cacert in (
            ({}, {}, []),
            # `ldap.conf` settings are copied to the connection:
            ({}, conf_cacert, [(OPT_X_TLS_CACERTFILE, "/etc/ssl/ca.pem"), (OPT_X_TLS_CACERTDIR, "/etc/ssl/certs")]),
            ({"cacert": "/path/to/ca.pem"}, conf_cacert, [(OPT_X_TLS_CACERTFILE, "/path/to/ca.pem")]),
        ):
            modules = make_ldap_modules(global_options)
            with patch.dict(sys.modules, modules):
                self.assertTrue(make_authenticator(username="alice", **kwargs).check_password("secret"))
            connection = modules["ldap"].initialize.return_value
            options = [c.args for c in connection.set_option.call_args_list]
            # the TLS options only apply to a new TLS context:
            self.assertEqual(options, [
                (OPT_REFERRALS, 0), (OPT_NETWORK_TIMEOUT, 10),
                (OPT_X_TLS_REQUIRE_CERT, OPT_X_TLS_DEMAND), *cacert, (OPT_X_TLS_NEWCTX, 0),
            ])

    def test_timeouts(self):
        modules = make_ldap_modules()
        with patch.dict(sys.modules, modules), patch("xpra.auth.ldap.LDAP_TIMEOUT", 3):
            self.assertTrue(make_authenticator(username="alice").check_password("secret"))
        connection = modules["ldap"].initialize.return_value
        self.assertIn((OPT_NETWORK_TIMEOUT, 3), [c.args for c in connection.set_option.call_args_list])
        connection.result3.assert_called_once_with(connection.simple_bind.return_value, all=1, timeout=3)
        # the response is read without blocking, so that the timeout applies:
        fd = modules["ldap"].socketpair[0].fileno()
        if POSIX:
            self.assertFalse(os.get_blocking(fd))
        # the bind times out:
        modules = make_ldap_modules()
        connection = modules["ldap"].initialize.return_value
        connection.result3.side_effect = type("TIMEOUT", (LDAPError,), {})
        with patch.dict(sys.modules, modules):
            self.assertFalse(make_authenticator(username="alice").check_password("secret"))

    @unittest.skipUnless(POSIX, "no password database")
    def test_requires_local_account(self):
        auth = make_authenticator(username="mallory", uid=0, gid=0)
        ldap = ModuleType("ldap")
        ldap.initialize = Mock()
        with patch.dict(sys.modules, {"ldap": ldap}):
            self.assertFalse(auth.check_password("secret"))
        ldap.initialize.assert_not_called()
        with self.assertRaises(RuntimeError):
            auth.get_uid()

    def test_refuses_empty_password(self):
        # an empty password would be an unauthenticated bind, which some servers accept,
        # this must not rely on an `assert` since `python -O` removes them:
        modules = make_ldap_modules()
        auth = make_authenticator(username="alice")
        with patch.dict(sys.modules, modules):
            self.assertFalse(auth.check_password(""))
        modules["ldap"].initialize.assert_not_called()

    @unittest.skipUnless(POSIX, "no password database")
    def test_uid_gid_from_local_account(self):
        # the 'uid' and 'gid' options are gone:
        auth = make_authenticator(username="alice", uid=0, gid=0)
        self.assertEqual((auth.get_uid(), auth.get_gid()), (1001, 2001))

    @unittest.skipUnless(POSIX and os.getuid() != 0, "only for servers running as a user")
    def test_user_server_authenticates_its_owner(self):
        self.assertEqual(Authenticator(remote={"username": "bob"}).username, get_username())
        # unless configured otherwise:
        self.assertEqual(Authenticator(remote={"username": "bob"}, **{"client-username": "yes"}).username, "bob")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
