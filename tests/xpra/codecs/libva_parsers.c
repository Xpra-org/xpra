/*
 * Prints the fields that the libva decoder parses from the bitstream headers.
 * No VA display or GPU required, used by tests/unittests/unit/codecs/libva_parser_test.py
 *
 * usage: libva_parsers vp8|vp9|h264 WIDTH HEIGHT < packets
 * each packet is preceded by its size, as a native 32-bit integer
 */

/* Exercise the static parsers without exposing a new decoder API. */
#include "xpra/codecs/libva/va_decode.c"

static void print_vp9(LibVADecoder *dec, const uint8_t *data, int size) {
    struct VP9FrameInfo info;
    if (!parse_vp9_frame(dec, data, size, &info)) {
        printf("error=1\n");
        return;
    }
    printf("frame_type=%d show_frame=%d error_resilient_mode=%d refresh_frame_flags=%d "
           "allow_high_precision_mv=%d interpolation_filter=%d base_q_idx=%d "
           "loop_filter_level=%d loop_filter_sharpness=%d segmentation_enabled=%d "
           "tile_cols_log2=%d tile_rows_log2=%d header_size_in_bytes=%d header_end=%d\n",
           info.frame_type, info.show_frame, info.error_resilient_mode, info.refresh_frame_flags,
           info.allow_high_precision_mv, info.interpolation_filter, info.base_q_idx,
           info.loop_filter_level, info.loop_filter_sharpness, info.segmentation_enabled,
           info.tile_cols_log2, info.tile_rows_log2, info.first_partition_size, info.uncompressed_header_bytes);
    save_vp9_state(dec, &info);
}

static void print_vp8(LibVADecoder *dec, const uint8_t *data, int size) {
    struct VP8FrameInfo info;
    if (!parse_vp8_frame(dec, data, size, &info)) {
        printf("error=1\n");
        return;
    }
    printf("key_frame=%d partitions=%d\n", info.key_frame, 1 << info.log2_partitions);
}

static void print_h264(struct H264Params *params, const uint8_t *data, int size) {
    struct H264SliceInfo slices[64];
    int count;
    parse_h264_params(data, size, params);
    count = collect_h264_slices(data, size, params, slices, 64);
    if (count <= 0)
        printf("error=1\n");
    for (int i = 0; i < count; i++) {
        const struct H264SliceInfo *si = &slices[i];
        printf("first_mb_in_slice=%d slice_type=%d frame_num=%d slice_pic_order_cnt_lsb=%d "
               "slice_qp_delta=%d disable_deblocking_filter_idc=%d header_bits=%d "
               "seq_scaling_matrix_present_flag=%d pic_scaling_matrix_present_flag=%d\n",
               si->first_mb, si->slice_type, si->frame_num, si->poc_lsb,
               si->slice_qp_delta, si->disable_deblocking_filter_idc, si->bit_offset,
               params->seq_scaling_matrix_present_flag, params->pic_scaling_matrix_present_flag);
    }
}

int main(int argc, char **argv) {
    static struct VP8State vp8;
    static struct H264Params h264;
    static LibVADecoder dec;
    uint32_t size;
    if (argc != 4)
        return 1;
    dec.width = atoi(argv[2]);
    dec.height = atoi(argv[3]);
    dec.vp8_state = &vp8;
    init_vp8_state(&vp8);
    init_vp9_state(&dec);
    init_h264_params(&h264);
    while (fread(&size, sizeof(size), 1, stdin) == 1) {
        /* the exact size, so that the sanitizers can detect overreads */
        uint8_t *data = malloc(size);
        if (!data || fread(data, 1, size, stdin) != size)
            return 1;
        if (strcmp(argv[1], "vp9") == 0)
            print_vp9(&dec, data, (int)size);
        else if (strcmp(argv[1], "vp8") == 0)
            print_vp8(&dec, data, (int)size);
        else
            print_h264(&h264, data, (int)size);
        free(data);
    }
    return 0;
}
