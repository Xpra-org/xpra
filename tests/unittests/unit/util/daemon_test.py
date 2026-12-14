#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2024 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest

from xpra.os_util import POSIX


class TestSelectLogFile(unittest.TestCase):

    def test_absolute_log_file(self):
        from xpra.util.daemon import select_log_file
        result = select_log_file("/tmp", "/var/log/xpra.log", ":10")
        self.assertEqual(result, "/var/log/xpra.log")

    def test_relative_log_file_joined_with_dir(self):
        from xpra.util.daemon import select_log_file
        result = select_log_file("/tmp/logdir", "server.log", ":10")
        self.assertEqual(result, "/tmp/logdir/server.log")

    def test_display_substitution_in_log_file(self):
        from xpra.util.daemon import select_log_file
        result = select_log_file("/tmp", "xpra-$DISPLAY.log", ":7")
        self.assertIn("7", result)

    def test_no_log_file_with_display(self):
        from xpra.util.daemon import select_log_file
        result = select_log_file("/tmp", "", ":5")
        self.assertIn("5", result)
        self.assertTrue(result.endswith(".log"))

    def test_no_log_file_no_display_uses_pid(self):
        from xpra.util.daemon import select_log_file
        result = select_log_file("/tmp", "", "")
        self.assertIn(str(os.getpid()), result)
        self.assertTrue(result.endswith(".log"))


class TestOpenLogFile(unittest.TestCase):

    def test_creates_new_file(self):
        from xpra.util.daemon import open_log_file
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "test.log")
            fd = open_log_file(path)
            self.assertGreaterEqual(fd, 0)
            os.close(fd)
            self.assertTrue(os.path.exists(path))

    def test_renames_existing_file(self):
        from xpra.util.daemon import open_log_file
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "test.log")
            with open(path, "w") as f:
                f.write("old content")
            fd = open_log_file(path)
            os.close(fd)
            self.assertTrue(os.path.exists(path + ".old"))

    def test_raises_on_bad_path(self):
        from xpra.util.daemon import open_log_file
        from xpra.config import InitException
        with self.assertRaises(InitException):
            open_log_file("/nonexistent/dir/test.log")


@unittest.skipUnless(POSIX, "POSIX only")
class TestSetuidgid(unittest.TestCase):

    def test_noop_same_uid_gid(self):
        from xpra.util.daemon import setuidgid
        # calling with current uid/gid should be a no-op
        setuidgid(os.getuid(), os.getgid())

    def test_invalid_uid_raises(self):
        from xpra.util.daemon import setuidgid
        with self.assertRaises((ValueError, OSError)):
            setuidgid(999999, os.getgid())


@unittest.skipUnless(POSIX, "posix only")
class TestUserContext(unittest.TestCase):

    def run_context(self, fail=False):
        from unittest.mock import patch, call, MagicMock
        from xpra.util import daemon
        calls = MagicMock()
        pw = MagicMock(pw_name="someuser")
        with patch("os.geteuid", return_value=0), patch("os.getegid", return_value=0), \
                patch("os.getgroups", return_value=[0, 1]), patch("os.getgrouplist", return_value=[1000, 27]), \
                patch("pwd.getpwuid", return_value=pw), \
                patch("os.setgroups", calls.setgroups), patch("os.setegid", calls.setegid), \
                patch("os.seteuid", calls.seteuid):
            try:
                with daemon.user_context(1000, 1000):
                    calls.inside()
                    if fail:
                        raise RuntimeError("failure")
            except RuntimeError:
                pass
        self.assertEqual(calls.mock_calls, [
            call.setgroups([1000, 27]), call.setegid(1000), call.seteuid(1000),
            call.inside(),
            call.seteuid(0), call.setegid(0), call.setgroups([0, 1]),
        ])

    def test_switches_and_restores(self):
        self.run_context()

    def test_restores_on_error(self):
        self.run_context(fail=True)

    def test_noop_when_not_root(self):
        from unittest.mock import patch
        from xpra.util import daemon
        with patch("os.geteuid", return_value=1000), patch("os.seteuid") as seteuid:
            with daemon.user_context(1001, 1001):
                pass
        seteuid.assert_not_called()

    def test_noop_for_root(self):
        from unittest.mock import patch
        from xpra.util import daemon
        with patch("os.geteuid", return_value=0), patch("os.seteuid") as seteuid:
            with daemon.user_context(0, 0):
                pass
        seteuid.assert_not_called()

    @staticmethod
    def fake_credentials():
        # the effective uid is shared by all the threads, like the real one:
        state = {"euid": 0, "egid": 0, "groups": [0]}
        events = []
        from unittest.mock import patch, MagicMock

        def seteuid(uid):
            state["euid"] = uid
            events.append(("seteuid", uid))

        def setegid(gid):
            state["egid"] = gid

        def setgroups(groups):
            state["groups"] = list(groups)
        patches = (
            patch("os.geteuid", side_effect=lambda: state["euid"]),
            patch("os.getegid", side_effect=lambda: state["egid"]),
            patch("os.getgroups", side_effect=lambda: list(state["groups"])),
            patch("os.getgrouplist", side_effect=lambda name, gid: [gid]),
            patch("pwd.getpwuid", return_value=MagicMock(pw_name="someuser")),
            patch("os.seteuid", side_effect=seteuid),
            patch("os.setegid", side_effect=setegid),
            patch("os.setgroups", side_effect=setgroups),
        )
        return state, events, patches

    def test_threads_wait(self):
        import threading
        from contextlib import ExitStack
        from xpra.util import daemon
        state, events, patches = self.fake_credentials()
        inside = threading.Event()
        release = threading.Event()
        seen_by_second = []

        def first():
            with daemon.user_context(1000, 1000):
                inside.set()
                release.wait(5)
                events.append(("first exits", state["euid"]))

        def second():
            inside.wait(5)
            with daemon.user_context(1001, 1001):
                seen_by_second.append(state["euid"])

        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            t1 = threading.Thread(target=first)
            t2 = threading.Thread(target=second)
            t1.start()
            t2.start()
            inside.wait(5)
            # the second thread must still be waiting:
            t2.join(0.2)
            assert t2.is_alive()
            assert seen_by_second == []
            release.set()
            t1.join(5)
            t2.join(5)
        # the second thread did switch to its own user, after the first one switched back to root:
        self.assertEqual(seen_by_second, [1001])
        self.assertEqual(events, [
            ("seteuid", 1000), ("first exits", 1000), ("seteuid", 0),
            ("seteuid", 1001), ("seteuid", 0),
        ])
        self.assertEqual(state["euid"], 0)

    def test_nested(self):
        from contextlib import ExitStack
        from xpra.util import daemon
        state, events, patches = self.fake_credentials()
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            with daemon.user_context(1000, 1000):
                with daemon.user_context(1000, 1000):
                    assert state["euid"] == 1000
                # still the user's after the nested context exits:
                assert state["euid"] == 1000
        self.assertEqual(events, [("seteuid", 1000), ("seteuid", 0)])


