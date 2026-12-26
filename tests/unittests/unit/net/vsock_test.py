#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import socket
import unittest


class VSocketTest(unittest.TestCase):

    def test_descriptor_ownership(self):
        try:
            from xpra.net.vsock.vsock import VSocket
        except ImportError as e:
            self.skipTest(str(e))
        left, right = socket.socketpair()
        fd = left.detach()
        try:
            wrapped = VSocket(fd)
            self.assertEqual(wrapped.fileno(), fd)
            wrapped.close()
            with self.assertRaises(OSError):
                os.fstat(fd)
            with self.assertRaises(OSError):
                wrapped.accept()
        finally:
            right.close()


if __name__ == "__main__":
    unittest.main()
