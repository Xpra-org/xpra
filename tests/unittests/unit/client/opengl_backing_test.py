#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

from OpenGL.GL import GL_RGBA8, GL_RGB8, GL_RGBA4, GL_RGB5_A1, GL_RGB565, GL_RGBA16, GL_RGB10_A2, GL_NEAREST, GL_LINEAR


class TestModuleFunctions(unittest.TestCase):
    """Test pure Python helper functions at module level."""

    def test_clamp(self):
        from xpra.opengl.backing import clamp
        assert clamp(0.0) == 0.0
        assert clamp(1.0) == 1.0
        assert clamp(0.5) == 0.5
        assert clamp(-1.0) == 0.0
        assert clamp(2.0) == 1.0

    def test_charclamp(self):
        from xpra.opengl.backing import charclamp
        assert charclamp(0) == 0
        assert charclamp(255) == 255
        assert charclamp(128) == 128
        assert charclamp(-1) == 0
        assert charclamp(256) == 255
        assert charclamp(127.9) == 128

    def test_get_tex_name_yuv(self):
        from xpra.opengl.backing import get_tex_name
        # YUV420P: plane 0=Y, 1=U, 2=V, single byte
        assert get_tex_name("YUV420P", 0) == "Y"
        assert get_tex_name("YUV420P", 1) == "U"
        assert get_tex_name("YUV420P", 2) == "V"

    def test_get_tex_name_16bit(self):
        from xpra.opengl.backing import get_tex_name
        # P16 formats: doubled plane names
        n = get_tex_name("YUV420P16", 0)
        assert n == "YY"

    def test_get_tex_name_default(self):
        from xpra.opengl.backing import get_tex_name
        # default args: YUV420P, index 0 → "Y"
        assert get_tex_name() == "Y"

    def test_get_tex_name_10bit(self):
        from xpra.opengl.backing import get_tex_name
        # P10 formats are also uploaded as 16-bit samples:
        assert get_tex_name("YUV420P10", 0) == "YY"
        assert get_tex_name("YUV422P10", 1) == "UU"


class TestPlanarFormats(unittest.TestCase):
    """Every planar format must have a full set of GL constants and a shader."""

    def test_upload_and_internal_formats(self):
        from xpra.opengl.backing import PLANAR_FORMATS, PIXEL_UPLOAD_FORMAT, PIXEL_INTERNAL_FORMAT
        from xpra.codecs.constants import get_subsampling_divs
        for fmt in PLANAR_FORMATS:
            nplanes = len(get_subsampling_divs(fmt))
            self.assertIn(fmt, PIXEL_UPLOAD_FORMAT, f"no upload format for {fmt!r}")
            assert len(PIXEL_UPLOAD_FORMAT[fmt]) >= nplanes, f"not enough upload formats for {fmt!r}"
            # the internal format is optional, but must cover every plane if present:
            if iformats := PIXEL_INTERNAL_FORMAT.get(fmt, ()):
                assert len(iformats) >= nplanes, f"not enough internal formats for {fmt!r}"

    def test_shaders(self):
        from xpra.opengl.backing import PLANAR_FORMATS
        from xpra.opengl.shaders import SOURCE
        for fmt in PLANAR_FORMATS:
            # "YUV420P16" is uploaded as 16-bit and rendered with the 8-bit shader:
            name = fmt.replace("P16", "P")
            if name.startswith("GBRP"):
                # there is no GBRP shader (yet)
                continue
            for suffix in ("", "_FULL"):
                self.assertIn(f"{name}_to_RGB{suffix}", SOURCE, f"no shader for {fmt!r}")


class TestShaders(unittest.TestCase):

    def test_10bit_scaling(self):
        """The 10-bit shaders must scale the samples back up from the 16-bit texture range."""
        from xpra.opengl.shaders import SOURCE
        scale = str((2 ** 16 - 1) / (2 ** 10 - 1))
        for fmt in ("YUV420P10", "YUV422P10", "YUV444P10"):
            for suffix in ("", "_FULL"):
                source = SOURCE[f"{fmt}_to_RGB{suffix}"]
                assert source.count(scale) == 3, f"{fmt}{suffix} does not scale all 3 planes"

    def test_8bit_not_scaled(self):
        from xpra.opengl.shaders import SOURCE
        for fmt in ("YUV420P", "YUV422P", "YUV444P"):
            for suffix in ("", "_FULL"):
                assert "64.0" not in SOURCE[f"{fmt}_to_RGB{suffix}"]

    def test_invalid_bit_depth(self):
        from xpra.opengl.shaders import gen_YUV_to_RGB
        self.assertRaises(ValueError, gen_YUV_to_RGB, "YUV420P", bits=12)

    def test_invalid_colorspace(self):
        from xpra.opengl.shaders import gen_YUV_to_RGB
        self.assertRaises(ValueError, gen_YUV_to_RGB, "YUV420P", "bt2100")


def _make_mock_backing(wid=1, window_alpha=False, pixel_depth=0):
    """Create a GLWindowBackingBase subclass with all abstract methods mocked out."""
    from xpra.opengl.backing import GLWindowBackingBase

    class _MockBacking(GLWindowBackingBase):
        def init_gl_config(self):
            pass

        def init_backing(self):
            mock = MagicMock()
            mock.show = lambda: None
            self._backing = mock

        def is_double_buffered(self):
            return True

        def with_gl_context(self, cb, *args):
            pass

        def do_gl_show(self, rect_count):
            pass

        def gl_context(self):
            return None

    with patch("xpra.opengl.backing.is_X11", return_value=False):
        b = _MockBacking(wid, window_alpha, pixel_depth)
    return b


