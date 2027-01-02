#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# ABOUTME: Tests the bitstream header parsers used by the libva decoder.
# ABOUTME: They are compared with ffmpeg's `trace_headers`, which has its own parser.
# ABOUTME: This does not need a GPU, only a C compiler, the libva headers and ffmpeg.

import os
import re
import shlex
import shutil
import struct
import subprocess
import tempfile
import unittest
from functools import cache
from pathlib import Path

# either side of the widths where the number of vp9 tile columns can change:
WIDTHS = (128, 192, 194, 448, 450, 512, 960, 1024, 2048)
VP9_OPTIONS = (
    ("-tile-columns", "6", "-aq-mode", "3"),
    ("-tile-columns", "0", "-tile-rows", "2", "-error-resilient", "1"),
)
H264_OPTIONS = (
    ("-x264-params", "ref=1:cabac=0"),
    ("-x264-params", "ref=3:weightp=2:slices=3"),
    ("-tune", "zerolatency"),
    ("-x264-params", "cqm=jvt"),
)
SOURCE = Path(os.environ.get("XPRA_SOURCE_DIR") or Path(__file__).resolve().parents[4])
C_TESTS = SOURCE / "tests" / "xpra" / "codecs"

TRACE_FIELD = re.compile(r"\] (\d+)\s+(\S+)\s+([01]*)\s+= (-?\d+)$")


def run(*cmd, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=60, **kwargs)


def ffmpeg(*args) -> str:
    proc = run("ffmpeg", "-hide_banner", "-nostdin", "-y", *args)
    stderr = proc.stderr.decode("utf8", "replace")
    if proc.returncode:
        raise RuntimeError(f"ffmpeg {shlex.join(args)} failed: {stderr[-500:]}")
    return stderr


@cache
def get_encoders() -> str:
    if not shutil.which("ffmpeg"):
        return ""
    return run("ffmpeg", "-hide_banner", "-encoders").stdout.decode()


def ivf_packets(data: bytes) -> list[bytes]:
    packets = []
    pos = 32
    while pos < len(data):
        size = struct.unpack_from("<I", data, pos)[0]
        packets.append(data[pos + 12:pos + 12 + size])
        pos += 12 + size
    return packets


def trace_headers(filename: str, first_field: str) -> list[dict[str, int]]:
    """ the headers which contain `first_field`, each header is a dictionary """
    headers: list[dict[str, int]] = []
    current: dict[str, int] = {}
    for line in ffmpeg("-i", filename, "-c", "copy", "-bsf:v", "trace_headers", "-f", "null", "-").splitlines():
        if m := TRACE_FIELD.search(line):
            position, name, bits, value = m.groups()
            if name == "cabac_alignment_one_bit":
                # padding, not part of the header
                continue
            current.setdefault(name, int(value))
            current["end"] = int(position) + len(bits)
            if name == first_field:
                headers.append(current)
        elif "] " in line:
            # the name of the next header
            current = {}
    return headers


class LibvaParserTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.compiler = next((path for cc in ("clang", "cc", "gcc") if (path := shutil.which(cc))), "")
        if not cls.compiler:
            raise unittest.SkipTest("no C compiler")
        try:
            proc = run("pkg-config", "--cflags", "--libs", "libva", "libva-drm")
        except FileNotFoundError:
            raise unittest.SkipTest("pkg-config is missing") from None
        if proc.returncode:
            raise unittest.SkipTest("the libva development files are missing")
        cls.flags = shlex.split(proc.stdout.decode())
        cls.tmpdir = tempfile.mkdtemp(prefix="xpra-libva-")
        cls.addClassCleanup(shutil.rmtree, cls.tmpdir, True)

    def build(self, name: str) -> str:
        exe = os.path.join(self.tmpdir, name)
        if os.path.exists(exe):
            return exe
        base = (self.compiler, "-g", "-Wall", "-Wextra", f"-I{SOURCE}", str(C_TESTS / f"{name}.c"), *self.flags, "-o", exe)
        # not all systems have the sanitizer libraries:
        proc = run(*base, "-fsanitize=address,undefined", "-fno-sanitize-recover=all")
        if proc.returncode:
            print(f"building {name} without the sanitizers")
            proc = run(*base)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", "replace"))
        return exe

    def parse(self, codec: str, width: int, height: int, packets: list[bytes]) -> list[dict[str, int]]:
        data = b"".join(struct.pack("=I", len(packet)) + packet for packet in packets)
        proc = run(self.build("libva_parsers"), codec, str(width), str(height), input=data)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", "replace"))
        return [
            {k: int(v) for k, v in (field.split("=") for field in line.split())}
            for line in proc.stdout.decode().splitlines()
        ]

    def make_stream(self, filename: str, width: int, height: int, *options) -> str:
        encoder = options[1]
        if f" {encoder} " not in get_encoders():
            self.skipTest(f"ffmpeg is missing, or it does not have the {encoder} encoder")
        path = os.path.join(self.tmpdir, filename)
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=10", "-frames:v", "5",
               "-pix_fmt", "yuv420p", "-threads", "2", *options, path)
        return path

    def compare(self, expected: list[dict[str, int]], actual: list[dict[str, int]]) -> None:
        self.assertTrue(expected, "no headers found by ffmpeg")
        self.assertEqual(len(expected), len(actual))
        for i, (ref, parsed) in enumerate(zip(expected, actual)):
            self.assertEqual(ref, {k: parsed.get(k) for k in ref}, f"header {i}")

    def test_c_tests(self):
        for name in ("test_libva_vp9", "test_libva_h264_refs"):
            with self.subTest(name=name):
                proc = run(self.build(name))
                self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", "replace"))

    def test_encoder_quality_level(self):
        proc = run(self.build("test_libva_quality_level"))
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", "replace"))

    def test_vp9(self):
        for width in WIDTHS:
            for options in VP9_OPTIONS:
                with self.subTest(width=width, options=options):
                    path = self.make_stream("vp9.ivf", width, 128, "-c:v", "libvpx-vp9",
                                            "-deadline", "realtime", "-cpu-used", "8", "-lag-in-frames", "0", *options)
                    expected = []
                    for header in trace_headers(path, "frame_type"):
                        ref = {k: header.get(k, 0) for k in (
                            "frame_type", "show_frame", "error_resilient_mode", "base_q_idx",
                            "loop_filter_level", "loop_filter_sharpness", "segmentation_enabled",
                            "tile_cols_log2", "tile_rows_log2", "header_size_in_bytes",
                        )}
                        ref["header_end"] = (header["end"] + 7) // 8
                        if header["frame_type"]:
                            ref["refresh_frame_flags"] = header["refresh_frame_flags"]
                            ref["allow_high_precision_mv"] = header["allow_high_precision_mv"]
                            # VA-API swaps the first two:
                            ref["interpolation_filter"] = 4 if header["is_filter_switchable"] else \
                                (1, 0, 2, 3)[header["raw_interpolation_filter_type"]]
                        expected.append(ref)
                    self.compare(expected, self.parse("vp9", width, 128, ivf_packets(Path(path).read_bytes())))

    def test_h264(self):
        for width in (128, 194, 960):
            for options in H264_OPTIONS:
                with self.subTest(width=width, options=options):
                    path = self.make_stream("h264.h264", width, 128, "-c:v", "libx264", "-bf", "0", *options)
                    # each stream only has one of each parameter set:
                    scaling = {}
                    for flag in ("seq_scaling_matrix_present_flag", "pic_scaling_matrix_present_flag"):
                        headers = trace_headers(path, flag)
                        scaling[flag] = headers[0][flag] if headers else 0
                    self.assertEqual(any(scaling.values()), "cqm=jvt" in options)
                    expected = []
                    for header in trace_headers(path, "first_mb_in_slice"):
                        ref = {k: header.get(k, 0) for k in (
                            "first_mb_in_slice", "slice_type", "frame_num", "slice_pic_order_cnt_lsb",
                            "slice_qp_delta", "disable_deblocking_filter_idc",
                        )}
                        ref["header_bits"] = header["end"]
                        ref.update(scaling)
                        expected.append(ref)
                    # the parser finds the NAL units, so we don't need to split the frames:
                    self.compare(expected, self.parse("h264", width, 128, [Path(path).read_bytes()]))

    def test_vp8(self):
        # `trace_headers` does not show all the vp8 fields, but the sanitizers verify the array accesses
        for partitions in (1, 2, 4, 8):
            with self.subTest(partitions=partitions):
                path = self.make_stream("vp8.ivf", 194, 256, "-c:v", "libvpx", "-deadline", "realtime",
                                        "-lag-in-frames", "0", "-slices", str(partitions))
                headers = self.parse("vp8", 194, 256, ivf_packets(Path(path).read_bytes()))
                self.assertEqual([h.get("partitions") for h in headers], [partitions] * 5)
                self.assertEqual([h.get("key_frame") for h in headers], [1, 0, 0, 0, 0])


def main():
    unittest.main()


if __name__ == '__main__':
    main()
