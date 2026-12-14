#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2023 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from itertools import product
from unittest.mock import Mock, patch

from xpra.exit_codes import ExitCode
from xpra.scripts.config import InitExit, dict_to_validated_config
from xpra.scripts.server import do_run_server


class TestServer(unittest.TestCase):

    def test_root_upgrade_with_uid_or_gid_refused(self):
        modes = ("upgrade", "upgrade-seamless", "upgrade-desktop", "upgrade-monitor")
        target_ids = ((1000, 1000), (1000, 0), (0, 1000))
        defaults = dict_to_validated_config({})
        opts = defaults.clone()
        opts.splash = False
        for mode, (uid, gid) in product(modes, target_ids):
            with self.subTest(mode=mode, uid=uid, gid=gid), \
                    patch("xpra.scripts.server.POSIX", True), \
                    patch("xpra.scripts.server.getuid", return_value=0), \
                    patch("xpra.scripts.server._do_run_server") as run_server:
                opts.uid, opts.gid = uid, gid
                with self.assertRaises(InitExit) as cm:
                    do_run_server("xpra", ["xpra", mode, ":100"], Mock(), opts, [":100"], mode, ":100",
                                  defaults)
                self.assertEqual(cm.exception.status, ExitCode.UNSUPPORTED)
                run_server.assert_not_called()


if __name__ == "__main__":
    unittest.main()
