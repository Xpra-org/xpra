#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock

from xpra.net.common import Packet
from xpra.net.control.common import ControlError
from xpra.server.subsystem.sharing import SharingServer
from xpra.server.subsystem.settings import SettingsServer
from xpra.server.subsystem.stub import StubSubsystem
from unit.server.subsystem.servermixintest_util import FakeServerBase


class FakeSource:

    def __init__(self, uuid: str):
        self.uuid = uuid
        self.settings = []
        self.client_readonly = False
        self.enforced_readonly = False

    def send_setting_change(self, setting: str, value) -> None:
        self.settings.append((setting, value))

    def server_enforced_readonly(self) -> bool:
        return self.enforced_readonly

    def effective_readonly(self) -> bool:
        return self.enforced_readonly or self.client_readonly

    def set_client_readonly(self, readonly: bool) -> None:
        self.client_readonly = readonly

    def requires_sharing(self) -> bool:
        return True


class FakeServer(FakeServerBase):
    """ stands in for the source lookups `ServerCore` delegates to `client-session` """

    def __init__(self):
        super().__init__()
        self.sources: dict = {}
        self._server_sources = self.sources

    def get_server_source(self, proto):
        return self.sources.get(proto)

    def get_sources_by_type(self, atype=object, exclude=None):
        return tuple(
            ss for ss in self.sources.values()
            if isinstance(ss, atype) and (exclude is None or ss.uuid != exclude.uuid)
        )


class SettingsTest(unittest.TestCase):

    def setUp(self) -> None:
        self.server = FakeServer()
        self.settings = SettingsServer(self.server)
        self.server.subsystems[self.settings.PREFIX] = self.settings

    def test_add_client_setting(self) -> None:
        proto = object()
        source = FakeSource("one")
        self.server.sources[proto] = source
        applied = []
        # subsystems add their own settings to the allow-list via the stub helper:
        subsystem = StubSubsystem(self.server)
        subsystem.add_client_setting("xsettings", "get_dict", lambda ss, value: applied.append((ss, value)))
        settings = {"resource-manager": "Xft.dpi:\t96\n"}
        self.settings._process_change(proto, Packet("setting-change", "xsettings", settings))
        self.assertEqual(applied, [(source, settings)])

    def test_setting_change(self) -> None:
        proto1 = object()
        proto2 = object()
        source1 = FakeSource("one")
        source2 = FakeSource("two")
        self.server.sources.update({proto1: source1, proto2: source2})

        # `readonly` is broadcast per-client, as each one enforces it differently:
        source1.enforced_readonly = True
        source2.enforced_readonly = False
        self.settings.setting_changed("readonly", True)
        self.assertEqual(source1.settings, [("readonly", True)])
        self.assertEqual(source2.settings, [("readonly", False)])
        # any other setting is broadcast as-is:
        self.settings.setting_changed("session_name", "test")
        self.assertEqual(source1.settings[-1], ("session_name", "test"))
        self.assertEqual(source2.settings[-1], ("session_name", "test"))

        self.settings._process_change(proto1, Packet("setting-change", "readonly", True))
        self.assertTrue(source1.client_readonly)
        self.assertFalse(source2.client_readonly)
        # settings not in the allow-list are ignored:
        self.settings._process_change(proto2, Packet("setting-change", "session_name", "hacked"))
        self.assertFalse(source2.client_readonly)
        # unknown protocols are ignored:
        self.settings._process_change(object(), Packet("setting-change", "readonly", True))
        # legacy packet:
        self.settings._process_readonly_toggled(proto2, Packet("readonly-toggled", True))
        self.assertTrue(source2.client_readonly)

    def test_set_lock_broadcasts_parsed_value(self) -> None:
        source = FakeSource("one")
        self.server.sources[object()] = source
        self.server.setting_changed = self.settings.setting_changed
        sharing = SharingServer(self.server)

        for arg, expected in (("no", False), ("yes", True), ("auto", None)):
            with self.subTest(arg=arg):
                source.settings.clear()
                self.assertEqual(sharing.control_command_set_lock(arg), f"lock set to {arg}")
                self.assertIs(sharing.lock, expected)
                self.assertEqual(source.settings, [("lock", expected is not False), ("lock-toggle", expected is None)])

        source.settings.clear()
        sharing.lock = True
        with self.assertRaises(ControlError):
            sharing.control_command_set_lock("flase")
        self.assertIs(sharing.lock, True)
        self.assertEqual(source.settings, [])

    def test_set_sharing_reports_parsed_value(self) -> None:
        source = FakeSource("one")
        self.server.sources[object()] = source
        self.server.setting_changed = self.settings.setting_changed

        for arg, expected in (("no", False), ("yes", True), ("auto", None)):
            for current in (None, False, True):
                with self.subTest(arg=arg, current=current):
                    source.settings.clear()
                    sharing = SharingServer(self.server)
                    sharing.sharing = current
                    self.assertEqual(sharing.control_command_set_sharing(arg), f"sharing set to {arg}")
                    self.assertIs(sharing.sharing, expected)
                    changed = [] if current is expected else [
                        ("sharing", expected is not False), ("sharing-toggle", expected is None),
                    ]
                    self.assertEqual(source.settings, changed)

        source.settings.clear()
        sharing.sharing = False
        with self.assertRaises(ControlError):
            sharing.control_command_set_sharing("flase")
        self.assertIs(sharing.sharing, False)
        self.assertEqual(source.settings, [])

    def test_set_sharing_disconnects(self) -> None:
        self.server.disconnect_client = Mock()
        source1, source2 = FakeSource("one"), FakeSource("two")
        source1.counter, source2.counter = 1, 2
        self.server.sources.update({1: source1, 2: source2})
        self.server.setting_changed = self.settings.setting_changed
        for arg, count in (("no", 1), ("auto", 0)):
            with self.subTest(arg=arg):
                self.server.disconnect_client.reset_mock()
                sharing = SharingServer(self.server)
                sharing.sharing = True
                sharing.control_command_set_sharing(arg)
                self.assertEqual(self.server.disconnect_client.call_count, count)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