class TestInitFormats(unittest.TestCase):
    """Test init_formats() logic at various bit depths."""

    def _make(self, window_alpha=False, pixel_depth=0):
        return _make_mock_backing(1, window_alpha, pixel_depth)

    def test_default_no_alpha(self):
        b = self._make(window_alpha=False, pixel_depth=0)
        assert b.internal_format == GL_RGB8

    def test_default_with_alpha(self):
        b = self._make(window_alpha=True, pixel_depth=0)
        assert b.internal_format == GL_RGBA8

    def test_bit_depth_24(self):
        b = self._make(window_alpha=False, pixel_depth=24)
        assert b.internal_format == GL_RGB8

    def test_bit_depth_32(self):
        b = self._make(window_alpha=True, pixel_depth=32)
        assert b.internal_format == GL_RGBA8

    def test_bit_depth_16_no_alpha(self):
        b = self._make(window_alpha=False, pixel_depth=16)
        assert b.internal_format == GL_RGB565
        assert "BGR565" in b.RGB_MODES
        assert "RGB565" in b.RGB_MODES

    def test_bit_depth_16_with_alpha(self):
        b = self._make(window_alpha=True, pixel_depth=16)
        assert b.internal_format in (GL_RGBA4, GL_RGB5_A1)

    def test_bit_depth_30(self):
        b = self._make(window_alpha=False, pixel_depth=30)
        assert b.internal_format == GL_RGB10_A2
        assert "r210" in b.RGB_MODES

    def test_bit_depth_above_32(self):
        b = self._make(window_alpha=False, pixel_depth=48)
        assert b.internal_format == GL_RGBA16
        assert "r210" in b.RGB_MODES


class TestGetRgbFormatsAlphaFilter(unittest.TestCase):
    """Verify get_rgb_formats() strips alpha formats from non-alpha windows."""

    def _make(self, window_alpha):
        return _make_mock_backing(1, window_alpha, 0)

    def test_alpha_window_keeps_bgra(self):
        b = self._make(window_alpha=True)
        self.assertIn("BGRA", b.get_rgb_formats())

    def test_alpha_window_keeps_ayuv(self):
        b = self._make(window_alpha=True)
        self.assertIn("AYUV", b.get_rgb_formats())

    def test_non_alpha_window_strips_bgra(self):
        b = self._make(window_alpha=False)
        self.assertNotIn("BGRA", b.get_rgb_formats())

    def test_non_alpha_window_strips_ayuv(self):
        b = self._make(window_alpha=False)
        self.assertNotIn("AYUV", b.get_rgb_formats())


class TestGetInfo(unittest.TestCase):

    def test_get_info_keys(self):
        b = _make_mock_backing()
        info = b.get_info()
        assert info.get("type") == "OpenGL"
        assert "bit-depth" in info
        assert "internal-format" in info

    def test_get_info_no_error(self):
        b = _make_mock_backing()
        b.last_present_fbo_error = ""
        info = b.get_info()
        assert "last-error" not in info

    def test_get_info_with_error(self):
        b = _make_mock_backing()
        b.last_present_fbo_error = "test error"
        info = b.get_info()
        assert info.get("last-error") == "test error"


class TestGetInitMagfilter(unittest.TestCase):

    def test_integer_scale_returns_nearest(self):
        b = _make_mock_backing()
        b.render_size = (800, 600)
        b.size = (800, 600)
        assert b.get_init_magfilter() == GL_NEAREST

    def test_double_scale_returns_nearest(self):
        b = _make_mock_backing()
        b.render_size = (1600, 1200)
        b.size = (800, 600)
        assert b.get_init_magfilter() == GL_NEAREST

    def test_non_integer_scale_returns_linear(self):
        b = _make_mock_backing()
        b.render_size = (1000, 750)
        b.size = (800, 600)
        assert b.get_init_magfilter() == GL_LINEAR


class TestGetBitDepth(unittest.TestCase):

    def test_zero_returns_24(self):
        b = _make_mock_backing(pixel_depth=0)
        assert b.get_bit_depth(0) == 24

    def test_passthrough(self):
        b = _make_mock_backing(pixel_depth=30)
        assert b.get_bit_depth(30) == 30

    def test_stored_bit_depth(self):
        b = _make_mock_backing(pixel_depth=24)
        assert b.bit_depth == 24


class TestRepr(unittest.TestCase):

    def test_repr_contains_wid(self):
        b = _make_mock_backing(wid=0x1234)
        s = repr(b)
        assert "GLWindowBacking" in s
        assert "0x1234" in s


class TestGetEncodingProperties(unittest.TestCase):

    def test_bit_depth_in_props(self):
        b = _make_mock_backing(pixel_depth=24)
        props = b.get_encoding_properties()
        assert props.get("encoding.bit-depth") == 24


