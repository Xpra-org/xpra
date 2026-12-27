#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import time
import unittest
from unittest.mock import Mock

from xpra.util.objects import AdHocStruct
from xpra.os_util import WIN32, OSX
from xpra.util.env import OSEnvContext

from unit.test_util import silence_info
from unit.server.subsystem.servermixintest_util import ServerMixinTest


class NotificationForwarderMixinTest(ServerMixinTest):

    def test_notification(self):
        with OSEnvContext():
            #remove any existing dbus environment so we don't pollute it:
            for k in tuple(os.environ.keys()):
                if k.startswith("DBUS"):
                    del os.environ[k]
            #start a dbus server:
            from xpra.server.dbus.start import start_dbus
            dbus_pid, dbus_env = start_dbus("dbus-launch --sh-syntax --close-stderr")
            try:
                if dbus_env:
                    os.environ.update(dbus_env)

                from xpra.server.subsystem import notification
                opts = AdHocStruct()
                opts.notifications = "yes"
                with silence_info(notification):
                    self._test_mixin_class(notification.NotificationForwarder, opts)
                self.verify_packet_error(("notification-close", 1, "test", "hello"))
                self.verify_packet_error(("notification-action", 1))
                self.handle_packet(("notification-status", False))
                self.mixin.cleanup()
                time.sleep(0.1)
            finally:
                if dbus_pid:
                    import signal
                    os.kill(dbus_pid, signal.SIGINT)

    def test_initial_data_without_notifications(self):
        from xpra.server.subsystem.notification import NotificationForwarder
        from xpra.server.source.notification import NotificationConnection
        # clients with notifications disabled do not have the `NotificationConnection` mixin:
        NotificationForwarder.send_initial_data(None, object())
        sent = []
        ss = NotificationConnection.__new__(NotificationConnection)
        ss.send_pending_notifications = lambda: sent.append(True)
        NotificationForwarder.send_initial_data(None, ss)
        self.assertEqual(sent, [True])

    def test_action_key(self):
        from xpra.net.common import Packet
        from xpra.dbus.notifications import DBUSNotificationsForwarder
        from xpra.server.subsystem.notification import NotificationForwarder, MAX_ACTION_KEY
        # a forwarder that is not registered on any bus:
        forwarder = object.__new__(DBUSNotificationsForwarder)
        forwarder.active_notifications = {}
        forwarder.notify_callback = None
        forwarder.counter = 0
        invoked = []
        forwarder.ActionInvoked = lambda nid, key: invoked.append((nid, key))
        forwarder.NotificationClosed = lambda nid, reason: None
        nid = forwarder.Notify("app", 0, "", "summary", "body", ["reply", "Reply", "default", "Open"], {}, 1000)

        source = AdHocStruct()
        source.notification_callbacks = {}
        source.user_event = lambda *_args: None
        server = AdHocStruct()
        server.get_server_source = lambda _proto: source
        nf = NotificationForwarder(server)
        nf.enabled = True
        nf.forwarder = forwarder

        def action(key: str, action_nid=nid) -> bool:
            invoked.clear()
            nf._process_action(None, Packet("notification-action", action_nid, key))
            return invoked == [(action_nid, key)]

        self.assertTrue(action("reply"))
        self.assertTrue(action("default"))
        # not offered by the application:
        self.assertFalse(action("Reply"))
        self.assertFalse(action("delete"))
        self.assertFalse(action("reply", nid + 1))
        # not something an application would offer:
        self.assertFalse(action("x" * (MAX_ACTION_KEY + 1)))
        self.assertFalse(action("reply\x00"))
        self.assertFalse(action("re\u202eply"))
        # no longer active:
        forwarder.notification_closed(nid, 2)
        self.assertFalse(action("reply"))

    def test_readonly(self):
        from xpra.net.common import Packet
        from xpra.server.subsystem.notification import NotificationForwarder
        source = AdHocStruct()
        source.readonly = True
        source.effective_readonly = lambda: source.readonly
        source.user_event = lambda *_args: None
        callback = Mock()
        source.notification_callbacks = {2: callback}
        server = AdHocStruct()
        server.get_server_source = lambda _proto: source
        nf = NotificationForwarder(server)
        nf.enabled = True
        nf.forwarder = forwarder = Mock()
        proto = object()
        close = Packet("notification-close", 1, 2, "")
        action = Packet("notification-action", 1, "yes")
        # the application must not be told anything by a readonly client:
        nf._process_close(proto, close)
        nf._process_action(proto, action)
        forwarder.notification_closed.assert_not_called()
        forwarder.ActionInvoked.assert_not_called()
        # but it can still answer the notifications that we sent to this client, ie: idle timeout
        nf._process_action(proto, Packet("notification-action", 2, "cancel"))
        callback.assert_called_once_with(2, "cancel")
        source.readonly = False
        nf._process_close(proto, close)
        nf._process_action(proto, action)
        forwarder.notification_closed.assert_called_once_with(1, 2)
        forwarder.ActionInvoked.assert_called_once_with(1, "yes")

    def test_close_reason(self):
        from xpra.net.common import Packet
        from xpra.server.subsystem.notification import NotificationForwarder
        source = AdHocStruct()
        source.notification_callbacks = {}
        server = AdHocStruct()
        server.get_server_source = lambda _proto: source
        nf = NotificationForwarder(server)
        nf.enabled = True
        nf.forwarder = forwarder = Mock()
        for reason in (2, "2"):
            nf._process_close(None, Packet("notification-close", 1, reason, ""))
            forwarder.notification_closed.assert_called_once_with(1, 2)
            forwarder.reset_mock()
        # these could crash dbus:
        for reason in (-1, 2**32, "test", ""):
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(ValueError, "invalid notification close reason"):
                    nf._process_close(None, Packet("notification-close", 1, reason, ""))
                forwarder.notification_closed.assert_not_called()

    def test_replies_after_disconnect(self):
        from xpra.net.common import Packet
        from xpra.server.subsystem.notification import NotificationForwarder
        # these handlers run from the main loop,
        # the client may have disconnected since the packet was received:
        server = AdHocStruct()
        server.get_server_source = lambda _proto: None
        nf = NotificationForwarder(server)
        nf.enabled = True
        nf.forwarder = forwarder = Mock()
        nf._process_close(None, Packet("notification-close", 1, 1, "expired"))
        nf._process_action(None, Packet("notification-action", 1, "default"))
        # the replies are dropped, not forwarded to the application:
        self.assertEqual(forwarder.mock_calls, [])


def main():
    if WIN32 or OSX:
        print("skipping test on %s" % sys.platform)
    else:
        unittest.main()


if __name__ == '__main__':
    main()
