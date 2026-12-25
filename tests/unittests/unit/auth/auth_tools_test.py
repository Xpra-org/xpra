#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib import import_module
from importlib.util import find_spec
from io import StringIO
from unittest.mock import patch

from xpra.util.env import OSEnvContext


def run_tool(name: str, *args) -> tuple[int, str]:
    out = StringIO()
    with redirect_stdout(out):
        r = import_module(f"xpra.auth.{name}").main([name, *args])
    return r, out.getvalue()


class AuthToolsTest(unittest.TestCase):
    """ the authentication modules can be tested from the command line """

    def test_challenge(self) -> None:
        # the value must reach the authentication check unmodified,
        # and the exit code must match the result
        for name, method, value in (
            ("kerberos_password", "check_password", "secret"),
            ("kerberos_token", "check_password", "secret"),
            ("ldap", "check_password", "secret"),
            ("ldap3", "check_password", "secret"),
            ("gss", "check", b"secret"),
        ):
            auth_class = import_module(f"xpra.auth.{name}").Authenticator
            username = "DOMAIN\\foo" if name == "ldap3" else "foo"
            for success in (True, False):
                with self.subTest(module=name, success=success):
                    with patch.object(auth_class, method, return_value=success) as check:
                        r, out = run_tool(name, username, "secret")
                    check.assert_called_once_with(value)
                    self.assertEqual(r, int(not success))
                    self.assertIn(f"success: {success}", out)

    @unittest.skipUnless(find_spec("pyotp"), "pyotp is not installed")
    def test_otp_secret(self) -> None:
        from xpra.auth.otp import Authenticator
        with self.assertRaisesRegex(ValueError, "the OTP secret is empty"):
            Authenticator(username="foo", secret="")
        self.assertEqual(Authenticator(username="foo", secret="JBSWY3DP").secret, "JBSWY3DP")

    def verify_database(self, name: str, uri: str) -> None:
        self.assertEqual(run_tool(name, uri, "create")[0], 0)
        self.assertEqual(run_tool(name, uri, "add", "foo", "secret")[0], 0)
        r, out = run_tool(name, uri, "list")
        self.assertEqual(r, 0)
        self.assertIn("1 rows found", out)
        for username, password, code, message in (
            ("foo", "secret", 0, "success"),
            ("foo", "wrong", 1, "incorrect password"),
            ("bar", "secret", 1, "no password found"),
        ):
            with self.subTest(username=username, password=password):
                r, out = run_tool(name, uri, "authenticate", username, password)
                self.assertEqual(r, code)
                self.assertIn(message, out)
        self.assertEqual(run_tool(name, uri, "remove", "foo")[0], 0)
        self.assertIn("no rows found", run_tool(name, uri, "list")[1])

    def test_missing_uri(self) -> None:
        for name in ("sql", "mysql"):
            with self.assertRaisesRegex(ValueError, f"{name} authentication requires a database"):
                import_module(f"xpra.auth.{name}").Authenticator(username="foo")

    def test_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.verify_database("sqlite", os.path.join(directory, "test.sdb"))

    @unittest.skipUnless(find_spec("sqlalchemy"), "sqlalchemy is not installed")
    def test_sqlalchemy(self) -> None:
        from xpra.auth import sql
        real_class = sql.Authenticator

        def authenticator(**kwargs):
            # the sqlite driver uses a different parameter style:
            return real_class(password_query="SELECT password FROM users WHERE username=(?)",
                              sessions_query="SELECT uid, gid, displays, env_options, session_options "
                                             "FROM users WHERE username=(?) AND password=(?)", **kwargs)
        with tempfile.TemporaryDirectory() as directory, OSEnvContext(PARAMSTYLE="?"):
            with patch.object(sql, "Authenticator", authenticator):
                self.verify_database("sql", "sqlite:///" + os.path.join(directory, "test.sdb"))


def main():
    unittest.main()


if __name__ == '__main__':
    main()
