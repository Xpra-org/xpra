# This file is part of Xpra.
# Copyright (C) 2026 Netflix, Inc.
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# ABOUTME: MediaFoundation video encoder for Windows (H.264, HEVC).
# ABOUTME: Wraps the C mf_encode API to implement xpra's VideoEncoder protocol.
# ABOUTME: Takes YUV420P, or BGRX converted to NV12 on the GPU - from D3D11 textures without a copy.

#cython: wraparound=False

from time import monotonic
from typing import Any
from collections.abc import Sequence

from xpra.codecs.constants import (
    VideoSpec, ColorRange, EncodingNotSupported, check_plane_buffer,
    get_profile, get_level, get_level_value, get_level_tuple, is_screen_content,
)
from xpra.util.env import envint, envbool, first_time
from xpra.util.objects import typedict
from xpra.codecs.image import ImageWrapper
from xpra.log import Logger
log = Logger("encoder", "mf")

from cpython.buffer cimport PyBuffer_Release, PyBUF_ANY_CONTIGUOUS
from libc.stdint cimport uint8_t, uintptr_t
from libc.string cimport memset

cdef extern from "Python.h":
    int PyObject_GetBuffer(object obj, Py_buffer *view, int flags)

cdef extern from "mf_encode.h":
    ctypedef struct MFEncoder:
        pass

    ctypedef enum MFEncodeStatus:
        MF_ENC_OK
        MF_ENC_NEED_MORE_INPUT
        MF_ENC_ERROR
        MF_ENC_NOT_AVAILABLE

    ctypedef struct MFEncodedFrame:
        uint8_t *data
        int      data_len
        int      is_keyframe
        int      delayed
        int      us_input
        int      us_output

    ctypedef enum MFContentType:
        MF_CONTENT_UNKNOWN
        MF_CONTENT_SCREEN
        MF_CONTENT_VIDEO

    ctypedef enum MFInputFormat:
        MF_INPUT_YUV420P
        MF_INPUT_BGRX

    ctypedef enum MFEncodeProfile:
        MF_ENC_PROFILE_CONSTRAINED_BASELINE
        MF_ENC_PROFILE_MAIN
        MF_ENC_PROFILE_HIGH

    ctypedef struct MFEncoderTuning:
        int content_type
        int quality
        int speed
        int bandwidth_limit
        MFEncodeProfile profile
        int level

    ctypedef struct MFTuningInfo:
        int codec_api
        int rate_control
        int mean_bitrate
        int max_bitrate
        int quality
        int quality_vs_speed
        int gop_size
        int bframes
        int low_latency
        int content_type
        int adaptive_mode
        int cabac
        int profile
        int level

    int MF_CODEC_H264
    int MF_CODEC_HEVC

    MFEncodeStatus mf_encode_startup()
    void           mf_encode_shutdown()
    MFEncodeStatus mf_encode_set_device(void *d3d11_device)
    MFEncodeStatus mf_encoder_create(MFEncoder **out, int codec, int input_format,
                                     int width, int height, int full_range,
                                     const MFEncoderTuning *tuning)
    void           mf_encoder_destroy(MFEncoder *enc)
    MFEncodeStatus mf_encoder_set_tuning(MFEncoder *enc, const MFEncoderTuning *tuning)
    void           mf_encoder_get_tuning_info(MFEncoder *enc, MFTuningInfo *info)
    const char*    mf_rate_control_str(int rate_control)
    MFEncodeStatus mf_encoder_encode(MFEncoder *enc,
                                      const uint8_t *y_data, int y_stride,
                                      const uint8_t *u_data, int u_stride,
                                      const uint8_t *v_data, int v_stride,
                                      int width, int height,
                                      MFEncodedFrame *frame) nogil
    MFEncodeStatus mf_encoder_encode_texture(MFEncoder *enc, void *texture, int x, int y,
                                             MFEncodedFrame *frame) nogil
    MFEncodeStatus mf_encoder_encode_bgrx(MFEncoder *enc, const uint8_t *pixels, int stride,
                                          MFEncodedFrame *frame) nogil
    MFEncodeStatus mf_encoder_flush(MFEncoder *enc, MFEncodedFrame *frame) nogil
    const char*    mf_encode_status_str(MFEncodeStatus status)
    long           mf_encoder_get_last_hr(MFEncoder *enc)
    const char*    mf_encoder_get_last_error(MFEncoder *enc)
    const char*    mf_encoder_get_name(MFEncoder *enc)
    int            mf_encoder_is_hardware(MFEncoder *enc)
    int            mf_hardware_wedged()

    ctypedef void (*mf_log_fn)(const char *msg)
    void           mf_encode_set_log(mf_log_fn fn)