class TestSwapFbos(unittest.TestCase):
    """swap_fbos() is pure Python reference-swapping — no GL context needed."""

    def _make_with_fbos(self):
        from xpra.opengl.backing import N_TEXTURES, TEX_FBO, TEX_TMP_FBO
        b = _make_mock_backing()
        b.offscreen_fbo = 1
        b.tmp_fbo = 2
        b.textures = list(range(N_TEXTURES))
        b.textures[TEX_FBO] = 10
        b.textures[TEX_TMP_FBO] = 20
        return b, TEX_FBO, TEX_TMP_FBO

    def test_swaps_fbo_handles(self):
        b, TEX_FBO, TEX_TMP_FBO = self._make_with_fbos()
        b.swap_fbos()
        assert b.offscreen_fbo == 2
        assert b.tmp_fbo == 1

    def test_swaps_texture_indices(self):
        b, TEX_FBO, TEX_TMP_FBO = self._make_with_fbos()
        b.swap_fbos()
        assert b.textures[TEX_FBO] == 20
        assert b.textures[TEX_TMP_FBO] == 10

    def test_double_swap_is_identity(self):
        b, TEX_FBO, TEX_TMP_FBO = self._make_with_fbos()
        b.swap_fbos()
        b.swap_fbos()
        assert b.offscreen_fbo == 1
        assert b.tmp_fbo == 2
        assert b.textures[TEX_FBO] == 10
        assert b.textures[TEX_TMP_FBO] == 20


class TestFailShader(unittest.TestCase):
    """fail_shader() raises RuntimeError; glDeleteShader is skipped if shader not registered."""

    def test_raises_runtime_error(self):
        b = _make_mock_backing()
        with self.assertRaises(RuntimeError) as cm:
            b.fail_shader("myshader", "compile failed")
        assert "myshader" in str(cm.exception)

    def test_bytes_error_decoded(self):
        b = _make_mock_backing()
        with self.assertRaises(RuntimeError) as cm:
            b.fail_shader("myshader", b"undefined variable")
        assert "undefined variable" in str(cm.exception)

    def test_error_text_in_exception(self):
        b = _make_mock_backing()
        with self.assertRaises(RuntimeError) as cm:
            b.fail_shader("s", "bad syntax on line 7")
        assert "bad syntax on line 7" in str(cm.exception)

    def test_strips_trailing_newlines(self):
        b = _make_mock_backing()
        with self.assertRaises(RuntimeError) as cm:
            b.fail_shader("s", "oops\n\r")
        # message should not end with literal \n\r
        assert str(cm.exception).rstrip()

    def test_no_gl_call_when_not_registered(self):
        """With no shader in self.shaders, glDeleteShader is never called (no GL context required)."""
        b = _make_mock_backing()
        b.shaders.clear()
        with self.assertRaises(RuntimeError):
            b.fail_shader("unregistered", "error")


class TestPresentFboLogic(unittest.TestCase):
    """present_fbo() context guard and pending_fbo_paint accumulation."""

    def test_no_context_raises(self):
        b = _make_mock_backing()
        with self.assertRaises(RuntimeError):
            b.present_fbo(None, 0, 0, 100, 100)

    def test_accumulates_pending_paint(self):
        b = _make_mock_backing()
        b.paint_screen = False     # prevent managed_present_fbo GL calls
        ctx = MagicMock()
        b.present_fbo(ctx, 10, 20, 100, 200)
        assert (10, 20, 100, 200) in b.pending_fbo_paint

    def test_multiple_rects_accumulated(self):
        b = _make_mock_backing()
        b.paint_screen = False
        ctx = MagicMock()
        b.present_fbo(ctx, 0, 0, 50, 50)
        b.present_fbo(ctx, 50, 0, 50, 50)
        assert len(b.pending_fbo_paint) == 2

    def test_flush_nonzero_does_not_call_managed(self):
        """With flush>0 and PAINT_FLUSH enabled, managed_present_fbo is deferred."""
        from unittest.mock import patch
        b = _make_mock_backing()
        b.paint_screen = True
        ctx = MagicMock()
        with patch("xpra.opengl.backing.PAINT_FLUSH", True):
            with patch.object(b, "managed_present_fbo") as mock_mgr:
                b.present_fbo(ctx, 0, 0, 100, 100, flush=1)
                mock_mgr.assert_not_called()

    def test_flush_zero_calls_managed(self):
        """With flush=0 and paint_screen=True, managed_present_fbo is called."""
        b = _make_mock_backing()
        b.paint_screen = True
        ctx = MagicMock()
        with patch.object(b, "managed_present_fbo") as mock_mgr:
            b.present_fbo(ctx, 0, 0, 100, 100, flush=0)
            mock_mgr.assert_called_once_with(ctx)


