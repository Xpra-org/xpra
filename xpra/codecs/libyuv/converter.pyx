# This file is part of Xpra.
# Copyright (C) 2013 Arthur Huillet
# Copyright (C) 2012 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

#cython: wraparound=False

from time import monotonic
from typing import Any
from collections.abc import Sequence

from xpra.log import Logger
log = Logger("csc", "libyuv")

from xpra.util.str_fn import csv
from xpra.util.objects import typedict
from xpra.util.env import envbool
from xpra.codecs.constants import check_supported, check_no_scaling, get_subsampling_divs, get_plane_name, CSCSpec, check_image_size, check_plane_buffer, MAX_IMAGE_PIXELS
from xpra.codecs.image import ImageWrapper
from cpython.buffer cimport PyBUF_WRITE
from cpython.memoryview cimport PyMemoryView_FromMemory
from xpra.buffers.membuf cimport getbuf, MemBuf, memalign, memfree, buffer_context    # pylint: disable=syntax-error

from xpra.codecs.argb.argb cimport show_plane_range
from libc.stdint cimport uint8_t, uintptr_t


cdef uint8_t SHOW_PLANE_RANGES = envbool("XPRA_SHOW_PLANE_RANGES", False)


cdef extern from "libyuv/convert_argb.h" namespace "libyuv":
    #RGBX / RGBA source (`ABGR` in libyuv's own naming: R,G,B,A/pad in memory)
    #byte-swapped to `ARGB` (ie: BGRX/BGRA) - a SIMD shuffle, not a real conversion:
    int ABGRToARGB(const uint8_t* src_abgr,
               int src_stride_abgr,
               uint8_t* dst_argb,
               int dst_stride_argb,
               int width,
               int height) nogil

    #full range NV12 and YUV420P to XBGR need the explicit matrix variants (the plain functions use studio range):
    struct YuvConstants:
        pass
    const YuvConstants kYuvJPEGConstants
    const YuvConstants kYvuJPEGConstants

    int NV12ToRGB24Matrix(const uint8_t* src_y, int src_stride_y,
                          const uint8_t* src_uv, int src_stride_uv,
                          uint8_t* dst_rgb24, int dst_stride_rgb24,
                          const YuvConstants* yuvconstants,
                          int width, int height) nogil
    int NV12ToARGBMatrix(const uint8_t* src_y, int src_stride_y,
                         const uint8_t* src_uv, int src_stride_uv,
                         uint8_t* dst_argb, int dst_stride_argb,
                         const YuvConstants* yuvconstants,
                         int width, int height) nogil
    #NV12 to ABGR is NV21 to ARGB with the mirrored (`Yvu`) matrix:
    int NV21ToARGBMatrix(const uint8_t* src_y, int src_stride_y,
                         const uint8_t* src_vu, int src_stride_vu,
                         uint8_t* dst_argb, int dst_stride_argb,
                         const YuvConstants* yuvconstants,
                         int width, int height) nogil
    #NV12 to RAW (R,G,B in memory) is NV21 to RGB24 with the mirrored (`Yvu`) matrix:
    int NV21ToRGB24Matrix(const uint8_t* src_y, int src_stride_y,
                          const uint8_t* src_vu, int src_stride_vu,
                          uint8_t* dst_rgb24, int dst_stride_rgb24,
                          const YuvConstants* yuvconstants,
                          int width, int height) nogil

