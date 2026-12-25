#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import shutil
import tempfile
import unittest
from time import monotonic, sleep
from threading import Event, current_thread
from unittest.mock import Mock, patch

from xpra.os_util import POSIX
from xpra.util.io import pollwait
from unit.process_test_util import ProcessTestUtil, log

# the socket path must fit in `sockaddr_un.sun_path`:
MAX_SOCKET_PATH = 100
# the encoder server loads every codec on startup, which can be slow:
START_TIMEOUT = 60
ENCODE_TIMEOUT = 60


class EncoderServerTest(ProcessTestUtil):
    """
    Round-trip test for the `encoder` server mode:
    the `encode` client sends an image to the server and saves the encoded result.
    This is the only coverage for this server mode,
    which failed to start for a while without anything noticing.
    """

    def setUp(self):
        super().setUp()
        if not POSIX:
            self.skipTest("unix domain sockets are only used on posix")
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("python-pillow is required by the encoder server")
            return
        self.tmpdir = tempfile.mkdtemp(prefix="xpra-enc-")
        self.sockpath = os.path.join(self.tmpdir, "e.sock")
        if len(self.sockpath) > MAX_SOCKET_PATH:
            self.skipTest(f"the temporary directory path is too long for a unix socket: {self.tmpdir!r}")
            return
        self.image = os.path.join(self.tmpdir, "input.png")
        Image.new("RGB", (48, 32), (255, 0, 0)).save(self.image)
        self.server = None

    def tearDown(self):
        server = self.server
        self.server = None
        if server and server.poll() is None:
            server.terminate()
            pollwait(server, 10)
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def start_encoder_server(self):
        cmd = self.get_xpra_cmd() + [
            "encoder",
            f"--bind={self.sockpath}",
            f"--socket-dirs={self.tmpdir}",
            "--daemon=no", "--systemd-run=no", "--mdns=no",
        ]
        self.server = self.run_command(cmd, cwd=self.tmpdir)
        start = monotonic()
        while monotonic() - start < START_TIMEOUT:
            if os.path.exists(self.sockpath):
                return
            if self.server.poll() is not None:
                self.show_proc_error(self.server, "the encoder server terminated")
            sleep(0.5)
        self.show_proc_error(self.server, f"no socket {self.sockpath!r} after {START_TIMEOUT} seconds")

    def encode(self, encoding: str) -> str:
        cmd = self.get_xpra_cmd() + [
            "encode", f"socket://{self.sockpath}", self.image,
            f"--encoding={encoding}",
        ]
        client = self.run_command(cmd, cwd=self.tmpdir)
        r = pollwait(client, ENCODE_TIMEOUT)
        if r != 0:
            self.show_proc_error(client, f"the encode client failed to encode as {encoding!r}, returned {r}")
        return os.path.join(self.tmpdir, f"input.{encoding}")

    def test_encode_jpeg(self):
        from PIL import Image
        self.start_encoder_server()
        save_as = self.encode("jpeg")
        assert os.path.exists(save_as), f"the encode client did not save {save_as!r}"
        with Image.open(save_as) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertEqual(img.size, (48, 32))
        # the server must still be running, and able to serve a second client:
        assert self.server.poll() is None, f"the encoder server terminated: {self.server.poll()}"
        log("test_encode_jpeg() saved %r", save_as)


def stop_encode_thread(ss, gate: Event) -> None:
    gate.set()
    if thread := ss.encode_thread:
        # an end of queue marker may already have been posted, one more is harmless:
        ss.queue_encode(None)
        thread.join(10)


class EncoderServerCleanupTest(unittest.TestCase):
    """
    The encoders and the cuda device context are shared with the encode thread,
    so they can only be freed from it - and in that order.
    """

    def test_cleanup_source_order(self):
        from xpra.server.encoder.server import EncoderServer
        from xpra.server.source.client_connection import ClientConnection
        from xpra.server.source.encoding import EncodingsConnection

        events = []

        class FakeCudaContext:
            def free(self) -> None:
                events.append(("cuda context freed", current_thread().name))

        class FakeEncoder:
            def clean(self) -> None:
                events.append(("encoder cleaned", current_thread().name))

        ss = ClientConnection(Mock(), Mock(), Mock())
        ss.init_state()
        ss.uuid = "test-uuid"
        ss.cancel_recalculate_timer = Mock()
        ss.cuda_device_context = FakeCudaContext()
        ss.free_cuda_device_context = EncodingsConnection.free_cuda_device_context.__get__(ss)

        server = EncoderServer.__new__(EncoderServer)
        server.encoders = {ss.uuid: {1: FakeEncoder()}}
        server.get_subsystem = Mock(return_value=None)

        # hold the encode thread up, so that everything below is queued before any of it runs:
        gate = Event()
        ss.call_in_encode_thread(gate.wait)
        # the encode thread is not a daemon: it must be released even if an assertion fails below,
        # or it would keep the test process alive forever
        self.addCleanup(stop_encode_thread, ss, gate)

        server.cleanup_source(ss)
        self.assertEqual(server.encoders, {})
        self.assertEqual(events, [], "the encoders must not be cleaned from the calling thread")

        # `ClientConnectionMuxer.close()`, in mixin cleanup order:
        ss.close_event.set()
        EncodingsConnection.cleanup(ss)
        ss.cleanup()

        gate.set()
        ss.encode_thread.join(10)
        self.assertFalse(ss.encode_thread.is_alive())

        self.assertEqual([name for name, _ in events], ["encoder cleaned", "cuda context freed"])
        for name, thread_name in events:
            self.assertEqual(thread_name, "encode", f"{name!r} did not run in the encode thread")
        self.assertIsNone(ss.cuda_device_context)


