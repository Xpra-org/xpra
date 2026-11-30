#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import patch

from xpra.server.source.encoding import EncodingsConnection
from xpra.util.objects import typedict


class EncodingConnectionTest(unittest.TestCase):

    @staticmethod
    def parse(caps: dict) -> EncodingsConnection:
        source = EncodingsConnection()
        source.init_state()
        source.window_sources = {}
        source.scaling_control = None
        source.default_quality = source.default_min_quality = source.default_speed = source.default_min_speed = -1
        c = typedict(caps)
        source.parse_encoding_caps(c, typedict(c.dictget("encoding")))
        return source

    def test_auto_refresh_delay(self):
        encoding = {"core": ("rgb24", "png", "jpeg"), "rgb_formats": ("BGRX", ), "setting": "auto"}
        self.assertEqual(self.parse({"encoding": encoding}).auto_refresh_delay, 0)
        self.assertEqual(self.parse({"encoding": encoding | {"auto_refresh_delay": 150}}).auto_refresh_delay, 150)
        # the namespaced value takes precedence over the legacy top-level one:
        caps = {"encoding": encoding | {"auto_refresh_delay": 150}, "auto_refresh_delay": 500}
        self.assertEqual(self.parse(caps).auto_refresh_delay, 150)
        legacy = {"encoding": encoding, "auto_refresh_delay": 500}
        with patch("xpra.server.source.encoding.BACKWARDS_COMPATIBLE", True):
            self.assertEqual(self.parse(legacy).auto_refresh_delay, 500)
        with patch("xpra.server.source.encoding.BACKWARDS_COMPATIBLE", False):
            self.assertEqual(self.parse(legacy).auto_refresh_delay, 0)
        # the `encoding-config` packet sent after the handshake does not include it:
        source = self.parse({"encoding": encoding | {"auto_refresh_delay": 150}})
        source.parse_encoding_caps(typedict(), typedict(encoding))
        self.assertEqual(source.auto_refresh_delay, 150)
        # an explicit zero still disables auto-refresh:
        source.parse_encoding_caps(typedict(), typedict(encoding | {"auto_refresh_delay": 0}))
        self.assertEqual(source.auto_refresh_delay, 0)

    def test_rgb_compression(self):
        # ie: the html5 client only supports lz4 pixel compression:
        encoding = {"core": ("rgb24", "png", "jpeg"), "rgb_formats": ("RGB", ), "setting": "auto", "rgb_lz4": True}

        def rgb_options(caps: dict) -> tuple:
            with patch("xpra.server.source.encoding.BACKWARDS_COMPATIBLE", True):
                options = self.parse(caps).encoding_options
            return options.get("rgb_lz4"), options.get("rgb_zstd")
        self.assertEqual(rgb_options({"encoding": encoding}), (True, None))
        # the network compression capabilities are not pixel compression flags,
        # the proxy server replaces the client's network caps with its own,
        # which must not enable zstd pixel compression for the html5 client:
        network = {"lz4": {"": True}, "zstd": {"": True}, "compressors": ("lz4", "zstd")}
        self.assertEqual(rgb_options({"encoding": encoding} | network), (True, None))
        # legacy clients used booleans:
        self.assertEqual(rgb_options({"encoding": {"core": ("rgb24", ), "rgb_formats": ("RGB", )},
                                      "lz4": True, "zstd": False}), (True, False))
        # but those must not override the namespaced values:
        self.assertEqual(rgb_options({"encoding": encoding | {"rgb_zstd": False}, "zstd": True}), (True, False))


if __name__ == "__main__":
    unittest.main()