cdef void _mf_enc_log_callback(const char *msg) noexcept with gil:
    log("%s", msg.decode("utf-8", "replace"))


def init_module(options: dict = None) -> None:
    log("mf.encoder.init_module()")
    mf_encode_set_log(_mf_enc_log_callback)
    cdef MFEncodeStatus status = mf_encode_startup()
    if status != MF_ENC_OK:
        raise ImportError("MediaFoundation encoder startup failed: %s" %
                          mf_encode_status_str(status).decode("latin-1"))
    log("mf: encoder startup ok")


def cleanup_module() -> None:
    mf_encode_shutdown()


def get_version() -> tuple[int, int]:
    return 1, 0


def get_type() -> str:
    return "mf"


def get_info() -> dict[str, Any]:
    return {
        "version": get_version(),
        "type": "MediaFoundation",
        "h264-profiles": ("constrained-baseline", "main", "high"),
        "h264-default-profile": "main",
    }


CODECS: dict[str, int] = {
    "h264": MF_CODEC_H264,
    "h265": MF_CODEC_HEVC,
}

# the encodings which can also take "BGRX" input, converted to NV12 by the D3D11 video processor
# on the device shared with the DXGI screen capture, so that its frames never leave the GPU.
# The selftest probes these separately, so that a failure only disables this input format:
BGRX_ENCODINGS: Sequence[str] = tuple(CODECS) if envbool("XPRA_MF_BGRX", True) else ()

INPUT_FORMATS: dict[str, int] = {
    "YUV420P": MF_INPUT_YUV420P,
    "BGRX": MF_INPUT_BGRX,
}


def get_shared_device_ptr() -> int:
    """
    The D3D11 device shared with the DXGI screen capture, whatever its vendor:
    the hardware MFTs of AMD, Intel and NVIDIA all take textures.
    """
    try:
        from xpra.platform.win32.d3d11.device import get_shared_device
        return get_shared_device().get_ptr()
    except (ImportError, RuntimeError) as e:
        log("get_shared_device()", exc_info=True)
        if first_time("mf-shared-device"):
            log.warn("Warning: cannot use the shared D3D11 device: %s", e)
        return 0


H264_PROFILE_IDS = {
    "baseline": MF_ENC_PROFILE_CONSTRAINED_BASELINE,
    "constrained-baseline": MF_ENC_PROFILE_CONSTRAINED_BASELINE,
    "main": MF_ENC_PROFILE_MAIN,
    "high": MF_ENC_PROFILE_HIGH,
}


def get_h264_profile(options: typedict) -> str:
    profile = get_profile(options)
    if profile not in H264_PROFILE_IDS:
        log.warn("Warning: %r is not a valid Media Foundation H.264 profile", profile)
        log.warn(" valid profiles are: %s", ", ".join(H264_PROFILE_IDS))
        return "main"
    if profile == "baseline":
        return "constrained-baseline"
    return profile


# The `pic_order_cnt_type` of the Main / High profile streams of the MFT we get for each
# encoding and input format, once we have seen one: MediaFoundation has no setting for it,
# AMD's MFTs write 0 and NVIDIA's write 2. openh264 cannot decode type 0 at these profiles:
# it holds the frames back until it runs out of buffers, see `Encoder.check_poc_type`.
POC_TYPES: dict[tuple[str, str], int] = {}


def get_encodings() -> Sequence[str]:
    return tuple(CODECS.keys())


# AMD's HEVC MFT has a hole at a width of exactly 128 pixels (at any height):
# it accepts the format, encodes the first frame and then stops asking for
# input - and a hardware MFT that has stopped answering cannot even be released
# safely afterwards (see `mf_encoder_destroy`). Narrower than that it refuses
# the format outright, which costs nothing at all: `mf_encoder_create` just
# moves on to the software encoder. So h265 is only offered from a width well
# clear of the hole; h264 has no such trouble at any size we have tried.
MIN_SIZES: dict[str, tuple[int, int]] = {
    "h264": (64, 64),
    "h265": (192, 128),
}


def get_min_size(encoding: str) -> tuple[int, int]:
    return MIN_SIZES.get(encoding, (64, 64))


