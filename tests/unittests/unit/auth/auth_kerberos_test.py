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
from xpra.auth import gss, kerberos_password, kerberos_token

MODULES = (gss, kerberos_password, kerberos_token)


def getpwnam(name: str) -> SimpleNamespace:
    # every username has a local account, except "mallory":
    if not name or name == "mallory":
        raise KeyError(name)
    return SimpleNamespace(pw_name=name, pw_uid=1001, pw_gid=2001)


def make_authenticator(module, **kwargs):
    with patch("pwd.getpwnam", getpwnam):
        a = module.Authenticator(**kwargs)
    a.challenge_sent = True
    return a


def check(a, value: str) -> bool:
    if isinstance(a, gss.Authenticator):
        return a.check(value.encode())
    return a.check_password(value)


class KerberosAuthenticatorTest(unittest.TestCase):

    @unittest.skipUnless(POSIX and os.getuid() != 0, "only for servers running as a user")
    def test_user_server_authenticates_its_owner(self):
        for module in MODULES:
            self.assertEqual(module.Authenticator(remote={"username": "bob"}).username, get_username(), module)
            # unless configured otherwise:
            a = module.Authenticator(remote={"username": "bob"}, **{"client-username": "yes"})
            self.assertEqual(a.username, "bob", module)

    @unittest.skipUnless(POSIX, "no password database")
    def test_requires_local_account(self):
        kerberos = ModuleType("kerberos")
        kerberos.checkPassword = Mock()
        kerberos.authGSSServerInit = Mock()
        gssapi = ModuleType("gssapi")
        gssapi.__path__ = []
        gssapi_creds = ModuleType("gssapi.creds")
        gssapi_creds.Credentials = Mock()
        modules = {"kerberos": kerberos, "gssapi": gssapi, "gssapi.creds": gssapi_creds}
        for module in MODULES:
            a = make_authenticator(module, username="mallory", **{"client-username": "yes"})
            with patch.dict(sys.modules, modules):
                self.assertFalse(check(a, "secret"), module)
            with self.assertRaises(RuntimeError):
                a.get_uid()
        kerberos.checkPassword.assert_not_called()
        kerberos.authGSSServerInit.assert_not_called()
        gssapi_creds.Credentials.assert_not_called()

    @unittest.skipUnless(POSIX, "no password database")
    def test_uid_gid_from_local_account(self):
        # the 'uid' and 'gid' options are gone:
        for module in MODULES:
            a = make_authenticator(module, username="alice", uid=0, gid=0, **{"client-username": "yes"})
            self.assertEqual((a.get_uid(), a.get_gid()), (1001, 2001), module)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
