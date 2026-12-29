#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2024 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import math
import sys
import unittest

try:
    import numpy
except ImportError:
    numpy = None

from xpra.util.objects import typedict
from xpra.util.str_fn import hexstr, memoryview_to_bytes, repr_ellipsized
from xpra.codecs import loader
from xpra.codecs.checks import make_test_image, h2b
from xpra.codecs.image import ImageWrapper


def cmpp(p1, p2) -> int:
    # compare planes, tolerate a rounding difference of 1
    size = min(len(p1), len(p2))
    delta = 0
    for i in range(size):
        v1 = p1[i]
        v2 = p2[i]
        delta = max(delta, abs(v2 - v1))
    return delta


def cmpe(info: str, p1, p2, tolerance=2):
    delta = cmpp(p1, p2)
    if delta > tolerance:
        raise ValueError(f"{info} delta={delta}")


def roundtrip_tolerance(mod_out: str, full_range: bool) -> int:
    """
    Maximum per-channel error tolerated for a flat-colour RGB -> YUV -> RGB roundtrip.

    Studio range only uses 220 of the 256 luma values, so the quantization error is scaled
    back up by 256/220 on the way back and we allow twice as much as for full range.

    `csc_libyuv` needs an extra unit in full-range mode: its `ARGBToJ420` and `ARGBToJ444`
    approximate the JPEG luma weights as 77/150/29 over 256 (ie: 0.3008/0.5859/0.1133 instead of
    0.299/0.587/0.114) and truncate the chroma instead of rounding it, so each plane can come out
    one too low. (with libyuv 1922, cyan gives Y=178 U=170 V=0 instead of 178.8, 171.0 and 0.5)
    Those errors then compound on the way back since B = Y + 1.772 * (U - 128),
    which costs us almost 3 on the blue channel.
    Only the encoding side is affected: feeding the correctly rounded YUV values to `J420ToARGB`
    does give us back the exact input pixel.
    """
    if not full_range:
        return 4
    return 3 if mod_out == "csc_libyuv" else 2


def plane_energy(p1, p2, Bpp: int = 1) -> tuple[int, int]:
    # sum of squared signal and squared error (noise), comparing Bpp-byte samples:
    n = min(len(p1), len(p2)) // Bpp
    dtype = numpy.uint8 if Bpp == 1 else numpy.uint16
    a1 = numpy.frombuffer(bytes(p1[:n * Bpp]), dtype=dtype).astype(numpy.int64)
    a2 = numpy.frombuffer(bytes(p2[:n * Bpp]), dtype=dtype).astype(numpy.int64)
    return int((a1 * a1).sum()), int(((a2 - a1) ** 2).sum())


def snr_db(signal: int, noise: int) -> float:
    # signal-to-noise ratio in decibels:
    if noise <= 0:
        return float("inf")
    return 10 * math.log10(signal / noise)


def to_bytes(pixels) -> bytes:
    # coerce pixel data (bytes, memoryview or MemBuf) to bytes via the buffer protocol:
    return memoryview(pixels).tobytes()


def zero_channel(data, index: int, Bpp: int):
    # zero a single channel (ie: the unused 'X' byte) so it is ignored:
    if index < 0:
        return data
    d = bytearray(data)
    for p in range(index, len(d), Bpp):
        d[p] = 0
    return d


def make_textured_rgb(rgb_format: str, w: int, h: int):
    # reuse make_test_image for the geometry, then replace the flat pixels
    # with a deterministic XOR texture (multi-frequency: edges and gradients),
    # so that the lossy RGB->YUV->RGB roundtrip introduces measurable noise:
    image = make_test_image(rgb_format, w, h, ())
    stride = image.get_rowstride()
    xx = numpy.arange(stride, dtype=numpy.int64).reshape(1, stride)
    yy = numpy.arange(h, dtype=numpy.int64).reshape(h, 1)
    image.set_pixels((((xx ^ yy) & 0xFF).astype(numpy.uint8).tobytes(),))
    return image


