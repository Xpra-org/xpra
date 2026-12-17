#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import ssl
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.os_util import POSIX
from xpra.platform.info import get_username
from xpra.auth.ldap3 import Authenticator

NT_HASH = "aad3b435b51404eeaad3b435b51404ee:31d6cfe0d16ae931b73c59d7e0c089c0"
USERNAME_FORMAT = "uid=%username,ou=people,dc=example,dc=com"


def make_ldap3_modules() -> dict[str, SimpleNamespace]:
    connection = Mock()
    connection.bind = Mock(return_value=True)
    ldap3 = SimpleNamespace(
        Server=Mock(), Connection=Mock(return_value=connection), Tls=Mock(),
        ALL="ALL", SIMPLE="SIMPLE", NTLM="NTLM",
    )
    dn = SimpleNamespace(escape_rdn=Mock(side_effect=lambda rdn: f"escaped({rdn})"))
    return {"ldap3": ldap3, "ldap3.utils": SimpleNamespace(dn=dn), "ldap3.utils.dn": dn}


def getpwnam(name: str) -> SimpleNamespace:
    # every username has a local account, except "mallory":
    if not name or name == "mallory":
        raise KeyError(name)
    uid = {"alice": 1001, "bob": 1002}.get(name, 1999)
    return SimpleNamespace(pw_name=name, pw_uid=uid, pw_gid=uid + 1000)


def make_authenticator(**kwargs) -> Authenticator:
    if not POSIX:
        return Authenticator(**kwargs)
    with patch("pwd.getpwnam", getpwnam):
        return Authenticator(**kwargs)


def ntlm(**kwargs) -> Authenticator:
    return make_authenticator(domain="CORP", **kwargs)


def simple(**kwargs) -> Authenticator:
    return make_authenticator(authentication="simple", username_format=USERNAME_FORMAT, **kwargs)


