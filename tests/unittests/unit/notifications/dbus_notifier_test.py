#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import ANY, Mock, patch

from dbus.exceptions import DBusException

from xpra.notifications.dbus_notifier import DBUS_Notifier


class DBUSNotifierTest(unittest.TestCase):

    def test_notify_error_retries_on_new_connection(self):
        original = Mock()
        reconnected = Mock()
        for interface in (original, reconnected):
            interface.GetServerInformation.return_value = ("test service",)
            interface.GetCapabilities.return_value = ()

        with patch("dbus.SessionBus"), patch("dbus.Interface", side_effect=(original, reconnected)):
            notifier = DBUS_Notifier()
            notifier.show_notify("", None, 1, "app", 0, "", "summary", "body", (), {}, 1000, None)
            original.Notify.assert_called_once()
            args, kwargs = original.Notify.call_args
            error_handler = kwargs["error_handler"]
            error_handler(DBusException("gone", name="org.freedesktop.DBus.Error.ServiceUnknown"))

        self.assertIs(notifier.dbusnotify, reconnected)
        original.Notify.assert_called_once()
        reconnected.Notify.assert_called_once_with(*args, reply_handler=ANY, error_handler=error_handler)


if __name__ == "__main__":
    unittest.main()
