#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.util.objects import AdHocStruct
from xpra.os_util import POSIX, OSX
from unit.server.subsystem.servermixintest_util import ServerMixinTest
from unit.process_test_util import DisplayContext


class ClipboardMixinTest(ServerMixinTest):

    # ClipboardManager subscribes to these ServerBase lifecycle signals.
    __signals__ = ("last-client-exited", "new-ui-driver")

    def test_clipboard(self):
        with DisplayContext():
            if POSIX and not OSX:
                from xpra.x11.gtk.display_source import init_gdk_display_source
                init_gdk_display_source()
            from xpra.server.subsystem.clipboard import ClipboardManager
            from xpra.server.source.clipboard import ClipboardConnection
            opts = AdHocStruct()
            opts.clipboard = "yes"
            opts.clipboard_direction = "both"
            opts.clipboard_filter_file = None
            self._test_mixin_class(ClipboardManager, opts, {}, ClipboardConnection)
            # Clipboard helpers own GTK objects tied to this display, so they
            # must be released before DisplayContext closes the connection.
            self.cleanup_test_objects()

    def test_readonly_client_does_not_own_the_clipboard(self):
        from unittest.mock import Mock
        from xpra.server.subsystem.clipboard import ClipboardManager

        def source(readonly: bool) -> Mock:
            return Mock(clipboard_enabled=True, clipboard_record=False, clipboard_selections=("CLIPBOARD", ),
                        effective_readonly=lambda: readonly, is_closed=lambda: False)

        cm = ClipboardManager(Mock(subsystems={}))
        cm.helper = Mock()
        viewer, writer = source(True), source(False)
        cm.parse_hello_ui_clipboard(viewer)
        cm.set_clipboard_source(viewer)
        self.assertIsNone(cm.client)
        cm.helper.enable_selections.assert_not_called()
        cm.parse_hello_ui_clipboard(writer)
        self.assertIs(cm.client, writer)
        cm.helper.enable_selections.assert_called_once_with(("CLIPBOARD", ))

    def test_clients_only_toggle_their_own_clipboard(self):
        from unittest.mock import Mock
        from xpra.net.common import Packet
        from xpra.server.source.clipboard import ClipboardConnection
        from xpra.server.subsystem.clipboard import ClipboardManager

        def source(uuid: str) -> Mock:
            ss = Mock(uuid=uuid, clipboard_enabled=True, clipboard_record=False, clipboard_selections=("CLIPBOARD", ),
                      effective_readonly=lambda: False, is_closed=lambda: False)
            ss.__class__ = ClipboardConnection
            return ss

        owner, other = source("owner"), source("other")
        server = Mock(subsystems={}, readonly=False, ui_driver="owner")
        server.get_server_source.side_effect = lambda proto, *_args: proto
        server.get_sources_by_type.return_value = ()
        cm = ClipboardManager(server)
        cm.enabled = True
        cm.helper = Mock()

        def toggle(ss, enabled: bool) -> None:
            cm.helper.reset_mock()
            cm._process_packet(ss, Packet("clipboard-status", enabled))

        cm.set_clipboard_source(owner)
        toggle(other, False)
        self.assertEqual((owner.clipboard_enabled, other.clipboard_enabled), (True, False))
        cm.helper.enable_selections.assert_not_called()
        # it does not want the clipboard, even once it is in control:
        cm.set_clipboard_source(other)
        self.assertIs(cm.client, owner)
        toggle(other, True)
        self.assertIs(cm.client, owner)
        toggle(other, False)
        server.ui_driver = "other"
        toggle(other, True)
        self.assertIs(cm.client, other)
        toggle(other, False)
        cm.helper.enable_selections.assert_called_once_with()
        self.assertEqual((owner.clipboard_enabled, other.clipboard_enabled), (True, False))


def main():
    unittest.main()


if __name__ == '__main__':
    main()
