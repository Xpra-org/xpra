#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest

from xpra.os_util import LINUX

CID_LOCAL = 1


def count_fds() -> int:
    return len(os.listdir("/proc/self/fd"))


@unittest.skipUnless(LINUX, "vsock is only available on Linux")
class VsockTest(unittest.TestCase):

    def setUp(self):
        try:
            from xpra.net.vsock import vsock
        except ImportError as e:
            self.skipTest(f"no vsock module: {e}")
        self.vsock = vsock

    def listen(self):
        # find a free port:
        for port in range(45000, 45100):
            try:
                listener = self.vsock.bind_vsocket(cid=self.vsock.CID_ANY, port=port)
            except OSError:
                continue
            listener.listen(5)
            return listener, port
        self.skipTest("unable to create a vsock listener")

    def connect(self, port: int):
        try:
            return self.vsock.connect_vsocket(cid=CID_LOCAL, port=port)
        except OSError as e:
            self.skipTest(f"no vsock loopback: {e}")

    def test_close(self) -> None:
        fds = count_fds()
        listener, port = self.listen()
        client = self.connect(port)
        server, _ = listener.accept()
        client.sendall(b"hello")
        self.assertEqual(server.recv(16), b"hello")
        # the peer must see that we have closed the connection:
        server.close()
        client.settimeout(5)
        self.assertEqual(client.recv(16), b"")
        client.close()
        listener.close()
        with self.assertRaises(OSError):
            listener.accept()
        self.assertEqual(count_fds(), fds)

    def test_invalid_arguments(self) -> None:
        for fn in (self.vsock.bind_vsocket, self.vsock.connect_vsocket):
            for port in (0, 65536):
                with self.assertRaisesRegex(ValueError, f"invalid vsock port {port}"):
                    fn(port=port)
            with self.assertRaisesRegex(ValueError, "invalid vsock socket type 99"):
                fn(sock_type=99, port=1000)

    def test_errors(self) -> None:
        listener, port = self.listen()
        fds = count_fds()
        with self.assertRaisesRegex(OSError, f"failed to bind to vsock .*:{port}: "):
            self.vsock.bind_vsocket(cid=self.vsock.CID_ANY, port=port)
        listener.close()
        with self.assertRaisesRegex(OSError, f"failed to connect to vsock 1:{port}: "):
            self.vsock.connect_vsocket(cid=CID_LOCAL, port=port)
        self.assertEqual(count_fds(), fds - 1)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
