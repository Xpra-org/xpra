#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace

from xpra.net.control.common import ControlCode, process_control_command


class ControlCommandErrorsTest(unittest.TestCase):
    """
    Invalid arguments must be reported using a useful message, and without a backtrace.
    """

    def setUp(self):
        self.commands = {}
        control = SimpleNamespace(add_control_command=self.commands.__setitem__)
        self.server = SimpleNamespace(
            readonly=False, subsystems={"control": control}, _server_sources={},
            setting_changed=lambda *_args: None, connect=lambda *_args: None,
        )
        self.server.get_subsystem = self.server.subsystems.get
        self.protocol = SimpleNamespace(_conn=SimpleNamespace(options={"control": "yes"}))

    def run_command(self, *args) -> tuple:
        return process_control_command(self.protocol, self.commands, *args)

    def check_error(self, expected: str, *args) -> None:
        with self.subTest(args=args), self.assertLogs("xpra.net.control.common", level="ERROR") as logs:
            code, message = self.run_command(*args)
            self.assertEqual(code, ControlCode.FAILED)
            self.assertIn(expected, message)
            self.assertFalse(any(record.exc_info for record in logs.records), "found a backtrace")

    def test_window(self):
        from xpra.server.subsystem.window import WindowServer
        WindowServer(self.server).add_window_control_commands()
        for command in ("map", "unmap"):
            self.check_error("window 0x64 not found", command, "100")
        for command in ("focus", "map", "unmap"):
            self.check_error("not enough arguments", command)
        self.check_error("not enough arguments", "encoding", "add")
        for value, expected in (("3:2", "cannot upscale"), ("0", "must be positive"), ("foo", "foo")):
            self.check_error(expected, "scaling", value)
        self.check_error("invalid property type 'bool', must be one of: int, float",
                         "client-property", "1", "uuid", "name", "value", "bool")
        self.check_error("abc", "client-property", "1", "uuid", "name", "abc", "int")
        self.assertEqual(self.run_command("client-property", "1", "uuid", "name", "10", "int")[0], ControlCode.OK)

    def test_clipboard(self):
        from xpra.server.subsystem.clipboard import ClipboardManager
        clipboard = ClipboardManager(self.server)
        clipboard.add_clipboard_control_commands()
        clipboard.enabled = False
        self.check_error("clipboard sharing is disabled", "clipboard-direction", "both")
        self.check_error("clipboard sharing is disabled", "clipboard-limits", "1", "1")
        clipboard.enabled = True
        clipboard.helper = SimpleNamespace(set_direction=lambda *_args: None, set_limits=lambda *_args: None)
        self.check_error("invalid direction", "clipboard-direction", "sideways")
        for args in (("clipboard-direction", "both"), ("clipboard-limits", "1", "1")):
            self.assertEqual(self.run_command(*args)[0], ControlCode.OK)

    def test_start_env(self):
        from xpra.server.subsystem.command import ChildCommandServer
        command = ChildCommandServer(self.server)
        command.start_new_commands = True
        command.args_control("start-env", "start-env", min_args=1, max_args=3)
        self.check_error("name must be specified", "start-env", "set")
        self.check_error("the value for 'FOO' must be specified", "start-env", "set", "FOO")
        self.check_error("no value expected", "start-env", "unset", "FOO", "BAR")
        self.check_error("too many arguments", "start-env", "set", "FOO", "BAR", "BAZ")
        self.assertEqual(self.run_command("start-env", "set", "FOO", "BAR"), (ControlCode.OK, "FOO=BAR"))
        self.assertEqual(self.run_command("start-env", "unset", "FOO"), (ControlCode.OK, "FOO unset"))

    def test_audio_output(self):
        from xpra.server.source.audio import AudioConnection
        from xpra.server.source.avsync import AVSyncConnection
        from xpra.server.subsystem.audio import AudioServer
        audio = AudioConnection()
        audio.audio_source = None
        avsync = AVSyncConnection()
        avsync.av_sync = False
        avsync.audio_control = lambda action, *args: AudioConnection.audio_control(avsync, action, *args)
        self.server._server_sources = {1: SimpleNamespace(), 2: audio, 3: avsync}
        AudioServer(self.server).add_audio_control_commands()
        code, message = self.run_command("audio-output", "fadeout")
        self.assertEqual(code, ControlCode.OK)
        # one client without audio must not prevent the others from being processed:
        self.assertIn("audio is not enabled for this connection", message)
        self.assertIn("no active audio capture", message)
        for action in ("sync", "av-sync-delta"):
            code, message = self.run_command("audio-output", action, "10")
            self.assertEqual(code, ControlCode.OK)
            self.assertIn("av-sync is not enabled", message)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
