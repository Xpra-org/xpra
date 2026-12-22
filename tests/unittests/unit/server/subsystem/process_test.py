#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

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

    def test_drop_before_session_setup(self):
        from xpra.server.subsystem import process
        server = ProcessServer()
        server.init(self.make_opts(uid=1000, gid=1000, source=("profile",), env=(
            "XDG_RUNTIME_DIR=/tmp/untrusted", "XDG_CURRENT_DESKTOP=custom", "DISPLAY=:77",
        )))
        order = []

        def source(scripts):
            self.assertEqual(scripts, ("profile",))
            self.assertEqual(os.environ["HOME"], "/home/alice")
            order.append("source")
            return {"HOME": "/root", "TEST_PROFILE": "yes", "DESKTOP_SESSION": "profile"}

        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(process, "POSIX", True),
            patch.object(process, "OSX", False),
            patch.object(process, "getuid", return_value=0),
            patch.object(process, "setup_pam_session", return_value=(None, {})),
            patch.object(process, "get_home_for_uid", return_value="/home/alice"),
            patch.object(process, "get_username_for_uid", return_value="alice"),
            patch.object(process, "source_env", side_effect=source),
            patch.object(process, "mkdir_runtime_dir") as mkdir,
            patch("os.path.isdir", return_value=True),
            patch("os.chdir"),
            patch("xpra.util.daemon.setuidgid", side_effect=lambda *_: order.append("drop")),
        ):
            server.prepare_environment(":10", "", True, False, "seamless", {})
            self.assertEqual(order, ["drop", "source"])
            # starting the display must use the values chosen by the server:
            self.assertEqual(os.environ["DISPLAY"], ":10")
            self.assertEqual(os.environ["XDG_CURRENT_DESKTOP"], "")
            server.setup()
            self.assertEqual(order, ["drop", "source"])
            mkdir.assert_called_once_with("/run/user/1000", 1000, 1000)
            self.assertEqual(os.environ["HOME"], "/home/alice")
            self.assertEqual(os.environ["TEST_PROFILE"], "yes")
            self.assertEqual(os.environ["DESKTOP_SESSION"], "profile")
            self.assertEqual(os.environ["XDG_RUNTIME_DIR"], "/run/user/1000")
            # but the `env` option has the final say:
            self.assertEqual(os.environ["DISPLAY"], ":77")
            self.assertEqual(os.environ["XDG_CURRENT_DESKTOP"], "custom")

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
        for xrd in ("/run/user/1000", "/tmp/runtime-1000", "/var/tmp/xrd", "/tmp/.X11-unix-backup", "/tmp/.XIM-unix-backup"):
            self.assertEqual(self.runtime_dir(xrd), xrd)

    def test_unsafe_paths(self):
        # these fall back to the existing value:
        for xrd in ("/tmp", "/var/tmp", "/tmpfoo", "/tmp_evil", "/var/tmpx", "/tmp/../etc", "/etc",
                    "/run/user/0", "/run/user/1001", "/tmp/.X11-unix", "/tmp/.X11-unix/runtime", "/tmp/.XIM-unix", "/tmp/.XIM-unix/runtime"):
            self.assertEqual(self.runtime_dir(xrd), "/run/user/1000", f"{xrd=}")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
