#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2024 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from xpra.common import noop


class TestVfbUtil(unittest.TestCase):

    # valid_xauth
    def test_valid_xauth_empty(self):
        from xpra.x11.vfb_util import valid_xauth
        assert valid_xauth("") == ""

    def test_valid_xauth_missing_file(self):
        from xpra.x11.vfb_util import valid_xauth
        assert valid_xauth("/tmp/xpra-test-this-does-not-exist-xauth") == ""

    def test_valid_xauth_existing(self):
        from xpra.x11.vfb_util import valid_xauth
        with tempfile.NamedTemporaryFile() as tf:
            result = valid_xauth(tf.name)
            # result is either the path (writable) or "" (not writable)
            assert result in (tf.name, "")

    @unittest.skipIf(os.getuid() == 0, "root can write to read-only files")
    def test_valid_xauth_read_only(self):
        from xpra.x11.vfb_util import valid_xauth
        with tempfile.NamedTemporaryFile() as tf:
            os.chmod(tf.name, 0o444)
            assert valid_xauth(tf.name) == ""
            assert valid_xauth(tf.name, writable=False) == tf.name

    # get_xauthority_path
    def test_get_xauthority_path_private_runtime_dir(self):
        from xpra.util.env import OSEnvContext
        from xpra.x11.vfb_util import get_xauthority_path
        with tempfile.TemporaryDirectory() as runtime_dir:
            with OSEnvContext(XPRA_RUNTIME_DIR=runtime_dir):
                with patch("xpra.x11.vfb_util.PRIVATE_XAUTH", True):
                    with patch("xpra.x11.vfb_util.XAUTH_PER_DISPLAY", True):
                        assert get_xauthority_path(":7") == os.path.join(runtime_dir, "Xauthority-7")

    # xauth_add
    COOKIE = "0123456789abcdef0123456789abcdef"

    def test_xauth_add_cookie_not_on_command_line(self):
        from xpra.x11.vfb_util import xauth_add
        with patch("xpra.x11.vfb_util.run", return_value=Mock(returncode=0)) as run:
            xauth_add("/nonexistent/Xauthority", ":7", self.COOKIE, os.getuid(), os.getgid())
        run.assert_called_once()
        args, kwargs = run.call_args
        assert not any(self.COOKIE in arg for arg in args[0]), f"cookie found in {args[0]}"
        assert self.COOKIE.encode() in kwargs["input"]

    def test_xauth_add_cookie_not_logged(self):
        from xpra.x11.vfb_util import xauth_add
        log = Mock()
        with patch("xpra.x11.vfb_util.get_vfb_logger", return_value=log):
            with patch("xpra.x11.vfb_util.run", return_value=Mock(returncode=1)):
                # this fails, so it logs the debug and the error lines:
                xauth_add("/nonexistent/Xauthority", ":7", self.COOKIE, os.getuid(), os.getgid())
        log_calls = log.mock_calls
        assert log.error.called
        for call in log_calls:
            for arg in call.args:
                assert self.COOKIE not in str(arg), f"cookie logged in {call}"

    @unittest.skipUnless(shutil.which("xauth"), "xauth not found")
    def test_xauth_add(self):
        from xpra.x11.vfb_util import xauth_add
        with tempfile.TemporaryDirectory() as tmpdir:
            filename = os.path.join(tmpdir, "Xauthority")
            xauth_add(filename, ":7", self.COOKIE, os.getuid(), os.getgid())
            out = subprocess.run(["xauth", "-f", filename, "list"], capture_output=True, text=True, check=True).stdout
            assert ":7" in out and self.COOKIE in out, f"entry not found in {out!r}"

    @unittest.skipUnless(shutil.which("xauth"), "xauth not found")
    def test_xauth_replace_placeholder(self):
        from xpra.x11.vfb_util import xauth_add, xauth_remove
        uid, gid = os.getuid(), os.getgid()
        placeholder = "xpra-pending-123/unix:0"

        def xauth_list(filename: str) -> list[str]:
            out = subprocess.run(["xauth", "-f", filename, "list"], capture_output=True, text=True, check=True).stdout
            return [line.split()[0] for line in out.splitlines()]

        with tempfile.TemporaryDirectory() as tmpdir:
            filename = os.path.join(tmpdir, "Xauthority")
            xauth_add(filename, placeholder, self.COOKIE, uid, gid)
            assert xauth_list(filename) == [placeholder]
            xauth_add(filename, ":7", self.COOKIE, uid, gid, remove=placeholder)
            entries = xauth_list(filename)
            assert len(entries) == 1 and entries[0].endswith(":7"), f"unexpected entries {entries}"
            # failed start:
            xauth_add(filename, placeholder, self.COOKIE, uid, gid)
            xauth_remove(filename, placeholder, uid, gid)
            assert xauth_list(filename) == entries

    # start_xvfb_standalone: `xpra xvfb`
    def start_xvfb_standalone_calls(self, xvfb_cmd: list[str]) -> Mock:
        # records the xauth and start_Xvfb calls, in order:
        from xpra.x11.vfb_util import start_xvfb_standalone
        calls = Mock()
        calls.start_Xvfb.return_value = (Mock(pid=1234), ":42")
        with tempfile.NamedTemporaryFile() as xauth_file, \
                patch.dict(os.environ, {"XAUTHORITY": xauth_file.name}), \
                patch("xpra.x11.vfb_util.start_Xvfb", calls.start_Xvfb), \
                patch("xpra.x11.vfb_util.xauth_add", calls.xauth_add), \
                patch("xpra.x11.vfb_util.xauth_remove", calls.xauth_remove), \
                patch("builtins.print"):
            assert start_xvfb_standalone(xvfb_cmd, "", display_name="S1234", daemon=True) == 0
            calls.xauth_file = xauth_file.name
        return calls

    def test_start_xvfb_standalone_adds_cookie_before_starting(self):
        calls = self.start_xvfb_standalone_calls(["Xvfb", "-auth", "$XAUTHORITY"])
        assert [name for name, _args, _kwargs in calls.mock_calls] == ["xauth_add", "start_Xvfb", "xauth_add"]
        first, second = calls.xauth_add.call_args_list
        filename, placeholder, cookie = first.args[:3]
        assert filename == calls.xauth_file
        assert len(cookie) == 32 and int(cookie, 16) >= 0
        # the real entry replaces the placeholder, with the same cookie:
        assert second.args[:3] == (filename, ":42", cookie)
        assert second.kwargs == {"remove": placeholder}

    def test_start_xvfb_standalone_stops_xvfb_on_signals(self):
        # the vfb leads its own process group, so it doesn't receive the signals sent to ours:
        import signal
        from xpra.x11.vfb_util import start_xvfb_standalone
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=signum):
                previous = signal.getsignal(signum)

                def wait():
                    # simulate receiving the signal while waiting for the vfb:
                    signal.getsignal(signum)(signum, None)
                xvfb = Mock(pid=1234, wait=wait)
                with patch("xpra.x11.vfb_util.start_Xvfb", return_value=(xvfb, ":42")), \
                        patch("xpra.x11.vfb_util.terminate_xvfb") as terminate_xvfb, \
                        patch("builtins.print"):
                    assert start_xvfb_standalone(["Xvfb"], "", display_name=":42") == 128 + signum
                terminate_xvfb.assert_called_once_with(1234)
                # the previous signal handler is restored:
                assert signal.getsignal(signum) == previous

    def test_terminate_xvfb(self):
        import signal
        from xpra.x11.vfb_util import terminate_xvfb
        pgrp = os.getpgrp()
        # (is own child, the vfb's process group) -> should the whole group be killed?
        for own_child, vfb_pgid, kill_group in (
            (True, 1234, True),
            (False, 1234, False),  # the pid may have been recycled
            (True, pgrp, False),  # the vfb shares our process group
        ):
            with self.subTest(own_child=own_child, vfb_pgid=vfb_pgid):
                with patch("xpra.x11.vfb_util.is_own_child", return_value=own_child), \
                        patch("xpra.x11.vfb_util.os.getpgid", return_value=vfb_pgid), \
                        patch("xpra.x11.vfb_util.os.killpg") as killpg, \
                        patch("xpra.x11.vfb_util.os.kill") as kill:
                    terminate_xvfb(1234)
                if kill_group:
                    killpg.assert_called_once_with(1234, signal.SIGTERM)
                    kill.assert_not_called()
                else:
                    kill.assert_called_once_with(1234, signal.SIGTERM)
                    killpg.assert_not_called()

    def test_start_xvfb_standalone_without_xauthority(self):
        # the X server does not read our auth file, so there is no point adding a cookie to it:
        calls = self.start_xvfb_standalone_calls(["Xvfb"])
        assert [name for name, _args, _kwargs in calls.mock_calls] == ["start_Xvfb"]

    # save_input_conf
    def test_save_input_conf_pointer(self):
        from xpra.x11.vfb_util import save_input_conf
        with tempfile.TemporaryDirectory() as d:
            path = save_input_conf(d, 0, "pointer", "test-uuid-1234", os.getuid(), os.getgid())
            assert os.path.isfile(path), f"expected file at {path}"
            with open(path) as fh:
                content = fh.read()
            assert "InputClass" in content
            assert "test-uuid-1234" in content
            assert "Pointer" in content
            assert "00-pointer.conf" in path

    def test_save_input_conf_touchpad(self):
        from xpra.x11.vfb_util import save_input_conf
        with tempfile.TemporaryDirectory() as d:
            path = save_input_conf(d, 1, "touchpad", "uuid-5678", os.getuid(), os.getgid())
            assert os.path.isfile(path)
            with open(path) as fh:
                content = fh.read()
            assert "Touchpad" in content
            assert "uuid-5678" in content

    # get_xvfb_env
    def test_get_xvfb_env_returns_dict(self):
        from xpra.x11.vfb_util import get_xvfb_env
        env = get_xvfb_env("/usr/bin/Xvfb")
        assert isinstance(env, dict)

    def test_get_xvfb_env_xephyr_uses_display(self):
        from xpra.x11.vfb_util import get_xvfb_env
        from xpra.util.env import OSEnvContext
        with OSEnvContext(DISPLAY=":42"):
            env = get_xvfb_env("/usr/bin/Xephyr")
            assert "DISPLAY" in env

    # patch_xvfb_command_fps
    def test_patch_fps_update_existing(self):
        from xpra.x11.vfb_util import patch_xvfb_command_fps
        cmd = ["/usr/bin/Xvfb", "-fakescreenfps", "10"]
        patch_xvfb_command_fps(cmd, 60)
        idx = cmd.index("-fakescreenfps")
        assert cmd[idx + 1] == "60", f"expected '60', got {cmd[idx+1]!r}"

    def test_patch_fps_no_fakescreenfps(self):
        from xpra.x11.vfb_util import patch_xvfb_command_fps
        cmd = ["/usr/bin/Xvfb"]
        # should not raise, may or may not add -fakescreenfps
        patch_xvfb_command_fps(cmd, 30)

    # patch_xvfb_command_geometry
    def test_patch_geometry_too_short_geom(self):
        from xpra.x11.vfb_util import patch_xvfb_command_geometry
        cmd = ["/usr/bin/Xvfb"]
        original = list(cmd)
        patch_xvfb_command_geometry(cmd, (1920,), 24)
        assert cmd == original, "should not modify cmd for incomplete geometry"

    def test_patch_geometry_non_xvfb(self):
        from xpra.x11.vfb_util import patch_xvfb_command_geometry
        cmd = ["/usr/bin/Xorg", "-screen", "800x600x24"]
        original = list(cmd)
        patch_xvfb_command_geometry(cmd, (1920, 1080), 24)
        assert cmd == original, "should not modify Xorg command"

    def test_patch_geometry_xvfb_replaces_screen(self):
        from xpra.x11.vfb_util import patch_xvfb_command_geometry
        cmd = ["/usr/bin/Xvfb", "-screen", "0", "1024x768x24"]
        patch_xvfb_command_geometry(cmd, (1920, 1080), 32)
        assert "-screen" in cmd
        assert "1920x1080x32" in cmd

    def test_patch_geometry_xvfb_default_depth(self):
        from xpra.x11.vfb_util import patch_xvfb_command_geometry
        # pixel_depth=0 → defaults to 32
        cmd = ["/usr/bin/Xvfb"]
        patch_xvfb_command_geometry(cmd, (800, 600), 0)
        assert "800x600x32" in cmd

    def test_patch_geometry_invalid_depth(self):
        from xpra.x11.vfb_util import patch_xvfb_command_geometry
        cmd = ["/usr/bin/Xvfb"]
        with self.assertRaises(ValueError):
            patch_xvfb_command_geometry(cmd, (1024, 768), 7)

    def test_patch_geometry_xephyr(self):
        from xpra.x11.vfb_util import patch_xvfb_command_geometry
        cmd = ["/usr/bin/Xephyr"]
        patch_xvfb_command_geometry(cmd, (1280, 720), 16)
        assert "-screen" in cmd
        assert "1280x720x16" in cmd

    # patch_uinput
    def test_patch_uinput_no_config_arg(self):
        from xpra.x11.vfb_util import patch_uinput
        cmd = ["/usr/bin/Xorg"]
        assert patch_uinput(cmd) is False

    def test_patch_uinput_config_present(self):
        from xpra.x11.vfb_util import patch_uinput
        cmd = ["/usr/bin/Xorg", "-config", "/etc/xpra/xorg.conf"]
        result = patch_uinput(cmd)
        assert result is True

    def test_patch_uinput_config_last_raises(self):
        from xpra.x11.vfb_util import patch_uinput
        from xpra.config import InitException
        cmd = ["/usr/bin/Xorg", "-config"]
        with self.assertRaises(InitException):
            patch_uinput(cmd)

    def test_check_xorg_config(self):
        from xpra.x11.vfb_util import check_xorg_config
        from xpra.config import InitException
        with tempfile.NamedTemporaryFile(suffix=".conf") as f:
            for cmd in (["Xvfb"], ["Xorg", "-config"], ["Xorg", "-config", "xorg.conf"], ["Xorg", "-config", f.name]):
                check_xorg_config(cmd)
        with self.assertRaises(InitException):
            check_xorg_config(["Xorg", "-config", f.name])

    def test_start_xvfb_checks_expanded_xorg_config(self):
        # the default command uses "${XORG_CONFIG_PREFIX}", which must be expanded before checking:
        from xpra.x11.vfb_util import start_Xvfb
        from xpra.config import InitException
        cmd = ["Xorg", "-config", "${XORG_CONFIG_PREFIX}/etc/xpra/xorg.conf"]
        with tempfile.TemporaryDirectory() as prefix:
            xorg_conf = os.path.join(prefix, "etc", "xpra", "xorg.conf")
            with patch.dict(os.environ, {"XORG_CONFIG_PREFIX": prefix}), \
                    patch("xpra.x11.vfb_util.get_xvfb_env", return_value={}), \
                    patch("xpra.x11.vfb_util.Popen", return_value=Mock(pid=1234)) as popen:
                with self.assertRaises(InitException):
                    start_Xvfb(cmd, (), 0, 0, ":42", "/tmp", os.getuid(), os.getgid(), "")
                popen.assert_not_called()
                os.makedirs(os.path.dirname(xorg_conf))
                with open(xorg_conf, "w", encoding="utf8"):
                    pass
                start_Xvfb(cmd, (), 0, 0, ":42", "/tmp", os.getuid(), os.getgid(), "")
                self.assertIn(xorg_conf, popen.call_args[0][0])

    def test_start_xvfb_prepares_uinput_before_launch(self):
        from xpra.x11.vfb_util import start_Xvfb
        events = []

        def configure(*_args):
            events.append("configure")

        def prepare():
            events.append("prepare")

        def launch(*_args, **_kwargs):
            events.append("launch")
            return Mock(pid=1234)

        with patch("xpra.x11.vfb_util.get_Xdummy_confdir", return_value="/tmp"), \
                patch("xpra.x11.vfb_util.create_xorg_device_configs", side_effect=configure), \
                patch("xpra.x11.vfb_util.get_xvfb_env", return_value={}), \
                patch("xpra.x11.vfb_util.Popen", side_effect=launch):
            start_Xvfb(["Xorg", "-config", "xorg.conf"], (), 0, 0, ":42", "/tmp",
                       os.getuid(), os.getgid(), "", "test-uuid", prepare)
        self.assertEqual(events, ["configure", "prepare", "launch"])

    def test_start_xvfb_uinput_seat(self):
        from xpra.x11.vfb_util import start_Xvfb

        def start(cmd, uinput_uuid="test-uuid", uinput_seat=""):
            with patch("xpra.x11.vfb_util.XVFB_EXTRA_ARGS", ""), \
                    patch("xpra.x11.vfb_util.get_Xdummy_confdir", return_value="/tmp"), \
                    patch("xpra.x11.vfb_util.create_xorg_device_configs"), \
                    patch("xpra.x11.vfb_util.check_xorg_config"), \
                    patch("xpra.x11.vfb_util.get_xvfb_env", return_value={}), \
                    patch("xpra.x11.vfb_util.Popen", return_value=Mock(pid=1234)) as popen:
                start_Xvfb(cmd, (), 0, 0, ":42", "/tmp",
                           os.getuid(), os.getgid(), "", uinput_uuid, noop, uinput_seat)
            return popen.call_args[0][0]

        xorg = ["Xorg", "-config", "xorg.conf"]
        cmd = start(xorg, uinput_seat="seat-xpra-test")
        self.assertEqual(cmd[cmd.index("-seat") + 1], "seat-xpra-test")
        # the devices are not on their own seat, so Xorg must use the default one:
        self.assertNotIn("-seat", start(xorg))
        # the vfb is not using the uinput devices:
        self.assertNotIn("-seat", start(xorg, uinput_uuid="", uinput_seat="seat-xpra-test"))
        self.assertNotIn("-seat", start(["Xvfb"], uinput_seat="seat-xpra-test"))

    def test_start_xvfb_skips_uinput_without_config(self):
        from xpra.x11.vfb_util import start_Xvfb
        prepare = Mock()
        with patch("xpra.x11.vfb_util.get_xvfb_env", return_value={}), \
                patch("xpra.x11.vfb_util.Popen", return_value=Mock(pid=1234)):
            start_Xvfb(["Xvfb"], (), 0, 0, ":42", "/tmp",
                       os.getuid(), os.getgid(), "", "test-uuid", prepare)
        prepare.assert_not_called()

    def test_start_xvfb_read_only_socket_dir(self):
        # `-displayfd` cannot work, so we choose the display number:
        from xpra.x11.vfb_util import start_Xvfb
        with patch("xpra.x11.vfb_util.x11_socket_dir_writable", return_value=False), \
                patch("xpra.x11.vfb_util.LINUX", True), \
                patch("xpra.x11.vfb_util.find_free_x11_display", return_value=":77"), \
                patch("xpra.x11.vfb_util.get_xvfb_env", return_value={}), \
                patch("xpra.x11.vfb_util.Popen", return_value=Mock(pid=1234)) as popen:
            _xvfb, display_name = start_Xvfb(["Xvfb"], (), 0, 0, "S123", "/tmp", os.getuid(), os.getgid(), "")
        self.assertEqual(display_name, ":77")
        cmd = popen.call_args[0][0]
        self.assertIn(":77", cmd)
        self.assertNotIn("-displayfd", cmd)

    def test_start_xvfb_read_only_socket_dir_no_abstract_sockets(self):
        from xpra.x11.vfb_util import start_Xvfb
        from xpra.config import InitException
        with patch("xpra.x11.vfb_util.x11_socket_dir_writable", return_value=False), \
                patch("xpra.x11.vfb_util.LINUX", False), \
                patch("xpra.x11.vfb_util.Popen") as popen:
            with self.assertRaises(InitException):
                start_Xvfb(["Xvfb"], (), 0, 0, "S123", "/tmp", os.getuid(), os.getgid(), "")
        popen.assert_not_called()

    def test_start_xvfb_read_only_socket_dir_explicit_display(self):
        # an explicit display number does not need the socket file:
        from xpra.x11.vfb_util import start_Xvfb
        with patch("xpra.x11.vfb_util.x11_socket_dir_writable", return_value=False), \
                patch("xpra.x11.vfb_util.LINUX", False), \
                patch("xpra.x11.vfb_util.get_xvfb_env", return_value={}), \
                patch("xpra.x11.vfb_util.Popen", return_value=Mock(pid=1234)):
            _xvfb, display_name = start_Xvfb(["Xvfb"], (), 0, 0, ":42", "/tmp", os.getuid(), os.getgid(), "")
        self.assertEqual(display_name, ":42")

    def test_start_xvfb_explicit_display_leads_own_session(self):
        # `kill_xvfb` only kills the whole process group if the vfb leads it,
        # which must also be true when a root server starts the vfb as another user:
        from xpra.x11.vfb_util import start_Xvfb
        for root, uid in ((False, os.getuid()), (True, 1100)):
            with self.subTest(root=root):
                with patch("xpra.x11.vfb_util.get_xvfb_env", return_value={}), \
                        patch("xpra.x11.vfb_util.getuid", return_value=0 if root else os.getuid()), \
                        patch("pwd.getpwuid", return_value=Mock(pw_name="someuser")), \
                        patch("os.getgrouplist", return_value=[1000, 27]), \
                        patch("xpra.x11.vfb_util.Popen", return_value=Mock(pid=1234)) as popen:
                    start_Xvfb(["Xvfb"], (), 0, 0, ":42", "/tmp", uid, 1000, "")
                kwargs = popen.call_args.kwargs
                assert "preexec_fn" not in kwargs
                self.assertTrue(kwargs.get("start_new_session"))
                self.assertEqual({k: kwargs.get(k) for k in ("user", "group", "extra_groups")},
                                 {"user": 1100, "group": 1000, "extra_groups": [1000, 27]} if root else
                                 {"user": None, "group": None, "extra_groups": None})

    def test_start_xvfb_displayfd_process_group(self):
        from xpra.x11.vfb_util import start_Xvfb
        with patch("xpra.x11.vfb_util.get_xvfb_env", return_value={}), \
                patch("xpra.x11.vfb_util.x11_socket_dir_writable", return_value=True), \
                patch("xpra.x11.vfb_util.getuid", return_value=0), \
                patch("pwd.getpwuid", return_value=Mock(pw_name="someuser")), \
                patch("os.getgrouplist", return_value=[1000]), \
                patch("xpra.x11.vfb_util.read_displayfd", return_value=b"42\n"), \
                patch("xpra.x11.vfb_util.Popen", return_value=Mock(pid=1234, poll=Mock(return_value=None))) as popen:
            _xvfb, display_name = start_Xvfb(["Xvfb"], (), 0, 0, "S123", "/tmp", 1100, 1000, "")
        self.assertEqual(display_name, ":42")
        kwargs = popen.call_args.kwargs
        assert "preexec_fn" not in kwargs
        self.assertEqual(kwargs.get("process_group"), 0)
        self.assertEqual((kwargs.get("user"), kwargs.get("group"), kwargs.get("extra_groups")), (1100, 1000, [1000]))

    def test_run_xauth_switches_user(self):
        from xpra.x11.vfb_util import run_xauth
        for root in (False, True):
            with self.subTest(root=root):
                with patch("xpra.x11.vfb_util.getuid", return_value=0 if root else os.getuid()), \
                        patch("pwd.getpwuid", return_value=Mock(pw_name="someuser")), \
                        patch("os.getgrouplist", return_value=[1000, 27]), \
                        patch("xpra.x11.vfb_util.run", return_value=Mock(returncode=0)) as run:
                    run_xauth("/tmp/xauthority", ["list"], 1100, 1000)
                kwargs = run.call_args.kwargs
                assert "preexec_fn" not in kwargs
                self.assertTrue(kwargs.get("start_new_session"))
                self.assertEqual(kwargs.get("user"), 1100 if root else None)

    def test_get_user_popen_args(self):
        from xpra.x11.vfb_util import get_user_popen_args
        with patch("xpra.x11.vfb_util.getuid", return_value=1000):
            self.assertEqual(get_user_popen_args(1100, 1100), {})
        with patch("xpra.x11.vfb_util.getuid", return_value=0):
            self.assertEqual(get_user_popen_args(0, 0), {})
            with patch("pwd.getpwuid", side_effect=KeyError(1100)):
                with self.assertRaises(ValueError):
                    get_user_popen_args(1100, 1100)

    # patch_pixel_depth
    def test_patch_depth_update_existing(self):
        from xpra.x11.vfb_util import patch_pixel_depth
        cmd = ["/usr/bin/Xvfb", "-depth", "16"]
        patch_pixel_depth(cmd, 32)
        idx = cmd.index("-depth")
        assert cmd[idx + 1] == "32"

    def test_patch_depth_add_for_xorg(self):
        from xpra.x11.vfb_util import patch_pixel_depth
        cmd = ["/usr/bin/Xorg"]
        patch_pixel_depth(cmd, 24)
        assert "-depth" in cmd
        assert "24" in cmd

    def test_patch_depth_no_add_for_xvfb(self):
        from xpra.x11.vfb_util import patch_pixel_depth
        cmd = ["/usr/bin/Xvfb"]
        original = list(cmd)
        patch_pixel_depth(cmd, 24)
        assert cmd == original, "Xvfb should not auto-add -depth"

    def test_patch_depth_last_raises(self):
        from xpra.x11.vfb_util import patch_pixel_depth
        from xpra.config import InitException
        cmd = ["/usr/bin/Xvfb", "-depth"]
        with self.assertRaises(InitException):
            patch_pixel_depth(cmd, 24)

    # get_logfile_arg
    def test_get_logfile_arg_found(self):
        from xpra.x11.vfb_util import get_logfile_arg
        cmd = ["/usr/bin/Xorg", "-logfile", "/var/log/xorg.log"]
        assert get_logfile_arg(cmd) == "/var/log/xorg.log"

    def test_get_logfile_arg_absent(self):
        from xpra.x11.vfb_util import get_logfile_arg
        assert get_logfile_arg(["/usr/bin/Xorg"]) == ""

    def test_get_logfile_arg_last_raises(self):
        from xpra.x11.vfb_util import get_logfile_arg
        from xpra.config import InitException
        with self.assertRaises(InitException):
            get_logfile_arg(["/usr/bin/Xorg", "-logfile"])

    # check_xvfb_process
    def test_check_xvfb_process_none(self):
        from xpra.x11.vfb_util import check_xvfb_process
        assert check_xvfb_process(None) is True

    def test_check_xvfb_process_none_with_args(self):
        from xpra.x11.vfb_util import check_xvfb_process
        assert check_xvfb_process(None, cmd="Xvfb", timeout=0) is True


def main():
    unittest.main()


if __name__ == '__main__':
    main()