class TestDrawPointerLogic(unittest.TestCase):
    """draw_pointer() timeout and early-return guards (no GL context needed)."""

    def test_window_pointer_overlay(self):
        from time import monotonic
        from xpra.client.gtk3.window.pointer import PointerWindow
        from xpra.opengl.backing import TEX_CURSOR, N_TEXTURES
        now = monotonic()
        for pos in ((100, 200), (100, 200, 7, now - 1)):
            with self.subTest(pos=pos):
                b = _make_mock_backing()
                b.textures = [123] * N_TEXTURES
                b.cursor_data = (None, None, None, 16, 8, 4, 2)
                window = PointerWindow()
                window.connect = MagicMock()
                window.init_window(None, None)
                window._backing = b
                window.sp = lambda x, y: (round(x / 2), round(y / 2))
                window.timeout_add = MagicMock(return_value=1)
                with patch("xpra.client.gtk3.window.pointer.monotonic", return_value=now):
                    window.show_pointer_overlay(pos)
                with patch.object(b, "overlay_texture") as overlay:
                    b.draw_pointer(0.5, 0.5)
                overlay.assert_called_once_with(b.textures[TEX_CURSOR], 48, 99, 8, 4)
                self.assertEqual(b.pointer_overlay[2:4], (50, 100))
                self.assertEqual(b.pointer_overlay[4:], pos[2:] or (10, now))

    def test_expired_timeout_clears_overlay(self):
        from time import monotonic
        from xpra.opengl.backing import CURSOR_IDLE_TIMEOUT
        b = _make_mock_backing()
        start_time = monotonic() - CURSOR_IDLE_TIMEOUT - 1
        b.pointer_overlay = (100, 200, 0, 0, 0, start_time)
        b.draw_pointer()
        assert b.pointer_overlay == ()

    def test_no_cursor_data_returns_without_crash(self):
        from time import monotonic
        b = _make_mock_backing()
        b.pointer_overlay = (100, 200, 0, 0, 0, monotonic())
        b.cursor_data = ()     # no cursor — must not raise
        b.draw_pointer()
        assert b.pointer_overlay != ()    # not expired, so not cleared


class TestOverlayTextureLogic(unittest.TestCase):

    def test_blend_state_is_restored(self):
        from OpenGL.GL import (
            GL_FUNC_ADD, GL_FUNC_SUBTRACT, GL_FUNC_REVERSE_SUBTRACT,
            GL_ONE, GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA,
            GL_DST_ALPHA, GL_ONE_MINUS_DST_ALPHA, GL_DST_COLOR, GL_ONE_MINUS_DST_COLOR,
        )
        b = _make_mock_backing()
        old_equation = GL_FUNC_SUBTRACT, GL_FUNC_REVERSE_SUBTRACT
        old_function = GL_DST_ALPHA, GL_ONE_MINUS_DST_ALPHA, GL_DST_COLOR, GL_ONE_MINUS_DST_COLOR
        old_state = old_equation + old_function
        with (
            patch("xpra.opengl.backing.glGetIntegerv", side_effect=old_state),
            patch("OpenGL.GL.glIsEnabled", return_value=False),
            patch("OpenGL.GL.glEnable") as enable,
            patch("xpra.opengl.backing.glDisable") as disable,
            patch("OpenGL.GL.glBlendEquationSeparate") as blend_equation,
            patch("OpenGL.GL.glBlendFuncSeparate") as blend_function,
            patch.object(b, "combine_texture") as combine_texture,
        ):
            b.overlay_texture(1, 2, 3, 4, 5)

        enable.assert_called_once()
        disable.assert_called_once()
        assert blend_equation.call_args_list[0].args == (GL_FUNC_ADD, GL_FUNC_ADD)
        assert blend_equation.call_args_list[-1].args == old_equation
        assert blend_function.call_args_list[0].args == (
            GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA,
        )
        assert blend_function.call_args_list[-1].args == old_function
        combine_texture.assert_called_once_with("overlay", 2, 3, 4, 5, {"rgba": 1}, {})


class TestPaintBoxEarlyReturn(unittest.TestCase):
    """paint_box() with line_width=0 returns immediately with no GL calls."""

    def test_zero_line_width_is_noop(self):
        b = _make_mock_backing()
        b.paint_box_line_width = 0
        # would raise if it reached any GL code without a context
        b.paint_box("rgb24", 0, 0, 100, 100)

    def test_negative_line_width_is_noop(self):
        b = _make_mock_backing()
        b.paint_box_line_width = -1
        b.paint_box("h264", 10, 20, 80, 60)


class TestScrollPaints(unittest.TestCase):

    def test_negative_origin_is_clipped(self):
        from xpra.opengl.backing import N_TEXTURES
        b = _make_mock_backing()
        b.size = 100, 80
        b.offscreen_fbo = 10
        b.tmp_fbo = 11
        b.textures = list(range(N_TEXTURES))
        with (
            patch.object(b, "copy_fbo"),
            patch.object(b, "paint_box"),
            patch.object(b, "painted"),
            patch("xpra.opengl.backing.glBindFramebuffer"),
            patch("xpra.opengl.backing.glFramebufferTexture2D"),
            patch("xpra.opengl.backing.glReadBuffer"),
            patch("xpra.opengl.backing.glBindTexture"),
            patch("xpra.opengl.backing.glFlush"),
            patch("xpra.opengl.backing.glBlitFramebuffer") as blit,
        ):
            b.do_scroll_paints(object(), [(-10, -5, 30, 20, 5, 3)], 0, [])
        blit.assert_called_once_with(
            0, 80, 20, 65,
            5, 77, 25, 62,
            unittest.mock.ANY, unittest.mock.ANY,
        )

    def test_scroll_snapshot_is_restored_for_each_rectangle(self):
        from OpenGL.GL import GL_COLOR_ATTACHMENT0, GL_READ_FRAMEBUFFER, GL_TEXTURE_RECTANGLE
        from xpra.opengl.backing import N_TEXTURES, TEX_TMP_FBO
        b = _make_mock_backing()
        b.size = 100, 80
        b.offscreen_fbo = 10
        b.tmp_fbo = 11
        b.textures = list(range(N_TEXTURES))
        events = []

        def attached(framebuffer, attachment, target, texture, level):
            if framebuffer == GL_READ_FRAMEBUFFER and texture == b.textures[TEX_TMP_FBO]:
                assert attachment == GL_COLOR_ATTACHMENT0
                assert target == GL_TEXTURE_RECTANGLE
                assert level == 0
                events.append("snapshot")

        with (
            patch.object(b, "copy_fbo"),
            patch.object(b, "paint_box", side_effect=lambda *args: events.append("paint")),
            patch.object(b, "painted"),
            patch("xpra.opengl.backing.glBindFramebuffer"),
            patch("xpra.opengl.backing.glFramebufferTexture2D", side_effect=attached),
            patch("xpra.opengl.backing.glReadBuffer"),
            patch("xpra.opengl.backing.glBindTexture"),
            patch("xpra.opengl.backing.glFlush"),
            patch("xpra.opengl.backing.glBlitFramebuffer", side_effect=lambda *args: events.append("blit")),
        ):
            b.do_scroll_paints(object(), [(0, 0, 20, 20, 5, 0), (30, 20, 10, 10, 0, 5)], 0, [])

        assert events == ["snapshot", "blit", "paint", "snapshot", "blit", "paint"]


