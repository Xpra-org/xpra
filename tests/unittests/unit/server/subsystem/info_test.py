#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.client.base import clientinfo
from xpra.server.subsystem.command import ChildCommandServer
from xpra.server.subsystem.info import get_server_exec_info

ARGV = [
    "xpra", "start", ":10", "--quality=10",
    "--bind-tcp=0.0.0.0:10000,auth=password,value=hunter2",
    "--bind-ssl=0.0.0.0:10001,auth=password(value=hunter2)",
    "--bind-ws=0.0.0.0:10002,encryption=AES,keydata=hunter2",
    "--tcp-auth=otp,secret=hunter2",
    "--ssl-key-password=hunter2",
    "--env=XPRA_PASSWORD=hunter2",
    "--register=tcp://bob:hunter2@proxy:10000/",
]


class InfoTest(unittest.TestCase):

    def check_argv(self, argv) -> None:
        self.assertEqual(len(argv), len(ARGV))
        self.assertEqual(list(argv[:4]), ARGV[:4])
        for arg in argv:
            self.assertNotIn("hunter2", arg)

    def test_server_argv(self) -> None:
        with patch("sys.argv", ARGV):
            self.check_argv(get_server_exec_info()["argv"])

    def test_command_env(self) -> None:
        command = ChildCommandServer(Mock())
        command.source_env = {"API_TOKEN": "hunter2", "LANG": "C"}
        command.start_env = {"SSHPASS": "hunter2", "NAME": "value"}
        info = command.get_info(None)["command"]
        self.assertEqual(info["source-env"], {"API_TOKEN": "*****", "LANG": "C"})
        self.assertEqual(info["start-env"], {"SSHPASS": "*****", "NAME": "value"})
        # the commands still get the real values:
        env = command.get_child_env()
        self.assertEqual((env["API_TOKEN"], env["SSHPASS"]), ("hunter2", "hunter2"))

    def test_client_argv(self) -> None:
        info = clientinfo.ClientInfo()
        info.client = SimpleNamespace(get_version_info=dict)
        with patch("sys.argv", ARGV), patch.object(clientinfo, "FULL_INFO", 2):
            self.check_argv(info.get_caps()["argv"])


def main():
    unittest.main()


if __name__ == "__main__":
    main()
