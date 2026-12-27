#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Hamid Taheri <taheri.hamid@gmail.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from xpra.constants import MAX_WINDOW_SIZE
from xpra.os_util import POSIX
from xpra.util.env import OSEnvContext
from unit.server_test_util import ServerTestUtil

XID = 0x200001
CORRAL_XID = 0x200002


@unittest.skipUnless(POSIX, "X11 only")
class WindowGeometryTest(ServerTestUtil):

    @classmethod
    def setUpClass(cls):
        ServerTestUtil.setUpClass()
        cls.stack = ExitStack()
        cls.display = cls.find_free_display()
        cls.xvfb = cls.start_Xvfb(cls.display)
        cls.stack.enter_context(OSEnvContext())
        os.environ["DISPLAY"] = cls.display
        from xpra.x11.bindings.display_source import X11DisplayContext
        cls.stack.enter_context(X11DisplayContext(cls.display))
        from xpra.x11.bindings.loop import EventLoop
        cls.event_loop = EventLoop()

    def setUp(self):
        super().setUp()
        os.environ["DISPLAY"] = self.display

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()
        cls.xvfb.terminate()

    def test_withdrawn_configure_request(self) -> None:
        from xpra.x11 import wm
        wm_stub = SimpleNamespace(_windows={})
        event = SimpleNamespace(window=XID, value_mask=wm.CWWidth | wm.CWHeight, x=0, y=0, width=499, height=316)
        x11 = Mock()

        def configure_request(geometry) -> None:
            x11.reset_mock()
            x11.getGeometry.return_value = geometry
            with patch.object(wm, "X11Window", x11):
                wm.Wm.do_x11_child_configure_request_event(wm_stub, event)
            x11.configure.assert_called_once_with(XID, 0, 0, 499, 316, event.value_mask)

        # the X server sends the client a real ConfigureNotify for the new size,
        # a synthetic one would arrive after it, possibly after the client's next request:
        configure_request((0, 0, 1, 1, 0, 24))
        x11.sendConfigureNotify.assert_not_called()
        # a request that changes nothing must get a synthetic ConfigureNotify (ICCCM 4.1.5):
        configure_request((0, 0, 499, 316, 0, 24))
        x11.sendConfigureNotify.assert_called_once_with(XID)

    def test_managed_configure_request(self) -> None:
        from xpra.x11.models import window
        props = {
            "geometry": (200, 300, 400, 200),
            "requested-position": (200, 300),
            "requested-size": (400, 200),
            "size-constraints": {},
        }
        model = SimpleNamespace(
            xid=XID, corral_xid=CORRAL_XID, emit=Mock(),
            get_property=props.get,
            _internal_set_property=props.__setitem__,
        )

        def updateprop(name, value) -> bool:
            changed = props[name] != value
            props[name] = value
            return changed

        model._updateprop = updateprop
        x11 = Mock()

        def configure_request(mask, x=0, y=0, width=1, height=1):
            x11.reset_mock()
            event = SimpleNamespace(value_mask=mask, x=x, y=y, width=width, height=height)
            with patch.object(window, "X11Window", x11):
                window.WindowModel.do_x11_child_configure_request_event(model, event)
            return x11.method_calls

        # the position is applied to the corral, never to the reparented client window,
        # and the axes that were not requested are preserved:
        self.assertEqual(configure_request(window.CWX, x=240), [
            call.MoveWindow(CORRAL_XID, 240, 300),
            call.sendConfigureNotify(XID),
        ])
        self.assertEqual(configure_request(window.CWY, y=0), [
            call.MoveWindow(CORRAL_XID, 240, 0),
            call.sendConfigureNotify(XID),
        ])
        self.assertEqual(configure_request(window.CWWidth, width=500), [
            call.ResizeWindow(CORRAL_XID, 500, 200),
            call.ResizeWindow(XID, 500, 200),
        ])
        self.assertEqual(configure_request(window.CONFIGURE_GEOMETRY_MASK, -20, 10, 300, 100), [
            call.MoveResizeWindow(CORRAL_XID, -20, 10, 300, 100),
            call.ResizeWindow(XID, 300, 100),
        ])
        self.assertEqual(props["geometry"], (-20, 10, 300, 100))
        # nothing changed: only a synthetic ConfigureNotify (ICCCM 4.1.5)
        self.assertEqual(configure_request(window.CWX, x=-20), [call.sendConfigureNotify(XID)])

    def test_net_moveresize(self) -> None:
        from xpra.x11.models import window

        props = {}
        model = SimpleNamespace(
            xid=XID, corral_xid=CORRAL_XID,
            get_property=props.get,
            _internal_set_property=props.__setitem__,
            calc_constrained_size=lambda w, h, _hints: (w, h),
        )
        x11 = Mock()
        x11.getGeometry.return_value = (10, 20, 300, 200, 0, 24)
        # `parse_ClientMessage` gives us unsigned values:
        for data, expected in (
            ((0xF00, 30, 40, 500, 400), (30, 40, 500, 400)),
            ((0x300, 2**32 - 30, 2**32 - 40, 0, 0), (-30, -40, 300, 200)),
            ((0xC00, 0, 0, 500, 400), (10, 20, 500, 400)),
        ):
            with self.subTest(data=data), patch.object(window, "X11Window", x11):
                x11.configure.reset_mock()
                event = SimpleNamespace(message_type="_NET_MOVERESIZE_WINDOW", data=data)
                self.assertTrue(window.WindowModel.process_client_message_event(model, event))
                x11.configure.assert_called_once_with(XID, *expected)

    @staticmethod
    def make_hints(min_aspect=None, max_aspect=None, **kwargs) -> dict:
        hints = {k.replace("_", "-"): v for k, v in kwargs.items()}
        if min_aspect:
            hints["minimum-aspect-ratio"] = min_aspect
        if max_aspect:
            hints["maximum-aspect-ratio"] = max_aspect
        return hints

    def check_size(self, size, expected, **kwargs) -> None:
        from xpra.x11.models.window import calc_constrained_size
        hints = self.make_hints(**kwargs)
        self.assertEqual(calc_constrained_size(*size, hints), expected, f"{size} with {hints}")
        # applying the hints again must not change anything, or we could end up in a loop:
        self.assertEqual(calc_constrained_size(*expected, hints), expected, f"{expected} with {hints}")

    def test_aspect_ratio(self):
        # shrink the dimension which is too big:
        self.check_size((100, 100), (100, 50), min_aspect=(2, 1))
        self.check_size((200, 50), (100, 50), max_aspect=(2, 1))
        self.check_size((100, 100), (50, 100), max_aspect=(1, 2))
        # already within the range:
        self.check_size((150, 100), (150, 100), min_aspect=(1, 1), max_aspect=(2, 1))
        fixed = {"min_aspect": (16, 9), "max_aspect": (16, 9)}
        self.check_size((1920, 1080), (1920, 1080), **fixed)
        self.check_size((1920, 1200), (1920, 1080), **fixed)
        self.check_size((2560, 1080), (1920, 1080), **fixed)

    def test_no_loops(self):
        from xpra.x11.models.window import calc_constrained_size
        for ratio in ((16, 9), (4, 3), (1, 3), (1000, 1)):
            for extra in ({}, {"increment": (7, 13), "base-size": (5, 3)}):
                hints = self.make_hints(ratio, ratio) | extra
                for w in range(1, 400, 7):
                    for h in range(1, 400, 11):
                        size = calc_constrained_size(w, h, hints)
                        self.assertGreater(min(size), 0)
                        self.assertEqual(calc_constrained_size(*size, hints), size)

    def test_limits(self):
        # cannot shrink any further, so grow the other dimension:
        self.check_size((100, 100), (200, 100), min_aspect=(2, 1), minimum_size=(10, 100))
        self.check_size((100, 100), (100, 200), max_aspect=(1, 2), minimum_size=(100, 10))
        # impossible to honour, the size limits win:
        self.check_size((100, 100), (100, 100), min_aspect=(2, 1), minimum_size=(10, 100), maximum_size=(150, 150))
        # only change the size by multiples of the increment:
        self.check_size((100, 100), (100, 60), min_aspect=(2, 1), increment=(20, 20))

    def test_invalid(self):
        self.check_size((100, 100), (100, 100), min_aspect=(2, 1), max_aspect=(1, 2))
        self.check_size((100, 100), (100, 100), min_aspect=(1, 0), max_aspect=(0, 1))

    def test_disabled(self):
        from xpra.x11.models import window
        with patch.object(window, "SIZEHINTS_ASPECT_RATIO", False):
            self.check_size((100, 100), (100, 100), min_aspect=(2, 1))

    def test_size_limits(self):
        # whatever the hints are, the size must be valid for an X11 window:
        limit = (MAX_WINDOW_SIZE, MAX_WINDOW_SIZE)
        for hints in ({}, {"maximum_size": (0, 0)}, {"maximum_size": (65535, 65535)}):
            self.check_size((65535, 2**32 - 5), limit, **hints)
            self.check_size((0, 0), (1, 1), **hints)
            self.check_size((0, 100), (1, 100), **hints)
        self.check_size((5, 5), (1, 1), increment=(10, 10))

    def test_window_state(self):
        # fullscreen and maximized windows must fill the space
        from xpra.x11.models.window import WindowModel
        hints = self.make_hints((16, 9), (16, 9))
        for state, expected in ((None, (1920, 1080)), ("fullscreen", (1920, 1200)), ("maximized", (1920, 1200))):
            model = SimpleNamespace(get_property=lambda prop: prop == state, size_constraints=())
            self.assertEqual(WindowModel.calc_constrained_size(model, 1920, 1200, hints), expected)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
