#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# This file is released under the GNU GPL v2, or, at your option, any later version.

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from xpra.client.gui import window_base
from xpra.client.gui.window_base import ClientWindowBase
from xpra.util.objects import typedict

A = (0, 0, 80, 20)
B = (0, 20, 80, 20)
C = (0, 40, 80, 20)


class SlowBacking:
    """ the regions are only painted when we call `paint_next`, like a decoder that takes its time """
    draw_needs_refresh = True
    repaint_all = False

    def __init__(self):
        self.queue = []
        self.painted = set()

    def draw_region(self, x, y, width, height, _coding, _img_data, _rowstride, _options, callbacks) -> None:
        self.queue.append(((x, y, width, height), callbacks))

    def paint_next(self) -> None:
        region, callbacks = self.queue.pop(0)
        self.painted.add(region)
        for callback in callbacks:
            callback(True)


class WindowRefreshTest(unittest.TestCase):

    def setUp(self) -> None:
        # Wayland always repaints the whole window:
        wayland = patch.object(window_base, "is_Wayland", return_value=False)
        wayland.start()
        self.addCleanup(wayland.stop)
        self.shown = set()
        self.idle = []
        window = object.__new__(ClientWindowBase)
        window.wid = 1
        window.window_offset = None
        window.pending_refresh = []
        window._xscale = window._yscale = 1
        window._backing = SlowBacking()
        window._client = SimpleNamespace(get_subsystem=lambda _name: None)
        window.idle_add = lambda fn, *args: self.idle.append((fn, args))
        window.repaint = self.repaint
        self.window = window

    def repaint(self, *region) -> None:
        # only the pixels which have been painted already can be shown:
        if region in self.window._backing.painted:
            self.shown.add(region)

    def run_idle(self) -> None:
        while self.idle:
            fn, args = self.idle.pop(0)
            fn(*args)

    def draw(self, region, flush=0, coding="webp") -> None:
        self.window.draw_region(*region, coding, b"", 0, typedict({"flush": flush}), [])

    def paint_next(self) -> None:
        self.window._backing.paint_next()
        self.run_idle()

    def test_sequential(self) -> None:
        for region in (A, B):
            self.draw(region)
            self.paint_next()
            self.assertIn(region, self.shown)
        self.assertEqual(self.window.pending_refresh, [])

    def test_overlapping(self) -> None:
        # `B` is received before `A` is painted:
        self.draw(A)
        self.draw(B)
        self.paint_next()
        self.assertEqual(self.shown, {A})
        self.paint_next()
        self.assertEqual(self.shown, {A, B})

    def test_overlapping_flush(self) -> None:
        # `B` and `C` are the same screen update:
        self.draw(A)
        self.draw(B, 1)
        self.draw(C)
        self.paint_next()
        self.paint_next()
        self.assertEqual(self.shown, {A})
        self.paint_next()
        self.assertEqual(self.shown, {A, B, C})

    def test_void_flush(self) -> None:
        # `void` does not paint anything, but it still flushes the regions before it:
        self.draw(A, 1)
        self.draw(B, coding="void")
        # the paint was queued before the refresh:
        self.window._backing.paint_next()
        self.run_idle()
        self.assertIn(A, self.shown)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
