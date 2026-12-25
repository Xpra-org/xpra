#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import errno
import unittest

try:
    from xpra.codecs.v4l2.virtual import VirtualWebcam
except ImportError:
    VirtualWebcam = None


@unittest.skipIf(VirtualWebcam is None, "the v4l2 module is not available")
class V4L2Test(unittest.TestCase):

    def test_not_a_video_device(self) -> None:
        webcam = VirtualWebcam()
        self.addCleanup(webcam.clean)
        with self.assertRaisesRegex(OSError, "VIDIOC_QUERYCAP ioctl failed: .*/dev/null") as cm:
            webcam.init_context(64, 48, 64, "YUV420P", "/dev/null")
        self.assertEqual(cm.exception.errno, errno.ENOTTY)


def main() -> None:
    unittest.main()


if __name__ == "__main__":
    main()
