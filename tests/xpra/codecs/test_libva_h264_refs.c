/*
 * H.264 reference list regression tests. No VA display or GPU required.
 * From the repository root:
 *   cc -I. tests/xpra/codecs/test_libva_h264_refs.c $(pkg-config --cflags --libs libva libva-drm) -o /tmp/test-libva-refs
 *   /tmp/test-libva-refs
 */

#undef NDEBUG
#include <assert.h>

#include "xpra/codecs/libva/va_decode.c"

#define MAX_FRAME_NUM 16

static struct H264Params params;

/* the surface index is used to identify the frames */
static void add(struct H264Refs *refs, int frame_num, int surface, int is_ref, int unmark) {
    struct H264SliceInfo si;
    int msb, offset, poc;
    memset(&si, 0, sizeof(si));
    si.nal_type = 1;
    si.nal_ref_idc = is_ref;
    si.frame_num = frame_num;
    if (unmark) {
        si.adaptive_ref_marking = 1;
        si.unmark_refs[si.unmark_refs_count++] = unmark;
    }
    poc = h264_poc(refs, &params, &si, &msb, &offset);
    update_h264_refs(refs, &params, &si, surface, poc, msb, offset);
}

static void check(const struct H264Refs *refs, const struct H264SliceInfo *si, int count, const int *surfaces) {
    int list[33];
    assert(build_h264_ref_list(refs, si, MAX_FRAME_NUM, list) == count);
    for (int i = 0; i < count; i++)
        assert(refs->frames[list[i]].surface_index == surfaces[i]);
}

int main(void) {
    struct H264Refs refs;
    struct H264SliceInfo si;
    memset(&refs, 0, sizeof(refs));
    init_h264_params(&params);
    params.log2_max_frame_num_minus4 = 0;
    params.pic_order_cnt_type = 2;
    params.max_num_ref_frames = 3;
    memset(&si, 0, sizeof(si));
    si.nal_type = 1;
    si.num_ref_idx_l0_active_minus1 = 2;

    /* no references yet: */
    int list[33];
    assert(build_h264_ref_list(&refs, &si, MAX_FRAME_NUM, list) == 0);

    /* sliding window, across the point where frame_num wraps around: */
    add(&refs, 13, 1, 1, 0);
    add(&refs, 14, 2, 1, 0);
    add(&refs, 15, 3, 1, 0);
    add(&refs, 0, 4, 1, 0);
    si.frame_num = 1;
    check(&refs, &si, 3, (int[]){4, 3, 2});

    /* frames that are not used for reference are not kept: */
    add(&refs, 1, 5, 0, 0);
    check(&refs, &si, 3, (int[]){4, 3, 2});

    /* move the oldest one (PicNum -2) to the front, then back up to PicNum 0: */
    si.ref_mods[0].op = 0;
    si.ref_mods[0].value = 3;
    si.ref_mods_count = 1;
    check(&refs, &si, 3, (int[]){2, 4, 3});
    si.ref_mods[1].op = 1;
    si.ref_mods[1].value = 2;
    si.ref_mods_count = 2;
    check(&refs, &si, 3, (int[]){2, 4, 3});
    /* the same frame twice, as used for weighted prediction: */
    si.ref_mods[0].value = 1;
    si.ref_mods[1].op = 0;
    si.ref_mods[1].value = MAX_FRAME_NUM;
    check(&refs, &si, 3, (int[]){4, 4, 3});
    /* a frame we don't have: */
    si.ref_mods[0].value = 8;
    assert(build_h264_ref_list(&refs, &si, MAX_FRAME_NUM, list) == 0);
    si.ref_mods_count = 0;

    /* unmark PicNum -1 (surface 3), so the sliding window has nothing to remove: */
    add(&refs, 1, 6, 1, 2);
    si.frame_num = 2;
    check(&refs, &si, 3, (int[]){6, 4, 2});
    return 0;
}