MAX_WIDTH, MAX_HEIGHT = 4096, 4096


# Most MFTs (the Microsoft software encoder included) only accept their tuning
# when the encoder is created, so the only way to honour a quality or speed
# change is to build a new encoder - which costs a keyframe, and on a hardware
# MFT a whole new encoding session. So we only do it for a change big enough to
# be worth that, and never more often than `XPRA_MF_RETUNE_DELAY` seconds:
RETUNE_THRESHOLD = envint("XPRA_MF_RETUNE_THRESHOLD", 30)
RETUNE_DELAY = envint("XPRA_MF_RETUNE_DELAY", 5)


# the content-types that are continuous tone rather than synthetic
# (the same split as the openh264 encoder makes):
VIDEO_CONTENT_TYPES: Sequence[str] = ("video", "picture")

# a hardware MFT giving up is worth saying out loud, but only once:
HARDWARE_WARNED = False


def get_content_type(content_types: Sequence[str]) -> int:
    """ map xpra's window content-types onto the hints the MFT understands """
    if is_screen_content(content_types):
        return MF_CONTENT_SCREEN
    if any(x in content_types for x in VIDEO_CONTENT_TYPES):
        return MF_CONTENT_VIDEO
    # an unlabelled window is encoded as screen content, which is what it is
    # until something tells us otherwise - see `is_video_content` in `mf_encode.c`
    return MF_CONTENT_UNKNOWN


CONTENT_TYPE_NAMES: dict[int, str] = {
    MF_CONTENT_UNKNOWN  : "unknown",
    MF_CONTENT_SCREEN   : "screen",
    MF_CONTENT_VIDEO    : "video",
}


def get_spec(encoding: str, input_colorspace: str) -> VideoSpec:
    min_w, min_h = get_min_size(encoding)
    if input_colorspace == "BGRX":
        # the colourspace conversion runs on the GPU, and it subsamples:
        kwargs = {
            "cpu_cost": 10,
            "gpu_cost": 100,
            "full_range": False,
        }
    else:
        kwargs = {
            "cpu_cost": 100,
            "gpu_cost": 0,
        }
    return VideoSpec(
        encoding=encoding,
        input_colorspace=input_colorspace,
        output_colorspaces=("YUV420P", ),
        has_lossless_mode=False,
        codec_class=Encoder,
        codec_type=get_type(),
        quality=40, speed=60,
        size_efficiency=40,
        setup_cost=50,
        min_w=min_w, min_h=min_h,
        width_mask=0xFFFE, height_mask=0xFFFE,
        max_w=MAX_WIDTH, max_h=MAX_HEIGHT,
        **kwargs,
    )


def get_specs() -> Sequence[VideoSpec]:
    specs = []
    for encoding in CODECS:
        specs.append(get_spec(encoding, "YUV420P"))
        if encoding in BGRX_ENCODINGS:
            specs.append(get_spec(encoding, "BGRX"))
    return tuple(specs)


