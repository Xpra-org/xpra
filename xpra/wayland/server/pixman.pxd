# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from libc.stdint cimport int32_t, uint32_t

cdef extern from "pixman.h":
    # Basic types
    ctypedef int pixman_bool_t

    # Rectangle/box structure
    ctypedef struct pixman_box32_t:
        int32_t x1
        int32_t y1
        int32_t x2
        int32_t y2

    # Region structure (opaque, but we need to declare it)
    ctypedef struct pixman_region32_data_t:
        pass

    ctypedef struct pixman_region32_t:
        pixman_box32_t extents
        pixman_region32_data_t *data

    # Main function to get rectangles from a region
    pixman_box32_t* pixman_region32_rectangles(pixman_region32_t *region, int *n_rects)

    # Other useful region functions
    void pixman_region32_init(pixman_region32_t *region)
    void pixman_region32_fini(pixman_region32_t *region)
    pixman_bool_t pixman_region32_not_empty(pixman_region32_t *region)
    void pixman_region32_clear(pixman_region32_t *region)

    # Images:
    ctypedef int pixman_fixed_t

    ctypedef struct pixman_transform_t:
        pass

    ctypedef union pixman_image_t:
        pass

    ctypedef enum pixman_format_code_t:
        PIXMAN_a8r8g8b8
        PIXMAN_x8r8g8b8
        PIXMAN_a8b8g8r8
        PIXMAN_x8b8g8r8

    ctypedef enum pixman_op_t:
        PIXMAN_OP_OVER

    ctypedef enum pixman_repeat_t:
        PIXMAN_REPEAT_PAD

    ctypedef enum pixman_filter_t:
        PIXMAN_FILTER_BILINEAR

    pixman_image_t *pixman_image_create_bits(pixman_format_code_t format, int width, int height,
                                             uint32_t *bits, int rowstride_bytes)
    pixman_bool_t pixman_image_unref(pixman_image_t *image)
    pixman_bool_t pixman_image_set_transform(pixman_image_t *image, const pixman_transform_t *transform)
    pixman_bool_t pixman_image_set_filter(pixman_image_t *image, pixman_filter_t filter,
                                          const pixman_fixed_t *filter_params, int n_filter_params)
    void pixman_image_set_repeat(pixman_image_t *image, pixman_repeat_t repeat)
    void pixman_transform_init_scale(pixman_transform_t *t, pixman_fixed_t sx, pixman_fixed_t sy)
    pixman_fixed_t pixman_double_to_fixed(double d)
    void pixman_image_composite32(pixman_op_t op, pixman_image_t *src, pixman_image_t *mask, pixman_image_t *dest,
                                  int32_t src_x, int32_t src_y, int32_t mask_x, int32_t mask_y,
                                  int32_t dest_x, int32_t dest_y, int32_t width, int32_t height) nogil