@unittest.skipUnless(POSIX, "posix only")
class TestWarnOtherThreads(unittest.TestCase):

    def run_thread(self, name: str) -> list:
        from threading import Event
        from unittest.mock import patch
        from xpra.util.daemon import warn_other_threads
        from xpra.util.thread import start_thread
        stop = Event()
        start_thread(stop.wait, name, daemon=True)
        try:
            with patch("xpra.util.daemon.get_util_logger") as get_logger:
                warn_other_threads()
        finally:
            stop.set()
        return [str(c) for c in get_logger.return_value.warn.call_args_list]

    def test_warns(self):
        warnings = self.run_thread("some-thread")
        self.assertTrue(any("some-thread" in w for w in warnings), warnings)

    def test_ignores_splash(self):
        warnings = self.run_thread("splash-keepalive")
        self.assertFalse(any("splash-keepalive" in w for w in warnings), warnings)


class TestUserFileContext(unittest.TestCase):

    def test_is_user_location(self):
        from unittest.mock import patch, MagicMock
        from xpra.util.daemon import is_user_location
        env = {"XPRA_SESSION_DIR": "/run/user/1000/xpra/10", "XDG_RUNTIME_DIR": "/run/user/1000"}
        with patch.dict(os.environ, env), patch("pwd.getpwuid", return_value=MagicMock(pw_dir="/home/user")):
            for path in ("/run/user/1000/xpra/10/server.log", "/run/user/1000/x.pid", "/home/user/.xpra/x.log",
                         "/run/user/1000"):
                assert is_user_location(path, 1000), path
            for path in ("/var/log/xpra/server.log", "/run/user/10000/x", "/home/username/x", "/run/xpra/x.pid",
                         "/run/user/1000/../1001/x"):
                assert not is_user_location(path, 1000), path

    def test_context(self):
        from contextlib import nullcontext
        from unittest.mock import patch
        from xpra.util import daemon
        with patch("os.geteuid", return_value=0), patch.object(daemon, "is_user_location", return_value=True):
            assert not isinstance(daemon.user_file_context("/x", 1000, 1000), nullcontext)
            assert isinstance(daemon.user_file_context("/x", 0, 0), nullcontext)
        with patch("os.geteuid", return_value=0), patch.object(daemon, "is_user_location", return_value=False):
            assert isinstance(daemon.user_file_context("/x", 1000, 1000), nullcontext)
        with patch("os.geteuid", return_value=1000), patch.object(daemon, "is_user_location", return_value=True):
            assert isinstance(daemon.user_file_context("/x", 1000, 1000), nullcontext)


@unittest.skipUnless(POSIX, "posix only")
class TestUserPopenArgs(unittest.TestCase):

    def test_root(self):
        from unittest.mock import patch, MagicMock
        from xpra.util.daemon import get_user_popen_args
        with patch("os.getuid", return_value=0), patch("pwd.getpwuid", return_value=MagicMock(pw_name="someuser")), \
                patch("os.getgrouplist", return_value=[1100, 27]):
            self.assertEqual(get_user_popen_args(1100, 1100), {"user": 1100, "group": 1100, "extra_groups": [1100, 27]})

    def test_no_switch(self):
        from unittest.mock import patch
        from xpra.util.daemon import get_user_popen_args
        with patch("os.getuid", return_value=1000):
            self.assertEqual(get_user_popen_args(1100, 1100), {})
        with patch("os.getuid", return_value=0):
            self.assertEqual(get_user_popen_args(0, 0), {})
            self.assertEqual(get_user_popen_args(-1, -1), {})

    def test_unknown_uid(self):
        from unittest.mock import patch
        from xpra.util.daemon import get_user_popen_args
        with patch("os.getuid", return_value=0), patch("pwd.getpwuid", side_effect=KeyError(1100)):
            with self.assertRaises(ValueError):
                get_user_popen_args(1100, 1100)


if __name__ == "__main__":
    unittest.main()
