#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from contextlib import redirect_stdout
from importlib import import_module
from io import StringIO
from unittest.mock import patch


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


def main():
    unittest.main()


if __name__ == '__main__':
    main()
