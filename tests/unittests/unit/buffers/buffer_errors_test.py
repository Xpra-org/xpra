#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from collections.abc import Callable
from importlib import import_module
from types import NoneType

from xpra.util.objects import typedict

SIZE = 4096


class NotABuffer:
    def __len__(self):
        return SIZE


def released() -> memoryview:
    m = memoryview(bytes(SIZE))
    m.release()
    return m


def strided() -> memoryview:
    return memoryview(bytes(SIZE * 2))[::2]


class BufferErrorsTest(unittest.TestCase):
    """
    Invalid buffers must raise the exception from `PyObject_GetBuffer`,
    and not a `SystemError` because we raised another one on top of it.
    """

    def verify(self, module: str, call: Callable, errors: dict[Callable, type[Exception]]) -> None:
        try:
            mod = import_module(module)
        except ImportError:
            return
        for make_invalid, error in errors.items():
            with self.subTest(module=module, invalid=make_invalid.__name__):
                with self.assertRaises(error):
                    call(mod, make_invalid())

    def test_direct(self):
        valid = bytes(SIZE)
        for module, call in (
            ("xpra.buffers.cyxor", lambda m, v: m.xor_str(v, valid)),
            ("xpra.buffers.cyxor", lambda m, v: m.xor_str(valid, v)),
            ("xpra.net.lz4.lz4", lambda m, v: m.compress(v)),
            ("xpra.net.lz4.lz4", lambda m, v: m.decompress(v)),
            ("xpra.net.zstd.zstd", lambda m, v: m.compress(v)),
            ("xpra.net.zstd.zstd", lambda m, v: m.decompress(v)),
            ("xpra.net.brotli.compressor", lambda m, v: m.compress(v)),
            ("xpra.net.brotli.decompressor", lambda m, v: m.decompress(v)),
            ("xpra.net.rencodeplus.rencodeplus", lambda m, v: m.dumps((v, ))),
            ("xpra.codecs.jpeg.decoder", lambda m, v: m.decompress_to_rgb(v, typedict())),
            ("xpra.codecs.jpeg.decoder", lambda m, v: m.decompress_to_yuv(v, typedict())),
        ):
            self.verify(module, call, {NotABuffer: TypeError, strided: BufferError, released: ValueError})

    def test_buffer_context(self):
        for module, call in (
            ("xpra.codecs.webp.decoder", lambda m, v: m.decompress_to_rgb(v, typedict())),
            ("xpra.codecs.avif.decoder", lambda m, v: m.decompress(v, typedict())),
            ("xpra.net.websockets.mask", lambda m, v: m.hybi_mask(b"1234", v)),
        ):
            self.verify(module, call, {
                NotABuffer: TypeError, strided: BufferError, released: ValueError,
                NoneType: TypeError, bytes: ValueError,
            })

    def test_buffer_context_class(self):
        # the win32 client uses this class directly:
        def enter(m, v):
            with m.BufferContext(v):
                """ entering the context is enough """
        self.verify("xpra.buffers.membuf", enter, {
            NotABuffer: TypeError, strided: BufferError, released: ValueError,
            NoneType: TypeError, int: TypeError,
        })
        # only accepts `MemBuf` instances:
        self.verify("xpra.buffers.membuf", lambda m, v: m.MemBufContext(v), {
            NotABuffer: TypeError, NoneType: TypeError, bytes: TypeError,
        })


def main():
    unittest.main()


if __name__ == '__main__':
    main()
