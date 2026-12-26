#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
import binascii

from xpra.os_util import hexstr, memoryview_to_bytes
from xpra.codecs import loader
from xpra.codecs.codec_checks import make_test_image
from xpra.codecs.image_wrapper import ImageWrapper


def h2b(s):
    return binascii.unhexlify(s)

def cmpp(p1, p2):
    #compare planes, tolerate a rounding difference of 1
    l = min(len(p1), len(p2))
    for i in range(l):
        v1 = p1[i]
        v2 = p2[i]
        if abs(v2-v1)>1:
            return False
    return True


class Test_CSC_Colorspace(unittest.TestCase):

    def test_yuv420p_to_rgb_odd_dimensions(self):
        csc_mod = loader.load_codec("csc_cython")
        if not csc_mod:
            self.skipTest("csc_cython is not available")
        for width, height in ((2, 2), (3, 3), (5, 4)):
            with self.subTest(size=(width, height)):
                chroma_width = (width+1)//2
                chroma_height = (height+1)//2
                planes = (bytes([128])*(width*height),
                          bytes([128])*(chroma_width*chroma_height),
                          bytes([128])*(chroma_width*chroma_height))
                image = ImageWrapper(0, 0, width, height, planes, "YUV420P", 24,
                                     (width, chroma_width, chroma_width), 1, ImageWrapper.PLANAR_3)
                converter = csc_mod.ColorspaceConverter()
                converter.init_context(width, height, "YUV420P", width, height, "RGBX")
                output = converter.convert_image(image)
                try:
                    self.assertGreaterEqual(len(output.get_pixels()), output.get_rowstride()*height)
                finally:
                    output.free()
                    converter.clean()

    def test_yuv420p_rejects_short_chroma_planes(self):
        csc_mod = loader.load_codec("csc_cython")
        if not csc_mod:
            self.skipTest("csc_cython is not available")
        converter = csc_mod.ColorspaceConverter()
        converter.init_context(4, 4, "YUV420P", 4, 4, "RGBX")
        try:
            for planes, strides in (
                ((bytes(16), bytes(1), bytes(4)), (4, 2, 2)),
                ((bytes(16), bytes(4), bytes(4)), (4, 1, 2)),
            ):
                with self.subTest(strides=strides, chroma_size=len(planes[1])):
                    image = ImageWrapper(0, 0, 4, 4, planes, "YUV420P", 24,
                                         strides, 1, ImageWrapper.PLANAR_3)
                    with self.assertRaises(ValueError):
                        converter.convert_image(image)
        finally:
            converter.clean()

    def test_gbrp10_rejects_one_byte_samples(self):
        csc_mod = loader.load_codec("csc_cython")
        if not csc_mod:
            self.skipTest("csc_cython is not available")
        converter = csc_mod.ColorspaceConverter()
        converter.init_context(2, 2, "GBRP10", 2, 2, "r210")
        image = ImageWrapper(0, 0, 2, 2, (bytes(4), bytes(4), bytes(4)),
                             "GBRP10", 30, (2, 2, 2), 2, ImageWrapper.PLANAR_3)
        try:
            with self.assertRaises(ValueError):
                converter.convert_image(image)
        finally:
            converter.clean()

    def test_r210_to_YUV420P(self):
        csc_mod = loader.load_codec("csc_cython")
        if not csc_mod:
            self.skipTest("csc_cython is not available")
        width = height = 2
        # r210 stores red in bits 20-29 and blue in bits 0-9.
        samples = (
            ("red", 0x3FF00000, (0x4C, 0x55, 0xFF)),
            ("blue", 0x000003FF, (0x1D, 0xFF, 0x6B)),
        )
        for color_name, pixel, expected in samples:
            with self.subTest(color=color_name):
                image = make_test_image("r210", width, height)
                image.set_pixels(pixel.to_bytes(4, sys.byteorder) * width * height)
                converter = csc_mod.ColorspaceConverter()
                converter.init_context(width, height, "r210",
                                       width, height, "YUV420P")
                converted = converter.convert_image(image)
                converter.clean()
                values = tuple(memoryview_to_bytes(plane)[0] for plane in converted.get_pixels())
                self.assertEqual(values, expected)

    def _test_csc(self, mod,
                 width=16, height=16,
                 in_csc="BGRX", out_csc="YUV420P",
                 pixel="00000000", expected=()):
        csc_mod = loader.load_codec(mod)
        if not csc_mod:
            print("%s not found" % mod)
            return
        if in_csc not in csc_mod.get_input_colorspaces():
            raise Exception("%s does not support %s as input" % (mod, in_csc))
        if out_csc not in csc_mod.get_output_colorspaces(in_csc):
            raise Exception("%s does not support %s as output for %s" % (mod, out_csc, in_csc))
        csc = csc_mod.ColorspaceConverter()
        csc.init_context(width, height, in_csc,
                         width, height, out_csc)
        image = make_test_image(in_csc, width, height)
        size = image.get_rowstride()//4*image.get_height()
        bgrx = h2b(pixel)*size
        image.set_pixels(bgrx)
        out_image = csc.convert_image(image)
        csc.clean()
        assert out_image.get_planes()>=len(expected)
        #now verify the value for each plane specified:
        for i, v_str in enumerate(expected):
            plane = out_image.get_pixels()[i]
            #plane_stride = out_image.get_rowstride()[i]
            #assert len(plane)>=plane_stride*out_image.get_height()
            plane_bytes = memoryview_to_bytes(plane)
            v = h2b(v_str)
            if not cmpp(plane_bytes, v):
                raise Exception("%s: plane %s, expected %s but got %s" % (
                    mod, out_csc[i], v_str, hexstr(plane_bytes[:len(v)])))
            #print("%s %s : %s (%i bytes - %s)" % (mod, out_csc[i], hexstr(plane), len(plane), type(plane)))
            #print("%s : %s" % (out_csc[i], hexstr(plane_bytes)))

    def test_BGRX_to_YUV420P(self):
        width = height = 16
        for mod in loader.CSC_CODECS:
            #black:
            self._test_csc(mod, width, height,
                           pixel="00000000", expected=(
                               "00"*width,
                               "80"*(width//2),
                               "80"*(width//2),
                           ))
            #white:
            self._test_csc(mod, width, height,
                           pixel="ffffffff", expected=(
                               "ff"*width,
                               "80"*(width//2),
                               "80"*(width//2),
                               )
                           )
            #blue?
            self._test_csc(mod, width, height,
                           pixel="ff000000", expected=(
                               "1d"*width,
                               "ff"*(width//2),
                               "6b"*(width//2),
                               )
                           )

    def test_libyuv_odd_dimensions(self):
        # video encoders round odd dimensions up when subsampling,
        # so the chroma planes must hold `(height + 1) // 2` rows of `(width + 1) // 2` pixels
        csc_mod = loader.load_codec("csc_libyuv")
        if not csc_mod:
            self.skipTest("csc_libyuv is not available")
        for (sw, sh, dw, dh) in ((641, 481, 641, 481), (641, 481, 321, 241), (800, 603, 533, 401)):
            with self.subTest(src=(sw, sh), dst=(dw, dh)):
                image = make_test_image("BGRX", sw, sh)
                converter = csc_mod.ColorspaceConverter()
                converter.init_context(sw, sh, "BGRX", dw, dh, "YUV420P")
                out = converter.convert_image(image)
                try:
                    for i, stride in enumerate(out.get_rowstride()):
                        width = dw if i == 0 else (dw + 1) // 2
                        rows = dh if i == 0 else (dh + 1) // 2
                        self.assertGreaterEqual(stride, width)
                        self.assertGreaterEqual(memoryview(out.get_pixels()[i]).nbytes, stride * rows)
                finally:
                    out.free()
                    converter.clean()


def main():
    unittest.main()

if __name__ == '__main__':
    main()
