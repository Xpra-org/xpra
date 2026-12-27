#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 kogeler
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch

from xpra.util.objects import make_instance

with patch("xpra.os_util.gi_import", return_value=Mock()):
    from xpra.client.gtk3 import notifier


class GINotifierTest(unittest.TestCase):

    def make(self, *server_info):
        fallback = Mock()
        with patch.object(notifier, "Notify") as notify:
            notify.get_server_info.return_value = server_info
            return make_instance((notifier.GI_Notifier_factory, fallback)), fallback, notify

    def test_without_a_service_the_next_notifier_is_used(self):
        instance, fallback, notify = self.make(False, None, None, None, None)
        self.assertIs(instance, fallback.return_value)
        notify.uninit.assert_called_once_with()

    def test_with_a_service(self):
        instance, fallback, notify = self.make(True, "server", "vendor", "1", "1.2")
        self.assertIsInstance(instance, notifier.GINotifier)
        fallback.assert_not_called()
        notify.uninit.assert_not_called()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
