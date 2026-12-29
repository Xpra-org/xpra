#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import unittest
from subprocess import run
from tempfile import TemporaryDirectory
from unittest.mock import patch

from xpra.os_util import POSIX, OSX

# stands in for the `xpra` and `auth_dialog` scripts:
SCRIPT = """
import os, sys
with open(os.environ["TEST_OUTPUT"], "a") as f:
    f.write(f"{sys.flags.isolated} {sys.argv[1:3]}\\n")
for arg in sys.argv:
    if arg.startswith("--displayfd="):
        os.write(int(arg.split("=", 1)[1]), b"100\\n")
"""

PREAMBLE = """
import os, sys
sys.path[:] = os.environ["TEST_PATH"].split(os.pathsep)
from unittest.mock import Mock, patch
from xpra.scripts import clients, proxy
from xpra.scripts.parsing import make_defaults_struct
script = os.environ["TEST_SCRIPT"]
opts = make_defaults_struct()
"""

RECONNECT = "clients.exec_reconnect(script, [script, 'attach', ':100'])"

ATTACH_ALL = """
procs = []
popen = clients.Popen
def Popen(*args, **kwargs):
    procs.append(popen(*args, **kwargs))
with patch("xpra.platform.dotxpra.DotXpra") as dotxpra, patch.object(clients, "Popen", Popen):
    dotxpra.return_value.displays.return_value = [":100"]
    clients.run_client(script, [script, "attach", "all"], opts, ["all"], "attach")
for proc in procs:
    proc.communicate()
"""

START_SERVER = """
with patch.object(proxy, "identify_new_socket", return_value=("/fake/socket", ":100")), \\
        patch.object(proxy, "get_start_server_args", return_value=[]):
    proc = proxy.start_server_subprocess(script, [":100"], "seamless", opts)[0]
    proc.wait()
"""

START_COMMAND = """
opts.start = ["xterm"]
opts.start_child = []
defaults = make_defaults_struct()
defaults.start = defaults.start_child = []
assert not proxy.start_commands_on_existing(script, ":100", opts, defaults)
"""

AUTH_DIALOG = """
from xpra.auth import exec as auth_exec
from xpra.util.objects import typedict
with patch.object(auth_exec, "get_default_auth_dialog", return_value=script):
    auth = auth_exec.Authenticator(connection="test", timeout=0, username="test")
    assert auth.default_authenticate_check(typedict())
"""


@unittest.skipUnless(POSIX and not OSX, "requires python scripts")
class IsolatedTest(unittest.TestCase):

    def setUp(self):
        tmpdir = TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self.tmpdir = tmpdir.name
        self.script = self.make_script("xpra", f"#!{sys.executable}\n{SCRIPT}")

    def make_script(self, name: str, contents: str) -> str:
        path = os.path.join(self.tmpdir, name)
        with open(path, "w", encoding="utf8") as f:
            f.write(contents)
        os.chmod(path, 0o700)
        return path

    def test_launches(self):
        output = os.path.join(self.tmpdir, "output")
        env = dict(os.environ, TEST_OUTPUT=output, TEST_SCRIPT=self.script, TEST_PATH=os.pathsep.join(sys.path))
        for name, code, args in (
            ("reconnect", RECONNECT, "['attach', ':100']"),
            ("attach all", ATTACH_ALL, "['attach', ':100']"),
            ("start server", START_SERVER, "['seamless', ':100']"),
            ("start command", START_COMMAND, "['control', ':100']"),
            ("auth dialog", AUTH_DIALOG, "['Connection request from test', '0']"),
        ):
            for isolated in (0, 1):
                with self.subTest(name=name, isolated=isolated):
                    with open(output, "w", encoding="utf8"):
                        """ start with an empty file """
                    r = run([sys.executable] + ["-I"] * isolated + ["-c", PREAMBLE + code],
                            env=env, capture_output=True, text=True, timeout=60)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    with open(output, encoding="utf8") as f:
                        self.assertEqual(f.read(), f"{isolated} {args}\n", r.stderr)

    def test_script_command(self):
        from xpra.platform.paths import get_script_command
        # we are not isolated, always execute the script directly (required by the SELinux policy):
        with patch("xpra.platform.paths.get_python_flags", return_value=[]):
            self.assertEqual(get_script_command(self.script), [self.script])
            self.assertEqual(get_script_command("xpra"), ["xpra"])
        with patch("xpra.platform.paths.get_python_flags", return_value=["-I"]), \
                patch.dict(os.environ, {"PATH": self.tmpdir}):
            for contents, prefix in (
                ("#!/usr/bin/env python3\n", True),
                ("#!/usr/bin/python3 -sP\n", True),
                ("#!/usr/bin/python3 -I\n", False),
                ("#!/usr/bin/python3 -sI\n", False),
                ("#!/usr/bin/env -S python3 -I\n", False),
                ("#!/bin/sh\n", False),
                ("\x7fELF python", False),
                ("", False),
            ):
                with self.subTest(contents=contents):
                    script = self.make_script("xpra", contents)
                    python = [sys.executable, "-I"] if prefix else []
                    self.assertEqual(get_script_command(script), python + [script])
                    self.assertEqual(get_script_command("xpra"), python + [script] if prefix else ["xpra"])
            self.assertEqual(get_script_command("/nonexistent/xpra"), ["/nonexistent/xpra"])
        # only use the interpreter if the shebang is missing some of our flags:
        for flags, shebang, prefix in (
            (["-s", "-P"], "#!/usr/bin/python3 -sP\n", False),
            (["-s", "-P"], "#!/usr/bin/python3 -I\n", False),
            (["-s"], "#!/usr/bin/python3 -sP\n", False),
            (["-s", "-P"], "#!/usr/bin/python3 -s\n", True),
            (["-s", "-P"], "#!/usr/bin/env python3\n", True),
            (["-s"], "#!/usr/bin/env -S python3\n", True),
        ):
            with self.subTest(flags=flags, shebang=shebang), \
                    patch("xpra.platform.paths.get_python_flags", return_value=flags):
                script = self.make_script("xpra", shebang)
                python = [sys.executable] + flags if prefix else []
                self.assertEqual(get_script_command(script), python + [script])


def main():
    unittest.main()


if __name__ == '__main__':
    main()