# ---------------------------------------------------------------------------
# GL context tests: require an actual OpenGL context.
# On Linux uses Xvfb + Mesa software rendering (LIBGL_ALWAYS_SOFTWARE=1).
# On macOS / Windows a display is assumed to already be present.
# ---------------------------------------------------------------------------

class TestNvdecErrors(unittest.TestCase):

    def test_buffer_errors(self):
        from xpra.util.objects import typedict
        # the exceptions raised by `PyObject_GetBuffer`:
        for error in (TypeError, BufferError):
            with self.subTest(error=error.__name__):
                b = _make_mock_backing()
                b.init_backing()
                decoder = MagicMock()
                decoder.get_type.return_value = "nvdec"
                decoder.decompress_image.side_effect = error("bad buffer")
                b._video_decoder = decoder
                b.video_decoder_restart_reason = MagicMock(return_value="")
                b.get_nvdec_spec = MagicMock()
                b.assign_cuda_context = MagicMock()
                # exceptions must not be swallowed by the mock context manager:
                b.assign_cuda_context.return_value.__exit__.return_value = False
                with patch.dict(sys.modules, {"pycuda": MagicMock(), "pycuda.driver": MagicMock()}):
                    painted = b.do_paint_nvdec_video(None, "h264", b"frame", 0, 0, 10, 10, typedict(), [])
                # the frame must go to the generic video decoder path instead:
                self.assertFalse(painted)
                decoder.decompress_image.assert_called_once()
                decoder.clean.assert_called_once_with()
                self.assertIsNone(b._video_decoder)


