#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest

from xpra.os_util import POSIX
from xpra.platform.info import get_username
from xpra.auth import gss, kerberos_password, kerberos_token

MODULES = (gss, kerberos_password, kerberos_token)


class KerberosAuthenticatorTest(unittest.TestCase):

    @unittest.skipUnless(POSIX and os.getuid() != 0, "only for servers running as a user")
    def test_user_server_authenticates_its_owner(self):
        for module in MODULES:
            self.assertEqual(module.Authenticator(remote={"username": "bob"}).username, get_username(), module)
            # unless configured otherwise:
            a = module.Authenticator(remote={"username": "bob"}, **{"client-username": "yes"})
            self.assertEqual(a.username, "bob", module)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
