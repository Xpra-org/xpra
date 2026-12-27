#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 kogeler
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from signal import SIGKILL
from subprocess import Popen, PIPE

from xpra.common import noerr
from xpra.os_util import POSIX
from xpra.client.subsystem.window.signalwatcher import kill_signalwatcher


@unittest.skipUnless(POSIX, "the signal watcher is only used on posix")
class SignalWatcherTest(unittest.TestCase):

    def test_broken_pipe(self):
        # a watcher which is still running but no longer reads its stdin:
        code = "import os, time; os.close(0); print('ready', flush=True); time.sleep(10)"
        proc = Popen([sys.executable, "-c", code], stdin=PIPE, stdout=PIPE, stderr=PIPE)
        proc.stdout_io_watch = 0
        self.addCleanup(proc.wait)
        self.addCleanup(noerr, proc.kill)
        self.assertEqual(proc.stdout.readline(), b"ready\n")
        kill_signalwatcher(proc)
        self.assertTrue(proc.stdin.closed)

    def test_killed_watcher_is_collected(self):
        # a watcher which does not exit in time:
        code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready', flush=True); time.sleep(10)"
        proc = Popen([sys.executable, "-c", code], stdin=PIPE, stdout=PIPE, stderr=PIPE)
        proc.stdout_io_watch = 0
        self.addCleanup(proc.wait)
        self.addCleanup(noerr, proc.kill)
        self.assertEqual(proc.stdout.readline(), b"ready\n")
        kill_signalwatcher(proc)
        self.assertEqual(proc.returncode, -SIGKILL)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
