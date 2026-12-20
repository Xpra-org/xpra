#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from errno import ELOOP, ENOTDIR
from pathlib import Path
from stat import S_IFDIR, S_IMODE, ST_UID
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from xpra.os_util import OSX, POSIX
from xpra.server.subsystem.process import ProcessServer


class ProcessServerTest(unittest.TestCase):

    @staticmethod
    def make_opts(**kwargs):
        opts = {
            "uid": os.getuid(),
            "gid": os.getgid(),
            "env": (),
            "source": (),
            "wm_name": "",
            "xvfb": "",
            "chdir": "",
        }
        opts.update(kwargs)
        return SimpleNamespace(**opts)

    def test_setup_configures_env_and_chdir(self):
        server = SimpleNamespace()
        opts = self.make_opts(env=("A=B",), chdir="/tmp")
        process = ProcessServer(server)
        with patch("xpra.server.subsystem.process.getuid", return_value=1), \
                patch("xpra.server.subsystem.process.configure_env") as configure_env, \
                patch("xpra.server.subsystem.process.os.chdir") as chdir:
            process.init(opts)
            process.setup()
            process.setup()
        configure_env.assert_called_once_with(opts.env)
        chdir.assert_called_once_with("/tmp")

    def test_setup_root_switches_user(self):
        server = SimpleNamespace()
        opts = self.make_opts(uid=1000, gid=1000, env=("A=B",))
        process = ProcessServer(server)
        with patch("xpra.server.subsystem.process.POSIX", True), \
                patch("xpra.server.subsystem.process.getuid", return_value=0), \
                patch("xpra.server.subsystem.process.get_username_for_uid", return_value="alice"), \
                patch("xpra.server.subsystem.process.get_home_for_uid", return_value="/home/alice"), \
                patch("xpra.server.subsystem.process.get_shell_for_uid", return_value="/bin/sh"), \
                patch("xpra.util.daemon.setuidgid") as setuidgid, \
                patch("xpra.server.subsystem.process.configure_env") as configure_env, \
                patch("xpra.server.subsystem.process.os.chdir") as chdir, \
                patch.dict(os.environ, {}, clear=True):
            process.init(opts)
            process.protected_env = {"PROTECTED": "1"}
            process.setup()
            assert os.environ["HOME"] == "/home/alice"
            assert os.environ["USER"] == "alice"
            assert os.environ["LOGNAME"] == "alice"
            assert os.environ["SHELL"] == "/bin/sh"
            assert os.environ["PROTECTED"] == "1"
        setuidgid.assert_called_once_with(1000, 1000)
        configure_env.assert_called_once_with(opts.env)
        chdir.assert_called_once_with("/home/alice")
        assert opts.chdir == ""
        assert process.chdir == "/home/alice"

    def test_prepare_environment_does_not_source(self):
        server = SimpleNamespace()
        opts = self.make_opts(source=("/etc/profile",), wm_name="xpra")
        process = ProcessServer(server)
        process.init(opts)
        with patch("xpra.server.subsystem.process.source_env") as source_env, \
                patch("xpra.server.subsystem.process.setup_pam_session", return_value=(None, {})), \
                patch("xpra.server.subsystem.process.setup_runtime_dir", return_value=("", {})), \
                patch.dict(os.environ, {}, clear=True):
            process.prepare_environment(":100", "", True, False, "seamless", {})
            assert os.environ["DISPLAY"] == ":100"
        source_env.assert_not_called()

    SOURCED_ENV = {
        # the server's choices must be preserved:
        "HOME": "/root",
        "USER": "root",
        "DISPLAY": ":99",
        "XAUTHORITY": "/tmp/other-xauthority",
        "PROTECTED": "sourced",
        # these are honoured:
        "PATH": "/sourced/bin",
        "SOURCED": "1",
        "A": "sourced",
    }

    def test_setup_root_sources_as_user(self):
        server = SimpleNamespace()
        opts = self.make_opts(uid=1000, gid=1000, env=("A=B",), source=("/etc/profile",))
        process = ProcessServer(server)
        events = []

        def setuidgid(uid, gid):
            events.append(("setuidgid", uid, gid))

        def source_env(source):
            events.append(("source_env", source, os.environ.get("HOME"), os.environ.get("USER")))
            return dict(self.SOURCED_ENV)

        def configure_env(env):
            events.append(("configure_env", env))
            os.environ["A"] = "B"

        with patch("xpra.server.subsystem.process.POSIX", True), \
                patch("xpra.server.subsystem.process.getuid", return_value=0), \
                patch("xpra.server.subsystem.process.get_username_for_uid", return_value="alice"), \
                patch("xpra.server.subsystem.process.get_home_for_uid", return_value="/home/alice"), \
                patch("xpra.server.subsystem.process.get_shell_for_uid", return_value="/bin/sh"), \
                patch("xpra.util.daemon.setuidgid", side_effect=setuidgid), \
                patch("xpra.server.subsystem.process.source_env", side_effect=source_env), \
                patch("xpra.server.subsystem.process.configure_env", side_effect=configure_env), \
                patch("xpra.server.subsystem.process.os.chdir"), \
                patch.dict(os.environ, {"DISPLAY": ":100", "XAUTHORITY": "/xauthority", "PATH": "/usr/bin"},
                           clear=True):
            process.init(opts)
            process.protected_env = {"PROTECTED": "1"}
            process.setup()
            env = dict(os.environ)
        assert events == [
            ("setuidgid", 1000, 1000),
            # the scripts run as the user, with the user's identity:
            ("source_env", ("/etc/profile",), "/home/alice", "alice"),
            ("configure_env", ("A=B",)),
        ]
        assert env["HOME"] == "/home/alice"
        assert env["USER"] == "alice"
        assert env["DISPLAY"] == ":100"
        assert env["XAUTHORITY"] == "/xauthority"
        assert env["PROTECTED"] == "1"
        assert env["PATH"] == "/sourced/bin"
        assert env["SOURCED"] == "1"
        # `env` takes precedence over `source`:
        assert env["A"] == "B"

    def test_setup_sources_without_switching_user(self):
        server = SimpleNamespace()
        opts = self.make_opts(env=("A=B",), source=("/etc/profile",))
        process = ProcessServer(server)
        events = []

        def source_env(source):
            events.append(("source_env", source))
            return dict(self.SOURCED_ENV)

        def configure_env(env):
            events.append(("configure_env", env))
            os.environ["A"] = "B"

        with patch("xpra.server.subsystem.process.getuid", return_value=1000), \
                patch("xpra.server.subsystem.process.source_env", side_effect=source_env), \
                patch("xpra.server.subsystem.process.configure_env", side_effect=configure_env), \
                patch.dict(os.environ, {"DISPLAY": ":100", "XAUTHORITY": "/xauthority", "HOME": "/home/bob"},
                           clear=True):
            process.init(opts)
            process.protected_env = {"PROTECTED": "1"}
            process.setup()
            env = dict(os.environ)
        assert events == [("source_env", ("/etc/profile",)), ("configure_env", ("A=B",))]
        assert env["DISPLAY"] == ":100"
        assert env["XAUTHORITY"] == "/xauthority"
        assert env["PROTECTED"] == "1"
        assert env["PATH"] == "/sourced/bin"
        assert env["SOURCED"] == "1"
        assert env["A"] == "B"
        # not switching user, so the scripts are allowed to change these, as before:
        assert env["HOME"] == "/root"

    def test_setup_without_source(self):
        server = SimpleNamespace()
        process = ProcessServer(server)
        with patch("xpra.server.subsystem.process.getuid", return_value=1000), \
                patch("xpra.server.subsystem.process.source_env") as source_env, \
                patch("xpra.server.subsystem.process.configure_env"):
            process.init(self.make_opts())
            process.setup()
        source_env.assert_not_called()

    def test_get_info(self):
        server = SimpleNamespace()
        opts = self.make_opts(uid=1000, gid=1000, chdir="/tmp")
        process = ProcessServer(server)
        process.init(opts)
        with patch("xpra.server.subsystem.process.POSIX", True), \
                patch("xpra.server.subsystem.process.getuid", return_value=0):
            assert process.get_info(None) == {
                "process": {
                    "uid": 1000,
                    "gid": 1000,
                    "root": True,
                    "chdir": "/tmp",
                    "applied": False,
                },
            }