cdef class Encoder:
    cdef MFEncoder *context
    cdef unsigned long frames
    cdef int width
    cdef int height
    cdef object encoding
    cdef object profile
    cdef double level
    cdef object src_format
    cdef bint full_range        # the colour range of the frames the current MFT encodes
    cdef bint range_pending     # the range has not been sent with a frame from this MFT yet
    cdef int range_signalled    # does this MFT's SPS carry the range: -1 until it has been checked
    cdef int quality
    cdef int speed
    cdef int bandwidth_limit
    cdef int content_type
    cdef object content_types
    cdef double last_reinit
    cdef uintptr_t device       # the D3D11 device of a "BGRX" encoder
    cdef bint poc_type_2        # the client can only decode `pic_order_cnt_type` 2 at Main and High
    cdef int poc_type           # what our stream uses, -1 until it has been checked

    cdef object __weakref__

    def init_context(self, encoding: str, int width, int height,
                     src_format: str, options: typedict) -> None:
        log("mf.encoder.init_context%s", (encoding, width, height, src_format, options))
        assert encoding in CODECS, "unsupported encoding: %s" % encoding
        assert src_format in INPUT_FORMATS, "invalid source format: %s" % src_format
        self.encoding   = encoding
        self.profile    = get_h264_profile(options) if encoding == "h264" else "main"
        self.poc_type_2 = encoding == "h264" and options.boolget("h264.poc-type-2", True)
        self.poc_type   = -1
        if self.needs_poc_check() and POC_TYPES.get((encoding, src_format)) == 0:
            # we already know that this MFT's stream would have to be replaced:
            log("using constrained-baseline instead of %r, for pic_order_cnt_type 2", self.profile)
            self.profile = "constrained-baseline"
        self.level      = get_level(options, encoding=encoding, csc_mode="YUV420P")
        self.src_format = src_format
        self.width      = width
        self.height     = height
        self.frames     = 0
        # the video processor converts "BGRX" to studio range:
        self.full_range = src_format != "BGRX" and options.boolget("full-range", True)
        self.quality    = options.intget("quality", 50)
        self.speed      = options.intget("speed", 50)
        self.bandwidth_limit = options.intget("bandwidth-limit", 0)
        self.content_types   = options.strtupleget("content-types", ())
        self.content_type    = get_content_type(self.content_types)
        self.create_context()

    cdef void fill_tuning(self, MFEncoderTuning *tuning,
                          int quality, int speed, int bandwidth_limit) noexcept:
        memset(tuning, 0, sizeof(MFEncoderTuning))
        tuning.content_type    = self.content_type
        tuning.quality         = quality
        tuning.speed           = speed
        tuning.bandwidth_limit = bandwidth_limit
        tuning.profile         = H264_PROFILE_IDS.get(self.profile, MF_ENC_PROFILE_MAIN)
        # `MF_MT_MPEG2_LEVEL` takes `eAVEncH264VLevel` / `eAVEncH265VLevel`,
        # both of which are numbered exactly like the level in the bitstream:
        tuning.level           = get_level_value(self.level, self.encoding) if self.level else 0

    cdef void create_context(self) except *:
        cdef MFEncoderTuning tuning
        self.fill_tuning(&tuning, self.quality, self.speed, self.bandwidth_limit)
        cdef int codec = CODECS[self.encoding]
        cdef int input_format = INPUT_FORMATS[self.src_format]
        cdef uintptr_t device = 0
        if input_format == MF_INPUT_BGRX:
            # the textures to encode live on this device, so the encoder has to run on it too:
            device = get_shared_device_ptr()
            if not device or mf_encode_set_device(<void *> device) != MF_ENC_OK:
                raise EncodingNotSupported("no D3D11 device for MF %s encoding from %s" % (
                    self.encoding, self.src_format))
        cdef MFEncodeStatus status = mf_encoder_create(&self.context, codec, input_format,
                                                       self.width, self.height, self.full_range, &tuning)
        if status != MF_ENC_OK:
            if status == MF_ENC_NOT_AVAILABLE:
                raise EncodingNotSupported("failed to create MF %s encoder (%dx%d): %s" % (
                    self.encoding, self.width, self.height,
                    mf_encode_status_str(status).decode("latin-1")))
            raise RuntimeError("failed to create MF %s encoder (%dx%d): %s" % (
                self.encoding, self.width, self.height,
                mf_encode_status_str(status).decode("latin-1")))
        self.device = device
        self.last_reinit = monotonic()
        # the first frame out of this MFT tells the client which range it is in, wherever it comes from:
        self.range_pending = True
        # we only know how to find the range in an H.264 SPS:
        self.range_signalled = -1 if self.encoding == "h264" else 0
        log("mf %s encoder created (%dx%d) from %s, content-type=%s quality=%i speed=%i, %s range",
            self.encoding, self.width, self.height, self.src_format,
            CONTENT_TYPE_NAMES.get(self.content_type, ""), self.quality, self.speed,
            "full" if self.full_range else "studio")

    def supports_gpu_input(self) -> bool:
        """ can we encode `D3D11Texture` buffers directly, see `DXGIImageWrapper.freeze_on_gpu()` """
        return self.context != NULL and self.device != 0

    cdef bint needs_poc_check(self) noexcept:
        # openh264 decodes Baseline whatever its `pic_order_cnt_type`:
        return self.poc_type_2 and self.poc_type < 0 and self.profile != "constrained-baseline"

    cdef bint check_poc_type(self, data) except -1:
        """
        Can the client decode this stream? Only its first keyframe needs checking:
        the `pic_order_cnt_type` is in its SPS, and MediaFoundation has no setting for it.
        Returns False if the encoder has to be replaced with a Baseline one.
        """
        if not data or not self.needs_poc_check():
            return True
        from xpra.codecs.h264_util import get_pic_order_cnt_type
        poc_type = get_pic_order_cnt_type(data)
        name = mf_encoder_get_name(self.context).decode("utf-8", "replace")
        log("%r writes pic_order_cnt_type %i at %s", name, poc_type, self.profile)
        if poc_type == 2:
            self.poc_type = poc_type
            POC_TYPES[(self.encoding, self.src_format)] = poc_type
            return True
        # 0, 1, or -1 if we cannot tell: Baseline is safe whatever it is
        POC_TYPES[(self.encoding, self.src_format)] = 0
        if first_time(f"mf-poc-type-{name}"):
            log.info("the %r encoder does not use pic_order_cnt_type 2 at %s", name, self.profile)
            log.info(" using constrained-baseline for openh264 clients")
        self.profile = "constrained-baseline"
        self.reinit_encoder()
        return False

    cdef bint range_in_bitstream(self, data, bint keyframe) except -1:
        """
        Does the bitstream tell the decoder which colour range it is in?
        No MFT documents what it does with the nominal range of its media types,
        so look for it in the SPS of the first keyframe: until then, or if it is not there,
        the client is told the range with every frame - as many of its decoders only
        fall back to the bitstream for the frames that do not say.
        """
        if self.range_signalled < 0 and keyframe:
            from xpra.codecs.h264_util import get_video_full_range
            bitstream = get_video_full_range(data)
            expected = ColorRange.FULL if self.full_range else ColorRange.STUDIO
            self.range_signalled = int(bitstream == expected)
            log("%r writes %s range in its SPS, expected %s",
                mf_encoder_get_name(self.context).decode("utf-8", "replace"),
                bitstream.name.lower(), expected.name.lower())
        return self.range_signalled > 0

    cdef dict make_client_options(self, data, MFEncodedFrame *frame):
        """ the options for a frame the MFT handed back, from `compress_image` or `flush` """
        cdef MFTuningInfo tuning
        client_options: dict[str, Any] = {
            "frame"     : int(self.frames),
        }
        if self.src_format == "BGRX":
            client_options["csc"] = "YUV420P"
        if not self.range_in_bitstream(data, frame.is_keyframe) or self.range_pending:
            client_options["full-range"] = bool(self.full_range)
            self.range_pending = False
        if frame.is_keyframe:
            client_options["type"] = "IDR"
        if frame.delayed > 0:
            client_options["delayed"] = frame.delayed
            if self.frames == 0:
                mf_encoder_get_tuning_info(self.context, &tuning)
                if tuning.bframes == 0:
                    # the frames are late, but still in order.
                    # (if the MFT did not let us turn b-frames off, then we can't tell)
                    client_options["b-frames"] = False
        if self.frames == 0:
            client_options["profile"] = self.profile
        self.frames += 1
        return client_options

    cdef void reinit_encoder(self) except *:
        # close and reopen the MFT with the current tuning:
        # the next encoded frame will be a fresh keyframe carrying a new SPS
        cdef MFEncoder *context = self.context
        if context:
            self.context = NULL
            mf_encoder_destroy(context)
        self.create_context()

    cdef bint set_tuning(self, int quality, int speed, int bandwidth_limit) except -1:
        """ retune the running encoder, returns True if it took """
        cdef MFEncoderTuning tuning
        self.fill_tuning(&tuning, quality, speed, bandwidth_limit)
        cdef MFEncodeStatus status = mf_encoder_set_tuning(self.context, &tuning)
        log("mf set_tuning(%i, %i, %i)=%s", quality, speed, bandwidth_limit,
            mf_encode_status_str(status).decode("latin-1"))
        if status != MF_ENC_OK:
            # this MFT will not be retuned while it is running: leave our own
            # values alone so that `should_reinit` can measure the drift
            return False
        self.quality = quality
        self.speed = speed
        self.bandwidth_limit = bandwidth_limit
        return True

    cdef bint should_reinit(self, int quality, int speed) noexcept:
        if abs(quality - self.quality) < RETUNE_THRESHOLD and abs(speed - self.speed) < RETUNE_THRESHOLD:
            return False
        return monotonic() - self.last_reinit >= RETUNE_DELAY

    def get_encoding(self) -> str:
        return self.encoding

    def get_src_format(self) -> str:
        return self.src_format

    def get_width(self) -> int:
        return self.width

    def get_height(self) -> int:
        return self.height

    def is_closed(self) -> bool:
        return self.context == NULL

    def get_type(self) -> str:
        return "mf"

    def __dealloc__(self):
        self.clean()

    def clean(self) -> None:
        log("mf encoder clean %#x", <uintptr_t> self.context)
        cdef MFEncoder *context = self.context
        if context:
            self.context = NULL
            mf_encoder_destroy(context)
        self.device = 0
        self.frames = 0
        self.width  = 0
        self.height = 0
        self.content_types = ()
        self.content_type = MF_CONTENT_UNKNOWN
        self.profile = ""
        self.level = 0

    def get_info(self) -> dict[str, Any]:
        info = get_info()
        info |= {
            "frames"        : int(self.frames),
            "width"         : self.width,
            "height"        : self.height,
            "encoding"      : self.encoding,
            "profile"       : self.profile,
            "level"         : get_level_tuple(self.level),
            "src_format"    : self.src_format,
            "quality"       : self.quality,
            "speed"         : self.speed,
            "content-types" : self.content_types,
            "content-type"  : CONTENT_TYPE_NAMES.get(self.content_type, ""),
        }
        if self.bandwidth_limit > 0:
            info["bandwidth-limit"] = self.bandwidth_limit
        if self.context:
            # which of the MFTs `MFTEnumEx` offered we ended up with:
            info["mft"] = mf_encoder_get_name(self.context).decode("utf-8", "replace")
            info["hardware"] = bool(mf_encoder_is_hardware(self.context))
            info["gpu-input"] = self.device != 0
            info["full-range"] = bool(self.full_range)
            if self.range_signalled >= 0:
                info["range-in-bitstream"] = bool(self.range_signalled)
            if self.poc_type >= 0:
                info["pic-order-cnt-type"] = self.poc_type
            info["tuning"] = self.get_tuning_info()
        return info

    def get_tuning_info(self) -> dict[str, Any]:
        """ what the MFT actually accepted - anything it refused is left out """
        cdef MFTuningInfo tuning
        mf_encoder_get_tuning_info(self.context, &tuning)
        info: dict[str, Any] = {
            "codec-api" : bool(tuning.codec_api),
        }
        rate_control = mf_rate_control_str(tuning.rate_control).decode("latin-1")
        if rate_control:
            info["rate-control"] = rate_control
        for name, value in {
            "mean-bitrate"      : tuning.mean_bitrate,
            "max-bitrate"       : tuning.max_bitrate,
            "quality"           : tuning.quality,
            "quality-vs-speed"  : tuning.quality_vs_speed,
            "gop-size"          : tuning.gop_size,
            "b-frames"          : tuning.bframes,
            "low-latency"       : tuning.low_latency,
            "video-content-type": tuning.content_type,
            "adaptive-mode"     : tuning.adaptive_mode,
            "cabac"             : tuning.cabac,
            "profile"           : tuning.profile,
            "level"             : tuning.level,
        }.items():
            if value >= 0:
                info[name] = value
        return info

    def compress_image(self, image: ImageWrapper, options: typedict) -> tuple[bytes, dict]:
        cdef MFEncodedFrame frame
        cdef MFEncodeStatus status

        assert self.context != NULL, "encoder is closed"

        cdef int width  = image.get_width()
        cdef int height = image.get_height()
        if self.src_format == "BGRX":
            # the video pipeline rounds the encoder size down, and sends the edges separately:
            if width < self.width or height < self.height:
                raise ValueError("image %dx%d is smaller than the encoder size %dx%d" % (
                    width, height, self.width, self.height))
        elif width != self.width or height != self.height:
            raise ValueError("image size %dx%d does not match the encoder size %dx%d" % (
                width, height, self.width, self.height))

        pf = image.get_pixel_format()
        if pf.replace("A", "X") != self.src_format:
            raise ValueError("expected %s but got %s" % (self.src_format, pf))

        content_types = options.strtupleget("content-types", ()) or self.content_types
        cdef int content_type = get_content_type(content_types)
        self.content_types = content_types
        cdef int quality = options.intget("quality", self.quality)
        cdef int speed = options.intget("speed", self.speed)
        cdef int bandwidth_limit = options.intget("bandwidth-limit", self.bandwidth_limit)
        # the video processor converts "BGRX" to studio range:
        cdef bint full_range = self.src_format != "BGRX" and image.get_full_range()
        # The rate control mode, the GOP length and the encoder's own content
        # hint are all chosen when the MFT is created and no open MFT will take
        # them back, so a window that changes content-type (ie: a browser tab
        # that starts playing a video) gets a new encoder - and a new IDR.
        # So does a new colour range, which is set on the media types: that way
        # every frame an MFT hands back, even a delayed one, is in its range.
        cdef bint reinit = content_type != self.content_type or full_range != self.full_range
        if not reinit and (quality != self.quality or speed != self.speed or bandwidth_limit != self.bandwidth_limit):
            reinit = not self.set_tuning(quality, speed, bandwidth_limit) and self.should_reinit(quality, speed)
        if reinit:
            self.content_type = content_type
            self.full_range = full_range
            self.quality = quality
            self.speed = speed
            self.bandwidth_limit = bandwidth_limit
            self.reinit_encoder()

        if self.src_format == "BGRX":
            status = self._compress_bgrx(image, &frame)
        else:
            status = self._compress_yuv420p(image, width, height, &frame)

        if status == MF_ENC_NEED_MORE_INPUT:
            # a hardware MFT that has not finished with this frame yet:
            # the server will come back for it via `flush`
            return b"", {"delayed": max(1, frame.delayed)}

        if status != MF_ENC_OK:
            detail  = mf_encoder_get_last_error(self.context).decode("utf-8", "replace")
            last_hr = mf_encoder_get_last_hr(self.context) & 0xFFFFFFFF
            global HARDWARE_WARNED
            if mf_hardware_wedged() and not HARDWARE_WARNED:
                HARDWARE_WARNED = True
                log.warn("Warning: the '%s' hardware encoder stopped responding",
                         mf_encoder_get_name(self.context).decode("utf-8", "replace"))
                log.warn(" MediaFoundation will use a software encoder from now on")
            raise RuntimeError("mf encode error: %s (detail: %s, hr=0x%08X)" % (
                mf_encode_status_str(status).decode("latin-1"), detail, last_hr))

        data = bytes(frame.data[:frame.data_len])
        if not self.check_poc_type(data):
            # this is the first frame we send, so encode it again with the Baseline encoder:
            return self.compress_image(image, options)

        log("mf encoded %8d bytes %dx%d keyframe=%s (input=%dus output=%dus)",
            frame.data_len, width, height, bool(frame.is_keyframe),
            frame.us_input, frame.us_output)
        return data, self.make_client_options(data, &frame)

    def flush(self, unsigned long frame_no) -> tuple[bytes, dict]:
        """ ask the encoder for a frame it is still holding (see `mf_encoder_flush`) """
        cdef MFEncodedFrame frame
        cdef MFEncodeStatus status
        if self.context == NULL:
            return b"", {}
        with nogil:
            status = mf_encoder_flush(self.context, &frame)
        log("mf flush(%i)=%s", frame_no, mf_encode_status_str(status).decode("latin-1"))
        if status != MF_ENC_OK:
            return b"", {}
        data = bytes(frame.data[:frame.data_len])
        if not self.check_poc_type(data):
            # we no longer have the frame to encode it again,
            # the next one will be the first keyframe from the Baseline encoder:
            return b"", {}
        log("mf flushed %8d bytes keyframe=%s delayed=%d",
            frame.data_len, bool(frame.is_keyframe), frame.delayed)
        return data, self.make_client_options(data, &frame)

    cdef MFEncodeStatus _compress_bgrx(self, image, MFEncodedFrame *frame):
        """ from the texture the image is frozen in on the GPU, or else from its pixels """
        cdef MFEncodeStatus status
        cdef uintptr_t texture_ptr = 0
        cdef int x = 0
        cdef int y = 0
        texture = image.get_gpu_buffer()
        if texture is not None:
            from xpra.platform.win32.d3d11.image import D3D11Texture
            if (isinstance(texture, D3D11Texture) and texture.device == self.device
                    and texture.width >= self.width and texture.height >= self.height):
                texture_ptr = texture.texture
                x = texture.x
                y = texture.y
            else:
                log("cannot use GPU buffer %s", texture)
        if texture_ptr:
            with nogil:
                status = mf_encoder_encode_texture(self.context, <void *> texture_ptr, x, y, frame)
            return status

        cdef Py_buffer py_buf
        cdef const uint8_t *pixels_ptr
        cdef int stride = image.get_rowstride()
        if stride < self.width * 4:
            raise ValueError("invalid stride %d for width %d" % (stride, self.width))
        pixels = image.get_plane(0)
        if not pixels:
            raise ValueError("failed to get pixels from %s" % image)
        memset(&py_buf, 0, sizeof(Py_buffer))
        if PyObject_GetBuffer(pixels, &py_buf, PyBUF_ANY_CONTIGUOUS):
            raise ValueError("failed to read pixels from %s" % type(pixels))
        try:
            if py_buf.len < stride * (self.height - 1) + self.width * 4:
                raise ValueError("pixel buffer is too small: %d bytes for %dx%d with stride %d" % (
                    py_buf.len, self.width, self.height, stride))
            pixels_ptr = <const uint8_t *> py_buf.buf
            with nogil:
                status = mf_encoder_encode_bgrx(self.context, pixels_ptr, stride, frame)
        finally:
            PyBuffer_Release(&py_buf)
        return status

    cdef MFEncodeStatus _compress_yuv420p(self, image, int width, int height,
                                           MFEncodedFrame *frame):
        """Pin the three YUV420P planes and call the C encoder without holding the GIL."""
        cdef Py_buffer py_buf[3]
        cdef int i
        cdef const uint8_t *y_ptr
        cdef const uint8_t *u_ptr
        cdef const uint8_t *v_ptr
        cdef int y_stride, u_stride, v_stride
        cdef MFEncodeStatus status

        pixels  = tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes()))
        strides = image.get_rowstride()
        if len(pixels) != 3 or len(strides) != 3:
            raise ValueError("expected 3 planes and 3 strides for YUV420P, got %d and %d" % (len(pixels), len(strides)))

        y_stride = strides[0]
        u_stride = strides[1]
        v_stride = strides[2]

        for i in range(3):
            memset(&py_buf[i], 0, sizeof(Py_buffer))

        try:
            for i in range(3):
                if PyObject_GetBuffer(pixels[i], &py_buf[i], PyBUF_ANY_CONTIGUOUS):
                    raise ValueError("failed to read pixel plane %d from %s" % (i, type(pixels[i])))
                # the U and V planes are subsampled in both directions, rounding up:
                div = 2 if i else 1
                check_plane_buffer(py_buf[i].len, (width + div - 1) // div, (height + div - 1) // div,
                                   strides[i], 1, "YUV420P plane %s" % "YUV"[i])
            y_ptr = <const uint8_t *> py_buf[0].buf
            u_ptr = <const uint8_t *> py_buf[1].buf
            v_ptr = <const uint8_t *> py_buf[2].buf
            with nogil:
                status = mf_encoder_encode(self.context,
                                           y_ptr, y_stride,
                                           u_ptr, u_stride,
                                           v_ptr, v_stride,
                                           width, height, frame)
        finally:
            for i in range(3):
                if py_buf[i].buf:
                    PyBuffer_Release(&py_buf[i])
        return status


