#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch

from unit.process_test_util import DisplayContext


class WindowGrabTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(DisplayContext())

    def test_pointer_grab_window(self) -> None:
        # only the drawing area handles pointer events,
        # it must have the grab to receive the clicks outside our windows
        from xpra.client.gtk3.window import grab

        def grabbed(x11: bool, realized=True) -> tuple:
            window = grab.GrabWindow()
            window.get_window = Mock(return_value="toplevel")
            window.drawing_area = Mock()
            window.drawing_area.get_window.return_value = "drawing-area" if realized else None
            with patch.object(grab, "is_X11", return_value=x11), patch.object(grab, "Gdk") as gdk:
                window.do_window_grab()
            return gdk.pointer_grab.call_args.args[0], gdk.keyboard_grab.call_args.args[0]

        self.assertEqual(grabbed(True), ("drawing-area", "toplevel"))
        self.assertEqual(grabbed(True, realized=False), ("toplevel", "toplevel"))
        self.assertEqual(grabbed(False), ("toplevel", "toplevel"))

    def test_ungrab_polls_pressed_buttons(self) -> None:
        # the button release event may be lost once the grab is released
        from xpra.client.gtk3.window import grab
        window = grab.GrabWindow()
        with patch.object(grab, "Gdk") as gdk:
            # without the `PointerWindow` mixin:
            window.do_window_ungrab()
            window.start_button_polling = Mock()
            window.button_pressed = {}
            window.do_window_ungrab()
            window.start_button_polling.assert_not_called()
            window.button_pressed = {1: 1}
            window.do_window_ungrab()
            window.start_button_polling.assert_called_once_with()
            self.assertEqual(gdk.pointer_ungrab.call_count, 3)
            self.assertEqual(gdk.keyboard_ungrab.call_count, 3)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