def mod_check(mod_name: str, in_csc: str, out_csc: str):
    csc_mod = loader.load_codec(mod_name)
    if not csc_mod:
        raise ValueError(f"{mod_name} not found")
    specs = csc_mod.get_specs()
    in_match = tuple(spec for spec in specs if spec.input_colorspace == in_csc)
    if not in_match:
        raise ValueError(f"{mod_name} does not support {in_csc!r} as input for {out_csc!r}")
    out_match = tuple(spec for spec in specs if out_csc not in spec.output_colorspaces)
    if not out_match:
        raise ValueError(f"{mod_name} does not support {out_csc!r} as output for {in_csc!r}")
    return csc_mod


def pstr(pixel_data) -> str:
    bdata = memoryview_to_bytes(pixel_data)
    return repr_ellipsized(hexstr(bdata))


CS_TEST_DATA = {
    "full": (
        ("black", "000000ff", "00", "80", "80"),
        ("white", "ffffffff", "ff", "80", "80"),
        ("green", "00ff00ff", "95", "2c", "15"),
        ("red", "ff0000ff", "1d", "ff", "6b"),
        ("blue", "0000ffff", "4d", "55", "ff"),
        ("cyan", "00ffffff", "e2", "00", "94"),
        ("magenta", "ff00ffff", "6a", "d4", "eb"),
        ("yellow", "ffff00ff", "b2", "ab", "01"),
    ),
    "studio": {
        ("black", "000000ff", "10", "80", "80"),
        ("white", "ffffffff", "eb", "80", "80"),
        ("green", "00ff00ff", "90", "36", "22"),
        ("red", "ff0000ff", "29", "ef", "6e"),
        ("blue", "0000ffff", "52", "5a", "ef"),
        ("cyan", "00ffffff", "d2", "10", "91"),
        ("magenta", "ff00ffff", "6a", "c9", "dd"),
        ("yellow", "ffff00ff", "a9", "a5", "10"),
        ("beige", "f5f5dcff", "dc", "83", "75"),
        ("orange", "ffa500ff", "7c", "bf", "31"),
        ("brown", "a52a2aff", "40", "b5", "77"),
    },
}


