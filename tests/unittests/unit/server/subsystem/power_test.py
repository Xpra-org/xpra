#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from unittest.mock import Mock, patch

from xpra.server.subsystem.power import PowerEventServer

from unit.server.subsystem.servermixintest_util import FakeServerBase


class PowerEventServerTest(unittest.TestCase):

    def setUp(self):
        self.server = FakeServerBase()
        self.server.server_event = Mock()
        self.server.get_sources_by_type = lambda *_args: ()
        self.power = PowerEventServer(self.server)

    def test_server_events(self):
        handlers = {}
        with patch("xpra.server.subsystem.power.add_handler", handlers.__setitem__):
            self.power.setup()
        for event in ("suspend", "resume"):
            with self.subTest(event=event):
                self.server.server_event.reset_mock()
                handlers[event]()
                self.server.server_event.assert_called_once_with(event)

    def test_suspend_event_without_notifications(self):
        # the server event must be sent even if the notification module is missing:
        with patch.dict(sys.modules, {"xpra.server.source.notification": None}):
            self.power.suspend_event()
        self.server.server_event.assert_called_once_with("suspend")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
