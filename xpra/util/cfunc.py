# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.


def makefunc(func, argtypes, restype):
    """
    Declare the signature of a `ctypes` function, ie:
    `CloseHandle = makefunc(kernel32.CloseHandle, [HANDLE], BOOL)`

    Always use this instead of setting `argtypes` and `restype` directly:
    `ctypes` silently ignores misspelled attributes, and then the arguments are not checked or converted.
    Use `None` for the `argtypes` that cannot be declared, and for the `restype` of `void` functions.
    """
    func.argtypes = argtypes
    func.restype = restype
    return func
