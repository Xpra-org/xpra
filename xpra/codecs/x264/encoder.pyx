# This file is part of Xpra.
# Copyright (C) 2012 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

#cython: wraparound=False

import os
from time import monotonic
from typing import Any
from collections.abc import Sequence

from xpra.log import Logger
log = Logger("encoder", "x264")

from xpra.util.env import envint, envbool
from xpra.util.str_fn import csv
from xpra.util.objects import typedict, AtomicInteger
from xpra.codecs.image import ImageWrapper
from xpra.codecs.constants import (
    VideoSpec, CodecStateException, check_supported, check_encoder_scaling, get_profile, get_level, get_level_value, get_level_tuple,
    get_x264_quality, get_x264_preset, get_subsampling_divs,
)
from collections import deque

from cpython.buffer cimport PyObject_GetBuffer, PyBuffer_Release, PyBUF_ANY_CONTIGUOUS
from libc.string cimport memset
from libc.stdint cimport int64_t, uint64_t, uint8_t, uintptr_t
from xpra.buffers.membuf cimport memalign, memfree


MB_INFO = envbool("XPRA_X264_MB_INFO", False)
MAX_DELAYED_FRAMES = envint("XPRA_X264_MAX_DELAYED_FRAMES", 2)
THREADS = envint("XPRA_X264_THREADS", min(4, max(1, os.cpu_count()//2)))
MIN_SLICED_THREADS_SPEED = envint("XPRA_X264_SLICED_THREADS", 60)
LOGGING = os.environ.get("XPRA_X264_LOGGING", "WARNING")
SUPPORT_24BPP = envbool("XPRA_X264_SUPPORT_24BPP")
SUPPORT_30BPP = envbool("XPRA_X264_SUPPORT_30BPP", True)
TUNE = os.environ.get("XPRA_X264_TUNE")
LOG_NALS = envbool("XPRA_X264_LOG_NALS")
SAVE_TO_FILE: str = os.environ.get("XPRA_SAVE_TO_FILE", "")
BLANK_VIDEO = envbool("XPRA_X264_BLANK_VIDEO")
SUPPORT_ROI: bool = envbool("XPRA_X264_ROI", False)
ROI_CHANGED_DELTA: float = float(os.environ.get("XPRA_X264_ROI_CHANGED_DELTA", "-4"))
ROI_BACKGROUND_DELTA: float = float(os.environ.get("XPRA_X264_ROI_BACKGROUND_DELTA", "4"))
# UMH can search beyond HEX's 16-pixel radius without the cost of exhaustive search.
SCROLL_ME_RANGE = envint("XPRA_X264_SCROLL_ME_RANGE", 64)
# when slices may be lost (`datagram` mode), keep extra reference frames around
# so `x264_encoder_invalidate_reference` has older frames to fall back on:
DATAGRAM_DPB_SIZE = envint("XPRA_X264_DATAGRAM_DPB_SIZE", 4)


DEF X264_MBINFO_CONSTANT = 1


cdef extern from "string.h":
    int vsnprintf(char * s, size_t n, const char *fmt, va_list arg) noexcept nogil

cdef extern from "stdarg.h":
    ctypedef struct va_list:
        pass
    ctypedef struct fake_type:
        pass
    void va_start(va_list, void* arg)
    void* va_arg(va_list, fake_type)
    void va_end(va_list)
    fake_type int_type "int"

cdef extern from "x264.h":
    int X264_KEYINT_MAX_INFINITE

    int X264_BUILD

    int X264_LOG_DEBUG
    int X264_LOG_INFO
    int X264_LOG_WARNING
    int X264_LOG_ERROR

    int X264_CSP_I420
    int X264_CSP_I422
    int X264_CSP_I444
    int X264_CSP_BGR
    int X264_CSP_BGRA
    int X264_CSP_RGB
    int X264_CSP_NV12
    int X264_CSP_V210
    int X264_CSP_HIGH_DEPTH

    int X264_RC_CQP
    int X264_RC_CRF
    int X264_RC_ABR

    int X264_B_ADAPT_NONE
    int X264_B_ADAPT_FAST
    int X264_B_ADAPT_TRELLIS

    #enum
    int X264_ME_DIA
    int X264_ME_HEX
    int X264_ME_UMH
    int X264_ME_ESA
    int X264_ME_TESA

    #enum nal_unit_type_e
    int NAL_UNKNOWN
    int NAL_SLICE
    int NAL_SLICE_DPA
    int NAL_SLICE_DPB
    int NAL_SLICE_DPC
    int NAL_SLICE_IDR
    int NAL_SEI
    int NAL_SPS
    int NAL_PPS
    int NAL_AUD
    int NAL_FILLER

    #enum nal_priority_e
    int NAL_PRIORITY_DISPOSABLE
    int NAL_PRIORITY_LOW
    int NAL_PRIORITY_HIGH
    int NAL_PRIORITY_HIGHEST

    #frame type
    int X264_TYPE_AUTO              # Let x264 choose the right type
    int X264_TYPE_KEYFRAME
    int X264_TYPE_IDR
    int X264_TYPE_I
    int X264_TYPE_P
    int X264_TYPE_BREF
    int X264_TYPE_B

    int X264_WEIGHTP_NONE

    const char * const *x264_preset_names

    ctypedef struct rc:
        int         i_rc_method
        int         i_qp_constant       #0 to (51 + 6*(x264_bit_depth-8)). 0=lossless
        int         i_qp_min            #min allowed QP value
        int         i_qp_max            #max allowed QP value
        int         i_qp_step           #max QP step between frames

        int         i_bitrate
        float       f_rf_constant       #1pass VBR, nominal QP
        float       f_rf_constant_max   #In CRF mode, maximum CRF as caused by VBV
        float       f_rate_tolerance
        int         i_vbv_max_bitrate
        int         i_vbv_buffer_size
        float       f_vbv_buffer_init   #<=1: fraction of buffer_size. >1: kbit
        float       f_ip_factor
        float       f_pb_factor

        int         i_aq_mode           #psy adaptive QP. (X264_AQ_*)
        float       f_aq_strength
        int         b_mb_tree           #Macroblock-tree ratecontrol
        int         i_lookahead

        # 2pass
        int         b_stat_write        #Enable stat writing in psz_stat_out
        char        *psz_stat_out       #output filename (in UTF-8) of the 2pass stats file
        int         b_stat_read         #Read stat from psz_stat_in and use it
        char        *psz_stat_in        #input filename (in UTF-8) of the 2pass stats file

        # 2pass params (same as ffmpeg ones)
        float       f_qcompress         #0.0 => cbr, 1.0 => constant qp
        float       f_qblur             #temporally blur quants
        float       f_complexity_blur   #temporally blur complexity
        #x264_zone_t *zones              #ratecontrol overrides
        int         i_zones             #number of zone_t's
        char        *psz_zones          #alternate method of specifying zones

    ctypedef struct analyse:
        int         intra
        int         inter
        int         b_fast_pskip
        int         b_mb_info
        int         i_me_method         # motion estimation algorithm to use (X264_ME_*)
        int         i_me_range          # integer pixel motion estimation search range (from predicted mv) */
        int         i_mv_range          # maximum length of a mv (in pixels). -1 = auto, based on level */
        int         i_mv_range_thread   # minimum space between threads. -1 = auto, based on number of threads. */
        int         i_subpel_refine     # subpixel motion estimation quality */
        int         i_weighted_pred     # weighting for P-frames
        int         b_weighted_bipred   # implicit weighting for B-frames

    ctypedef struct vui:
        int         i_sar_height
        int         i_sar_width
        int         i_overscan          # 0=undef, 1=no overscan, 2=overscan
        # see h264 annex E for the values of the following
        int         i_vidformat
        int         b_fullrange
        int         i_colorprim
        int         i_transfer
        int         i_colmatrix
        int         i_chroma_loc        # both top & bottom

    ctypedef struct x264_param_t:
        unsigned int cpu
        int i_threads           #encode multiple frames in parallel
        int i_lookahead_threads #multiple threads for lookahead analysis
        int b_sliced_threads    #Whether to use slice-based threading
        int b_deterministic     #whether to allow non-deterministic optimizations when threaded
        int b_cpu_independent   #force canonical behavior rather than cpu-dependent optimal algorithms
        int i_sync_lookahead    #threaded lookahead buffer

        int i_width
        int i_height
        int i_csp               #CSP of encoded bitstream
        int i_bitdepth
        int i_level_idc
        int i_frame_total       #number of frames to encode if known, else 0

        vui vui

        int i_log_level
        void* pf_log

        #Bitstream parameters
        int i_frame_reference   #Maximum number of reference frames
        int i_dpb_size          #Force a DPB size larger than that implied by B-frames and reference frames
                                #Useful in combination with interactive error resilience.
        int i_keyint_max        #Force an IDR keyframe at this interval
        int i_keyint_min        #Scenecuts closer together than this are coded as I, not IDR.
        int i_scenecut_threshold#how aggressively to insert extra I frames
        int b_intra_refresh     #Whether or not to use periodic intra refresh instead of IDR frames.
        int i_slice_max_size    #Max size per slice in bytes; includes estimated NAL overhead.

        int i_bframe            #how many b-frame between 2 references pictures
        int i_bframe_adaptive
        int i_bframe_bias
        int i_bframe_pyramid    #Keep some B-frames as references: 0=off, 1=strict hierarchical, 2=normal
        int b_open_gop
        int b_bluray_compat
        #older x264 builds do not support this:
        #int b_opencl            #use OpenCL when available

        int b_cabac
        int b_deblocking_filter
        int b_interlaced
        int b_constrained_intra

        rc  rc                  #rate control
        analyse analyse

        int b_vfr_input         #VFR input. If 1, use timebase and timestamps for ratecontrol purposes. If 0, use fps only

    ctypedef struct x264_t:
        pass
    ctypedef struct x264_nal_t:
        int i_ref_idc
        int i_type
        int b_long_startcode
        int i_first_mb
        int i_last_mb
        int i_payload
        uint8_t *p_payload
    ctypedef struct x264_image_t:
        int i_csp           #Colorspace
        int i_plane         #Number of image planes
        int i_stride[4]     #Strides for each plane
        uint8_t *plane[4]   #Pointers to each plane
    ctypedef struct x264_image_properties_t:
        float *quant_offsets
        void (*quant_offsets_free)(void*)
        uint8_t *mb_info
        void (*mb_info_free)(void*)
        double f_ssim
        double f_psnr_avg
        double f_psnr[3]
        double f_crf_avg
    ctypedef struct x264_hrd_t:
        pass
    ctypedef struct x264_sei_t:
        pass
    ctypedef struct x264_picture_t:
        int i_type          #In: force picture type (if not auto)
        int i_qpplus1       #In: force quantizer for != X264_QP_AUTO
        int i_pic_struct    #In: pic_struct, for pulldown/doubling/etc...used only if b_pic_struct=1.
                            #use pic_struct_e for pic_struct inputs
                            #Out: pic_struct element associated with frame
        int b_keyframe      #Out: whether this frame is a keyframe.  Important when using modes that result in
                            #SEI recovery points being used instead of IDR frames.
        int64_t i_pts       #In: user pts, Out: pts of encoded picture (user)
                            #Out: frame dts. When the pts of the first frame is close to zero,
                            #initial frames may have a negative dts which must be dealt with by any muxer
        x264_param_t *param #In: custom encoding parameters to be set from this frame forwards (..)
        x264_image_t img    #In: raw image data
                            #Out: Out: reconstructed image data
        x264_image_properties_t prop    #In: optional information to modify encoder decisions for this frame
                            #Out: information about the encoded frame */
        x264_hrd_t hrd_timing   #Out: HRD timing information. Output only when i_nal_hrd is set.
        x264_sei_t extra_sei#In: arbitrary user SEI (e.g subtitles, AFDs)
        void *opaque        #private user data. copied from input to output frames.

    void x264_picture_init(x264_picture_t *pic) nogil

    int x264_param_default_preset(x264_param_t *param, const char *preset, const char *tune)
    int x264_param_apply_profile(x264_param_t *param, const char *profile)
    void x264_encoder_parameters(x264_t *context, x264_param_t *param)
    int x264_encoder_reconfig(x264_t *context, x264_param_t *param)

    x264_t *x264_encoder_open(x264_param_t *param)
    void x264_encoder_close(x264_t *context)

    int x264_encoder_encode(x264_t *context, x264_nal_t **pp_nal, int *pi_nal, x264_picture_t *pic_in, x264_picture_t *pic_out) nogil
    int x264_encoder_delayed_frames(x264_t *)
    int x264_encoder_maximum_delayed_frames(x264_t *h)
    int x264_encoder_invalidate_reference(x264_t *h, int64_t pts)


cdef void set_f_rf(x264_param_t *param, float q):
    param.rc.f_rf_constant = q


cdef const char * const *get_preset_names():
    return x264_preset_names;


cdef inline int roundup(int n, int m) noexcept nogil:
    return (n + m - 1) & ~(m - 1)


ADAPT_TYPES: dict[int, str] = {
    X264_B_ADAPT_NONE        : "NONE",
    X264_B_ADAPT_FAST        : "FAST",
    X264_B_ADAPT_TRELLIS     : "TRELLIS",
}

RC_TYPES: dict[int, str] = {
    X264_RC_CQP : "CQP",
    X264_RC_CRF : "CRF",
    X264_RC_ABR : "ABR",
}

SLICE_TYPES: dict[int, str] = {
    X264_TYPE_AUTO  : "auto",
    X264_TYPE_IDR   : "IDR",
    X264_TYPE_I     : "I",
    X264_TYPE_P     : "P",
    X264_TYPE_BREF  : "BREF",
    X264_TYPE_B     : "B",
    X264_TYPE_KEYFRAME  : "KEYFRAME",
}

ME_TYPES: dict[int, str] = {
    X264_ME_DIA     : "DIA",
    X264_ME_HEX     : "HEX",
    X264_ME_UMH     : "UMH",
    X264_ME_ESA     : "ESA",
    X264_ME_TESA    : "TESA",
}

NAL_TYPES: dict[int, str] = {
    NAL_UNKNOWN     : "unknown",
    NAL_SLICE       : "slice",
    NAL_SLICE_DPA   : "slice-dpa",
    NAL_SLICE_DPB   : "slice-dpb",
    NAL_SLICE_DPC   : "slice-dpc",
    NAL_SLICE_IDR   : "slice-idr",
    NAL_SEI         : "sei",
    NAL_SPS         : "sps",
    NAL_PPS         : "pps",
    NAL_AUD         : "aud",
    NAL_FILLER      : "filler",
}

NAL_PRIORITIES: dict[int, str] = {
    NAL_PRIORITY_DISPOSABLE : "disposable",
    NAL_PRIORITY_LOW        : "low",
    NAL_PRIORITY_HIGH       : "high",
    NAL_PRIORITY_HIGHEST    : "highest",
}


PROFILE_BASELINE = "baseline"
PROFILE_MAIN     = "main"
PROFILE_HIGH     = "high"
PROFILE_HIGH10   = "high10"
PROFILE_HIGH422  = "high422"
PROFILE_HIGH444  = "high444"
I420_PROFILES = [PROFILE_BASELINE, PROFILE_MAIN, PROFILE_HIGH, PROFILE_HIGH10, PROFILE_HIGH422, PROFILE_HIGH444]
I422_PROFILES = [PROFILE_HIGH422, PROFILE_HIGH444]
I444_PROFILES = [PROFILE_HIGH444]
RGB_PROFILES = [PROFILE_HIGH444]


def init_colorspace_formats() -> dict[str, tuple]:
    colorspace_formats: dict[str,tuple] = {
        "YUV420P"   : (X264_CSP_I420,    PROFILE_HIGH,          I420_PROFILES),
        "YUV422P"   : (X264_CSP_I422,    PROFILE_HIGH422,       I422_PROFILES),
        "YUV444P"   : (X264_CSP_I444,    PROFILE_HIGH444,       I444_PROFILES),
        "BGRX"      : (X264_CSP_BGRA,    PROFILE_HIGH444,       RGB_PROFILES),
    }
    if SUPPORT_24BPP:
        colorspace_formats |= {
            "BGR"       : (X264_CSP_BGR,     PROFILE_HIGH444,    RGB_PROFILES),
            "RGB"       : (X264_CSP_RGB,     PROFILE_HIGH444,    RGB_PROFILES),
        }
    if SUPPORT_30BPP:
        colorspace_formats["BGR48"] = (X264_CSP_BGR | X264_CSP_HIGH_DEPTH,    PROFILE_HIGH444,    RGB_PROFILES)
    return colorspace_formats


COLORSPACE_FORMATS: Final[dict[str, tuple]] = init_colorspace_formats()


def init_colorspaces() -> dict[str, str]:
    colorspaces: dict[str,str] = {
        "YUV420P"   : "YUV420P",
        "YUV422P"   : "YUV422P",
        "YUV444P"   : "YUV444P",
        "BGRX"      : "BGRX",
    }
    if SUPPORT_30BPP:
        colorspaces["BGR48"] = "GBRP10"
    if SUPPORT_24BPP:
        colorspaces |= {
            "BGR"       : "BGR",
            "RGB"       : "RGB",
        }
    return colorspaces


COLORSPACES: Final[dict[str, str]] = init_colorspaces()


cdef inline bytes b(value: str):
    return value.encode("latin1")


def get_version() -> tuple[int]:
    return (X264_BUILD, )


def get_type() -> str:
    return "x264"


generation = AtomicInteger()


def get_info() -> dict[str,Any]:
    # we're only reading from the globals, so we don't need locking:
    global COLORSPACES, MAX_WIDTH, MAX_HEIGHT
    return {
        "version"   : get_version(),
        "max-size"  : (MAX_WIDTH, MAX_HEIGHT),
        "generation": generation.get(),
        "formats"   : tuple(COLORSPACES.keys()),
    }


def get_encodings() -> Sequence[str]:
    return ("h264", )


#actual limits (which we cannot reach because we hit OOM):
#MAX_WIDTH, MAX_HEIGHT = (16384, 16384)
MAX_WIDTH, MAX_HEIGHT = (8192, 4096)


def get_specs() -> Sequence[VideoSpec]:
    specs: Sequence[VideoSpec] = []

    for in_cs, out_cs in COLORSPACES.items():
        # can handle high quality and any speed
        # setup cost is moderate (about 10ms)
        has_lossless_mode = in_cs in ("YUV444P", "BGR", "BGRX", "RGB")
        height_mask = width_mask = 0xFFFF
        if in_cs not in ("YUV444P", "BGRX"):
            width_mask = 0xFFFE
            if in_cs == "YUV420P":
                height_mask = 0xFFFE
        specs.append(VideoSpec(
                encoding="h264", input_colorspace=in_cs, output_colorspaces=(out_cs, ),
                has_lossless_mode=has_lossless_mode,
                codec_class=Encoder, codec_type=get_type(),
                quality=60+40*int(has_lossless_mode), speed=60,
                size_efficiency=60,
                setup_cost=20, width_mask=width_mask, height_mask=height_mask,
                max_w=MAX_WIDTH, max_h=MAX_HEIGHT,
            )
        )
    return specs


# maps a log level to one of our logger functions:
LOGGERS: dict[int,Callable] = {
   X264_LOG_ERROR   : log.error,
   X264_LOG_WARNING : log.warn,
   X264_LOG_INFO    : log.info,
   X264_LOG_DEBUG   : log.debug,
}

# maps a log level string to the actual constant:
X264_LOG_MAP: dict[str, int] = {
    "ERROR"    : X264_LOG_ERROR,
    "WARNING"  : X264_LOG_WARNING,
    "WARN"     : X264_LOG_WARNING,
    "INFO"     : X264_LOG_INFO,
    # getting segfaults with "DEBUG" level logging...
    # so this is currently disabled
    # "DEBUG"    : X264_LOG_DEBUG,
}
LOG_LEVEL: int = X264_LOG_MAP.get(LOGGING.upper(), X264_LOG_WARNING)


cdef str s(const char *v):
    pytmp = v[:]
    try:
        return pytmp.decode()
    except:
        return str(v[:])


# the static logging function we want x264 to use:
cdef void X264_log(void *p_unused, int level, const char *psz_fmt, va_list arg) noexcept with gil:
    cdef char buf[256]
    cdef int r = vsnprintf(buf, 256, psz_fmt, arg)
    if r < 0:
        log.error("X264_log: vsnprintf returned %s on format string '%s'", r, psz_fmt)
        return
    pystr = s(buf[:r]).rstrip("\n\r")
    logger = LOGGERS.get(level, log.info)
    logger("X264: %r", pystr)


cdef void mb_info_free(void *ptr) noexcept nogil:
    # this shim is needed because cython doesn't want to give us a function pointer to `memfree`
    memfree(ptr)


cdef class Encoder:
    cdef unsigned long frames
    cdef x264_t *context
    cdef unsigned int width
    cdef unsigned int height
    cdef unsigned int fast_decode
    #cdef int opencl
    cdef object src_format
    cdef object csc_format
    cdef object content_types
    cdef object profile
    cdef double level
    cdef object tune
    cdef double time
    cdef int colorspace
    cdef int preset
    cdef int quality
    cdef int speed
    cdef int b_frames
    cdef int max_delayed
    cdef int delayed_frames
    cdef int flushed
    cdef int export_nals
    cdef int datagram
    cdef object pending_recovery
    cdef object recovery_counts
    cdef int full_range
    cdef unsigned long bandwidth_limit
    cdef unsigned long long bytes_in
    cdef unsigned long long bytes_out
    cdef object last_frame_times
    cdef object file
    cdef object frame_types
    cdef object blank_buffer
    cdef uint64_t first_frame_timestamp
    cdef uint8_t ready
    cdef uint8_t need_reconfig
    cdef int scrolling
    cdef int base_me_method
    cdef int base_me_range

    cdef object __weakref__

    def init_context(self, encoding: str, unsigned int width, unsigned int height, src_format: str,
                     options: typedict) -> None:
        log("enc_x264.init_context%s", (encoding, width, height, src_format, options))
        global COLORSPACE_FORMATS, generation
        check_supported("x264", "encoding", encoding, ("h264", ))
        check_supported("x264", "source format", src_format, COLORSPACE_FORMATS)
        cs_info = COLORSPACE_FORMATS[src_format]
        check_encoder_scaling("x264", width, height, options)
        if width%2 != 0 and src_format not in ("BGRX", "YUV444P"):
            raise ValueError(f"invalid odd width {width} for {src_format}")
        if height%2 != 0 and src_format=="YUV420P":
            raise ValueError(f"invalid odd height {height} for {src_format}")
        self.width = width
        self.height = height
        self.quality = options.intget("quality", 50)
        self.speed = options.intget("speed", 50)
        # the initial range (written into the SPS VUI); it may be updated per-image:
        self.full_range = options.boolget("full-range", True)
        #self.opencl = USE_OPENCL and width>=32 and height>=32
        self.content_types = options.strtupleget("content-types", ())      #ie: ("video", )
        # the maximum slice size, when the slices may be sent as datagrams and lost:
        self.datagram = max(0, options.intget("datagram", 0))
        self.pending_recovery = deque()
        self.recovery_counts = {}
        # b-frames cannot be used with `x264_encoder_invalidate_reference`:
        self.b_frames = 0 if (MB_INFO or self.datagram) else options.intget("b-frames", 0)
        self.fast_decode = options.boolget("h264.fast-decode", False)
        self.max_delayed = max(0, options.intget("max-delayed", MAX_DELAYED_FRAMES))
        self.preset = get_x264_preset(self.speed)
        self.src_format = src_format
        self.csc_format = COLORSPACES[src_format]
        self.colorspace = cs_info[0]
        self.frames = 0
        self.frame_types = {}
        self.last_frame_times = deque(maxlen=200)
        self.time = 0
        self.need_reconfig = 0
        self.flushed = 0
        self.scrolling = 0
        self.first_frame_timestamp = 0
        self.bandwidth_limit = options.intget("bandwidth-limit", 0)
        default_profile = PROFILE_MAIN if src_format == "YUV420P" else cs_info[1]
        self.profile = get_profile(options, csc_mode=self.src_format, default_profile=default_profile)
        if self.profile == "constrained-baseline":
            # libx264 calls this profile "baseline"; its bitstream is the
            # constrained-baseline variant requested by Xpra.
            self.profile = PROFILE_BASELINE
        self.level = get_level(options, encoding=encoding, csc_mode=self.src_format)
        # the slice boundaries are needed to split the frame into datagrams:
        self.export_nals = options.intget("h264.export-nals", 0) or int(self.datagram > 0)
        profile_options = cs_info[2]
        if self.profile and self.profile not in profile_options:
            log.warn("Warning: '%s' is not a valid profile for %s", self.profile, src_format)
            log.warn(" must be one of: %s", csv(profile_options))
            self.profile = PROFILE_MAIN if src_format == "YUV420P" else cs_info[1]
        if not self.profile:
            self.profile = cs_info[1]
            log("using default profile=%s", self.profile)
        else:
            log("using profile=%s", self.profile)
        self.init_encoder(options)
        gen = generation.increase()
        self.file = None
        if SAVE_TO_FILE:
            filename = SAVE_TO_FILE+"x264-"+str(gen)+".%s" % encoding
            self.file = open(filename, "wb")
            log.info(f"saving {encoding} stream to {filename!r}")
        if BLANK_VIDEO:
            self.blank_buffer = b"\0" * (self.width * self.height * 4)
        self.ready = 1

    def is_ready(self) -> bool:
        return bool(self.ready)

    def get_tune(self) -> bytes:
        log("x264: get_tune() TUNE=%s, fast_decode=%s, content_types=%s", TUNE, self.fast_decode, self.content_types)
        if TUNE:
            return TUNE.encode()
        content_types = self.content_types
        # x264 only honours a single "psy" tune (film, animation, grain, stillimage, psnr, ssim),
        # any extra one is ignored with a warning - so pick just one.
        # `fastdecode` and `zerolatency` are not psy tunes and can be combined with it.
        tunes = []
        if "video" in content_types:
            # real video content: keep x264's defaults for natural content,
            # and don't add `zerolatency` so we can still use b-frames and lookahead:
            tunes.append(b"film")
        else:
            if "lossless" in content_types:
                # this window was flagged as needing fidelity,
                # `psy` optimizations deliberately trade fidelity for a sharper look,
                # which would only make the delta with the lossless refresh more visible.
                # `ssim` turns `psy` off but keeps adaptive quantization:
                tunes.append(b"ssim")
            elif set(content_types) & {"desktop", "browser", "text", "picture"}:
                # screen content: sharp edges matter more than smooth gradients,
                # `stillimage` uses the strongest negative deblocking offsets (-3)
                # so the loop filter doesn't smear text and window borders.
                # (`grain` also lowers deblocking, but its dct-decimate and deadzone
                # changes are meant to preserve film noise and just waste bandwidth here)
                tunes.append(b"stillimage")
            # everything that isn't video is interactive, so latency wins over compression:
            tunes.append(b"zerolatency")
        if self.fast_decode:
            # must come last: it turns the deblocking filter off completely,
            # overriding the offsets set by the psy tune above
            tunes.append(b"fastdecode")
        return b",".join(tunes)

    cdef void init_encoder(self, options: typedict):
        cdef x264_param_t param
        cdef const char *preset = get_preset_names()[self.preset]
        self.tune = self.get_tune()
        x264_param_default_preset(&param, preset, self.tune)
        profile = b(self.profile)
        x264_param_apply_profile(&param, profile)
        self.base_me_method = param.analyse.i_me_method
        self.base_me_range = param.analyse.i_me_range
        self.tune_param(&param, options)

        self.context = x264_encoder_open(&param)
        if self.context == NULL:
            raise CodecStateException(f"x264 context initialization failed for {self.width}x{self.height} {self.src_format}")
        cdef int maxd = x264_encoder_maximum_delayed_frames(self.context)
        log("x264 context=%#x, %7s %4ix%-4i quality=%i, speed=%i, content_types=%s", <uintptr_t> self.context, self.src_format, self.width, self.height, self.quality, self.speed, self.content_types)
        log("x264 maximum_delayed_frames=%i", maxd)
        log("x264 params: %s", self.get_param_info(&param))

    cdef void check_context(self):
        if self.context == NULL:
            raise CodecStateException("x264 encoder is closed")

    cdef void reinit_encoder(self):
        # close and reopen the context so the SPS VUI is regenerated with the current
        # colour range (self.full_range); the next encoded frame will be a fresh keyframe:
        cdef x264_t *context = self.context
        if context != NULL:
            self.context = NULL
            x264_encoder_close(context)
        self.need_reconfig = 0
        self.flushed = 0
        self.init_encoder(typedict())

    cdef void tune_param(self, x264_param_t *param, options: typedict) noexcept:
        cdef int b_frames = min(self.b_frames, self.max_delayed)
        param.i_lookahead_threads = 0
        if self.datagram:
            # each slice must fit in a datagram, so losing one only damages the rows it covers:
            param.i_slice_max_size = self.datagram
            param.i_dpb_size = max(param.i_frame_reference, DATAGRAM_DPB_SIZE)
        # (sliced threads would impose their own slice boundaries)
        if MIN_SLICED_THREADS_SPEED>0 and self.speed>=MIN_SLICED_THREADS_SPEED and not self.fast_decode and not self.datagram:
            param.b_sliced_threads = 1
            param.i_threads = THREADS
        elif param.b_sliced_threads:
            # `zerolatency` uses sliced threads, which do not delay frames,
            # so let x264 choose how many to use:
            param.i_threads = 0
        else:
            # each extra frame thread delays the output by one frame, and so does each b-frame.
            # (never use 0 here: x264 would then use 1.5 threads per cpu core)
            param.i_threads = max(1, min(self.max_delayed + 1 - b_frames, THREADS))
        #we never lose frames or use seeking, so no need for regular I-frames:
        param.i_keyint_max = X264_KEYINT_MAX_INFINITE
        #we don't want IDR frames either:
        param.i_keyint_min = X264_KEYINT_MAX_INFINITE
        # we can't enable 'intra-refresh' here because this triggers a warning:
        # 'intra-refresh is not compatible with open-gop'
        # if param.i_frame_reference<2:
        #    param.b_intra_refresh = 1   #intra refresh uses more bandwidth, but avoids IDR spikes
        # -1 lets libx264 derive the level from the resolution and bitrate,
        # a client only overrides it when its decoder cannot go that high:
        param.i_level_idc = get_level_value(self.level, "h264") if self.level else -1
        param.b_open_gop = 1        #allow open gop
        #param.b_opencl = self.opencl
        param.i_bframe = b_frames
        if self.bandwidth_limit>0 and self.bandwidth_limit<=5*1000*1000:
            #CBR mode:
            param.rc.i_rc_method = X264_RC_ABR
            param.rc.i_bitrate = self.bandwidth_limit//1024
            param.rc.i_vbv_max_bitrate = 2*self.bandwidth_limit//1024
            param.rc.i_vbv_buffer_size = self.bandwidth_limit//1024
            param.rc.f_vbv_buffer_init = 1
        else:
            param.rc.i_rc_method = X264_RC_CRF
        param.rc.i_lookahead = min(param.rc.i_lookahead, max(0, b_frames-1))
        param.b_vfr_input = 0
        if not b_frames:
            param.i_sync_lookahead = 0
            param.rc.b_mb_tree = 0
        else:
            param.i_sync_lookahead = max(0, min(self.max_delayed-param.i_threads-param.rc.i_lookahead, param.i_sync_lookahead))
            #don't use TRELLIS, which uses too many delayed frames:
            if param.i_bframe_adaptive==X264_B_ADAPT_TRELLIS:
                param.i_bframe_adaptive = X264_B_ADAPT_FAST
        param.analyse.i_me_method = self.base_me_method
        param.analyse.i_me_range = self.base_me_range
        if self.content_types and "video" not in self.content_types:
            #specifically told this is not video:
            if set(self.content_types) & {"desktop", "browser"}:
                #but this content scrolls, which produces large motion vectors
                #that the diamond search converges on too slowly:
                param.analyse.i_me_method = X264_ME_HEX
            else:
                #use a simple motion search:
                param.analyse.i_me_method = X264_ME_DIA
        if self.scrolling and SCROLL_ME_RANGE > 0:
            # Only spend the extra search effort while scroll input is recent.
            param.analyse.i_me_method = X264_ME_UMH
            param.analyse.i_me_range = SCROLL_ME_RANGE
        set_f_rf(param, get_x264_quality(self.quality, self.profile))
        #client can tune these options:
        param.b_open_gop = options.boolget("h264.open-gop", param.b_open_gop)
        param.b_deblocking_filter = not self.fast_decode and options.boolget("h264.deblocking-filter", param.b_deblocking_filter)
        param.b_cabac = not self.fast_decode and options.boolget("h264.cabac", param.b_cabac)
        param.b_bluray_compat = options.boolget("h264.bluray-compat", param.b_bluray_compat)
        if self.fast_decode:
            param.analyse.b_weighted_bipred = 0
            param.analyse.i_weighted_pred = X264_WEIGHTP_NONE
        #input format:
        param.i_width = self.width
        param.i_height = self.height
        param.i_csp = self.colorspace
        if (self.colorspace & X264_CSP_HIGH_DEPTH)>0:
            param.i_bitdepth = 10
        else:
            param.i_bitdepth = 8
        param.vui.i_sar_height = 0
        param.vui.i_sar_width = 0
        param.vui.i_overscan = 1        # no overscan
        param.vui.i_vidformat = 0
        param.vui.b_fullrange = self.full_range
        param.vui.i_colorprim = 1
        param.vui.i_transfer = 1
        param.vui.i_colmatrix = 0
        param.vui.i_chroma_loc = 0

        if MB_INFO:
            param.analyse.b_fast_pskip = 1
            param.analyse.b_mb_info = 1

        #logging hook:
        param.pf_log = <void *> X264_log
        param.i_log_level = LOG_LEVEL

    def clean(self) -> None:
        log("x264 close context %#x", <uintptr_t> self.context)
        cdef x264_t *context = self.context
        if context!=NULL:
            self.context = NULL
            x264_encoder_close(context)
        self.frames = 0
        self.width = 0
        self.height = 0
        self.fast_decode = 0
        self.src_format = ""
        self.content_types = ()
        self.profile = None
        self.level = 0
        self.time = 0
        self.colorspace = 0
        self.preset = 0
        self.quality = 0
        self.speed = 0
        self.bytes_in = 0
        self.bytes_out = 0
        self.last_frame_times = []
        self.first_frame_timestamp = 0
        f = self.file
        if f:
            self.file = None
            f.close()

    def get_info(self) -> dict[str, Any]:
        cdef double pps
        if self.profile is None:
            return {}
        info = get_info()
        info |= {
            "profile"       : self.profile,
            "level"         : get_level_tuple(self.level),
            "preset"        : s(get_preset_names()[self.preset]),
            "fast-decode"   : bool(self.fast_decode),
            "max-delayed"   : self.max_delayed,
            "b-frames"      : self.b_frames,
            "tune"          : s(self.tune or ""),
            "frames"        : int(self.frames),
            "width"         : self.width,
            "height"        : self.height,
            #"opencl"        : bool(self.opencl),
            "speed"         : self.speed,
            "quality"       : self.quality,
            "lossless"      : self.quality==100,
            "src_format"    : self.src_format,
            "csc_format"    : self.csc_format,
            "content-types"  : self.content_types,
            "frame-types"   : self.frame_types,
            "delayed"       : self.delayed_frames,
            "bandwidth-limit" : int(self.bandwidth_limit),
        }
        if self.datagram:
            info["datagram"] = self.datagram
            info["recovery"] = dict(self.recovery_counts)
        cdef x264_param_t param
        x264_encoder_parameters(self.context, &param)
        info["params"] = self.get_param_info(&param)
        if self.bytes_in>0 and self.bytes_out>0:
            info |= {
                "bytes_in"  : int(self.bytes_in),
                "bytes_out" : int(self.bytes_out),
                "ratio_pct" : int(100.0 * self.bytes_out / self.bytes_in),
            }
        if self.frames>0 and self.time>0:
            pps = self.width * self.height * self.frames / self.time
            info |= {
                "total_time_ms"     : int(self.time * 1000),
                "pixels_per_second" : int(pps),
            }
        #calculate fps:
        cdef unsigned int f = 0
        cdef double now = monotonic()
        cdef double last_time = now
        cdef double cut_off = now-10.0
        cdef double ms_per_frame = 0
        for start,end in tuple(self.last_frame_times):
            if end>cut_off:
                f += 1
                last_time = min(last_time, end)
                ms_per_frame += (end-start)
        if f>0 and last_time<now:
            info |= {
                "fps"           : int(0.5+f/(now-last_time)),
                "ms_per_frame"  : int(1000.0*ms_per_frame/f),
            }
        return info

    cdef dict get_param_info(self, x264_param_t *param):
        return {
            "me"                : self.get_analyse_info(param),
            "rc"                : self.get_rc_info(param),
            "vui"               : self.get_vui_info(param),
            "vfr-input"         : bool(param.b_vfr_input),
            "bframe-adaptive"   :  ADAPT_TYPES.get(param.i_bframe_adaptive, param.i_bframe_adaptive),
            "open-gop"          : bool(param.b_open_gop),
            "bluray-compat"     : bool(param.b_bluray_compat),
            "cabac"             : bool(param.b_cabac),
            "deblocking-filter" : bool(param.b_deblocking_filter),
            "intra-refresh"     : bool(param.b_intra_refresh),
            "interlaced"        : bool(param.b_interlaced),
            "constrained_intra" : bool(param.b_constrained_intra),
            "threads"           : {0 : "auto"}.get(param.i_threads, param.i_threads),
            "sliced-threads"    : bool(param.b_sliced_threads),
            "slice-max-size"    : param.i_slice_max_size,
            "dpb-size"          : param.i_dpb_size,
        }

    cdef dict get_vui_info(self, x264_param_t *param):
        return {
            # "overscan": bool(param.vui.i_overscan),
            "fullrange" : bool(param.vui.b_fullrange),
        }

    cdef dict get_analyse_info(self, x264_param_t *param):
        return {
            "type"              : ME_TYPES.get(param.analyse.i_me_method, param.analyse.i_me_method),
            "me-range"          : param.analyse.i_me_range,
            "mv-range"          : param.analyse.i_mv_range,
            "mv-range-thread"   : param.analyse.i_mv_range_thread,
            "subpel_refine"     : param.analyse.i_subpel_refine,
            "weighted-pred"     : param.analyse.i_weighted_pred,
            "intra"             : param.analyse.intra,
            "inter"             : param.analyse.inter,
            "fast_pskip"        : bool(param.analyse.b_fast_pskip),
            "mb_info"           : bool(param.analyse.b_mb_info),
        }

    cdef dict get_rc_info(self, x264_param_t *param):
        return {
            "rc-method"         : RC_TYPES.get(param.rc.i_rc_method, param.rc.i_rc_method),
            "qp_constant"       : param.rc.i_qp_constant,
            "qp_min"            : param.rc.i_qp_min,
            "qp_max"            : param.rc.i_qp_max,
            "qp_step"           : param.rc.i_qp_step,
            "bitrate"           : param.rc.i_bitrate,
            "vbv_buffer_size"   : param.rc.i_vbv_buffer_size,
            #"vbv_buffer_init"   : param.rc.f_vbv_buffer_init, #can't have floats with bencoder
            "vbv_max_bitrate"   : param.rc.i_vbv_max_bitrate,

            "mb-tree"           : bool(param.rc.b_mb_tree),
            "lookahead"         : param.rc.i_lookahead,
        }

    def __repr__(self):
        if not self.src_format:
            return "x264_encoder(uninitialized)"
        return "x264_encoder(%s - %sx%s)" % (self.src_format, self.width, self.height)

    def is_closed(self) -> bool:
        return self.context==NULL

    def get_encoding(self) -> str:
        return "h264"

    def __dealloc__(self):
        self.clean()

    def get_width(self) -> int:
        return self.width

    def get_height(self) -> int:
        return self.height

    def get_type(self) -> str:
        return "x264"

    def get_src_format(self) -> str:
        return self.src_format

    def compress_image(self, image: ImageWrapper, options=None) -> tuple[bytes, dict]:
        self.check_context()
        cdef x264_picture_t pic_in
        cdef int i

        if image.get_width()<self.width or image.get_height()<self.height:
            raise ValueError("invalid image size: %ix%i (minimum is %ix%i)" % (
                image.get_width(), image.get_height(), self.width, self.height))
        pf = image.get_pixel_format().replace("A", "X")
        if pf != self.src_format:
            raise ValueError(f"expected {self.src_format} but got {image.get_pixel_format()}")

        if self.first_frame_timestamp==0:
            self.first_frame_timestamp = image.get_timestamp()

        # the range is written into the SPS VUI at encoder-open and x264 cannot reconfigure it,
        # so if the image range changes we reopen the encoder to emit a fresh SPS (a new IDR
        # frame) carrying the updated range (the client is also told via the "full-range" option):
        cdef int full_range = image.get_full_range()
        cdef int range_changed = full_range != self.full_range
        if range_changed:
            self.full_range = full_range
        if self.flushed:
            # x264 does not accept any more frames once it has been flushed,
            # so this starts a new stream:
            self.frames = 0
        if range_changed or self.flushed:
            self.reinit_encoder()

        options = typedict(options or {})
        content_types = options.strtupleget("content-types", ()) or self.content_types
        b_frames = 0 if self.datagram else options.intget("b-frames", 0)
        if content_types!=self.content_types or self.b_frames!=b_frames:
            #some options have changed:
            log("compress_image: reconfig b-frames=%s, content_types=%s (from %s, %s)", b_frames, content_types, self.b_frames, self.content_types)
            self.content_types = content_types
            self.b_frames = b_frames
            self.need_reconfig = 1

        cdef int speed = options.intget("speed", 50)
        if speed>=0:
            self.set_encoding_speed(speed)
        else:
            speed = self.speed
        cdef int quality = options.intget("quality", -1)
        if quality>=0:
            self.set_encoding_quality(quality)
        else:
            quality = self.quality

        cdef int scroll_age = options.intget("scroll-age-ms", -1)
        cdef int scrolling = 0 <= scroll_age < 1000
        if scrolling != self.scrolling:
            self.scrolling = scrolling
            self.need_reconfig = 1

        if BLANK_VIDEO:
            if image.get_planes()==3:
                pixels = (self.blank_buffer, self.blank_buffer, self.blank_buffer)
            else:
                pixels = self.blank_buffer
        else:
            pixels = (image.get_plane(0) if image.get_planes() == ImageWrapper.PACKED
                      else tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes())))
        if not pixels:
            raise ValueError(f"failed to get pixels from {image}")
        istrides = image.get_rowstride()

        x264_picture_init(&pic_in)
        cdef Py_buffer py_buf[3]
        for i in range(3):
            pic_in.img.plane[i] = NULL
            pic_in.img.i_stride[i] = 0
            memset(&py_buf[i], 0, sizeof(Py_buffer))

        cdef int mb_w = roundup(self.width, 16) // 16
        cdef int mb_h = roundup(self.height, 16) // 16
        cdef int mb_count = mb_w * mb_h
        cdef uint8_t *mb_info = NULL
        if MB_INFO:
            mb_info = <uint8_t*> memalign(mb_count)
            memset(mb_info, 0, mb_count)
            pic_in.prop.mb_info_free = &mb_info_free
            # for i in range(mb_count):
            #     mb_info[i] = i % 2
        pic_in.prop.mb_info = mb_info

        cdef int mb_x, mb_y, mb_x1, mb_y1, mb_x2, mb_y2
        cdef int rx, ry, rw, rh
        cdef int j
        cdef float *quant_offsets = NULL
        if SUPPORT_ROI:
            damage = options.get("damage")
            if damage:
                quant_offsets = <float*> memalign(mb_count * sizeof(float))
                if quant_offsets == NULL:
                    raise MemoryError("failed to allocate quant_offsets")
                for j in range(mb_count):
                    quant_offsets[j] = ROI_BACKGROUND_DELTA
                for rect in damage:
                    rx, ry, rw, rh = rect
                    mb_x1 = rx >> 4
                    mb_y1 = ry >> 4
                    mb_x2 = min(mb_w, (rx + rw + 15) >> 4)
                    mb_y2 = min(mb_h, (ry + rh + 15) >> 4)
                    for mb_y in range(mb_y1, mb_y2):
                        for mb_x in range(mb_x1, mb_x2):
                            quant_offsets[mb_y * mb_w + mb_x] = ROI_CHANGED_DELTA
                pic_in.prop.quant_offsets = quant_offsets
                pic_in.prop.quant_offsets_free = &mb_info_free

        try:
            if self.src_format.find("RGB")>=0 or self.src_format.find("BGR")>=0:
                if len(pixels)==0 or istrides<=0:
                    raise ValueError("invalid image: %i bytes with rowstride %i" % (len(pixels), istrides))
                PyObject_GetBuffer(pixels, &py_buf[0], PyBUF_ANY_CONTIGUOUS)
                # x264 reads `i_stride * height` bytes from the plane, so make sure
                # the buffer really is that big - the image metadata cannot be trusted
                # to match the buffer it came with:
                if py_buf[0].len < <Py_ssize_t> istrides * self.height:
                    raise ValueError("pixel buffer is too small: %i bytes, %i needed for %ix%i at rowstride %i" % (
                        py_buf[0].len, istrides * self.height, self.width, self.height, istrides))
                pic_in.img.plane[0] = <uint8_t*> py_buf.buf
                pic_in.img.i_stride[0] = istrides
                self.bytes_in += py_buf.len
                pic_in.img.i_plane = 1
            else:
                if len(pixels)!=3 or len(istrides)!=3:
                    raise ValueError("expected 3 planes and 3 strides, got %i and %i" % (len(pixels), len(istrides)))
                divs = get_subsampling_divs(self.src_format)
                for i in range(3):
                    xdiv, ydiv = divs[i]
                    PyObject_GetBuffer(pixels[i], &py_buf[i], PyBUF_ANY_CONTIGUOUS)
                    if istrides[i] < self.width // xdiv:
                        raise ValueError("invalid stride %i for width %i of plane %s" % (
                            istrides[i], self.width // xdiv, "YUV"[i]))
                    if py_buf[i].len < <Py_ssize_t> istrides[i] * (self.height // ydiv):
                        raise ValueError("buffer for plane %s is too small: %i bytes, %i needed" % (
                            "YUV"[i], py_buf[i].len, istrides[i] * (self.height // ydiv)))
                    pic_in.img.plane[i] = <uint8_t*> py_buf[i].buf
                    pic_in.img.i_stride[i] = istrides[i]
                    self.bytes_in += py_buf[i].len
                pic_in.img.i_plane = 3
            pic_in.img.i_csp = self.colorspace
            pic_in.i_pts = image.get_timestamp()-self.first_frame_timestamp
            self.apply_recovery(&pic_in)
            return self.do_compress_image(&pic_in, quality, speed, range_changed)
        finally:
            for i in range(3):
                if py_buf[i].buf:
                    PyBuffer_Release(&py_buf[i])

    def request_recovery(self, int64_t pts) -> None:
        """
        The client could not decode the frame with this `pts` (ie: some of its slices were lost),
        so the frames that follow must not reference it.
        This can be called from any thread: the encoder must not be modified whilst it is encoding,
        so the recovery is only applied before encoding the next frame.
        """
        self.pending_recovery.append(pts)

    cdef void apply_recovery(self, x264_picture_t *pic_in):
        cdef int64_t pts = -1
        while self.pending_recovery:
            v = self.pending_recovery.popleft()
            if pts < 0 or v < pts:
                pts = v
        if pts < 0:
            return
        # forget the damaged frame and all the frames that reference it,
        # x264 will produce a keyframe by itself if there are no frames left to reference.
        # (this is not compatible with b-frames)
        cdef int r = -1
        if not self.b_frames:
            r = x264_encoder_invalidate_reference(self.context, pts)
        method = "invalidated"
        if r < 0:
            pic_in.i_type = X264_TYPE_IDR
            method = "keyframe"
        log("x264 recovery from frame with pts=%i: %s", pts, method)
        self.recovery_counts[method] = self.recovery_counts.get(method, 0) + 1

    cdef object do_compress_image(self, x264_picture_t *pic_in, int quality=-1, int speed=-1, int range_changed=0):
        cdef x264_nal_t *nals = NULL
        cdef int i_nals = 0
        cdef x264_picture_t pic_out
        cdef x264_param_t param
        self.check_context()
        # Apply the hint to this frame, including the first frame after scrolling starts.
        if self.need_reconfig:
            self.reconfig_tune()
        cdef double start = monotonic()

        cdef int frame_size
        with nogil:
            x264_picture_init(&pic_out)
            frame_size = x264_encoder_encode(self.context, &nals, &i_nals, pic_in, &pic_out)
        if frame_size < 0:
            log.error("x264 encoding error: frame_size is invalid!")
            return None
        self.delayed_frames = x264_encoder_delayed_frames(self.context)
        if i_nals==0:
            if self.delayed_frames>0:
                log("x264 encode %i delayed frames after %i", self.delayed_frames, self.frames)
                return b"", {
                    "delayed" : self.delayed_frames,
                    "frame"   : self.frames,
                    }
            raise RuntimeError("x264_encoder_encode produced no data (frame=%i, frame-size=%i, b-frames=%s, delayed-frames=%i)" % (self.frames, frame_size, self.b_frames, self.delayed_frames))
        slice_type = SLICE_TYPES.get(pic_out.i_type, pic_out.i_type)
        self.frame_types[slice_type] = self.frame_types.get(slice_type, 0)+1
        log("x264 encode %7s frame %5i as %4s slice with %i nals, tune=%s, total %7i bytes, keyframe=%-5s, delayed=%i",
            self.src_format, self.frames, slice_type, i_nals, s(self.tune), frame_size, bool(pic_out.b_keyframe), self.delayed_frames)
        nal_indexes = []
        cdef int index = 0
        for i in range(i_nals):
            index += nals[i].i_payload
            nal_indexes.append(index)
            if LOG_NALS:
                log.info(" nal %s priority:%10s, type:%10s, payload=%#x, payload size=%i",
                         i, NAL_PRIORITIES.get(nals[i].i_ref_idc, nals[i].i_ref_idc), NAL_TYPES.get(nals[i].i_type, nals[i].i_type), <uintptr_t> nals[i].p_payload, nals[i].i_payload)
        if index!=frame_size:
            log.warn("Warning: h264 nals do not match frame size")
            log.warn(" expected %i bytes, but got %i nals and %i bytes", frame_size, i_nals, index)
        # x264 guarantees that the payloads of all the NALs are sequential in memory:
        cdata = (<char *> nals[0].p_payload)[:frame_size]
        self.bytes_out += frame_size
        #info for client:
        client_options = {
            "frame"     : int(self.frames),
            "pts"       : int(pic_out.i_pts),
            # "quality"   : max(0, min(100, quality)),
            # "speed"     : max(0, min(100, speed)),
            "csc"       : self.csc_format,
        }
        # the colour range is signalled on every keyframe (so a decoder resuming from any
        # keyframe knows it) and on every transition; steady-state full-range is omitted:
        if range_changed or (pic_out.b_keyframe and not self.full_range):
            client_options["full-range"] = bool(self.full_range)
        if slice_type!="P":
            client_options["type"] = slice_type
        if self.delayed_frames>0:
            client_options["delayed"] = self.delayed_frames
        if self.export_nals:
            client_options["nals"] = nal_indexes
        if self.frames == 0:
            client_options["profile"] = self.profile
            if self.delayed_frames > 0:
                # tell the client if the frames may be out of order, or just late.
                # (use the real value, as `x264_encoder_reconfig` cannot change it)
                x264_encoder_parameters(self.context, &param)
                client_options["b-frames"] = param.i_bframe > 0
        #accounting:
        cdef double end = monotonic()
        self.frames += 1
        self.time += end-start
        self.last_frame_times.append((start, end))
        assert self.context!=NULL
        if self.file and frame_size>0:
            self.file.write(cdata)
            self.file.flush()
        return cdata, client_options

    def flush(self, unsigned long frame_no) -> None:
        if self.context==NULL:
            return None, {}
        self.delayed_frames = x264_encoder_delayed_frames(self.context)
        log("x264 flush(%i) %i delayed frames", frame_no, self.delayed_frames)
        if self.delayed_frames<=0:
            return None, {}
        cdef x264_picture_t pic_out
        x264_picture_init(&pic_out)
        self.flushed = 1
        return self.do_compress_image(NULL)

    def set_encoding_speed(self, int pct) -> None:
        if not 0 <= pct <= 100:
            raise ValueError(f"invalid percentage: {pct}")
        self.check_context()
        cdef x264_param_t param
        cdef int new_preset = get_x264_preset(pct)
        if new_preset == self.preset:
            return
        self.preset = new_preset
        self.speed = pct
        #retrieve current parameters:
        x264_encoder_parameters(self.context, &param)
        #apply new preset:
        self.tune = self.get_tune()
        x264_param_default_preset(&param, get_preset_names()[new_preset], self.tune)
        self.base_me_method = param.analyse.i_me_method
        self.base_me_range = param.analyse.i_me_range
        self.need_reconfig = 1

    def set_encoding_quality(self, int pct) -> None:
        if not 0 <= pct <= 100:
            raise ValueError(f"invalid percentage: {pct}")
        if self.quality==pct:
            return
        if abs(self.quality - pct)<=4 and pct!=100 and self.quality!=100:
            #not enough of a change to bother (but always change to/from 100)
            return
        #adjust quality:
        self.quality = pct
        self.need_reconfig = 1

    def reconfig_tune(self) -> None:
        self.need_reconfig = 0
        self.check_context()
        cdef x264_param_t param
        x264_encoder_parameters(self.context, &param)
        self.tune_param(&param, typedict())
        if x264_encoder_reconfig(self.context, &param) != 0:
            raise RuntimeError("x264_encoder_reconfig failed")


def selftest(full=False) -> None:
    log("enc_x264 selftest: %s", get_info())
    global SAVE_TO_FILE
    from xpra.codecs.checks import testencoder, get_encoder_max_sizes
    from xpra.codecs.x264 import encoder
    temp = SAVE_TO_FILE
    try:
        SAVE_TO_FILE = ""
        assert testencoder(encoder, full, typedict())
        #this is expensive, so don't run it unless "full" is set:
        if full:
            global MAX_WIDTH, MAX_HEIGHT
            maxw, maxh = get_encoder_max_sizes(encoder)
            assert maxw>=MAX_WIDTH and maxh>=MAX_HEIGHT, "%s is limited to %ix%i and not %ix%i" % (encoder, maxw, maxh, MAX_WIDTH, MAX_HEIGHT)
            MAX_WIDTH, MAX_HEIGHT = maxw, maxh
            log.info("%s max dimensions: %ix%i", encoder, MAX_WIDTH, MAX_HEIGHT)
    finally:
        SAVE_TO_FILE = temp
