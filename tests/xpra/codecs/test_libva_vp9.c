/*
 * VP9 uncompressed header regression tests. No VA display or GPU required.
 * From the repository root:
 *   cc -I. tests/xpra/codecs/test_libva_vp9.c $(pkg-config --cflags --libs libva libva-drm) -o /tmp/test-libva-vp9
 *   /tmp/test-libva-vp9
 */

#undef NDEBUG
#include <assert.h>
#include <string.h>

/* Exercise the static parser without exposing a new decoder API. */
#include "xpra/codecs/libva/va_decode.c"

/* Synthetic profile 0 inter frames, error resilient, size taken from LAST.
 * The 16-bit first partition size immediately follows the tile bits. */
#define PARTITION_SIZE 0x123

static struct VP9FrameInfo parse_header(int width, const uint8_t *header, int size) {
    /* the parser requires the whole first partition to be present: */
    uint8_t data[64 + PARTITION_SIZE] = {0};
    LibVADecoder dec = {0};
    struct VP9FrameInfo info;
    assert(size <= 64);
    memcpy(data, header, size);
    dec.width = width;
    dec.height = 256;
    init_vp9_state(&dec);
    assert(parse_vp9_frame(&dec, data, size + PARTITION_SIZE, &info));
    assert(info.first_partition_size == PARTITION_SIZE);
    /* one byte short: */
    assert(!parse_vp9_frame(&dec, data, info.uncompressed_header_bytes + PARTITION_SIZE - 1, &info));
    assert(parse_vp9_frame(&dec, data, info.uncompressed_header_bytes + PARTITION_SIZE, &info));
    return info;
}

static void test_tile_columns(void) {
    /* Six superblocks cannot be split. The only tile bit is the row flag. */
    const uint8_t single[] = {0x87, 0x01, 0x00, 0x08, 0x00, 0x00, 0x00, 0x00, 0x24, 0x60};
    struct VP9FrameInfo info = parse_header(358, single, sizeof(single));
    assert(info.tile_cols_log2 == 0 && info.tile_rows_log2 == 0);

    /* Tile bits 110: at eight superblocks, 1 selects two columns and 10
     * selects two rows. At sixteen, 11 selects four columns and 0 one row. */
    const uint8_t tiled[] = {0x87, 0x01, 0x00, 0x08, 0x00, 0x00, 0x00, 0x30, 0x09, 0x18};
    info = parse_header(512, tiled, sizeof(tiled));
    assert(info.tile_cols_log2 == 1 && info.tile_rows_log2 == 1);
    info = parse_header(1024, tiled, sizeof(tiled));
    assert(info.tile_cols_log2 == 2 && info.tile_rows_log2 == 0);
}

static void test_interpolation_filter(void) {
    /* The two high bits of byte 4 select the fixed filter. */
    uint8_t fixed[] = {0x87, 0x01, 0x00, 0x08, 0x00, 0x00, 0x00, 0x00, 0x24, 0x60};
    const int expected[] = {1, 0, 2, 3};
    for (int code = 0; code < 4; code++) {
        fixed[4] = (uint8_t)(code << 6);
        struct VP9FrameInfo info = parse_header(128, fixed, sizeof(fixed));
        assert(info.interpolation_filter == expected[code]);
    }

    /* Switchable has no two-bit literal, so the partition size moves up. */
    const uint8_t switchable[] = {0x87, 0x01, 0x00, 0x09, 0x00, 0x00, 0x00, 0x00, 0x91, 0x80};
    struct VP9FrameInfo info = parse_header(128, switchable, sizeof(switchable));
    assert(info.interpolation_filter == 4);
}

static void test_empty_partition(void) {
    /* same as the `single` header above, with a first partition size of zero */
    const uint8_t data[64] = {0x87, 0x01, 0x00, 0x08};
    LibVADecoder dec = {0};
    struct VP9FrameInfo info;
    dec.width = 358;
    dec.height = 256;
    init_vp9_state(&dec);
    assert(!parse_vp9_frame(&dec, data, sizeof(data), &info));
}

int main(void) {
    test_empty_partition();
    test_tile_columns();
    test_interpolation_filter();
    return 0;
}