class Test_CSC_Colorspace(unittest.TestCase):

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
                pixel_data = pixel.to_bytes(4, sys.byteorder).hex()
                image = make_test_image("r210", width, height, pixel_data)
                converter = csc_mod.Converter()
                converter.init_context(width, height, "r210",
                                       width, height, "YUV420P", typedict())
                converted = converter.convert_image(image)
                converter.clean()
                values = tuple(memoryview_to_bytes(plane)[0] for plane in (converted.get_plane(i) for i in range(converted.get_planes())))
                self.assertEqual(values, expected)

    def _do_test_RGB_to_YUV(self, mod_out: str, mod_in: str,
                            width=16, height=16,
                            color_name="",
                            in_csc="BGRX", out_csc="YUV420P",
                            pixel="00000000", expected=(),
                            options=typedict(), textured=False) -> float:
        csc_mod = mod_check(mod_out, in_csc, out_csc)
        csc_out = csc_mod.Converter()
        csc_out.init_context(width, height, in_csc,
                             width, height, out_csc, options)
        if textured:
            # textured input: a flat colour would roundtrip near-losslessly,
            # so we use a textured image and measure the signal-to-noise ratio:
            in_image = make_textured_rgb(in_csc, width, height)
            in_pixels = to_bytes(in_image.get_plane(0))
        else:
            in_image = make_test_image(in_csc, width, height, pixel)
            in_pixels = h2b(pixel) * width * height
        out_image = csc_out.convert_image(in_image)
        csc_out.clean()
        assert out_image.get_planes() >= len(expected)
        info = f"{in_csc} to {out_csc} {color_name!r} {options}"
        # now verify the value for each plane specified:
        for i, v_str in enumerate(expected):
            plane = out_image.get_plane(i)
            # plane_stride = out_image.get_rowstride()[i]
            # assert len(plane)>=plane_stride*out_image.get_height()
            plane_bytes = memoryview_to_bytes(plane)
            v = h2b(v_str)
            cmpe(f"{mod_out}: {info} plane %s, expected %s but got %s" % (
                out_csc[i], v_str, pstr(plane_bytes[:len(v)])),
                plane_bytes, v)
            # print("%s %s : %s (%i bytes - %s)" % (mod, out_csc[i], hexstr(plane), len(plane), type(plane)))
            # print("%s : %s" % (out_csc[i], hexstr(plane_bytes)))

        # and back again:
        csc_mod = mod_check(mod_in, out_csc, in_csc)
        csc_in = csc_mod.Converter()
        csc_in.init_context(width, height, out_csc,
                            width, height, in_csc, options)
        roundtrip_image = csc_in.convert_image(out_image)
        csc_in.clean()
        roundtrip_pixels = to_bytes(roundtrip_image.get_plane(0))
        if not textured:
            cmpe(f"roundtrip {mod_out}-{mod_in} {info} mismatch, expected %s but got %s" % (
                pstr(in_pixels), pstr(roundtrip_pixels)),
                in_pixels, roundtrip_pixels,
                tolerance=roundtrip_tolerance(mod_out, options.boolget("full-range")))
            return 0.0
        # signal-to-noise ratio of the roundtrip, ignoring the unused 'X' channel:
        xi = in_csc.find("X")
        Bpp = len(in_csc)
        signal, noise = plane_energy(zero_channel(in_pixels, xi, Bpp),
                                     zero_channel(roundtrip_pixels, xi, Bpp))
        return snr_db(signal, noise)

    def _test_RGB_to_YUV(self, mod_out, mod_in, in_csc="BGRX", out_csc="YUV420P", cs_range="full"):
        width = height = 32
        test_data = CS_TEST_DATA[cs_range]
        options = typedict({"full-range": cs_range == "full"})
        for color_name, pixel, Y, U, V in test_data:
            self._do_test_RGB_to_YUV(
                mod_out, mod_in,
                width, height,
                color_name,
                in_csc=in_csc, out_csc=out_csc,
                pixel=pixel, expected=(Y * width, U * (width // 2), V * (width // 2)),
                options=options,
            )

    def do_test_RGB_to_YUV(self, mod_out: str, mod_in: str, rgb_format="BGRX") -> None:
        for cs_range in ("studio", "full"):
            for yuv in ("420", "444"):
                if mod_out == "csc_libyuv" and yuv == "444" and cs_range == "full":
                    csc_mod = loader.load_codec(mod_out)
                    if not csc_mod or not getattr(csc_mod, "has_argb_to_j444", lambda: False)():
                        continue
                self._test_RGB_to_YUV(mod_out, mod_in, rgb_format, f"YUV{yuv}P", cs_range)

    def test_BGRX_to_YUV(self):
        modules = loader.CSC_CODECS
        found = []
        for mod in modules:
            if loader.load_codec(mod):
                found.append(mod)
                self.do_test_RGB_to_YUV(mod, mod, "BGRX")
        if len(found) >= 2:
            self.do_test_RGB_to_YUV(found[0], found[1], "BGRX")
            self.do_test_RGB_to_YUV(found[1], found[0], "BGRX")

    def test_BGRX_to_YUV_snr(self):
        # textured RGB -> YUV -> RGB roundtrip: the conversion is lossy,
        # so instead of verifying exact values we report the signal-to-noise ratio:
        if numpy is None:
            self.skipTest("numpy is required to compute the signal-to-noise ratio")
        modules = [mod for mod in loader.CSC_CODECS if loader.load_codec(mod)]
        results = {}
        for mod in modules:
            for cs_range in ("studio", "full"):
                options = typedict({"full-range": cs_range == "full"})
                for yuv in ("420", "444"):
                    out_csc = f"YUV{yuv}P"
                    if mod == "csc_libyuv" and yuv == "444" and cs_range == "full":
                        csc_mod = loader.load_codec(mod)
                        if not csc_mod or not getattr(csc_mod, "has_argb_to_j444", lambda: False)():
                            continue
                    try:
                        snr = self._do_test_RGB_to_YUV(mod, mod, 256, 256,
                                                       in_csc="BGRX", out_csc=out_csc,
                                                       options=options, textured=True)
                    except ValueError:
                        # this module does not support this colorspace combination:
                        continue
                    results[(mod, out_csc, cs_range)] = snr
        self.assertTrue(results, "no CSC modules exercised")
        print("\nBGRX -> YUV -> BGRX signal-to-noise ratio (textured):")
        for key in sorted(results):
            mod, out_csc, cs_range = key
            snr = results[key]
            value = "lossless" if snr == float("inf") else f"{snr:5.1f} dB"
            print(f"  {f'{mod} BGRX->{out_csc} {cs_range}':40} : {value}")

    def test_csc_cython_invalid_image(self):
        csc = loader.load_codec("csc_cython")
        if not csc:
            self.skipTest("csc_cython is not available")
        for w, h, sizes, strides in (
            (32, 32, (1024, 256, 256), (32, 16, 16)),       # smaller than the converter
            (64, 64, (4096, 10, 1024), (64, 32, 32)),       # the U plane is truncated
            (64, 64, (4096, 1024, 1024), (64, 32, 16)),     # the V rowstride is too small
        ):
            converter = csc.Converter()
            converter.init_context(64, 64, "YUV420P", 64, 64, "BGRX", typedict())
            image = ImageWrapper(0, 0, w, h, tuple(b"\1" * size for size in sizes),
                                 "YUV420P", 24, strides, planes=ImageWrapper.PLANAR_3)
            with self.subTest(sizes=sizes, strides=strides), self.assertRaises(ValueError):
                converter.convert_image(image)

    def test_csc_cython_yuv420p_dimensions(self):
        csc = loader.load_codec("csc_cython")
        if not csc:
            self.skipTest("csc_cython is not available")
        for w, h in ((63, 63), (64, 64), (65, 65), (66, 66), (1, 1), (2, 3)):
            uvw, uvh = (w + 1) // 2, (h + 1) // 2
            image = ImageWrapper(0, 0, w, h, (b"\x80" * (w * h), b"\x80" * (uvw * uvh), b"\x80" * (uvw * uvh)),
                                 "YUV420P", 24, (w, uvw, uvw), planes=ImageWrapper.PLANAR_3)
            converter = csc.Converter()
            converter.init_context(w, h, "YUV420P", w, h, "BGRX", typedict())
            out = converter.convert_image(image)
            stride = out.get_rowstride()
            pixels = memoryview_to_bytes(out.get_plane(0))
            # every pixel is the same grey, including the last row and column:
            expected = pixels[:4] * w
            self.assertEqual(expected[3], 255)
            with self.subTest(width=w, height=h):
                for y in range(h):
                    self.assertEqual(pixels[y * stride:y * stride + w * 4], expected)

    def test_csc_cython_rgb_order(self):
        csc = loader.load_codec("csc_cython")
        if not csc:
            self.skipTest("csc_cython is not available")

        def convert(image: ImageWrapper, out_csc: str) -> ImageWrapper:
            w, h = image.get_width(), image.get_height()
            converter = csc.Converter()
            converter.init_context(w, h, image.get_pixel_format(), w, h, out_csc, typedict())
            return converter.convert_image(image)

        w = h = 2
        # full range BT.601:
        for color, rgb, yuv in (
            ("red", (255, 0, 0), (76, 85, 255)),
            ("blue", (0, 0, 255), (29, 255, 107)),
        ):
            for rgb_format in ("RGB", "RGBX", "BGR", "BGRX"):
                pixel = bytes(dict(zip("RGBX", rgb + (255, )))[c] for c in rgb_format)
                Bpp = len(rgb_format)
                for yuv_format in ("YUV420P", "YUV444P", "YUV420P16"):
                    with self.subTest(color=color, rgb_format=rgb_format, yuv_format=yuv_format):
                        image = ImageWrapper(0, 0, w, h, (pixel * w * h, ), rgb_format, Bpp * 8, w * Bpp, Bpp)
                        out = convert(image, yuv_format)
                        # the 16-bit formats are little endian, just check the most significant byte:
                        msb = int(yuv_format.endswith("16"))
                        values = [memoryview_to_bytes(out.get_plane(i))[msb] for i in range(3)]
                        cmpe(f"{color} {rgb_format} to {yuv_format}: {values}", values, yuv, 1)
                for yuv_format in ("YUV420P", "YUV444P"):
                    if rgb_format not in csc.COLORSPACES[yuv_format]:
                        continue
                    with self.subTest(color=color, yuv_format=yuv_format, rgb_format=rgb_format):
                        out = convert(make_test_image(yuv_format, w, h, yuv), rgb_format)
                        value = memoryview_to_bytes(out.get_plane(0))[:Bpp]
                        cmpe(f"{color} {yuv_format} to {rgb_format}: {value!r}", value, pixel, 2)

    def test_libyuv_downscale_thin_lines(self):
        # 1-pixel lines every 5 pixels must come out as the same grey when downscaling by 5,
        # wherever they fall: a bilinear filter only samples 2x2 source pixels per output pixel,
        # so the lines would either vanish or stay at full intensity depending on their phase
        csc_mod = loader.load_codec("csc_libyuv")
        if not csc_mod:
            self.skipTest("csc_libyuv is not available")
        factor = 5
        width, height = 32 * factor, 8 * factor
        ow, oh = width // factor, height // factor
        grey = 255 // factor
        for vertical in (True, False):
            for phase in range(factor):
                with self.subTest(vertical=vertical, phase=phase):
                    image = make_test_image("BGRX", width, height, ())
                    stride = image.get_rowstride()
                    pixels = bytearray(stride * height)
                    for y in range(height):
                        for x in range(width):
                            if (x if vertical else y) % factor == phase:
                                offset = y * stride + x * 4
                                pixels[offset:offset + 4] = b"\xff" * 4
                    image.set_pixels((bytes(pixels),))
                    converter = csc_mod.Converter()
                    converter.init_context(width, height, "BGRX", ow, oh, "YUV420P",
                                           typedict({"full-range": True}))
                    out = converter.convert_image(image)
                    converter.clean()
                    y_stride = out.get_rowstride()[0]
                    y_plane = memoryview_to_bytes(out.get_plane(0))
                    values = {y_plane[y * y_stride + x] for y in range(oh) for x in range(ow)}
                    self.assertTrue(all(abs(v - grey) <= 3 for v in values),
                                    f"expected Y={grey} everywhere, got {sorted(values)}")

    def test_libyuv_yuyv_to_bgrx(self):
        csc_mod = loader.load_codec("csc_libyuv")
        if not csc_mod:
            self.skipTest("csc_libyuv is not available")
        # Three pixels per row, with a final chroma pair and four padding bytes.
        # Only the second row has a non-neutral U value.
        pixels = bytes.fromhex("10 80 eb 80 80 80 00 80 ff ff ff ff"
                               " 80 ff 80 80 eb 80 00 80 ff ff ff ff")
        for full_range, expected in (
            (True, "101010ff ebebebff 808080ff ff5480ff ff5480ff ebebebff"),
            (False, "000000ff ffffffff 828282ff ff5182ff ff5182ff ffffffff"),
        ):
            with self.subTest(full_range=full_range):
                image = ImageWrapper(0, 0, 3, 2, (pixels,), "YUYV", 16, 12, 2, full_range=full_range)
                converter = csc_mod.Converter()
                converter.init_context(3, 2, "YUYV", 3, 2, "BGRX", typedict())
                out = converter.convert_image(image)
                try:
                    result = to_bytes(out.get_plane(0))
                    self.assertEqual(len(result), 24)
                    cmpe(f"YUYV to BGRX (full-range={full_range})", result, bytes.fromhex(expected))
                finally:
                    out.free()
                    converter.clean()

    def test_libyuv_odd_dimensions(self):
        # video encoders round odd dimensions up when subsampling,
        # so the chroma planes must hold `(height + 1) // 2` rows of `(width + 1) // 2` pixels
        csc_mod = loader.load_codec("csc_libyuv")
        if not csc_mod:
            self.skipTest("csc_libyuv is not available")
        for (sw, sh, dw, dh) in ((641, 481, 641, 481), (641, 481, 321, 241), (800, 603, 533, 401)):
            with self.subTest(src=(sw, sh), dst=(dw, dh)):
                image = make_test_image("BGRX", sw, sh, ())
                converter = csc_mod.Converter()
                converter.init_context(sw, sh, "BGRX", dw, dh, "YUV420P", typedict({"full-range": False}))
                out = converter.convert_image(image)
                try:
                    for i, stride in enumerate(out.get_rowstride()):
                        width = dw if i == 0 else (dw + 1) // 2
                        rows = dh if i == 0 else (dh + 1) // 2
                        self.assertGreaterEqual(stride, width)
                        self.assertGreaterEqual(memoryview(out.get_plane(i)).nbytes, stride * rows)
                finally:
                    out.free()
                    converter.clean()

    def test_libyuv_yuv_to_rgb_channel_order(self):
        # libyuv names formats by word order (its `RGB24` is B,G,R in memory),
        # so check that every packed output puts each channel where its name says,
        # with a colour whose R, G and B values are all different (Y=100, U=90, V=200)
        csc_mod = loader.load_codec("csc_libyuv")
        if not csc_mod:
            self.skipTest("csc_libyuv is not available")
        w, h = 16, 8
        planes = {
            "NV12": ([bytes([100]) * w * h, bytes([90, 200]) * (w // 2) * (h // 2)], [w, w]),
            "YUV420P": ([bytes([100]) * w * h, bytes([90]) * (w // 2) * (h // 2), bytes([200]) * (w // 2) * (h // 2)],
                        [w, w // 2, w // 2]),
        }
        # expected R,G,B for studio and full range:
        expected = {False: (213, 54, 22), True: (201, 61, 33)}
        formats = csc_mod.get_info()["formats"]
        for src_format, (pixels, strides) in planes.items():
            for dst_format in formats[src_format]:
                if not dst_format.startswith(("RGB", "BGR", "XBGR")):
                    continue
                for full_range in (False, True):
                    if dst_format == "XBGR" and full_range:
                        # `I420ToRGBA` has no full-range variant
                        continue
                    with self.subTest(src=src_format, dst=dst_format, full_range=full_range):
                        image = ImageWrapper(0, 0, w, h, list(pixels), src_format, 24, list(strides), 1, len(pixels))
                        image.set_full_range(full_range)
                        converter = csc_mod.Converter()
                        converter.init_context(w, h, src_format, w, h, dst_format, typedict({"full-range": full_range}))
                        out = memoryview_to_bytes(converter.convert_image(image).get_pixels())
                        converter.clean()
                        rgb = tuple(out[dst_format.index(c)] for c in "RGB")
                        cmpe(f"{src_format} to {dst_format} gave R,G,B={rgb}", rgb, expected[full_range], 2)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
