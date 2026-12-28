#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# This file is part of Xpra.
# Copyright (C) 2020 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import io
import os
import shlex
import signal
import sys
import tempfile
import unittest
from io import BytesIO
from subprocess import Popen, DEVNULL, PIPE, run
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.os_util import getuid, POSIX, OSX
from xpra.exit_codes import ExitCode, exit_str
from xpra.util.env import OSEnvContext
from xpra.util.io import pollwait
from xpra.util.objects import AdHocStruct
from xpra.platform.paths import get_xpra_command
from xpra.common import noop, noerr
from xpra.scripts.config import InitException, InitExit, InitInfo
from xpra.scripts.main import (
    nox, use_systemd_run, systemd_run_command, systemd_run_wrap,
    handle_client_encoding_option, normalize_client_encoding_option,
    isdisplaytype,
    check_display, check_gtk, check_gtk_client,
    make_client, do_run_client,
    connect_to_server,
    configure_landlock,
    make_progress_process,
    _monitors_args,
    run_stopexit,
)
from xpra.scripts.picker import find_session_by_name
from xpra.scripts.args import find_mode_pos, strip_attach_extra_positional_args
from xpra.net.connect import connect_to, get_host_target_string
from xpra.util.parsing import FALSE_OPTIONS, TRUE_OPTIONS


def _get_test_socket_dir():
    return tempfile.gettempdir()


# `get_xpra_command()` only has to be validated once per test run:
xpra_command_checked = False


