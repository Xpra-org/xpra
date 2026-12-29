#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import MagicMock, patch

try:
    from aioquic.h3.events import DataReceived, WebTransportStreamDataReceived
    from xpra.net.quic.webtransport import ServerWebTransportConnection
    HAVE_AIOQUIC = True
except ImportError:
    HAVE_AIOQUIC = False

SESSION = 0
STREAM = 4
HELLO = b"P\0\0\0\0\0\0\5hello"
# a reserved capsule type, a length and a value, like the ones Chrome sends:
GREASE = b"\xc2\x90\xc5\x8a\x1b\x39\x6f\x41\x02PP"


@unittest.skipUnless(HAVE_AIOQUIC, "aioquic not available")
class WebTransportTest(unittest.TestCase):

    def setUp(self):
        self.h3 = MagicMock()
        self.conn = ServerWebTransportConnection(self.h3, {"client": ("127.0.0.1", 9999)}, SESSION, MagicMock(), {})
        self.conn.accepted = True
        patcher = patch("xpra.net.quic.webtransport.get_threaded_loop")
        patcher.start().return_value.call = lambda f: f()
        self.addCleanup(patcher.stop)

    def session_data(self, data: bytes) -> None:
        self.conn.http_event_received(DataReceived(data=data, stream_id=SESSION, stream_ended=False))

    def received(self) -> list[bytes]:
        return [self.conn.read_queue.get_nowait() for _ in range(self.conn.read_queue.qsize())]

    def test_xpra_client(self):
        # the packets use the session stream, and only the first chunk has to start with a packet header:
        for data in (HELLO, b"\xc2more"):
            self.session_data(data)
        assert self.received() == [HELLO, b"\xc2more"]
        self.conn.do_write(self.conn.stream_id, b"reply")
        self.h3.send_data.assert_called_once_with(stream_id=SESSION, data=b"reply", end_stream=False)

    def test_browser(self):
        # capsules can be split anywhere, so the chunks that follow may look like packets:
        for data in (b"", GREASE[:9], GREASE[9:]):
            self.session_data(data)
        assert self.received() == []
        self.conn.http_event_received(WebTransportStreamDataReceived(
            data=HELLO, stream_id=STREAM, stream_ended=False, session_id=SESSION))
        self.session_data(GREASE)
        assert self.received() == [HELLO]
        # the replies are raw bytes on the same stream:
        self.conn.do_write(self.conn.stream_id, b"reply")
        self.h3.quic_connection.send_stream_data.assert_called_once_with(STREAM, b"reply", end_stream=False)
        self.h3.send_data.assert_not_called()

    def test_close(self):
        # end the session, whichever stream the packets are using, and keep the QUIC connection:
        self.conn.stream_id = STREAM
        self.conn.close()
        self.h3.send_data.assert_called_once_with(SESSION, b"", end_stream=True)
        self.conn.transmit.assert_called_once()
        self.h3.quic_connection.close.assert_not_called()
        assert self.received() == [b""]

    def test_close_capsule(self):
        # the capsule's value looks like the start of a close capsule:
        grease = GREASE[:8] + b"\x02\x68\x43"
        close = b"\x68\x43\x04\0\0\0\0"
        for size in (1, 5, 100):
            with self.subTest(size=size):
                self.setUp()
                for i in range(0, len(grease), size):
                    self.session_data(grease[i:i + size])
                assert not self.conn.closed
                for i in range(0, len(close), size):
                    self.session_data(close[i:i + size])
                assert self.conn.closed

    def test_endless_capsule(self):
        self.session_data(GREASE[:8] + b"\xff" * 8)
        for _ in range(100):
            self.session_data(b"\x68\x43\0" * 1000)
        assert not self.conn.closed
        assert self.conn.capsule_header == b""


def main():
    unittest.main()


if __name__ == '__main__':
    main()
