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
from unittest.mock import Mock, patch

from xpra.os_util import POSIX, OSX

# stands in for the `xpra` script started by `_proxy_start`,
# which daemonizes and only writes the display number to `--displayfd` once the server is ready:
FAKE_SERVER = """
import os, sys
fd = int([arg for arg in sys.argv if arg.startswith("--displayfd=")][0].split("=", 1)[1])
if os.environ.get("FAKE_SERVER_FAIL"):
    sys.exit(0)
if group_file := os.environ.get("FAKE_SERVER_GROUP_FILE"):
    with open(group_file, "w", encoding="ascii") as f:
        f.write(f"{os.getpid()} {os.getpgrp()}")
os.write(fd, os.environ.get("FAKE_SERVER_DISPLAY", "100").encode() + b"\\n")
"""


@unittest.skipUnless(POSIX and not OSX, "displayfd is only used on Linux and similar")
class TestStartServerSubprocess(unittest.TestCase):

    def setUp(self):
        fd, self.script = tempfile.mkstemp(suffix=".py")
        with os.fdopen(fd, "w") as f:
            f.write(f"#!{sys.executable}\n{FAKE_SERVER}")
        os.chmod(self.script, 0o700)
        self.addCleanup(os.unlink, self.script)

    @staticmethod
    def make_opts():
        from xpra.scripts.parsing import make_defaults_struct
        opts = make_defaults_struct()
        opts.socket_dirs = [tempfile.gettempdir()]
        return opts

    def start(self, args, env=None):
        from xpra.scripts import proxy
        found = []

        def identify_new_socket(proc, dotxpra, existing, matching_display, *_args):
            found.append(matching_display)
            return "/fake/socket", matching_display
        with patch.object(proxy, "identify_new_socket", side_effect=identify_new_socket), \
                patch.object(proxy, "get_start_server_args", return_value=[]):
            proxy.start_server_subprocess(self.script, args, "seamless", self.make_opts(),
                                          env=dict(os.environ, **(env or {})))
        return found

    def test_display_from_displayfd(self):
        self.assertEqual(self.start([], {"FAKE_SERVER_DISPLAY": "42"}), [":42"])

    def test_proxy_displayfd_timeout(self):
        from xpra.platform.displayfd import read_displayfd
        from xpra.scripts.proxy import PROXY_DISPLAYFD_TIMEOUT

        with patch("xpra.platform.displayfd.read_displayfd", wraps=read_displayfd) as read:
            self.start([], {"FAKE_SERVER_DISPLAY": "42"})
        self.assertEqual(read.call_args.kwargs["timeout"], PROXY_DISPLAYFD_TIMEOUT)

    def test_server_has_own_process_group(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            group_file = os.path.join(tmpdir, "group")
            self.start([], {"FAKE_SERVER_GROUP_FILE": group_file})
            with open(group_file, encoding="ascii") as f:
                pid, pgid = map(int, f.read().split())
            self.assertEqual(pgid, pid)

    def test_explicit_display(self):
        # the display we asked for is the one we look for, whatever the server writes:
        self.assertEqual(self.start([":100"], {"FAKE_SERVER_DISPLAY": "100"}), [":100"])

    def test_fails_fast(self):
        from xpra.config import InitExit
        for args in ([], [":100"]):
            start = time.monotonic()
            with self.assertRaises(InitExit):
                self.start(args, {"FAKE_SERVER_FAIL": "1"})
            # not `PROXY_DISPLAYFD_TIMEOUT`:
            self.assertLess(time.monotonic() - start, 10, f"failure detected too slowly with {args=}")

    def test_rejects_option_display(self):
        from xpra.config import InitException
        from xpra.scripts import proxy
        for display in ("--source=/tmp/x.sh", "--log-file=/etc/passwd", "-d", ":10\n--source=x"):
            with patch.object(proxy, "Popen") as popen:
                with self.assertRaises(InitException, msg=f"{display=}"):
                    self.start([display])
                popen.assert_not_called()

    def test_root_start_uses_root_defaults_and_disables_system_daemons(self):
        from xpra.scripts import proxy
        opts = self.make_opts()
        opts.min_port = 0
        process = Mock(pid=1234)
        with (
            patch.object(proxy, "getuid", return_value=0),
            patch.object(proxy, "get_start_server_args", return_value=[]) as args,
            patch("xpra.platform.dotxpra.DotXpra") as dotxpra,
            patch.object(proxy, "Popen", return_value=process) as popen,
            patch.object(proxy, "add_process"),
            patch.object(proxy, "identify_new_socket", return_value=("/tmp/socket", ":77")),
            patch("xpra.platform.displayfd.read_displayfd", return_value=b"77\n"),
        ):
            dotxpra.return_value.socket_paths.return_value = ()
            proxy.start_server_subprocess(self.script, [":77"], "seamless", opts,
                                          "user", 1000, 1000, {"XPRA_SYSTEM_DBUS": "1", "XPRA_SYSTEM_CUPS": "1"})
        args.assert_called_once_with(opts, 0, 0)
        cmd = popen.call_args.args[0]
        self.assertIn("--uid=1000", cmd)
        self.assertIn("--gid=1000", cmd)
        self.assertIn("--min-port=1024", cmd)
        self.assertEqual(popen.call_args.kwargs["env"]["XPRA_SYSTEM_DBUS"], "0")
        self.assertEqual(popen.call_args.kwargs["env"]["XPRA_SYSTEM_CUPS"], "0")


class TestValidateDisplayArg(unittest.TestCase):

    def test_valid(self):
        from xpra.scripts.proxy import validate_display_arg
        for display in ("", ":0", "10", ":0.0", ":1,DP-2", ":0,windows=Firefox/xterm", ":0,plug=HDMI 1",
                        ":0,geometry=0x0+1920+1080", "Main", "wayland-1"):
            validate_display_arg(display)

    def test_invalid(self):
        from xpra.config import InitException
        from xpra.scripts.proxy import validate_display_arg
        for display in ("--source=/tmp/x.sh", "-d", "--", " :0", ":0 ", ":", ":0:1", "../x", "/etc/passwd",
                        ":0\n--source=x", ":0,plug=a\nb", ":0,a\x00b", "0x", ":-1", "S\t1"):
            with self.assertRaises(InitException, msg=f"{display=}"):
                validate_display_arg(display)


class TestStartOnExisting(unittest.TestCase):

    def run_start(self, start=(), start_child=(), returncode=0, default_start=(), display_name=":100"):
        from subprocess import CompletedProcess
        from xpra.scripts import proxy
        opts = TestStartServerSubprocess.make_opts()
        defaults = TestStartServerSubprocess.make_opts()
        opts.start = list(default_start) + list(start)
        opts.start_child = list(start_child)
        defaults.start = list(default_start)
        defaults.start_child = []
        output = b"new command started with pid=1\n" if not returncode else (
            b"2026-10-28 00:57:53,082 server returned error code 127\n"
            b"2026-10-28 00:57:53,082   failed to start new child command 'nosuchcommand'\n"
        )
        result = CompletedProcess([], returncode, b"", output)
        with patch("subprocess.run", return_value=result) as run, \
                patch.object(proxy, "stderr_print") as stderr_print:
            self.failed = proxy.start_commands_on_existing("/usr/bin/xpra", display_name, opts, defaults)
        self.stderr = [c.args[0] for c in stderr_print.call_args_list]
        return run

    def test_commands(self):
        run = self.run_start(start=["xterm -T 'a title'"], start_child=["xclock"], default_start=["ibus-daemon"])
        cmds = [c.args[0] for c in run.call_args_list]
        # the defaults from the config files are not started again:
        self.assertEqual(cmds, [
            ["/usr/bin/xpra", "control", ":100", "start", "--", "xterm", "-T", "a title"],
            ["/usr/bin/xpra", "control", ":100", "start-child", "--", "xclock"],
        ])
        for c in run.call_args_list:
            # our stdout is the connection to the client:
            self.assertTrue(c.kwargs.get("capture_output"))
            self.assertNotIn("stdout", c.kwargs)

    def test_nothing_to_start(self):
        run = self.run_start(default_start=["ibus-daemon"])
        run.assert_not_called()

    def test_success_is_quiet(self):
        self.run_start(start=["xterm"])
        self.assertEqual(self.failed, [])
        # our stderr is shown to the user, the control command's output is not needed there:
        self.assertEqual(self.stderr, [])

    def test_failure_is_a_warning(self):
        # all the commands are tried, and the client still connects to the session:
        run = self.run_start(start=["nosuchcommand", "xterm"], returncode=1)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(self.failed, ["nosuchcommand", "xterm"])
        warnings = [line for line in self.stderr if line.startswith("Warning:")]
        self.assertEqual(len(warnings), 2)
        self.assertTrue(warnings[0].startswith("Warning: failed to start 'nosuchcommand' on display :100"))
        # with the colon, even when the display was given without it, ie: `wsl://Ubuntu/100`:
        self.run_start(start=["nosuchcommand"], returncode=1, display_name="100")
        self.assertTrue(self.stderr[0].startswith("Warning: failed to start 'nosuchcommand' on display :100:"))
        # with the reason, indented and without the timestamps:
        self.assertIn(" failed to start new child command 'nosuchcommand'", self.stderr)


class TestProxyStartedClient(unittest.TestCase):

    def make_client(self, show_display: bool):
        from xpra.client.base import command
        client = command.ProxyStartedClient(TestStartServerSubprocess.make_opts(), show_display=show_display)
        client.hello_extra |= {"connect": False}
        return command, client

    def test_identifies_without_detaching(self):
        _, client = self.make_client(False)
        # a `detach` request would disconnect the clients already attached to the session:
        self.assertEqual(client.hello_extra.get("request"), "id")

    def test_shows_chosen_display(self):
        from xpra.exit_codes import ExitCode
        from xpra.util.objects import typedict
        for show_display, expected in ((True, ["session available on display :101"]), (False, [])):
            command, client = self.make_client(show_display)
            with patch.object(command, "log") as log, patch.object(client, "quit") as quit_fn:
                client.do_command(typedict({"display": ":101"}))
            self.assertEqual([c.args[0] for c in log.info.call_args_list], expected)
            quit_fn.assert_called_once_with(ExitCode.OK)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
