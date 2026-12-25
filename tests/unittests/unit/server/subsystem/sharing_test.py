#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.net.common import Packet
from xpra.net.control.common import ControlError
from xpra.server.subsystem import sharing


class SharingPacketTest(unittest.TestCase):

    def make_server(self, **kwargs):
        source = SimpleNamespace(counter=1, share=True, lock=False)
        other = SimpleNamespace(counter=2, share=True, lock=False)
        network = Mock()
        fake = SimpleNamespace(
            sharing=None, lock=None, network=network,
            server=SimpleNamespace(_server_sources={"p1": source, "p2": other}),
            get_server_source={"p1": source, "p2": other}.get,
        )
        fake.__dict__.update(kwargs)
        return fake, source

    def test_toggle(self) -> None:
        server, source = self.make_server()
        sharing.SharingServer._process_toggle(server, "p1", Packet("sharing-toggle", False))
        self.assertFalse(source.share)
        server.network.disconnect_client.assert_called_once()

    def test_toggle_refused(self) -> None:
        for value in (True, False):
            server, source = self.make_server(sharing=value)
            with patch.object(sharing, "log") as log:
                sharing.SharingServer._process_toggle(server, "p1", Packet("sharing-toggle", False))
            log.warn.assert_called()
            self.assertTrue(source.share)
            server.network.disconnect_client.assert_not_called()

    def test_lock(self) -> None:
        for value, expected in ((None, True), (True, False), (False, False)):
            server, source = self.make_server(lock=value)
            with patch.object(sharing, "log") as log:
                sharing.SharingServer._process_lock(server, "p1", Packet("sharing-lock", True))
            self.assertEqual(source.lock, expected)
            self.assertEqual(log.warn.called, value is not None)

    def make_control_server(self, **kwargs):
        settings = {}
        server, _ = self.make_server(setting_changed=settings.__setitem__, _sharing_clients=dict, **kwargs)
        return server, settings

    def test_set_lock(self) -> None:
        for arg, expected in (("no", False), ("yes", True), ("auto", None)):
            server, settings = self.make_control_server(lock=True)
            message = sharing.SharingServer.control_command_set_lock(server, arg)
            self.assertEqual(message, f"lock set to {arg}")
            self.assertEqual(server.lock, expected)
            # what the clients are told:
            self.assertEqual(settings, {"lock": expected is not False, "lock-toggle": expected is None})
        server, settings = self.make_control_server(lock=True)
        with self.assertRaises(ControlError):
            sharing.SharingServer.control_command_set_lock(server, "flase")
        self.assertIs(server.lock, True)
        self.assertEqual(settings, {})

    def test_set_sharing(self) -> None:
        for arg, expected in (("no", False), ("yes", True), ("auto", None)):
            for current in (None, False, True):
                server, settings = self.make_control_server(sharing=current)
                message = sharing.SharingServer.control_command_set_sharing(server, arg)
                self.assertEqual(message, f"sharing set to {arg}")
                self.assertEqual(server.sharing, expected)
                changed = {} if current is expected else {
                    "sharing": expected is not False,
                    "sharing-toggle": expected is None,
                }
                self.assertEqual(settings, changed)
        server, settings = self.make_control_server(sharing=False)
        with self.assertRaises(ControlError):
            sharing.SharingServer.control_command_set_sharing(server, "flase")
        self.assertIs(server.sharing, False)
        self.assertEqual(settings, {})

    def test_set_sharing_disconnects(self) -> None:
        # only `no` disconnects the other clients:
        for arg, count in (("no", 1), ("auto", 0)):
            server, _ = self.make_control_server(sharing=True)
            server._sharing_clients = lambda: {1: "p1", 2: "p2"}
            sharing.SharingServer.control_command_set_sharing(server, arg)
            self.assertEqual(server.network.disconnect_client.call_count, count)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