class EncoderServerHelloTest(unittest.TestCase):

    def parse_hello(self, caps: dict):
        from xpra.util.objects import typedict
        from xpra.server.encoder.server import EncoderServer
        from xpra.server.source.encoding import EncodingsConnection
        server = EncoderServer.__new__(EncoderServer)
        server.subsystems = {}
        return server.parse_hello(Mock(spec=EncodingsConnection), typedict(caps))

    def test_modern_client(self):
        self.assertFalse(self.parse_hello({"version": "8.0", "protocol-version": (8, 0)}))

    def test_v7_client(self):
        # clients willing to talk to v7 peers may use the legacy packet type names:
        self.assertIn("8.0", self.parse_hello({"version": "8.0", "protocol-version": (7, 0)}))
        # v7 clients expose 5.1 or 6.6:
        self.assertTrue(self.parse_hello({"version": "7.0.1", "protocol-version": (5, 1)}))
        self.assertTrue(self.parse_hello({"version": "7.0.1", "protocol-version": (6, 6)}))
        # peers that don't expose a protocol version are treated as v7:
        self.assertTrue(self.parse_hello({"version": "8.0"}))
        self.assertTrue(self.parse_hello({}))

    def test_advertised_protocol_version(self):
        from xpra.server.core import ServerCore
        from xpra.server.encoder.server import EncoderServer
        from xpra.net.common import MIN_PROTOCOL_VERSION, REMOTE_CODEC_PROTOCOL_VERSION
        self.assertEqual(ServerCore.PROTOCOL_VERSION, MIN_PROTOCOL_VERSION)
        self.assertEqual(EncoderServer.PROTOCOL_VERSION, REMOTE_CODEC_PROTOCOL_VERSION)


class FakeEncoder:
    """
    An encoder which finishes its initialization asynchronously, like nvenc,
    after `ready_after` calls to `is_ready`
    """

    def __init__(self, ready_after=0, closed=False):
        self.ready_after = ready_after
        self.closed = closed
        self.checks = 0

    def init_context(self, *_args) -> None:
        pass

    def is_closed(self) -> bool:
        return self.closed

    def is_ready(self) -> bool:
        self.checks += 1
        return self.checks > self.ready_after

    def get_info(self) -> dict:
        return {"type": "fake"}


class EncoderContextResponseTest(unittest.TestCase):
    """
    The client must not be told that the encoder is ready until it really is.
    """

    def request_context(self, encoder, timeout=10):
        from xpra.net.common import Packet
        from xpra.server.encoder import server as encoder_server
        server = encoder_server.EncoderServer.__new__(encoder_server.EncoderServer)
        server.encoders = {}
        ss = Mock(uuid="test-uuid")
        sent = []
        ss.send = lambda *packet: sent.append(packet)
        timers = []
        packet = Packet("context-request", 1, "fake", "h264", 640, 480, "BGRX", {})
        with patch.object(encoder_server, "_make_video_encoder", return_value=encoder), \
             patch.object(encoder_server, "add_device_context"), \
             patch.object(encoder_server, "CONTEXT_READY_TIMEOUT", timeout), \
             patch.object(encoder_server.GLib, "timeout_add", side_effect=lambda _delay, fn: timers.append(fn)):
            server.do_process_context_request(ss, packet)
            # run the timer until it stops itself:
            while timers:
                if not timers[0]():
                    timers.pop(0)
        self.assertEqual(server.encoders, {"test-uuid": {1: encoder}})
        return sent

    def test_ready(self):
        sent = self.request_context(FakeEncoder())
        self.assertEqual(sent, [("context-response", 1, True, "", {"type": "fake"})])

    def test_threaded_init(self):
        encoder = FakeEncoder(ready_after=3)
        sent = self.request_context(encoder)
        self.assertEqual(sent, [("context-response", 1, True, "", {"type": "fake"})])
        self.assertEqual(encoder.checks, 4)

    def test_init_failure(self):
        sent = self.request_context(FakeEncoder(closed=True))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][:3], ("context-response", 1, False))

    def test_timeout(self):
        sent = self.request_context(FakeEncoder(ready_after=1000), timeout=-1)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][:4], ("context-response", 1, False, "initialization timeout"))


