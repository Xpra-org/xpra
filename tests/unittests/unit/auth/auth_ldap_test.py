#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import unittest
from types import ModuleType
from unittest.mock import Mock, patch

from xpra.os_util import POSIX
from xpra.platform.info import get_username
from xpra.auth.ldap import Authenticator


class LDAPError(Exception):
    pass


class LDAPAuthenticatorTest(unittest.TestCase):

    def test_bind_dn_escapes_username(self):
        connection = Mock()
        ldap = ModuleType("ldap")
        ldap.initialize = Mock(return_value=connection)
        ldap.LDAPError = LDAPError
        ldap.INVALID_CREDENTIALS = type("INVALID_CREDENTIALS", (LDAPError,), {})
        ldap.SERVER_DOWN = type("SERVER_DOWN", (LDAPError,), {})
        ldap.OPT_REFERRALS = 1
        ldap.OPT_X_TLS_CACERTFILE = 2
        ldap.__path__ = []

        ldap_dn = ModuleType("ldap.dn")
        ldap_dn.escape_dn_chars = Mock(return_value=r"alice\,ou\=admins\+uid\=root")

        modules = {"ldap": ldap, "ldap.dn": ldap_dn}
        auth = Authenticator(username="alice,ou=admins+uid=root")
        with patch.dict(sys.modules, modules), patch("xpra.auth.ldap.socket.getfqdn", return_value="host.example.test"):
            self.assertTrue(auth.check_password("secret"))

        ldap_dn.escape_dn_chars.assert_called_once_with("alice,ou=admins+uid=root")
        connection.simple_bind_s.assert_called_once_with(r"cn=alice\,ou\=admins\+uid\=root, o=example.test", b"secret")

    @unittest.skipUnless(POSIX and os.getuid() != 0, "only for servers running as a user")
    def test_user_server_authenticates_its_owner(self):
        self.assertEqual(Authenticator(remote={"username": "bob"}).username, get_username())
        # unless configured otherwise:
        self.assertEqual(Authenticator(remote={"username": "bob"}, **{"client-username": "yes"}).username, "bob")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
