#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import unittest
from subprocess import check_output
from tempfile import TemporaryDirectory
from unittest.mock import patch

from xpra.platform.posix import paths
from xpra.util.env import osexpand


class PosixPathsTest(unittest.TestCase):

    def test_root_does_not_fallback_to_run_user_0(self):
        with patch.dict(os.environ, {}, clear=False), \
                patch("xpra.platform.posix.paths.os.geteuid", return_value=0), \
                patch("xpra.platform.posix.paths.sys.platform", "linux"):
            os.environ.pop("XDG_RUNTIME_DIR", None)
            assert paths.get_runtime_dir() == ""

    def test_root_can_expand_the_runtime_dir_for_another_user(self):
        with patch.dict(os.environ, {}, clear=False), \
                patch("xpra.platform.posix.paths.os.geteuid", return_value=0), \
                patch("xpra.platform.posix.paths.os.path.exists", return_value=True), \
                patch("xpra.platform.posix.paths.os.path.isdir", return_value=True), \
                patch("xpra.platform.posix.paths.sys.platform", "linux"):
            os.environ.pop("XDG_RUNTIME_DIR", None)
            assert osexpand("$XDG_RUNTIME_DIR/xpra", uid=1000) == "/run/user/1000/xpra"

    def test_python_command_is_our_interpreter(self):
        from xpra.platform.paths import get_python_execfile_command
        with patch.dict(os.environ, {"PATH": "/nonexistent"}):
            assert get_python_execfile_command() == [sys.executable]

    def test_interpreter_flags_are_preserved(self):
        code = ("import sys; sys.path[:] = sys.argv[1:]; sys.argv[0] = '/nonexistent/xpra'; "
                "from xpra.platform.paths import get_python_exec_command; "
                "from xpra.platform.posix.paths import do_get_xpra_command; "
                "print(get_python_exec_command(), do_get_xpra_command()); "
                "sys.executable = ''; "
                "print(get_python_exec_command()[1:], do_get_xpra_command()[1:])")
        python = sys.executable
        no_flags = {k: v for k, v in os.environ.items() if k not in ("PYTHONNOUSERSITE", "PYTHONSAFEPATH")}
        for args, env, options in (
            ([], {}, []),
            (["-I"], {}, ["-I"]),
            (["-s"], {}, ["-s"]),
            (["-P"], {}, ["-P"]),
            (["-sP"], {}, ["-s", "-P"]),
            (["-E"], {}, ["-E"]),
            (["-B"], {}, []),
            # the environment is inherited, there is no need for the flags:
            ([], {"PYTHONNOUSERSITE": "1", "PYTHONSAFEPATH": "1"}, []),
            # unless it is ignored:
            (["-EsP"], {"PYTHONNOUSERSITE": "1", "PYTHONSAFEPATH": "1"}, ["-E", "-s", "-P"]),
        ):
            with self.subTest(args=args, env=env):
                out = check_output([python, *args, "-c", code, *sys.path], text=True, env=no_flags | env)
                assert out.splitlines() == [
                    f"{[python, *options, '-P', '-c']} {[python, *options, '/nonexistent/xpra']}",
                    f"{[*options, '-P', '-c']} {[*options, '/nonexistent/xpra']}",
                ], out

    def test_prefers_xdg_user_dir_command(self):
        with patch("xpra.platform.posix.paths._get_xdg_download_dir", return_value="/command"), \
             patch("xpra.platform.posix.paths._get_user_dirs_download_dir", return_value="/config"), \
             patch("xpra.platform.posix.paths.os.path.exists", return_value=True):
            assert paths.do_get_download_dir() == "/command"

    def test_uses_user_dirs_config_when_command_unavailable(self):
        with patch("xpra.platform.posix.paths._get_xdg_download_dir", return_value=""), \
             patch("xpra.platform.posix.paths._get_user_dirs_download_dir", return_value="/config"), \
             patch("xpra.platform.posix.paths.os.path.exists", return_value=True):
            assert paths.do_get_download_dir() == "/config"

    def test_uses_existing_home_downloads_fallback(self):
        with patch("xpra.platform.posix.paths._get_xdg_download_dir", return_value=""), \
             patch("xpra.platform.posix.paths._get_user_dirs_download_dir", return_value=""):
            with TemporaryDirectory() as tmpdir:
                home = os.path.join(tmpdir, "home")
                downloads = os.path.join(home, "Downloads")
                os.makedirs(downloads)
                with patch.dict(os.environ, {"HOME": home}, clear=False):
                    assert paths.do_get_download_dir() == "~/Downloads"

    def test_falls_back_to_tmp(self):
        with patch("xpra.platform.posix.paths._get_xdg_download_dir", return_value=""), \
             patch("xpra.platform.posix.paths._get_user_dirs_download_dir", return_value=""):
            with TemporaryDirectory() as tmpdir:
                home = os.path.join(tmpdir, "home")
                os.makedirs(home)
                with patch.dict(os.environ, {"HOME": home}, clear=False):
                    assert paths.do_get_download_dir() == "/tmp"

    def test_parses_user_dirs_download_entry(self):
        with TemporaryDirectory() as tmpdir:
            config_home = os.path.join(tmpdir, "config")
            os.makedirs(config_home)
            with open(os.path.join(config_home, "user-dirs.dirs"), "w", encoding="utf-8") as f:
                f.write('XDG_DOWNLOAD_DIR="$HOME/Telechargements"\n')
            home = os.path.join(tmpdir, "home")
            os.makedirs(home)
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": config_home, "HOME": home}, clear=False):
                assert paths._get_user_dirs_download_dir() == "$HOME/Telechargements"


def main():
    unittest.main()


if __name__ == '__main__':
    main()
