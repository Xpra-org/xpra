#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch

from xpra.exit_codes import ExitCode
from xpra.util import signal_emitter
from xpra.wayland.server.subsystem.manager import WaylandManager, RENDERER_ATTEMPTS


class WaylandManagerSignalTest(unittest.TestCase):

    def emit_display_name(self, signal: str):
        # `SignalEmitter` checks the name on `connect()` as well as on `emit()`,
        # so a session which is working can still warn twice
        manager = WaylandManager()
        names = []
        with patch.object(signal_emitter, "log", wraps=signal_emitter.log) as log:
            manager.connect(signal, lambda _manager, name: names.append(name))
            manager.emit(signal, "wayland-9")
        return names, [call.args for call in log.warn.call_args_list]

    def test_display_name_is_declared(self):
        names, warnings = self.emit_display_name("display-name")
        self.assertEqual(names, ["wayland-9"])
        self.assertFalse(warnings, "the signal the manager emits should be declared")

    def test_an_undeclared_signal_still_warns(self):
        names, warnings = self.emit_display_name("display-nmae")
        self.assertEqual(names, ["wayland-9"])
        self.assertEqual(warnings, [
            ("Warning: %r is not a declared signal of %s", "display-nmae", "WaylandManager"),
        ] * 2)


class WaylandRendererTest(unittest.TestCase):

    def lose_renderer(self, failures: int):
        """ the GPU is reset, and the first attempts to use it again fail """
        server = Mock(_exit_code=ExitCode.OK)
        callbacks = []

        def schedule(callback) -> int:
            callbacks.append(callback)
            return len(callbacks)

        server.idle_add = schedule
        server.timeout_add = lambda _delay, callback: schedule(callback)
        manager = WaylandManager(server)
        manager.compositor = Mock()
        manager.compositor.recreate_renderer.side_effect = [RuntimeError("test")] * failures + [None]
        for _ in range(3):
            manager.renderer_lost()
        # must not be called from the event handler:
        manager.compositor.recreate_renderer.assert_not_called()
        with patch("xpra.wayland.server.subsystem.manager.log"):
            for callback in callbacks:
                # each frame reports it again:
                manager.renderer_lost()
                self.assertFalse(callback())
        return server, manager

    def test_the_renderer_is_replaced(self):
        for failures in range(RENDERER_ATTEMPTS):
            with self.subTest(failures=failures):
                server, manager = self.lose_renderer(failures)
                self.assertEqual(manager.compositor.recreate_renderer.call_count, failures + 1)
                server.clean_quit.assert_not_called()

    def test_the_server_exits_without_a_renderer(self):
        server, manager = self.lose_renderer(RENDERER_ATTEMPTS)
        self.assertEqual(manager.compositor.recreate_renderer.call_count, RENDERER_ATTEMPTS)
        server.clean_quit.assert_called_once_with()
        self.assertEqual(server._exit_code, ExitCode.FAILURE)

    def test_cleanup_cancels_the_timer(self):
        server = Mock(idle_add=lambda _callback: 7)
        manager = WaylandManager(server)
        manager.compositor = Mock()
        with patch("xpra.wayland.server.subsystem.manager.log"):
            manager.renderer_lost()
        manager.cleanup()
        server.source_remove.assert_called_once_with(7)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
