#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import tempfile
import time
import unittest
from select import select
from subprocess import DEVNULL, TimeoutExpired
from threading import Thread
from unittest.mock import patch

from xpra.net.ssh import exec_client
from xpra.os_util import POSIX
from xpra.util import child_reaper


@unittest.skipUnless(POSIX, "requires POSIX signals and inherited pipe descriptors")
class SSHExecClientTest(unittest.TestCase):
    def connect(self, exit_ssh=True, ignore_sigterm=False):
        release_read, release_write = os.pipe()
        self.addCleanup(os.close, release_write)
        if ignore_sigterm:
            setup, wait = "signal.signal(signal.SIGTERM, signal.SIG_IGN)", ""
        else:
            # block SIGTERM and collect it with `sigwait`:
            # with a handler and `signal.pause()`, the child would hang forever
            # if the signal arrived just before `pause()` was called
            setup, wait = "signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})", "signal.sigwait({signal.SIGTERM})"
        command = "\n".join((
            "import os, signal",
            setup,
            "print('ready', flush=True)",
            wait,
            f"os.read({release_read}, 1)",
            "raise SystemExit(7)",
        ))
        try:
            with patch.object(exec_client, "get_ssh_kwargs", return_value={"stderr": DEVNULL, "pass_fds": (release_read,)}):
                conn = exec_client.connect_to({
                    "full_ssh": [sys.executable, "-c", command],
                    "remote_xpra": ["xpra"], "proxy_command": ["_proxy"], "display_as_args": [],
                    "host": "fixture", "exit_ssh": exit_ssh, "env": os.environ.copy(),
                })
        finally:
            os.close(release_read)
        child = conn.process[0]
        with patch.object(child_reaper.GLib, "timeout_add"):
            reaper = child_reaper.ChildReaper()
        # XpraClientBase.make_protocol registers the transport's Popen this way.
        process, name, command = conn.process
        info = reaper.add_process(process, name, command, ignore=True, forget=False)

        def cleanup():
            try:
                os.write(release_write, b"x")
            except BrokenPipeError:
                pass
            conn.close()
            try:
                child.wait(timeout=3)
            except TimeoutExpired:
                child.kill()
                child.wait(timeout=3)
        self.addCleanup(cleanup)
        self.assertTrue(select((child.stdout,), (), (), 3)[0], "child did not become ready")
        self.assertEqual(child.stdout.readline(), b"ready\n")
        return conn, child, release_write, reaper, info

    def close(self, conn):
        errors = []

        def close():
            try:
                conn.close()
                conn.close()
            except Exception as exc:
                errors.append(exc)

        with patch.object(exec_client, "start_thread") as start:
            closer = Thread(target=close, daemon=True)
            closer.start()
            closer.join(3)
            self.assertFalse(closer.is_alive(), "close blocked waiting for SSH to exit")
            start.assert_not_called()
        self.assertEqual(errors, [])

    def test_owned_tunnel_reaped_by_normal_polling(self):
        for ignore_sigterm in (False, True):
            with self.subTest(ignore_sigterm=ignore_sigterm):
                conn, child, release, reaper, info = self.connect(ignore_sigterm=ignore_sigterm)
                with patch.object(child, "kill") as kill:
                    self.close(conn)
                    reaper.poll()
                    self.assertFalse(info.dead)
                    self.assertIsNone(child.returncode)
                    os.write(release, b"x")
                    deadline = time.monotonic() + 3
                    while not info.dead and time.monotonic() < deadline:
                        reaper.poll()
                        time.sleep(0.01)
                    self.assertTrue(info.dead, "SSH was not reaped")
                    self.assertEqual(info.returncode, 7)
                    self.assertEqual(child.returncode, 7)
                    self.assertRaises(ChildProcessError, os.waitpid, child.pid, os.WNOHANG)
                    kill.assert_not_called()

    def test_shared_tunnel_is_left_running(self):
        conn, child, _release, reaper, info = self.connect(exit_ssh=False, ignore_sigterm=True)
        with patch.object(child, "terminate") as terminate:
            self.close(conn)
            reaper.poll()
            self.assertFalse(info.dead)
            self.assertIsNone(child.returncode)
            terminate.assert_not_called()

    def test_already_exited_tunnel(self):
        conn, child, release, reaper, info = self.connect(ignore_sigterm=True)
        os.write(release, b"x")
        self.assertEqual(child.wait(timeout=3), 7)
        with patch.object(child, "terminate") as terminate:
            self.close(conn)
            reaper.poll()
            self.assertTrue(info.dead)
            self.assertEqual(info.returncode, 7)
            self.assertEqual(child.returncode, 7)
            terminate.assert_not_called()

    def test_failure_does_not_log_the_password(self):
        conn = exec_client.connect_to({
            "display_name": "ssh://alice:secret@fixture/10",
            "full_ssh": [sys.executable, "-c", "raise SystemExit(255)"],
            "remote_xpra": ["xpra"], "proxy_command": ["_proxy"], "display_as_args": [],
            "host": "fixture", "env": os.environ.copy(),
        })
        self.addCleanup(conn.close)
        conn.process[0].wait(timeout=5)
        with patch.object(exec_client, "log") as log:
            self.assertRaises(exec_client.ConnectionClosedException, conn.read, 1)
        log.error.assert_any_call(" for server: ssh://alice:***@fixture/10")
        self.assertNotIn("secret", str(log.mock_calls))

    def test_failure_does_not_log_the_putty_password(self):
        from xpra.scripts.ssh_args import get_ssh_args, get_ssh_proxy_args
        with tempfile.TemporaryDirectory() as tmpdir:
            plink = os.path.join(tmpdir, "plink")
            desc = {
                "display_name": "ssh://alice:S3%20cret@fixture/10", "is_putty": True,
                "remote_xpra": ["xpra"], "proxy_command": ["_proxy"], "display_as_args": [],
                "host": "fixture", "username": "alice", "password": "S3 cret",
                "proxy_host": "proxy", "proxy_username": "bob", "proxy_password": "H1 dden",
            }
            desc["full_ssh"] = [plink] + get_ssh_args(desc, [plink]) + get_ssh_proxy_args(desc, [plink])
            command = str(desc["full_ssh"])
            self.assertIn("S3 cret", command)
            self.assertIn("H1 dden", command)
            with patch.object(exec_client, "log") as log:
                # the command does not exist yet:
                with self.assertRaises(exec_client.InitExit) as context:
                    exec_client.connect_to(desc)
                with open(plink, "w", encoding="utf8") as f:
                    f.write("#!/bin/sh\nexit 1\n")
                os.chmod(plink, 0o700)
                conn = exec_client.connect_to(desc)
                self.addCleanup(conn.close)
                conn.process[0].wait(timeout=5)
                self.assertRaises(exec_client.ConnectionClosedException, conn.read, 1)
        # only the text is redacted, not the command we run:
        self.assertIn("S3 cret", conn.process[2])
        log.error.assert_any_call(" the command line used was:")
        for message in (str(context.exception), str(log.error.mock_calls)):
            self.assertEqual(message.count("***"), 3 if "for server" in message else 2, message)
        for text in ("S3", "cret", "H1", "dden"):
            self.assertNotIn(text, str(context.exception) + str(log.mock_calls))


if __name__ == "__main__":
    unittest.main()
