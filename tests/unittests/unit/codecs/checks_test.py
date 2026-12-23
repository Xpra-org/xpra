#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from xpra.codecs import checks
from xpra.codecs.constants import EncodingNotSupported
from xpra.codecs.image import ImageWrapper


class DecoderModule:

    def __init__(self, encodings):
        self.encodings = tuple(encodings)

    @staticmethod
    def get_type():
        return "test"

    def get_encodings(self):
        return self.encodings

    def get_specs(self):
        return tuple(SimpleNamespace(encoding=encoding, input_colorspace="YUV420P")
                     for encoding in self.encodings)


class CodecChecksTest(unittest.TestCase):

    def test_unsupported_decoder_probes_are_only_logged_as_debug(self):
        decoder_module = DecoderModule(("h264", "vp8", "vp9"))
        with patch.object(checks, "testdecoding", side_effect=EncodingNotSupported("unsupported")), \
                patch.object(checks, "log") as log:
            self.assertEqual(checks.testdecoder(decoder_module, False), ())

        self.assertEqual(log.call_count, 3)
        for encoding in decoder_module.get_encodings():
            log.assert_any_call(f"test: {encoding} decoding failed", exc_info=True)
        log.warn.assert_called_once_with("Warning: all the test decoders have failed! (h264, vp8, vp9)")
        log.error.assert_not_called()

    def test_other_decoder_probe_failures_still_warn(self):
        decoder_module = DecoderModule(("h264", "vp9"))

        def testdecoding(_decoder_module, encoding, _colorspace, _full):
            if encoding == "h264":
                raise RuntimeError("probe failed")

        with patch.object(checks, "testdecoding", side_effect=testdecoding), \
                patch.object(checks, "log") as log:
            self.assertEqual(checks.testdecoder(decoder_module, False), ("vp9",))

        log.warn.assert_called_once_with("test: h264 decoding failed: probe failed")
        log.error.assert_not_called()

    def test_unsupported_frame_is_not_logged_as_an_error(self):
        class Decoder:

            @staticmethod
            def init_context(*_args):
                pass

            @staticmethod
            def decompress_image(*_args):
                raise EncodingNotSupported("unsupported")

            @staticmethod
            def clean():
                pass

        decoder_module = SimpleNamespace(
            Decoder=Decoder,
            get_min_size=lambda _encoding: (1, 1),
            get_type=lambda: "test",
        )
        test_data = {
            "test": {
                "YUV420P": {
                    (2, 2): ((b"data", {}), ),
                },
            },
        }
        with patch.dict(checks.TEST_COMPRESSED_DATA, test_data), \
                patch.object(checks, "log") as log, \
                self.assertRaises(EncodingNotSupported):
            checks.testdecoding(decoder_module, "test", "YUV420P", False)

        log.error.assert_not_called()

    def test_checksum_ignores_the_pixel_layout(self):
        y, u, v = bytes(range(8)), b"\x10\x11", b"\x20\x21"
        yuv420p = ImageWrapper(0, 0, 4, 2, (y, u, v), "YUV420P", 24, (4, 2, 2), planes=ImageWrapper.PLANAR_3)
        # with padding:
        nv12 = ImageWrapper(0, 0, 4, 2, (y[:4] + b"pad!" + y[4:] + b"pad!", b"\x10\x20\x11\x21pad!"),
                            "NV12", 24, (8, 8), planes=ImageWrapper.PLANAR_2)
        wrong = ImageWrapper(0, 0, 4, 2, (y, v, u), "YUV420P", 24, (4, 2, 2), planes=ImageWrapper.PLANAR_3)
        self.assertEqual(checks.yuv420p_checksum(yuv420p), checks.yuv420p_checksum(nv12))
        self.assertNotEqual(checks.yuv420p_checksum(yuv420p), checks.yuv420p_checksum(wrong))
        self.assertEqual(checks.yuv420p_checksum(ImageWrapper(0, 0, 1, 1, (b"BGRX", ), "BGRX", 24, 4)), -1)

    def test_every_checksum_has_a_frame(self):
        for (encoding, cs, size), checksums in checks.VIDEO_CHECKSUMS.items():
            self.assertEqual(len(checks.TEST_COMPRESSED_DATA[encoding][cs][size]), len(checksums))

    def test_incorrect_pixels_are_rejected(self):
        class Decoder:

            @staticmethod
            def init_context(*_args):
                pass

            @staticmethod
            def decompress_image(*_args):
                return checks.make_test_image("YUV420P", 208, 128)

            @staticmethod
            def clean():
                pass

        decoder_module = SimpleNamespace(
            Decoder=Decoder,
            get_min_size=lambda _encoding: (208, 128),
            get_type=lambda: "test",
        )
        with patch.object(checks, "log"), self.assertRaisesRegex(RuntimeError, "incorrect pixels in frame 0"):
            checks.testdecoding(decoder_module, "vp9", "YUV420P", False)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
