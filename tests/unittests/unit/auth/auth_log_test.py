#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from xpra.auth import file, gss, kerberos_token, keycloak, multifile, sys_auth_base
from xpra.challenge import gss as gss_handler, kerberos as kerberos_handler
from xpra.net import digest
from xpra.util.objects import typedict

SECRET = "S3cretT0ken"


class AuthLogTest(unittest.TestCase):

    def assert_not_logged(self, module, function, *args):
        # the modules can share the same logger, or not:
        with patch.object(module, "log") as log, patch.object(digest, "log", log):
            function(*args)
        self.assertTrue(log.mock_calls)
        self.assertNotIn(SECRET, str(log.mock_calls), module.__name__)

    def test_challenge_response(self):
        caps = typedict({"challenge_response": SECRET.encode(), "challenge_client_salt": b"client-salt"})
        for module, cls in {
            sys_auth_base: sys_auth_base.SysAuthenticatorBase,
            file: file.Authenticator,
            multifile: multifile.Authenticator,
        }.items():
            a = Mock(salt=b"salt", digest="hmac+sha256", username="foo")
            a.get_passwords.return_value = ("password", )
            a.get_password.return_value = "password"
            a.get_auth_info.return_value = ("foo", "password", 0, 0, [], {}, {})
            a.get_response_salt.return_value = b"salt"
            self.assert_not_logged(module, cls.authenticate_hmac, a, caps)

    def test_verify_digest(self):
        self.assert_not_logged(digest, digest.verify_digest, "hmac+sha256", "password", b"salt", SECRET.encode())
        # the expected value is just as sensitive:
        expected = digest.gendigest("hmac+sha256", "password", b"salt").decode()
        with patch.object(digest, "log") as log:
            self.assertFalse(digest.verify_digest("hmac+sha256", "password", b"salt", SECRET.encode()))
        self.assertNotIn(expected, str(log.mock_calls))

    def test_tokens(self):
        a = Mock()
        a.is_challenge_missing.return_value = True
        self.assert_not_logged(kerberos_token, kerberos_token.Authenticator.check_password, a, SECRET)
        self.assert_not_logged(gss, gss.Authenticator.check, a, SECRET.encode())

    def test_keycloak(self):
        a = Mock(state="state")
        a.is_challenge_missing.return_value = False
        for response in (
            '{"code": "%s", "state": "state"}' % SECRET,
            '{"code": "%s", "state": "other"}' % SECRET,
            '["%s"]' % SECRET,
            SECRET,
        ):
            self.assert_not_logged(keycloak, keycloak.Authenticator.check, a, response.encode())

    def test_client_tokens(self):
        kerberos = ModuleType("kerberos")
        kerberos.authGSSClientInit = Mock(return_value=(1, "context"))
        kerberos.authGSSClientStep = Mock()
        kerberos.authGSSClientResponse = Mock(return_value=SECRET)
        handler = SimpleNamespace(services=("*", ))
        with patch.dict(sys.modules, {"kerberos": kerberos, "winkerberos": kerberos}):
            self.assert_not_logged(kerberos_handler, kerberos_handler.Handler.handle,
                                   handler, b"", "kerberos:service", "")
        handler.gssapi = Mock()
        handler.gssapi.SecurityContext.return_value.step.return_value = SECRET.encode()
        gssapi = {name: Mock() for name in ("gssapi", "gssapi.raw")}
        with patch.dict(sys.modules, gssapi):
            self.assert_not_logged(gss_handler, gss_handler.Handler.handle,
                                   handler, b"", "gss:service", "")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
