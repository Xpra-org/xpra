/* This file is part of Xpra.
 * Copyright (C) 2026 kogeler
 * Xpra is released under the terms of the GNU GPL v2, or, at your option, any
 * later version. See the file COPYING for details.
 *
 * The quality level which the libva encoder uses for a speed, with and without a speed scale.
 * No VA display or GPU required: the functions of libva which the encoder calls are replaced here.
 * Used by tests/unittests/unit/codecs/libva_parser_test.py
 */

#undef NDEBUG
#include <assert.h>

#include "xpra/codecs/libva/va_encode.c"

static const char *vendor;

VADisplay vaGetDisplayDRM(int fd) {
    static int display;
    return fd >= 0 ? &display : NULL;
}

VAStatus vaInitialize(VADisplay display, int *major, int *minor) {
    *major = VA_MAJOR_VERSION;
    *minor = VA_MINOR_VERSION;
    return VA_STATUS_SUCCESS;
}

const char *vaQueryVendorString(VADisplay display) {
    return vendor;
}

VAStatus vaTerminate(VADisplay display) {
    return VA_STATUS_SUCCESS;
}

VAStatus vaQueryConfigProfiles(VADisplay display, VAProfile *profiles, int *count) {
    profiles[0] = VAProfileH264Main;
    *count = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaQueryConfigEntrypoints(VADisplay display, VAProfile profile, VAEntrypoint *entrypoints, int *count) {
    entrypoints[0] = VAEntrypointEncSlice;
    *count = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaGetConfigAttributes(VADisplay display, VAProfile profile, VAEntrypoint entrypoint,
                               VAConfigAttrib *attrs, int count) {
    for (int i = 0; i < count; i++) {
        switch (attrs[i].type) {
        case VAConfigAttribRTFormat:
            attrs[i].value = VA_RT_FORMAT_YUV420;
            break;
        case VAConfigAttribRateControl:
            attrs[i].value = VA_RC_CQP;
            break;
        case VAConfigAttribEncPackedHeaders:
            attrs[i].value = VA_ENC_PACKED_HEADER_SEQUENCE | VA_ENC_PACKED_HEADER_SLICE;
            break;
        case VAConfigAttribEncQualityRange:
            attrs[i].value = 32;
            break;
        default:
            attrs[i].value = VA_ATTRIB_NOT_SUPPORTED;
        }
    }
    return VA_STATUS_SUCCESS;
}

VAStatus vaCreateConfig(VADisplay display, VAProfile profile, VAEntrypoint entrypoint,
                        VAConfigAttrib *attrs, int count, VAConfigID *config) {
    *config = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaDestroyConfig(VADisplay display, VAConfigID config) {
    return VA_STATUS_SUCCESS;
}

VAStatus vaCreateSurfaces(VADisplay display, unsigned int format, unsigned int width, unsigned int height,
                          VASurfaceID *surfaces, unsigned int count, VASurfaceAttrib *attrs, unsigned int nattrs) {
    for (unsigned int i = 0; i < count; i++)
        surfaces[i] = i + 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaDestroySurfaces(VADisplay display, VASurfaceID *surfaces, int count) {
    return VA_STATUS_SUCCESS;
}

VAStatus vaCreateContext(VADisplay display, VAConfigID config, int width, int height, int flags,
                         VASurfaceID *surfaces, int count, VAContextID *context) {
    *context = 1;
    return VA_STATUS_SUCCESS;
}

VAStatus vaDestroyContext(VADisplay display, VAContextID context) {
    return VA_STATUS_SUCCESS;
}

static void check(const char *name, int level) {
    LibVAEncoder *enc = NULL;
    vendor = name;
    assert(libva_encoder_create(&enc, "h264", "main", 0, 128, 128, 100, 98, 1) == LIBVA_ENC_OK);
    assert(libva_encoder_get_quality_level(enc) == level);
    libva_encoder_set_speed(enc, 50);
    libva_encoder_set_speed(enc, 98);
    assert(libva_encoder_get_quality_level(enc) == level);
    libva_encoder_destroy(enc);
    /* the driver is probed again for the next one: */
    libva_encode_shutdown();
}

int main(void) {
    setenv("XPRA_LIBVA_DEVICE", "/dev/null", 1);
    check("Intel iHD driver for Intel(R) Gen Graphics - 25.4.0 ()", 31);
    check("Mesa Gallium driver 26.1.6 for AMD Radeon Graphics (radeonsi, renoir, ACO, DRM 3.64, 7.3.11)", 0);
    return 0;
}
