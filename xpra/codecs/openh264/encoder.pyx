# This file is part of Xpra.
# Copyright (C) 2023 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

#cython: wraparound=False

import os
from typing import Any
from collections.abc import Sequence

from xpra.log import Logger
log = Logger("encoder", "openh264")

from xpra.util.env import envint

from xpra.codecs.image import ImageWrapper
from xpra.codecs.openh264 import OpenH264Spec, get_effective_quality
from xpra.util.str_fn import csv
from xpra.util.objects import typedict, AtomicInteger
from xpra.codecs.constants import (
    VideoSpec, get_profile, get_level, get_level_value, get_level_tuple, unsupported_level, is_video_content,
)

from libcpp cimport bool as bool_t
from libc.string cimport memset
from libc.stdint cimport uint8_t, uintptr_t


SAVE_TO_FILE = os.environ.get("XPRA_SAVE_TO_FILE", "")

# sliced multi-threading: like x264, use slice-based threads above a speed threshold.
# openh264 derives the thread count from the slice count, so we must also request
# that many fixed slices (each slice is encoded by one thread):
THREADS = envint("XPRA_OPENH264_THREADS", min(4, max(1, (os.cpu_count() or 1)//2)))
MIN_SLICED_THREADS_SPEED = envint("XPRA_OPENH264_SLICED_THREADS", 60)

DEF MAX_SPATIAL_LAYER_NUM = 4
DEF MAX_LAYER_NUM_OF_FRAME = 128

cdef extern from "Python.h":
    int PyObject_GetBuffer(object obj, Py_buffer *view, int flags)
    void PyBuffer_Release(Py_buffer *view)
    int PyBUF_ANY_CONTIGUOUS

cdef extern from "wels/codec_app_def.h":
    int VIDEO_BITSTREAM_AVC
    int VIDEO_BITSTREAM_SVC
    int VIDEO_BITSTREAM_DEFAULT
    ctypedef struct OpenH264Version:
        unsigned int uMajor
        unsigned int uMinor
        unsigned int uRevision
        unsigned int uReserved

    ctypedef enum ENCODER_OPTION:
        ENCODER_OPTION_DATAFORMAT
        ENCODER_OPTION_IDR_INTERVAL             #IDR period,0/-1 means no Intra period (only the first frame) lager than 0 means the desired IDR period, must be multiple of (2^temporal_layer)
        ENCODER_OPTION_SVC_ENCODE_PARAM_BASE    #structure of Base Param
        ENCODER_OPTION_SVC_ENCODE_PARAM_EXT     #structure of Extension Param
        ENCODER_OPTION_FRAME_RATE               #maximal input frame rate, current supported range: MAX_FRAME_RATE = 30,MIN_FRAME_RATE = 1
        ENCODER_OPTION_BITRATE
        ENCODER_OPTION_MAX_BITRATE
        ENCODER_OPTION_INTER_SPATIAL_PRED
        ENCODER_OPTION_RC_MODE
        ENCODER_OPTION_RC_FRAME_SKIP
        ENCODER_PADDING_PADDING                 #0:disable padding;1:padding

        ENCODER_OPTION_PROFILE                  #assign the profile for each layer
        ENCODER_OPTION_LEVEL                    #assign the level for each layer
        ENCODER_OPTION_NUMBER_REF               #the number of reference frame
        ENCODER_OPTION_DELIVERY_STATUS          #the delivery info which is a feedback from app level

        ENCODER_LTR_RECOVERY_REQUEST
        ENCODER_LTR_MARKING_FEEDBACK
        ENCODER_LTR_MARKING_PERIOD
        ENCODER_OPTION_LTR                      #0:disable LTR;larger than 0 enable LTR; LTR number is fixed to be 2 in current encoder
        ENCODER_OPTION_COMPLEXITY

        ENCODER_OPTION_ENABLE_SSEI              #enable SSEI: true--enable ssei; false--disable ssei
        ENCODER_OPTION_ENABLE_PREFIX_NAL_ADDING #enable prefix: true--enable prefix; false--disable prefix
        ENCODER_OPTION_SPS_PPS_ID_STRATEGY      #different strategy in adjust ID in SPS/PPS: 0- constant ID, 1-additional ID, 6-mapping and additional

        ENCODER_OPTION_CURRENT_PATH
        ENCODER_OPTION_DUMP_FILE                #dump layer reconstruct frame to a specified file
        ENCODER_OPTION_TRACE_LEVEL              #trace info based on the trace level
        ENCODER_OPTION_TRACE_CALLBACK           #a void (*)(void* context, int level, const char* message) function which receives log messages
        ENCODER_OPTION_TRACE_CALLBACK_CONTEXT   #context info of trace callback

        ENCODER_OPTION_GET_STATISTICS           #read only
        ENCODER_OPTION_STATISTICS_LOG_INTERVAL  #log interval in millisecond

        ENCODER_OPTION_IS_LOSSLESS_LINK         #advanced algorithmetic settings

        ENCODER_OPTION_BITS_VARY_PERCENTAGE     #bit vary percentage

    ctypedef enum EProfileIdc:
        PRO_UNKNOWN
        PRO_BASELINE
        PRO_MAIN
        PRO_EXTENDED
        PRO_HIGH
        PRO_HIGH10
        PRO_HIGH422
        PRO_HIGH444
        PRO_CAVLC444
        PRO_SCALABLE_BASELINE
        PRO_SCALABLE_HIGH

    ctypedef enum ELevelIdc:
        LEVEL_UNKNOWN
        LEVEL_1_0
        LEVEL_1_B
        LEVEL_1_1
        LEVEL_1_2
        LEVEL_1_3
        LEVEL_2_0
        LEVEL_2_1
        LEVEL_2_2
        LEVEL_3_0
        LEVEL_3_1
        LEVEL_3_2
        LEVEL_4_0
        LEVEL_4_1
        LEVEL_4_2
        LEVEL_5_0
        LEVEL_5_1
        LEVEL_5_2

    ctypedef enum RC_MODES:
        RC_QUALITY_MODE         #quality mode
        RC_BITRATE_MODE         #bitrate mode
        RC_BUFFERBASED_MODE     #no bitrate control,only using buffer status,adjust the video quality
        RC_TIMESTAMP_MODE       #rate control based timestamp
        RC_BITRATE_MODE_POST_SKIP   #this is in-building RC MODE, WILL BE DELETED after algorithm tuning!
        RC_OFF_MODE             #rate control off mode

    ctypedef enum EUsageType:
        CAMERA_VIDEO_REAL_TIME      #camera video for real-time communication
        SCREEN_CONTENT_REAL_TIME    #screen content signal
        CAMERA_VIDEO_NON_REAL_TIME
        SCREEN_CONTENT_NON_REAL_TIME,
        INPUT_CONTENT_TYPE_ALL

    ctypedef enum ECOMPLEXITY_MODE:
        LOW_COMPLEXITY              #the lowest complexity, the fastest speed
        MEDIUM_COMPLEXITY           #medium complexity, medium speed, medium quality
        HIGH_COMPLEXITY             #high complexity, lowest speed, high quality

    ctypedef enum SliceModeEnum:
        SM_SINGLE_SLICE             #SliceNum==1
        SM_FIXEDSLCNUM_SLICE        #according to SliceNum, enables multi-thread slicing
        SM_RASTER_SLICE
        SM_SIZELIMITED_SLICE
        SM_RESERVED

    ctypedef struct SSliceArgument:
        SliceModeEnum uiSliceMode   #by default SM_SINGLE_SLICE
        unsigned int uiSliceNum     #only used when uiSliceMode==SM_FIXEDSLCNUM_SLICE (0=auto from cpu cores)
        unsigned int uiSliceSizeConstraint

    ctypedef enum EColorPrimaries:
        CP_RESERVED0
        CP_BT709
        CP_UNDEF
        CP_RESERVED3
        CP_BT470M
        CP_BT470BG
        CP_SMPTE170M
        CP_SMPTE240M
        CP_FILM
        CP_BT2020
        CP_NUM_ENUM

    ctypedef enum ETransferCharacteristics:
        TRC_RESERVED0
        TRC_BT709
        TRC_UNDEF
        TRC_RESERVED3
        TRC_BT470M
        TRC_BT470BG
        TRC_SMPTE170M
        TRC_SMPTE240M
        TRC_LINEAR
        TRC_LOG100
        TRC_LOG316
        TRC_IEC61966_2_4
        TRC_BT1361E
        TRC_IEC61966_2_1
        TRC_BT2020_10
        TRC_BT2020_12
        TRC_NUM_ENUM

    ctypedef enum EColorMatrix:
        CM_GBR
        CM_BT709
        CM_UNDEF
        CM_RESERVED3
        CM_FCC
        CM_BT470BG
        CM_SMPTE170M
        CM_SMPTE240M
        CM_YCGCO
        CM_BT2020NC
        CM_BT2020C
        CM_NUM_ENUM

    ctypedef struct SEncParamBase:
        EUsageType  iUsageType      #application type; please refer to the definition of EUsageType
        int       iPicWidth         #width of picture in luminance samples (the maximum of all layers if multiple spatial layers presents)
        int       iPicHeight        #height of picture in luminance samples((the maximum of all layers if multiple spatial layers presents)
        int       iTargetBitrate    #target bitrate desired, in unit of bps
        RC_MODES  iRCMode           #rate control mode
        float     fMaxFrameRate     #maximal input frame rate

    ctypedef struct SSpatialLayerConfig:
        int   iVideoWidth           # width of picture in luminance samples of a layer
        int   iVideoHeight          # height of picture in luminance samples of a layer
        float fFrameRate            # frame rate specified for a layer
        int   iSpatialBitrate       # target bitrate for a spatial layer, in unit of bps
        int   iMaxSpatialBitrate    # maximum  bitrate for a spatial layer, in unit of bps
        EProfileIdc  uiProfileIdc   # value of profile IDC (PRO_UNKNOWN for auto-detection)
        ELevelIdc    uiLevelIdc     # value of profile IDC (0 for auto-detection)
        int          iDLayerQp      # value of level IDC (0 for auto-detection)

        SSliceArgument sSliceArgument

        # Note: members bVideoSignalTypePresent through uiColorMatrix below are also defined in SWelsSPS in parameter_sets.h.
        bool_t      bVideoSignalTypePresent       # false => do not write any of the following information to the header
        unsigned char uiVideoFormat             # EVideoFormatSPS; 3 bits in header; 0-5 => component, kpal, ntsc, secam, mac, undef
        bool_t      bFullRange                    # false => analog video data range [16, 235]; true => full data range [0,255]
        bool_t      bColorDescriptionPresent      # false => do not write any of the following three items to the header
        unsigned char uiColorPrimaries          # EColorPrimaries; 8 bits in header; 0 - 9 => ???, bt709, undef, ???, bt470m, bt470bg,
                                                # smpte170m, smpte240m, film, bt2020
        unsigned char uiTransferCharacteristics # ETransferCharacteristics; 8 bits in header; 0 - 15 => ???, bt709, undef, ???, bt470m, bt470bg, smpte170m,
                                                # smpte240m, linear, log100, log316, iec61966-2-4, bt1361e, iec61966-2-1, bt2020-10, bt2020-12
        unsigned char uiColorMatrix             # EColorMatrix; 8 bits in header (corresponds to FFmpeg "colorspace"); 0 - 10 => GBR, bt709,
                                                # undef, ???, fcc, bt470bg, smpte170m, smpte240m, YCgCo, bt2020nc, bt2020c
        bool_t bAspectRatioPresent                # aspect ratio present in VUI
        # ESampleAspectRatio eAspectRatio         # aspect ratio idc
        unsigned short sAspectRatioExtWidth     # use if aspect ratio idc == 255
        unsigned short sAspectRatioExtHeight    # use if aspect ratio idc == 255

    ctypedef struct SEncParamExt:
        EUsageType iUsageType               # same as in TagEncParamBase
        int       iPicWidth                 # same as in TagEncParamBase
        int       iPicHeight                # same as in TagEncParamBase
        int       iTargetBitrate            # same as in TagEncParamBase
        RC_MODES  iRCMode                   # same as in TagEncParamBase
        float     fMaxFrameRate             # same as in TagEncParamBase

        int       iTemporalLayerNum         # temporal layer number, max temporal layer = 4
        int       iSpatialLayerNum          # spatial layer number,1<= iSpatialLayerNum <= MAX_SPATIAL_LAYER_NUM, MAX_SPATIAL_LAYER_NUM = 4
        SSpatialLayerConfig sSpatialLayers[MAX_SPATIAL_LAYER_NUM]

        ECOMPLEXITY_MODE iComplexityMode
        unsigned int      uiIntraPeriod     # period of Intra frame
        int               iNumRefFrame      # number of reference frame used
        # EParameterSetStrategy eSpsPpsIdStrategy     # different stategy in adjust ID in SPS/PPS: 0- constant ID, 1-additional ID, 6-mapping and additional
        bool_t    bPrefixNalAddingCtrl        # false:not use Prefix NAL; true: use Prefix NAL
        bool_t    bEnableSSEI                 # false:not use SSEI; true: use SSEI
        bool_t    bSimulcastAVC               # (when encoding more than 1 spatial layer) false: use SVC syntax for higher layers; true: use Simulcast AVC
        int     iPaddingFlag                # 0:disable padding;1:padding
        int     iEntropyCodingModeFlag      # 0:CAVLC  1:CABAC.

        # rc control
        bool_t    bEnableFrameSkip            # False: don't skip frame even if VBV buffer overflow.True: allow skipping frames to keep the bitrate within limits
        int     iMaxBitrate                 # the maximum bitrate, in unit of bps, set it to UNSPECIFIED_BIT_RATE if not needed
        int     iMaxQp                      # the maximum QP encoder supports
        int     iMinQp                      # the minmum QP encoder supports
        unsigned int uiMaxNalSize           # the maximum NAL size.  This value should be not 0 for dynamic slice mode

        # LTR settings
        bool_t     bEnableLongTermReference   # 1: on, 0: off
        int      iLTRRefNum                 # the number of LTR(long term reference)
        unsigned int      iLtrMarkPeriod    # the LTR marked period that is used in feedback.
        # multi-thread settings
        unsigned short iMultipleThreadIdc   # 1 # 0: auto(dynamic imp. internal encoder); 1: multiple threads imp. disabled; lager than 1: count number of threads;
        bool_t  bUseLoadBalancing             # only used when uiSliceMode=1 or 3, will change slicing of a picture during the run-time of multi-thread encoding, so the result of each run may be different

        # Deblocking loop filter
        int       iLoopFilterDisableIdc     # 0: on, 1: off, 2: on except for slice boundaries
        int       iLoopFilterAlphaC0Offset  # AlphaOffset: valid range [-6, 6], default 0
        int       iLoopFilterBetaOffset     # BetaOffset: valid range [-6, 6], default 0

        # pre-processing feature
        bool_t    bEnableDenoise              # denoise control
        bool_t    bEnableBackgroundDetection  # background detection control //VAA_BACKGROUND_DETECTION //BGD cmd
        bool_t    bEnableAdaptiveQuant        # adaptive quantization control
        bool_t    bEnableFrameCroppingFlag    # enable frame cropping flag: TRUE always in application
        bool_t    bEnableSceneChangeDetect

        bool_t    bIsLosslessLink             # LTR advanced setting
        bool_t    bFixRCOverShoot             # fix rate control overshooting
        int     iIdrBitrateRatio            # the target bits of IDR is (idr_bitrate_ratio/100) * average target bit per frame.

    ctypedef struct SLayerBSInfo:
        unsigned char uiTemporalId
        unsigned char uiSpatialId
        unsigned char uiQualityId
        EVideoFrameType eFrameType
        unsigned char uiLayerType
        int   iSubSeqId             #refer to D.2.11 Sub-sequence information SEI message semantics
        int   iNalCount             #count number of NAL coded already
        int*  pNalLengthInByte      #length of NAL size in byte from 0 to iNalCount-1
        unsigned char*  pBsBuf      #buffer of bitstream contained

    ctypedef struct SFrameBSInfo:
        int           iLayerNum
        SLayerBSInfo  sLayerInfo[MAX_LAYER_NUM_OF_FRAME]
        EVideoFrameType eFrameType
        int iFrameSizeInBytes
        long long uiTimeStamp

    ctypedef struct SSourcePicture:
        int       iColorFormat      #color space type
        int       iStride[4]        #stride for each plane pData
        unsigned char*  pData[4]    #plane pData
        int       iPicWidth         #luma picture width in x coordinate
        int       iPicHeight        #luma picture height in y coordinate
        long long uiTimeStamp       #timestamp of the source picture, unit: millisecond

    ctypedef enum WELS_LOG:
        WELS_LOG_QUIET              #quiet mode
        WELS_LOG_ERROR              #error log iLevel
        WELS_LOG_WARNING            #Warning log iLevel
        WELS_LOG_INFO               #information log iLevel
        WELS_LOG_DEBUG              #debug log, critical algo log
        WELS_LOG_DETAIL             #per packet/frame log
        WELS_LOG_RESV               #resversed log iLevel
        WELS_LOG_LEVEL_COUNT
        WELS_LOG_DEFAULT

cdef extern from "wels/codec_def.h":
    ctypedef enum EVideoFrameType:
        videoFrameTypeInvalid   #encoder not ready or parameters are invalidate
        videoFrameTypeIDR       #IDR frame in H.264
        videoFrameTypeI         #I frame type
        videoFrameTypeP         #P frame type
        videoFrameTypeSkip      #skip the frame based encoder kernel
        videoFrameTypeIPMixed   #a frame where I and P slices are mixing, not supported yet

    ctypedef enum EVideoFormatType:
        videoFormatRGB              #rgb color formats
        videoFormatRGBA
        videoFormatRGB555
        videoFormatRGB565
        videoFormatBGR
        videoFormatBGRA
        videoFormatABGR
        videoFormatARGB
        videoFormatYUY2
        videoFormatYVYU
        videoFormatUYVY
        videoFormatI420
        videoFormatYV12
        videoFormatInternal         #only used in SVC decoder testbed
        videoFormatNV12             #new format for output by DXVA decoding
        videoFormatVFlip

cdef extern from "wels/codec_api.h":
    ctypedef void *WelsTraceCallback(void* ctx, int level, const char* string)
    cdef cppclass ISVCEncoder:
        long Initialize(const SEncParamBase* pParam) nogil
        long Uninitialize() nogil
        int InitializeExt(const SEncParamExt* pParam) nogil
        int GetDefaultParams(SEncParamExt* pParam) nogil
        int SetOption(ENCODER_OPTION eOptionId, void* pOption)
        int EncodeFrame(const SSourcePicture* kpSrcPic, SFrameBSInfo* pBsInfo) nogil
        int ForceIntraFrame(bool_t bIDR, int iLayerId)

    void WelsGetCodecVersionEx(OpenH264Version* pVersion)
    int WelsCreateSVCEncoder(ISVCEncoder** ppDecoder) nogil
    void WelsDestroySVCEncoder(ISVCEncoder* pDecoder) nogil


FRAME_TYPES: dict[int, str] = {
    videoFrameTypeInvalid   : "invalid",
    videoFrameTypeIDR       : "IDR",
    videoFrameTypeI         : "I",
    videoFrameTypeP         : "P",
    videoFrameTypeSkip      : "skip",
    videoFrameTypeIPMixed   : "mixed",
}

COLORSPACES: dict[str, str] = {
    "YUV420P"   : "YUV420P",
}


def get_version() -> tuple[int, int, int]:
    cdef OpenH264Version version
    WelsGetCodecVersionEx(&version)
    return version.uMajor, version.uMinor, version.uRevision


def get_type() -> str:
    return "openh264"


def get_info() -> dict[str, Any]:
    return {
        "version"         : get_version(),
        "profiles"        : ("constrained-baseline", "main", "high"),
        "default-profile" : "main",
    }


def get_encodings() -> Sequence[str]:
    return ("h264", )


# actual limits (which we cannot reach because we hit OOM):
# MAX_WIDTH, MAX_HEIGHT = (16384, 16384)
MAX_WIDTH, MAX_HEIGHT = (3840, 2160)

def get_specs() -> Sequence[VideoSpec]:
    specs: Sequence[VideoSpec] = []

    for encoding in get_encodings():
        for in_cs in tuple(COLORSPACES.keys()):
            out_cs = in_cs
            # quality is capped to stay within OpenH264's buffer limits
            # setup cost is moderate (about 10ms)
            specs.append(OpenH264Spec(
                    encoding=encoding, input_colorspace=in_cs, output_colorspaces=(out_cs, ),
                    has_lossless_mode=False,
                    codec_class=Encoder, codec_type=get_type(),
                    quality=40, speed=20,
                    size_efficiency=40,
                    setup_cost=0, width_mask=0xFFFE, height_mask=0xFFFE,
                    max_w=MAX_WIDTH, max_h=MAX_HEIGHT,
                )
            )
    return specs

generation = AtomicInteger()

H264_PROFILE_IDS = {
    "baseline": PRO_BASELINE,
    "constrained-baseline": PRO_BASELINE,
    "main": PRO_MAIN,
    "high": PRO_HIGH,
}


def get_h264_profile(options: typedict) -> str:
    profile = get_profile(options)
    if profile not in H264_PROFILE_IDS:
        log.warn("Warning: %r is not a valid OpenH264 profile", profile)
        log.warn(" valid profiles are: %s", csv(H264_PROFILE_IDS))
        return "main"
    if profile == "baseline":
        return "constrained-baseline"
    return profile


# openh264 stops at level 5.2, and its `ELevelIdc` is a fixed set of constants
# rather than a plain `level_idc`, so map the levels it does have:
OPENH264_LEVELS: dict[int, int] = {
    10: LEVEL_1_0,
    11: LEVEL_1_1,
    12: LEVEL_1_2,
    13: LEVEL_1_3,
    20: LEVEL_2_0,
    21: LEVEL_2_1,
    22: LEVEL_2_2,
    30: LEVEL_3_0,
    31: LEVEL_3_1,
    32: LEVEL_3_2,
    40: LEVEL_4_0,
    41: LEVEL_4_1,
    42: LEVEL_4_2,
    50: LEVEL_5_0,
    51: LEVEL_5_1,
    52: LEVEL_5_2,
}


def get_h264_level(options: typedict) -> float:
    # as everywhere else, 0 means `LEVEL_UNKNOWN`: openh264 works the level out
    # from the resolution and framerate, which is what we want unless the client
    # has told us that its decoder cannot go that high
    level = get_level(options)
    if level and get_level_value(level, "h264") not in OPENH264_LEVELS:
        unsupported_level(level, "h264", "openh264")
        return 0
    return level


# with rate-control off, the quantizer is fixed and taken from `iDLayerQp`;
# H.264 QP ranges from 0 (best quality) to 51 (worst). We map our 0..100 quality
# percentage onto [MIN_QP, MAX_QP]. The quality policy caps requests before this
# mapping to keep noisy frames within OpenH264's bitstream buffers. This remains
# lossy (4:2:0 subsampling + transform rounding), including when quality=100 was
# requested, and must never be signalled as lossless to the client:
DEF MIN_QP = 0
DEF MAX_QP = 51


cdef int quality_to_qp(int quality):
    if quality < 0:
        quality = 50
    elif quality > 100:
        quality = 100
    # higher quality -> lower QP:
    return MAX_QP - (quality * (MAX_QP - MIN_QP)) // 100


# openh264 only offers 3 complexity levels; map our 0..100 speed onto them
# (higher speed -> lower complexity -> faster but lower quality):
COMPLEXITY_NAMES: dict[int, str] = {
    LOW_COMPLEXITY      : "low",
    MEDIUM_COMPLEXITY   : "medium",
    HIGH_COMPLEXITY     : "high",
}


cdef int speed_to_complexity(int speed):
    if speed < 0:
        speed = 50
    if speed >= 67:
        return LOW_COMPLEXITY
    if speed >= 34:
        return MEDIUM_COMPLEXITY
    return HIGH_COMPLEXITY


USAGE_TYPE_NAMES: dict[int, str] = {
    #(openh264 calls this one `camera` because that is what it was written for,
    # but it is simply its natural / continuous tone mode)
    CAMERA_VIDEO_REAL_TIME      : "video",
    SCREEN_CONTENT_REAL_TIME    : "screen",
}

def use_video_usage_type(content_types: Sequence[str]) -> bool:
    #`SCREEN_CONTENT_REAL_TIME` is the safe default here (unlike the other encoders,
    #where the screen-content setting is the one we have to opt into): it is what
    #every window has used until now, and its feature based motion search is worth
    #a lot on the windows we actually point this encoder at - a scrolling browser
    #costs 29% more bytes with the other usage type, a window being dragged 14% more.
    #So only switch for the windows we have positively identified as continuous tone:
    return is_video_content(content_types)


#cdef void log_cb(void* context, int level, const char* message) nogil:
#    pass #nothing yet


cdef class Encoder:
    cdef unsigned long frames
    cdef ISVCEncoder *context
    cdef unsigned int width
    cdef unsigned int height
    cdef object src_format
    cdef object profile
    cdef double level
    cdef uint8_t full_range
    cdef uint8_t ready
    cdef int quality
    cdef int speed
    cdef int screen_content
    cdef int datagram
    cdef int export_nals
    cdef uint8_t pending_recovery
    cdef object recovery_counts
    cdef object content_types
    cdef SEncParamExt param
    cdef object file

    cdef object __weakref__

    def init_context(self, encoding: str, unsigned int width, unsigned int height, src_format: str,
                     options: typedict) -> None:
        log("openh264.init_context%s", (encoding, width, height, src_format, options))
        assert src_format=="YUV420P", "invalid source format: %s, must be one of: %s" % (src_format, csv(COLORSPACES.keys()))
        assert encoding=="h264", "invalid encoding: %s" % encoding
        assert options.intget("scaled-width", width)==width, "openh264 encoder does not handle scaling"
        assert options.intget("scaled-height", height)==height, "openh264 encoder does not handle scaling"
        if width%2 != 0 or height% 2!= 0:
            raise ValueError(f"invalid odd width {width} or height {height} for {src_format}")
        self.width = width
        self.height = height
        self.src_format = src_format
        self.profile = get_h264_profile(options)
        self.level = get_h264_level(options)
        self.full_range = options.boolget("full-range", True)
        self.quality = get_effective_quality(options.intget("quality", 50), width, height)
        self.speed = options.intget("speed", 50)
        self.content_types = options.strtupleget("content-types", ())
        self.screen_content = int(not use_video_usage_type(self.content_types))
        # the maximum slice size, when the slices may be sent as datagrams and lost:
        self.datagram = max(0, options.intget("datagram", 0))
        # the slice boundaries are needed to split the frame into datagrams:
        self.export_nals = options.intget("h264.export-nals", 0) or int(self.datagram > 0)
        self.pending_recovery = 0
        self.recovery_counts = {}
        self.frames = 0
        self.init_encoder()
        gen = generation.increase()
        if SAVE_TO_FILE:
            filename = SAVE_TO_FILE+"openh264-"+str(gen)+f".{encoding}"
            self.file = open(filename, "wb")
            log.info(f"saving {encoding} stream to {filename!r}")
        self.ready = 1

    def is_ready(self) -> bool:
        return bool(self.ready)

    cdef void init_encoder(self) except *:
        cdef int r = 0
        with nogil:
            r = WelsCreateSVCEncoder(&self.context)
        log("WelsCreateSVCEncoder context=%#x", <uintptr_t> self.context)
        if r or self.context==NULL:
            raise RuntimeError(f"failed to create openh264 svc encoder, error {r}")
        cdef int trace_level = WELS_LOG_ERROR
        self.context.SetOption(ENCODER_OPTION_TRACE_LEVEL, &trace_level)
        #self.context.SetOption(ENCODER_OPTION_TRACE_CALLBACK, <void*> &log_cb)
        #self.context.SetOption(ENCODER_OPTION_TRACE_CALLBACK_CONTEXT, NULL)
        cdef int videoFormat = videoFormatI420
        self.context.SetOption(ENCODER_OPTION_DATAFORMAT, &videoFormat)

        memset(&self.param, 0, sizeof(SEncParamExt))
        with nogil:
            r = self.context.GetDefaultParams(&self.param)
        if r:
            raise RuntimeError("failed to get default openh264 encoder parameters")
        # the usage type switches the whole encoder between two very different modes:
        # motion estimation (feature / hash based search for repeated blocks and long
        # displacements instead of a local diamond search), the preprocessing class
        # (`CWelsPreProcessScreen` vs `CWelsPreProcessVideo`) and the reference picture
        # selection. It cannot be changed on an open context (`WelsEncoderParamAdjust`
        # rejects it), so a content-type change re-opens the encoder - see `compress_image`:
        self.param.iUsageType    = SCREEN_CONTENT_REAL_TIME if self.screen_content else CAMERA_VIDEO_REAL_TIME
        self.param.fMaxFrameRate = 30
        # background detection replaces macroblocks it believes are static with P-skips.
        # that is a rate-control heuristic, and we run with rate control off: it makes
        # the requested quality unreachable (the quantizer is fixed, but the skipped
        # blocks simply keep whatever the reference held). openh264 already forces it
        # off for screen content, so this only matters for the video usage type:
        self.param.bEnableBackgroundDetection = False
        self.param.iPicWidth     = self.width
        self.param.iPicHeight    = self.height
        self.param.iRCMode       = RC_OFF_MODE
        # speed maps to the encoder complexity (higher speed = lower complexity = faster):
        self.param.iComplexityMode = <ECOMPLEXITY_MODE> speed_to_complexity(self.speed)
        # sliced multi-threading above the speed threshold (mirrors the x264 encoder).
        # openh264 caps the thread count at the slice count, so request one fixed slice
        # per thread; keep load balancing off so the slicing (and output) is deterministic:
        # (size limited slices do not support multi-threading)
        cdef int threads = THREADS if (MIN_SLICED_THREADS_SPEED > 0 and self.speed >= MIN_SLICED_THREADS_SPEED and not self.datagram) else 1
        self.param.iMultipleThreadIdc = threads
        if threads > 1:
            self.param.bUseLoadBalancing = False
        if self.datagram:
            self.param.uiMaxNalSize = self.datagram
        # rate control is off, so the quantizer is fixed per spatial layer:
        # derive it from the requested quality (lower QP = higher quality):
        cdef int qp = quality_to_qp(self.quality)
        cdef int i
        cdef int nlayers = max(1, self.param.iSpatialLayerNum)
        cdef EProfileIdc profile_id = H264_PROFILE_IDS[self.profile]
        # the level is per spatial layer, just like the profile.
        # openh264 raises it again if the resolution or framerate demands more,
        # so this is only ever an upper bound the client has asked us to honour:
        cdef ELevelIdc level_id = LEVEL_UNKNOWN
        if self.level:
            level_id = <ELevelIdc> OPENH264_LEVELS[get_level_value(self.level, "h264")]
        self.param.iEntropyCodingModeFlag = self.profile != "constrained-baseline"
        for i in range(nlayers):
            self.param.sSpatialLayers[i].uiProfileIdc = profile_id
            self.param.sSpatialLayers[i].uiLevelIdc = level_id
            self.param.sSpatialLayers[i].iDLayerQp = qp
            if self.datagram:
                # each slice must fit in a datagram, so losing one only damages the rows it covers:
                self.param.sSpatialLayers[i].sSliceArgument.uiSliceMode = SM_SIZELIMITED_SLICE
                self.param.sSpatialLayers[i].sSliceArgument.uiSliceSizeConstraint = self.datagram
            elif threads > 1:
                self.param.sSpatialLayers[i].sSliceArgument.uiSliceMode = SM_FIXEDSLCNUM_SLICE
                self.param.sSpatialLayers[i].sSliceArgument.uiSliceNum = threads
            else:
                self.param.sSpatialLayers[i].sSliceArgument.uiSliceMode = SM_SINGLE_SLICE
                self.param.sSpatialLayers[i].sSliceArgument.uiSliceNum = 1
        # signal the colour range used by the images we will be encoding,
        # so that the decoder can recover it from the bitstream (SPS VUI):
        self.param.sSpatialLayers[0].bVideoSignalTypePresent = True
        self.param.sSpatialLayers[0].bFullRange = self.full_range
        #self.param.iTargetBitrate = 5000000
        with nogil:
            r = self.context.InitializeExt(&self.param)
        if r:
            raise RuntimeError("failed to initialize openh264 encoder context")
        #a void (*)(void* context, int level, const char* message) function which receives log messages
        trace_level = WELS_LOG_WARNING
        self.context.SetOption(ENCODER_OPTION_TRACE_LEVEL, &trace_level)
        log("openh264 init_encoder: profile=%s level=%s quality=%i qp=%i speed=%i complexity=%s threads=%i full-range=%s usage=%s datagram=%i",
            self.profile, self.level, self.quality, qp, self.speed, COMPLEXITY_NAMES.get(self.param.iComplexityMode), threads,
            bool(self.full_range), USAGE_TYPE_NAMES.get(self.param.iUsageType), self.datagram)
        for i in range(nlayers):
            log("spatial layer %i bFullRange=%s iDLayerQp=%i", i, self.param.sSpatialLayers[i].bFullRange, self.param.sSpatialLayers[i].iDLayerQp)

    cdef void set_encoding_quality(self, int quality):
        # update the fixed quantizer on the fly (RC is off, so this maps straight to iDLayerQp):
        if quality < 0:
            return
        quality = get_effective_quality(quality, self.width, self.height)
        if quality == self.quality:
            return
        self.quality = quality
        cdef int qp = quality_to_qp(quality)
        cdef int i
        cdef int nlayers = max(1, self.param.iSpatialLayerNum)
        for i in range(nlayers):
            self.param.sSpatialLayers[i].iDLayerQp = qp
        cdef int r = self.context.SetOption(ENCODER_OPTION_SVC_ENCODE_PARAM_EXT, &self.param)
        if r:
            log.warn("Warning: failed to set openh264 quality to %i (qp=%i), error %i", quality, qp, r)
        else:
            log("openh264 quality set to %i (qp=%i)", quality, qp)

    cdef void set_encoding_speed(self, int speed) except *:
        # update the encoder complexity on the fly via the lightweight COMPLEXITY option:
        if speed < 0 or speed == self.speed:
            return
        self.speed = speed
        cdef int complexity = speed_to_complexity(speed)
        # keep our stored param in sync so a later quality reconfigure preserves it:
        self.param.iComplexityMode = <ECOMPLEXITY_MODE> complexity
        cdef int r = self.context.SetOption(ENCODER_OPTION_COMPLEXITY, &complexity)
        if r:
            log.warn("Warning: failed to set openh264 speed to %i (complexity=%s), error %i",
                     speed, COMPLEXITY_NAMES.get(complexity), r)
        else:
            log("openh264 speed set to %i (complexity=%s)", speed, COMPLEXITY_NAMES.get(complexity))

    cdef void reinit_encoder(self) except *:
        # close and reopen the encoder so the SPS is regenerated with the current colour
        # range (self.full_range); the next encoded frame will be a fresh keyframe:
        cdef ISVCEncoder *context = self.context
        if context != NULL:
            self.context = NULL
            with nogil:
                context.Uninitialize()
                WelsDestroySVCEncoder(context)
        self.init_encoder()

    def clean(self) -> None:
        log("openh264 close context %#x", <uintptr_t> self.context)
        cdef ISVCEncoder *context = self.context
        if context!=NULL:
            self.context = NULL
            with nogil:
                context.Uninitialize()
                WelsDestroySVCEncoder(context)
        self.frames = 0
        self.width = 0
        self.height = 0
        self.content_types = ()
        self.profile = ""
        self.level = 0
        self.screen_content = 1
        f = self.file
        if f:
            self.file = None
            f.close()

    def get_info(self) -> dict[str,Any]:
        info = get_info()
        info |= {
            "frames"        : int(self.frames),
            "width"         : self.width,
            "height"        : self.height,
            "quality"       : self.quality,
            "profile"       : self.profile,
            "level"         : get_level_tuple(self.level),
            "qp"            : quality_to_qp(self.quality),
            "speed"         : self.speed,
            "complexity"    : COMPLEXITY_NAMES.get(speed_to_complexity(self.speed), ""),
            "threads"       : int(self.param.iMultipleThreadIdc),
            "content-types" : self.content_types,
            "usage-type"    : USAGE_TYPE_NAMES.get(self.param.iUsageType, ""),
        }
        if self.datagram:
            info["datagram"] = self.datagram
            info["recovery"] = dict(self.recovery_counts)
        return info

    def __repr__(self):
        if not self.ready:
            return "openh264_encoder(uninitialized)"
        return f"openh264_encoder({self.width}x{self.height})"

    def is_closed(self) -> bool:
        return not bool(self.ready)

    def get_encoding(self) -> str:
        return "h264"

    def __dealloc__(self):
        self.clean()

    def get_width(self) -> int:
        return self.width

    def get_height(self) -> int:
        return self.height

    def get_type(self) -> str:
        return "openh264"

    def get_src_format(self) -> str:
        return self.src_format

    def request_recovery(self, pts: int) -> None:
        """
        The client could not decode a frame (ie: some of its slices were lost),
        so the frames that follow must not reference it.
        This can be called from any thread, the recovery is applied before encoding the next frame.
        """
        self.pending_recovery = 1

    cdef void apply_recovery(self):
        if not self.pending_recovery:
            return
        self.pending_recovery = 0
        # openh264's LTR recovery needs marking feedback from the decoder, so just use a keyframe:
        cdef int r = self.context.ForceIntraFrame(True, -1)
        method = "keyframe"
        if r:
            log.warn("Warning: openh264 failed to force an intra frame, error %i", r)
            method = "error"
        log("openh264 recovery: %s", method)
        self.recovery_counts[method] = self.recovery_counts.get(method, 0) + 1

    def compress_image(self, image: ImageWrapper, options: typedict) -> tuple[bytes, dict]:
        cdef int i
        cdef unsigned int width = image.get_width()
        cdef unsigned int height = image.get_height()
        assert self.context!=NULL, "encoder is closed"
        if width<self.width or height<self.height:
            raise ValueError("invalid image size: %ix%i (minimum is %ix%i)" % (
                width, height, self.width, self.height))
        # the range is written into the SPS at encoder-open and cannot be changed on the fly,
        # so if the image range changes we reopen the encoder to emit a fresh SPS (a new IDR
        # frame) carrying it (the client is also told via the "full-range" option):
        cdef int image_range = image.get_full_range()
        cdef int range_changed = image_range != self.full_range
        self.full_range = image_range
        # the usage type is baked into the encoder context, so a window that changes
        # content-type (ie: a browser tab that starts playing a video) needs a new one:
        content_types = options.strtupleget("content-types", ()) or self.content_types
        cdef int screen_content = int(not use_video_usage_type(content_types))
        self.content_types = content_types
        if screen_content != self.screen_content:
            self.screen_content = screen_content
            self.reinit_encoder()
        elif range_changed:
            self.reinit_encoder()
        if image.get_pixel_format()!="YUV420P":
            raise ValueError("expected YUV420P but got %s" % image.get_pixel_format())
        # honour any per-frame quality/speed change (no-op if unchanged):
        self.set_encoding_quality(options.intget("quality", -1))
        self.set_encoding_speed(options.intget("speed", -1))
        pixels = tuple(image.get_plane(plane_no) for plane_no in range(image.get_planes()))
        strides = image.get_rowstride()

        if len(pixels)!=3 or len(strides)!=3:
            raise ValueError("expected 3 planes and 3 strides, got %i and %i" % (len(pixels), len(strides)))

        cdef SFrameBSInfo frame_info
        memset(&frame_info, 0, sizeof(SFrameBSInfo))
        cdef SSourcePicture pic
        memset(&pic, 0, sizeof(SSourcePicture))
        pic.iPicWidth = width
        pic.iPicHeight = height
        pic.iColorFormat = videoFormatI420
        pic.iStride[0] = strides[0]
        pic.iStride[1] = strides[1]
        pic.iStride[2] = strides[2]

        cdef Py_buffer py_buf[3]
        for i in range(3):
            memset(&py_buf[i], 0, sizeof(Py_buffer))
        cdef int r
        cdef unsigned int ydiv
        cdef Py_ssize_t plane_len
        try:
            for i in range(3):
                # openh264 reads `iStride[i] * iPicHeight` bytes from each plane
                # (subsampled by 2 for the chroma planes), so check that the buffer
                # really is that big: the image metadata is not proof of the buffer size
                ydiv = 1 if i == 0 else 2
                plane_len = <Py_ssize_t> strides[i] * (height // ydiv)
                if PyObject_GetBuffer(pixels[i], &py_buf[i], PyBUF_ANY_CONTIGUOUS):
                    raise ValueError("failed to read pixel data from %s" % type(pixels[i]))
                if strides[i] < width // ydiv:
                    raise ValueError("invalid stride %i for width %i of plane %s" % (
                        strides[i], width // ydiv, "YUV"[i]))
                if py_buf[i].len < plane_len:
                    raise ValueError("buffer for plane %s is too small: %i bytes, %i needed" % (
                        "YUV"[i], py_buf[i].len, plane_len))
                pic.pData[i] = <uint8_t*> py_buf[i].buf
            self.apply_recovery()
            with nogil:
                r = self.context.EncodeFrame(&pic, &frame_info)
        finally:
            for i in range(3):
                if py_buf[i].buf:
                    PyBuffer_Release(&py_buf[i])
        if r:
            # an encode error leaves the openh264 context unusable: SetOption is then
            # rejected (error 4) and every later EncodeFrame fails too. The common cause
            # is error 3 (cmMallocMemeError): incompressible content at a low QP produces
            # a frame larger than openh264's fixed output buffer (sized at ~1x the raw
            # frame). Reopen the context so the next frame works, and let the caller fall
            # back to a non-video encoder for this frame:
            self.reinit_encoder()
            raise RuntimeError(f"openh264 failed to encode frame, error {r}")
        cdef int is_idr = frame_info.eFrameType == videoFrameTypeIDR
        client_options = {
            "frame": self.frames,
            "quality": self.quality,
        }
        # the colour range is signalled on every keyframe (so a decoder resuming from any
        # keyframe knows it) and on every transition; steady-state full-range is omitted:
        if range_changed or (is_idr and not self.full_range):
            client_options["full-range"] = bool(self.full_range)
        if frame_info.eFrameType == videoFrameTypeInvalid:
            raise ValueError("invalid frame type")
        elif is_idr:
            client_options["type"] = "IDR"
        if self.frames == 0:
            client_options["profile"] = self.profile
        # elif frame_info.eFrameType == videoFrameTypeI:
        #    client_options["type"] = "I"
        # elif frame_info.eFrameType == videoFrameTypeP:
        #    client_options["type"] = "P"
        self.frames += 1
        if frame_info.eFrameType==videoFrameTypeSkip:
            client_options["skip"] = True
            return b"", client_options
        data = []
        # the end offset of each nal in the output buffer:
        nal_indexes = []
        cdef int index = 0
        cdef SLayerBSInfo* layer_info
        for layer in range(frame_info.iLayerNum):
            layer_info = &frame_info.sLayerInfo[layer]
            if layer_info==NULL:
                log.warn(f"Warning: openh264 layer {layer} is NULL")
                continue
            log(f"layer {layer}: {layer_info.iNalCount} nals")
            layer_size = 0
            for nal in range(layer_info.iNalCount):
                size = layer_info.pNalLengthInByte[nal]
                log(f" nal {nal}: {size:6} bytes")
                layer_size += size
                index += size
                nal_indexes.append(index)
            if layer_size:
                data.append(layer_info.pBsBuf[:layer_size])
        if self.export_nals:
            client_options["nals"] = nal_indexes
        if len(data)==1:
            bdata = data[0]
        else:
            bdata = b"".join(data)
        log(f"openh264 compress_image: {len(bdata)} bytes for frame {self.frames}")
        return bdata, client_options


def selftest(full=False) -> None:
    log("openh264 selftest: %s", get_info())
    global SAVE_TO_FILE
    from xpra.codecs.checks import testencoder
    from xpra.codecs.openh264 import encoder
    temp = SAVE_TO_FILE
    try:
        SAVE_TO_FILE = ""
        assert testencoder(encoder, full, typedict())
    finally:
        SAVE_TO_FILE = temp