class EncoderServerValidationTest(unittest.TestCase):
    """
    `do_process_encode` receives attacker-controlled dimensions, rowstride and pixel format:
    a malicious `encode` packet must be rejected before it can make a codec allocate
    a huge buffer (DoS), see `tests/xpra/clients/oom-client.py`.
    """

    def process_encode(self, pixel_format, raw_data, width, height, rowstride, options=None):
        from xpra.net.common import Packet
        from xpra.server.encoder import server as encoder_server
        server = encoder_server.EncoderServer.__new__(encoder_server.EncoderServer)
        ss = Mock(encoding="png", default_encoding_options={}, mmap_supported=False, mmap_read_area=None)
        sent = []
        ss.send_async = lambda *packet: sent.append(packet)
        packet = Packet("encode", "rgb", pixel_format, raw_data, width, height, rowstride, options or {}, {})
        # `network` is a read-only property on the server, stand in a mock for it:
        network = Mock()
        with patch.object(encoder_server.EncoderServer, "network", network):
            server.do_process_encode(ss, Mock(), packet)
        return network.disconnect_client.called, sent

    def assert_rejected(self, **kwargs):
        disconnected, sent = self.process_encode(**kwargs)
        self.assertTrue(disconnected, f"packet should have been rejected: {kwargs}")
        self.assertEqual(sent, [], "a rejected encode request must not send a response")

    def test_oversized_dimensions_rejected(self):
        # a 16 byte buffer claiming to be a 65535x65535 image:
        self.assert_rejected(pixel_format="BGRX", raw_data=b"\0" * 16,
                             width=65535, height=65535, rowstride=65535 * 4)

    def test_rowstride_overflow_rejected(self):
        # buffer large enough for the pixels, but a huge rowstride:
        self.assert_rejected(pixel_format="BGRX", raw_data=b"\0" * 64,
                             width=2, height=2, rowstride=2 ** 31)

    def test_short_buffer_rejected(self):
        # rowstride and dimensions are sane, but the buffer is too small:
        self.assert_rejected(pixel_format="BGRX", raw_data=b"\0" * 4,
                             width=64, height=64, rowstride=64 * 4)

    def test_unknown_pixel_format_rejected(self):
        self.assert_rejected(pixel_format="bogus", raw_data=b"\0" * 16,
                             width=2, height=2, rowstride=8)

    def test_oversized_scaling_rejected(self):
        # a valid 2x2 image, but the request asks to scale it up to 50000 pixels wide:
        self.assert_rejected(pixel_format="BGRX", raw_data=b"\0" * 16,
                             width=2, height=2, rowstride=8, options={"scaled-width": 50000})

    def test_buffer_errors_rejected(self):
        # the exceptions raised by `PyObject_GetBuffer`:
        for error in (TypeError, BufferError):
            encode = Mock(side_effect=error("bad buffer"))
            with self.subTest(error=error.__name__), \
                 patch.multiple("xpra.codecs.pillow.encoder", encode=encode, get_encodings=lambda: ("png", )):
                self.assert_rejected(pixel_format="BGRX", raw_data=b"\0" * 16,
                                     width=2, height=2, rowstride=8)
                encode.assert_called_once()


class EncoderContextPixelsTest(unittest.TestCase):

    def setUp(self):
        from xpra.server.encoder.server import EncoderServer
        self.server = EncoderServer.__new__(EncoderServer)
        self.source = Mock(uuid="test", allocate_cuda_device_context=Mock(return_value=None))
        self.encoder = Mock()
        self.encoder.get_encoding.return_value = "h264"
        self.encoder.get_width.return_value = self.encoder.get_height.return_value = 2
        self.encoder.compress_image.return_value = b"encoded", {}
        self.server.encoders = {"test": {1: self.encoder}}

    def compress(self, planes, pixels, **send_options):
        from xpra.net.common import Packet
        metadata = {
            "x": 0, "y": 0, "width": 2, "height": 2, "depth": 24, "planes": planes,
            "pixel_format": "YUV420P" if planes else "BGRX",
            "rowstride": (2, 1, 1) if planes else 8,
        }
        self.server.do_process_context_compress(self.source, Packet("context-compress", 1, metadata, pixels, {}, send_options))
        return self.encoder.compress_image.call_args.args[0].pixels

    def test_inline_pixels(self):
        packed = memoryview(b"\0" * 16)
        self.assertEqual(self.compress(0, packed), (packed,))
        planar = (b"\0" * 4, b"\0", b"\0")
        self.assertEqual(self.compress(3, planar), planar)

    def test_rejects_wrong_pixel_shape(self):
        for planes, pixels in ((0, (b"",)), (3, b""), (3, [b""] * 2), (3, [0] * 3)):
            with self.subTest(planes=planes, pixels=pixels), self.assertRaises((TypeError, ValueError)):
                self.compress(planes, pixels)
        self.encoder.compress_image.assert_not_called()

    def test_mmap_planar_pixels(self):
        planes = [memoryview(b"\0" * size) for size in (4, 1, 1)]
        free = Mock()
        self.source.mmap_read_area.mmap_read.side_effect = [(plane, free) for plane in planes]
        self.assertEqual(self.compress(3, b"", chunks=(((0, 4),), ((4, 1),), ((5, 1),))), planes)
        self.assertEqual(free.call_count, len(planes))


def main():
    unittest.main()


if __name__ == '__main__':
    main()