cdef extern from "libyuv/convert_from_argb.h" namespace "libyuv":
    #int BGRAToI420(const uint8_t* src_frame, ...
    #this is actually BGRX for little endian systems:
    int ARGBToI420(const uint8_t* src_frame, int src_stride_frame,
               uint8_t* dst_y, int dst_stride_y,
               uint8_t* dst_u, int dst_stride_u,
               uint8_t* dst_v, int dst_stride_v,
               int width, int height) nogil

    int ARGBToJ420(const uint8_t* src_frame, int src_stride_frame,
               uint8_t* dst_y, int dst_stride_y,
               uint8_t* dst_u, int dst_stride_u,
               uint8_t* dst_v, int dst_stride_v,
               int width, int height) nogil

    int ARGBToNV12(const uint8_t* src_argb, int src_stride_argb,
                   uint8_t* dst_y, int dst_stride_y,
                   uint8_t* dst_uv, int dst_stride_uv,
                   int width, int height) nogil

    #RGBX / RGBA source (`ABGR` in libyuv's own naming), native paths:
    int ABGRToNV12(const uint8_t* src_abgr, int src_stride_abgr,
                   uint8_t* dst_y, int dst_stride_y,
                   uint8_t* dst_uv, int dst_stride_uv,
                   int width, int height) nogil

    #libyuv's `RGB24` is B,G,R in memory (`BGR`), and `RAW` is R,G,B (`RGB`):
    int NV12ToRGB24(const uint8_t* src_y, int src_stride_y,
                    const uint8_t* src_uv, int src_stride_uv,
                    uint8_t* dst_rgb24, int dst_stride_rgb24,
                    int width, int height) nogil

    int NV12ToRAW(const uint8_t* src_y, int src_stride_y,
                  const uint8_t* src_uv, int src_stride_uv,
                  uint8_t* dst_raw, int dst_stride_raw,
                  int width, int height) nogil

    int NV12ToARGB(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_uv, int src_stride_uv,
                   uint8_t* dst_argb, int dst_stride_argb,
                   int width, int height) nogil

    int NV12ToABGR(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_uv,int src_stride_uv,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int I420ToRGB24(const uint8_t* src_y, int src_stride_y,
                    const uint8_t* src_u, int src_stride_u,
                    const uint8_t* src_v, int src_stride_v,
                    uint8_t* dst_rgb24, int dst_stride_rgb24,
                    int width, int height) nogil

    int J420ToRGB24(const uint8_t* src_y, int src_stride_y,
                    const uint8_t* src_u, int src_stride_u,
                    const uint8_t* src_v, int src_stride_v,
                    uint8_t* dst_rgb24, int dst_stride_rgb24,
                    int width, int height) nogil

    int I420ToRAW(const uint8_t* src_y, int src_stride_y,
                  const uint8_t* src_u, int src_stride_u,
                  const uint8_t* src_v, int src_stride_v,
                  uint8_t* dst_raw, int dst_stride_raw,
                  int width, int height) nogil

    int J420ToRAW(const uint8_t* src_y, int src_stride_y,
                  const uint8_t* src_u, int src_stride_u,
                  const uint8_t* src_v, int src_stride_v,
                  uint8_t* dst_raw, int dst_stride_raw,
                  int width, int height) nogil

    int I420ToRGBA(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_rgba, int dst_stride_rgba,
                   int width, int height) nogil
    #libyuv's `RGBA` is A,B,G,R in memory, ie: XBGR
    int I420ToRGBAMatrix(const uint8_t* src_y, int src_stride_y,
                         const uint8_t* src_u, int src_stride_u,
                         const uint8_t* src_v, int src_stride_v,
                         uint8_t* dst_rgba, int dst_stride_rgba,
                         const YuvConstants* yuvconstants,
                         int width, int height) nogil

    int I420ToABGR(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int J420ToABGR(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int I420ToARGB(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int J420ToARGB(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int I444ToARGB(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_argb, int dst_stride_argb,
                   int width, int height) nogil

    int I444ToABGR(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int I422ToARGB(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_argb, int dst_stride_argb,
                   int width, int height) nogil

    int I422ToABGR(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int J422ToARGB(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_argb, int dst_stride_argb,
                   int width, int height) nogil

    int J422ToABGR(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int J444ToARGB(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_argb, int dst_stride_argb,
                   int width, int height) nogil

    int J444ToABGR(const uint8_t* src_y, int src_stride_y,
                   const uint8_t* src_u, int src_stride_u,
                   const uint8_t* src_v, int src_stride_v,
                   uint8_t* dst_abgr, int dst_stride_abgr,
                   int width, int height) nogil

    int ARGBToI444(const uint8_t* src_argb, int src_stride_argb,
                   uint8_t* dst_y, int dst_stride_y,
                   uint8_t* dst_u, int dst_stride_u,
                   uint8_t* dst_v, int dst_stride_v,
                   int width, int height) nogil


cdef extern from *:
    """
    #include <memory>
    #include <new>
    #include <libyuv/version.h>
    #include <libyuv/convert_argb.h>
    #include <libyuv/convert_from_argb.h>
    #include <libyuv/planar_functions.h>
    #include <libyuv/cpu_id.h>
    #ifndef LIBYUV_VERSION
    #define LIBYUV_VERSION 0
    #endif
    static inline void xpra_libyuv_workarounds() {
    #if LIBYUV_VERSION == 1904 && defined(__aarch64__)
        // `ARGBToI444` gives the wrong colours when it uses the i8mm instructions:
        libyuv::MaskCpuFlags(~libyuv::kCpuHasNeonI8MM);
    #endif
    }
    static inline int xpra_YUY2ToARGB(const uint8_t* src, int src_stride,
                                     uint8_t* dst, int dst_stride,
                                     int width, int height, int full_range) {
        if (!full_range) {
            return libyuv::YUY2ToARGB(src, src_stride, dst, dst_stride, width, height);
        }
    #if LIBYUV_VERSION >= 1885
        return libyuv::YUY2ToARGBMatrix(src, src_stride, dst, dst_stride,
                                       &libyuv::kYuvJPEGConstants, width, height);
    #else
        // Unpack one 4:2:2 row at a time to preserve chroma with a single scratch row.
        const size_t uv_width = (static_cast<size_t>(width) + 1) / 2;
        std::unique_ptr<uint8_t[]> row(new (std::nothrow) uint8_t[width + 2 * uv_width]);
        if (!row) {
            return -1;
        }
        uint8_t* y = row.get();
        uint8_t* u = y + width;
        uint8_t* v = u + uv_width;
        for (int i = 0; i < height; ++i) {
            int r = libyuv::YUY2ToI422(src, 0, y, 0, u, 0, v, 0, width, 1);
            if (r != 0) {
                return r;
            }
            r = libyuv::J422ToARGB(y, 0, u, 0, v, 0, dst, 0, width, 1);
            if (r != 0) {
                return r;
            }
            src += src_stride;
            dst += dst_stride;
        }
        return 0;
    #endif
    }
    static inline int xpra_libyuv_has_ARGBToJ444(void) {
    #if LIBYUV_VERSION >= 1910
        return 1;
    #else
        return 0;
    #endif
    }
    static inline int xpra_ARGBToJ444(const uint8_t* src_argb, int src_stride_argb,
                                      uint8_t* dst_y, int dst_stride_y,
                                      uint8_t* dst_u, int dst_stride_u,
                                      uint8_t* dst_v, int dst_stride_v,
                                      int width, int height) {
    #if LIBYUV_VERSION >= 1910
        return libyuv::ARGBToJ444(src_argb, src_stride_argb,
                                  dst_y, dst_stride_y,
                                  dst_u, dst_stride_u,
                                  dst_v, dst_stride_v,
                                  width, height);
    #else
        return libyuv::ARGBToI444(src_argb, src_stride_argb,
                                  dst_y, dst_stride_y,
                                  dst_u, dst_stride_u,
                                  dst_v, dst_stride_v,
                                  width, height);
    #endif
    }
    static inline int xpra_libyuv_has_ABGRToJ420(void) {
    #if LIBYUV_VERSION >= 1840
        return 1;
    #else
        return 0;
    #endif
    }
    static inline int xpra_ABGRToJ420(const uint8_t* src_abgr, int src_stride_abgr,
                                      uint8_t* dst_y, int dst_stride_y,
                                      uint8_t* dst_u, int dst_stride_u,
                                      uint8_t* dst_v, int dst_stride_v,
                                      int width, int height) {
    #if LIBYUV_VERSION >= 1840
        return libyuv::ABGRToJ420(src_abgr, src_stride_abgr,
                                  dst_y, dst_stride_y,
                                  dst_u, dst_stride_u,
                                  dst_v, dst_stride_v,
                                  width, height);
    #else
        return -1;
    #endif
    }
    """
    int xpra_YUY2ToARGB(const uint8_t* src, int src_stride,
                        uint8_t* dst, int dst_stride,
                        int width, int height, int full_range) nogil
    void xpra_libyuv_workarounds()
    int xpra_libyuv_has_ARGBToJ444()
    int xpra_ARGBToJ444(const uint8_t* src_argb, int src_stride_argb,
                        uint8_t* dst_y, int dst_stride_y,
                        uint8_t* dst_u, int dst_stride_u,
                        uint8_t* dst_v, int dst_stride_v,
                        int width, int height) nogil
    int xpra_libyuv_has_ABGRToJ420()
    int xpra_ABGRToJ420(const uint8_t* src_abgr, int src_stride_abgr,
                        uint8_t* dst_y, int dst_stride_y,
                        uint8_t* dst_u, int dst_stride_u,
                        uint8_t* dst_v, int dst_stride_v,
                        int width, int height) nogil


cdef int to_full_range_nv12(const uint8_t* src, int stride, int abgr,
                            uint8_t* dst_y, int dst_stride_y,
                            uint8_t* dst_uv, int dst_stride_uv,
                            int width, int height) noexcept nogil:
    # libyuv has no full range `*ToJNV12` for ARGB or ABGR input,
    # so convert to J420 with temporary U and V planes, then interleave them:
    cdef int uv_width = (width + 1) // 2
    cdef int uv_height = (height + 1) // 2
    cdef size_t uv_size = (<size_t> uv_width) * (<size_t> uv_height)
    cdef uint8_t *uv_buffer = <uint8_t*> memalign(uv_size * 2)
    if uv_buffer == NULL:
        return -1
    cdef uint8_t *u = uv_buffer
    cdef uint8_t *v = uv_buffer + uv_size
    cdef int r
    if abgr:
        r = xpra_ABGRToJ420(src, stride, dst_y, dst_stride_y, u, uv_width, v, uv_width, width, height)
    else:
        r = ARGBToJ420(src, stride, dst_y, dst_stride_y, u, uv_width, v, uv_width, width, height)
    if r == 0:
        MergeUVPlane(u, uv_width, v, uv_width, dst_uv, dst_stride_uv, uv_width, uv_height)
    memfree(uv_buffer)
    return r


cdef extern from "libyuv/scale.h" namespace "libyuv":
    ctypedef enum FilterMode:
        kFilterNone
        kFilterBilinear
        kFilterBox
    void ScalePlane(const uint8_t* src, int src_stride,
                int src_width, int src_height,
                uint8_t* dst, int dst_stride,
                int dst_width, int dst_height,
                FilterMode filtering) nogil

cdef extern from "libyuv/scale_argb.h" namespace "libyuv":
    int ARGBScale(const uint8_t* src_argb,
              int src_stride_argb,
              int src_width,
              int src_height,
              uint8_t* dst_argb,
              int dst_stride_argb,
              int dst_width,
              int dst_height,
              FilterMode filtering) nogil

cdef extern from "libyuv/planar_functions.h" namespace "libyuv":
    int ARGBGrayTo(const uint8_t* src_argb,
                   int src_stride_argb,
                   uint8_t* dst_argb,
                   int dst_stride_argb,
                   int width,
                   int height) nogil
    void MergeUVPlane(const uint8_t* src_u, int src_stride_u,
                      const uint8_t* src_v, int src_stride_v,
                      uint8_t* dst_uv, int dst_stride_uv,
                      int width, int height) nogil

cdef extern from "libyuv/convert.h" namespace "libyuv":
    int NV12ToI420(const uint8_t* src_y,
                   int src_stride_y,
                   const uint8_t* src_uv,
                   int src_stride_uv,
                   uint8_t* dst_y,
                   int dst_stride_y,
                   uint8_t* dst_u,
                   int dst_stride_u,
                   uint8_t* dst_v,
                   int dst_stride_v,
                   int width,
                   int height) nogil

cdef extern from "libyuv/convert_from.h" namespace "libyuv":
    int I420ToNV12(const uint8_t* src_y,
                   int src_stride_y,
                   const uint8_t* src_u,
                   int src_stride_u,
                   const uint8_t* src_v,
                   int src_stride_v,
                   uint8_t* dst_y,
                   int dst_stride_y,
                   uint8_t* dst_uv,
                   int dst_stride_uv,
                   int width,
                   int height) nogil


FILTER_STR: dict[FilterMode, str] = {
    kFilterNone : "None",
    kFilterBilinear: "Bilinear",
    kFilterBox: "Box",
}


cdef inline FilterMode get_filtermode(int speed, int downscaling) noexcept nogil:
    if downscaling:
        # bilinear only samples 2x2 source pixels for each output pixel,
        # so it skips most of them and breaks up text when reducing by more than 2x
        # (libyuv already switches box to bilinear for smaller reductions)
        return kFilterBox
    if speed>66:
        return kFilterNone
    if speed>33:
        return kFilterBilinear
    return kFilterBox


DEF ALIGN = 4   #MEMALIGN_ALIGNMENT


cdef inline int roundup(int n, int m) noexcept nogil:
    return (n + m - 1) & ~(m - 1)


cdef inline int subsampled(int n, int div) noexcept nogil:
    # libyuv and the video codecs round odd dimensions up when subsampling:
    return (n + div - 1) // div


cdef inline uintptr_t roundupl(uintptr_t n, uintptr_t m) noexcept nogil:
    return (n + m - 1) & ~(m - 1)


cdef inline uintptr_t memalign_ptr(uintptr_t ptr) noexcept nogil:
    return <uintptr_t> roundupl(<uintptr_t> ptr, ALIGN)


def get_type() -> str:
    return "libyuv"


def get_version() -> tuple[int, int]:
    return 1, 0


def has_argb_to_j444() -> bool:
    return bool(xpra_libyuv_has_ARGBToJ444())


xpra_libyuv_workarounds()


#hardcoded for now:
MAX_WIDTH = 32768
MAX_HEIGHT = 32768
COLORSPACES: dict[str, Sequence[str]] = {
    "BGRX" : ("YUV444P", "YUV420P", "NV12"),
    "RGBX" : ("YUV444P", "YUV420P", "NV12"),
    "NV12" : ("RGB", "BGR", "BGRX", "RGBX", "YUV420P"),
    "YUV420P" : ("RGB", "BGR", "XBGR", "RGBX", "BGRX", "NV12"),
    "YUV422P" : ("BGRX", "RGBX"),
    "YUV444P" : ("BGRX", "RGBX"),
    "YUYV" : ("BGRX", ),
}


def get_info() -> dict[str, Any]:
    return {
        "version"           : get_version(),
        "ARGBToJ444"        : has_argb_to_j444(),
        "formats"           : COLORSPACES,
        "max-size"          : (MAX_WIDTH, MAX_HEIGHT),
    }


def get_specs() -> Sequence[CSCSpec]:
    specs: Sequence[CSCSpec] = []
    for in_cs, out_css in COLORSPACES.items():
        can_scale = in_cs not in ("NV12", "YUYV")
        specs.append(CSCSpec(
                input_colorspace=in_cs, output_colorspaces=out_css,
                codec_class=Converter, codec_type=get_type(),
                quality=100, speed=100,
                setup_cost=0, min_w=8, min_h=2, can_scale=can_scale,
                max_w=MAX_WIDTH, max_h=MAX_HEIGHT,
                )
            )
    return specs


class YUVImageWrapper(ImageWrapper):

    def _cn(self) -> str:
        return "libyuv.YUVImageWrapper"

    def free(self) -> None:
        cdef uintptr_t buf = self.cython_buffer
        self.cython_buffer = 0
        log("libyuv.YUVImageWrapper.free() cython_buffer=%#x", buf)
        super().free()
        if buf!=0:
            memfree(<void *> buf)


def argb_to_gray(image: ImageWrapper) -> ImageWrapper:
    cdef iplanes = image.get_planes()
    pixels = image.get_plane(0)
    cdef int stride = image.get_rowstride()
    cdef int width = image.get_width()
    cdef int height = image.get_height()
    check_image_size(width, height, "grayscale input")
    if width > MAX_IMAGE_PIXELS // height:
        raise ValueError(f"grayscale input is too large: {width}x{height}")
    if iplanes != ImageWrapper.PACKED or image.get_bytesperpixel() != 4:
        raise ValueError(f"invalid grayscale input format: {image.get_pixel_format()}")
    check_plane_buffer(len(pixels), width, height, stride, 4, "grayscale input")
    #allocate output buffer:
    cdef int dst_stride = width*4
    cdef MemBuf output_buffer = getbuf(dst_stride*height, 0)
    if not output_buffer:
        raise RuntimeError("failed to allocate %i bytes for output buffer" % (dst_stride*height))
    cdef uint8_t* buf = <uint8_t*> output_buffer.get_mem()
    cdef int result = -1
    cdef const uint8_t* src
    with buffer_context(pixels) as bc:
        src = <const uint8_t *> (<uintptr_t> int(bc))
        with nogil:
            result = ARGBGrayTo(src, stride,
                                buf, dst_stride,
                                width, height)
    if result!=0:
        raise RuntimeError(f"libyuv ARGBGrayTo failed and returned {result}")
    out = memoryview(output_buffer)
    gray_image = ImageWrapper(0, 0, width, height, (out,), image.get_pixel_format(), 24, dst_stride, image.get_bytesperpixel(), ImageWrapper.PACKED)
    log("argb_to_gray(%s)=%s", image, gray_image)
    return gray_image


def argb_scale(image: ImageWrapper, int src_width, int src_height,
               int dst_width, int dst_height, FilterMode filtermode=kFilterNone) -> ImageWrapper:
    cdef iplanes = image.get_planes()
    pixels = image.get_plane(0)
    cdef int stride = image.get_rowstride()
    cdef int width = image.get_width()
    cdef int height = image.get_height()
    check_image_size(src_width, src_height, "scale source")
    check_image_size(dst_width, dst_height, "scale destination")
    if src_width > MAX_IMAGE_PIXELS // src_height or dst_width > MAX_IMAGE_PIXELS // dst_height:
        raise ValueError("scale image exceeds the pixel limit")
    if width<src_width or height<src_height:
        raise ValueError("image is too small to be scaled: %ix%i, expected at least %ix%i" % (
            width, height, src_width, src_height,
        ))
    cdef int bpp = image.get_bytesperpixel()
    if bpp != 4 or iplanes != ImageWrapper.PACKED:
        raise ValueError(f"invalid scale input format: {image.get_pixel_format()}")
    check_plane_buffer(len(pixels), src_width, src_height, stride, 4, "scale source")
    #allocate output buffer:
    cdef int dst_stride = dst_width*4
    cdef MemBuf output_buffer = getbuf(dst_stride*dst_height, 0)
    if not output_buffer:
        raise RuntimeError("failed to allocate %i bytes for output buffer" % (dst_stride*height))
    cdef uint8_t* buf = <uint8_t*> output_buffer.get_mem()
    cdef int result = -1
    cdef const uint8_t* src
    with buffer_context(pixels) as bc:
        src = <const uint8_t *> (<uintptr_t> int(bc))
        with nogil:
            result = ARGBScale(src,
                               stride, src_width, src_height,
                               buf, dst_stride, dst_width, dst_height,
                               filtermode)
    if result!=0:
        raise RuntimeError(f"libyuv ARGBScale failed and returned {result}")
    out = memoryview(output_buffer)
    scaled_image = ImageWrapper(0, 0, dst_width, dst_height, (out,),
                                image.get_pixel_format(), image.get_depth(), dst_stride, bpp, ImageWrapper.PACKED)
    log("argb_scale(%s, %i, %i, %i)=%s", image, dst_width, dst_height, filtermode, scaled_image)
    return scaled_image


cdef class Converter:
    cdef int src_width
    cdef int src_height
    cdef int dst_width
    cdef int dst_height
    cdef int dst_full_range
    cdef uint8_t yuv_scaling
    cdef uint8_t rgb_scaling
    cdef int planes

    cdef unsigned long frames
    cdef double time

    cdef object src_format
    cdef object dst_format
    cdef int out_stride[3]
    cdef int out_width[3]
    cdef int out_height[3]
    cdef unsigned long[3] out_offsets
    cdef unsigned long out_size[3]
    cdef unsigned long out_buffer_size
    #when yuv_scaling:
    cdef uint8_t *output_buffer
    cdef FilterMode filtermode
    cdef int scaled_stride[3]
    cdef int scaled_width[3]
    cdef int scaled_height[3]
    cdef unsigned long[3] scaled_offsets
    cdef unsigned long scaled_size[3]
    cdef unsigned long scaled_buffer_size

    cdef object __weakref__

    def init_context(self, int src_width, int src_height, src_format: str,
                           int dst_width, int dst_height, dst_format: str,
                           options: typedict) -> None:
        log("libyuv.Converter.init_context%s", (
            src_width, src_height, src_format, dst_width, dst_height, dst_format, options))
        if src_format not in COLORSPACES:
            raise ValueError(f"invalid input colorspace: {src_format}, must be one of " + csv(COLORSPACES.keys()))
        if dst_format not in COLORSPACES[src_format]:
            raise ValueError(f"invalid output colorspace {dst_format} for {src_format} input, must be one of " + csv(COLORSPACES.get(src_format, ())))
        self.src_format = src_format
        self.dst_format = dst_format
        cdef int speed = options.intget("speed", 100)
        cdef int downscaling = dst_width < src_width or dst_height < src_height
        self.filtermode = get_filtermode(speed, downscaling)
        self.src_width = src_width
        self.src_height = src_height
        self.dst_width = dst_width
        self.dst_height = dst_height
        self.dst_full_range = options.boolget("full-range", True)
        self.out_buffer_size = 0
        self.scaled_buffer_size = 0
        self.time = 0
        self.frames = 0
        self.output_buffer = NULL
        self.yuv_scaling = False
        self.rgb_scaling = False
        cdef uint8_t scaling = int(src_width!=dst_width or src_height!=dst_height)
        if src_format == "YUYV":
            check_supported("libyuv YUYV", "destination format", dst_format, ("BGRX", ))
            check_no_scaling("libyuv YUYV", src_width, src_height, dst_width, dst_height)
            self.planes = 1
            self.out_buffer_size = dst_width * 4 * dst_height
        elif dst_format=="YUV420P" or dst_format=="YUV444P":
            self.planes = 3
            self.yuv_scaling = scaling
            if scaling:
                self.init_yuv_scaled_buffer(dst_format, dst_width, dst_height)
            self.init_yuv_output()
        elif dst_format=="NV12":
            self.planes = 2
            if src_format == "YUV420P" and scaling:
                # I420ToNV12 runs post-scale: scale the 3 planar inputs to dst dims first,
                # then convert.  Set up scaled_* for YUV420P (3 planes).
                self.yuv_scaling = scaling
                self.init_yuv_scaled_buffer("YUV420P", dst_width, dst_height)
                # Size NV12 output planes at dst dims.  Temporarily alias src=dst so
                # init_yuv_output picks dst dimensions, and clear yuv_scaling so it
                # does not pre-allocate a self.output_buffer we will not use.
                self.src_width = dst_width
                self.src_height = dst_height
                self.yuv_scaling = False
                self.init_yuv_output()
                self.src_width = src_width
                self.src_height = src_height
                self.yuv_scaling = scaling
            else:
                self.rgb_scaling = scaling
                self.init_yuv_output()
        elif dst_format in ("RGB", "BGR", "BGRX", "RGBX", "XBGR"):
            self.planes = 1
            self.yuv_scaling = scaling
            if scaling:
                self.init_yuv_scaled_buffer(src_format, dst_width, dst_height)
            self.out_buffer_size = dst_width*len(dst_format)*dst_height
        else:
            raise ValueError(f"invalid destination format: {dst_format!r}")
        log(f"{src_format} -> {dst_format} planes={self.planes}, output buffer-size={self.out_buffer_size}")
        log(f" yuv-scaling={self.yuv_scaling}, rgb-scaling={self.rgb_scaling}, full-range={self.dst_full_range}")

    def init_yuv_output(self) -> None:
        #pre-calculate unscaled YUV plane heights:
        divs = get_subsampling_divs(self.dst_format)
        for i in range(self.planes):
            xdiv, ydiv = divs[i]
            if self.rgb_scaling:
                #we scale before csc to the dst size:
                self.out_width[i]   = subsampled(self.dst_width, xdiv)
                self.out_height[i]  = subsampled(self.dst_height, ydiv)
            else:
                #we don't scale, so the size is the src size:
                self.out_width[i]   = subsampled(self.src_width, xdiv)
                self.out_height[i]  = subsampled(self.src_height, ydiv)
            self.out_stride[i]  = roundup(self.out_width[i], ALIGN)
            self.out_size[i]    = self.out_stride[i] * self.out_height[i]
            self.out_offsets[i] = self.out_buffer_size
            #add two extra lines to height so we can access two rowstrides at a time,
            #no matter where we start to read on the last line
            #and round up to memalign each plane:
            #(why two and not just one? libyuv will do this for input data with odd height)
            self.out_buffer_size += roundupl(self.out_size[i] + 2*self.out_stride[i], ALIGN)
        if self.yuv_scaling:
            #re-use the same temporary buffer every time before scaling:
            self.output_buffer = <uint8_t *> memalign(self.out_buffer_size)
            if self.output_buffer==NULL:
                raise RuntimeError("failed to allocate %i bytes for output buffer" % self.out_buffer_size)
        log("buffer size=%i, yuv_scaling=%s, rgb_scaling=%s, filtermode=%s",
            self.out_buffer_size, self.yuv_scaling, self.rgb_scaling, FILTER_STR.get(self.filtermode, "unknown"))

    def init_yuv_scaled_buffer(self, yuv_format, int width, int height) -> None:
        assert self.yuv_scaling
        self.scaled_buffer_size = 0
        divs = get_subsampling_divs(yuv_format)
        cdef int nplanes = len(divs)
        assert 0 < nplanes <= 3
        for i in range(nplanes):
            xdiv, ydiv = divs[i]
            self.scaled_width[i]    = subsampled(width, xdiv)
            self.scaled_height[i]   = subsampled(height, ydiv)
            self.scaled_stride[i]   = roundup(self.scaled_width[i], ALIGN)
            self.scaled_size[i]     = self.scaled_stride[i] * self.scaled_height[i]
            self.scaled_offsets[i]  = self.scaled_buffer_size
            self.scaled_buffer_size += self.scaled_size[i] + self.scaled_stride[i]

    def get_info(self) -> dict[str,Any]:
        info = get_info()
        info |= {
            "frames"    : int(self.frames),
            "src_width" : self.src_width,
            "src_height": self.src_height,
            "dst_width" : self.dst_width,
            "dst_height": self.dst_height,
            "planes"    : self.planes,
        }
        if self.yuv_scaling:
            info["yuv-scaling"] = True
        if self.rgb_scaling:
            info["rgb-scaling"] = True
        if self.src_format:
            info["src_format"] = self.src_format
        if self.dst_format:
            info["dst_format"] = self.dst_format
        if self.frames>0 and self.time>0:
            pps = self.src_width * self.src_height * self.frames / self.time
            info["total_time_ms"] = int(self.time * 1000)
            info["pixels_per_second"] = int(pps)
        return info

    def __repr__(self):
        if not self.src_format or not self.dst_format:
            return "libyuv(uninitialized)"
        return "libyuv(%s %sx%s %s)" % (self.src_format, self.src_width, self.src_height, self.dst_format)

    def __dealloc__(self):
        self.clean()

    def get_src_width(self) -> int:
        return self.src_width

    def get_src_height(self) -> int:
        return self.src_height

    def get_src_format(self) -> str:
        return self.src_format

    def get_dst_width(self) -> int:
        return self.dst_width

    def get_dst_height(self) -> int:
        return self.dst_height

    def get_dst_format(self) -> str:
        return self.dst_format

    def get_type(self) -> str:
        return "libyuv"

    def clean(self) -> None:
        self.src_width = 0
        self.src_height = 0
        self.dst_width = 0
        self.dst_height = 0
        self.src_format = ""
        self.dst_format = ""
        self.frames = 0
        self.time = 0
        self.yuv_scaling = 0
        self.rgb_scaling = 0
        for i in range(3):
            self.out_stride[i] = 0
            self.out_size[i] = 0
        cdef uint8_t *output_buffer = self.output_buffer
        self.output_buffer = NULL
        if output_buffer:
            memfree(output_buffer)
        self.out_buffer_size = 0

    def is_closed(self) -> bool:
        return self.out_buffer_size==0

    def validate_image_buffers(self, image: ImageWrapper) -> None:
        """
        the conversion routines read `rowstride` bytes per row for the full height of
        each plane, so check the buffers really are that big: the image metadata is
        not proof of the size of the buffer it came with
        """
        planes = tuple(image.get_plane(i) for i in range(image.get_planes() or 1))
        strides = image.get_rowstride()
        cdef int nplanes = image.get_planes()
        cdef Py_ssize_t min_len
        cdef unsigned int ydiv, plane_height
        if nplanes == ImageWrapper.PACKED:
            min_len = <Py_ssize_t> strides * self.src_height
            with buffer_context(planes[0]) as bc:
                if len(bc) < min_len:
                    raise ValueError("pixel buffer is too small: %i bytes, %i needed for %ix%i at rowstride %i" % (
                        len(bc), min_len, self.src_width, self.src_height, strides))
            return
        divs = get_subsampling_divs(self.src_format)
        if nplanes != len(divs):
            raise ValueError(f"invalid number of planes: {nplanes} for {self.src_format}")
        for i in range(nplanes):
            ydiv = divs[i][1]
            plane_height = (self.src_height + ydiv - 1) // ydiv
            min_len = <Py_ssize_t> strides[i] * plane_height
            with buffer_context(planes[i]) as bc:
                if len(bc) < min_len:
                    raise ValueError("buffer for plane %s is too small: %i bytes, %i needed" % (
                        get_plane_name(self.src_format, i), len(bc), min_len))

    def convert_image(self, image: ImageWrapper) -> ImageWrapper:
        cdef int width = image.get_width()
        cdef int height = image.get_height()
        if width<self.src_width:
            raise ValueError(f"invalid image width: {width} (minimum is {self.src_width})")
        if height<self.src_height:
            raise ValueError(f"invalid image height: {height} (minimum is {self.src_height})")
        self.validate_image_buffers(image)

        if self.src_format in ("BGRX", "BGRA"):
            return self.convert_bgrx_image(image)
        if self.src_format in ("RGBX", "RGBA"):
            return self.convert_rgbx_image(image)
        if self.src_format=="NV12":
            if self.dst_format=="YUV420P":
                return self.nv12_to_yuv(image)
            return self.convert_nv12_image(image)
        if self.src_format in ("YUV420P", "YUV422P", "YUV444P"):
            if self.dst_format == "NV12":
                return self.yuv_to_nv12(image)
            return self.convert_yuv_image(image)
        if self.src_format == "YUYV":
            return self.convert_yuyv_image(image)
        raise RuntimeError(f"invalid source format {self.src_format}")

    def convert_nv12_image(self, image: ImageWrapper) -> ImageWrapper:
        self.validate_image_dst_size(image)
        assert not self.yuv_scaling
        cdef double start = monotonic()
        cdef int iplanes = image.get_planes()
        cdef int width = self.dst_width
        cdef int height = self.dst_height
        if iplanes!=2:
            raise ValueError(f"invalid number of planes: {iplanes} for {self.src_format}")
        if self.dst_format not in ("RGB", "BGR", "BGRX", "RGBX"):
            raise ValueError(f"invalid dst format {self.dst_format!r}")
        if self.rgb_scaling:
            raise ValueError(f"cannot scale {self.src_format!r}")
        pixels = tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes()))
        strides = image.get_rowstride()
        cdef int y_stride = strides[0]
        cdef int uv_stride = strides[1]
        cdef int full_range = image.get_full_range()
        cdef int Bpp = len(self.dst_format)
        cdef int rowstride = self.dst_width*Bpp
        cdef MemBuf rgb_buffer = getbuf(rowstride*height, 0)
        cdef uintptr_t y, uv
        cdef uint8_t *rgb
        cdef int r = 0
        rgb_buffer = getbuf(self.out_buffer_size, 0)
        if not rgb_buffer:
            raise RuntimeError(f"failed to allocate {self.out_buffer_size} bytes for output buffer")
        log("convert_nv12_image(%s) to %s", image, self.dst_format)
        if SHOW_PLANE_RANGES:
            show_plane_range("Y", pixels[0], width, y_stride, height)
            show_plane_range("UV", pixels[1], width, uv_stride, height//2)

        fn_name = "error"
        with buffer_context(pixels[0]) as y_buf:
            y = <uintptr_t> int(y_buf)
            with buffer_context(pixels[1]) as uv_buf:
                uv = <uintptr_t> int(uv_buf)
                rgb = <uint8_t*> rgb_buffer.get_mem()
                if self.dst_format=="RGB":
                    fn_name = "NV21ToRGB24Matrix" if full_range else "NV12ToRAW"
                    with nogil:
                        if full_range:
                            r = NV21ToRGB24Matrix(<const uint8_t*> y, y_stride,
                                                  <const uint8_t*> uv, uv_stride,
                                                  rgb, rowstride,
                                                  &kYvuJPEGConstants, width, height)
                        else:
                            r = NV12ToRAW(<const uint8_t*> y, y_stride,
                                          <const uint8_t*> uv, uv_stride,
                                          rgb, rowstride,
                                          width, height)
                elif self.dst_format=="BGR":
                    fn_name = "NV12ToRGB24Matrix" if full_range else "NV12ToRGB24"
                    with nogil:
                        if full_range:
                            r = NV12ToRGB24Matrix(<const uint8_t*> y, y_stride,
                                                  <const uint8_t*> uv, uv_stride,
                                                  rgb, rowstride,
                                                  &kYuvJPEGConstants, width, height)
                        else:
                            r = NV12ToRGB24(<const uint8_t*> y, y_stride,
                                            <const uint8_t*> uv, uv_stride,
                                            rgb, rowstride,
                                            width, height)
                elif self.dst_format=="BGRX":
                    fn_name = "NV12ToARGBMatrix" if full_range else "NV12ToARGB"
                    with nogil:
                        if full_range:
                            r = NV12ToARGBMatrix(<const uint8_t*> y, y_stride,
                                                 <const uint8_t*> uv, uv_stride,
                                                 rgb, rowstride,
                                                 &kYuvJPEGConstants, width, height)
                        else:
                            r = NV12ToARGB(<const uint8_t*> y, y_stride,
                                           <const uint8_t*> uv, uv_stride,
                                           rgb, rowstride,
                                           width, height)
                elif self.dst_format=="RGBX":
                    fn_name = "NV21ToARGBMatrix" if full_range else "NV12ToABGR"
                    with nogil:
                        if full_range:
                            r = NV21ToARGBMatrix(<const uint8_t*> y, y_stride,
                                                 <const uint8_t*> uv, uv_stride,
                                                 rgb, rowstride,
                                                 &kYvuJPEGConstants, width, height)
                        else:
                            r = NV12ToABGR(<const uint8_t*> y, y_stride,
                                           <const uint8_t*> uv, uv_stride,
                                           rgb, rowstride,
                                           width, height)
                else:
                    raise RuntimeError(f"unexpected dst format {self.dst_format}")
        if r!=0:
            raise RuntimeError(f"libyuv NV12ToRGB failed and returned {r}")
        cdef double elapsed = monotonic()-start
        log("libyuv.%s took %.1fms (full-range=%s)", fn_name, 1000.0*elapsed, bool(full_range))
        self.time += elapsed
        return ImageWrapper(0, 0, self.dst_width, self.dst_height,
                            (rgb_buffer,), self.dst_format, Bpp*8, rowstride, Bpp, ImageWrapper.PACKED)

    def nv12_to_yuv(self, image: ImageWrapper) -> ImageWrapper:
        self.validate_image_src_size(image)
        cdef double start = monotonic()
        cdef int iplanes = image.get_planes()
        cdef int width = self.src_width
        cdef int height = self.src_height
        if iplanes != 2:
            raise ValueError(f"invalid number of planes: {iplanes} for {self.src_format}")
        if self.dst_format != "YUV420P":
            raise ValueError(f"invalid dst format {self.dst_format!r} for nv12_to_yuv")
        pixels = tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes()))
        strides = image.get_rowstride()
        cdef int y_stride = strides[0]
        cdef int uv_stride = strides[1]
        cdef int full_range = image.get_full_range()
        cdef uint8_t *output_buffer
        cdef uint8_t *out_planes[3]
        cdef int i
        if self.yuv_scaling:
            # self.output_buffer is a persistent scratch buffer owned by the converter;
            # we write the unscaled YUV420P here, then ScalePlane into a fresh allocation.
            output_buffer = self.output_buffer
        else:
            output_buffer = <uint8_t*> memalign(self.out_buffer_size)
            if output_buffer == NULL:
                raise RuntimeError(f"failed to allocate {self.out_buffer_size} bytes for output buffer")
        for i in range(3):
            out_planes[i] = <uint8_t*> (memalign_ptr(<uintptr_t> output_buffer) + self.out_offsets[i])
        cdef uintptr_t y_ptr, uv_ptr
        cdef int r = 0
        if SHOW_PLANE_RANGES:
            show_plane_range("Y",  pixels[0], width, y_stride,  height)
            show_plane_range("UV", pixels[1], width, uv_stride, height // 2)
        with buffer_context(pixels[0]) as y_buf:
            y_ptr = <uintptr_t> int(y_buf)
            with buffer_context(pixels[1]) as uv_buf:
                uv_ptr = <uintptr_t> int(uv_buf)
                with nogil:
                    r = NV12ToI420(<const uint8_t*> y_ptr,  y_stride,
                                   <const uint8_t*> uv_ptr, uv_stride,
                                   out_planes[0], self.out_stride[0],
                                   out_planes[1], self.out_stride[1],
                                   out_planes[2], self.out_stride[2],
                                   width, height)
        if r != 0:
            raise RuntimeError(f"libyuv NV12ToI420 failed and returned {r}")
        image.free()
        cdef double elapsed = monotonic() - start
        log("libyuv.NV12ToI420 took %.1fms", 1000.0 * elapsed)
        self.time += elapsed
        cdef object out_strides = []
        cdef object planes = []
        for i in range(3):
            out_strides.append(self.out_stride[i])
            planes.append(PyMemoryView_FromMemory(<char*> out_planes[i], self.out_size[i], PyBUF_WRITE))
        self.frames += 1
        out_image = YUVImageWrapper(0, 0, width, height, planes, "YUV420P", 24, out_strides, 1, 3)
        out_image.set_full_range(bool(full_range))
        if self.yuv_scaling:
            # Don't transfer ownership of self.output_buffer to the wrapper —
            # the converter manages its lifetime via clean().  scale_yuv_image
            # allocates its own buffer and sets cython_buffer on the result.
            out_image.cython_buffer = 0
            return self.scale_yuv_image(out_image)
        out_image.cython_buffer = <uintptr_t> output_buffer
        return out_image

    def yuv_to_nv12(self, image: ImageWrapper) -> ImageWrapper:
        self.validate_image_src_size(image)
        cdef double start = monotonic()
        cdef int iplanes = image.get_planes()
        cdef int width = self.dst_width
        cdef int height = self.dst_height
        cdef int full_range = image.get_full_range()
        cdef int i
        cdef int src_pw, src_ph
        cdef uintptr_t plane_ptr
        cdef uint8_t *scaled_buffer = NULL
        cdef uint8_t *scaled_planes[3]
        cdef uintptr_t y_ptr, u_ptr, v_ptr
        cdef int r = 0
        if iplanes != 3:
            raise ValueError(f"invalid number of planes: {iplanes} for {self.src_format}")
        if self.dst_format != "NV12":
            raise ValueError(f"invalid dst format {self.dst_format!r} for yuv_to_nv12")
        pixels = tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes()))
        strides = image.get_rowstride()
        cdef int y_stride = strides[0]
        cdef int u_stride = strides[1]
        cdef int v_stride = strides[2]
        if SHOW_PLANE_RANGES:
            show_plane_range("Y", pixels[0], self.src_width, y_stride, self.src_height)
            show_plane_range("U", pixels[1], self.src_width // 2, u_stride, self.src_height // 2)
            show_plane_range("V", pixels[2], self.src_width // 2, v_stride, self.src_height // 2)
        cdef int plane_stride
        if self.yuv_scaling:
            # Pre-scale each YUV420P plane to dst dims using ScalePlane,
            # then feed the scaled planar data directly into I420ToNV12.
            scaled_buffer = <uint8_t*> memalign(self.scaled_buffer_size)
            if scaled_buffer == NULL:
                raise RuntimeError(f"failed to allocate {self.scaled_buffer_size} bytes for scaled buffer")
            divs = get_subsampling_divs("YUV420P")
            for i in range(3):
                scaled_planes[i] = scaled_buffer + self.scaled_offsets[i]
                src_pw = self.src_width  // divs[i][0]
                src_ph = self.src_height // divs[i][1]
                plane_stride = strides[i]
                with buffer_context(pixels[i]) as plane_buf:
                    plane_ptr = <uintptr_t> int(plane_buf)
                    with nogil:
                        ScalePlane(<uint8_t*> plane_ptr, plane_stride,
                                   src_pw, src_ph,
                                   scaled_planes[i], self.scaled_stride[i],
                                   self.scaled_width[i], self.scaled_height[i],
                                   self.filtermode)
            log("libyuv.ScalePlane 3 planes, took %.1fms", 1000.0*(monotonic()-start))
        # Allocate NV12 output buffer; caller owns it via cython_buffer.
        cdef uint8_t *output_buffer = <uint8_t*> memalign(self.out_buffer_size)
        if output_buffer == NULL:
            if scaled_buffer != NULL:
                memfree(scaled_buffer)
            raise RuntimeError(f"failed to allocate {self.out_buffer_size} bytes for output buffer")
        cdef uint8_t *out_y  = <uint8_t*> (memalign_ptr(<uintptr_t> output_buffer) + self.out_offsets[0])
        cdef uint8_t *out_uv = <uint8_t*> (memalign_ptr(<uintptr_t> output_buffer) + self.out_offsets[1])
        if self.yuv_scaling:
            with nogil:
                r = I420ToNV12(scaled_planes[0], self.scaled_stride[0],
                               scaled_planes[1], self.scaled_stride[1],
                               scaled_planes[2], self.scaled_stride[2],
                               out_y,  self.out_stride[0],
                               out_uv, self.out_stride[1],
                               width, height)
            memfree(scaled_buffer)
        else:
            with buffer_context(pixels[0]) as y_buf:
                y_ptr = <uintptr_t> int(y_buf)
                with buffer_context(pixels[1]) as u_buf:
                    u_ptr = <uintptr_t> int(u_buf)
                    with buffer_context(pixels[2]) as v_buf:
                        v_ptr = <uintptr_t> int(v_buf)
                        with nogil:
                            r = I420ToNV12(<const uint8_t*> y_ptr, y_stride,
                                           <const uint8_t*> u_ptr, u_stride,
                                           <const uint8_t*> v_ptr, v_stride,
                                           out_y,  self.out_stride[0],
                                           out_uv, self.out_stride[1],
                                           width, height)
        if r != 0:
            memfree(output_buffer)
            raise RuntimeError(f"libyuv I420ToNV12 failed and returned {r}")
        image.free()
        cdef double elapsed = monotonic() - start
        log("libyuv.I420ToNV12 took %.1fms (yuv_scaling=%s)", 1000.0*elapsed, bool(self.yuv_scaling))
        self.time += elapsed
        cdef object out_strides = [self.out_stride[0], self.out_stride[1]]
        cdef object planes = [
            PyMemoryView_FromMemory(<char*> out_y,  self.out_size[0], PyBUF_WRITE),
            PyMemoryView_FromMemory(<char*> out_uv, self.out_size[1], PyBUF_WRITE),
        ]
        self.frames += 1
        out_image = YUVImageWrapper(0, 0, width, height, planes, "NV12", 24, out_strides, 1, 2)
        out_image.set_full_range(bool(full_range))
        out_image.cython_buffer = <uintptr_t> output_buffer
        return out_image

    def validate_image_dst_size(self, image: ImageWrapper) -> None:
        # ensure that the image fits:
        # (it can be bigger if padded)
        if image.get_width() < self.dst_width or image.get_height() < self.dst_height:
            raise ValueError("image is too small for target: expected at least %ix%i but got %ix%i" % (
                self.dst_width, self.dst_height, image.get_width(), image.get_height(),
            ))

    def validate_image_src_size(self, image: ImageWrapper) -> None:
        # ensure that the image fits:
        # (it can be bigger if padded)
        if image.get_width() < self.src_width or image.get_height() < self.src_height:
            raise ValueError("image source is too small for source: expected at least %ix%i but got %ix%i" % (
                self.src_width, self.src_height, image.get_width(), image.get_height(),
            ))

    def scale_yuv_image(self, image: ImageWrapper) -> ImageWrapper:
        self.validate_image_src_size(image)
        assert self.scaled_buffer_size
        start = monotonic()
        cdef uint8_t *scaled_buffer = <unsigned char*> memalign(self.scaled_buffer_size)
        if scaled_buffer==NULL:
            raise RuntimeError(f"failed to allocate {self.scaled_buffer_size} bytes for scaled buffer")
        cdef uint8_t *scaled_planes[3]
        for i in range(self.planes):
            scaled_planes[i] = scaled_buffer + self.scaled_offsets[i]

        pixels = tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes()))
        strides = image.get_rowstride()
        yuv_format = image.get_pixel_format()
        cdef int nplanes = image.get_planes()
        divs = get_subsampling_divs(yuv_format)

        cdef int src_width = 0
        cdef int src_height = 0
        cdef uintptr_t plane
        cdef int stride = 0

        # scale each plane:
        for i in range(nplanes):
            stride = strides[i]
            x_div, y_div = divs[i]
            src_width = self.src_width // x_div
            src_height = self.src_height // y_div
            with buffer_context(pixels[i]) as plane_buffer:
                plane = <uintptr_t> int(plane_buffer)
                scaled_planes[i] = scaled_buffer + self.scaled_offsets[i]
                #log(f"scale_yuv_image({image}) {stride=}, {x_div=}, {y_div=}, {src_width=}, {src_height=}")
                with nogil:
                    ScalePlane(<uint8_t*> plane, stride,
                               src_width, src_height,
                               scaled_planes[i], self.scaled_stride[i],
                               self.scaled_width[i], self.scaled_height[i],
                               self.filtermode)

        elapsed = monotonic()-start
        log("libyuv.ScalePlane %i planes, took %.1fms", nplanes, 1000.0*elapsed)
        strides = []
        planes = []
        for i in range(nplanes):
            strides.append(self.scaled_stride[i])
            planes.append(PyMemoryView_FromMemory(<char *> scaled_planes[i], self.scaled_size[i], PyBUF_WRITE))
        out_image = YUVImageWrapper(0, 0, self.dst_width, self.dst_height, planes, self.dst_format, 24, strides, 1, nplanes)
        out_image.set_full_range(image.get_full_range())
        out_image.cython_buffer = <uintptr_t> scaled_buffer
        return out_image

    def convert_yuyv_image(self, image: ImageWrapper) -> ImageWrapper:
        self.validate_image_dst_size(image)
        assert not self.yuv_scaling
        if image.get_pixel_format() != "YUYV":
            raise ValueError(f"invalid pixel format {image.get_pixel_format()!r}, expected YUYV")
        cdef double start = monotonic()
        cdef iplanes = image.get_planes()
        if iplanes != ImageWrapper.PACKED:
            raise ValueError(f"expected packed pixels, got {iplanes} planes")
        if self.dst_format != "BGRX":
            raise ValueError(f"invalid dst format {self.dst_format!r}")

        cdef int width = self.dst_width
        cdef int height = self.dst_height
        if width < self.src_width:
            raise ValueError(f"source image width {width} is smaller than context {self.src_width}")
        if height < self.src_height:
            raise ValueError(f"source image height {height} is smaller than context {self.src_height}")
        assert self.dst_width >= self.src_width and self.dst_height >= self.src_height
        pixels = image.get_plane(0)
        cdef int stride = image.get_rowstride()
        cdef int dst_stride = self.dst_width * 4

        rgb_buffer = getbuf(self.out_buffer_size, 0)
        if not rgb_buffer:
            raise RuntimeError(f"failed to allocate {self.out_buffer_size} bytes for output buffer")

        cdef uintptr_t yuyv
        cdef uint8_t *rgb
        cdef int r = 0
        cdef int full_range = image.get_full_range()
        with buffer_context(pixels) as yuyv_buf:
            yuyv = <uintptr_t> int(yuyv_buf)
            rgb = <uint8_t*> rgb_buffer.get_mem()
            with nogil:
                r = xpra_YUY2ToARGB(<const uint8_t*> yuyv, stride, rgb, dst_stride, width, height, full_range)
        if r!=0:
            raise RuntimeError(f"libyuv YUYV to BGRX conversion failed and returned {r}")
        image.free()
        cdef double elapsed = monotonic()-start
        log("libyuv YUYV to BGRX took %.1fms (full-range=%s)", 1000.0*elapsed, bool(full_range))
        self.time += elapsed
        img = ImageWrapper(0, 0, self.dst_width, self.dst_height,
                           (rgb_buffer,), self.dst_format, 24, dst_stride, 4, ImageWrapper.PACKED)
        return img

    def convert_yuv_image(self, image: ImageWrapper) -> ImageWrapper:
        if self.yuv_scaling:
            image = self.scale_yuv_image(image)
        self.validate_image_dst_size(image)
        cdef double start = monotonic()
        cdef int iplanes = image.get_planes()
        cdef int width = self.dst_width
        cdef int height = self.dst_height
        cdef int full_range = image.get_full_range()
        if iplanes!=3:
            raise ValueError(f"invalid number of planes: {iplanes} for {self.src_format}")
        if self.src_format not in ("YUV420P", "YUV422P", "YUV444P"):
            raise ValueError(f"invalid src format {self.src_format!r}")
        if self.dst_format not in ("RGB", "BGR", "XBGR", "RGBX", "BGRX"):
            raise ValueError(f"invalid dst format {self.dst_format!r}")
        if self.rgb_scaling:
            raise ValueError(f"cannot scale {self.src_format}")
        pixels = tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes()))
        strides = image.get_rowstride()
        cdef int y_stride = strides[0]
        cdef int u_stride = strides[1]
        cdef int v_stride = strides[2]
        cdef int Bpp = len(self.dst_format)
        cdef int rowstride = self.dst_width*Bpp
        cdef MemBuf rgb_buffer = getbuf(rowstride*height, 0)
        cdef uintptr_t y, u, v
        cdef uint8_t *rgb
        cdef int r = 0
        cdef int matched = 0
        rgb_buffer = getbuf(self.out_buffer_size, 0)
        if not rgb_buffer:
            raise RuntimeError(f"failed to allocate {self.out_buffer_size} bytes for output buffer")
        log("convert_yuv_image(%s) to %s", image, self.dst_format)
        if SHOW_PLANE_RANGES:
            divs = get_subsampling_divs(self.src_format)
            for i in range(3):
                xdiv, ydiv = divs[i]
                show_plane_range("YUV"[i], pixels[i], width // xdiv, strides[i], height // ydiv)

        fn_name = ""
        with buffer_context(pixels[0]) as y_buf:
            y = <uintptr_t> int(y_buf)
            with buffer_context(pixels[1]) as u_buf:
                u = <uintptr_t> int(u_buf)
                with buffer_context(pixels[2]) as v_buf:
                    v = <uintptr_t> int(v_buf)
                    rgb = <uint8_t*> rgb_buffer.get_mem()
                    if self.dst_format=="RGB" and self.src_format=="YUV420P":
                        fn_name = "J420ToRAW" if full_range else "I420ToRAW"
                        with nogil:
                            if full_range:
                                r = J420ToRAW(<const uint8_t*> y, y_stride,
                                              <const uint8_t*> u, u_stride,
                                              <const uint8_t*> v, v_stride,
                                              rgb, rowstride,
                                              width, height)
                            else:
                                r = I420ToRAW(<const uint8_t*> y, y_stride,
                                              <const uint8_t*> u, u_stride,
                                              <const uint8_t*> v, v_stride,
                                              rgb, rowstride,
                                              width, height)
                    elif self.dst_format=="BGR" and self.src_format=="YUV420P":
                        fn_name = "J420ToRGB24" if full_range else "I420ToRGB24"
                        with nogil:
                            if full_range:
                                r = J420ToRGB24(<const uint8_t*> y, y_stride,
                                                <const uint8_t*> u, u_stride,
                                                <const uint8_t*> v, v_stride,
                                                rgb, rowstride,
                                                width, height)
                            else:
                                r = I420ToRGB24(<const uint8_t*> y, y_stride,
                                                <const uint8_t*> u, u_stride,
                                                <const uint8_t*> v, v_stride,
                                                rgb, rowstride,
                                                width, height)
                    elif self.dst_format=="XBGR" and self.src_format=="YUV420P":
                        fn_name = "I420ToRGBAMatrix" if full_range else "I420ToRGBA"
                        with nogil:
                            if full_range:
                                r = I420ToRGBAMatrix(<const uint8_t*> y, y_stride,
                                                     <const uint8_t*> u, u_stride,
                                                     <const uint8_t*> v, v_stride,
                                                     rgb, rowstride,
                                                     &kYuvJPEGConstants, width, height)
                            else:
                                r = I420ToRGBA(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                    elif self.dst_format=="BGRX" and self.src_format=="YUV444P":
                        fn_name = "J444ToARGB" if full_range else "I444ToARGB"
                        with nogil:
                            if full_range:
                                r = J444ToARGB(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                            else:
                                r = I444ToARGB(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                    elif self.dst_format=="RGBX" and self.src_format=="YUV420P":
                        fn_name = "J420ToABGR" if full_range else "I420ToABGR"
                        with nogil:
                            if full_range:
                                r = J420ToABGR(<const uint8_t*> y, y_stride,
                                                <const uint8_t*> u, u_stride,
                                                <const uint8_t*> v, v_stride,
                                                rgb, rowstride,
                                                width, height)
                            else:
                                r = I420ToABGR(<const uint8_t*> y, y_stride,
                                                <const uint8_t*> u, u_stride,
                                                <const uint8_t*> v, v_stride,
                                                rgb, rowstride,
                                                width, height)
                    elif self.dst_format=="BGRX" and self.src_format=="YUV420P":
                        fn_name = "J420ToARGB" if full_range else "I420ToARGB"
                        with nogil:
                            if full_range:
                                r = J420ToARGB(<const uint8_t*> y, y_stride,
                                                <const uint8_t*> u, u_stride,
                                                <const uint8_t*> v, v_stride,
                                                rgb, rowstride,
                                                width, height)
                            else:
                                r = I420ToARGB(<const uint8_t*> y, y_stride,
                                                <const uint8_t*> u, u_stride,
                                                <const uint8_t*> v, v_stride,
                                                rgb, rowstride,
                                                width, height)
                    elif self.dst_format=="RGBX" and self.src_format=="YUV422P":
                        fn_name = "J422ToABGR" if full_range else "I422ToABGR"
                        with nogil:
                            if full_range:
                                r = J422ToABGR(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                            else:
                                r = I422ToABGR(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                    elif self.dst_format=="BGRX" and self.src_format=="YUV422P":
                        fn_name = "J422ToARGB" if full_range else "I422ToARGB"
                        with nogil:
                            if full_range:
                                r = J422ToARGB(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                            else:
                                r = I422ToARGB(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                    elif self.dst_format=="RGBX" and self.src_format=="YUV444P":
                        fn_name = "J444ToABGR" if full_range else "I444ToABGR"
                        with nogil:
                            if full_range:
                                r = J444ToABGR(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                            else:
                                r = I444ToABGR(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                    elif self.dst_format=="BGRX" and self.src_format=="YUV444P":
                        fn_name = "J444ToARGB" if full_range else "I444ToARGB"
                        with nogil:
                            if full_range:
                                r = J444ToARGB(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
                            else:
                                r = I444ToARGB(<const uint8_t*> y, y_stride,
                                               <const uint8_t*> u, u_stride,
                                               <const uint8_t*> v, v_stride,
                                               rgb, rowstride,
                                               width, height)
        if not fn_name:
            raise RuntimeError(f"unexpected formats: src={self.src_format}, dst={self.dst_format}")
        if r!=0:
            raise RuntimeError(f"libyuv {fn_name} failed and returned {r}")
        image.free()
        cdef double elapsed = monotonic()-start
        log("libyuv.%s took %.1fms (full-range=%s)", fn_name, 1000.0*elapsed, bool(full_range))
        self.time += elapsed
        img = ImageWrapper(0, 0, self.dst_width, self.dst_height,
                            (rgb_buffer,), self.dst_format, Bpp*8, rowstride, Bpp, ImageWrapper.PACKED)
        img.set_full_range(full_range)
        return img

    def convert_bgrx_image(self, image: ImageWrapper) -> ImageWrapper:
        self.validate_image_src_size(image)
        cdef uint8_t *output_buffer
        cdef uint8_t *out_planes[3]
        cdef uint8_t *scaled_buffer
        cdef uint8_t *scaled_planes[3]
        cdef int i
        cdef double start = monotonic()
        cdef int iplanes = image.get_planes()
        cdef int width = image.get_width()
        cdef int height = image.get_height()
        if iplanes!=ImageWrapper.PACKED:
            raise ValueError(f"invalid plane input format: {iplanes}")
        if self.rgb_scaling:
            #first downscale:
            image = argb_scale(image, self.src_width, self.src_height, self.dst_width, self.dst_height, self.filtermode)
            width = self.dst_width
            height = self.dst_height
            self.validate_image_dst_size(image)
        cdef int stride = image.get_rowstride()
        pixels = image.get_plane(0)
        if not pixels:
            raise ValueError(f"failed to get pixels from {image}")
        if self.yuv_scaling:
            #re-use the same temporary buffer every time:
            output_buffer = self.output_buffer
        else:
            #allocate output buffer:
            output_buffer = <unsigned char*> memalign(self.out_buffer_size)
            if output_buffer==NULL:
                raise RuntimeError(f"failed to allocate {self.out_buffer_size} bytes for output buffer")
        for i in range(self.planes):
            #offsets are aligned, so this is safe and gives us aligned pointers:
            out_planes[i] = <uint8_t*> (memalign_ptr(<uintptr_t> output_buffer) + self.out_offsets[i])
        #get pointer to input:
        cdef int result = -1
        cdef int full_range = self.dst_full_range
        cdef const uint8_t* src
        fn_name = ""
        with buffer_context(pixels) as bc:
            src = <const uint8_t*> (<uintptr_t> int(bc))
            if self.dst_format=="NV12" and full_range:
                fn_name = "ARGBToJ420+MergeUVPlane"
                with nogil:
                    result = to_full_range_nv12(src, stride, 0,
                                                out_planes[0], self.out_stride[0],
                                                out_planes[1], self.out_stride[1],
                                                width, height)
            elif self.dst_format=="NV12":
                fn_name = "ARGBToNV12"
                with nogil:
                    result = ARGBToNV12(src, stride,
                                        out_planes[0], self.out_stride[0],
                                        out_planes[1], self.out_stride[1],
                                        width, height)
            elif self.dst_format=="YUV420P":
                if full_range:
                    fn_name = "ARGBToJ420"
                    with nogil:
                        result = ARGBToJ420(src, stride,
                                            out_planes[0], self.out_stride[0],
                                            out_planes[1], self.out_stride[1],
                                            out_planes[2], self.out_stride[2],
                                            width, height)
                else:
                    fn_name = "ARGBToI420"
                    with nogil:
                        result = ARGBToI420(src, stride,
                                            out_planes[0], self.out_stride[0],
                                            out_planes[1], self.out_stride[1],
                                            out_planes[2], self.out_stride[2],
                                            width, height)
            elif self.dst_format=="YUV444P":
                if full_range and xpra_libyuv_has_ARGBToJ444():
                    fn_name = "ARGBToJ444"
                    with nogil:
                        result = xpra_ARGBToJ444(src, stride,
                                                 out_planes[0], self.out_stride[0],
                                                 out_planes[1], self.out_stride[1],
                                                 out_planes[2], self.out_stride[2],
                                                 width, height)
                else:
                    # Older libyuv snapshots lack ARGBToJ444.
                    fn_name = "ARGBToI444"
                    full_range = False
                    with nogil:
                        result = ARGBToI444(src, stride,
                                            out_planes[0], self.out_stride[0],
                                            out_planes[1], self.out_stride[1],
                                            out_planes[2], self.out_stride[2],
                                            width, height)
            else:
                raise RuntimeError(f"unexpected src format {self.src_format}")
        if result!=0:
            raise RuntimeError(f"libyuv.{fn_name} failed and returned {result}")
        cdef double elapsed = monotonic()-start
        log("libyuv.%s took %.1fms (full-range=%s)", fn_name, 1000.0*elapsed, bool(full_range))
        self.time += elapsed
        cdef object planes = []
        cdef object strides = []
        cdef object out_image
        if self.yuv_scaling:
            start = monotonic()
            scaled_buffer = <unsigned char*> memalign(self.scaled_buffer_size)
            if scaled_buffer==NULL:
                raise RuntimeError(f"failed to allocate {self.scaled_buffer_size} bytes for scaled buffer")
            with nogil:
                for i in range(self.planes):
                    scaled_planes[i] = scaled_buffer + self.scaled_offsets[i]
                    ScalePlane(out_planes[i], self.out_stride[i],
                               self.out_width[i], self.out_height[i],
                               scaled_planes[i], self.scaled_stride[i],
                               self.scaled_width[i], self.scaled_height[i],
                               self.filtermode)
            elapsed = monotonic()-start
            log("libyuv.ScalePlane %i times, took %.1fms", self.planes, 1000.0*elapsed)
            for i in range(self.planes):
                strides.append(self.scaled_stride[i])
                planes.append(PyMemoryView_FromMemory(<char *> scaled_planes[i], self.scaled_size[i], PyBUF_WRITE))
            self.frames += 1
            out_image = YUVImageWrapper(0, 0, self.dst_width, self.dst_height, planes, self.dst_format, 24, strides, 1, self.planes)
            out_image.cython_buffer = <uintptr_t> scaled_buffer
        else:
            #use output buffer directly:
            for i in range(self.planes):
                strides.append(self.out_stride[i])
                plane = PyMemoryView_FromMemory(<char *> out_planes[i], self.out_size[i], PyBUF_WRITE)
                planes.append(plane)
            self.frames += 1
            out_image = YUVImageWrapper(0, 0, self.dst_width, self.dst_height, planes, self.dst_format, 24, strides, 1, self.planes)
            out_image.cython_buffer = <uintptr_t> output_buffer
        if SHOW_PLANE_RANGES:
            divs = get_subsampling_divs(self.dst_format)
            for i in range(self.planes):
                xdiv, ydiv = divs[i]
                show_plane_range("YUV"[i], planes[i], self.dst_width // xdiv, strides[i], self.dst_height // ydiv)
        out_image.set_full_range(bool(full_range))
        return out_image

    def convert_rgbx_image(self, image: ImageWrapper) -> ImageWrapper:
        self.validate_image_src_size(image)
        cdef uint8_t *output_buffer
        cdef uint8_t *out_planes[3]
        cdef uint8_t *scaled_buffer
        cdef uint8_t *scaled_planes[3]
        cdef uint8_t *swap_buffer = NULL
        cdef int i
        cdef double start = monotonic()
        cdef int iplanes = image.get_planes()
        cdef int width = image.get_width()
        cdef int height = image.get_height()
        if iplanes!=ImageWrapper.PACKED:
            raise ValueError(f"invalid plane input format: {iplanes}")
        if self.rgb_scaling:
            #first downscale:
            image = argb_scale(image, self.src_width, self.src_height, self.dst_width, self.dst_height, self.filtermode)
            width = self.dst_width
            height = self.dst_height
            self.validate_image_dst_size(image)
        cdef int stride = image.get_rowstride()
        pixels = image.get_plane(0)
        if not pixels:
            raise ValueError(f"failed to get pixels from {image}")
        if self.yuv_scaling:
            #re-use the same temporary buffer every time:
            output_buffer = self.output_buffer
        else:
            #allocate output buffer:
            output_buffer = <unsigned char*> memalign(self.out_buffer_size)
            if output_buffer==NULL:
                raise RuntimeError(f"failed to allocate {self.out_buffer_size} bytes for output buffer")
        for i in range(self.planes):
            #offsets are aligned, so this is safe and gives us aligned pointers:
            out_planes[i] = <uint8_t*> (memalign_ptr(<uintptr_t> output_buffer) + self.out_offsets[i])
        #get pointer to input:
        cdef int result = -1
        cdef int swap_result = 0
        cdef int full_range = self.dst_full_range
        cdef const uint8_t* src
        cdef const uint8_t* argb_src
        #`stride*height` as plain C `int` can overflow for large images, use `size_t`:
        cdef size_t swap_buffer_size = (<size_t> stride) * (<size_t> height)
        fn_name = ""
        with buffer_context(pixels) as bc:
            src = <const uint8_t*> (<uintptr_t> int(bc))
            if self.dst_format=="NV12" and full_range and xpra_libyuv_has_ABGRToJ420():
                fn_name = "ABGRToJ420+MergeUVPlane"
                with nogil:
                    result = to_full_range_nv12(src, stride, 1,
                                                out_planes[0], self.out_stride[0],
                                                out_planes[1], self.out_stride[1],
                                                width, height)
            elif self.dst_format=="NV12":
                # older libyuv snapshots lack ABGRToJ420, fall back to studio range:
                full_range = 0
                fn_name = "ABGRToNV12"
                with nogil:
                    result = ABGRToNV12(src, stride,
                                        out_planes[0], self.out_stride[0],
                                        out_planes[1], self.out_stride[1],
                                        width, height)
            elif self.dst_format=="YUV420P" and full_range and xpra_libyuv_has_ABGRToJ420():
                # libyuv 1840 onwards has a native full-range ABGR->J420 path, no swap needed:
                fn_name = "ABGRToJ420"
                with nogil:
                    result = xpra_ABGRToJ420(src, stride,
                                             out_planes[0], self.out_stride[0],
                                             out_planes[1], self.out_stride[1],
                                             out_planes[2], self.out_stride[2],
                                             width, height)
            elif self.dst_format in ("YUV420P", "YUV444P"):
                # libyuv has no limited-range ABGR->I420 path, and no ABGR->*444 path at all:
                # do a SIMD byte-swap to BGRX first, then reuse the ARGB* conversion below
                swap_buffer = <uint8_t*> memalign(swap_buffer_size)
                if swap_buffer==NULL:
                    raise RuntimeError(f"failed to allocate {swap_buffer_size} bytes for the swap buffer")
                with nogil:
                    swap_result = ABGRToARGB(src, stride, swap_buffer, stride, width, height)
                if swap_result!=0:
                    memfree(swap_buffer)
                    raise RuntimeError(f"libyuv.ABGRToARGB failed and returned {swap_result}")
                argb_src = <const uint8_t*> swap_buffer
                if self.dst_format=="YUV420P" and full_range:
                    # older libyuv snapshots lack ABGRToJ420:
                    fn_name = "ARGBToJ420"
                    with nogil:
                        result = ARGBToJ420(argb_src, stride,
                                            out_planes[0], self.out_stride[0],
                                            out_planes[1], self.out_stride[1],
                                            out_planes[2], self.out_stride[2],
                                            width, height)
                elif self.dst_format=="YUV420P":
                    fn_name = "ARGBToI420"
                    with nogil:
                        result = ARGBToI420(argb_src, stride,
                                            out_planes[0], self.out_stride[0],
                                            out_planes[1], self.out_stride[1],
                                            out_planes[2], self.out_stride[2],
                                            width, height)
                elif full_range and xpra_libyuv_has_ARGBToJ444():
                    fn_name = "ARGBToJ444"
                    with nogil:
                        result = xpra_ARGBToJ444(argb_src, stride,
                                                 out_planes[0], self.out_stride[0],
                                                 out_planes[1], self.out_stride[1],
                                                 out_planes[2], self.out_stride[2],
                                                 width, height)
                else:
                    # Older libyuv snapshots lack ARGBToJ444.
                    fn_name = "ARGBToI444"
                    full_range = False
                    with nogil:
                        result = ARGBToI444(argb_src, stride,
                                            out_planes[0], self.out_stride[0],
                                            out_planes[1], self.out_stride[1],
                                            out_planes[2], self.out_stride[2],
                                            width, height)
                memfree(swap_buffer)
            else:
                raise RuntimeError(f"unexpected src format {self.src_format}")
        if result!=0:
            raise RuntimeError(f"libyuv.{fn_name} failed and returned {result}")
        cdef double elapsed = monotonic()-start
        log("libyuv.%s took %.1fms (full-range=%s)", fn_name, 1000.0*elapsed, bool(full_range))
        self.time += elapsed
        cdef object planes = []
        cdef object strides = []
        cdef object out_image
        if self.yuv_scaling:
            start = monotonic()
            scaled_buffer = <unsigned char*> memalign(self.scaled_buffer_size)
            if scaled_buffer==NULL:
                raise RuntimeError(f"failed to allocate {self.scaled_buffer_size} bytes for scaled buffer")
            with nogil:
                for i in range(self.planes):
                    scaled_planes[i] = scaled_buffer + self.scaled_offsets[i]
                    ScalePlane(out_planes[i], self.out_stride[i],
                               self.out_width[i], self.out_height[i],
                               scaled_planes[i], self.scaled_stride[i],
                               self.scaled_width[i], self.scaled_height[i],
                               self.filtermode)
            elapsed = monotonic()-start
            log("libyuv.ScalePlane %i times, took %.1fms", self.planes, 1000.0*elapsed)
            for i in range(self.planes):
                strides.append(self.scaled_stride[i])
                planes.append(PyMemoryView_FromMemory(<char *> scaled_planes[i], self.scaled_size[i], PyBUF_WRITE))
            self.frames += 1
            out_image = YUVImageWrapper(0, 0, self.dst_width, self.dst_height, planes, self.dst_format, 24, strides, 1, self.planes)
            out_image.cython_buffer = <uintptr_t> scaled_buffer
        else:
            #use output buffer directly:
            for i in range(self.planes):
                strides.append(self.out_stride[i])
                plane = PyMemoryView_FromMemory(<char *> out_planes[i], self.out_size[i], PyBUF_WRITE)
                planes.append(plane)
            self.frames += 1
            out_image = YUVImageWrapper(0, 0, self.dst_width, self.dst_height, planes, self.dst_format, 24, strides, 1, self.planes)
            out_image.cython_buffer = <uintptr_t> output_buffer
        if SHOW_PLANE_RANGES:
            divs = get_subsampling_divs(self.dst_format)
            for i in range(self.planes):
                xdiv, ydiv = divs[i]
                show_plane_range("YUV"[i], planes[i], self.dst_width // xdiv, strides[i], self.dst_height // ydiv)
        out_image.set_full_range(bool(full_range))
        return out_image


def selftest(full = False) -> None:
    global MAX_WIDTH, MAX_HEIGHT
    from xpra.codecs.checks import testcsc, get_csc_max_size
    from xpra.codecs.libyuv import converter
    maxw, maxh = MAX_WIDTH, MAX_HEIGHT
    testcsc(converter, full)
    if full:
        # probing all the way up to 32768x32768 needs up to 11GB of RAM per conversion,
        # which starves the 16GB CI runners, so stop at 16384:
        limit = 16384
        mw, mh = get_csc_max_size(converter, limit_w=limit, limit_h=limit)
        # only lower the limits if the probe hit one below the size it stopped at:
        if mw < limit:
            MAX_WIDTH = min(maxw, mw)
        if mh < limit:
            MAX_HEIGHT = min(maxh, mh)
