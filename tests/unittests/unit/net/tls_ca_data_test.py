#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.net.socket_util import get_ssl_wrap_socket_context
from xpra.scripts.config import InitException


class TLSCADataTest(unittest.TestCase):

    def test_explicit_invalid_ca_data_is_rejected(self):
        for value in ("invalid!", "?", "---", "0xnot-hex"):
            with self.subTest(value=value), self.assertRaisesRegex(InitException, "invalid ssl-ca-data"):
                get_ssl_wrap_socket_context(server_side=False, ca_data=value)


if __name__ == "__main__":
    unittest.main()