class TestGtkBackend(unittest.TestCase):

    def test_client_and_splash_backend_selection(self):
        cases = (
            ({"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11"}, True, False, "x11"),
            ({"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "wayland-1"}, True, False, "wayland"),
            ({"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-0", "XDG_SESSION_TYPE": "wayland"}, True, True, "wayland"),
            ({"WAYLAND_DISPLAY": "wayland-0"}, False, False, "wayland"),
            ({"XDG_SESSION_TYPE": "wayland"}, False, False, "wayland"),
            ({"DISPLAY": ":1"}, True, True, "wayland"),
            ({"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-1", "GDK_BACKEND": "x11"}, True, False, "x11"),
            ({"DISPLAY": ":0", "GDK_BACKEND": "x11", "PYOPENGL_PLATFORM": "egl"}, True, False, "x11"),
            ({"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11", "GDK_BACKEND": "wayland"}, True, False, "wayland"),
            ({"DISPLAY": ":0", "GDK_BACKEND": "wayland,x11"}, True, False, "wayland,x11"),
            ({"DISPLAY": ":99"}, False, False, ""),
            ({}, False, False, ""),
        )
        for env, x11, xwayland, expected in cases:
            for mode in ("client", "splash"):
                probes = SimpleNamespace(isX11=Mock(return_value=x11), isxwayland=Mock(return_value=xwayland))
                platforms = {"x11": "x11", "wayland": "egl"}

                def init_check():
                    self.assertEqual(os.environ.get("GDK_BACKEND", ""), expected)
                    self.assertEqual(os.environ.get("PYOPENGL_PLATFORM", ""), env.get("PYOPENGL_PLATFORM", platforms.get(expected, "")))
                    return True

                with self.subTest(env=env, mode=mode), patch.dict(os.environ, env, clear=True), \
                     patch.dict(sys.modules, {"xpra.x11.bindings.xwayland": probes}), \
                     patch("xpra.scripts.main.POSIX", True), patch("xpra.scripts.main.OSX", False), \
                     patch("xpra.scripts.main.no_gtk"), patch("xpra.scripts.main.find_spec", return_value=Mock()), \
                     patch("xpra.scripts.main.gtk_init_check", side_effect=init_check), \
                     patch("xpra.scripts.main.check_display"):
                    if mode == "client":
                        check_gtk_client()
                    else:
                        check_gtk("splash")
                    if env.get("GDK_BACKEND") or env.get("WAYLAND_DISPLAY") or env.get("XDG_SESSION_TYPE") == "wayland":
                        probes.isX11.assert_not_called()

    def test_backend_selection_without_x11_bindings(self):
        for env, expected in (({"DISPLAY": ":0"}, ""), ({"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-1"}, "wayland")):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True), \
                 patch.dict(sys.modules, {"xpra.x11.bindings.xwayland": None}), \
                 patch("xpra.scripts.main.POSIX", True), patch("xpra.scripts.main.OSX", False), \
                 patch("xpra.scripts.main.gtk_init_check", return_value=True), patch("xpra.scripts.main.check_display"):
                check_gtk("splash")
                self.assertEqual(os.environ.get("GDK_BACKEND", ""), expected)

    def test_splash_preserves_saved_display_environment(self):
        for backend in ("", "wayland", "x11", "wayland,x11"):
            saved_env = {"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-1", "XDG_SESSION_TYPE": "x11"}
            if backend:
                saved_env["GDK_BACKEND"] = backend
            process = Mock()
            process.poll.return_value = None
            with self.subTest(backend=backend), \
                 patch.dict(os.environ, {"DISPLAY": ":100", "WAYLAND_DISPLAY": "wayland-100", "GDK_BACKEND": "x11"}, clear=True), \
                 patch("xpra.scripts.main.get_saved_env", return_value=saved_env), \
                 patch("xpra.scripts.main.Popen", return_value=process) as popen, \
                 patch("xpra.scripts.main.add_process"), patch("xpra.scripts.main.SPLASH_KEEPALIVE_INTERVAL", 0):
                self.assertIs(make_progress_process("test"), process)
                splash_env = popen.call_args.kwargs["env"]
                self.assertEqual(splash_env["DISPLAY"], ":0")
                self.assertEqual(splash_env["WAYLAND_DISPLAY"], "wayland-1")
                self.assertEqual(splash_env.get("GDK_BACKEND", ""), backend)
                self.assertEqual(os.environ["DISPLAY"], ":100")
                self.assertEqual(os.environ["GDK_BACKEND"], "x11")


class TestMain(unittest.TestCase):

    def test_splash_keepalive_sender(self):
        class ProgressProcess:
            def __init__(self):
                self.stdin = BytesIO()
                self.returncode = None

            def poll(self):
                return self.returncode

            def terminate(self):
                self.returncode = -signal.SIGTERM

        class StopEvent:
            def __init__(self):
                self.stopped = False
                self.wait_delays = []

            def set(self):
                self.stopped = True

            def is_set(self):
                return self.stopped

            def wait(self, delay):
                self.wait_delays.append(delay)
                return len(self.wait_delays) >= 2

        process = ProgressProcess()
        stop_event = StopEvent()
        keepalive_threads = []

        def capture_thread(target, name, daemon=False, args=()):
            keepalive_threads.append((target, name, daemon, args))
            return Mock()

        with patch("xpra.scripts.main.Popen", return_value=process), \
             patch("xpra.scripts.main.add_process"), \
             patch("xpra.scripts.main.SPLASH_KEEPALIVE_INTERVAL", 1), \
             patch("threading.Event", return_value=stop_event), \
             patch("xpra.util.thread.start_thread", side_effect=capture_thread):
            assert make_progress_process("test") is process
            assert len(keepalive_threads) == 1
            target, name, daemon, args = keepalive_threads[0]
            assert name == "splash-keepalive"
            assert daemon is True
            assert not args
            target()
            data = process.stdin.getvalue()
            assert data.count(b"keepalive\n") == 2
            assert stop_event.wait_delays == [1, 1]
            process.terminate()
            assert stop_event.stopped

    def test_landlock_mode(self):
        with self.assertRaises(InitException):
            configure_landlock("auto")
        for values, expected in ((FALSE_OPTIONS, "no"), (TRUE_OPTIONS, "default"),
                                 (("default",), "default"), (("strict",), "strict")):
            for value in values:
                with self.subTest(value=value), patch.dict(os.environ):
                    self.assertEqual(configure_landlock(str(value).upper()), expected)
                    # the commands started from the session must not inherit the mode:
                    self.assertNotIn("XPRA_LANDLOCK", os.environ)

    def test_landlock_unsupported_backends(self):
        for backend in ("qt", "pyglet", "tk"):
            opts = SimpleNamespace(landlock="strict", backend=backend)
            with self.subTest(backend=backend), patch("xpra.scripts.main.LINUX", True), \
                 self.assertRaisesRegex(InitExit, "does not support Landlock") as raised:
                make_client(opts)
            self.assertEqual(raised.exception.status, ExitCode.UNSUPPORTED)

    def test_harden_client_process(self):
        from types import ModuleType
        from xpra.scripts import main
        harden_process = Mock()
        security_module = ModuleType("xpra.platform.win32.security")
        security_module.harden_process = harden_process
        with patch.dict(sys.modules, {"xpra.platform.win32.security": security_module}), \
             patch("xpra.scripts.main.OSX", False), \
             patch("xpra.scripts.main.client_hardened", False):
            with patch("xpra.scripts.main.WIN32", False), patch("xpra.scripts.main.HARDENING", True):
                main.harden_client_process()
            harden_process.assert_not_called()
            with patch("xpra.scripts.main.WIN32", True):
                with patch("xpra.scripts.main.HARDENING", False):
                    main.harden_client_process()
                harden_process.assert_not_called()
                with patch("xpra.scripts.main.HARDENING", True):
                    main.harden_client_process()
                    # only once per process:
                    main.harden_client_process()
            harden_process.assert_called_once_with()

    def test_make_client_hardens_before_backend(self):
        calls = []
        opts = SimpleNamespace(landlock="no", backend="qt")
        with patch("xpra.scripts.main.harden_client_process", lambda: calls.append("harden")), \
             patch("xpra.scripts.main.no_gi_gtk_modules", lambda: calls.append("backend")), \
             patch.dict(sys.modules, {"xpra.client.qt6.client": None}), \
             self.assertRaises(InitExit):
            make_client(opts)
        self.assertEqual(calls, ["harden", "backend"])

    def test_landlock_connection_is_deferred_until_run(self):
        desc = {"type": "tcp"}
        app = SimpleNamespace()
        opts = SimpleNamespace(backend="gtk", display=":100")
        glib = SimpleNamespace(idle_add=Mock())
        with patch("xpra.scripts.main.gi_import", return_value=glib), \
             patch("xpra.scripts.main.connect_or_fail") as connect:
            connect_to_server(app, desc, opts)
        self.assertIs(app.display_desc, desc)
        connect.assert_not_called()
        glib.idle_add.assert_called_once()

    def test_remote_start_connects_after_run_hooks(self):
        from xpra.scripts.config import make_defaults_struct
        from xpra.scripts.main import run_remote_server
        opts = make_defaults_struct()
        opts.attach = False
        opts.reconnect = False
        opts.backend = "gtk"
        desc = {"type": "tcp", "host": "localhost", "port": 12345}
        events = []
        queued = []
        app = SimpleNamespace(get_subsystem=lambda name: None, cleanup=Mock())
        app.make_protocol = lambda conn: SimpleNamespace(start=lambda: events.append("protocol"))

        def run():
            events.append("run")
            queued.pop(0)()
            return ExitCode.OK

        app.run = run
        glib = SimpleNamespace(idle_add=lambda fn, *args: queued.append(lambda: fn(*args)))
        with patch("xpra.scripts.main.parse_display_name", return_value=desc), \
             patch("xpra.client.base.command.RequestStartClient", return_value=app), \
             patch("xpra.scripts.main.gi_import", return_value=glib), \
             patch("xpra.util.thread.start_thread", side_effect=lambda fn, *a, **kw: fn()), \
             patch("xpra.scripts.main.connect_or_fail", side_effect=lambda target: events.append("connect") or object()):
            result = run_remote_server("xpra", [], opts, ["tcp://localhost:12345/"], "desktop", make_defaults_struct())
        self.assertEqual(result, ExitCode.OK)
        self.assertIs(app.display_desc, desc)
        self.assertEqual(events, ["run", "connect", "protocol"])
        app.cleanup.assert_called_once_with()

    def test_remote_start_keeps_client_only_backends_local(self):
        from xpra.scripts.config import fixup_backend, make_defaults_struct
        from xpra.scripts.main import run_remote_server

        for transport in ("ssh", "wsl"):
            uri = f"{transport}://host/100"
            for backend, local_backend, remote_backend in (
                ("win32", "win32", None),
                ("native", "win32", None),
                ("auto", "win32", None),
                ("qt", "qt", None),
                ("pyglet", "pyglet", None),
                ("tk", "tk", None),
                ("terminal", "terminal", None),
                ("gtk", "gtk", "gtk"),
                ("x11", "x11", "x11"),
                ("wayland", "wayland", "wayland"),
            ):
                with self.subTest(transport=transport, backend=backend):
                    defaults = make_defaults_struct()
                    opts = make_defaults_struct()
                    opts.backend = backend
                    opts.attach = True
                    opts.reconnect = False
                    with patch("xpra.scripts.config.WIN32", True):
                        fixup_backend(opts)

                    app = Mock()
                    desc = {"type": transport, "display": "100"}
                    cmdline = ["xpra", "start", uri, f"--backend={backend}"]
                    with patch("xpra.scripts.main.parse_display_name", return_value=desc), \
                         patch("xpra.scripts.main.match_client_display_size"), \
                         patch("xpra.scripts.main.make_client", return_value=app) as make_client, \
                         patch("xpra.scripts.main.connect_to_server") as connect, \
                         patch("xpra.scripts.main.do_run_client", return_value=ExitCode.OK):
                        run_remote_server("xpra", cmdline, opts, [uri], "seamless", defaults)

                    make_client.assert_called_once_with(opts)
                    self.assertEqual(opts.backend, local_backend)
                    proxy = connect.call_args.args[1]
                    self.assertEqual(proxy["proxy_command"], ["_proxy_start"])
                    backend_args = [arg for arg in proxy["display_as_args"] if arg.startswith("--backend=")]
                    self.assertEqual(backend_args, [f"--backend={remote_backend}"] if remote_backend else [])

    def test_reconnect_remote_display(self):
        from xpra.scripts.main import get_remote_display
        remote_info = SimpleNamespace(_remote_display=":10")
        app = SimpleNamespace(get_subsystem={"remote-info": remote_info}.get)
        self.assertEqual(get_remote_display(app), ":10")
        self.assertEqual(get_remote_display(SimpleNamespace(get_subsystem=lambda name: None)), "")
        self.assertEqual(get_remote_display(SimpleNamespace()), "")
        self.assertEqual(get_remote_display(None), "")

    def test_run_failure_still_cleans_up(self):
        error = InitExit(ExitCode.FAILURE, "Landlock unavailable")
        app = SimpleNamespace(run=Mock(side_effect=error), cleanup=Mock())
        with self.assertRaises(InitExit) as raised:
            do_run_client(app)
        self.assertIs(raised.exception, error)
        app.cleanup.assert_called_once_with()

    def test_ssh_run_uses_subsystem_lifecycle(self):
        from xpra.client.base.command import RunClient
        from xpra.client.base.client import XpraClientBase
        app = RunClient.__new__(RunClient)
        app.display_desc = {"type": "ssh", "proxy_command": ["_proxy_run"]}
        events = []
        with patch.object(XpraClientBase, "run", side_effect=lambda *a: events.append("run")), \
             patch("xpra.scripts.picker.connect_or_fail", side_effect=lambda desc: events.append("connect")):
            self.assertEqual(app.run(), ExitCode.OK)
        self.assertEqual(events, ["run", "connect"])
        with patch.object(XpraClientBase, "run", side_effect=InitExit(ExitCode.FAILURE, "Landlock unavailable")), \
             patch("xpra.scripts.picker.connect_or_fail") as connect, self.assertRaises(InitExit):
            app.run()
        connect.assert_not_called()

    def test_nox(self):
        with OSEnvContext():
            os.environ["DISPLAY"] = "not-a-display"
            nox()
            assert os.environ.get("DISPLAY") is None

    def test_systemd_run(self):
        for s in ("yes", "no", "auto"):
            if not use_systemd_run(s):
                continue
            for user in (True, False):
                for systemd_run_args in ("", "-d"):
                    assert systemd_run_command("mode", systemd_run_args, user=user)[0]=="systemd-run"
        if not use_systemd_run("auto"):
            return
        with OSEnvContext():
            os.environ["XPRA_LOG_SYSTEMD_WRAP"] = "0"
            os.environ["XPRA_LOG_SYSTEMD_WRAP_COMMAND"] = "0"
            cmd = get_xpra_command()+["--version"]
            r = systemd_run_wrap("unused", cmd, user=getuid()!=0, stdout=DEVNULL, stderr=DEVNULL)
            if r:
                raise ValueError(f"expected return code 0 but got {r} running {cmd}")

    def test_display_type_check(self):
        for arg in ("ssh:host", "ssh/host", "tcp:IP", "ssl/host", "vsock:port"):
            args = [arg]
            assert isdisplaytype(args, "ssh", "tcp", "ssl", "vsock")

    def test_check_display(self):
        #only implemented properly on MacOS
        check_display()

    def test_monitors_args(self):
        with OSEnvContext():
            os.environ["DISPLAY"] = ":7"
            assert _monitors_args([], require_monitor_data=False) == (":7", "-")
            assert _monitors_args(["out.json"], require_monitor_data=False) == (":7", "out.json")
            assert _monitors_args([":8"], require_monitor_data=False) == (":8", "-")
            assert _monitors_args([":8", "out.json"], require_monitor_data=False) == (":8", "out.json")
            with self.assertRaises(InitExit):
                _monitors_args([], require_monitor_data=True)

    def test_find_mode_pos(self):
        for args in ([], [100], ["hello", "world"]):
            for v in (0, "a", ""):
                try:
                    find_mode_pos(args, v)
                except (InitException, TypeError):
                    pass
                else:
                    raise RuntimeError(f"find_mode_pos should have failed for {args} and {v}")
        args = [
            'xpra_cmd', 'start', 'ssl://[user]@[host]:[port]', '--ssl-server-verify-mode=none',
            '--no-microphone', '--no-speaker', '--no-webcam', '--no-printing', '--pulseaudio=no',
            '--start-child=rstudio',
        ]
        assert find_mode_pos(args, "seamless")==1

    def test_strip_attach_extra_positional_args(self):
        cmdline = ["xpra", "attach", "ssh://localhost/2", "dolphin"]
        assert strip_attach_extra_positional_args(cmdline) == ["xpra", "attach", "ssh://localhost/2"]

        cmdline = ["xpra", "attach", "ssh://localhost/2", "--encoding", "h264"]
        assert strip_attach_extra_positional_args(cmdline) == cmdline

        cmdline = ["xpra", "attach", "ssh://localhost/2", "--encoding", "h264", "dolphin"]
        assert strip_attach_extra_positional_args(cmdline) == ["xpra", "attach", "ssh://localhost/2", "--encoding", "h264"]

    def test_host_parsing(self):
        try:
            target = get_host_target_string({})
        except Exception:
            pass
        else:
            raise Exception("got host string '%s' without specifying any display attributes!" % target)

        def t(d, e):
            s = get_host_target_string(d)
            assert s==e, "expected '%s' for %s but got '%s'" % (e, d, s)
        t({"type" : "ssh", "username" : "foo", "host" : "bar"}, "ssh://foo@bar/")
        t({"type" : "ssh", "username" : "foo", "host" : "bar", "port" : -1}, "ssh://foo@bar/")
        t({"type" : "ssh", "username" : "foo", "host" : "bar", "port" : 2222}, "ssh://foo@bar:2222/")

    def test_find_session_by_name(self):
        socket_dir = _get_test_socket_dir()
        opts = AdHocStruct()
        opts.socket_dirs = [socket_dir]
        opts.socket_dir = socket_dir
        assert not find_session_by_name(opts, "not-a-valid-session")

    def test_connect_to(self):
        def f(**kwargs):
            fd(kwargs)

        def fd(d):
            try:
                #silence errors since we're expecting them:
                from xpra.scripts import main as xpra_main
                from xpra.net import connect as xpra_connect
                saved_timeout = xpra_connect.CONNECT_TIMEOUT
                saved_werr = xpra_main.werr
                try:
                    xpra_connect.CONNECT_TIMEOUT = 5
                    xpra_main.werr = noop
                    conn = connect_to(d)
                finally:
                    xpra_main.werr = saved_werr
                    xpra_connect.CONNECT_TIMEOUT = saved_timeout
            except Exception:
                #from xpra.util import get_util_logger
                #get_util_logger().error("connect_to(%s)", d, exc_info=True)
                pass
            else:
                try:
                    conn.close()
                except Exception:
                    pass
                raise Exception("connect_to(%s) should have failed" % (d,))
        #without extra arguments to specify the endpoint,
        #all connections should fail, even if they have a valid type:
        f(type="invalid", display_name="test")
        f(type="vsock", display_name="test", vsock=(10, 1000))
        fd({"type" : "named-pipe", "display_name" : "test", "named-pipe" : "TEST-INVALID"})
        f(type="socket", display_name=":100000", display="100000")
        for socktype in ("tcp", "ssl", "ws", "wss", ):
            f(type=socktype, display_name="test", host="localhost", port=100000)
        for paramiko in (True, False):
            f(type="ssh", display_name="test", host="localhost", port=100000, is_paramiko=paramiko)
        fd({
            "type"              : "ssl",
            "display_name"      : "test",
            "host"              : "localhost",
            "port"              : 100000,
            "strict-host-check" : False,
        })

    def _test_subcommand(self, args, timeout=60, **kwargs):
        proc = self._run_subcommand(args, timeout, **kwargs)
        try:
            if proc.poll() is None:
                proc.terminate()
                raise Exception("%s did not terminate after %i seconds%s" % (
                    args, timeout, self._subcommand_output(proc)))
        finally:
            self._close_subcommand_output(proc)

    def _run_subcommand(self, args, wait=60, **kwargs):
        cmd = get_xpra_command()+shlex.split(args)
        # capture the output to a temporary file so that it can be shown when a test fails:
        # a pipe would have to be read from continuously, or it may fill up and block the subcommand
        output = tempfile.TemporaryFile(prefix="xpra-subcommand-")
        kwargs.setdefault("stdout", output)
        kwargs.setdefault("stderr", output)
        try:
            proc = Popen(cmd, **kwargs)
        except Exception as e:
            noerr(output.close)
            raise Exception("failed on %s" % (cmd,)) from e
        proc.subcommand_output = output
        pollwait(proc, wait)
        return proc

    @staticmethod
    def _subcommand_output(proc) -> str:
        # the output collected by `_run_subcommand`, formatted for appending to an error message
        output = getattr(proc, "subcommand_output", None)
        if not output:
            return ""
        output.seek(0)
        out = output.read().decode("utf8", "replace").strip()
        return "\n"+out if out else " (no output)"

    @staticmethod
    def _close_subcommand_output(proc) -> None:
        output = getattr(proc, "subcommand_output", None)
        if output:
            noerr(output.close)

    def _check_xpra_command(self) -> None:
        # a subcommand that fails to start also terminates immediately,
        # which would satisfy the subcommand tests below without running any xpra code at all,
        # so make sure that `get_xpra_command()` really is executable:
        global xpra_command_checked
        if xpra_command_checked:
            return
        proc = self._run_subcommand("version-info")
        try:
            if proc.returncode != 0:
                # (the exit code is not necessarily an `ExitCode`: the command may not have started at all)
                raise Exception("%r is not usable: 'version-info' exited with %s%s" % (
                    " ".join(get_xpra_command()), proc.returncode, self._subcommand_output(proc)))
        finally:
            self._close_subcommand_output(proc)
        xpra_command_checked = True

    def test_nongui_subcommands(self):
        self._check_xpra_command()
        for args in (
            "initenv",
            "list",
            "list-windows",
            "showconfig",
            "showsetting xvfb",
            "encoding",
            # `webcam` opens a window and stays there once it has a camera to show,
            # so ask it for one which cannot exist: that reaches the same argument
            # handling and exits whether or not this machine has a webcam
            "webcam nosuchcamera",
            "keyboard",
            "keymap",
            "gui-info",
            "network-info",
            "path-info",
            "printing-info",
            "version-info",
            "gtk-info",
            "opengl", "opengl-probe",
            "help",
            "whatever --help",
            "start --speaker-codec=help",
            "start --microphone-codec=help",
            "attach --speaker-codec=help",
            "attach --microphone-codec=help",
            "_audio_query",
            "invalid-command",
        ):
            self._test_subcommand(args)

    def test_terminate_subcommands(self):
        if POSIX and not OSX:
            #can't test commands that require a display yet
            return
        self._check_xpra_command()
        subcommands = [
            "mdns-gui",
            "sessions",
            "launcher",
            "gui",
            "bug-report",
            "_dialog",
            "_pass",
            #"send-file", needs a server socket
            #"splash", has its own test module
            "toolbox",
        ]
        for args in subcommands:
            proc = self._run_subcommand(args, 10)
            try:
                r = proc.poll()
                if r is not None:
                    raise Exception("%s subcommand should not have terminated, it exited with %s%s" % (
                        args, exit_str(r), self._subcommand_output(proc)))
                noerr(proc.send_signal, signal.SIGTERM)
                if pollwait(proc, 2) is None:
                    noerr(proc.terminate)
                    if pollwait(proc, 2) is None:
                        noerr(proc.kill)
            finally:
                self._close_subcommand_output(proc)

    def test_debug_option(self):
        self._check_xpra_command()
        for debug in ("all", "util", "platform,-import", "foo,,bar"):
            args = "version-info --debug %s" % debug
            self._test_subcommand(args, 20)

    def test_misc_env_switches(self):
        self._check_xpra_command()
        with OSEnvContext():
            os.environ["XPRA_NOMD5"] = "1"
            self._test_subcommand("version-info")

    def test_net_common_not_imported_early(self):
        # `xpra.net.common` freezes `BACKWARDS_COMPATIBLE` when it is first imported,
        # and `xpra.net.packet_type` derives all its packet names from it,
        # so importing it before `configure_env` has applied the `env` option
        # would silently ignore `env=XPRA_BACKWARDS_COMPATIBLE=0`
        # (from the command line via `--env` or from a configuration file)
        script = "\n".join((
            "import sys",
            "from xpra.platform import init, set_default_name",
            "set_default_name('Xpra')",
            "init()",
            "import xpra.scripts.main",
            "assert 'xpra.net.common' not in sys.modules, "
            "'xpra.net.common must not be imported before configure_env() runs'",
        ))
        r = run([sys.executable, "-c", script], stdout=DEVNULL, stderr=PIPE)
        assert r.returncode == 0, f"early import check failed: {r.stderr.decode()}"

    def test_backwards_compatible_env_option(self):
        if not POSIX:
            # `initenv` is unsupported on other platforms for unrelated reasons
            return
        # `initenv` is refused when backwards compatibility is turned off,
        # which makes it an observable end-to-end check that `--env` is applied
        # early enough to reach `xpra.net.common`:
        proc = self._run_subcommand("--env=XPRA_BACKWARDS_COMPATIBLE=0 initenv")
        try:
            assert proc.returncode == ExitCode.UNSUPPORTED, \
                f"expected {int(ExitCode.UNSUPPORTED)} with backwards compatibility disabled, " \
                f"got {proc.returncode}{self._subcommand_output(proc)}"
        finally:
            self._close_subcommand_output(proc)
        # and that the check is not vacuous:
        proc = self._run_subcommand("--env=XPRA_BACKWARDS_COMPATIBLE=1 initenv")
        try:
            assert proc.returncode == 0, f"initenv failed with {proc.returncode}{self._subcommand_output(proc)}"
        finally:
            self._close_subcommand_output(proc)

    def test_encoding_option_loads_the_codecs_on_the_decode_thread(self):
        # `ensure_codecs_loaded()` waits for the decode thread, so the decode subsystem
        # has to be running before we get there - otherwise the wait is the full
        # `XPRA_CODEC_LOAD_TIMEOUT` and the codecs end up loaded on this thread instead
        order = []

        class FakeEncodings:
            @staticmethod
            def ensure_codecs_loaded() -> None:
                order.append("load the codecs")

            @staticmethod
            def get_encodings() -> tuple[str, ...]:
                return ("rgb24", "png")

        class FakeDecode:
            @staticmethod
            def run() -> None:
                order.append("start the decode thread")

        subsystems = {"encoding": FakeEncodings(), "decode": FakeDecode()}
        app = SimpleNamespace(get_subsystem=subsystems.get, client_toolkit=lambda: "test")
        self.assertEqual(handle_client_encoding_option(app, "png"), "png")
        self.assertEqual(order, ["start the decode thread", "load the codecs"])

    def test_auto_encoding_is_normalized_before_the_subsystems_read_it(self):
        # `Encodings.init` reads `opts.encoding` once, as the client is initialized,
        # so `auto` has to have become "no preference" by then - the validation below
        # cannot do it, it has to wait for the codecs
        self.assertEqual(normalize_client_encoding_option("auto"), "")
        self.assertEqual(normalize_client_encoding_option(""), "")
        self.assertEqual(normalize_client_encoding_option("png"), "png")
        # validation normalizes too: `record` mode validates before it initializes
        app = SimpleNamespace(get_subsystem=lambda _name: None, client_toolkit=lambda: "test")
        self.assertEqual(handle_client_encoding_option(app, "auto"), "")

    def test_unsupported_encoding_option_is_refused(self):
        subsystems = {
            "encoding": SimpleNamespace(ensure_codecs_loaded=noop, get_encodings=lambda: ("rgb24", )),
        }
        app = SimpleNamespace(get_subsystem=subsystems.get, client_toolkit=lambda: "test")
        # no `decode` subsystem to start: the encoding subsystem loads them itself
        with self.assertRaises(InitInfo):
            handle_client_encoding_option(app, "nosuchencoding")


class TestStopMultiple(unittest.TestCase):

    def run_multiple(self, expected: int, *exit_codes, mode: str = "stop", all_displays: bool = False):
        procs = []
        for exit_code in exit_codes:
            proc = Mock()
            proc.poll.return_value = proc.returncode = exit_code
            procs.append(proc)
        clock = [0.0]

        def sleep(delay: float) -> None:
            clock[0] += delay

        displays = [f":{10 + i}" for i in range(len(procs))]
        opts = SimpleNamespace(socket_dirs=[], socket_dir="")
        with patch("xpra.scripts.main.no_gtk"), \
             patch("xpra.scripts.main.Popen", side_effect=procs) as popen, \
             patch("xpra.scripts.main.monotonic", side_effect=lambda: clock[0]), \
             patch("xpra.scripts.main.time.sleep", side_effect=sleep) as mock_sleep, \
             patch("xpra.scripts.main.warn") as warn, \
             patch("xpra.scripts.main.DotXpra") as dotxpra, \
             patch("xpra.platform.paths.get_nodock_command", return_value=["xpra"]), \
             patch("sys.stdout", io.StringIO()):
            dotxpra.return_value.displays.return_value = displays
            args = ["all"] if all_displays else displays
            self.assertEqual(run_stopexit(mode, opts, args, []), expected)
        self.assertEqual(popen.call_count, len(procs))
        for proc in procs:
            proc.kill.assert_not_called()
            proc.terminate.assert_not_called()
        return mock_sleep, warn

    def test_all_complete(self):
        sleep, warn = self.run_multiple(ExitCode.OK, 0, 0)
        sleep.assert_not_called()
        warn.assert_not_called()

    def test_first_failure_is_returned(self):
        self.run_multiple(ExitCode.UNSUPPORTED, 0, ExitCode.UNSUPPORTED, ExitCode.CONNECTION_LOST)

    def test_exit_all_returns_failure(self):
        self.run_multiple(ExitCode.CONNECTION_LOST, 0, ExitCode.CONNECTION_LOST, mode="exit", all_displays=True)

    def test_timeout_lists_pending_displays(self):
        sleep, warn = self.run_multiple(ExitCode.TIMEOUT, 0, None, None)
        self.assertLess(sleep.call_count, 110)
        warn.assert_called_once()
        message = warn.call_args.args[0]
        self.assertIn(":11", message)
        self.assertIn(":12", message)
        self.assertNotIn(":10", message)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
