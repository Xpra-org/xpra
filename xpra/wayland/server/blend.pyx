# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# cython: language_level=3

from collections.abc import Sequence

from xpra.codecs.image import ImageWrapper

from libc.stdint cimport uint32_t
from libc.string cimport memset
from xpra.buffers.membuf cimport getbuf, MemBuf
from xpra.wayland.server.pixman cimport (
    pixman_image_t, pixman_transform_t, pixman_format_code_t,
    PIXMAN_a8r8g8b8, PIXMAN_x8r8g8b8, PIXMAN_a8b8g8r8, PIXMAN_x8b8g8r8,
    PIXMAN_OP_OVER, PIXMAN_REPEAT_PAD, PIXMAN_FILTER_BILINEAR,
    pixman_image_create_bits, pixman_image_unref,
    pixman_image_set_transform, pixman_image_set_filter, pixman_image_set_repeat,
    pixman_transform_init_scale, pixman_double_to_fixed,
    pixman_image_composite32,
)

# pixman names the components of native-endian pixels, ours are in memory order:
PIXMAN_FORMATS: dict[str, int] = {
    "BGRA": PIXMAN_a8r8g8b8,
    "BGRX": PIXMAN_x8r8g8b8,
    "RGBA": PIXMAN_a8b8g8r8,
    "RGBX": PIXMAN_x8b8g8r8,
}


cdef void blend_layer(pixman_image_t *dst, image, int x, int y, int w, int h):
    """ paint this image over the `dst` area found at `x`, `y`, scaled to `w` x `h` """
    cdef int iw = image.get_width()
    cdef int ih = image.get_height()
    cdef int stride = image.get_rowstride()
    cdef pixman_format_code_t pixman_format = PIXMAN_FORMATS[image.get_pixel_format()]
    cdef const unsigned char[::1] pixels = memoryview(image.get_plane(0)).cast("B")
    if iw <= 0 or ih <= 0 or stride < iw * 4 or stride % 4 or len(pixels) < (ih - 1) * <Py_ssize_t> stride + iw * 4:
        raise ValueError(f"invalid buffer for {image}: {len(pixels)} bytes")
    cdef pixman_transform_t transform
    cdef pixman_image_t *src = pixman_image_create_bits(pixman_format, iw, ih, <uint32_t *> &pixels[0], stride)
    if src == NULL:
        raise MemoryError(f"failed to create a pixman image for {image}")
    try:
        if (iw, ih) != (w, h):
            pixman_transform_init_scale(&transform, pixman_double_to_fixed(iw / <double> w),
                                        pixman_double_to_fixed(ih / <double> h))
            if not pixman_image_set_transform(src, &transform):
                raise MemoryError("failed to set the pixman transform")
            pixman_image_set_filter(src, PIXMAN_FILTER_BILINEAR, NULL, 0)
            # don't blend the edges with the transparent pixels found outside the image:
            pixman_image_set_repeat(src, PIXMAN_REPEAT_PAD)
        with nogil:
            pixman_image_composite32(PIXMAN_OP_OVER, src, NULL, dst, 0, 0, 0, 0, x, y, w, h)
    finally:
        pixman_image_unref(src)


def blend(layers: Sequence[tuple[ImageWrapper, tuple[int, int, int, int]]],
          int x, int y, int width, int height) -> ImageWrapper:
    """
    Returns the pixels which are visible in this area,
    the `layers` are the images and the area each one covers, bottom to top.
    The colours are premultiplied, wayland applications always use this.
    """
    if width <= 0 or height <= 0 or width > 32767 or height > 32767:
        raise ValueError(f"invalid size {width}x{height}")
    cdef int stride = width * 4
    cdef MemBuf buf = getbuf(<size_t> stride * height, 0)
    memset(<void *> buf.get_mem(), 0, <size_t> stride * height)
    cdef pixman_image_t *dst = pixman_image_create_bits(PIXMAN_a8r8g8b8, width, height,
                                                        <uint32_t *> buf.get_mem(), stride)
    if dst == NULL:
        raise MemoryError("failed to create the pixman destination image")
    opaque = False
    try:
        for image, (lx, ly, lw, lh) in layers:
            if lx >= x + width or ly >= y + height or lx + lw <= x or ly + lh <= y:
                continue
            blend_layer(dst, image, lx - x, ly - y, lw, lh)
            if "A" not in image.get_pixel_format():
                opaque |= lx <= x and ly <= y and lx + lw >= x + width and ly + lh >= y + height
    finally:
        pixman_image_unref(dst)
    return ImageWrapper(x, y, width, height, (memoryview(buf), ), "BGRX" if opaque else "BGRA", 32, stride)