class LDAP3AuthenticatorTest(unittest.TestCase):

    def check(self, auth: Authenticator, password: str) -> tuple[bool, dict[str, SimpleNamespace]]:
        modules = make_ldap3_modules()
        with patch.dict(sys.modules, modules):
            return auth.check_password(password), modules

    def assert_bind(self, auth: Authenticator, user: str, password="secret") -> SimpleNamespace:
        r, modules = self.check(auth, password)
        self.assertTrue(r)
        kwargs = modules["ldap3"].Connection.call_args.kwargs
        self.assertEqual(kwargs["user"], user)
        self.assertEqual(kwargs["password"], password)
        return modules["ldap3.utils.dn"]

    def assert_no_bind(self, auth: Authenticator, password="secret") -> None:
        r, modules = self.check(auth, password)
        self.assertFalse(r)
        modules["ldap3"].Connection.assert_not_called()

    def test_authentication_mechanisms(self):
        ntlm(username="alice")
        simple(username="alice")
        for authentication in ("sasl", "SASL", "anonymous", "foo"):
            with self.assertRaises(ValueError):
                ntlm(username="alice", authentication=authentication)

    def test_requires_tls(self):
        for make in (ntlm, simple):
            with self.assertRaises(ValueError):
                make(username="alice", tls="0")
            for kwargs in ({}, {"tls": "1"}):
                r, modules = self.check(make(username="alice", **kwargs), "secret")
                self.assertTrue(r)
                server_kwargs = modules["ldap3"].Server.call_args.kwargs
                self.assertTrue(server_kwargs["use_ssl"])
                self.assertEqual(server_kwargs["port"], 636)

    def test_verifies_certificate(self):
        # the 'ssl-validate' and 'ssl-version' options are gone:
        for kwargs in ({}, {"ssl-validate": "NONE", "ssl-version": "TLSv1"}, {"cacert": "/path/to/ca.pem"}):
            r, modules = self.check(ntlm(username="alice", **kwargs), "secret")
            self.assertTrue(r)
            ldap3 = modules["ldap3"]
            ldap3.Tls.assert_called_once_with(validate=ssl.CERT_REQUIRED, ca_certs_file=kwargs.get("cacert", ""))
            self.assertIs(ldap3.Server.call_args.kwargs["tls"], ldap3.Tls.return_value)

    def test_timeouts(self):
        for timeout in (10, 3):
            with patch("xpra.auth.ldap3.LDAP_TIMEOUT", timeout):
                r, modules = self.check(ntlm(username="alice"), "secret")
            self.assertTrue(r)
            ldap3 = modules["ldap3"]
            self.assertEqual(ldap3.Server.call_args.kwargs["connect_timeout"], timeout)
            self.assertEqual(ldap3.Connection.call_args.kwargs["receive_timeout"], timeout)

    def test_ntlm_requires_domain(self):
        for kwargs in ({}, {"domain": ""}):
            with self.assertRaises(ValueError):
                Authenticator(username="alice", **kwargs)

    def test_simple_requires_username_format(self):
        for kwargs in ({}, {"username_format": ""}, {"username_format": "uid=alice,dc=example,dc=com"}):
            with self.assertRaises(ValueError):
                Authenticator(username="alice", authentication="simple", **kwargs)
        with patch("xpra.auth.ldap3.LDAP3_USERNAME_FORMAT", USERNAME_FORMAT):
            auth = Authenticator(username="alice", authentication="simple")
        self.assertEqual(auth.username_format, USERNAME_FORMAT)

    def test_ntlm_bind_user(self):
        self.assert_bind(ntlm(username="alice"), "CORP\\alice")

    def test_ntlm_refuses_other_principals(self):
        for username in ("", "OTHER\\alice", "CORP\\alice", "\\alice", "alice@corp.example.com", "alice@"):
            self.assert_no_bind(ntlm(username=username))

    def test_ntlm_refuses_client_principal(self):
        # the username comes from the client's hello:
        auth = ntlm(remote={"username": "OTHER\\alice"}, **{"client-username": "yes"})
        self.assertEqual(auth.username, "OTHER\\alice")
        self.assert_no_bind(auth)

    @unittest.skipUnless(POSIX and os.getuid() != 0, "only for servers running as a user")
    def test_user_server_authenticates_its_owner(self):
        auth = ntlm(remote={"username": "bob"})
        self.assertEqual(auth.username, get_username())
        self.assert_bind(auth, f"CORP\\{get_username()}")
        # unless configured otherwise:
        auth = ntlm(remote={"username": "bob"}, **{"client-username": "yes"})
        self.assert_bind(auth, "CORP\\bob")

    @unittest.skipUnless(POSIX, "no password database")
    def test_requires_local_account(self):
        for auth in (ntlm(username="mallory"), simple(username="mallory")):
            self.assert_no_bind(auth)
            with self.assertRaises(RuntimeError):
                auth.get_uid()

    @unittest.skipUnless(POSIX, "no password database")
    def test_uid_gid_from_local_account(self):
        for auth in (ntlm(username="alice"), simple(username="alice")):
            self.assertEqual((auth.get_uid(), auth.get_gid()), (1001, 2001))
        # the 'uid' and 'gid' options are gone:
        auth = ntlm(username="bob", uid=0, gid=0)
        self.assertEqual((auth.get_uid(), auth.get_gid()), (1002, 2002))

    def test_simple_bind_dn(self):
        dn = self.assert_bind(simple(username="alice,ou=admins"),
                              "uid=escaped(alice,ou=admins),ou=people,dc=example,dc=com")
        dn.escape_rdn.assert_called_once_with("alice,ou=admins")

    def test_simple_refuses_empty_username(self):
        self.assert_no_bind(simple(username=""))

    def test_ntlm_refuses_nt_hash(self):
        auth = ntlm(username="alice")
        for password in (NT_HASH, NT_HASH.upper(), "x" * 32 + ":" + "y" * 32):
            self.assert_no_bind(auth, password)

    def test_ntlm_password(self):
        auth = ntlm(username="alice")
        for password in ("secret", NT_HASH + ":", NT_HASH[1:]):
            self.assert_bind(auth, "CORP\\alice", password)

    def test_simple_accepts_hash_shaped_password(self):
        self.assert_bind(simple(username="alice"), "uid=escaped(alice),ou=people,dc=example,dc=com", NT_HASH)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
