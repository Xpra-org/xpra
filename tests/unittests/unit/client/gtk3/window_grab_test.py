#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from unit.process_test_util import DisplayContext


class WindowGrabTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(DisplayContext())

    def test_pointer_grab_window(self) -> None:
        from xpra.client.gtk3.client_base import GTKXpraClient, Gdk
        from xpra.client.gtk3.window import grab

        def grabbed(x11: bool, realized=True) -> tuple:
            window = grab.GrabWindow()
            window.get_window = Mock(return_value="toplevel")
            window.drawing_area = Mock()
            window.drawing_area.get_window.return_value = "drawing-area" if realized else None
            client = Mock()
            with patch.object(grab, "is_X11", return_value=x11), patch.object(Gdk, "pointer_grab") as pointer_grab, \
                    patch.object(Gdk, "keyboard_grab") as keyboard_grab:
                GTKXpraClient.window_grab(client, 1, window)
            return pointer_grab.call_args.args[0], keyboard_grab.call_args.args[0]

        self.assertEqual(grabbed(True), ("drawing-area", "toplevel"))
        self.assertEqual(grabbed(True, realized=False), ("toplevel", "toplevel"))
        self.assertEqual(grabbed(False), ("toplevel", "toplevel"))

        # the grab mixin can be disabled independently of the GTK client
        window = SimpleNamespace(get_window=Mock(return_value="toplevel"))
        with patch.object(Gdk, "pointer_grab") as pointer_grab, patch.object(Gdk, "keyboard_grab"):
            GTKXpraClient.window_grab(Mock(), 1, window)
        self.assertEqual(pointer_grab.call_args.args[0], "toplevel")

    def test_ungrab_polls_pressed_buttons(self) -> None:
        from xpra.client.gtk3.client_base import GTKXpraClient, Gdk

        window = Mock(button_pressed={}, start_button_polling=Mock())
        subsystem = Mock(_window_with_grab=1)
        subsystem.get_window.return_value = window
        client = Mock()
        client.get_subsystem.return_value = subsystem
        with patch.object(Gdk, "pointer_ungrab") as pointer_ungrab, patch.object(Gdk, "keyboard_ungrab") as keyboard_ungrab:
            GTKXpraClient.window_ungrab(client)
            window.start_button_polling.assert_not_called()
            subsystem._window_with_grab = 1
            window.button_pressed = {1: 1}
            GTKXpraClient.window_ungrab(client)
            window.start_button_polling.assert_called_once_with()
            self.assertEqual(pointer_ungrab.call_count, 2)
            self.assertEqual(keyboard_ungrab.call_count, 2)
        self.assertEqual(subsystem._window_with_grab, 0)

        # a window without the pointer mixin has no button state to poll
        subsystem._window_with_grab = 1
        subsystem.get_window.return_value = SimpleNamespace()
        with patch.object(Gdk, "pointer_ungrab"), patch.object(Gdk, "keyboard_ungrab"):
            GTKXpraClient.window_ungrab(client)
        self.assertEqual(subsystem._window_with_grab, 0)

    def test_drawing_area_grab_broken_handler(self) -> None:
        from xpra.client.gtk3.window import grab

        window = grab.GrabWindow()
        window.connect = Mock()
        window.drawing_area = Mock()
        with patch.object(grab, "GRAB_BROKEN_EVENT", True):
            window.do_init_grab()
        window.drawing_area.connect.assert_called_once_with("grab-broken-event", window.grab_broken)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
