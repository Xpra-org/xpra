# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from collections.abc import Buffer
from time import monotonic

from xpra.common import roundup
from xpra.util.env import numpy_import_context
from xpra.codecs.image import ImageWrapper
from xpra.log import Logger

log = Logger("cuda")

# this module is only imported by nvfbc.capture_*
# and it may wait for CUDA initialization to complete here:
with numpy_import_context("CUDA image wrapper import", True):
    from numpy import byte  # @UnresolvedImport
    from pycuda.driver import (
        pagelocked_empty,
        memcpy_dtoh_async,
        mem_alloc,
        mem_get_info,
        Memcpy2D,
        Stream,
        LogicError,
    )


class CUDAImageWrapper(ImageWrapper):

    def __init__(self, *args):
        super().__init__(*args)
        self.stream = None
        self.cuda_device_buffer = None
        self.cuda_context = None
        self.buffer_size = 0

    def wait_for_stream(self) -> None:
        s = self.stream
        if s and not s.is_done():
            self.stream.synchronize()

    def may_download(self) -> None:
        with self._lock:
            ctx = self.cuda_context
            if self.pixels or not ctx or self.freed:
                return
            assert self.cuda_device_buffer, "bug: no device buffer"
            start = monotonic()
            ctx.push()
            host_buffer = pagelocked_empty(self.buffer_size, dtype=byte)  # pylint: disable=no-member
            memcpy_dtoh_async(host_buffer, self.cuda_device_buffer, self.stream)  # pylint: disable=no-member
            self.wait_for_stream()
            self.pixels = (host_buffer.tobytes(),)
            elapsed = monotonic() - start
            if elapsed > 0:
                mbs = self.buffer_size / elapsed / 1024 / 1024
            else:
                mbs = 9999
            log("may_download() from %#x to %s, size=%s, elapsed=%ims - %iMB/s",
                int(self.cuda_device_buffer), host_buffer, self.buffer_size,
                int(1000 * elapsed), mbs)
            self.free_cuda()
            ctx.pop()

    def freeze(self) -> bool:
        # this image is already a copy when we get it
        return True

    def get_gpu_buffer(self):
        self.wait_for_stream()
        return self.cuda_device_buffer

    def has_pixels(self) -> bool:
        return bool(self.pixels)

    def get_plane(self, i: int) -> Buffer:
        self.may_download()
        return super().get_plane(i)

    def clone_pixel_data(self) -> None:
        self.may_download()
        super().clone_pixel_data()

    def get_sub_image(self, x, y, w, h):
        self.may_download()
        return super().get_sub_image(x, y, w, h)

    def free_cuda_device_buffer(self) -> None:
        cdb = self.cuda_device_buffer
        if not cdb:
            return
        log("%s.free_cuda() cuda_device_buffer=%#x", self, int(cdb or 0))
        self.cuda_device_buffer = None
        cdb.free()

    def free_cuda(self) -> None:
        self.free_cuda_device_buffer()
        self.stream = None
        self.cuda_context = None
        self.buffer_size = 0

    def free(self) -> None:
        with self._lock:
            self.free_cuda()
            super().free()

    def clean(self) -> None:
        try:
            self.wait_for_stream()
        except LogicError:  # pylint: disable=no-member @UndefinedVariable
            log("%s.clean()", self, exc_info=True)
        self.free()


def copy_cuda_area(src: int, src_pitch: int, x: int, y: int, width: int, height: int,
                   pixel_format: str, Bpp: int, cuda_context) -> CUDAImageWrapper:
    """
    Copy an area of the packed pixels found at the CUDA device address `src` to a new image,
    which owns its device memory. The CUDA context must be active.
    """
    stream = Stream()
    dst_pitch = roundup(width * Bpp, 16)
    buffer_size = height * dst_pitch
    cuda_device_buffer = mem_alloc(buffer_size)
    if not cuda_device_buffer:
        raise MemoryError(f"failed to allocate {buffer_size} bytes of CUDA device memory")
    free, total = mem_get_info()
    log("copy_cuda_area: %ix%i at %i,%i from %#x to %#x, size=%i, pitch=%i, device memory: free=%iMB, total=%iMB",
        width, height, x, y, src, int(cuda_device_buffer), buffer_size, dst_pitch,
        free // 1024 // 1024, total // 1024 // 1024)
    copy = Memcpy2D()
    copy.set_src_device(src)
    copy.src_x_in_bytes = x * Bpp
    copy.src_y = y
    copy.src_pitch = src_pitch
    copy.width_in_bytes = width * Bpp
    copy.height = height
    copy.set_dst_device(cuda_device_buffer)
    copy.dst_x_in_bytes = 0
    copy.dst_y = 0
    copy.dst_pitch = dst_pitch
    copy(stream)
    image = CUDAImageWrapper(0, 0, width, height, (), pixel_format, Bpp * 8, dst_pitch, Bpp,
                             ImageWrapper.PACKED, False, None)
    image.stream = stream
    image.cuda_device_buffer = cuda_device_buffer
    image.cuda_context = cuda_context
    image.buffer_size = buffer_size
    return image
