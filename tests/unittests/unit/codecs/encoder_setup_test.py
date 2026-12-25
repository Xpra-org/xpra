#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.codecs import loader
from xpra.codecs.checks import make_test_image
from xpra.codecs.constants import CodecStateException
from xpra.util.objects import typedict


class EncoderSetupTest(unittest.TestCase):
    """
    The callers fall back to another codec when they catch a `RuntimeError` or `ValueError`,
    any other exception type would prevent that.
    """

    def test_x264_open_failure(self) -> None:
        enc_mod = loader.load_codec("enc_x264")
        if not enc_mod:
            self.skipTest("no x264 encoder")
        encoder = enc_mod.Encoder()
        with self.assertRaises(CodecStateException):
            encoder.init_context("h264", 0, 0, "YUV420P", typedict())
        encoder.clean()

    def test_video_encoders(self) -> None:
        for name, args, no_scaling in (
            ("enc_x264", ("h264", "YUV420P"), True),
            ("enc_openh264", ("h264", "YUV420P"), True),
            ("enc_vpx", ("vp8", "YUV420P"), True),
            ("enc_libva", ("h264", "NV12"), True),
            ("enc_vpl", ("h264", "NV12"), True),
            ("enc_jpeg", ("jpeg", "BGRX"), True),
            ("enc_webp", ("webp", "BGRX"), False),
        ):
            enc_mod = loader.load_codec(name)
            if not enc_mod:
                continue
            encoding, src_format = args
            invalid = [
                ("invalid", src_format, {}, "encoding 'invalid'"),
                (encoding, "invalid", {}, "source format 'invalid'"),
            ]
            if no_scaling:
                invalid += [
                    (encoding, src_format, {"scaled-width": 32}, "scaling from 64x64 to 32x64"),
                    (encoding, src_format, {"scaled-height": 32}, "scaling from 64x64 to 64x32"),
                ]
            for enc, fmt, options, message in invalid:
                with self.subTest(encoder=name, encoding=enc, src_format=fmt, options=options):
                    encoder = enc_mod.Encoder()
                    with self.assertRaisesRegex(CodecStateException, message):
                        encoder.init_context(enc, 64, 64, fmt, typedict(options))
                    encoder.clean()

    def test_closed(self) -> None:
        image = make_test_image("YUV420P", 64, 64)
        for name, encoding in (("enc_x264", "h264"), ("enc_openh264", "h264"), ("enc_vpx", "vp8")):
            enc_mod = loader.load_codec(name)
            if not enc_mod:
                continue
            with self.subTest(encoder=name):
                encoder = enc_mod.Encoder()
                encoder.init_context(encoding, 64, 64, "YUV420P", typedict())
                encoder.clean()
                with self.assertRaisesRegex(CodecStateException, "encoder is closed"):
                    encoder.compress_image(image, typedict())

    def test_picture_encoders(self) -> None:
        image = make_test_image("BGRX", 64, 64)
        for name in ("enc_jpeg", "enc_webp", "enc_avif", "enc_jph"):
            enc_mod = loader.load_codec(name)
            if not enc_mod:
                continue
            with self.subTest(encoder=name), self.assertRaisesRegex(CodecStateException, "encoding 'invalid'"):
                enc_mod.encode("invalid", image, typedict())

    def test_converters(self) -> None:
        for name, src_format, dst_format in (
            ("csc_cython", "r210", "BGR48"),
            ("csc_libyuv", "YUYV", "BGRX"),
            ("filter_pillow", "BGRX", "BGRX"),
        ):
            csc_mod = loader.load_codec(name)
            if not csc_mod:
                continue
            with self.subTest(converter=name):
                converter = getattr(csc_mod, "Converter", None) or csc_mod.Filter
                with self.assertRaisesRegex(CodecStateException, "scaling from 64x64 to 32x32"):
                    converter().init_context(64, 64, src_format, 32, 32, dst_format, typedict())
        if csc_mod := loader.load_codec("csc_cython"):
            for args in ((64, 64, "invalid", 64, 64, "BGRX"), (64, 64, "BGRX", 64, 64, "invalid")):
                with self.assertRaisesRegex(CodecStateException, "format 'invalid'"):
                    csc_mod.Converter().init_context(*args, typedict())


def main():
    unittest.main()


if __name__ == "__main__":
    main()