class TestGLInit(unittest.TestCase):

    xvfb = None
    env_context = None

    @classmethod
    def setUpClass(cls):
        import time
        if os.name == "posix" and sys.platform != "darwin":
            from xpra.util.env import OSEnvContext
            from unit.process_test_util import DisplayContext, ProcessTestUtil
            # the environment is restored in `tearDownClass`,
            # so that the tests running after this class
            # are not left with a `DISPLAY` pointing at the Xvfb we will have killed:
            cls.env_context = OSEnvContext(LIBGL_ALWAYS_SOFTWARE="1", GDK_BACKEND="x11")
            cls.env_context.__enter__()
            ProcessTestUtil.setUpClass()
            cls.ptu = ProcessTestUtil()
            cls.ptu.setUp()
            cls.xvfb = cls.ptu.start_Xvfb()
            os.environ["DISPLAY"] = cls.xvfb.display or ""
            try:
                from xpra.x11.bindings.wait_for_x_server import wait_for_x_server
                wait_for_x_server(cls.xvfb.display or "", 10)
            except ImportError:
                time.sleep(3)
            DisplayContext.open_display_source(cls.xvfb.display or "")

    @classmethod
    def tearDownClass(cls):
        if cls.xvfb:
            # close the display connection before killing the Xvfb, see `DisplayContext`:
            from unit.process_test_util import DisplayContext, ProcessTestUtil
            DisplayContext.close_display_source()
            cls.xvfb.terminate()
            cls.xvfb = None
            cls.ptu.tearDown()
            ProcessTestUtil.tearDownClass()
        if cls.env_context:
            cls.env_context.__exit__()
            cls.env_context = None

    def _make_gl_backing(self, window_alpha=False, pixel_depth=0):
        from xpra.os_util import gi_import
        from xpra.client.gtk3.opengl.drawing_area import GLDrawingArea
        Gtk = gi_import("Gtk")
        initialized, _ = Gtk.init_check()
        self.assertTrue(initialized, "Gtk failed to initialize on the test display")
        # Gtk.Window() checks the auto-init result cached before Xvfb was started:
        win = Gtk.Window.new(Gtk.WindowType.TOPLEVEL)
        win.set_default_size(256, 256)
        backing = GLDrawingArea(1, window_alpha, pixel_depth)
        backing.size = (256, 256)
        backing.render_size = (256, 256)
        win.add(backing._backing)
        win.show_all()
        GLib = gi_import("GLib")
        ctx = GLib.main_context_default()
        for _ in range(20):
            ctx.iteration(False)
        return backing, win

    def test_gl_init_runs(self):
        """GLDrawingArea can initialize an OpenGL context."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.gl_init(ctx)
                assert backing.gl_setup
        finally:
            backing.close()
            win.destroy()

    def test_init_textures(self):
        """init_textures() creates textures and fbos."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.init_textures()
                assert len(backing.textures) > 0
                assert backing.offscreen_fbo is not None
        finally:
            backing.close()
            win.destroy()

    def test_init_fbo(self):
        """init_fbo() initializes the framebuffer and clears it."""
        from xpra.opengl.backing import TEX_FBO
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.init_textures()
                    backing.init_fbo(TEX_FBO, backing.offscreen_fbo, 64, 64, GL_NEAREST)
        finally:
            backing.close()
            win.destroy()

    def test_gl_init_size_too_large(self):
        """gl_init() raises ValueError when texture size exceeds the GL maximum."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.size = (200000, 200000)
                    self.assertRaises(ValueError, backing.gl_init, ctx)
        finally:
            backing.close()
            win.destroy()

    def test_init_shaders(self):
        """init_shaders() compiles and links all fragment programs."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.init_textures()
                    backing.init_shaders()
                assert len(backing.programs) > 0
        finally:
            backing.close()
            win.destroy()

    def test_init_call(self):
        """init() updates render_size and resets gl_setup on size change."""
        backing, win = self._make_gl_backing()
        try:
            backing.gl_setup = True
            backing.size = (100, 100)
            backing.init(200, 150, 200, 150)
            assert backing.render_size == (200, 150)
            assert not backing.gl_setup
        finally:
            backing.close()
            win.destroy()

    def test_init_no_size_change(self):
        """init() does not reset gl_setup when size is unchanged."""
        backing, win = self._make_gl_backing()
        try:
            backing.gl_setup = True
            backing.size = (200, 150)
            backing.init(200, 150, 200, 150)
            assert backing.gl_setup
        finally:
            backing.close()
            win.destroy()

    # ------------------------------------------------------------------
    # Helper
    # ------------------------------------------------------------------

    def _full_gl_init(self, backing):
        """Run gl_init + init_shaders inside a context; return the context (or None)."""
        if ctx := backing.gl_context():
            with ctx:
                backing.gl_init(ctx)
                backing.init_shaders()
        return ctx

    # ------------------------------------------------------------------
    # packed RGB painting
    # ------------------------------------------------------------------

    def test_paint_rgbx_discards_padding_alpha(self):
        """The X component of BGRX and RGBX must not become backing alpha."""
        from OpenGL.GL import (
            glBindFramebuffer, glReadBuffer, glReadPixels,
            GL_READ_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RGBA, GL_UNSIGNED_BYTE,
        )
        from xpra.util.objects import typedict

        w, h = 2, 1
        backing, win = self._make_gl_backing(window_alpha=True, pixel_depth=32)
        backing.size = backing.render_size = (w, h)
        try:
            ctx = self._full_gl_init(backing)
            if not ctx:
                self.skipTest("no OpenGL context")
            test_data = {
                "BGRX": bytes((0x30, 0x20, 0x10, 0x00,
                               0x60, 0x50, 0x40, 0x7f)),
                "RGBX": bytes((0x10, 0x20, 0x30, 0x00,
                               0x40, 0x50, 0x60, 0x7f)),
            }
            expected = bytes((0x10, 0x20, 0x30, 0xff,
                              0x40, 0x50, 0x60, 0xff))
            for pixel_format, pixels in test_data.items():
                with ctx:
                    backing.do_paint_rgb(ctx, "test", pixel_format, pixels,
                                         0, 0, w, h, w, h, w * 4, typedict(), [])
                    glBindFramebuffer(GL_READ_FRAMEBUFFER, backing.offscreen_fbo)
                    glReadBuffer(GL_COLOR_ATTACHMENT0)
                    data = glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE)
                actual = bytes(data) if not isinstance(data, bytes) else data
                assert actual == expected, f"{pixel_format}: expected {expected!r}, got {actual!r}"
        finally:
            backing.close()
            win.destroy()

    # ------------------------------------------------------------------
    # planar painting
    # ------------------------------------------------------------------

    def test_paint_planar_10bit(self):
        """Painting 10-bit planar images must give back the expected colours."""
        import struct
        from OpenGL.GL import (
            glBindFramebuffer, glReadBuffer, glReadPixels,
            GL_READ_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RGBA, GL_UNSIGNED_BYTE,
        )
        from xpra.util.objects import typedict
        from xpra.codecs.image import ImageWrapper
        from xpra.codecs.constants import get_subsampling_divs
        # the pixel values are in BGRX byte order,
        # the colour names are just labels (as in `csc_colorspace_test`):
        test_data = {
            False: (
                ("black", "000000ff", 0x10, 0x80, 0x80),
                ("white", "ffffffff", 0xeb, 0x80, 0x80),
                ("green", "00ff00ff", 0x90, 0x36, 0x22),
                ("red", "ff0000ff", 0x29, 0xef, 0x6e),
                ("blue", "0000ffff", 0x52, 0x5a, 0xef),
                ("magenta", "ff00ffff", 0x6a, 0xc9, 0xdd),
            ),
            True: (
                ("black", "000000ff", 0x00, 0x80, 0x80),
                ("white", "ffffffff", 0xff, 0x80, 0x80),
                ("green", "00ff00ff", 0x95, 0x2c, 0x15),
                ("red", "ff0000ff", 0x1d, 0xff, 0x6b),
                ("blue", "0000ffff", 0x4d, 0x55, 0xff),
                ("magenta", "ff00ffff", 0x6a, 0xd4, 0xeb),
            ),
        }
        w = h = 64
        backing, win = self._make_gl_backing()
        backing.size = backing.render_size = (w, h)
        try:
            ctx = self._full_gl_init(backing)
            if not ctx:
                self.skipTest("no OpenGL context")
            for pixel_format in ("YUV420P10", "YUV422P10", "YUV444P10"):
                divs = get_subsampling_divs(pixel_format)
                for full_range, colors in test_data.items():
                    shader = f"{pixel_format}_to_RGB" + ("_FULL" if full_range else "")
                    for name, pixel, *yuv in colors:
                        planes = []
                        strides = []
                        for i, (xdiv, ydiv) in enumerate(divs):
                            pw = w // xdiv
                            # 8-bit sample scaled up to 10-bit, in 16-bit little-endian words:
                            planes.append(struct.pack("<H", yuv[i] << 2) * (pw * (h // ydiv)))
                            strides.append(pw * 2)
                        img = ImageWrapper(0, 0, w, h, planes, pixel_format, 24, strides,
                                           planes=ImageWrapper.PLANAR_3)
                        img.set_full_range(full_range)
                        with ctx:
                            backing.paint_planar(ctx, shader, "test", img, 0, 0, w, h, w, h,
                                                 typedict(), [])
                            glBindFramebuffer(GL_READ_FRAMEBUFFER, backing.offscreen_fbo)
                            glReadBuffer(GL_COLOR_ATTACHMENT0)
                            data = glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE)
                        bgrx = bytes.fromhex(pixel)
                        expected = (bgrx[2], bgrx[1], bgrx[0])
                        # `glReadPixels` gives us either bytes or a (h, w, 4) array,
                        # the image is a flat colour so any pixel will do:
                        first = data if isinstance(data, bytes) else data[0][0]
                        rgb = tuple(int(v) for v in first[:3])
                        delta = max(abs(a - b) for a, b in zip(rgb, expected))
                        info = f"{pixel_format} {name} full_range={full_range}"
                        assert delta <= 3, f"{info}: expected {expected} but got {rgb}"
        finally:
            backing.close()
            win.destroy()

    # ------------------------------------------------------------------
    # resize_fbo / copy_fbo / swap_fbos
    # ------------------------------------------------------------------

    def test_resize_fbo(self):
        """resize_fbo copies the existing FBO pixels onto a new-sized tmp FBO."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.gl_init(ctx)
                    # update size to simulate a window resize, then call resize_fbo
                    old_w, old_h = backing.size
                    new_w, new_h = old_w + 64, old_h + 32
                    backing.size = (new_w, new_h)
                    backing.render_size = (new_w, new_h)
                    backing.resize_fbo(ctx, old_w, old_h, new_w, new_h)
                assert backing.offscreen_fbo is not None
        finally:
            backing.close()
            win.destroy()

    def test_copy_fbo(self):
        """copy_fbo blits offscreen FBO into the tmp FBO without error."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.gl_init(ctx)
                    w, h = backing.size
                    backing.copy_fbo(w, h)
        finally:
            backing.close()
            win.destroy()

    def test_swap_fbos_gl(self):
        """swap_fbos() exchanges fbo handles and texture indices after full init."""
        from xpra.opengl.backing import TEX_FBO, TEX_TMP_FBO
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.gl_init(ctx)
                off_before = backing.offscreen_fbo
                tmp_before = backing.tmp_fbo
                tex_fbo_before = backing.textures[TEX_FBO]
                tex_tmp_before = backing.textures[TEX_TMP_FBO]
                backing.swap_fbos()
                assert backing.offscreen_fbo == tmp_before
                assert backing.tmp_fbo == off_before
                assert backing.textures[TEX_FBO] == tex_tmp_before
                assert backing.textures[TEX_TMP_FBO] == tex_fbo_before
        finally:
            backing.close()
            win.destroy()

    # ------------------------------------------------------------------
    # do_present_fbo / present_fbo / _present_fbo_catmull_rom
    # ------------------------------------------------------------------

    def test_do_present_fbo(self):
        """do_present_fbo renders the offscreen FBO to the display framebuffer."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.gl_init(ctx)
                    backing.pending_fbo_paint = [(0, 0, *backing.size)]
                    backing.do_present_fbo(ctx)
        finally:
            backing.close()
            win.destroy()

    def test_present_fbo(self):
        """present_fbo appends the rect and flushes through to do_present_fbo."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.gl_init(ctx)
                    backing.paint_screen = True
                    w, h = backing.size
                    backing.present_fbo(ctx, 0, 0, w, h, flush=0)
        finally:
            backing.close()
            win.destroy()

    def test_present_fbo_catmull_rom(self):
        """_present_fbo_catmull_rom runs when the upscale shader is available."""
        backing, win = self._make_gl_backing()
        try:
            ctx = self._full_gl_init(backing)
            if ctx and "upscale" in backing.programs:
                bw, bh = backing.size
                with ctx:
                    backing._present_fbo_catmull_rom(2.0, 2.0, 0, 0)
        finally:
            backing.close()
            win.destroy()

    # ------------------------------------------------------------------
    # save_fbo
    # ------------------------------------------------------------------

    def test_save_fbo(self):
        """save_fbo delegates to the utility function with correct arguments."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.gl_init(ctx)
                    with patch("xpra.opengl.backing.save_fbo") as mock_save:
                        backing.save_fbo()
                        mock_save.assert_called_once()
                        args = mock_save.call_args[0]
                        assert args[0] == backing.wid
                        assert args[3] == backing.size[0]
                        assert args[4] == backing.size[1]
        finally:
            backing.close()
            win.destroy()

    # ------------------------------------------------------------------
    # Alert overlays
    # ------------------------------------------------------------------

    def test_upload_alert_texture(self):
        """upload_alert_texture returns False gracefully when no icon is available."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := backing.gl_context():
                with ctx:
                    backing.gl_init(ctx)
                    result = backing.upload_alert_texture()
                    assert isinstance(result, bool)
                    # second call should return the cached result
                    result2 = backing.upload_alert_texture()
                    assert result2 == result
        finally:
            backing.close()
            win.destroy()

    def test_draw_alert_spinner(self):
        """draw_alert_spinner uses the fixed-color shader to draw NLINES sectors."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := self._full_gl_init(backing):
                with ctx:
                    backing.draw_alert_spinner()
                    backing.draw_alert_spinner(outer_pct=40)   # small-spinner variant
                    backing.draw_alert_spinner(outer_pct=90)   # big-spinner variant
        finally:
            backing.close()
            win.destroy()

    def test_draw_alert_shade(self):
        """draw_alert_shade blends a semi-transparent shade over the FBO."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := self._full_gl_init(backing):
                with ctx:
                    backing.draw_alert_shade()              # default shade=0.5
                    backing.draw_alert_shade(shade=0.2)     # dark-shade
                    backing.draw_alert_shade(shade=0.8)     # light-shade
        finally:
            backing.close()
            win.destroy()

    def test_draw_alert_icon(self):
        """draw_alert_icon completes without error; alert_uploaded is set to ±1."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := self._full_gl_init(backing):
                with ctx:
                    backing.draw_alert_icon()
                # alert_uploaded is either 1 (icon found & uploaded) or -1 (not found)
                assert backing.alert_uploaded != 0
        finally:
            backing.close()
            win.destroy()

    def test_draw_alert_icon_no_icon(self):
        """draw_alert_icon returns early and sets alert_uploaded=-1 when no icon exists."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := self._full_gl_init(backing):
                from xpra.client.gui.window.backing import WindowBackingBase
                with patch.object(WindowBackingBase, "get_alert_icon", return_value=(0, 0, None)):
                    with ctx:
                        backing.draw_alert_icon()
                    assert backing.alert_uploaded == -1
        finally:
            backing.close()
            win.destroy()

    # ------------------------------------------------------------------
    # draw_pointer
    # ------------------------------------------------------------------

    def test_draw_pointer_gl(self):
        """draw_pointer renders the cursor overlay texture at the pointer position."""
        from time import monotonic
        from xpra.opengl.backing import TEX_CURSOR
        from xpra.opengl.util import upload_rgba_texture
        backing, win = self._make_gl_backing()
        try:
            if ctx := self._full_gl_init(backing):
                cw, ch = 16, 16
                pixels = b"\x80\x80\x80\xff" * (cw * ch)
                with ctx:
                    upload_rgba_texture(int(backing.textures[TEX_CURSOR]), cw, ch, pixels)
                # cursor_data: (name, serial, pixel_seq, width, height, xhot, yhot, cursor_serial, pixels)
                backing.cursor_data = (None, None, None, cw, ch, 0, 0, None, pixels)
                backing.pointer_overlay = (50, 50, 0, 0, 0, monotonic())
                with ctx:
                    backing.draw_pointer()
        finally:
            backing.close()
            win.destroy()

    # ------------------------------------------------------------------
    # draw_border / paint_box
    # ------------------------------------------------------------------

    def test_draw_border(self):
        """draw_border blends a coloured rectangle around the FBO edges."""
        from xpra.client.gui.window_border import WindowBorder
        backing, win = self._make_gl_backing()
        try:
            if ctx := self._full_gl_init(backing):
                border = WindowBorder(shown=True, red=1.0, green=0.0, blue=0.0, alpha=0.6, size=4)
                with ctx:
                    backing.draw_border(border)
                    # small window: border larger than window forces single-rect mode
                    border_big = WindowBorder(shown=True, size=512)
                    backing.draw_border(border_big)
        finally:
            backing.close()
            win.destroy()

    def test_paint_box(self):
        """paint_box draws a debug rectangle around the painted region."""
        backing, win = self._make_gl_backing()
        try:
            if ctx := self._full_gl_init(backing):
                backing.paint_box_line_width = 2
                with ctx:
                    backing.paint_box("rgb24", 10, 20, 80, 60)
                    backing.paint_box("h264", 0, 0, *backing.size)
        finally:
            backing.close()
            win.destroy()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
