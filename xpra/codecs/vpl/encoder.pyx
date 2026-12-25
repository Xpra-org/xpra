# This file is part of Xpra.
# Copyright (C) 2026 Netflix, Inc.
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# ABOUTME: Intel oneVPL H.264 hardware encoder.
# ABOUTME: Wraps the C vpl_encode API; accepts NV12 system-memory frames.

#cython: wraparound=False

import os
from threading import RLock
from time import monotonic
from typing import Any
from collections.abc import Sequence

from xpra.codecs.constants import (
    VideoSpec, EncodingNotSupported, check_plane_buffer, get_profile, get_level, get_level_value, get_level_tuple, is_screen_content, is_video_content,
)
from xpra.codecs.image import ImageWrapper
from xpra.util.objects import typedict, AtomicInteger
from xpra.log import Logger

log = Logger("encoder", "vpl")

from cpython.buffer cimport PyBuffer_Release, PyBUF_ANY_CONTIGUOUS
from libc.stdint cimport uint8_t, uintptr_t
from libc.string cimport memset
from xpra.codecs.vpl.common cimport vpl_log_fn, vpl_log_callback


cdef extern from "Python.h":
    int PyObject_GetBuffer(object obj, Py_buffer *view, int flags)


cdef extern from "vpl_encode.h":
    ctypedef struct VPLEncoder:
        pass

    ctypedef enum VPLEncodeStatus:
        VPL_ENC_OK
        VPL_ENC_NEED_MORE_INPUT
        VPL_ENC_ERROR
        VPL_ENC_NOT_AVAILABLE

    ctypedef enum VPLEncodeFrameType:
        VPL_ENC_FRAME_UNKNOWN
        VPL_ENC_FRAME_IDR
        VPL_ENC_FRAME_I
        VPL_ENC_FRAME_P

    ctypedef enum VPLEncodeContent:
        VPL_ENC_CONTENT_UNKNOWN
        VPL_ENC_CONTENT_SCREEN
        VPL_ENC_CONTENT_VIDEO

    ctypedef enum VPLEncodeProfile:
        VPL_ENC_PROFILE_CONSTRAINED_BASELINE
        VPL_ENC_PROFILE_MAIN
        VPL_ENC_PROFILE_HIGH

    ctypedef struct VPLEncodedFrame:
        uint8_t *data
        int      size
        VPLEncodeFrameType frame_type
        int      us_copy
        int      us_submit
        int      us_sync

    VPLEncodeStatus vpl_encode_startup()
    void            vpl_encode_shutdown()
    VPLEncodeStatus vpl_encoder_create(VPLEncoder **out, int width, int height,
                                        int quality, int speed, VPLEncodeProfile profile, int level,
                                        int low_power, int content_hint, int full_range) nogil
    void            vpl_encoder_destroy(VPLEncoder *enc) nogil
    VPLEncodeStatus vpl_encoder_encode(VPLEncoder *enc,
                                        const uint8_t *y, int y_stride,
                                        const uint8_t *uv, int uv_stride,
                                        VPLEncodedFrame *frame) nogil
    VPLEncodeStatus vpl_encoder_flush(VPLEncoder *enc, VPLEncodedFrame *frame) nogil
    VPLEncodeStatus vpl_encoder_set_quality(VPLEncoder *enc, int quality)
    int             vpl_encoder_is_hardware(VPLEncoder *enc)
    int             vpl_encoder_get_scenario(VPLEncoder *enc)
    int             vpl_encoder_get_content_info(VPLEncoder *enc)
    int             vpl_encoder_get_width(VPLEncoder *enc)
    int             vpl_encoder_get_height(VPLEncoder *enc)
    int             vpl_encoder_get_last_status(VPLEncoder *enc)
    const char*     vpl_encoder_get_last_error(VPLEncoder *enc)
    const char*     vpl_encode_status_str(VPLEncodeStatus status)

    void            vpl_encode_set_log(vpl_log_fn fn)


cdef str frame_type_name(VPLEncodeFrameType frame_type):
    if frame_type == VPL_ENC_FRAME_IDR:
        return "IDR"
    if frame_type == VPL_ENC_FRAME_I:
        return "I"
    if frame_type == VPL_ENC_FRAME_P:
        return "P"
    return ""


