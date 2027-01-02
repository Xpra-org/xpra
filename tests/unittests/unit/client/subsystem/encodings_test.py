#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from xpra.common import noop
from xpra.util.objects import AdHocStruct
from xpra.client.subsystem import encoding
from xpra.client.gui.window import backing
from unit.test_util import silence_error
from unit.client.subsystem.clientmixintest_util import ClientMixinTest


class EncodingClientTest(ClientMixinTest):

    def test_encoding(self):
        opts = AdHocStruct()
        opts.encoding = ""
        opts.encodings = ["rgb", "png", "jpeg"]
        opts.quality = 1
        opts.min_quality = 20
        opts.speed = 0
        opts.min_speed = 20
        opts.video_scaling = "no"
        opts.video_decoders = []
        opts.csc_modules = []
        opts.video_encoders = []
        opts.auto_refresh_delay = 0.15
        m = self._test_mixin_class(encoding.Encodings, opts, {
            "encodings": ["rgb"],
            "encodings.core": ["rgb32", "rgb24", "png"],
            "encodings.problematic": [],
            "encoding": "",
        })
        for compat in (True, False):
            with patch("xpra.client.subsystem.encoding.BACKWARDS_COMPATIBLE", compat):
                caps = m.get_caps()
            self.assertEqual(caps["encoding"]["auto_refresh_delay"], 150)
            self.assertEqual(caps.get("auto_refresh_delay"), 150 if compat else None)
        m.set_encoding("auto")
        expected = "encoding-set"
        self.assertEqual(self.packets[-1], (expected, "auto"))

        def f(fn, err):
            try:
                fn()
            except Exception:
                pass
            else:
                raise Exception(err)

        def set_invalid_encoding():
            m.set_encoding("invalid")

        f(set_invalid_encoding, "should not be able to set encoding 'invalid'")
        # this will trigger a warning when the test loaded the jpeg decoder:
        if "jpeg" in m.get_encodings():
            with silence_error(encoding):
                m.set_encoding("jpeg")
        # quality:
        for q in (-1, 0, 1, 99, 100):
            m.quality = q
            m.send_quality()
            expected = ("encoding-options", {"quality": q})
            self.assertEqual(self.packets[-1], expected)
        for q in (-2, 101):
            m.quality = q
            f(m.send_quality, "should not be able to send invalid quality %i" % q)
        # min-quality:
        for q in (-1, 0, 1, 99, 100):
            m.min_quality = q
            m.send_min_quality()
            expected = ("encoding-options", {"min-quality": q})
            self.assertEqual(self.packets[-1], expected)
        for q in (-2, 101):
            m.min_quality = q
            f(m.send_min_quality, "should not be able to send invalid min-quality %i" % q)
        # speed:
        for s in (-1, 0, 1, 99, 100):
            m.speed = s
            m.send_speed()
            expected = ("encoding-options", {"speed": s})
            self.assertEqual(self.packets[-1], expected)
        for s in (-2, 101):
            m.speed = s
            f(m.send_speed, "should not be able to send invalid speed %i" % s)
        # min-speed:
        for s in (-1, 0, 1, 99, 100):
            m.min_speed = s
            m.send_min_speed()
            expected = ("encoding-options", {"min-speed": s})
            self.assertEqual(self.packets[-1], expected)
        for s in (-2, 101):
            m.min_speed = s
            f(m.send_min_speed, "should not be able to send invalid min-speed %i" % s)

    def test_missing_video_decoders_warning(self):
        def get_warnings(video_decoders=("all", ), encodings=("h264", "png"), decodings=()) -> int:
            client = encoding.Encodings()
            client.allowed_encodings = encodings
            client.video_decoders = video_decoders
            helper = SimpleNamespace(set_modules=lambda **kwargs: None, init=noop, get_decodings=lambda: decodings)
            with patch.object(encoding, "load_codec"), \
                 patch.object(encoding, "getVideoHelper", return_value=helper), \
                 patch.object(encoding, "log") as log:
                client.do_load_all_codecs()
            return log.warn.call_count

        self.assertGreater(get_warnings(), 0)
        self.assertGreater(get_warnings(video_decoders=("vpx", )), 0)
        self.assertEqual(get_warnings(decodings=("h264", )), 0)
        # video is not enabled:
        self.assertEqual(get_warnings(video_decoders=("none", )), 0)
        self.assertEqual(get_warnings(video_decoders=()), 0)
        self.assertEqual(get_warnings(encodings=("png", "jpeg", "rgb24")), 0)

    def test_windows_created_before_the_codecs_are_loaded(self):
        decoders = {"YUV420P": ["decoder"]}
        helper = AdHocStruct()
        helper.get_csc_inputs = helper.get_decodings = lambda: ()
        helper.get_decoder_specs = lambda _encoding: decoders
        usable = []
        self.send = lambda *_args: usable.append(dict(backing.VIDEO_DECODERS))
        with (
            patch.object(backing, "getVideoHelper", return_value=helper),
            patch.object(backing, "_loaded_video", False),
            patch.dict(backing.VIDEO_DECODERS, clear=True),
        ):
            # every window does this when it is created:
            backing.load_video()
            self.assertFalse(backing.VIDEO_DECODERS)
            helper.get_decodings = lambda: ("h264", )
            encoding.Encodings(self).send_encoding_config()
        # the server only starts using video when it receives this packet:
        self.assertEqual([{"h264": decoders}], usable)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
