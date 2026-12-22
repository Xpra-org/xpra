/*
 * VP9 uncompressed header regression tests. No VA display or GPU required.
 * From the repository root:
 *   cc -I. tests/xpra/codecs/test_libva_vp9.c $(pkg-config --cflags --libs libva libva-drm) -o /tmp/test-libva-vp9
 *   /tmp/test-libva-vp9
 */

#undef NDEBUG
#include <assert.h>

/* Exercise the static parser without exposing a new decoder API. */
#include "xpra/codecs/libva/va_decode.c"

/* Synthetic profile 0 inter frames, error resilient, size taken from LAST.
 * The 16-bit first partition size immediately follows the tile bits. */
static struct VP9FrameInfo parse_header(int width, const uint8_t *data, int size) {
    LibVADecoder dec = {0};
    struct VP9FrameInfo info;
    dec.width = width;
    dec.height = 256;
    init_vp9_state(&dec);
    assert(parse_vp9_frame(&dec, data, size, &info));
    assert(info.first_partition_size == 0x123);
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

int main(void) {
    test_tile_columns();
    return 0;
}
