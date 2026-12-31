#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# This file is part of Xpra.
# Copyright (C) 2023 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
import tempfile
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, call, patch

from xpra.config import InitException
from xpra.config.defaults import make_defaults_struct
from xpra.scripts.session import save_session_file
from xpra.scripts.server import (
    VFBStartResult,
    add_desktop_greeter,
    do_run_server,
    has_child_arg,
    init_virtual_devices,
    is_splash_enabled,
    make_server_app,
    publish_displayfd,
    request_upgrade_display,
    resolve_server_display_name,
    sanitize_dbus_env,
    set_vfb_startup_state,
)
from xpra.server.subsystem.process import create_runtime_dir, setup_pam_session, setup_runtime_dir


class TestMain(unittest.TestCase):

    def test_upgrade_uses_current_landlock_option(self):
        from xpra.server.subsystem.sessionfiles import apply_config
        for previous in ("no", "default", "strict"):
            for current in ("no", "default", "strict"):
                for args in ([], [f"--landlock={current}"], ["--landlock", current]):
                    with self.subTest(previous=previous, current=current, args=args):
                        opts = make_defaults_struct()
                        opts.mode = "upgrade-seamless"
                        opts.landlock = current
                        apply_config(opts, {"landlock": previous, "session-name": "saved-session"}, args)
                        self.assertEqual(opts.landlock, current)
                        self.assertEqual(opts.session_name, "saved-session")

    def test_create_runtime_dir_concurrently(self):
        uid, gid = os.getuid(), os.getgid()
        with tempfile.TemporaryDirectory() as parent, \
                patch("xpra.server.subsystem.process.POSIX", True), \
                patch("xpra.server.subsystem.process.getuid", return_value=0):
            runtime_dir = os.path.join(parent, str(uid))
            with ThreadPoolExecutor(max_workers=8) as executor:
                result = list(executor.map(lambda _: create_runtime_dir(runtime_dir, uid, gid), range(8)))
            assert result == [runtime_dir] * 8
            assert os.path.isdir(os.path.join(runtime_dir, "xpra"))

    def test_create_runtime_dir_existing_modes(self):
        uid, gid = os.getuid(), os.getgid()
        for xrd_mode, xpra_mode, ok in (
            (0o700, 0o700, True),
            (0o700, 0o755, True),
            (0o700, 0o750, True),
            (0o700, 0o775, False),
            (0o700, 0o757, False),
            (0o750, 0o700, False),
            (0o755, 0o755, False),
        ):
            with self.subTest(xrd_mode=oct(xrd_mode), xpra_mode=oct(xpra_mode)), \
                    tempfile.TemporaryDirectory() as parent, \
                    patch("xpra.server.subsystem.process.POSIX", True), \
                    patch("xpra.server.subsystem.process.getuid", return_value=0):
                runtime_dir = os.path.join(parent, str(uid))
                xpra_dir = os.path.join(runtime_dir, "xpra")
                os.mkdir(runtime_dir)
                os.mkdir(xpra_dir)
                os.chmod(xpra_dir, xpra_mode)
                os.chmod(runtime_dir, xrd_mode)
                if ok:
                    assert create_runtime_dir(runtime_dir, uid, gid) == runtime_dir
                else:
                    with self.assertRaises(PermissionError):
                        create_runtime_dir(runtime_dir, uid, gid)
                # permissions are never modified:
                assert os.stat(runtime_dir).st_mode & 0o777 == xrd_mode
                assert os.stat(xpra_dir).st_mode & 0o777 == xpra_mode

    def test_root_does_not_create_a_runtime_dir(self):
        with patch.dict(os.environ, {}, clear=False), \
                patch("xpra.server.subsystem.process.getuid", return_value=0), \
                patch("xpra.server.subsystem.process.os.mkdir") as mkdir:
            os.environ.pop("XDG_RUNTIME_DIR", None)
            xrd = create_runtime_dir("", 0, 0)
        assert xrd == ""
        mkdir.assert_not_called()

    def test_server_hardening_order_and_failure(self):
        for error in (None, OSError("not permitted")):
            events = []
            opts = make_defaults_struct()
            opts.backend = "x11"
            opts.daemon = opts.printing = False
            opts.dbus = "no"
            process = Mock(uid=int(opts.uid), gid=int(opts.gid), pam=None, protected_env={})
            process.setup.side_effect = lambda: events.append("drop privileges")
            subsystems = {"process": process, "session-files": Mock(), "daemon": Mock()}
            app = Mock()
            app.get_subsystem.side_effect = subsystems.get
            xvfb = app.add_subsystem.return_value
            xvfb.use_display = False
            xvfb.prepare_vfb.side_effect = lambda *_args: events.append("prepare vfb")

            def setup_vfb(*_args):
                events.append("start vfb")
                return VFBStartResult(None, 0, {}, ":100", (), 0)

            xvfb.setup_vfb.side_effect = setup_vfb

            def harden():
                events.append("harden")
                if error:
                    raise error

            def init_subsystems():
                events.append("init subsystems")
                raise RuntimeError("stop startup")

            app.init_subsystems.side_effect = init_subsystems
            exception = InitException if error else RuntimeError
            message = "failed to harden the server process: not permitted" if error else "stop startup"
            with self.subTest(error=error), patch.dict(os.environ), \
                 patch("xpra.scripts.server.nox", return_value=""), \
                 patch("xpra.scripts.server.sanitize_dbus_env"), \
                 patch("xpra.scripts.server.resolve_server_display_name", return_value=(":100", {})), \
                 patch("xpra.server.features.set_server_features"), \
                 patch("xpra.scripts.server.make_server_app", return_value=app), \
                 patch("xpra.platform.security.harden_process", side_effect=harden) as harden_process, \
                 self.assertRaisesRegex(exception, message):
                do_run_server("xpra", ["xpra", "proxy"], opts, [], "proxy", make_defaults_struct())
            harden_process.assert_called_once_with()
            # the root parts of the vfb setup come first,
            # the vfb is started once the uid has changed and the session environment has been sourced:
            expected = ["prepare vfb", "drop privileges", "start vfb", "harden"]
            if not error:
                expected.append("init subsystems")
            self.assertEqual(events, expected)

    def test_root_upgrade_with_uid_refused(self):
        from xpra.config import InitExit
        from xpra.exit_codes import ExitCode
        for uid, gid in ((1000, 1000), (1000, 0), (0, 1000)):
            with self.subTest(uid=uid, gid=gid), \
                    patch("xpra.scripts.server.POSIX", True), \
                    patch("xpra.scripts.server.getuid", return_value=0), \
                    patch("xpra.scripts.server.make_server_app") as make_server_app:
                opts = make_defaults_struct()
                opts.uid, opts.gid = uid, gid
                with self.assertRaises(InitExit) as cm:
                    do_run_server("xpra", ["xpra", "upgrade", ":100"], opts, [":100"], "upgrade", make_defaults_struct())
                self.assertEqual(cm.exception.status, ExitCode.UNSUPPORTED)
                make_server_app.assert_not_called()

    def test_splash_enabled(self):
        assert is_splash_enabled("foo", False, False, ":10") is False, "splash should not be enabled for splash=False"
        assert is_splash_enabled("foo", False, True, ":10") is True, "splash should be enabled for splash=True"

    def test_setup_session_dir(self):
        from xpra.server.subsystem.sessionfiles import SessionFilesServer
        session_files = SessionFilesServer(SimpleNamespace(subsystems={}))
        session_files.init(SimpleNamespace(uid=os.getuid(), gid=os.getgid()))
        with tempfile.TemporaryDirectory() as sessions_dir, patch.dict(os.environ, {}, clear=False):
            session_dir = session_files.setup_session_dir("seamless", sessions_dir, ":42")
            assert session_dir == os.path.join(sessions_dir, "42")
            assert os.environ["XPRA_SESSION_DIR"] == session_dir

    def test_get_server_log_dir(self):
        from xpra.server.subsystem.daemon import DaemonServer
        with patch.dict(os.environ, {"XPRA_SESSION_DIR": "/session"}, clear=False):
            os.environ.pop("XPRA_LOG_DIR", None)
            assert DaemonServer.get_server_log_dir(False, False, "auto") == "auto"
            assert "XPRA_LOG_DIR" not in os.environ
            assert DaemonServer.get_server_log_dir(True, False, "auto") == "/session"
            assert os.environ["XPRA_LOG_DIR"] == "/session"

    def test_daemon_init_does_not_write_pidfile(self):
        from xpra.server.subsystem.daemon import DaemonServer
        opts = SimpleNamespace(
            pidfile="/tmp/xpra-test.pid",
            daemon=True,
            log_dir="auto",
            log_file="",
            uid=os.getuid(),
            gid=os.getgid(),
        )
        daemon = DaemonServer()
        with patch("xpra.server.subsystem.daemon.write_pidfile", return_value=123) as write_pidfile:
            daemon.init(opts)
            daemon.init(opts)
            write_pidfile.assert_not_called()
            daemon.write_pid()
        write_pidfile.assert_called_once_with("/tmp/xpra-test.pid")
        assert daemon.daemon is True
        assert daemon.pidinode == 123

    def test_daemon_session_dir_changed_logs_final_dir(self):
        from xpra.server.subsystem.daemon import DaemonServer
        daemon = DaemonServer()
        daemon.daemon = True
        daemon.session_dir = "/run/user/1000/xpra/S123"
        daemon.stderr = StringIO()
        daemon.session_dir_changed("/run/user/1000/xpra/42")
        assert daemon.log_dir == "/run/user/1000/xpra/42"
        assert daemon.stderr.getvalue() == "Actual session directory is now: '/run/user/1000/xpra/42'\n"

    def test_non_daemon_session_dir_changed_is_quiet(self):
        from xpra.server.subsystem.daemon import DaemonServer
        daemon = DaemonServer()
        daemon.session_dir = "/run/user/1000/xpra/S123"
        daemon.stderr = StringIO()
        daemon.session_dir_changed("/run/user/1000/xpra/42")
        assert daemon.stderr.getvalue() == ""

    def test_daemon_display_name_changed_reports_display(self):
        from xpra.server.subsystem.daemon import DaemonServer

        class NonClosingStringIO(StringIO):
            def close(self):
                pass

        daemon = DaemonServer()
        daemon.daemon = True
        daemon.display_name = "S123"
        daemon.log_filename = "/run/user/1000/xpra/42/log"
        daemon.stdout = NonClosingStringIO()
        daemon.stderr = NonClosingStringIO()
        with patch("xpra.server.subsystem.daemon.get_username_for_uid", return_value="user"), \
                patch("xpra.util.daemon.select_log_file", return_value=daemon.log_filename):
            daemon.display_name_changed(":42")
        assert daemon.stderr.getvalue() == "Actual display used: :42\n"

    def test_setup_pam_session_disabled(self):
        with patch("xpra.server.subsystem.process.POSIX", True), \
                patch("xpra.server.subsystem.process.envbool", return_value=False):
            pam, protected_env = setup_pam_session(":42", "abc", 1000)
        assert pam is None
        assert protected_env == {}

    def test_setup_pam_session(self):
        class FakePam:
            def __init__(self):
                self.env = {}
                self.items = {}

            def start(self):
                return True

            def set_env(self, env):
                self.env = env

            def set_items(self, items):
                self.items = items

            def open(self):
                return True

            def get_envlist(self):
                return {"PAM_ENV": "1"}

        fake_pam = FakePam()
        pam_usernames = []
        pam_module = ModuleType("xpra.platform.pam")
        pam_module.pam_session = lambda username: pam_usernames.append(username) or fake_pam
        with patch.dict(sys.modules, {"xpra.platform.pam": pam_module}), \
                patch.dict(os.environ, {}, clear=False), \
                patch("xpra.server.subsystem.process.POSIX", True), \
                patch("xpra.server.subsystem.process.envbool", return_value=True), \
                patch("xpra.server.subsystem.process.get_username_for_uid", return_value="alice"):
            os.environ.pop("PAM_ENV", None)
            pam, protected_env = setup_pam_session(":42", "abc", 1000)
            assert os.environ["PAM_ENV"] == "1"
        assert pam is fake_pam
        assert protected_env == {"PAM_ENV": "1"}
        assert pam_usernames == ["alice"]
        assert fake_pam.env == {
            "XDG_SESSION_TYPE": "x11",
            "XDG_SESSION_DESKTOP": "xpra",
        }
        assert fake_pam.items == {"XDISPLAY": ":42", "XAUTHDATA": "abc"}

    def test_setup_runtime_dir_from_env_options(self):
        with patch("xpra.server.subsystem.process.getuid", return_value=0), \
                patch("xpra.server.subsystem.process.create_runtime_dir",
                      return_value="/tmp/xpra-runtime") as create_runtime_dir:
            xrd, protected_env = setup_runtime_dir(("XDG_RUNTIME_DIR=/tmp/xpra-runtime",), 1000, 1000,
                                                   {"PAM_ENV": "1"})
        create_runtime_dir.assert_called_once_with("/tmp/xpra-runtime", 1000, 1000)
        assert xrd == "/tmp/xpra-runtime"
        assert protected_env == {
            "PAM_ENV": "1",
            "XDG_RUNTIME_DIR": "/tmp/xpra-runtime",
        }

    def test_setup_runtime_dir_filters_unsafe_root_path(self):
        with patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/tmp/fallback-runtime"}, clear=False), \
                patch("xpra.server.subsystem.process.getuid", return_value=0), \
                patch("xpra.server.subsystem.process.create_runtime_dir",
                      return_value="/tmp/fallback-runtime") as create_runtime_dir:
            xrd, protected_env = setup_runtime_dir(("XDG_RUNTIME_DIR=/run/unsafe",), 1000, 1000, {})
        create_runtime_dir.assert_called_once_with("/tmp/fallback-runtime", 1000, 1000)
        assert xrd == "/tmp/fallback-runtime"
        assert protected_env == {"XDG_RUNTIME_DIR": "/tmp/fallback-runtime"}

    def make_greeter_opts(self):
        return SimpleNamespace(
            start=[],
            start_late=[],
            start_child=[],
            start_child_late=[],
            start_after_connect=[],
            start_child_after_connect=[],
            start_on_connect=[],
            start_child_on_connect=[],
            start_on_disconnect=[],
            start_child_on_disconnect=[],
            start_on_last_client_exit=[],
            start_child_on_last_client_exit=[],
        )

    def test_add_desktop_greeter(self):
        opts = self.make_greeter_opts()
        with patch("xpra.scripts.server.POSIX", True), \
                patch("xpra.scripts.server.DESKTOP_GREETER", True):
            add_desktop_greeter(opts, "desktop", False)
        assert opts.start == ["xpra desktop-greeter"]

    def test_add_desktop_greeter_preserves_existing_commands(self):
        opts = self.make_greeter_opts()
        opts.start_child.append("xterm")
        with patch("xpra.scripts.server.POSIX", True), \
                patch("xpra.scripts.server.DESKTOP_GREETER", True):
            add_desktop_greeter(opts, "desktop", False)
        assert opts.start == []
        assert opts.start_child == ["xterm"]

    def test_has_child_arg(self):
        opts = self.make_greeter_opts()
        assert has_child_arg(opts) is False
        opts.start_child_on_last_client_exit.append("xterm")
        assert has_child_arg(opts) is True

    def test_sanitize_dbus_env(self):
        with patch.dict(os.environ, {"DBUS_SESSION_BUS_ADDRESS": "keep-me", "OTHER": "1"}, clear=True):
            sanitize_dbus_env("keep")
            assert os.environ == {"DBUS_SESSION_BUS_ADDRESS": "keep-me", "OTHER": "1"}
            sanitize_dbus_env("yes")
            assert os.environ == {"OTHER": "1"}

    def test_sanitize_dbus_env_for_server_modes(self):
        env = {"DBUS_SESSION_BUS_ADDRESS": "desktop-bus", "DBUS_SESSION_BUS_PID": "123", "OTHER": "1"}
        for mode in ("seamless", "desktop", "monitor", "upgrade", "upgrade-seamless", "upgrade-desktop", "upgrade-monitor"):
            with self.subTest(mode=mode), patch.dict(os.environ, env, clear=True):
                sanitize_dbus_env("yes", mode)
                self.assertEqual(dict(os.environ), {"OTHER": "1"})
        for mode in ("shadow", "shadow-screen", "shadow-device", "expand", "proxy", "encoder", "runner"):
            with self.subTest(mode=mode), patch.dict(os.environ, env, clear=True):
                sanitize_dbus_env("yes", mode)
                self.assertEqual(dict(os.environ), env)

    def test_resolve_server_display_name_with_options(self):
        opts = SimpleNamespace(sessions_dir="/sessions", socket_dir="/socket", socket_dirs=())
        with patch("xpra.scripts.server.display_name_check") as display_name_check:
            display_name, display_options = resolve_server_display_name(opts, [":42,DP-1"], "", False, False,
                                                                        False, False, False, False, False)
        assert display_name == ":42"
        assert display_options == "DP-1"
        display_name_check.assert_called_once_with(":42")

    def test_resolve_server_display_name_proxy(self):
        opts = SimpleNamespace(sessions_dir="/sessions", socket_dir="/socket", socket_dirs=())
        dotxpra = SimpleNamespace(sockets=lambda: [("LIVE", ":1000")])
        with patch("xpra.scripts.server.DotXpra", return_value=dotxpra):
            display_name, display_options = resolve_server_display_name(opts, [], "", False, False, False, False,
                                                                        True, False, None)
        assert display_name == ":1001"
        assert display_options == ""

    def test_choose_vfb_display(self):
        from xpra.scripts import server
        with patch.object(server, "LINUX", True), \
                patch("xpra.x11.vfb_util.x11_socket_dir_writable", return_value=False) as writable, \
                patch("xpra.scripts.display.find_free_x11_display", return_value=":100"):
            # chosen before the session directory is named after it:
            self.assertEqual(server.choose_vfb_display("S123", 1000, 1000), ":100")
            writable.assert_called_once_with(1000, 1000)
            # a display we were given is used as it is:
            self.assertEqual(server.choose_vfb_display(":42", 1000, 1000), ":42")
        with patch.object(server, "LINUX", True), \
                patch("xpra.x11.vfb_util.x11_socket_dir_writable", return_value=True), \
                patch("xpra.scripts.display.find_free_x11_display") as find_free:
            # the X11 server chooses it with `-displayfd`:
            self.assertEqual(server.choose_vfb_display("S123", 1000, 1000), "S123")
            find_free.assert_not_called()
        with patch.object(server, "LINUX", False):
            self.assertEqual(server.choose_vfb_display("S123", 1000, 1000), "S123")

    def test_request_upgrade_display(self):
        with patch("xpra.scripts.server.request_exit", return_value=True) as request_exit, \
                patch("time.sleep") as sleep:
            assert request_upgrade_display(":42", {"socket-path": "/tmp/xpra/42"}) is True
        request_exit.assert_called_once_with("socket:///tmp/xpra/42")
        sleep.assert_called_once_with(1)

    def test_request_upgrade_display_no_session(self):
        with patch("xpra.scripts.server.request_exit") as request_exit:
            assert request_upgrade_display(":42", {}) is False
        request_exit.assert_not_called()

    def test_request_upgrade_display_not_exiting(self):
        with patch("xpra.scripts.server.request_exit", return_value=False) as request_exit, \
                patch("xpra.scripts.server.warn") as warn:
            assert request_upgrade_display(":42", {"socket-path": ""}) is False
        request_exit.assert_called_once_with(":42")
        warn.assert_called_once_with("server for :42 is not exiting")

    def test_setup_xauthority_reuses_session_file(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        session_files = SimpleNamespace(write_session_file=lambda *_args: self.fail("existing xauthority must not be rewritten"))
        xvfb = XvfbManager(SimpleNamespace(subsystems={"session-files": session_files}))
        xvfb.uid = os.getuid()
        xvfb.gid = os.getgid()
        xvfb.username = "test"
        with tempfile.TemporaryDirectory() as session_dir, tempfile.NamedTemporaryFile() as xauth_file:
            with patch.dict(os.environ, {"XPRA_SESSION_DIR": session_dir}, clear=False):
                os.environ.pop("XAUTHORITY", None)
                save_session_file("xauthority", xauth_file.name)
                xauthority = xvfb.setup_xauthority(":42", False)
                assert xauthority == xauth_file.name
                assert os.environ["XAUTHORITY"] == xauth_file.name

    @unittest.skipIf(os.getuid() == 0, "root can write to read-only files")
    def test_setup_xauthority_read_only(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        written = []
        session_files = SimpleNamespace(write_session_file=lambda *args: written.append(args))
        xvfb = XvfbManager(SimpleNamespace(subsystems={"session-files": session_files}))
        xvfb.uid = os.getuid()
        xvfb.gid = os.getgid()
        xvfb.username = "test"
        with tempfile.TemporaryDirectory() as session_dir, tempfile.NamedTemporaryFile() as xauth_file:
            os.chmod(xauth_file.name, 0o444)
            with patch.dict(os.environ, {"XPRA_SESSION_DIR": session_dir, "XAUTHORITY": xauth_file.name}, clear=False):
                # ie: `--use-display=yes`, the file is only read:
                xauthority = xvfb.setup_xauthority(":42", False, writable=False)
                assert xauthority == xauth_file.name
                assert os.environ["XAUTHORITY"] == xauth_file.name
                assert os.stat(xauth_file.name).st_mode & 0o777 == 0o444
                assert written == [("xauthority", xauth_file.name)]

    @unittest.skipIf(os.getuid() == 0, "root can write to read-only files")
    def test_setup_xauthority_read_only_ignored_when_writing(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        session_files = SimpleNamespace(write_session_file=lambda *_args: None)
        xvfb = XvfbManager(SimpleNamespace(subsystems={"session-files": session_files}))
        xvfb.uid = os.getuid()
        xvfb.gid = os.getgid()
        xvfb.username = "test"
        with tempfile.TemporaryDirectory() as session_dir, tempfile.NamedTemporaryFile() as xauth_file:
            os.chmod(xauth_file.name, 0o444)
            default_path = os.path.join(session_dir, "Xauthority")
            with patch.dict(os.environ, {"XPRA_SESSION_DIR": session_dir, "XAUTHORITY": xauth_file.name}, clear=False), \
                    patch("xpra.x11.vfb_util.get_xauthority_path", return_value=default_path):
                xauthority = xvfb.setup_xauthority(":42", False, writable=True)
                assert xauthority == default_path
                assert os.path.exists(default_path)

    def test_setup_xauthority_creates_directory(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        session_files = SimpleNamespace(write_session_file=lambda *_args: None)
        xvfb = XvfbManager(SimpleNamespace(subsystems={"session-files": session_files}))
        xvfb.uid = os.getuid()
        xvfb.gid = os.getgid()
        xvfb.username = "test"
        with tempfile.TemporaryDirectory() as session_dir, tempfile.TemporaryDirectory() as runtime_dir:
            xpra_dir = os.path.join(runtime_dir, "xpra")
            default_path = os.path.join(xpra_dir, "Xauthority-42")
            with patch.dict(os.environ, {"XPRA_SESSION_DIR": session_dir}, clear=False), \
                    patch("xpra.x11.vfb_util.get_xauthority_path", return_value=default_path):
                os.environ.pop("XAUTHORITY", None)
                assert xvfb.setup_xauthority(":42", False) == default_path
                assert os.path.exists(default_path)
                assert os.stat(xpra_dir).st_mode & 0o777 == 0o700

    def test_start_server_vfb_noop_for_proxy(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        xvfb = XvfbManager(SimpleNamespace(subsystems={}))
        xvfb.displayfd = "7"
        result = xvfb.start_server_vfb(":100", ":100", None, {}, None, False, True,
                                       False, False, "", lambda *_args: None)
        assert result.xvfb is None
        assert result.xvfb_pid == 0
        assert result.devices == {}
        assert result.display_name == ":100"
        assert result.xvfb_cmd == ()
        assert result.displayfd == 7

    def test_start_server_vfb_invalid_displayfd(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        xvfb = XvfbManager(SimpleNamespace(subsystems={}))
        xvfb.displayfd = "not-an-int"
        stderr = StringIO()
        with patch("sys.stderr", stderr), \
                patch("xpra.server.subsystem.xvfb.POSIX", True):
            result = xvfb.start_server_vfb(":100", ":100", None, {}, None, False, True,
                                           False, False, "", lambda *_args: None)
        assert result.displayfd == 0
        assert "Error: invalid displayfd 'not-an-int':" in stderr.getvalue()

    @staticmethod
    def make_uinput_xvfb(xvfb_cmd=("Xorg", "-config", "xorg.conf"), start_vfb=True):
        from xpra.server.subsystem.xvfb import XvfbManager
        session_files = SimpleNamespace(write_session_file=Mock())
        xvfb = XvfbManager(SimpleNamespace(subsystems={"session-files": session_files}))
        xvfb.start_vfb = start_vfb
        xvfb.xauth_data = "test-xauth"
        xvfb.xvfb_cmd = list(xvfb_cmd)
        xvfb.input_devices = "uinput"
        return xvfb, session_files

    @unittest.skipUnless(importlib.util.find_spec("xpra.uinput"), "uinput is not available")
    def test_prepare_input_devices(self):
        # the devices are created before the uid changes, as this usually requires root:
        xvfb, session_files = self.make_uinput_xvfb()
        # the largest uid the devices can store:
        xvfb.uid = 0xffff
        devices = {"pointer": {"uinput": Mock(), "device": "/dev/input/event42"}}
        with patch("xpra.server.subsystem.xvfb.POSIX", True), \
                patch("xpra.uinput.setup.has_uinput", return_value=True), \
                patch("xpra.uinput.setup.create_input_devices", return_value=devices) as create_devices, \
                patch("xpra.uinput.setup.wait_for_input_devices") as wait_for_devices, \
                patch("xpra.uinput.setup.get_input_devices_seat",
                      side_effect=lambda _devices, uuid: f"seat-xpra-{uuid}") as get_seat:
            xvfb.prepare_input_devices(False, False, False, False)
        assert xvfb.uinput_uuid
        assert xvfb.devices == devices
        create_devices.assert_called_once_with(xvfb.uinput_uuid, 0xffff)
        wait_for_devices.assert_called_once_with(devices)
        # udev has classified the devices, so it has also assigned their seat:
        get_seat.assert_called_once_with(devices, xvfb.uinput_uuid)
        assert xvfb.uinput_seat == f"seat-xpra-{xvfb.uinput_uuid}"
        session_files.write_session_file.assert_called_once_with("uinput-uuid", xvfb.uinput_uuid)

    @unittest.skipUnless(importlib.util.find_spec("xpra.uinput"), "uinput is not available")
    def test_prepare_input_devices_without_seat(self):
        # without our udev rule, the devices are on the default seat, shared with other sessions:
        xvfb, _ = self.make_uinput_xvfb()
        devices = {"pointer": {"uinput": Mock(), "device": "/dev/input/event42"}}
        with patch("xpra.server.subsystem.xvfb.POSIX", True), \
                patch("xpra.uinput.setup.has_uinput", return_value=True), \
                patch("xpra.uinput.setup.create_input_devices", return_value=devices), \
                patch("xpra.uinput.setup.wait_for_input_devices"), \
                patch("xpra.uinput.setup.read_udev_data", return_value=b"E:ID_INPUT=1\nE:ID_INPUT_MOUSE=1\n"), \
                patch("xpra.server.subsystem.xvfb.log") as log:
            xvfb.prepare_input_devices(False, False, False, False)
        assert xvfb.devices == devices
        assert xvfb.uinput_seat == ""
        assert "own seat" in log.warn.call_args_list[0].args[0]

    @unittest.skipUnless(importlib.util.find_spec("xpra.uinput"), "uinput is not available")
    def test_prepare_input_devices_without_config(self):
        # without a `-config` argument, the vfb cannot use the devices:
        xvfb, _ = self.make_uinput_xvfb(xvfb_cmd=("Xvfb", ))
        with patch("xpra.server.subsystem.xvfb.POSIX", True), \
                patch("xpra.x11.vfb_util.XVFB_EXTRA_ARGS", ""), \
                patch("xpra.uinput.setup.has_uinput", return_value=True), \
                patch("xpra.uinput.setup.create_input_devices") as create_devices:
            xvfb.prepare_input_devices(False, False, False, False)
        # the uuid is still passed to `start_Xvfb`, which warns that it cannot use uinput:
        assert xvfb.uinput_uuid
        assert xvfb.devices == {}
        create_devices.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("xpra.uinput"), "uinput is not available")
    def test_prepare_input_devices_for_existing_display(self):
        xvfb, session_files = self.make_uinput_xvfb(start_vfb=False)
        devices = {"pointer": {"uinput": Mock(), "device": "/dev/input/event42"}}
        with patch("xpra.server.subsystem.xvfb.POSIX", True), \
                patch("xpra.server.subsystem.xvfb.OSX", False), \
                patch("xpra.server.subsystem.xvfb.load_session_file", return_value=b"saved0uuid42"), \
                patch("xpra.uinput.setup.has_uinput", return_value=True), \
                patch("xpra.uinput.setup.create_input_devices", return_value=devices) as create_devices:
            xvfb.prepare_input_devices(False, False, False, False)
        assert xvfb.uinput_uuid == "saved0uuid42"
        assert xvfb.devices == devices
        create_devices.assert_called_once_with("saved0uuid42", xvfb.uid)
        session_files.write_session_file.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("xpra.uinput"), "uinput is not available")
    def test_prepare_input_devices_invalid_saved_uuid(self):
        # the session file belongs to the user, and the value is used as root:
        for saved in (b"saved-uuid", b"short", b"../../../etc", b"saved0uuid42\n", b"x" * 13):
            xvfb, _session_files = self.make_uinput_xvfb(start_vfb=False)
            with patch("xpra.server.subsystem.xvfb.POSIX", True), \
                    patch("xpra.server.subsystem.xvfb.OSX", False), \
                    patch("xpra.server.subsystem.xvfb.load_session_file", return_value=saved), \
                    patch("xpra.uinput.setup.has_uinput", return_value=True), \
                    patch("xpra.uinput.setup.create_input_devices") as create_devices:
                xvfb.prepare_input_devices(False, False, False, False)
            assert xvfb.uinput_uuid == "", f"{saved=}"
            assert xvfb.uinput_seat == ""
            assert xvfb.devices == {}
            create_devices.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("xpra.uinput"), "uinput is not available")
    def test_prepare_input_devices_large_uid(self):
        # the device nodes would be owned by `uid % 65536`, another user:
        for input_devices, start_vfb in (("uinput", True), ("uinput", False), ("auto", True)):
            xvfb, session_files = self.make_uinput_xvfb(start_vfb=start_vfb)
            xvfb.uid = 0x10000
            xvfb.input_devices = input_devices
            with patch("xpra.server.subsystem.xvfb.POSIX", True), \
                    patch("xpra.server.subsystem.xvfb.OSX", False), \
                    patch("xpra.server.subsystem.xvfb.load_session_file", return_value=b"saved0uuid42"), \
                    patch("xpra.uinput.setup.has_uinput", return_value=True), \
                    patch("xpra.uinput.setup.create_input_devices") as create_devices, \
                    patch("xpra.server.subsystem.xvfb.log") as log:
                xvfb.prepare_input_devices(False, False, False, False)
            assert xvfb.uinput_uuid == ""
            assert xvfb.devices == {}
            create_devices.assert_not_called()
            session_files.write_session_file.assert_not_called()
            # `auto` did not ask for uinput, so a warning would only be noise:
            assert log.warn.called == (input_devices == "uinput"), f"{input_devices=}"
            assert log.info.called == (input_devices == "auto"), f"{input_devices=}"

    def test_prepare_input_devices_not_used(self):
        for shadowing, proxying, encoder, runner in (
            (True, False, False, False),
            (False, True, False, False),
            (False, False, True, False),
            (False, False, False, True),
        ):
            xvfb, session_files = self.make_uinput_xvfb()
            with patch("xpra.server.subsystem.xvfb.POSIX", True):
                xvfb.prepare_input_devices(shadowing, proxying, encoder, runner)
            assert xvfb.uinput_uuid == ""
            assert xvfb.devices == {}
            session_files.write_session_file.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("xpra.uinput"), "uinput is not available")
    def test_start_server_vfb_destroys_uinput_devices_on_failure(self):
        xvfb, _ = self.make_uinput_xvfb()
        device = Mock()
        devices = {"pointer": {"uinput": device, "device": "/dev/input/event42"}}
        xvfb.uinput_uuid = "test-uuid"
        xvfb.devices = devices
        with patch("xpra.server.subsystem.xvfb.POSIX", True), \
                patch("xpra.uinput.setup.create_input_devices") as create_devices, \
                patch("xpra.x11.vfb_util.xauth_add"), \
                patch("xpra.x11.vfb_util.xauth_remove"), \
                patch("xpra.x11.vfb_util.start_Xvfb", side_effect=InitException("Xorg startup failed")) as start_Xvfb:
            with self.assertRaises(InitException):
                xvfb.start_server_vfb(":42", ":42", "/tmp/xauth", {}, None,
                                      False, False, False, False, "seamless", lambda *_args: None)
        # the devices were created by `prepare_input_devices()`, not again here:
        create_devices.assert_not_called()
        assert start_Xvfb.call_args.args[9] == "test-uuid"
        device.destroy.assert_called_once_with()
        assert xvfb.devices == {}

    def test_start_server_vfb_uses_current_directory(self):
        # the vfb may be started after switching uid, from the directory `ProcessServer.setup()` chose:
        calls = self.start_server_vfb_calls(start_Xvfb_result=(Mock(pid=1234), ":42"), cwd="/home/alice")
        assert calls.start_Xvfb.call_args.args[5] == "/home/alice"

    def test_start_server_vfb_uses_uinput_seat(self):
        calls = self.start_server_vfb_calls(start_Xvfb_result=(Mock(pid=1234), ":42"), uinput_seat="seat-xpra-test")
        assert calls.start_Xvfb.call_args.args[10] == "seat-xpra-test"

    def start_server_vfb_calls(self, start_Xvfb_result=None, start_Xvfb_error=None, cwd="/", uinput_seat="") -> Mock:
        # records the xauth and start_Xvfb calls, in order:
        from xpra.server.subsystem.xvfb import XvfbManager
        xvfb = XvfbManager(SimpleNamespace(subsystems={}))
        xvfb.uinput_seat = uinput_seat
        xvfb.uid = os.getuid()
        xvfb.gid = os.getgid()
        xvfb.start_vfb = True
        xvfb.xauth_data = "0123456789abcdef0123456789abcdef"
        xvfb.xvfb_cmd = ["Xvfb"]
        calls = Mock()
        calls.start_Xvfb.return_value = start_Xvfb_result
        calls.start_Xvfb.side_effect = start_Xvfb_error
        with patch("xpra.server.subsystem.xvfb.POSIX", True), \
                patch("xpra.x11.vfb_util.start_Xvfb", calls.start_Xvfb), \
                patch("xpra.x11.vfb_util.xauth_add", calls.xauth_add), \
                patch("xpra.x11.vfb_util.xauth_remove", calls.xauth_remove), \
                patch("xpra.server.subsystem.xvfb.get_child_reaper"), \
                patch("xpra.server.subsystem.xvfb.os.getcwd", return_value=cwd), \
                patch.dict(os.environ):
            try:
                xvfb.start_server_vfb("S123", "S123", "/xauthority", {}, None,
                                      False, False, False, False, "seamless", lambda *_args: None)
            except InitException:
                pass
        return calls

    def test_start_server_vfb_adds_cookie_before_starting(self):
        # until it finds a cookie in its auth file, the X server lets any local client connect
        calls = self.start_server_vfb_calls(start_Xvfb_result=(Mock(pid=1234), ":42"))
        assert [name for name, _args, _kwargs in calls.mock_calls] == ["xauth_add", "start_Xvfb", "xauth_add"]
        uid, gid = os.getuid(), os.getgid()
        cookie = "0123456789abcdef0123456789abcdef"
        placeholder = calls.xauth_add.call_args_list[0].args[1]
        assert placeholder != ":42"
        assert calls.xauth_add.call_args_list == [
            call("/xauthority", placeholder, cookie, uid, gid),
            # the real entry replaces the placeholder:
            call("/xauthority", ":42", cookie, uid, gid, remove=placeholder),
        ]

    def test_start_server_vfb_removes_placeholder_on_failure(self):
        calls = self.start_server_vfb_calls(start_Xvfb_error=InitException("Xvfb startup failed"))
        assert [name for name, _args, _kwargs in calls.mock_calls] == ["xauth_add", "start_Xvfb", "xauth_remove"]
        placeholder = calls.xauth_add.call_args.args[1]
        calls.xauth_remove.assert_called_once_with("/xauthority", placeholder, os.getuid(), os.getgid())

    def test_xvfb_setup_vfb_emits_display_name(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        session_files = SimpleNamespace()
        xvfb = XvfbManager(SimpleNamespace(subsystems={"session-files": session_files}))
        seen = []
        xvfb.connect("display-name", lambda _xvfb, display_name: seen.append(display_name))
        xvfb.prepare_vfb(":100", False, "", None, False, True, False, False,
                         0, None, False, lambda *_args: None)
        # the display name is only emitted once the vfb is started:
        assert seen == []
        result = xvfb.setup_vfb(":100", {}, None, False, True, False, False, "", lambda *_args: None)
        assert result.display_name == ":100"
        assert seen == [":100"]

    def test_set_vfb_startup_state(self):
        state_calls = []
        displayfd_calls = []
        state = VFBStartResult(None, 123, {}, ":42", ("Xvfb",), 7)
        display = SimpleNamespace(set_vfb_startup_state=state_calls.append,
                                  publish_displayfd=lambda display_name, fd: displayfd_calls.append((display_name, fd)))
        app = SimpleNamespace(get_subsystem=lambda name: display if name == "display" else None)
        set_vfb_startup_state(app, state)
        assert state_calls == [state]
        # published later, once the server is ready:
        assert not displayfd_calls
        publish_displayfd(app, state)
        assert displayfd_calls == [(":42", 7)]

    def test_publish_displayfd(self):
        from xpra.server.subsystem.display import DisplayManager
        with patch("xpra.platform.displayfd.write_displayfd", return_value=True) as write_displayfd:
            DisplayManager.publish_displayfd(":42", 7)
        write_displayfd.assert_called_once_with(7, "42")

    def test_publish_displayfd_placeholder(self):
        from xpra.server.subsystem.display import DisplayManager
        with patch("xpra.platform.displayfd.write_displayfd", return_value=True) as write_displayfd:
            DisplayManager.publish_displayfd("S12345", 7)
        write_displayfd.assert_not_called()

    def test_publish_vfb_pid(self):
        from xpra.x11.subsystem.display import X11DisplayManager
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("XVFB_PID", None)
            X11DisplayManager.publish_vfb_pid(123)
            assert os.environ["XVFB_PID"] == "123"

    def test_x11_display_startup_state_publishes_vfb_pid(self):
        from xpra.x11.subsystem.display import X11DisplayManager
        state = VFBStartResult(None, 123, {}, ":42", ("Xvfb",), 7)
        display = X11DisplayManager.__new__(X11DisplayManager)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("XVFB_PID", None)
            X11DisplayManager.set_vfb_startup_state(display, state)
            assert os.environ["XVFB_PID"] == "123"
        assert display.xvfb is None
        assert display.xvfb_cmd == ("Xvfb",)
        assert display.display_pid == 123

    def test_x11_display_startup_state_checks_vfb(self):
        from xpra.exit_codes import ExitCode
        from xpra.config import InitExit
        from xpra.x11.subsystem.display import X11DisplayManager
        state = VFBStartResult(object(), 123, {}, ":42", ("Xvfb",), 7)
        display = X11DisplayManager.__new__(X11DisplayManager)
        with patch("xpra.x11.subsystem.display.check_xvfb", return_value=False):
            with self.assertRaises(InitExit) as e:
                X11DisplayManager.set_vfb_startup_state(display, state)
        assert e.exception.status == ExitCode.NO_DISPLAY

    def test_session_files_display_name_changed(self):
        from xpra.server.subsystem.sessionfiles import SessionFilesServer
        daemon_calls = []
        daemon = SimpleNamespace(
            session_dir_changed=lambda session_dir: daemon_calls.append(("session-dir", session_dir)),
            display_name_changed=lambda display_name: daemon_calls.append(("display-name", display_name)),
        )
        session_files = SessionFilesServer(SimpleNamespace(subsystems={"daemon": daemon}))
        session_files.init(SimpleNamespace(uid=os.getuid(), gid=os.getgid()))
        with tempfile.TemporaryDirectory() as sessions_dir:
            session_dir = session_files.setup_session_dir("seamless", sessions_dir, "S123")
            session_files.write_session_file("cmdline", "xpra\n")
            with patch.dict(os.environ, {"XPRA_SESSION_DIR": session_dir}, clear=False):
                session_files.display_name_changed(None, ":42")
                new_session_dir = os.environ["XPRA_SESSION_DIR"]
                assert os.environ["XPRA_SESSION_DIR"] == new_session_dir
            assert new_session_dir == os.path.join(sessions_dir, "42")
            assert session_files.session_dir == new_session_dir
            assert daemon_calls == [("session-dir", new_session_dir), ("display-name", ":42")]
            with open(os.path.join(new_session_dir, "cmdline"), encoding="utf8") as f:
                assert f.read() == "xpra\n"

    def test_make_server_app(self):
        opts = SimpleNamespace(backend="x11")
        attrs = {}
        proxy_module = ModuleType("xpra.platform.proxy_server")
        proxy_module.ProxyServer = lambda: "proxy"
        with patch.dict(sys.modules, {"xpra.platform.proxy_server": proxy_module}):
            app = make_server_app(attrs, opts, 0, "proxy", ":42")
        assert app == "proxy"
        assert attrs["backend"] == "x11"

        attrs = {}
        shadow_calls = []
        shadow_module = ModuleType("xpra.platform.shadow_server")
        shadow_module.ShadowServer = lambda display, attrs: shadow_calls.append((display, attrs)) or "shadow"
        with patch.dict(sys.modules, {"xpra.platform.shadow_server": shadow_module}):
            app = make_server_app(attrs, opts, 0, "shadow", ":42")
        assert app == "shadow"
        assert shadow_calls == [(":42", {"backend": "x11", "multi-window": "True"})]

        attrs = {}
        seamless_calls = []
        seamless_module = ModuleType("xpra.x11.server.seamless")
        seamless_module.SeamlessServer = lambda clobber: seamless_calls.append(clobber) or "seamless"
        with patch.dict(sys.modules, {"xpra.x11.server.seamless": seamless_module}):
            app = make_server_app(attrs, opts, 0, "upgrade", ":42")
        assert app == "seamless"
        assert seamless_calls == [0]

    def test_init_virtual_devices(self):
        calls = []
        pointer = SimpleNamespace(init_virtual_devices=calls.append)
        app = SimpleNamespace(get_subsystem=lambda name: pointer if name == "pointer" else None)
        devices = {"pointer": {"device": "/dev/input/event0"}}
        init_virtual_devices(app, {})
        init_virtual_devices(app, devices)
        assert calls == [{}, devices]

    def test_resolve_x11_display_missing_upgrade(self):
        from xpra.exit_codes import ExitCode
        from xpra.config import InitExit
        from xpra.server.subsystem.xvfb import XvfbManager
        xvfb = XvfbManager(SimpleNamespace(subsystems={}))
        xvfb.uid = os.getuid()
        xvfb.gid = os.getgid()
        with self.assertRaises(InitExit) as e:
            xvfb.resolve_x11_display(
                "", "/xauth", "", True, None, True, False, False, False, None,
                lambda *_args: None,
            )
        assert e.exception.status == ExitCode.NO_DISPLAY
        assert str(e.exception) == "no displays found to upgrade"

    def test_resolve_x11_display_verified(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        xvfb = XvfbManager(SimpleNamespace(subsystems={}))
        xvfb.uid = os.getuid()
        xvfb.gid = os.getgid()
        progress = []
        with patch("xpra.server.subsystem.xvfb.no_gtk") as no_gtk, \
                patch("xpra.server.subsystem.xvfb.verify_display", return_value=True) as verify_display:
            start_vfb, xauth_data, use_display = xvfb.resolve_x11_display(
                ":42", "/xauth", "abc", True, None, False, False, False, False, None,
                lambda *args: progress.append(args),
            )
        no_gtk.assert_called_once()
        verify_display.assert_called_once_with(None, ":42", log_errors=False, timeout=0)
        assert start_vfb is False
        assert xauth_data == "abc"
        assert use_display is None
        assert progress == [(40, "connecting to the display"), (40, "connected to the display")]

    def test_resolve_x11_display_waits_for_existing_display(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        xvfb = XvfbManager(SimpleNamespace(subsystems={}))
        for use_display, upgrading, shadowing in ((None, True, False), (False, True, False),
                                                  (True, True, False), (None, False, True)):
            with self.subTest(use_display=use_display, upgrading=upgrading, shadowing=shadowing), \
                    patch("xpra.server.subsystem.xvfb.no_gtk"), \
                    patch("xpra.server.subsystem.xvfb.verify_display", return_value=True) as verify_display:
                start_vfb, _, _ = xvfb.resolve_x11_display(
                    ":42", "/xauth", "abc", True, use_display, upgrading, shadowing, False, False, None,
                    lambda *_args: None,
                )
                assert start_vfb is False
                verify_display.assert_called_once_with(None, ":42", log_errors=False, timeout=1)

    def test_resolve_x11_display_readds_xauth(self):
        from xpra.server.subsystem.xvfb import XvfbManager
        xvfb = XvfbManager(SimpleNamespace(subsystems={}))
        xvfb.uid = os.getuid()
        xvfb.gid = os.getgid()
        pam = SimpleNamespace(items=[])
        pam.set_items = pam.items.append
        with patch("xpra.server.subsystem.xvfb.no_gtk"), \
                patch("xpra.server.subsystem.xvfb.verify_display", side_effect=(False, True)) as verify_display, \
                patch("xpra.server.subsystem.xvfb.stat_display_socket", return_value={"uid": os.getuid()}), \
                patch("xpra.server.subsystem.xvfb.get_hex_uuid", return_value="uuid"), \
                patch("xpra.x11.vfb_util.xauth_add") as xauth_add:
            start_vfb, xauth_data, use_display = xvfb.resolve_x11_display(
                ":42", "/xauth", "", True, None, False, False, False, False, pam,
                lambda *_args: None,
            )
        assert start_vfb is False
        assert xauth_data == "uuid"
        assert use_display is None
        assert pam.items == [{"XAUTHDATA": "uuid"}]
        assert [call.kwargs["timeout"] for call in verify_display.call_args_list] == [0, 1]
        xauth_add.assert_called_once_with("/xauth", ":42", "uuid", os.getuid(), os.getgid())


def main():
    unittest.main()


if __name__ == '__main__':
    main()