class RuntimeDirTest(unittest.TestCase):

    def runtime_dir(self, xrd: str, uid=1000) -> str:
        """ the runtime directory a server started as root with `--uid` would create, from the `env` option """
        from xpra.server.subsystem import process
        with patch.object(process, "getuid", return_value=0), \
                patch.object(process, "POSIX", True), \
                patch.object(process, "OSX", False), \
                patch.object(process, "create_runtime_dir", side_effect=lambda d, *_args: d), \
                patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/run/user/1000"}):
            return process.setup_runtime_dir((f"XDG_RUNTIME_DIR={xrd}", ), uid, uid, {})[0]

    def test_safe_paths(self):
        for xrd in ("/run/user/1000", "/var/run/user/1000", "/tmp/runtime-1000", "/var/tmp/xrd",
                    "/tmp/.X11-unix-backup", "/tmp/.XIM-unix-backup"):
            self.assertEqual(self.runtime_dir(xrd), xrd)

    def test_unsafe_paths(self):
        # these fall back to the existing value:
        for xrd in ("/tmp", "/var/tmp", "/tmpfoo", "/tmp_evil", "/var/tmpx", "/tmp/../etc", "/etc",
                    "/run/user/0", "/run/user/1001", "/tmp/.X11-unix", "/tmp/.X11-unix/runtime", "/tmp/.XIM-unix", "/tmp/.XIM-unix/runtime"):
            self.assertEqual(self.runtime_dir(xrd), "/run/user/1000", f"{xrd=}")

    @unittest.skipUnless(POSIX and not OSX, "uses POSIX runtime directories")
    def test_temporary_runtime_directories_are_created_in_user_context(self):
        from xpra.server.subsystem import process

        uid, gid = os.geteuid(), os.getegid()
        active = False

        @contextmanager
        def user_context(session_uid, session_gid):
            nonlocal active
            self.assertEqual((session_uid, session_gid), (uid, gid))
            active = True
            try:
                yield
            finally:
                active = False

        real_mkdir = os.mkdir

        def mkdir(*args, **kwargs):
            self.assertTrue(active)
            return real_mkdir(*args, **kwargs)

        with TemporaryDirectory() as parent:
            runtime = str(Path(parent) / "runtime")
            with (
                patch.object(process, "getuid", return_value=0),
                patch("xpra.util.daemon.user_context", side_effect=user_context),
                patch.object(os, "mkdir", side_effect=mkdir) as create,
                patch.object(os, "fchown") as change_owner,
            ):
                self.assertEqual(process.create_runtime_dir(runtime, uid, gid), runtime)
            self.assertEqual([call.args[0] for call in create.call_args_list], ["runtime", "xpra"])
            change_owner.assert_not_called()
            self.assertEqual(S_IMODE(Path(runtime, "xpra").stat().st_mode), 0o700)

    @unittest.skipUnless(POSIX and not OSX, "uses POSIX runtime directories")
    def test_existing_runtime_directory_requires_expected_owner(self):
        from xpra.server.subsystem import process

        with TemporaryDirectory() as parent, process.open_runtime_directory(parent) as fd:
            path = Path(parent) / "runtime"
            path.mkdir(mode=0o700)
            with patch.object(os, "fchown") as change_owner:
                with self.assertRaisesRegex(PermissionError, "unexpected runtime directory owner"):
                    with process.mkdir_runtime_dir(str(path), fd, os.geteuid() + 1):
                        self.fail("opened a runtime directory owned by a different user")
            change_owner.assert_not_called()

    @unittest.skipUnless(POSIX and not OSX, "uses POSIX runtime directories")
    def test_trusted_runtime_parent_rejects_an_intermediate_symlink(self):
        from xpra.server.subsystem import process

        with TemporaryDirectory() as parent:
            target = Path(parent) / "target"
            (target / "user").mkdir(parents=True)
            link = Path(parent) / "link"
            link.symlink_to(target, target_is_directory=True)
            with patch.object(os, "fstat", return_value=SimpleNamespace(st_uid=0, st_mode=S_IFDIR | 0o755)):
                with self.assertRaises(OSError) as error:
                    with process.open_trusted_runtime_parent(str(link / "user")):
                        self.fail("followed a symlink while opening a trusted runtime parent")
            self.assertIn(error.exception.errno, (ELOOP, ENOTDIR))

    @unittest.skipUnless(POSIX and not OSX, "uses POSIX runtime directories")
    def test_failed_runtime_ownership_handoff_removes_new_directory(self):
        from xpra.server.subsystem import process

        with TemporaryDirectory() as parent, process.open_runtime_directory(parent) as fd:
            path = Path(parent) / "runtime"
            with (
                patch.object(os, "fstat", return_value=SimpleNamespace(st_uid=0, st_mode=S_IFDIR | 0o700)),
                patch.object(os, "fchown", side_effect=PermissionError("handoff failed")),
                self.assertRaisesRegex(PermissionError, "handoff failed"),
            ):
                with process.mkdir_runtime_dir(str(path), fd, 1234, handoff_gid=5678):
                    self.fail("opened a runtime directory after ownership handoff failed")
            self.assertFalse(path.exists())

    @unittest.skipUnless(POSIX and not OSX, "uses POSIX runtime directories")
    def test_concurrent_system_creators_wait_for_ownership_handoff(self):
        import fcntl
        from xpra.server.subsystem import process

        uid, gid = 1234, 5678
        handing_off = Event()
        contender = Event()
        release = Event()
        handed_off = Event()
        real_fstat, real_stat, real_flock = os.fstat, os.stat, fcntl.flock

        with TemporaryDirectory() as parent:
            runtime = str(Path(parent) / str(uid))

            def reported_owner(info, owner):
                fields = list(info)
                fields[ST_UID] = owner
                return os.stat_result(fields)

            def stat(path, **kwargs):
                info = real_stat(path, **kwargs)
                return reported_owner(info, uid if handed_off.is_set() else 0) if path == str(uid) else info

            def fstat(fd):
                info = real_fstat(fd)
                if handed_off.is_set() and info.st_ino == real_stat(runtime).st_ino:
                    return reported_owner(info, uid)
                return reported_owner(info, 0)

            def fchown(fd, session_uid, session_gid):
                self.assertEqual((session_uid, session_gid), (uid, gid))
                self.assertEqual(real_fstat(fd).st_ino, real_stat(runtime).st_ino)
                handing_off.set()
                self.assertTrue(release.wait(5), "timed out waiting for the concurrent creator")
                handed_off.set()

            def flock(fd, operation):
                if handing_off.is_set():
                    contender.set()
                real_flock(fd, operation)

            def open_runtime():
                with process.open_system_runtime_dir(runtime, uid, gid) as fd:
                    return os.fstat(fd).st_uid

            with (
                patch.object(process, "open_trusted_runtime_parent", side_effect=process.open_runtime_directory),
                patch.object(os, "stat", side_effect=stat),
                patch.object(os, "fstat", side_effect=fstat),
                patch.object(os, "fchown", side_effect=fchown) as change_owner,
                patch.object(fcntl, "flock", side_effect=flock),
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                first = pool.submit(open_runtime)
                try:
                    self.assertTrue(handing_off.wait(5), "the first creator never reached ownership handoff")
                    second = pool.submit(open_runtime)
                    self.assertTrue(contender.wait(5), "the second creator never tried to acquire the lock")
                finally:
                    release.set()
                self.assertEqual((first.result(), second.result()), (uid, uid))
                change_owner.assert_called_once()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
