#!/usr/bin/env python3
# ABOUTME: Fuzzes native image loops with adversarial dimensions, strides and short pixel buffers.
# ABOUTME: AddressSanitizer detects reads and writes beyond the supplied buffers.

# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import struct
import sys

import atheris

with atheris.instrument_imports():
    from xpra.codecs.argb.argb import r210_to_rgba, r210_to_rgbx, r210_to_rgb, bit_to_rectangles, get_plane_range
    from xpra.net.mmap.io import mmap_read

TARGETS = (r210_to_rgba, r210_to_rgbx, r210_to_rgb, bit_to_rectangles, get_plane_range, mmap_read)


def TestOneInput(data: bytes) -> None:
    if len(data) < 17:
        return
    target = data[0] % len(TARGETS)
    width, height, src_stride, dst_stride = struct.unpack_from("<IIII", data, 1)
    pixels = data[17:17 + 16384]
    try:
        if target < 3:
            result = TARGETS[target](pixels, width, height, src_stride, dst_stride)
            assert len(result) == height * dst_stride
        elif target == 3:
            TARGETS[target](pixels, width, height)
        elif target == 4:
            TARGETS[target](pixels, width, src_stride, height)
        else:
            area = bytearray(64)
            chunks = ((width, height),) if data[17:18] != b"\x01" else ((width, height), (src_stride, dst_stride))
            result, free = mmap_read(area, *chunks)
            assert len(result) == sum(length for _offset, length in chunks)
            free()
    except (ValueError, OverflowError):
        return


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
