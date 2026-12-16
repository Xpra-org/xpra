#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from unittest.mock import patch

from xpra.scripts.config import make_defaults_struct
from xpra.server import features


class TestRFBFeature(unittest.TestCase):

    def test_bind_rfb_without_rfb_upgrade(self):
        for rfb_upgrade, bind_rfb, expected in (
            ("5", [], True),
            ("0", [], False),
            ("0", ["127.0.0.1:5900"], True),
        ):
            opts = make_defaults_struct()
            opts.rfb_upgrade = rfb_upgrade
            opts.bind_rfb = bind_rfb
            with self.subTest(rfb_upgrade=rfb_upgrade, bind_rfb=bind_rfb), patch.dict(vars(features)), \
                    patch.dict(os.environ, {"XPRA_ENFORCE_FEATURES": "0"}):
                features.set_server_features(opts, "shadow")
                self.assertEqual(features.rfb, expected)


if __name__ == "__main__":
    unittest.main()
