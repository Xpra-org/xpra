#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# ABOUTME: Compares the pixels from every available video decoder.
# ABOUTME: The codec self tests only verify that we get an image of the right size,
# ABOUTME: so a decoder that parses the headers incorrectly can pass them.
#
# Decoding is exactly specified for these encodings: all the decoders must produce
# the same output for the same stream, there is no tolerance.
# The hardware decoders are only tested on systems that have them, ie:
#   XPRA_TEST_CODECS=dec_libva PYTHONPATH=. python3 unit/codecs/video_decoder_match_test.py

import os
import unittest
from random import Random

from xpra.codecs import loader
from xpra.codecs.constants import EncodingNotSupported
from xpra.codecs.image import ImageWrapper
from xpra.util.objects import typedict

TEST_CODECS = tuple(x for x in os.environ.get("XPRA_TEST_CODECS", "").split(",") if x.startswith("dec_"))

# the software decoders we trust:
REFERENCE = {
    "vp8": "dec_vpx",
    "vp9": "dec_vpx",
    "h264": "dec_openh264",
}
# more than the number of surfaces or references that a decoder may cycle through,
# and enough for the h264 frame number to wrap around:
FRAMES = 36
# either side of the widths where the number of vp9 tile columns can change, and some unaligned ones:
SIZES = ((128, 128), (192, 128), (194, 128), (358, 256), (450, 128), (512, 128), (1024, 128))
# the speed selects the x264 preset, which changes the number of reference frames:
STREAMS = (
    ("enc_vpx", "vp8", 50),
    ("enc_vpx", "vp9", 50),
    ("enc_x264", "h264", 0),
    ("enc_x264", "h264", 50),
    ("enc_x264", "h264", 100),
    ("enc_openh264", "h264", 50),
)


def load_module(name: str):
    loader.RUN_SELF_TESTS = False
    loader.load_codec(name)
    module = loader.get_codec(name)
    if not module:
        return None
    if init_module := getattr(module, "init_module", None):
        try:
            init_module({})
        except Exception as e:
            print(f"{name} is not available: {e}")
            return None
    return module


def make_frames(width: int, height: int) -> list[tuple[bytes, bytes, bytes]]:
    """
    scroll through two different documents, switching between them
    so that the encoders have a reason to use the older reference frames
    """
    rng = Random(0x5EED)
    rows = height + FRAMES * 4
    documents = []
    for _ in range(2):
        planes = []
        for w, h, cell in ((width, rows, 8), (width // 2, rows // 2, 4), (width // 2, rows // 2, 4)):
            plane = []
            while len(plane) < h:
                line = b"".join(bytes((rng.choice((16, 60, 128, 200, 235)), )) * cell for _ in range(w // cell + 1))[:w]
                plane += [line] * rng.randint(1, cell)
            planes.append(plane)
        documents.append(planes)
    frames = []
    for i in range(FRAMES):
        y, u, v = documents[(i // 5) % 2]
        offset = i * 4
        frames.append((
            b"".join(y[offset:offset + height]),
            b"".join(u[offset // 2:(offset + height) // 2]),
            b"".join(v[offset // 2:(offset + height) // 2]),
        ))
    return frames


def encode(module, encoding: str, width: int, height: int, speed: int) -> list[tuple[bytes, dict]]:
    options = {"speed": speed, "quality": 60, "dst-formats": ("YUV420P", )}
    encoder = module.Encoder()
    encoder.init_context(encoding, width, height, "YUV420P", typedict(options))
    packets = []
    try:
        for planes in make_frames(width, height):
            image = ImageWrapper(0, 0, width, height, planes, "YUV420P", 24,
                                 (width, width // 2, width // 2), planes=ImageWrapper.PLANAR_3)
            data, client_options = encoder.compress_image(image, typedict(options))
            packets.append((bytes(data), dict(client_options)))
    finally:
        encoder.clean()
    return packets


def crop(plane, stride: int, width: int, height: int) -> bytes:
    data = bytes(plane)
    return b"".join(data[y * stride:y * stride + width] for y in range(height))


def get_yuv420p(image, width: int, height: int) -> tuple[bytes, bytes, bytes]:
    pixel_format = image.get_pixel_format()
    pixels = tuple(image.get_plane(i) for i in range(image.get_planes()))
    strides = image.get_rowstride()
    y = crop(pixels[0], strides[0], width, height)
    if pixel_format == "NV12":
        uv = crop(pixels[1], strides[1], width, height // 2)
        return y, uv[::2], uv[1::2]
    if pixel_format == "YUV420P":
        u, v = (crop(pixels[i], strides[i], width // 2, height // 2) for i in (1, 2))
        return y, u, v
    raise unittest.SkipTest(f"cannot compare {pixel_format} pixels")


def decode(module, encoding: str, width: int, height: int, packets) -> list[tuple[bytes, bytes, bytes]]:
    decoder = module.Decoder()
    decoder.init_context(encoding, width, height, "YUV420P", typedict())
    frames = []
    try:
        for i, (data, options) in enumerate(packets):
            image = decoder.decompress_image(data, typedict(options))
            if not image:
                raise RuntimeError(f"no image for frame {i}")
            try:
                frames.append(get_yuv420p(image, width, height))
            finally:
                image.free()
    finally:
        decoder.clean()
    return frames


def supports(module, encoding: str, width: int, height: int) -> bool:
    return any(
        spec.min_w <= width <= spec.max_w and spec.min_h <= height <= spec.max_h
        for spec in module.get_specs()
        if (spec.encoding, spec.input_colorspace) == (encoding, "YUV420P")
    )


class VideoDecoderMatchTest(unittest.TestCase):

    def test_decoders_match(self):
        names = TEST_CODECS or loader.DECODER_VIDEO_CODECS
        decoders = {name: module for name in names if (module := load_module(name))}
        compared = set()
        for encoder_name, encoding, speed in STREAMS:
            reference_name = REFERENCE[encoding]
            encoder = load_module(encoder_name)
            reference = load_module(reference_name)
            if not encoder or not reference:
                print(f"cannot test {encoder_name} {encoding}: missing the encoder or {reference_name}")
                continue
            for width, height in SIZES:
                candidates = {name: module for name, module in decoders.items()
                              if name != reference_name and supports(module, encoding, width, height)}
                packets = encode(encoder, encoding, width, height, speed)
                expected = decode(reference, encoding, width, height, packets)
                self.assertEqual(len(expected), FRAMES)
                for name, module in candidates.items():
                    with self.subTest(decoder=name, encoder=encoder_name, encoding=encoding, speed=speed,
                                      size=f"{width}x{height}"):
                        try:
                            frames = decode(module, encoding, width, height, packets)
                        except EncodingNotSupported as e:
                            self.fail(f"{name} rejected a stream it claims to support: {e}")
                        wrong = [i for i in range(FRAMES) if frames[i] != expected[i]]
                        self.assertFalse(wrong, f"{len(wrong)} of {FRAMES} frames differ from {reference_name}: {wrong}")
                        compared.add((name, encoding))
        if not compared:
            self.skipTest("no decoders to compare")
        print(f"compared: {sorted(compared)}")


def main():
    unittest.main()


if __name__ == '__main__':
    main()
