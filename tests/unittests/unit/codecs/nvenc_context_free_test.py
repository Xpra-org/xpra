#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
Free the cuda device context while nvenc encoders are still initializing or cleaning up
from their own threads, as happens when a client disconnects:
the context must only be freed once the last encoder has released its resources.
Requires an NVIDIA GPU with NVENC, skipped otherwise.
"""

import unittest
from time import monotonic, sleep

from xpra.util.objects import typedict
from xpra.codecs.constants import TransientCodecException

W, H = 640, 480


def load_nvenc():
    try:
        from xpra.codecs.nvidia.nvenc import encoder
        from xpra.codecs.nvidia.cuda.context import get_device_context
        encoder.init_module({})
        if not get_device_context(typedict()):
            return None
        return encoder
    except Exception:
        return None


nvenc = load_nvenc()


def wait_for(condition, timeout=20) -> bool:
    until = monotonic() + timeout
    while monotonic() < until:
        if condition():
            return True
        sleep(0.01)
    return condition()


@unittest.skipIf(nvenc is None, "NVENC is not available")
class NVENCContextFreeTest(unittest.TestCase):

    def setUp(self):
        from xpra.codecs.nvidia.cuda.context import get_device_context
        self.cdc = get_device_context(typedict())
        self.contexts = nvenc.context_counter.get()

    def tearDown(self):
        self.cdc.free()

    def make_encoder(self):
        encoder = nvenc.Encoder()
        options = typedict({
            "cuda-device-context": self.cdc,
            "dst-formats": ("YUV420P", ),
            "threaded-init": True,
        })
        encoder.init_context("h264", W, H, "BGRX", options)
        return encoder

    def compress(self, encoder) -> None:
        from xpra.codecs.image import ImageWrapper
        pixels = bytes(W * H * 4)
        image = ImageWrapper(0, 0, W, H, pixels, "BGRX", 24, W * 4)
        data, _ = encoder.compress_image(image, typedict({"cuda-device-context": self.cdc}))
        self.assertTrue(data)

    def assert_freed(self) -> None:
        # (the context is created lazily, so it may never have existed if the init was skipped)
        self.assertTrue(wait_for(lambda: self.cdc.users == 0), "the encoder did not release the device context")
        self.assertIsNone(self.cdc.context)
        self.assertEqual(nvenc.context_counter.get(), self.contexts, "an nvenc session was leaked")

    def test_free_waits_for_threaded_clean(self):
        encoder = self.make_encoder()
        self.assertTrue(wait_for(encoder.is_ready), "encoder failed to initialize")
        self.assertEqual(nvenc.context_counter.get(), self.contexts + 1)
        self.compress(encoder)
        # stop `threaded-clean` from acquiring the device lock until `free()` has been called:
        with self.cdc.lock:
            encoder.clean()
            self.cdc.free()
            self.assertIsNotNone(self.cdc.context)
            self.assertEqual(self.cdc.users, 1)
        self.assert_freed()

    def test_free_during_threaded_init(self):
        # clean and free immediately, while the init thread is still running or about to:
        for _ in range(5):
            encoder = self.make_encoder()
            encoder.clean()
            self.cdc.free()
            self.assert_freed()
            from xpra.codecs.nvidia.cuda.context import get_device_context
            self.cdc = get_device_context(typedict())

    def test_free_before_clean(self):
        # hold the init thread back until `free()` has been called:
        with nvenc.device_lock:
            encoder = self.make_encoder()
            self.cdc.free()
            # the encoder is still a user, so the context is not freed yet:
            self.assertEqual(self.cdc.users, 1)
        # the init must not create a context which is being freed:
        self.assertTrue(wait_for(encoder.is_closed), "the encoder should have failed to initialize")
        self.assertFalse(encoder.is_ready())
        encoder.clean()
        self.assert_freed()

    def test_init_module_closes_its_sessions(self):
        # the module init probes each device with a test encoder:
        nvenc.init_module({})
        self.assertEqual(nvenc.context_counter.get(), self.contexts, "the probe leaked an nvenc session")

    def test_no_new_encoder_once_freeing(self):
        self.assertTrue(self.cdc.add_user())
        self.cdc.free()
        with self.assertRaises(TransientCodecException):
            self.make_encoder()
        self.assertEqual(self.cdc.users, 1)
        self.cdc.remove_user()
        self.assertIsNone(self.cdc.context)


if __name__ == "__main__":
    unittest.main()
