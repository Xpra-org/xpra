#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from xpra.os_util import POSIX
from xpra.platform.info import get_username
from xpra.auth.ldap import Authenticator


class LDAPError(Exception):
    pass


def getpwnam(name: str) -> SimpleNamespace:
    # every username has a local account, except "mallory":
    if not name or name == "mallory":
        raise KeyError(name)
    return SimpleNamespace(pw_name=name, pw_uid=1001, pw_gid=2001)


def make_authenticator(**kwargs) -> Authenticator:
    with patch("pwd.getpwnam", getpwnam):
        return Authenticator(**kwargs)


def make_ldap_modules() -> dict[str, ModuleType]:
    ldap = ModuleType("ldap")
    ldap.initialize = Mock(return_value=Mock())
    ldap.LDAPError = LDAPError
    ldap.INVALID_CREDENTIALS = type("INVALID_CREDENTIALS", (LDAPError,), {})
    ldap.SERVER_DOWN = type("SERVER_DOWN", (LDAPError,), {})
    ldap.OPT_REFERRALS = 1
    ldap.OPT_X_TLS_CACERTFILE = 2
    ldap.__path__ = []

    ldap_dn = ModuleType("ldap.dn")
    ldap_dn.escape_dn_chars = Mock(side_effect=lambda value: value)
    return {"ldap": ldap, "ldap.dn": ldap_dn}


class LDAPAuthenticatorTest(unittest.TestCase):

    def test_bind_dn_escapes_username(self):
        modules = make_ldap_modules()
        ldap_dn = modules["ldap.dn"]
        ldap_dn.escape_dn_chars = Mock(return_value=r"alice\,ou\=admins\+uid\=root")
        auth = make_authenticator(username="alice,ou=admins+uid=root")
        with patch.dict(sys.modules, modules), patch("xpra.auth.ldap.socket.getfqdn", return_value="host.example.test"):
            self.assertTrue(auth.check_password("secret"))

        ldap_dn.escape_dn_chars.assert_called_once_with("alice,ou=admins+uid=root")
        connection = modules["ldap"].initialize.return_value
        connection.simple_bind_s.assert_called_once_with(r"cn=alice\,ou\=admins\+uid\=root, o=example.test", b"secret")

    def test_requires_tls(self):
        with self.assertRaises(ValueError):
            make_authenticator(username="alice", tls="0")
        for kwargs in ({}, {"tls": "1"}):
            modules = make_ldap_modules()
            with patch.dict(sys.modules, modules):
                self.assertTrue(make_authenticator(username="alice", **kwargs).check_password("secret"))
            modules["ldap"].initialize.assert_called_once()
            self.assertEqual(modules["ldap"].initialize.call_args.args[0], "ldaps://localhost:636")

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