generation = AtomicInteger()

SCENARIO_NAMES: dict[int, str] = {
    0: "unknown",
    1: "display-remoting",
    4: "live-streaming",
}
CONTENT_NAMES: dict[int, str] = {
    0: "unknown",
    1: "full-screen-video",
    2: "non-video-screen",
}

def content_hint(content_types: Sequence[str]) -> int:
    if is_screen_content(content_types):
        return VPL_ENC_CONTENT_SCREEN
    if is_video_content(content_types):
        return VPL_ENC_CONTENT_VIDEO
    return VPL_ENC_CONTENT_UNKNOWN


PROFILE_IDS = {
    "baseline": VPL_ENC_PROFILE_CONSTRAINED_BASELINE,
    "constrained-baseline": VPL_ENC_PROFILE_CONSTRAINED_BASELINE,
    "main": VPL_ENC_PROFILE_MAIN,
    "high": VPL_ENC_PROFILE_HIGH,
}


def get_vpl_profile(options: typedict) -> str:
    profile = get_profile(options)
    if profile not in PROFILE_IDS:
        log.warn("Warning: %r is not a valid VPL H.264 profile", profile)
        log.warn(" valid profiles are: %s", ", ".join(PROFILE_IDS))
        return "main"
    if profile == "baseline":
        return "constrained-baseline"
    return profile


def init_module(options: dict = None) -> None:
    log("vpl.encoder.init_module()")
    vpl_encode_set_log(vpl_log_callback)
    cdef VPLEncodeStatus status = vpl_encode_startup()
    if status != VPL_ENC_OK:
        raise ImportError("oneVPL H.264 encoder startup failed: %s" %
                          vpl_encode_status_str(status).decode("latin-1"))


def cleanup_module() -> None:
    vpl_encode_shutdown()


def get_version() -> tuple[int, int]:
    return 1, 0


def get_type() -> str:
    return "vpl"


def get_info() -> dict[str, Any]:
    return {
        "version": get_version(),
        "type": "vpl",
        "formats": ("NV12", ),
        "profiles": ("constrained-baseline", "main", "high"),
        "default-profile": "main",
        "default-low-power": False,
    }


def get_encodings() -> Sequence[str]:
    return ("h264", )


MAX_WIDTH, MAX_HEIGHT = 4096, 4096


def get_specs() -> Sequence[VideoSpec]:
    return (
        VideoSpec(
            encoding="h264",
            input_colorspace="NV12",
            output_colorspaces=("YUV420P", ),
            has_lossless_mode=False,
            codec_class=Encoder,
            codec_type=get_type(),
            quality=80, speed=90,
            size_efficiency=70,
            setup_cost=10,
            min_w=64, min_h=64,
            width_mask=0xFFFE, height_mask=0xFFFE,
            max_w=MAX_WIDTH, max_h=MAX_HEIGHT,
            cpu_cost=10,
            gpu_cost=50,
        ),
    )


