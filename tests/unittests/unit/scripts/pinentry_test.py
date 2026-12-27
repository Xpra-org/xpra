#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from subprocess import Popen, PIPE

from xpra.os_util import POSIX
from xpra.scripts.pinentry import do_run_pinentry

# answers a single request, then ignores SIGTERM:
SCRIPT = """
import signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print("OK ready", flush=True)
sys.stdin.readline()
print("D secret", flush=True)
time.sleep(30)
"""


class PinentryTest(unittest.TestCase):

    @unittest.skipUnless(POSIX, "SIGTERM cannot be ignored")
    def test_still_running(self):
        proc = Popen([sys.executable, "-c", SCRIPT], stdin=PIPE, stdout=PIPE, stderr=PIPE)
        messages = ["GETPIN"]
        received = []
        try:
            r = do_run_pinentry(proc, lambda: messages.pop(0) if messages else None,
                                lambda _message, line: received.append(line))
            self.assertEqual(r, -1)
            self.assertEqual(received, [b"OK ready\n", b"D secret\n"])
        finally:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    unittest.main()
