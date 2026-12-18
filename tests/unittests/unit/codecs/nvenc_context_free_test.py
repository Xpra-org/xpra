#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from threading import Event, Thread
from time import monotonic, sleep

from xpra.codecs.codec_constants import TransientCodecException
from xpra.codecs.image_wrapper import ImageWrapper
from xpra.util import typedict

W, H = 640, 480


def wait_for(condition, timeout=10):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if condition():
            return True
        sleep(0.01)
    return condition()


class NVENCContextFreeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from xpra.codecs.nvidia.nvenc import encoder
            from xpra.codecs.nvidia.cuda_context import get_device_context
            from xpra.codecs.nvidia.nv_util import has_nvidia_hardware
        except ImportError as e:
            raise unittest.SkipTest(f"NVENC is unavailable: {e}") from e
        if not has_nvidia_hardware():
            raise unittest.SkipTest("NVIDIA hardware is unavailable")
        encoder.init_module()
        if "h264" not in encoder.get_encodings():
            raise unittest.SkipTest("NVENC H.264 is unavailable")
        cls.encoder = encoder
        cls.allocate_context = staticmethod(get_device_context)

    def setUp(self):
        self.cdc = self.allocate_context(typedict())
        self.assertIsNotNone(self.cdc)
        self.addCleanup(self.cdc.free)
        self.contexts = self.encoder.context_counter.get()

    def make_encoder(self):
        encoder = self.encoder.Encoder()
        self.addCleanup(encoder.clean)
        encoder.init_context("h264", W, H, "BGRX", typedict({
            "cuda-device-context": self.cdc,
            "dst-formats": ("YUV420P",),
            "threaded-init": True,
        }))
        return encoder

    def assert_freed(self):
        self.assertTrue(wait_for(lambda: not self.cdc), "CUDA device context was not freed")
        self.assertEqual(self.cdc.users, 0)
        self.assertEqual(self.encoder.context_counter.get(), self.contexts, "NVENC session was leaked")

    def test_free_waits_for_encoder_cleanup(self):
        encoder = self.make_encoder()
        self.assertTrue(wait_for(encoder.is_ready), "NVENC encoder failed to initialize")
        self.assertEqual(self.encoder.context_counter.get(), self.contexts + 1)
        image = ImageWrapper(0, 0, W, H, bytes(W * H * 4), "BGRX", 24, W * 4)
        data, _ = encoder.compress_image(image)
        self.assertTrue(data)
        with self.cdc.lock:
            encoder.clean()
            self.cdc.free()
            self.assertIsNotNone(self.cdc.context)
            self.assertEqual(self.cdc.users, 1)
        self.assert_freed()

    def test_free_before_encoder_initializes(self):
        with self.encoder.device_lock:
            encoder = self.make_encoder()
            self.cdc.free()
            self.assertEqual(self.cdc.users, 1)
        self.assertTrue(wait_for(encoder.is_closed), "NVENC encoder did not stop initialization")
        self.assertFalse(encoder.is_ready())
        self.assert_freed()

    def test_closed_encoder_releases_unused_context_without_device_lock(self):
        locked = Event()
        release = Event()

        def lock_context():
            with self.cdc.lock:
                locked.set()
                release.wait(5)

        worker = Thread(target=lock_context, daemon=True)
        worker.start()
        try:
            self.assertTrue(locked.wait(5))
            with self.encoder.device_lock:
                encoder = self.make_encoder()
                encoder.clean()
            self.assertTrue(wait_for(lambda: self.cdc.users == 0, timeout=2))
        finally:
            release.set()
            worker.join(5)
        self.cdc.free()
        self.assert_freed()

    def test_new_encoder_rejected_after_free(self):
        self.cdc.free()
        with self.assertRaises(TransientCodecException):
            self.make_encoder()
        self.assert_freed()

    def test_module_probe_closes_its_sessions(self):
        self.encoder.init_module()
        self.assertEqual(self.encoder.context_counter.get(), self.contexts)


if __name__ == "__main__":
    unittest.main()
