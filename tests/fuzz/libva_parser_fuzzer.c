/*
 * libFuzzer harness for the bitstream header parsers of the libva decoder.
 * No VA display or GPU required, see README.md
 *
 * The first byte selects the codec.
 * The rest is a sequence of packets separated by PACKET_SEPARATOR,
 * so that the state which persists between frames is also exercised.
 */

#include "xpra/codecs/libva/va_decode.c"

#define SEPARATOR_SIZE 4
static const uint8_t PACKET_SEPARATOR[SEPARATOR_SIZE] = {0xFF, 0xFE, 0xFD, 0xFC};

static struct H264Refs refs;
static struct H264Params h264;

static void fuzz_vp8(LibVADecoder *dec, const uint8_t *data, int size) {
    struct VP8FrameInfo info;
    VAIQMatrixBufferVP8 iq;
    if (parse_vp8_frame(dec, data, size, &info))
        fill_vp8_iq(&info, &iq);
}

static void fuzz_vp9(LibVADecoder *dec, const uint8_t *data, int size) {
    struct VP9FrameInfo info;
    VASegmentParameterVP9 seg;
    if (!parse_vp9_frame(dec, data, size, &info))
        return;
    save_vp9_state(dec, &info);
    for (int i = 0; i < 8; i++)
        fill_vp9_segment(&info, i, &seg);
}

/* same steps as h264_decoder_decode */
static void fuzz_h264(const uint8_t *data, int size) {
    struct H264SliceInfo slices[64];
    struct H264Params params = h264;
    int count, poc, poc_msb, frame_num_offset;
    int list[33];
    parse_h264_params(data, size, &params);
    count = collect_h264_slices(data, size, &params, slices, 64);
    if (count <= 0)
        return;
    h264 = params;
    if (slices[0].nal_type == 5)
        refs.count = 0;
    poc = h264_poc(&refs, &params, &slices[0], &poc_msb, &frame_num_offset);
    for (int i = 0; i < count; i++) {
        int n = build_h264_ref_list(&refs, &slices[i], 1 << (params.log2_max_frame_num_minus4 + 4), list);
        for (int j = 0; j < n; j++)
            if (list[j] < 0 || list[j] >= refs.count)
                abort();
    }
    update_h264_refs(&refs, &params, &slices[0], 0, poc, poc_msb, frame_num_offset);
    if (refs.count < 0 || refs.count > H264_MAX_REFS)
        abort();
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
    static struct VP8State vp8;
    LibVADecoder dec;
    size_t pos = 1;
    if (size < 2 || size > 1024 * 1024)
        return 0;
    memset(&dec, 0, sizeof(dec));
    dec.width = 640;
    dec.height = 480;
    dec.vp8_state = &vp8;
    init_vp8_state(&vp8);
    init_vp9_state(&dec);
    init_h264_params(&h264);
    memset(&refs, 0, sizeof(refs));
    while (pos < size) {
        size_t end = pos;
        while (end < size && (size - end < SEPARATOR_SIZE || memcmp(data + end, PACKET_SEPARATOR, SEPARATOR_SIZE)))
            end++;
        if (end > pos) {
            /* the exact size, so that overreads are detected */
            int len = (int)(end - pos);
            uint8_t *packet = malloc((size_t)len);
            if (!packet)
                return 0;
            memcpy(packet, data + pos, (size_t)len);
            switch (data[0] % 3) {
                case 0: fuzz_vp8(&dec, packet, len); break;
                case 1: fuzz_vp9(&dec, packet, len); break;
                default: fuzz_h264(packet, len); break;
            }
            free(packet);
        }
        pos = end + SEPARATOR_SIZE;
    }
    return 0;
}
