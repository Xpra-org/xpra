#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from subprocess import TimeoutExpired
from unittest.mock import MagicMock, patch

from xpra.os_util import LINUX
try:
    from xpra.codecs.evdi import load
except ImportError:
    load = None


@unittest.skipUnless(LINUX, "evdi is only supported on Linux")
@unittest.skipUnless(load, "the evdi codec was not built")
class EvdiLoadTest(unittest.TestCase):

    def load(self, proc) -> bool:
        with patch.object(load, "which", return_value="/sbin/modprobe"), \
             patch.object(load, "Popen", return_value=proc):
            return load.load_evdi_module()

    def test_exit_code(self):
        for exit_code, loaded in ((0, True), (1, False)):
            proc = MagicMock()
            proc.wait.return_value = exit_code
            self.assertEqual(self.load(proc), loaded)
            proc.kill.assert_not_called()

    def test_timeout(self):
        proc = MagicMock()
        proc.wait.side_effect = TimeoutExpired("modprobe", 10)
        with patch.object(load, "log"):
            self.assertFalse(self.load(proc))
        proc.kill.assert_called_once_with()
        # `modprobe` may not be killable, so we must not wait for it again:
        proc.wait.assert_called_once()
        proc.__exit__.assert_not_called()


if __name__ == "__main__":
    unittest.main()
