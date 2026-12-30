# This file is part of Xpra.
# Copyright (C) 2017 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from ctypes import WinDLL  # @UnresolvedImport
from ctypes.wintypes import HANDLE, HDC, BOOL

from xpra.util.cfunc import makefunc

HGLRC = HANDLE

opengl32 = WinDLL("opengl32", use_last_error=True)

wglCreateContext = makefunc(opengl32.wglCreateContext, [HDC], HGLRC)

wglMakeCurrent = makefunc(opengl32.wglMakeCurrent, [HDC, HANDLE], BOOL)

wglDeleteContext = makefunc(opengl32.wglDeleteContext, [HGLRC], BOOL)
