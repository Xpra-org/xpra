#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import random
import sys
import unittest
from subprocess import PIPE, Popen
from unittest.mock import MagicMock, patch

from xpra.auth.otpscreen import Authenticator, gen_secret, get_peer
from xpra.net.bytestreams import SocketConnection
from xpra.net.digest import gendigest, get_digests, get_salt, get_salt_digests
from xpra.util.objects import typedict

# stands in for the dialog: verifies that the code arrives on stdin, then stays up
DIALOG = "import sys, time; print(sys.stdin.readline().strip(), flush=True); time.sleep(60)"


class OTPScreenTest(unittest.TestCase):

    def setUp(self):
        self.commands = []
        self.processes = []
        self.now = 1000.0
        for target, replacement in {
            "xpra.auth.otpscreen.Popen": self.popen,
            "xpra.auth.otpscreen.monotonic": lambda: self.now,
            "xpra.util.child_reaper.get_child_reaper": MagicMock(),
        }.items():
            p = patch(target, replacement)
            p.start()
            self.addCleanup(p.stop)

    def popen(self, cmd, **kwargs):
        self.commands.append(cmd)
        proc = Popen([sys.executable, "-c", DIALOG], stdout=PIPE, **kwargs)
        self.processes.append(proc)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc

    def begin(self, **kwargs):
        auth = Authenticator(**{"username": "foo", "verify-username": "no"} | kwargs)
        self.addCleanup(auth.cleanup)
        self.assertTrue(auth.requires_challenge())
        self.assertTrue(auth.get_challenge(get_digests())[0])
        auth.choose_salt_digest(get_salt_digests())
        return auth

    def respond(self, auth, value: str) -> bool:
        client_salt = get_salt(32)
        salt = gendigest(auth.salt_digest, client_salt, auth.salt or b"0" * 32)
        return bool(auth.authenticate(typedict({
            "challenge_response": gendigest(auth.digest, value, salt),
            "challenge_client_salt": client_salt,
        })))

    def test_gen_secret(self):
        for mode, count in (("digits", 6), ("alpha", 8), ("alphanumeric", 12)):
            self.assertEqual(len(gen_secret(mode, count)), count)
        self.assertTrue(gen_secret("digits", 100).isdigit())
        self.assertTrue(gen_secret("alpha", 100).isalpha())
        self.assertRaises(RuntimeError, gen_secret, "invalid", 6)

    def test_secret_is_not_predictable(self):
        state = random.getstate()
        self.addCleanup(random.setstate, state)
        random.seed(1)
        first = gen_secret("alphanumeric", 32)
        random.seed(1)
        self.assertNotEqual(first, gen_secret("alphanumeric", 32))

    def test_valid(self):
        auth = self.begin(timeout=60)
        self.now += 59
        self.assertTrue(self.respond(auth, auth.secret))

    def test_wrong_code_ends_the_attempt(self):
        auth = self.begin()
        self.assertFalse(self.respond(auth, "wrong"))
        self.assertFalse(self.respond(auth, auth.secret))

    def test_expired(self):
        auth = self.begin(timeout=60)
        self.now += 60
        self.assertFalse(self.respond(auth, auth.secret))
        # still expired:
        self.assertFalse(self.respond(auth, auth.secret))

    def test_dialog(self):
        auth = self.begin(mode="alpha", count=20, timeout=60)
        # other users can see the command line, so the code must not be there:
        self.assertNotIn(auth.secret, " ".join(self.commands[0]))
        self.assertEqual(self.commands[0][-3:], ["otp", "-", "60"])
        proc = self.processes[0]
        self.assertEqual(proc.stdout.readline().strip(), auth.secret)
        # the dialog is closed as soon as there is a response:
        self.assertIsNone(proc.poll())
        self.assertTrue(self.respond(auth, auth.secret))
        self.assertNotEqual(proc.wait(10), 0)

    def test_get_peer(self):
        for local, remote, expected in (
                (("10.0.0.1", 10000), ("10.0.0.2", 5000), "10.0.0.2:5000"),
                (("::1", 10000, 0, 0), ("fe80::2", 5000, 0, 3), "[fe80::2]:5000"),
                ("/run/xpra/socket", "", "socket socket:/run/xpra/socket"),
        ):
            conn = SocketConnection(None, local, remote, local, "socket")
            self.assertEqual(get_peer(conn), expected)
        self.assertEqual(get_peer(None), "")

    def test_dialog_shows_peer(self):
        conn = SocketConnection(None, ("10.0.0.1", 10000), ("10.0.0.2", 5000), "", "tcp")
        # these values come from the client:
        remote = {"hostname": "trusted", "username": "admin"}
        self.begin(connection=conn, remote=remote, timeout=60)
        self.assertEqual(self.commands[0][-4:], ["otp", "-", "60", "10.0.0.2:5000"])

    def test_secret_is_not_logged(self):
        with patch("xpra.auth.otpscreen.log") as log:
            auth = self.begin(mode="alpha", count=20)
        self.assertNotIn(auth.secret, str(log.mock_calls))


def main():
    unittest.main()


if __name__ == "__main__":
    main()
