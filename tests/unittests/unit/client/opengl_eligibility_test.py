#!/usr/bin/env python3
# ABOUTME: Tests for OpenGL renderer eligibility checks in can_use_opengl().
# ABOUTME: Covers opaque-region-based alpha override on Win32.
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from xpra.util.objects import typedict

# (this does not need a display, only the gtk3 client modules)
GTKXpraClient = None
try:
    from xpra.client.gtk3.client_base import GTKXpraClient
except Exception:
    pass


def _can_use_opengl(w, h, metadata, override_redirect=False, xscale=1, yscale=1, force=True, max_size=(16384, 16384)):
    """Call can_use_opengl() with a mock self to avoid GTK initialization.

    Uses force=True by default to skip texture/size/window-type checks
    and isolate the Win32 alpha+opaque-region logic.

    opengl state (enabled/force/window-class) lives on the `opengl` subsystem and
    scaling (sx/sy) on the `display` subsystem, so mock both via get_subsystem().
    """
    gl = MagicMock()
    gl.GLClientWindowClass = MagicMock()
    gl.enabled = True
    gl.force = force
    gl.get_max_window_size = lambda: max_size
    display = MagicMock()
    display.sx = lambda v: round(v * xscale)
    display.sy = lambda v: round(v * yscale)
    display.srect = lambda x, y, w, h: (display.sx(x), display.sy(y), display.sx(w), display.sy(h))
    subsystems = {"opengl": gl, "display": display}
    client = MagicMock()
    client.headerbar = "no"
    client.get_subsystem = subsystems.get
    return GTKXpraClient.can_use_opengl(client, w, h, metadata, override_redirect)


@unittest.skipIf(GTKXpraClient is None, "gtk3 client not available")
class TestCanUseOpenGLWin32Alpha(unittest.TestCase):
    """Test that can_use_opengl() allows OpenGL on Win32 when opaque-region covers the window."""

    @patch("xpra.client.gtk3.client_base.WIN32", True)
    def test_has_alpha_blocks_opengl_on_win32(self):
        # Baseline: has-alpha=True without opaque-region → no OpenGL on Win32
        metadata = typedict({"has-alpha": True, "decorations": True})
        self.assertFalse(_can_use_opengl(1920, 1080, metadata))

    @patch("xpra.client.gtk3.client_base.WIN32", True)
    def test_opaque_region_allows_opengl_on_win32(self):
        # has-alpha=True but opaque-region covers full window → allow OpenGL
        metadata = typedict({
            "has-alpha": True,
            "opaque-region": ((0, 0, 1920, 1080),),
            "decorations": True,
        })
        self.assertTrue(_can_use_opengl(1920, 1080, metadata))

    @patch("xpra.client.gtk3.client_base.WIN32", True)
    def test_legacy_opaque_region(self):
        # 0xffffffff is used as an "infinite" width:
        metadata = typedict({"has-alpha": True, "opaque-region": ((0, 0, 0xffffffff, 1080),)})
        self.assertTrue(_can_use_opengl(1920, 1080, metadata))
        metadata["opaque-region"] = ((0xfffffffe, 0xffffffff, 1922, 1081),)
        self.assertTrue(_can_use_opengl(1920, 1080, metadata))

    @patch("xpra.client.gtk3.client_base.WIN32", True)
    def test_partial_opaque_region_still_blocks_opengl(self):
        # has-alpha=True with opaque-region that doesn't cover full window → no OpenGL
        metadata = typedict({
            "has-alpha": True,
            "opaque-region": ((0, 0, 960, 1080),),
            "decorations": True,
        })
        self.assertFalse(_can_use_opengl(1920, 1080, metadata))

    @patch("xpra.client.gtk3.client_base.WIN32", True)
    def test_no_alpha_still_allows_opengl(self):
        # has-alpha=False → OpenGL allowed regardless of opaque-region
        metadata = typedict({"has-alpha": False, "decorations": True})
        self.assertTrue(_can_use_opengl(1920, 1080, metadata))

    @patch("xpra.client.gtk3.client_base.WIN32", False)
    def test_non_win32_ignores_alpha_for_opengl(self):
        # On non-Win32, has-alpha doesn't affect OpenGL eligibility
        metadata = typedict({"has-alpha": True, "decorations": True})
        self.assertTrue(_can_use_opengl(1920, 1080, metadata))

    @patch("xpra.client.gtk3.client_base.WIN32", True)
    def test_opaque_region_with_desktop_scaling(self):
        # opaque-region is in server coords (1396x1022), but w/h are
        # client-scaled (2234x1635 at 1.6x). The code scales opaque-region
        # up to client space so the comparison works.
        metadata = typedict({
            "has-alpha": True,
            "opaque-region": ((0, 0, 1396, 1022),),
            "decorations": True,
        })
        scale = 1.6
        # client-scaled dimensions (same as what process_new_common computes)
        cw, ch = round(1396 * scale), round(1022 * scale)
        self.assertTrue(_can_use_opengl(cw, ch, metadata, xscale=scale, yscale=scale))

    @patch("xpra.client.gtk3.client_base.WIN32", True)
    def test_partial_opaque_region_with_desktop_scaling(self):
        # opaque-region doesn't cover full server window, still fails with scaling
        metadata = typedict({
            "has-alpha": True,
            "opaque-region": ((0, 0, 698, 1022),),
            "decorations": True,
        })
        scale = 1.6
        cw, ch = round(1396 * scale), round(1022 * scale)
        self.assertFalse(_can_use_opengl(cw, ch, metadata, xscale=scale, yscale=scale))


@unittest.skipIf(GTKXpraClient is None, "gtk3 client not available")
class TestCanUseOpenGLSize(unittest.TestCase):

    @patch("xpra.client.gtk3.client_base.WIN32", False)
    def test_texture_size_limit(self):
        for size, expected in (
            ((3276, 1080), True),
            ((3277, 1080), False),
            ((1920, 3277), False),
        ):
            with self.subTest(size=size):
                self.assertEqual(_can_use_opengl(*size, typedict(), force=False, max_size=(3276, 3276)), expected)
        # the limit does not apply when OpenGL is forced:
        self.assertTrue(_can_use_opengl(3277, 1080, typedict(), max_size=(3276, 3276)))


class MaxWindowSizeTest(unittest.TestCase):
    """ the largest window OpenGL can render, in window pixels """

    def test_max_window_size(self):
        from xpra.client.subsystem.opengl import OpenGLClient
        for scale, viewport, expected in (
            (1, (16384, 16384), (16384, 16384)),
            # 16384 server pixels round to 3277 window pixels, which convert back to 16385:
            (0.2, (16384, 16384), (3276, 3276)),
            (0.4, (16384, 16384), (6553, 6553)),
            # the viewport is already in window pixels:
            (0.2, (16384, 2000), (3276, 2000)),
            (2, (16384, 16384), (16384, 16384)),
        ):
            with self.subTest(scale=scale, viewport=viewport):
                display = SimpleNamespace(sx=lambda v: round(v * scale), sy=lambda v: round(v * scale),
                                          cx=lambda v: round(v / scale), cy=lambda v: round(v / scale))
                gl = OpenGLClient()
                gl.client = SimpleNamespace(subsystems={"display": display})
                gl.texture_size_limit = 16384
                gl.max_viewport_dims = viewport
                self.assertEqual(gl.get_max_window_size(), expected)


if __name__ == "__main__":
    unittest.main()
