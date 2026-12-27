#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2020 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from unittest.mock import patch

from xpra.net import packet_encoding


class TestPacketEncoding(unittest.TestCase):

    def test_env_log(self):
        packet_encoding.init_all()
        assert packet_encoding.get_packet_encoding_caps()
        assert packet_encoding.get_enabled_encoders()
        for x in packet_encoding.get_enabled_encoders():
            e = packet_encoding.get_encoder(x)
            for packet_data in (
                ["hello", {"foo": 1, "bar": True}],
                # b"foo",
            ):
                assert e
                v, flag = e(packet_data)
                assert v
                if x == "none":
                    # 'none' cannot decode back
                    continue
                try:
                    r = packet_encoding.decode(v, flag)
                    assert r
                except Exception:
                    print("error calling decode(%s, %s) for encoder %s" % (v, flag, x))
                    raise
        # one-shot function:
        packet = ("hello", {})
        assert packet_encoding.pack_one_packet(packet)

    def test_rencodeplus_decoder_limits(self):
        from xpra.net.rencodeplus import rencodeplus
        value = "leaf"
        for _ in range(40):
            value = (value, )
        encoded = rencodeplus.dumps(value)
        with self.assertRaises(ValueError):
            rencodeplus.loads(encoded)
        with self.assertRaises(ValueError):
            rencodeplus.loads(rencodeplus.dumps(("hello", {})) + b"trailing")
        # string lengths that do not fit in a C int, or longer than the data:
        for length in (b"9" * 40, b"4294967296", b"2147483648", b"100"):
            with self.assertRaises(ValueError):
                rencodeplus.loads(length + b"/" + b"x" * 10)

    @unittest.skipUnless(os.path.exists("/proc/self/statm"), "requires /proc")
    def test_rencodeplus_encoder_errors(self):
        from xpra.net.rencodeplus import rencodeplus

        def rss() -> int:
            with open("/proc/self/statm", encoding="latin1") as f:
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")

        # the output buffer must be freed when encoding fails part way through:
        data = b"x" * 1024 * 1024
        for invalid in (object(), 10 ** 70, "\ud800"):
            start = rss()
            for _ in range(64):
                with self.assertRaises((TypeError, ValueError)):
                    rencodeplus.dumps((data, invalid))
            self.assertLess(rss() - start, 32 * len(data), f"memory leak encoding {type(invalid)}")

    def test_yaml_decoder_limits(self):
        import yaml
        with patch("xpra.net.protocol.check.MAX_PACKET_NESTING", 4):
            decoder = packet_encoding.init_yaml().decode
            with self.assertRaises(yaml.YAMLError):
                decoder(b"- - - - - value")

    def test_yaml_values_can_be_sent_using_rencodeplus(self):
        import yaml
        from xpra.net.rencodeplus import rencodeplus
        decoder = packet_encoding.init_yaml().decode
        for value in (0, -1, 2 ** 70, 10 ** 63 - 1, 1 - 10 ** 62, "", "hello", "\u20ac", True, b"\xff"):
            with self.subTest(value=value):
                data = yaml.dump({"key": value}).encode("utf-8")
                decoded = decoder(data)
                self.assertEqual(decoded, {"key": value})
                self.assertEqual(rencodeplus.loads(rencodeplus.dumps(decoded)), decoded)
        for text in ("9" * 64, "-" + "9" * 63, "9" * 80, "0x" + "f" * 80, "1:" * 60 + "1", '"\\ud800"', '"a\\udfffb"'):
            for data in (text, "- " + text, "a: {b: " + text + "}", "? " + text + "\n: 1"):
                with self.subTest(data=data), self.assertRaises(yaml.YAMLError):
                    decoder(data.encode("utf-8"))


def main():
    unittest.main()


if __name__ == '__main__':
    main()
