# This file is part of Xpra.
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Copyright (C) 2012 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

#cython: boundscheck=False, wraparound=False, initializedcheck=False, cdivision=True, always_allow_keywords=False

from typing import List, Tuple
from xpra.common import SizedBuffer
from xpra.codecs.constants import check_image_size, check_plane_buffer, MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS

from xpra.util.env import first_time
from xpra.util.str_fn import csv
from xpra.buffers.membuf cimport getbuf, MemBuf, buffer_context  # pylint: disable=syntax-error

from libc.stdint cimport uintptr_t, uint32_t, uint16_t, uint8_t

import struct
from xpra.log import Logger
log = Logger("encoding")


cdef inline unsigned int round8up(unsigned int n) noexcept nogil:
    return (n + 7) & ~7


cdef inline unsigned char clamp(int v) noexcept nogil:
    if v>255:
        return 255
    return <unsigned char> v


emptymem = memoryview(b"")


def bgr565_to_rgbx(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 2 == 0, "invalid buffer size: %s is not a multiple of 2" % len(buf)
    cdef const uint16_t *rgb565
    with buffer_context(buf) as bc:
        rgb565 = <const uint16_t*> (<uintptr_t> int(bc))
        return bgr565data_to_rgbx(rgb565, len(bc))


cdef memoryview bgr565data_to_rgbx(const uint16_t* rgb565, const int rgb565_len):
    if rgb565_len <= 0:
        return emptymem
    assert rgb565_len>0 and rgb565_len % 2 == 0, "invalid buffer size: %s is not a multiple of 2" % rgb565_len
    cdef MemBuf output_buf = getbuf(rgb565_len*2, 0)
    cdef uint32_t *rgbx = <uint32_t*> output_buf.get_mem()
    cdef uint16_t v
    cdef unsigned int l = rgb565_len//2
    with nogil:
        for i in range(l):
            v = rgb565[i]
            rgbx[i] = (<uint32_t> 0xff000000) | (((v & 0xF800) >> 8) | ((v & 0x07E0) << 5) | ((v & 0x001F) << 19))
    return memoryview(output_buf)


def bgr565_to_rgb(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 2 == 0, "invalid buffer size: %s is not a multiple of 2" % len(buf)
    cdef const uint16_t* rgb565
    with buffer_context(buf) as bc:
        rgb565 = <const uint16_t*> (<uintptr_t> int(bc))
        return bgr565data_to_rgb(rgb565, len(bc))


cdef memoryview bgr565data_to_rgb(const uint16_t* rgb565, const int rgb565_len):
    if rgb565_len <= 0:
        return emptymem
    assert rgb565_len>0 and rgb565_len % 2 == 0, "invalid buffer size: %s is not a multiple of 2" % rgb565_len
    cdef MemBuf output_buf = getbuf(rgb565_len*3//2, 0)
    cdef uint8_t *rgb = <uint8_t*> output_buf.get_mem()
    cdef uint32_t v, i
    cdef unsigned int l = rgb565_len//2
    with nogil:
        for i in range(l):
            v = rgb565[i]
            rgb[0] = (v & 0xF800) >> 8
            rgb[1] = (v & 0x07E0) >> 3
            rgb[2] = (v & 0x001F) << 3
            rgb += 3
    return memoryview(output_buf)


def bgr_to_rgb(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 3 == 0, "invalid buffer size: %s is not a multiple of 3" % len(buf)
    cdef const unsigned char* bgr
    with buffer_context(buf) as bc:
        bgr = <const unsigned char*> (<uintptr_t> int(bc))
        return bgrdata_to_rgb(bgr, len(bc))


cdef memoryview bgrdata_to_rgb(const unsigned char* bgr, const int bgr_len):
    if bgr_len <= 0:
        return emptymem
    assert bgr_len % 3 == 0, "invalid buffer size: %s is not a multiple of 3" % bgr_len
    cdef int mi = bgr_len // 3
    cdef MemBuf output_buf = getbuf(bgr_len, 0)
    cdef unsigned char* rgb = <unsigned char*> output_buf.get_mem()
    cdef int i = 0
    with nogil:
        for i in range(mi):
            rgb[0] = bgr[2]     #R
            rgb[1] = bgr[1]     #G
            rgb[2] = bgr[0]     #B
            rgb += 3
            bgr += 3
    return memoryview(output_buf)


cdef void check_r210_size(unsigned int w, unsigned int h, unsigned int dst_stride, unsigned int bpp):
    check_image_size(w, h, "r210 image")
    if w > MAX_IMAGE_PIXELS // h:
        raise ValueError(f"r210 image size {w}x{h} exceeds the {MAX_IMAGE_PIXELS} pixel limit")
    if w > dst_stride // bpp or dst_stride > MAX_IMAGE_DIMENSION * 8:
        raise ValueError(f"invalid r210 destination stride {dst_stride} for width {w}")
    if h > (MAX_IMAGE_PIXELS * 4) // dst_stride:
        raise ValueError(f"r210 destination buffer is too large for {w}x{h} with stride={dst_stride}")


def r210_to_rgba(buf: SizedBuffer,
                 const unsigned int w, const unsigned int h,
                 const unsigned int src_stride, const unsigned int dst_stride) -> memoryview:
    check_r210_size(w, h, dst_stride, 4)
    cdef unsigned int* r210
    with buffer_context(buf) as bc:
        check_plane_buffer(len(bc), w, h, src_stride, 4, "r210 source")
        r210 = <unsigned int*> (<uintptr_t> int(bc))
        return r210data_to_rgba(r210, w, h, src_stride, dst_stride)


cdef memoryview r210data_to_rgba(unsigned int* r210,
                      const unsigned int w, const unsigned int h,
                      const unsigned int src_stride, const unsigned int dst_stride):
    cdef MemBuf output_buf = getbuf(h*dst_stride, 0)
    cdef unsigned int* rgba = <unsigned int*> output_buf.get_mem()
    cdef unsigned int v, x, y = 0
    with nogil:
        for y in range(h):
            for x in range(w):
                v = r210[x]
                rgba[x] = (v&0x3fc00000) >> 22 | (v&0x000ff000) >> 4 | (v&0x000003fc) << 14 | ((v>>30)*85)<<24
            r210 = <unsigned int*> ((<uintptr_t> r210) + src_stride)
            rgba = <unsigned int*> ((<uintptr_t> rgba) + dst_stride)
    return memoryview(output_buf)


def r210_to_rgbx(buf: SizedBuffer,
                 const unsigned int w, const unsigned int h,
                 const unsigned int src_stride, const unsigned int dst_stride) -> memoryview:
    check_r210_size(w, h, dst_stride, 4)
    cdef unsigned int* r210
    with buffer_context(buf) as bc:
        check_plane_buffer(len(bc), w, h, src_stride, 4, "r210 source")
        r210 = <unsigned int*> (<uintptr_t> int(bc))
        return r210data_to_rgbx(r210, w, h, src_stride, dst_stride)


cdef memoryview r210data_to_rgbx(unsigned int* r210,
                      const unsigned int w, const unsigned int h,
                      const unsigned int src_stride, const unsigned int dst_stride):
    cdef MemBuf output_buf = getbuf(h*dst_stride, 0)
    cdef unsigned int* rgbx = <unsigned int*> output_buf.get_mem()
    cdef unsigned int v, x, y = 0
    with nogil:
        for y in range(h):
            for x in range(w):
                v = r210[x]
                rgbx[x] = (v&0x3fc00000) >> 22 | (v&0x000ff000) >> 4 | (v&0x000003fc) << 14 | <unsigned int> 0xff000000
            r210 = <unsigned int*> ((<uintptr_t> r210) + src_stride)
            rgbx = <unsigned int*> ((<uintptr_t> rgbx) + dst_stride)
    return memoryview(output_buf)


def r210_to_rgb(buf: SizedBuffer,
                const unsigned int w, const unsigned int h,
                const unsigned int src_stride, const unsigned int dst_stride) -> memoryview:
    check_r210_size(w, h, dst_stride, 3)
    cdef unsigned int* r210
    with buffer_context(buf) as bc:
        check_plane_buffer(len(bc), w, h, src_stride, 4, "r210 source")
        r210 = <unsigned int*> (<uintptr_t> int(bc))
        return r210data_to_rgb(r210, w, h, src_stride, dst_stride)


# white:  3fffffff
# red:    3ff00000
# green:     ffc00
# blue:        3ff
# black:         0
cdef memoryview r210data_to_rgb(unsigned int* r210,
                     const unsigned int w, const unsigned int h,
                     const unsigned int src_stride, const unsigned int dst_stride):
    cdef MemBuf output_buf = getbuf(h*dst_stride, 0)
    cdef unsigned char* rgba = <unsigned char*> output_buf.get_mem()
    cdef unsigned int i, v, y = 0
    with nogil:
        for y in range(h):
            i = y*dst_stride
            for x in range(w):
                v = r210[x]
                rgba[i+2] = (v&0x000003ff) >> 2
                rgba[i+1] = (v&0x000ffc00) >> 12
                rgba[i]   = (v&0x3ff00000) >> 22
                i += 3
            r210 = <unsigned int*> ((<uintptr_t> r210) + src_stride)
    return memoryview(output_buf)


def bgrx_to_rgb(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* bgrx
    with buffer_context(buf) as bc:
        bgrx = <const unsigned int*> (<uintptr_t> int(bc))
        return bgrxdata_to_rgb(bgrx, len(bc))


cdef memoryview bgrxdata_to_rgb(const unsigned int* bgrx, const int bgrx_len):
    if bgrx_len <= 0:
        return emptymem
    assert bgrx_len>0 and bgrx_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % bgrx_len
    #number of pixels:
    cdef int mi = bgrx_len//4
    #3 bytes per pixel:
    cdef MemBuf output_buf = getbuf(mi*3, 0)
    cdef unsigned char* rgb = <unsigned char*> output_buf.get_mem()
    cdef int si = 0, di = 0
    cdef unsigned int p
    with nogil:
        for si in range(mi):
            p = bgrx[si]
            rgb[di]   = (p>>16) & 0xFF          #R
            rgb[di+1] = (p>>8) & 0xFF           #G
            rgb[di+2] = p & 0xFF                #B
            di += 3
    return memoryview(output_buf)


def rgbx_to_rgb(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* rgbx
    with buffer_context(buf) as bc:
        rgbx = <const unsigned int*> (<uintptr_t> int(bc))
        return rgbxdata_to_rgb(rgbx, len(bc))


def rgba_to_rgb(buf: SizedBuffer) -> memoryview:
    #same: the 4th byte is dropped, whether it is padding or alpha
    return rgbx_to_rgb(buf)


cdef memoryview rgbxdata_to_rgb(const unsigned int* rgbx, const int rgbx_len):
    if rgbx_len <= 0:
        return emptymem
    assert rgbx_len>0 and rgbx_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % rgbx_len
    #number of pixels:
    cdef int mi = rgbx_len//4
    #3 bytes per pixel:
    cdef MemBuf output_buf = getbuf(mi*3, 0)
    cdef unsigned char* rgb = <unsigned char*> output_buf.get_mem()
    cdef int si = 0, di = 0
    cdef unsigned int p
    with nogil:
        for si in range(mi):
            p = rgbx[si]
            #the red byte comes first in `RGBX`, only the 4th byte is dropped:
            rgb[di]   = p & 0xFF                #R
            rgb[di+1] = (p>>8) & 0xFF           #G
            rgb[di+2] = (p>>16) & 0xFF          #B
            di += 3
    return memoryview(output_buf)


def rgb_to_bgrx(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 3 == 0, "invalid buffer size: %s is not a multiple of 3" % len(buf)
    cdef const unsigned char* rgb
    with buffer_context(buf) as bc:
        rgb = <const unsigned char*> (<uintptr_t> int(bc))
        return rgbdata_to_bgrx(rgb, len(bc))


cdef memoryview rgbdata_to_bgrx(const unsigned char *rgb, const int rgb_len):
    if rgb_len <= 0:
        return emptymem
    assert rgb_len>0 and rgb_len % 3 == 0, "invalid buffer size: %s is not a multiple of 3" % rgb_len
    #number of pixels:
    cdef int mi = rgb_len//3
    #4 bytes per pixel:
    cdef MemBuf output_buf = getbuf(mi*4, 0)
    cdef unsigned int* bgrx = <unsigned int*> output_buf.get_mem()
    cdef int si = 0, di = 0
    with nogil:
        while di < mi:
            #the blue byte comes first in `BGRX`, so the red and blue bytes must be swapped,
            #and the `X` byte must be set to `0xff`,
            #so that the pixel data is also valid as `BGRA`:
            bgrx[di] = rgb[si+2] | (rgb[si+1]<<8) | (rgb[si]<<16) | (<unsigned int> 0xff000000)
            di += 1
            si += 3
    return memoryview(output_buf)


def bgrx_to_l(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* bgrx
    with buffer_context(buf) as bc:
        bgrx = <const unsigned int*> (<uintptr_t> int(bc))
        return bgrxdata_to_l(bgrx, len(bc))


cdef memoryview bgrxdata_to_l(const unsigned int *bgrx, const int bgrx_len):
    if bgrx_len <= 0:
        return emptymem
    assert bgrx_len>0 and bgrx_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % bgrx_len
    #number of pixels:
    cdef int mi = bgrx_len//4
    #1 byte per pixel:
    cdef MemBuf output_buf = getbuf(mi, 0)
    cdef unsigned char* l = <unsigned char*> output_buf.get_mem()
    cdef int i = 0
    cdef unsigned int p
    cdef unsigned char r, g, b
    with nogil:
        for i in range(mi):
            p = bgrx[i]
            #the blue byte comes first in `BGRX`:
            b = p & 0xFF                #B
            g = (p>>8) & 0xFF           #G
            r = (p>>16) & 0xFF          #R
            l[i] = (r*3+b+g*4)>>3
    return memoryview(output_buf)


def bgr_to_l(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 3 == 0, "invalid buffer size: %s is not a multiple of 3" % len(buf)
    cdef const unsigned char* bgr
    with buffer_context(buf) as bc:
        bgr = <const unsigned char*> (<uintptr_t> int(bc))
        return rgbdata_to_l(bgr, len(bc), 2, 1, 0)


def rgb_to_l(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 3 == 0, "invalid buffer size: %s is not a multiple of 3" % len(buf)
    cdef const unsigned char* rgb
    with buffer_context(buf) as bc:
        rgb = <const unsigned char*> (<uintptr_t> int(bc))
        return rgbdata_to_l(rgb, len(bc), 0, 1, 2)


cdef memoryview rgbdata_to_l(const unsigned char *rgb, const int rgb_len,
                  const unsigned char rindex, const unsigned char gindex, const unsigned char bindex):
    if rgb_len <= 0:
        return emptymem
    assert rgb_len>0 and rgb_len % 3 == 0, "invalid buffer size: %s is not a multiple of 3" % rgb_len
    #number of pixels:
    cdef int mi = rgb_len//3
    #1 byte per pixel:
    cdef MemBuf output_buf = getbuf(mi, 0)
    cdef unsigned char* l = <unsigned char*> output_buf.get_mem()
    cdef int si = 0, di = 0
    cdef unsigned char r, g, b
    with nogil:
        for di in range(mi):
            r = rgb[si+rindex]
            g = rgb[si+gindex]
            b = rgb[si+bindex]
            l[di] = (r*3+b+g*4)>>3
            si += 3
    return memoryview(output_buf)


def bgra_to_la(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* bgra
    with buffer_context(buf) as bc:
        bgra = <const unsigned int*> (<uintptr_t> int(bc))
        return bgradata_to_la(bgra, len(bc))


cdef memoryview bgradata_to_la(const unsigned int *bgra, const int bgra_len):
    if bgra_len <= 0:
        return emptymem
    assert bgra_len>0 and bgra_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % bgra_len
    #number of pixels:
    cdef int mi = bgra_len//4
    #2 bytes per pixel:
    cdef MemBuf output_buf = getbuf(mi*2, 0)
    cdef unsigned char* la = <unsigned char*> output_buf.get_mem()
    cdef int si = 0, di = 0
    cdef unsigned int p
    cdef unsigned char r, g, b, a
    with nogil:
        for si in range(mi):
            p = bgra[si]
            #the blue byte comes first in `BGRA`:
            b = p & 0xFF
            g = (p>>8) & 0xFF
            r = (p>>16) & 0xFF
            a = (p>>24) & 0xFF
            la[di] = (r*3+b+g*4)>>3
            la[di+1] = a
            di += 2
    return memoryview(output_buf)


def argb_to_rgba(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* argb
    with buffer_context(buf) as bc:
        argb = <const unsigned int*> (<uintptr_t> int(bc))
        return argbdata_to_rgba(argb, len(bc))


cdef memoryview argbdata_to_rgba(const unsigned int* argb, const int argb_len):
    if argb_len <= 0:
        return emptymem
    assert argb_len>0 and argb_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % argb_len
    cdef int mi = argb_len//4
    cdef MemBuf output_buf = getbuf(argb_len, 0)
    cdef unsigned int* rgba = <unsigned int*> output_buf.get_mem()
    cdef int i = 0
    cdef unsigned int p
    with nogil:
        for i in range(mi):
            p = argb[i]
            rgba[i] = p>>8 | p<<24      #rotate right by 8 bits
    return memoryview(output_buf)


def argb_to_rgb(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* argb
    with buffer_context(buf) as bc:
        argb = <const unsigned int*> (<uintptr_t> int(bc))
        return argbdata_to_rgb(argb, len(bc))


cdef memoryview argbdata_to_rgb(const unsigned int* argb, const int argb_len):
    if argb_len <= 0:
        return emptymem
    assert argb_len>0 and argb_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % argb_len
    #number of pixels:
    cdef int mi = argb_len//4
    #3 bytes per pixel:
    cdef MemBuf output_buf = getbuf(mi*3, 0)
    cdef unsigned char* rgb = <unsigned char*> output_buf.get_mem()
    cdef int si = 0, di = 0
    cdef unsigned int p
    with nogil:
        for si in range(mi):
            p = argb[si]
            rgb[di]   = (p>>8)&0xFF             #R
            rgb[di+1] = (p>>16)&0xFF            #G
            rgb[di+2] = (p>>24)&0xFF            #B
            di += 3
    return memoryview(output_buf)


def bgra_to_rgb222(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned char* bgra
    with buffer_context(buf) as bc:
        bgra = <const unsigned char*> (<uintptr_t> int(bc))
        return bgradata_to_rgb222(bgra, len(bc))


cdef memoryview bgradata_to_rgb222(const unsigned char* bgra, const int bgra_len):
    if bgra_len <= 0:
        return emptymem
    assert bgra_len>0 and bgra_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % bgra_len
    #number of pixels:
    cdef int mi = bgra_len//4                #@DuplicateSignature
    #1 byte per pixel:
    cdef MemBuf output_buf = getbuf(mi, 0)
    cdef unsigned char* rgb = <unsigned char*> output_buf.get_mem()
    cdef int di = 0, si = 0                  #@DuplicateSignature
    with nogil:
        while si < bgra_len:
            rgb[di] = ((bgra[si+2]>>2) & 0x30) | ((bgra[si+1]>>4) & 0xC) | ((bgra[si]>>6) & 0x3)
            di += 1
            si += 4
    return memoryview(output_buf)


def bgra_to_rgb(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* bgra
    with buffer_context(buf) as bc:
        bgra = <const unsigned int*> (<uintptr_t> int(bc))
        return bgrxdata_to_rgb(bgra, len(bc))


def bgra_to_rgba(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* bgra
    with buffer_context(buf) as bc:
        bgra = <const unsigned int*> (<uintptr_t> int(bc))
        return bgradata_to_rgba(bgra, len(bc))


cdef memoryview bgradata_to_rgba(const unsigned int* bgra, const int bgra_len):
    if bgra_len <= 0:
        return emptymem
    assert bgra_len>0 and bgra_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % bgra_len
    cdef int mi = bgra_len//4
    cdef MemBuf output_buf = getbuf(bgra_len, 0)
    cdef unsigned int* rgba = <unsigned int*> output_buf.get_mem()
    cdef int i = 0
    cdef unsigned int p
    with nogil:
        for i in range(mi):
            p = bgra[i]
            rgba[i] = (p>>16) & 0xff | p & 0xff00 | (p & 0xff)<<16 | p&(<unsigned int>0xff000000)
    return memoryview(output_buf)


def rgba_to_bgra(buf: SizedBuffer) -> memoryview:
    #same: just a swap
    return bgra_to_rgba(buf)


def bgra_to_rgbx(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned char* bgra
    with buffer_context(buf) as bc:
        bgra = <const unsigned char*> (<uintptr_t> int(bc))
        return bgradata_to_rgbx(bgra, len(bc))


cdef memoryview bgradata_to_rgbx(const unsigned char* bgra, const int bgra_len):
    if bgra_len <= 0:
        return emptymem
    assert bgra_len>0 and bgra_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % bgra_len
    #same number of bytes:
    cdef MemBuf output_buf = getbuf(bgra_len, 0)
    cdef unsigned char* rgbx = <unsigned char*> output_buf.get_mem()
    cdef int i = 0                      #@DuplicateSignature
    with nogil:
        while i < bgra_len:
            rgbx[i]   = bgra[i+2]           #R
            rgbx[i+1] = bgra[i+1]           #G
            rgbx[i+2] = bgra[i]             #B
            rgbx[i+3] = 0xff                #X
            i += 4
    return memoryview(output_buf)


#the padding byte lives at offset 3 in both `RGBX` and `BGRX`,
#this is the mask that makes it opaque, whatever the native endianness:
cdef unsigned int XMASK = struct.unpack(b"=L", b"\0\0\0\xff")[0]


def rgbx_to_rgba(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef const unsigned int* rgbx
    with buffer_context(buf) as bc:
        rgbx = <const unsigned int*> (<uintptr_t> int(bc))
        return rgbxdata_to_rgba(rgbx, len(bc))


def bgrx_to_bgra(buf: SizedBuffer) -> memoryview:
    #same: only the padding byte is touched, and it is at the same offset in both formats
    return rgbx_to_rgba(buf)


def rgbx_to_bgrx(buf: SizedBuffer) -> memoryview:
    #same swap as bgra_to_rgba: only the R and B bytes are exchanged,
    #the G byte and the padding/alpha byte (untouched either way) stay put
    return bgra_to_rgba(buf)


def bgrx_to_rgbx(buf: SizedBuffer) -> memoryview:
    #the swap is its own inverse:
    return rgbx_to_bgrx(buf)


def rgbx_to_bgra(buf: SizedBuffer) -> memoryview:
    #same swap as bgra_to_rgbx: R and B are exchanged
    #and the padding byte (undefined in `RGBX`) is forced opaque
    return bgra_to_rgbx(buf)


cdef memoryview rgbxdata_to_rgba(const unsigned int* rgbx, const int rgbx_len):
    if rgbx_len <= 0:
        return emptymem
    assert rgbx_len>0 and rgbx_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % rgbx_len
    #same number of bytes, only the padding byte changes:
    #its value is undefined in `RGBX`, so it must be made opaque
    #before the data can be used as `RGBA`
    cdef int mi = rgbx_len//4
    cdef MemBuf output_buf = getbuf(rgbx_len, 0)
    cdef unsigned int* rgba = <unsigned int*> output_buf.get_mem()
    cdef int i
    with nogil:
        for i in range(mi):
            rgba[i] = rgbx[i] | XMASK
    return memoryview(output_buf)


def premultiply_argb(buf: SizedBuffer) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    # b is a Python buffer object
    cdef unsigned int *argb
    with buffer_context(buf) as bc:
        argb = <unsigned int*> (<uintptr_t> int(bc))
        return do_premultiply_argb(argb, len(bc))


cdef memoryview do_premultiply_argb(unsigned int *buf, Py_ssize_t argb_len):
    # cbuf contains non-premultiplied ARGB32 data in native-endian.
    # We convert to premultiplied ARGB32 data
    cdef unsigned char a, r, g, b                #@DuplicateSignature
    cdef unsigned int argb                      #@DuplicateSignature
    assert argb_len>0 and argb_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % argb_len
    cdef MemBuf output_buf = getbuf(argb_len, 0)
    cdef unsigned int* argb_out = <unsigned int*> output_buf.get_mem()
    cdef int i                                  #@DuplicateSignature
    with nogil:
        for 0 <= i < argb_len // 4:
            argb = buf[i]
            a = (argb >> 24) & 0xff
            r = (argb >> 16) & 0xff
            r = r * a // 255
            g = (argb >> 8) & 0xff
            g = g * a // 255
            b = (argb >> 0) & 0xff
            b = b * a // 255
            argb_out[i] = (a << 24) | (r << 16) | (g << 8) | (b << 0)
    return memoryview(output_buf)


def unpremultiply_argb(buf) -> memoryview:
    assert len(buf) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(buf)
    cdef unsigned int *argb
    with buffer_context(buf) as bc:
        argb = <unsigned int*> (<uintptr_t> int(bc))
        return do_unpremultiply_argb(argb, len(bc))


# precalculate indexes in native endianness:
tmp = struct.pack(b"=L", 0 + 1*(2**8) + 2*(2**16) + 3*(2**24))
# little endian will give 0, 1, 2, 3
# big endian should give 3, 2, 1, 0 (untested)
cdef unsigned char B = tmp.index(b'\0')
cdef unsigned char G = tmp.index(b'\1')
cdef unsigned char R = tmp.index(b'\2')
cdef unsigned char A = tmp.index(b'\3')


cdef memoryview do_unpremultiply_argb(unsigned int * argb_in, Py_ssize_t argb_len):
    # cbuf contains non-premultiplied ARGB32 data in native-endian.
    # We convert to premultiplied ARGB32 data
    cdef unsigned char a, r, g, b                #@DuplicateSignature
    cdef unsigned int argb                      #@DuplicateSignature
    assert argb_len>0 and argb_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % argb_len
    cdef MemBuf output_buf = getbuf(argb_len, 0)
    cdef unsigned char* argb_out = <unsigned char*> output_buf.get_mem()
    cdef int i                                  #@DuplicateSignature
    with nogil:
        for 0 <= i < argb_len // 4:
            argb = argb_in[i]
            a = (argb >> 24) & 0xff
            r = (argb >> 16) & 0xff
            g = (argb >> 8) & 0xff
            b = (argb >> 0) & 0xff
            if a!=0:
                r = clamp(r * 255 // a)
                g = clamp(g * 255 // a)
                b = clamp(b * 255 // a)
            else:
                r = 0
                g = 0
                b = 0
            #we could use struct pack to avoid endianness issues
            #but this is python 2.5 onwards only and is probably slower:
            #struct.pack_into(b"=BBBB", argb_out, i*4, b, g, r, a)
            argb_out[i*4+B] = b
            argb_out[i*4+G] = g
            argb_out[i*4+R] = r
            argb_out[i*4+A] = a
    return memoryview(output_buf)


def alpha(image) -> memoryview:
    pixel_format = image.get_pixel_format()
    cdef char i = pixel_format.find("A")
    if i<0 or i>=4:
        return emptymem
    pixels = image.get_pixels()
    assert pixels, "failed to get pixels from %s" % image
    assert len(pixels) % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % len(pixels)
    cdef const unsigned char* rgba
    with buffer_context(pixels) as bc:
        rgba = <const unsigned char*> (<uintptr_t> int(bc))
        return alpha_data(rgba, len(bc), i)


cdef memoryview alpha_data(const unsigned char* rgba, const int rgba_len, const char index):
    if rgba_len <= 0:
        return emptymem
    assert rgba_len>0 and rgba_len % 4 == 0, "invalid buffer size: %s is not a multiple of 4" % rgba_len
    cdef MemBuf output_buf = getbuf(rgba_len//4, 0)
    cdef unsigned char* alpha = <unsigned char*> output_buf.get_mem()
    cdef int di = 0, si = index
    cdef unsigned int p
    with nogil:
        while si < rgba_len:
            alpha[di] = rgba[si]
            si += 4
            di += 1
    return memoryview(output_buf)


def argb_swap(image, rgb_formats, supports_transparency=False) -> bool:
    """ use the argb codec to do the RGB byte swapping """
    pixel_format = image.get_pixel_format()
    #try to fallback to argb module
    #if we have one of the target pixel formats:
    pixels = image.get_pixels()
    assert pixels, "failed to get pixels from %s" % image
    cdef unsigned int rs = image.get_rowstride()
    cdef unsigned int w
    cdef unsigned int h
    def checkstride(div=4):
        if rs%div:
            raise ValueError(f"invalid rowstride for {pixel_format}, {rs} is not a multiple of {div}")
    def set_pixel_format(pixel_format):
        image.set_pixel_format(pixel_format)
        image.set_bytesperpixel(len(pixel_format))
    if pixel_format=="r210":
        checkstride()
        #r210 never contains any transparency at present
        #if supports_transparency and "RGBA" in rgb_formats:
        #    log("argb_swap: r210_to_rgba for %s on %s", pixel_format, type(pixels))
        #    image.set_pixels(r210_to_rgba(pixels))
        #    image.set_pixel_format("RGBA")
        #    return True
        w = image.get_width()
        h = image.get_height()
        if "RGB" in rgb_formats:
            log("argb_swap: r210_to_rgb for %s on %s", pixel_format, type(pixels))
            image.set_pixels(r210_to_rgb(pixels, w, h, rs, w*3))
            set_pixel_format("RGB")
            image.set_rowstride(w*3)
            return True
        if "RGBX" in rgb_formats:
            log("argb_swap: r210_to_rgbx for %s on %s", pixel_format, type(pixels))
            image.set_pixels(r210_to_rgbx(pixels, w, h, rs, w*4))
            set_pixel_format("RGBX")
            image.set_rowstride(w*4)
            return True
    elif pixel_format=="BGR565":
        checkstride(2)
        if "RGB" in rgb_formats:
            log("argb_swap: bgr565_to_rgb for %s on %s", pixel_format, type(pixels))
            image.set_pixels(bgr565_to_rgb(pixels))
            set_pixel_format("RGB")
            image.set_rowstride(rs*3//2)
            return True
        if "RGBX" in rgb_formats:
            log("argb_swap: bgr565_to_rgbx for %s on %s", pixel_format, type(pixels))
            image.set_pixels(bgr565_to_rgbx(pixels))
            set_pixel_format("RGBX")
            image.set_rowstride(rs*2)
            return True
    elif pixel_format in ("BGRX", "BGRA"):
        checkstride()
        if pixel_format=="BGRX" and "L" in rgb_formats:
            log("argb_swap: bgrx_to_l for %s on %s", pixel_format, type(pixels))
            image.set_pixels(bgrx_to_l(pixels))
            set_pixel_format("L")
            #`L` uses a single byte per pixel:
            image.set_rowstride(rs//4)
            return True
        if pixel_format=="BGRA" and "LA" in rgb_formats:
            log("argb_swap: bgra_to_la for %s on %s", pixel_format, type(pixels))
            image.set_pixels(bgra_to_la(pixels))
            set_pixel_format("LA")
            #`LA` uses two bytes per pixel:
            image.set_rowstride(rs//2)
            return True
        if pixel_format=="BGRA" and supports_transparency and "RGBA" in rgb_formats:
            log("argb_swap: bgra_to_rgba for %s on %s", pixel_format, type(pixels))
            image.set_pixels(bgra_to_rgba(pixels))
            set_pixel_format("RGBA")
            return True
        if "RGB" in rgb_formats:
            log("argb_swap: bgra_to_rgb for %s on %s", pixel_format, type(pixels))
            image.set_pixels(bgra_to_rgb(pixels))
            set_pixel_format("RGB")
            image.set_rowstride(rs*3//4)
            return True
        if "RGBX" in rgb_formats:
            log("argb_swap: bgra_to_rgbx for %s on %s", pixel_format, type(pixels))
            image.set_pixels(bgra_to_rgbx(pixels))
            set_pixel_format("RGBX")
            return True
    elif pixel_format in ("XRGB", "ARGB"):
        checkstride()
        if pixel_format=="ARGB" and supports_transparency and "RGBA" in rgb_formats:
            log("argb_swap: argb_to_rgba for %s on %s", pixel_format, type(pixels))
            image.set_pixels(argb_to_rgba(pixels))
            set_pixel_format("RGBA")
            return True
        if "RGB" in rgb_formats:
            log("argb_swap: argb_to_rgb for %s on %s", pixel_format, type(pixels))
            image.set_pixels(argb_to_rgb(pixels))
            set_pixel_format("RGB")
            image.set_rowstride(rs*3//4)
            return True
    elif pixel_format in ("RGBA", "RGBX"):
        checkstride()
        if supports_transparency and "BGRA" in rgb_formats:
            log("argb_swap: %s_to_bgra for %s on %s", pixel_format.lower(), pixel_format, type(pixels))
            if pixel_format == "RGBA":
                image.set_pixels(rgba_to_bgra(pixels))
            else:
                image.set_pixels(rgbx_to_bgra(pixels))
            set_pixel_format("BGRA")
            #both formats use 4 bytes per pixel: the rowstride is unchanged
            return True
        if "RGB" in rgb_formats:
            #the red byte already comes first, only the 4th byte must be dropped:
            log("argb_swap: rgbx_to_rgb for %s on %s", pixel_format, type(pixels))
            image.set_pixels(rgbx_to_rgb(pixels))
            set_pixel_format("RGB")
            image.set_rowstride(rs*3//4)
            return True
        if "BGRX" in rgb_formats:
            #the R and B bytes are swapped, the padding/alpha byte is carried through unchanged:
            log("argb_swap: rgbx_to_bgrx for %s on %s", pixel_format, type(pixels))
            image.set_pixels(rgbx_to_bgrx(pixels))
            set_pixel_format("BGRX")
            return True
    elif pixel_format=="RGB":
        checkstride(3)
        if "BGRX" in rgb_formats:
            log("argb_swap: rgb_to_bgrx for %s on %s", pixel_format, type(pixels))
            image.set_pixels(rgb_to_bgrx(pixels))
            set_pixel_format("BGRX")
            image.set_rowstride(rs//3*4)
            return True
    warning_key = "format-not-handled-%s" % pixel_format
    if first_time(warning_key):
        log.warn("Warning: no matching argb function,")
        log.warn(" cannot convert %r to one of: %s", pixel_format, csv(rgb_formats))
    return False


def bit_to_rectangles(buf, unsigned int w, unsigned int h) -> List[Tuple[int,int,int,int]]:
    check_image_size(w, h, "bitmap")
    if w > MAX_IMAGE_PIXELS // h:
        raise ValueError(f"bitmap size {w}x{h} exceeds the {MAX_IMAGE_PIXELS} pixel limit")
    cdef const unsigned char* bits
    with buffer_context(buf) as bc:
        if len(bc) < ((w + 7) // 8) * h:
            raise ValueError(f"bitmap buffer is too small for {w}x{h}")
        bits = <const unsigned char*> (<uintptr_t> int(bc))
        return bitdata_to_rectangles(bits, len(bc), w, h)


cdef list bitdata_to_rectangles(const unsigned char* bitdata, const int bitdata_len,
                           const unsigned int w, const unsigned int h):
    rectangles = []
    cdef unsigned int rowstride = round8up(w)//8
    cdef unsigned char b
    cdef unsigned int start, end, x, y
    for y in range(h):
        x = 0
        b = 0
        while x<w:
            #find the first black pixel,
            if b==0:
                #if there are no left-overs in b then
                #we can move 8 pixels at a time (1 byte):
                while x<w and bitdata[y*rowstride+x//8]==0:
                    x += 8
                if x>=w:
                    break
                #there is a black pixel in this byte (8 pixels):
                b = bitdata[y*rowstride+x//8]
                assert b!=0
            while (b & (1<<(7-x%8)))==0:
                x += 1
            if x>=w:
                break
            start = x
            end = 0
            #clear this bit so that `b` only has the pixels we have not dealt with yet:
            b &= ~(1<<(7-x%8))
            x += 1
            #find the next white pixel,
            #first, continue searching in the current byte:
            while (x%8)>0:
                if (b & (1<<(7-x%8)))==0:
                    end = x
                    break
                b &= ~(1<<(7-x%8))
                x += 1
            if x>=w:
                end = x = w
            if end==0:
                #now we can move 8 pixels at a time (1 byte):
                while x<w and bitdata[y*rowstride+x//8]==0xff:
                    x += 8
                if x>=w:
                    end = x = w
                else:
                    #there is a white pixel in this byte (8 pixels):
                    b = bitdata[y*rowstride+x//8]
                    while b & (1<<(7-x%8)):
                        #clear this bit so we can continue looking for black pixels in b
                        #when we re-enter the loop at the top
                        b &= ~(1<<(7-x%8))
                        x += 1
                    if x>w:
                        x = w
                    end = x
            if start<end:
                rectangles.append((start, y, end-start, 1))
            if b==0:
                #nothing left in this byte, continue with the next one:
                x = round8up(x)
    return rectangles


cdef tuple plane_range(plane: SizedBuffer, unsigned int width, unsigned int stride, unsigned int height):
    check_image_size(width, height, "plane")
    cdef unsigned char minv = 255
    cdef unsigned char maxv = 0
    cdef unsigned char value
    cdef const unsigned char *plane_buf
    with buffer_context(plane) as buf:
        check_plane_buffer(len(buf), width, height, stride, 1, "plane")
        plane_buf = <unsigned char *> (<uintptr_t> int(buf))
        for y in range(height):
            for x in range(width):
                value = plane_buf[y*stride + x]
                if value < minv:
                    minv = value
                if value > maxv:
                    maxv = value
    return minv, maxv


cdef void show_plane_range(name, plane: SizedBuffer, unsigned int width, unsigned int stride, unsigned int height):
    minv, maxv = plane_range(plane, width, stride, height)
    log.info("%s plane: min=%s, max=%s", name, minv, maxv)


def get_plane_range(plane: SizedBuffer, int width, int stride, int height) -> Tuple[int, int]:
    """ get the min and max values of a plane """
    return plane_range(plane, width, stride, height)
