#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from importlib import import_module

from xpra.codecs.constants import CodecStateException
from xpra.util.objects import typedict

WIDTH, HEIGHT = 128, 128


class VideoDecoderStateTest(unittest.TestCase):

    def get_specs(self, name: str):
        try:
            module = import_module(f"xpra.codecs.{name}.decoder")
        except ImportError:
            raise unittest.SkipTest(f"the {name} decoder is not available") from None
        # not all codecs need to be initialized, the hardware ones do:
        if init := getattr(module, "init_module", None):
            try:
                init({})
            except (ImportError, RuntimeError) as e:
                raise unittest.SkipTest(f"the {name} decoder cannot be used: {e}") from None
        if cleanup := getattr(module, "cleanup_module", None):
            self.addCleanup(cleanup)
        specs = module.get_specs()
        if not specs:
            raise unittest.SkipTest(f"the {name} decoder has no specs")
        return specs

    def check(self, name: str, closed=True) -> None:
        spec = self.get_specs(name)[0]
        valid = (spec.encoding, WIDTH, HEIGHT, spec.input_colorspace)
        for args in (
            ("invalid", WIDTH, HEIGHT, spec.input_colorspace),
            (spec.encoding, WIDTH, HEIGHT, "invalid"),
        ):
            decoder = spec.codec_class()
            with self.assertRaisesRegex(CodecStateException, "(encoding|colorspace)"):
                decoder.init_context(*args, typedict())
            decoder.clean()
        decoder = spec.codec_class()
        decoder.init_context(*valid, typedict())
        decoder.clean()
        if closed:
            with self.assertRaisesRegex(CodecStateException, "closed"):
                decoder.decompress_image(b"\0" * 64, typedict())

    def test_vpx(self):
        self.check("vpx")

    def test_openh264(self):
        self.check("openh264")

    def test_de265(self):
        self.check("de265")

    def test_dav1d(self):
        self.check("dav1d")

    def test_aom(self):
        # the aom context is not a pointer, libaom does its own validation
        self.check("aom", closed=False)

    def test_libva(self):
        self.check("libva")

    def test_vpl(self):
        self.check("vpl")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