def probe_bgrx(encodings: Sequence[str], full: bool) -> Sequence[str]:
    from xpra.codecs.checks import test_encoder_spec, DEFAULT_TEST_SIZE
    W, H = DEFAULT_TEST_SIZE
    working = []
    for encoding in encodings:
        try:
            test_encoder_spec(get_spec(encoding, "BGRX"), encoding, "BGRX", "YUV420P", W, H, full, typedict())
            working.append(encoding)
        except EncodingNotSupported as e:
            # ie: no hardware encoder on the adapter that owns the screen
            log("BGRX input is not available for %s: %s", encoding, e)
        except Exception as e:
            log("BGRX input test failed for %s", encoding, exc_info=True)
            log.warn("Warning: the MF %s encoder cannot use BGRX input:", encoding)
            log.warn(" %s", e)
    return tuple(working)


def selftest(full=False) -> None:
    log("mf encoder selftest: %s", get_info())
    from xpra.codecs.checks import testencoder
    from xpra.codecs.mf import encoder
    global CODECS, BGRX_ENCODINGS
    bgrx = BGRX_ENCODINGS
    # test the YUV420P input on its own first, so that a failure of the colourspace conversion
    # on the GPU only disables the "BGRX" input, and not the whole encoding:
    BGRX_ENCODINGS = ()
    working = testencoder(encoder, full, typedict())
    CODECS = dict((k, v) for k, v in CODECS.items() if k in working)
    BGRX_ENCODINGS = probe_bgrx(tuple(encoding for encoding in bgrx if encoding in CODECS), full)
    log("mf specs()=%s", get_specs())
