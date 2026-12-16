#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.auth.ldap3 import Authenticator

NT_HASH = "aad3b435b51404eeaad3b435b51404ee:31d6cfe0d16ae931b73c59d7e0c089c0"


def make_ldap3() -> SimpleNamespace:
    connection = Mock()
    connection.bind = Mock(return_value=True)
    return SimpleNamespace(
        Server=Mock(), Connection=Mock(return_value=connection), Tls=Mock(),
        ALL="ALL", SIMPLE="SIMPLE", SASL="SASL", NTLM="NTLM",
    )


class LDAP3AuthenticatorTest(unittest.TestCase):

    def check(self, auth: Authenticator, password: str) -> tuple[bool, SimpleNamespace]:
        ldap3 = make_ldap3()
        with patch.dict(sys.modules, {"ldap3": ldap3}):
            return auth.check_password(password), ldap3

    def test_authentication_mechanisms(self):
        for authentication in ("simple", "NTLM"):
            Authenticator(username="alice", authentication=authentication)
        for authentication in ("sasl", "SASL", "anonymous", "foo"):
            with self.assertRaises(ValueError):
                Authenticator(username="alice", authentication=authentication)

    def test_ntlm_refuses_nt_hash(self):
        auth = Authenticator(username="CORP\\alice")
        for password in (NT_HASH, NT_HASH.upper(), "x" * 32 + ":" + "y" * 32):
            r, ldap3 = self.check(auth, password)
            self.assertFalse(r)
            ldap3.Connection.assert_not_called()

    def test_ntlm_password(self):
        auth = Authenticator(username="CORP\\alice")
        for password in ("secret", NT_HASH + ":", NT_HASH[1:]):
            r, ldap3 = self.check(auth, password)
            self.assertTrue(r)
            self.assertEqual(ldap3.Connection.call_args.kwargs["password"], password)

    def test_simple_accepts_hash_shaped_password(self):
        auth = Authenticator(username="uid=alice,dc=example,dc=com", authentication="simple")
        r, ldap3 = self.check(auth, NT_HASH)
        self.assertTrue(r)
        self.assertEqual(ldap3.Connection.call_args.kwargs["password"], NT_HASH)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
