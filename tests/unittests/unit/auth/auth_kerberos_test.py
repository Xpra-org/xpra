#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import tempfile
import unittest
from ctypes.util import find_library
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from xpra.os_util import POSIX
from xpra.platform.info import get_username
from xpra.auth import gss, kerberos_password, kerberos_token
from xpra.auth.common import kerberos_localname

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


def fake_localname(principal: str) -> str:
    # the default mapping, with EXAMPLE.TEST as the default realm:
    user, _, realm = principal.partition("@")
    return user if realm == "EXAMPLE.TEST" and "/" not in user else ""


def make_kerberos_module(principal: str) -> ModuleType:
    kerberos = ModuleType("kerberos")
    kerberos.authGSSServerInit = Mock(return_value=(1, "context"))
    kerberos.authGSSServerStep = Mock(return_value=1)
    kerberos.authGSSServerTargetName = Mock(return_value="xpra/host.example.test@EXAMPLE.TEST")
    kerberos.authGSSServerUserName = Mock(return_value=principal)
    kerberos.authGSSServerClean = Mock()
    return kerberos


def make_gssapi_modules(principal: str, complete=True) -> dict[str, ModuleType]:
    gssapi = ModuleType("gssapi")
    gssapi.__path__ = []
    creds = ModuleType("gssapi.creds")
    creds.Credentials = Mock()
    sec_contexts = ModuleType("gssapi.sec_contexts")
    context = SimpleNamespace(step=Mock(), complete=complete, initiator_name=principal)
    sec_contexts.SecurityContext = Mock(return_value=context)
    return {"gssapi": gssapi, "gssapi.creds": creds, "gssapi.sec_contexts": sec_contexts}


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

    @unittest.skipUnless(POSIX, "no password database")
    def test_principal_maps_to_username(self):
        for principal, valid in {
            "alice@EXAMPLE.TEST": True,
            # any other principal with a valid ticket:
            "bob@EXAMPLE.TEST": False,
            "alice@OTHER.TEST": False,
            "alice/admin@EXAMPLE.TEST": False,
        }.items():
            for module in (gss, kerberos_token):
                a = make_authenticator(module, username="alice", **{"client-username": "yes"})
                if module is gss:
                    modules = make_gssapi_modules(principal)
                else:
                    modules = {"kerberos": make_kerberos_module(principal)}
                with patch.dict(sys.modules, modules), patch("xpra.auth.common.kerberos_localname", fake_localname):
                    self.assertEqual(check(a, "token"), valid, (module, principal))

    @unittest.skipUnless(POSIX, "no password database")
    def test_gss_incomplete_context(self):
        a = make_authenticator(gss, username="alice", **{"client-username": "yes"})
        with patch.dict(sys.modules, make_gssapi_modules("alice@EXAMPLE.TEST", complete=False)), \
                patch("xpra.auth.common.kerberos_localname", fake_localname):
            self.assertFalse(check(a, "token"))

    @unittest.skipUnless(POSIX and find_library("krb5"), "no krb5 library")
    def test_kerberos_localname(self):
        # the real krb5 library, with a test configuration:
        default = "[libdefaults]\n default_realm = EXAMPLE.TEST\n dns_lookup_realm = false\n"
        rules = default + (
            "[realms]\n EXAMPLE.TEST = {\n"
            "  auth_to_local = RULE:[1:$1@$0](.*@TRUSTED\\.TEST)s/@.*//\n"
            "  auth_to_local = DEFAULT\n }\n"
        )
        for config, expected in {
            default: {
                "alice@EXAMPLE.TEST": "alice",
                "alice@example.test": "",
                "alice@OTHER.TEST": "",
                "alice/admin@EXAMPLE.TEST": "",
                "carol@TRUSTED.TEST": "",
                "": "",
                "alice\0@EXAMPLE.TEST": "",
            },
            rules: {
                "alice@EXAMPLE.TEST": "alice",
                "alice@OTHER.TEST": "",
                "carol@TRUSTED.TEST": "carol",
            },
        }.items():
            with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
                f.write(config)
                f.flush()
                with patch.dict(os.environ, {"KRB5_CONFIG": f.name}):
                    for principal, localname in expected.items():
                        self.assertEqual(kerberos_localname(principal), localname, (principal, config))


def main():
    unittest.main()


if __name__ == "__main__":
    main()
