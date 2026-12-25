#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest

try:
    from xpra.net.zstd import zstd
except ImportError:
    zstd = None

INVALID_INPUTS = (None, True, 1, 1.2, [1, 2], (1, 2), object())

TEST_INPUTS = (b"", b"\0", b"hello", b"*" * 1024, b"+" * 1024 * 1024, os.urandom(300 * 1024))


@unittest.skipIf(zstd is None, "zstd is not available")
class TestZstd(unittest.TestCase):

    @staticmethod
    def stream_compress(*chunks: bytes) -> bytes:
        # the content size is not known when the first chunk is compressed,
        # so it will be missing from the frame header
        c = zstd.stream_compressor()
        return b"".join(c.compress(chunk) for chunk in chunks) + c.compress(b"", end_frame=True)

    def test_libversions(self) -> None:
        version = zstd.get_version()
        self.assertEqual(len(version), 3)
        self.assertGreaterEqual(version, (1, 4))
        self.assertEqual(zstd.get_version_string(), ".".join(str(v) for v in version))

    def test_roundtrip(self) -> None:
        for level in (1, 5, 10):
            for data in TEST_INPUTS:
                for wrapper in (bytes, bytearray, memoryview):
                    with self.subTest(level=level, size=len(data), wrapper=wrapper):
                        cdata = zstd.compress(wrapper(data), level)
                        self.assertLessEqual(len(cdata), zstd.compressor().bound(len(data)))
                        self.assertEqual(bytes(zstd.decompress(wrapper(cdata))), data)

    def test_context_reuse(self) -> None:
        c = zstd.compressor()
        d = zstd.decompressor()
        for data in TEST_INPUTS:
            self.assertEqual(bytes(d.decompress(c.compress(data))), data)

    def test_invalid_input(self) -> None:
        for v in INVALID_INPUTS:
            for fn in (
                zstd.compress, zstd.decompress,
                zstd.stream_compressor().compress, zstd.stream_decompressor().decompress,
            ):
                with self.subTest(value=v, fn=fn):
                    with self.assertRaises(TypeError):
                        fn(v)

    def test_invalid_data(self) -> None:
        for data in (b"", b"\0", b"hello", b"\xff" * 1024):
            for fn in (zstd.decompress, zstd.decompressor().decompress):
                with self.subTest(data=data[:16], fn=fn):
                    with self.assertRaises(ValueError):
                        fn(data)
        # shorter input could be the start of a valid frame:
        for data in (b"hello", b"\xff" * 1024):
            with self.subTest(data=data[:16]):
                with self.assertRaises(ValueError):
                    zstd.stream_decompressor().decompress(data)

    def test_truncated(self) -> None:
        data = os.urandom(4096)
        for name, cdata in {
            "sized": bytes(zstd.compress(data)),
            "stream": self.stream_compress(data[:1000], data[1000:]),
        }.items():
            for size in (1, 4, 8, len(cdata) // 2, len(cdata) - 1):
                with self.subTest(name=name, size=size):
                    with self.assertRaises(ValueError):
                        zstd.decompress(cdata[:size])

    def test_limit(self) -> None:
        size = 1024 * 1024
        data = b"\0" * size
        for name, cdata in {
            "sized": zstd.compress(data),
            "stream": self.stream_compress(data[:1000], data[1000:]),
        }.items():
            with self.subTest(name=name):
                self.assertEqual(bytes(zstd.decompress(cdata, size)), data)
                with self.assertRaises(ValueError):
                    zstd.decompress(cdata, size - 1)

    def test_stream_roundtrip(self) -> None:
        for data in TEST_INPUTS:
            with self.subTest(size=len(data)):
                cdata = self.stream_compress(data[:1000], data[1000:])
                # no content size, so this requires the streaming decompressor:
                with self.assertRaises(ValueError):
                    zstd.decompressor().decompress(cdata)
                self.assertEqual(zstd.stream_decompressor().decompress(cdata), data)
                self.assertEqual(zstd.decompress(cdata), data)

    def test_stream_partial(self) -> None:
        for data in TEST_INPUTS:
            sized = bytes(zstd.compress(data))
            stream = self.stream_compress(data[:1000], data[1000:])
            for cdata in (sized, stream):
                for chunk_size in (1, 7, 1000, 200 * 1024):
                    if len(cdata) // chunk_size > 10000:
                        continue
                    with self.subTest(size=len(data), chunk_size=chunk_size):
                        d = zstd.stream_decompressor()
                        self.assertFalse(d.complete)
                        value = b""
                        for i in range(0, len(cdata), chunk_size):
                            self.assertFalse(d.complete)
                            value += d.decompress(cdata[i:i + chunk_size])
                        self.assertTrue(d.complete)
                        # don't use `assertEqual`, the diff would be huge:
                        self.assertTrue(value == data, "data does not match the original")
                        # no data, no change:
                        for _ in range(32):
                            self.assertEqual(d.decompress(b""), b"")
                        self.assertTrue(d.complete)

    def test_stream_partial_flushed(self) -> None:
        # flushed data must be available before the end of the frame:
        c = zstd.stream_compressor()
        d = zstd.stream_decompressor()
        for data in (b"hello", b"*" * 1024 * 1024, os.urandom(1024)):
            self.assertTrue(d.decompress(c.compress(data) + c.flush()) == data)
            self.assertFalse(d.complete)
        self.assertEqual(d.decompress(c.compress(b"", end_frame=True)), b"")
        self.assertTrue(d.complete)

    def test_stream_flush(self) -> None:
        c = zstd.stream_compressor(5)
        cdata = c.compress(b"hello")
        flushed = c.flush()
        self.assertTrue(flushed)
        cdata += flushed + c.compress(b" world", end_frame=True)
        self.assertEqual(zstd.decompress(cdata), b"hello world")

    def test_stream_reset(self) -> None:
        c = zstd.stream_compressor()
        c.compress(b"discarded")
        c.reset()
        cdata = c.compress(b"hello", end_frame=True)
        d = zstd.stream_decompressor()
        with self.assertRaises(ValueError):
            d.decompress(b"invalid data")
        d.reset()
        self.assertEqual(d.decompress(cdata), b"hello")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