cdef class Encoder:
    cdef VPLEncoder *context
    cdef unsigned long frames
    cdef int width
    cdef int height
    cdef int quality
    cdef int speed
    cdef int low_power
    cdef int content_hint
    cdef object content_types
    cdef object profile
    cdef double level
    cdef object src_format
    cdef object encoding
    cdef object file
    cdef object lock
    cdef uint8_t ready
    cdef int delayed
    cdef int full_range
    cdef uint8_t range_pending

    cdef object __weakref__

    def __cinit__(self):
        self.lock = RLock()

    def init_context(self, encoding: str, int width, int height, src_format: str,
                     options: typedict) -> None:
        log("vpl.encoder.init_context%s", (encoding, width, height, src_format, options))
        assert encoding == "h264", "unsupported encoding: %s" % encoding
        assert src_format == "NV12", "invalid source format: %s" % src_format
        assert options.intget("scaled-width", width) == width, "vpl encoder does not handle scaling"
        assert options.intget("scaled-height", height) == height, "vpl encoder does not handle scaling"
        if width & 1 or height & 1:
            raise ValueError("invalid odd width %i or height %i for NV12" % (width, height))

        self.encoding = encoding
        self.src_format = src_format
        self.width = width
        self.height = height
        self.quality = options.intget("quality", 50)
        self.speed = options.intget("speed", 50)
        self.profile = get_vpl_profile(options)
        self.level = get_level(options, encoding=encoding, csc_mode=src_format)
        self.low_power = options.boolget("h264.low-power", False)
        self.content_types = options.strtupleget("content-types", ())
        self.content_hint = content_hint(self.content_types)
        self.frames = 0
        self.delayed = 0
        self.full_range = options.boolget("full-range", True)
        self.range_pending = 0
        self.create_context()

        self.file = None
        save_to_file = os.environ.get("XPRA_SAVE_TO_FILE", "")
        if save_to_file:
            filename = save_to_file + "vpl-" + str(generation.increase()) + ".h264"
            self.file = open(filename, "wb")
            log.info("saving h264 stream to %r", filename)

        self.ready = 1
        log("vpl h264 %s profile encoder initialized: hardware=%s, low-power=%s, content-types=%s, scenario=%s",
            self.profile, bool(vpl_encoder_is_hardware(self.context)), bool(self.low_power),
            self.content_types, SCENARIO_NAMES.get(vpl_encoder_get_scenario(self.context), ""))

    cdef void create_context(self):
        cdef VPLEncodeStatus status
        cdef VPLEncodeProfile profile_id = PROFILE_IDS[self.profile]
        cdef int level_idc = get_level_value(self.level, "h264") if self.level else 0
        with nogil:
            status = vpl_encoder_create(&self.context, self.width, self.height, self.quality,
                                        self.speed, profile_id, level_idc, self.low_power,
                                        self.content_hint, self.full_range)
        if status != VPL_ENC_OK:
            msg = "failed to create VPL encoder (%dx%d): %s" % (
                self.width, self.height, vpl_encode_status_str(status).decode("latin-1"))
            if status == VPL_ENC_NOT_AVAILABLE:
                raise EncodingNotSupported(msg)
            raise RuntimeError(msg)

    cdef void reinit_context(self):
        # the colour range is baked into the SPS VUI when the encoder is created,
        # so a range change needs a new encoder (and the next frame is a keyframe):
        cdef VPLEncoder *context = self.context
        self.context = NULL
        with nogil:
            vpl_encoder_destroy(context)
        self.delayed = 0
        # signal the new range with the first frame this encoder outputs, which may be delayed:
        self.range_pending = 1
        self.create_context()

    def is_ready(self) -> bool:
        return bool(self.ready)

    def is_closed(self) -> bool:
        return self.context == NULL

    def get_encoding(self) -> str:
        return self.encoding

    def get_type(self) -> str:
        return "vpl"

    def get_width(self) -> int:
        return self.width

    def get_height(self) -> int:
        return self.height

    def get_src_format(self) -> str:
        return self.src_format

    # ── why there is no set_encoding_speed() ───────────────────────────
    # xpra's "speed" maps to MFX mfx.TargetUsage (1..7), which is *not*
    # a per-frame knob — it's a preset selected at Init that picks an
    # entire encoding pipeline. Changing it at runtime touches:
    #
    #  - VME (motion estimation) hardware: search pattern, range, sub-pel
    #    refinement — programmed into GPU register state and LUTs at Init.
    #  - RDO depth: TU=1 walks every CU/PU partition, TU=7 uses early
    #    termination. Scratch buffers are sized for the chosen depth.
    #  - Reference topology (NumRefFrame, GopRefDist). A change invalidates
    #    the DPB and any in-flight async frames, and forces new SPS/PPS —
    #    so an IDR is unavoidable for the decoder to pick up the headers.
    #  - BRC internal state, which gets reseeded.
    #  - The command-buffer template the driver "compiles" at Init.
    #
    # In practice this means MFXVideoENCODE_Reset (when accepted) does the
    # same teardown/rebuild as Close+Init, and many drivers just refuse
    # with MFX_ERR_INCOMPATIBLE_VIDEO_PARAM. By contrast QP is a single
    # integer fed to the quantizer per macroblock — no search/partition/
    # ref/buffer state depends on it, which is why per-frame
    # mfxEncodeCtrl.QP works with no IDR and no driver round-trip.
    #
    # A future set_encoding_speed() should therefore:
    #   1. Batch — don't honour every small delta.
    #   2. Coincide with an IDR you'd send anyway (keyframe interval,
    #      scene change, explicit client request).
    #   3. Fall back to destroy+create when Reset is refused — at that
    #      point the cost is dominated by the pipeline rebuild, not by
    #      which API was used.
    def set_encoding_quality(self, int pct) -> None:
        # Per-frame mfxEncodeCtrl.QP override. Only effective in CQP mode;
        # ICQ-driven sessions fall through silently (set_quality returns
        # VPL_ENC_NOT_AVAILABLE) — speed/quality reconfig for ICQ needs
        # the heavier MFXVideoENCODE_Reset path that pass 2 will add.
        if pct < 0 or pct > 100:
            raise ValueError("invalid quality percentage: %s" % pct)
        with self.lock:
            if self.context == NULL:
                return
            if pct == self.quality:
                return
            # Mirror x264: ignore sub-5pt jitter, but always honour transitions
            # to/from the boundary so a user-pinned high or low quality lands.
            if abs(self.quality - pct) <= 4 and pct not in (0, 100) and self.quality not in (0, 100):
                return
            self.quality = pct
            vpl_encoder_set_quality(self.context, pct)

    def __repr__(self):
        if not self.ready:
            return "vpl_encoder(uninitialized)"
        return "vpl_encoder(%ix%i)" % (self.width, self.height)

    def __dealloc__(self):
        self.clean()

    def clean(self) -> None:
        cdef VPLEncoder *context
        with self.lock:
            context = self.context
            if context != NULL:
                log("vpl encoder close context %#x", <uintptr_t> context)
                self.context = NULL
                with nogil:
                    vpl_encoder_destroy(context)
            self.ready = 0
            self.frames = 0
            self.width = 0
            self.height = 0
            self.src_format = ""
            self.encoding = ""
            self.profile = ""
            self.level = 0
            self.content_types = ()
            self.content_hint = VPL_ENC_CONTENT_UNKNOWN
            self.delayed = 0
            f = self.file
            if f:
                self.file = None
                f.close()

    def get_info(self) -> dict[str, Any]:
        info = get_info()
        info |= {
            "frames"    : int(self.frames),
            "width"     : self.width,
            "height"    : self.height,
            "src_format": self.src_format,
            "encoding"  : self.encoding,
            "quality"   : self.quality,
            "speed"     : self.speed,
            "profile"   : self.profile,
            "level"     : get_level_tuple(self.level),
            "low-power" : bool(self.low_power),
            "delayed"   : self.delayed,
            "content-types": self.content_types,
        }
        if self.context:
            info["hardware"] = bool(vpl_encoder_is_hardware(self.context))
            info["scenario"] = SCENARIO_NAMES.get(vpl_encoder_get_scenario(self.context), "")
            info["content-info"] = CONTENT_NAMES.get(vpl_encoder_get_content_info(self.context), "")
        return info

    cdef tuple _make_result(self, VPLEncodedFrame *frame):
        bdata = frame.data[:frame.size]
        f = self.file
        if f:
            f.write(bdata)
        client_options = {
            "frame": int(self.frames),
        }
        frame_type = frame_type_name(frame.frame_type)
        if frame_type:
            client_options["type"] = frame_type
        if self.delayed:
            self.delayed = max(0, self.delayed - 1)
            client_options["delayed"] = self.delayed
            if self.frames == 0 and self.delayed:
                # the frames are late, but still in order (see `GopRefDist` in `vpl_encode.c`):
                client_options["b-frames"] = False
        if self.range_pending or (self.frames == 0 and not self.full_range):
            client_options["full-range"] = bool(self.full_range)
            self.range_pending = 0
        if self.frames == 0:
            client_options["profile"] = self.profile
        self.frames += 1
        return bdata, client_options

    def compress_image(self, image: ImageWrapper, options: typedict) -> tuple[bytes, dict]:
        cdef VPLEncodedFrame frame
        cdef Py_buffer y_buf
        cdef Py_buffer uv_buf
        cdef VPLEncodeStatus status = VPL_ENC_ERROR
        cdef int requested_quality
        cdef int y_stride
        cdef int uv_stride

        with self.lock:
            assert self.context != NULL, "encoder is closed"
            if image.get_width()<self.width or image.get_height()<self.height:
                raise ValueError("invalid image size: %ix%i (minimum is %ix%i)" % (
                    image.get_width(), image.get_height(), self.width, self.height))
            if image.get_pixel_format() != "NV12":
                raise ValueError("expected NV12 but got %s" % image.get_pixel_format())

            if bool(image.get_full_range()) != bool(self.full_range):
                self.full_range = bool(image.get_full_range())
                self.reinit_context()

            requested_quality = options.intget("quality", -1)
            if requested_quality >= 0:
                self.set_encoding_quality(requested_quality)

            pixels = tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes()))
            strides = image.get_rowstride()
            if len(pixels) != 2 or len(strides) != 2:
                raise ValueError("expected 2 NV12 planes and 2 strides, got %i and %i" % (len(pixels), len(strides)))
            y_stride = strides[0]
            uv_stride = strides[1]

            start = monotonic()
            memset(&y_buf, 0, sizeof(Py_buffer))
            memset(&uv_buf, 0, sizeof(Py_buffer))
            try:
                if PyObject_GetBuffer(pixels[0], &y_buf, PyBUF_ANY_CONTIGUOUS):
                    raise ValueError("failed to read NV12 Y plane from %s" % type(pixels[0]))
                if PyObject_GetBuffer(pixels[1], &uv_buf, PyBUF_ANY_CONTIGUOUS):
                    raise ValueError("failed to read NV12 UV plane from %s" % type(pixels[1]))
                check_plane_buffer(y_buf.len, self.width, self.height, y_stride, 1, "NV12 Y plane")
                # the UV plane has half the rows, each with `width / 2` pairs of samples:
                check_plane_buffer(uv_buf.len, self.width, self.height // 2, uv_stride, 1, "NV12 UV plane")
                with nogil:
                    status = vpl_encoder_encode(self.context,
                                                <const uint8_t *> y_buf.buf, y_stride,
                                                <const uint8_t *> uv_buf.buf, uv_stride,
                                                &frame)
            finally:
                if uv_buf.buf:
                    PyBuffer_Release(&uv_buf)
                if y_buf.buf:
                    PyBuffer_Release(&y_buf)

            if status == VPL_ENC_NEED_MORE_INPUT:
                self.delayed += 1
                return b"", {"frame": int(self.frames), "delayed": self.delayed}

            if status != VPL_ENC_OK:
                detail = vpl_encoder_get_last_error(self.context).decode("utf-8", "replace")
                last_sts = vpl_encoder_get_last_status(self.context)
                raise RuntimeError("vpl encode error: %s (detail: %s, sts=%d)" % (
                    vpl_encode_status_str(status).decode("latin-1"), detail, last_sts))

            bdata, client_options = self._make_result(&frame)
            elapsed = int((monotonic() - start) * 1000000)
            log("vpl encoded %dx%d frame %i as %s: %i bytes in %dms copy=%dus submit=%dus sync=%dus",
                self.width, self.height, self.frames, client_options.get("type", ""),
                len(bdata), (elapsed + 500) // 1000,
                frame.us_copy, frame.us_submit, frame.us_sync)
            return bdata, client_options

    def flush(self, delayed: int = 0) -> tuple[bytes, dict]:
        cdef VPLEncodedFrame frame
        cdef VPLEncodeStatus status
        with self.lock:
            if self.context == NULL:
                return b"", {}
            with nogil:
                status = vpl_encoder_flush(self.context, &frame)
            if status == VPL_ENC_NEED_MORE_INPUT:
                self.delayed = 0
                return b"", {"delayed": 0}
            if status != VPL_ENC_OK:
                detail = vpl_encoder_get_last_error(self.context).decode("utf-8", "replace")
                last_sts = vpl_encoder_get_last_status(self.context)
                raise RuntimeError("vpl flush error: %s (detail: %s, sts=%d)" % (
                    vpl_encode_status_str(status).decode("latin-1"), detail, last_sts))
            return self._make_result(&frame)


def selftest(full=False) -> None:
    log("vpl encoder selftest: %s", get_info())
    from xpra.codecs.checks import testencoder
    from xpra.codecs.vpl import encoder
    assert testencoder(encoder, full, typedict())
