#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import socket
import time
import unittest
from threading import Event, Thread, current_thread, main_thread
from unittest.mock import patch
from collections.abc import Sequence

from xpra.os_util import gi_import
from xpra.util.str_fn import csv
from xpra.util.env import envint, envbool
from xpra.common import noop, SizedBuffer
from xpra.net import compression
from xpra.net.protocol import socket_handler, check
from xpra.net.packet_type import CONNECTION_CLOSE, CONNECTION_LOST, INFO_RESPONSE
from xpra.net.bytestreams import Connection, SocketConnection
from xpra.net.compression import Compressed
from xpra.net.common import Packet, BACKWARDS_COMPATIBLE
from xpra.net.constants import MAX_PACKET_SIZE
from xpra.exit_codes import ExitCode
from xpra.util.objects import typedict
from xpra.log import Logger

from unit.test_util import silence_error

log = socket_handler.log

GLib = gi_import("GLib")  # @UnresolvedImport

TIMEOUT = envint("XPRA_PROTOCOL_TEST_TIMEOUT", 20)
PROFILING = envbool("XPRA_PROTOCOL_PROFILING", False)
SHOW_PERF = envbool("XPRA_SHOW_PERF", False)


class FastMemoryConnection(Connection):
    _counter = 0

    def __init__(self, read_buffers, socktype="tcp"):
        FastMemoryConnection._counter += 1
        self._id = FastMemoryConnection._counter
        self.read_buffers = read_buffers
        self.pos = 0
        self.write_data = []
        Connection.__init__(self, "local", socktype, {})

    def read(self, n) -> SizedBuffer:
        if self.read_buffers is None:
            while self.active:
                time.sleep(0.1)
            return b""
        if not self.read_buffers:
            logger = Logger("network")
            logger("read(%i) EOF", n)
            time.sleep(0.1)
            return b""
        b = self.read_buffers[0]
        if len(b) <= n:
            return self.read_buffers.pop(0)
        self.read_buffers[0] = b[n:]
        time.sleep(0.05)
        return b[:n]

    def write(self, buf, packet_type: str = "") -> int:
        self.write_data.append(buf)
        return len(buf)

    def __repr__(self):
        return f"FastMemoryConnection({self._id})"


def make_profiling_protocol_class(protocol_class):

    class ProfileProtocol(protocol_class):
        def profiling_context(self, basename):
            from pycallgraph import PyCallGraph, Config     #@UnresolvedImport
            from pycallgraph.output import GraphvizOutput   #@UnresolvedImport
            config = Config()
            graphviz = GraphvizOutput(output_file='%s-%i.png' % (basename, time.monotonic()))
            return PyCallGraph(output=graphviz, config=config)

        def write_format_thread_loop(self) -> None:
            with self.profiling_context("%s-format-thread" % protocol_class.TYPE):
                socket_handler.SocketProtocol.write_format_thread_loop(self)

        def do_read_parse_thread_loop(self) -> None:
            with self.profiling_context("%s-read-parse-thread" % protocol_class.TYPE):
                socket_handler.SocketProtocol.do_read_parse_thread_loop(self)

    return ProfileProtocol


class ProtocolTest(unittest.TestCase):
    protocol_class = socket_handler.SocketProtocol

    @classmethod
    def setUpClass(cls):
        unittest.TestCase.setUpClass()
        from xpra.net import packet_encoding
        packet_encoding.init_all()
        compression.init_all()

    def make_memory_protocol(self, data=(b"", ), read_buffer_size=1, hangup_delay=0,
                             process_packet_cb=noop, get_packet_cb=socket_handler.no_packet):
        conn = FastMemoryConnection(data)
        if PROFILING:
            pc = make_profiling_protocol_class(self.protocol_class)
        else:
            pc = self.protocol_class
        p = pc(conn, process_packet_cb, get_packet_cb=get_packet_cb)
        p.read_buffer_size = read_buffer_size
        p.hangup_delay = hangup_delay
        assert p.get_info()
        assert repr(p)
        p.enable_default_compressor()
        p.enable_default_encoder()
        return p

    def test_parse_worker_startup(self) -> None:
        for retire in (None, "close", "steal_connection"):
            with self.subTest(retire=retire):
                proto = self.make_memory_protocol()
                events = []
                with patch.object(proto, "idle_add"), \
                        patch.object(socket_handler, "install_parse_thread_seccomp", side_effect=events.append), \
                        patch.object(proto, "do_read_parse_thread_loop", side_effect=lambda: events.append("parse")):
                    if retire:
                        getattr(proto, retire)()
                    proto._read_parse_thread_loop()
                self.assertEqual(events, [] if retire else ["tcp", "parse"])

    def test_parse_thread_error(self) -> None:
        for error, expected in ((None, ExitCode.OK), (PermissionError("blocked"), ExitCode.INTERNAL_ERROR)):
            with self.subTest(error=error):
                proto = self.make_memory_protocol()
                with patch.object(proto, "idle_add"), silence_error(socket_handler), \
                        patch.object(proto, "do_read_parse_thread_loop", side_effect=error):
                    proto._read_parse_thread_loop()
                self.assertEqual(proto.error, expected)

    def test_close_during_parse_startup(self) -> None:
        proto = self.make_memory_protocol()
        conn = proto._conn
        worker = proto._read_parser_thread

        def close_after_check():
            proto.close()
            return False

        with patch.object(proto, "idle_add") as idle, \
                patch.object(worker, "is_alive", side_effect=close_after_check), \
                patch.object(worker, "start"), \
                patch.object(socket_handler, "prepare_parse_thread_seccomp") as prepare:
            proto.start()
            idle.call_args.args[0]()
        prepare.assert_called_once_with(conn)

    def test_close_from_filtered_thread(self) -> None:
        try:
            from xpra.seccomp import thread_state
        except ImportError:
            self.skipTest("seccomp module is unavailable")
        for filtered in (False, True):
            for cleanup_first in (False, True):
                with self.subTest(filtered=filtered, cleanup_first=cleanup_first):
                    pending = []
                    events = []
                    errors = []

                    def connection_lost(_proto, packet) -> None:
                        self.assertEqual(packet.get_type(), CONNECTION_LOST)
                        self.assertEqual(packet.get_str(1), "closing")
                        self.assertFalse(conn.active)
                        events.append(("connection-lost", current_thread()))

                    proto = self.make_memory_protocol(process_packet_cb=connection_lost)
                    conn = proto._conn
                    close_connection = conn.close

                    def close() -> None:
                        self.assertFalse(thread_state.filtered)
                        close_connection()
                        events.append(("close", current_thread()))

                    def schedule(fn, *args) -> int:
                        pending.append((fn, args))
                        return len(pending)

                    def worker_close() -> None:
                        try:
                            thread_state.filtered = filtered
                            proto.close("closing")
                            proto.close("closing")
                        except Exception as exc:
                            errors.append(exc)

                    worker = Thread(target=worker_close, name="test-parse-close", daemon=True)
                    with patch.object(proto, "idle_add", side_effect=schedule), patch.object(conn, "close", side_effect=close):
                        worker.start()
                        worker.join(5)
                        self.assertFalse(worker.is_alive())
                        self.assertEqual(errors, [])
                        self.assertEqual(conn.active, filtered)
                        self.assertEqual(proto.is_closed(), not filtered)
                        if cleanup_first:
                            # Main-thread cleanup must work even if its loop stops
                            # before the filtered thread's queued close runs.
                            proto.close("closing")
                            self.assertFalse(conn.active)
                        while pending:
                            fn, args = pending.pop(0)
                            fn(*args)
                    self.assertEqual(events, [
                        ("close", main_thread() if filtered else worker),
                        ("connection-lost", main_thread()),
                    ])

    def test_write_error_after_disconnect(self) -> None:
        local, peer = socket.socketpair()
        self.addCleanup(local.close)
        packets = []
        conn = SocketConnection(local, "local", "peer", "test", "socket")
        p = self.protocol_class(conn, lambda _proto, packet: packets.append(packet))
        p.enable_default_encoder()
        peer.sendall(b"".join(p.format_chunks(CONNECTION_CLOSE, p.encode(Packet(CONNECTION_CLOSE, "done")))))
        peer.close()
        with patch.object(p, "idle_add", side_effect=lambda fn, *args: fn(*args)), \
                patch.object(p, "timeout_add"), patch.object(p, "start_write_thread"):
            p.raw_write((b"too late", ))
            p._write_thread_loop()
            p.do_read_parse_thread_loop()
        self.assertEqual([packet.get_type() for packet in packets], [CONNECTION_CLOSE, CONNECTION_LOST])

    def test_flush_completes_once(self) -> None:
        for completion in ("drained", "deadline", "direct-close"):
            with self.subTest(completion=completion):
                proto = self.make_memory_protocol()
                write_lock = proto._write_lock
                conn = proto._conn
                completed = []

                def done() -> None:
                    self.assertFalse(conn.active)
                    self.assertFalse(write_lock.locked())
                    completed.append(True)

                def schedule_idle(fn, *args):
                    fn(*args)

                with patch.object(proto, "raw_write", wraps=proto.raw_write) as raw_write, \
                        patch.object(proto, "start_write_thread"), \
                        patch.object(proto, "idle_add", side_effect=schedule_idle), \
                        patch.object(proto, "timeout_add") as timer, \
                        patch.object(socket_handler, "monotonic", return_value=0) as now:
                    proto.flush_then_close(None, b"final", done)
                    self.assertTrue(write_lock.locked())
                    self.assertEqual(completed, [])
                    timer.assert_called_once()
                    resume = timer.call_args.args[1]
                    if completion == "drained":
                        proto._write_queue.get_nowait()
                        resume()
                        self.assertFalse(proto.is_closed())
                        raw_write.call_args.kwargs["on_written"]()
                        resume = timer.call_args.args[1]
                    elif completion == "deadline":
                        now.return_value = 6
                    else:
                        proto.close()
                        self.assertIsNone(proto._write_lock)
                        self.assertEqual(completed, [True])
                    resume()
                    resume()
                self.assertEqual(completed, [True])
                self.assertTrue(proto.is_closed())

    def test_flush_releases_lock_on_encoding_error(self) -> None:
        proto = self.make_memory_protocol()
        write_lock = proto._write_lock
        completed = []

        def encode(_packet):
            raise ValueError("encoder failed")

        with patch.object(proto, "idle_add"), silence_error(socket_handler):
            proto.flush_then_close(encode, [CONNECTION_CLOSE], lambda: completed.append(True))
        self.assertTrue(proto.is_closed())
        self.assertFalse(write_lock.locked())
        self.assertEqual(completed, [True])

    def test_close_cleans_up_if_authenticator_teardown_raises(self) -> None:
        proto = self.make_memory_protocol()
        conn = proto._conn
        with patch.object(proto, "idle_add") as idle, \
                patch.object(proto, "clean_closed_authenticators", side_effect=ValueError("cleanup failed")):
            with self.assertRaisesRegex(ValueError, "cleanup failed"):
                socket_handler.SocketProtocol.close(proto)
        self.assertFalse(conn.active)
        self.assertTrue(proto._source_has_more.is_set())
        self.assertIsNone(proto._write_queue.get_nowait())
        self.assertEqual(idle.call_args_list[0].args[2].get_type(), CONNECTION_LOST)
        idle.assert_called_with(proto.clean)

    def test_verify_packet(self) -> None:
        verify_packet = check.verify_packet

        def nok(*elements) -> None:
            try:
                packet = Packet(*elements)
            except TypeError:
                pass
            else:
                assert verify_packet(packet) is False, f"packet {packet} should fail verification"

        def ok(*elements) -> None:
            packet = Packet(*elements)
            assert verify_packet(packet) is True, f"packet {packet} should not fail verification"

        # packets are iterable, so this should fail:
        for x in (True, 1, b"hello", {}, None):
            nok(x)
        ok("foo", 1)
        ok("foo", [1,2,3], {1:2})
        with silence_error(socket_handler):
            try:
                saved_verify_error_fn = check.verify_error
                check.verify_error = noop
                nok("no-floats test", 1.1)
                nok("no-None-values", [None], {1:2})
                nok("no-generic-objects", [1,2,3], {object() : 2})
                nok("no-nested-floats", [1,2,3], {1 : 2.2})
            finally:
                check.verify_error = saved_verify_error_fn

    def test_invalid_data(self) -> None:
        self.do_test_invalid_data(b"\0"*1)
        self.do_test_invalid_data(b"P"*8)

    def test_parser_error_debug_logs_full_packet_data(self) -> None:
        proto = self.make_memory_protocol()
        data = memoryview(b"packet prefix" + b"\x00" * 256 + b"packet suffix")
        for report_error in (proto.invalid, proto.gibberish):
            with self.subTest(report_error=report_error.__name__), \
                    patch.object(proto, "idle_add"), patch.object(proto, "timeout_add"), \
                    patch.object(socket_handler, "eventlog") as eventlog:
                eventlog.is_debug_enabled.return_value = False
                report_error("parser detail", data)
                eventlog.assert_not_called()
                eventlog.is_debug_enabled.return_value = True
                report_error("parser detail", data)
                eventlog.assert_called_once()
                self.assertEqual(eventlog.call_args.args[-1], data.hex())

    def do_test_invalid_data(self, data: SizedBuffer) -> None:
        errs = []
        proto = self.make_memory_protocol([data, ])

        def check_failed() -> None:
            if not proto.is_closed():
                errs.append("protocol not closed")
            if proto.input_packetcount > 0:
                errs.append("processed %i packets" % proto.input_packetcount)
            if proto.input_raw_packetcount == 0:
                errs.append("not read any raw packets")
            loop.quit()

        loop = GLib.MainLoop()
        # we use a fake `tcp` connection, so the eof will call close() after 1000+500ms:
        GLib.timeout_add(2500, check_failed)
        GLib.timeout_add(TIMEOUT*1000, loop.quit)
        proto.start()
        loop.run()
        if errs:
            raise RuntimeError(f"test with input data {data!r} failed: %s" % csv(errs))
        log("invalid data test ok for %r", data)

    def test_encoders_and_compressors(self) -> None:
        for encoder in ("rencodeplus", ):
            for compressor in ("lz4", ):
                p = self.make_memory_protocol()
                p.enable_encoder(encoder)
                p.enable_compressor(compressor)
                packet = ("test", 1, 2, 3)
                items = p.encode(packet)
                assert items

    def make_compression_protocol(self, compressors=("lz4", "brotli"), level=1, **kwargs):
        proto = self.make_memory_protocol(**kwargs)
        proto.set_compression_level(level)
        proto.enable_compressor_from_caps(typedict({"compressors": compressors}))
        return proto

    def test_packet_compression_preferences(self) -> None:
        if not compression.use("brotli"):
            self.skipTest("Brotli is not available")
        text = "clipboard contents and notification text " * 100
        options = {"claim": True, "data": {"UTF8_STRING": ("UTF8_STRING", 8, "bytes", text.encode())}}
        packets = (
            Packet("clipboard-data", "CLIPBOARD", options),
            Packet("clipboard-record", "client", "clipboard-data", "CLIPBOARD", options),
            Packet("notification-show", "", 1, "Xpra", 0, "", "Summary", text, 10000, (), (), {}),
            Packet(INFO_RESPONSE, {"details": {"text": text}}),
            Packet("encoding-set", {"encodings": {"description": text}}),
        )
        received = []
        receiver = self.make_memory_protocol(process_packet_cb=lambda _proto, packet: received.append(list(packet)))
        sender = self.make_compression_protocol()
        for packet in packets:
            with self.subTest(packet=packet.get_type()):
                chunks = sender.encode(packet)
                self.assertEqual(len(chunks), 1)
                flags, index, level, data = chunks[0]
                self.assertEqual(index, 0)
                self.assertEqual(compression.get_compression_type(level), "brotli")
                info = socket_handler.PacketReadInfo(flags, level, index, len(data))
                self.assertTrue(receiver.process_payload(socket_handler.ReceiveState(), info, data))
                self.assertEqual(received[-1], list(packet))
        # The preference must not change the default for other packet types.
        self.assertEqual(sender.compressor, "lz4")
        level = sender.encode(Packet("test", {"text": text}))[0][2]
        self.assertEqual(compression.get_compression_type(level), "lz4")

    def test_packet_compression_fallback(self) -> None:
        packet = Packet(INFO_RESPONSE, {"text": "compressible text " * 100})
        sender = self.make_memory_protocol()
        sender.set_compression_level(1)
        sender.enable_compressor("lz4")
        # Before learning the peer's capabilities, no preferred compressor can be used.
        self.assertEqual(compression.get_compression_type(sender.encode(packet)[0][2]), "lz4")
        for compressors, expected in (((), ""), (("lz4",), "lz4")):
            with self.subTest(compressors=compressors):
                sender.enable_compressor_from_caps(typedict({"compressors": compressors}))
                level = sender.encode(packet)[0][2]
                self.assertEqual(compression.get_compression_type(level) if level else "", expected)
        available = {name: codec for name, codec in compression.COMPRESSION.items() if name != "brotli"}
        with patch.dict(compression.COMPRESSION, available, clear=True):
            sender = self.make_compression_protocol()
            self.assertEqual(compression.get_compression_type(sender.encode(packet)[0][2]), "lz4")

    def test_packet_compression_limits(self) -> None:
        for level, text in ((0, "text " * 100), (1, "short")):
            with self.subTest(level=level, size=len(text)):
                sender = self.make_compression_protocol(level=level)
                self.assertEqual(sender.encode(Packet(INFO_RESPONSE, {"text": text}))[0][2], 0)

    def test_packet_compression_skipped(self) -> None:
        # the audio is already compressed by its codec, even large compressible metadata is not re-compressed:
        sender = self.make_compression_protocol()
        metadata = {"text": "compressible metadata " * 100}
        self.assertEqual(sender.encode(Packet("audio-data", "opus", b"", metadata))[0][2], 0)
        self.assertNotEqual(sender.encode(Packet("test", metadata))[0][2], 0)

    def test_packet_compression_does_not_expand_data(self) -> None:
        if not compression.use("brotli"):
            self.skipTest("Brotli is not available")
        sender = self.make_compression_protocol()
        packet = Packet(INFO_RESPONSE, {"text": "test data " * 100})
        raw, flags = sender._encoder(list(packet))

        def expanding_compressor(data, _level):
            return 0x41, bytes(data) + b"larger"

        with patch.object(compression, "get_compressor", return_value=expanding_compressor):
            self.assertEqual(sender.encode(packet), [(flags, 0, 0, raw)])

    def test_packet_compression_state_restore(self) -> None:
        if not compression.use("brotli"):
            self.skipTest("Brotli is not available")
        sender = self.make_compression_protocol()
        restored = self.make_memory_protocol()
        restored.restore_state(sender.save_state())
        packet = Packet(INFO_RESPONSE, {"text": "test data " * 100})
        level = restored.encode(packet)[0][2]
        self.assertEqual(compression.get_compression_type(level), "brotli")

    def test_limits_state_restore(self) -> None:
        # the proxy server accepts the `hello`, then hands the connection over to a proxy instance process:
        accepted = self.make_memory_protocol()
        accepted.lift_initial_limits()
        accepted.enable_encoder("rencodeplus")
        restored = self.make_memory_protocol()
        restored.restore_state(accepted.save_state())
        self.assertEqual(restored.max_packet_size, MAX_PACKET_SIZE)
        self.assertEqual(restored.max_decompressed_size, compression.MAX_DECOMPRESSED_SIZE)
        self.assertTrue(restored.allow_raw_chunks)

    def test_input_packet_statistics(self) -> None:
        from xpra.net.packet_encoding import get_encoder

        proto = self.make_memory_protocol()
        proto.output_stats["test"] = 10
        data, flags = get_encoder("rencodeplus")(("test", 1))
        info = socket_handler.PacketReadInfo(flags, 0, 0, len(data))
        state = socket_handler.ReceiveState()
        self.assertTrue(proto.process_payload(state, info, data))
        self.assertTrue(proto.process_payload(state, info, data))
        self.assertEqual(proto.input_stats["test"], 2)

    def test_local_packet_types_rejected(self) -> None:
        from xpra.net.packet_encoding import get_encoder

        for packet_type in socket_handler.LOCAL_PACKET_TYPES:
            proto = self.make_memory_protocol()
            received = []
            proto._process_packet_cb = lambda _proto, packet: received.append(packet)
            data, flags = get_encoder("rencodeplus")((packet_type, "spoofed", b"data"))
            info = socket_handler.PacketReadInfo(flags, 0, 0, len(data))
            with patch.object(proto, "invalid") as invalid:
                self.assertFalse(proto.process_payload(socket_handler.ReceiveState(), info, data))
            invalid.assert_called_once_with(f"invalid packet type {packet_type!r}", data)
            self.assertEqual(received, [])
            self.assertNotIn(packet_type, proto.input_stats)

    def test_send_now_drops_when_busy_instead_of_raising(self) -> None:
        # `send_now` must not raise (and trip the packet error policy) when a
        # packet source is already active - it drops the packet and warns once:
        proto = self.make_memory_protocol()

        def existing_source():
            return Packet("existing"), True, False
        proto._get_packet_cb = existing_source
        with patch.object(socket_handler, "log") as log:
            self.assertFalse(proto.send_now(Packet("hello", {})))
        # the active packet source is left untouched (the new packet is dropped):
        self.assertIs(proto._get_packet_cb, existing_source)
        self.assertTrue(log.warn.called)

    def test_raw_packet_size_logging(self) -> None:
        proto = self.make_memory_protocol()
        with patch.object(socket_handler, "LOG_RAW_PACKET_SIZE", True):
            self.assertTrue(proto.encode(Packet("test", 1)))

    def test_invalid_raw_packet_index(self) -> None:
        from xpra.net.packet_encoding import get_encoder

        proto = self.make_memory_protocol()
        state = socket_handler.ReceiveState()
        raw_data = b"raw-data"
        raw_info = socket_handler.PacketReadInfo(0, 0, 3, len(raw_data))
        self.assertTrue(proto.process_payload(state, raw_info, raw_data))

        data, flags = get_encoder("rencodeplus")(("test", b""))
        info = socket_handler.PacketReadInfo(flags, 0, 0, len(data))
        with patch.object(proto, "invalid") as invalid:
            self.assertFalse(proto.process_payload(state, info, data))
        invalid.assert_called_once()

    def test_raw_packet_requires_empty_value(self) -> None:
        from xpra.net.packet_encoding import get_encoder

        proto = self.make_memory_protocol()
        raw_data = b"raw-data"
        raw_info = socket_handler.PacketReadInfo(0, 0, 1, len(raw_data))
        for value in (b"already-set", "already-set", 1, True, [1]):
            state = socket_handler.ReceiveState()
            self.assertTrue(proto.process_payload(state, raw_info, raw_data))

            data, flags = get_encoder("rencodeplus")(("test", value))
            info = socket_handler.PacketReadInfo(flags, 0, 0, len(data))
            with patch.object(proto, "invalid") as invalid:
                self.assertFalse(proto.process_payload(state, info, data))
            invalid.assert_called_once_with(
                "raw packet index 1 does not reference an empty packet value", data,
            )

    def test_receive_pending_flush_semantics(self) -> None:
        from xpra.net.packet_encoding import get_encoder
        from xpra.net.protocol.header import FLAGS_FLUSH

        proto = self.make_memory_protocol()
        data, flags = get_encoder("rencodeplus")(("test", 1))
        state = socket_handler.ReceiveState()
        flushed = socket_handler.PacketReadInfo(flags | FLAGS_FLUSH, 0, 0, len(data))
        self.assertTrue(proto.process_payload(state, flushed, data))
        self.assertFalse(proto.receive_pending)

        pending = socket_handler.PacketReadInfo(flags, 0, 0, len(data))
        self.assertTrue(proto.process_payload(state, pending, data))
        self.assertTrue(proto.receive_pending)

    def test_initial_limits(self) -> None:
        from xpra.net.protocol.header import FLAGS_FLUSH, FLAGS_RENCODEPLUS, pack_header
        proto = self.make_memory_protocol()

        initial_limit = min(MAX_PACKET_SIZE, socket_handler.INITIAL_DECOMPRESSED_SIZE)
        if not BACKWARDS_COMPATIBLE:
            # v7 clients running in backwards compatible mode send a bigger `hello`
            initial_limit = min(initial_limit, socket_handler.MODERN_INITIAL_PACKET_SIZE)
        self.assertEqual(proto.max_packet_size, initial_limit)
        self.assertEqual(proto.max_decompressed_size, socket_handler.INITIAL_DECOMPRESSED_SIZE)
        self.assertFalse(proto.allow_raw_chunks)
        header = pack_header(FLAGS_RENCODEPLUS | FLAGS_FLUSH, 0, 0, initial_limit + 1)
        with patch.object(proto, "invalid_header") as invalid_header:
            self.assertIsNone(proto.parse_packet_header(header))
        invalid_header.assert_called_once()

        proto.parse_remote_caps(typedict())
        self.assertEqual(proto.max_packet_size, MAX_PACKET_SIZE)
        self.assertEqual(proto.max_decompressed_size, compression.MAX_DECOMPRESSED_SIZE)
        self.assertTrue(proto.allow_raw_chunks)

    def test_decompressed_size_limit(self) -> None:
        from xpra.net.packet_encoding import get_encoder

        proto = self.make_memory_protocol()
        limit = proto.max_decompressed_size = 64 * 1024
        encoder = get_encoder("rencodeplus")
        algos = [algo for algo in ("lz4", "zstd", "brotli") if algo in compression.COMPRESSION]
        self.assertTrue(algos, "no compressors available")
        for algo in algos:
            for size, valid in ((limit // 2, True), (limit * 2, False)):
                with self.subTest(algo=algo, size=size):
                    data, flags = encoder(("test", b"\0" * size))
                    level, cdata = compression.COMPRESSION[algo].compress(data, 1)
                    self.assertLess(len(cdata), limit // 2)
                    info = socket_handler.PacketReadInfo(flags, level, 0, len(cdata))
                    with patch.object(proto, "gibberish") as gibberish:
                        self.assertEqual(proto.process_payload(socket_handler.ReceiveState(), info, cdata), valid)
                    self.assertEqual(gibberish.called, not valid)

    def test_packet_datagram_fuzzer_compressed_input(self) -> None:
        import runpy
        import sys
        from contextlib import nullcontext
        from types import SimpleNamespace
        from xpra.net import packet_encoding
        from xpra.net.protocol.header import FLAGS_RENCODEPLUS, LZ4_FLAG, pack_header

        def reject(*_args):
            raise ValueError("invalid compressed data")

        source_dir = os.environ.get("XPRA_SOURCE_DIR", os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../..")))
        fuzzer = os.path.join(source_dir, "tests/fuzz/packet_datagram_fuzzer.py")
        codecs = {name: SimpleNamespace(decompress=reject) for name in ("lz4", "brotli", "zstd")}
        atheris = SimpleNamespace(instrument_imports=nullcontext)
        with patch.dict(sys.modules, {"atheris": atheris}), \
                patch.dict(compression.COMPRESSION, codecs), \
                patch.dict(packet_encoding.ENCODERS, {"rencodeplus": SimpleNamespace()}):
            namespace = runpy.run_path(fuzzer, run_name="packet_datagram_fuzzer")
            namespace["TestOneInput"](pack_header(FLAGS_RENCODEPLUS, LZ4_FLAG | 3, 0, 0))

    def test_raw_chunks_not_allowed(self) -> None:
        from xpra.net.protocol.header import FLAGS_RENCODEPLUS, pack_header
        proto = self.make_memory_protocol()
        raw_chunk = pack_header(0, 0, 1, 16)
        main_packet = pack_header(FLAGS_RENCODEPLUS, 0, 0, 16)
        with patch.object(proto, "invalid_header") as invalid_header:
            self.assertIsNone(proto.parse_packet_header(raw_chunk))
            invalid_header.assert_called_once()
            self.assertIsNotNone(proto.parse_packet_header(main_packet))
            invalid_header.assert_called_once()
        proto.lift_initial_limits()
        self.assertIsNotNone(proto.parse_packet_header(raw_chunk))

    def test_info_response_is_a_large_packet(self) -> None:
        self.assertIn(INFO_RESPONSE, self.make_memory_protocol().large_packets)

    def test_read_speed(self) -> None:
        if not SHOW_PERF:
            return
        total_size = 0
        total_elapsed = 0
        n_packets = 0
        for i in range(15, 19):
            n, size, elapsed = self.do_test_read_speed(2**i)
            total_size += size
            total_elapsed += elapsed
            n_packets += n
        print("%-9s incoming packet processing speed:\t%iMB/s" % (
            self.protocol_class.TYPE, total_size/total_elapsed//1024//1024)
        )
        print("%-9s packets parsed per second:\t\t%i" % (
            self.protocol_class.TYPE, n_packets/elapsed)
        )

    def do_test_read_speed(self, pixel_data_size=2**18, N=100) -> None:
        # prepare some packets to parse:
        p = self.make_memory_protocol()
        # use optimal setup:
        p.enable_encoder("rencodeplus")
        p.enable_compressor("lz4")
        # catch network packets before we write them:
        data = []

        def raw_write(_packet_type, items, *_args) -> None:
            for item in items:
                data.append(item)

        p.raw_write = raw_write
        packets = self.make_test_packets(pixel_data_size)
        for packet in packets:
            p._add_packet_to_queue(packet)
        ldata = self.repeat_list(data, N)
        total_size = sum(len(item) for item in ldata)
        # catch parsed packets:
        parsed_packets = []

        def process_packet_cb(_proto, packet: Packet) -> None:
            # log.info("process_packet_cb%s", packet)
            if packet.get_type() == CONNECTION_LOST:
                loop.quit()
            else:
                parsed_packets.append(packet.get_type())

        # run the protocol on this data:
        loop = GLib.MainLoop()
        GLib.timeout_add(TIMEOUT*1000, loop.quit)
        proto = self.make_memory_protocol(ldata, read_buffer_size=65536, process_packet_cb=process_packet_cb)
        start = time.monotonic()
        proto.start()
        loop.run()
        end = time.monotonic()
        assert len(parsed_packets)==N*3, "expected to parse %i packets but got %i" % (N*3, len(parsed_packets))
        elapsed = (end-start)
        log("do_test_read_speed(%i) %iMB in %ims", pixel_data_size, total_size, elapsed*1000)
        return N*len(packets), total_size, elapsed

    def make_test_packets(self, pixel_data_size=2**18) -> Sequence[Packet]:
        pixel_data = os.urandom(pixel_data_size)
        return (
            Packet("test", 1, 2, 3),
            Packet("ping", 100, 200, 300, 0),
            Packet("draw", 100, 100, 640, 480, Compressed("pixel-data", pixel_data), {}),
        )

    def repeat_list(self, items, N=100) -> list:
        #repeat the same pattern N times:
        l = []
        for _ in range(N):
            for item in items:
                assert item
                l.append(item)
        return l

    def test_format_thread_keeps_wakeup_after_packet_read(self) -> None:
        first = Packet("ping", 1, 0, 0, 0)
        second = Packet("ping", 2, 0, 0, 0)
        packets = [first]
        second_sent = Event()

        def get_packet() -> tuple[Packet, bool, bool]:
            packet = packets.pop(0) if packets else Packet("none")
            return packet, True, False

        proto = self.make_memory_protocol(get_packet_cb=get_packet)
        add_packet = proto.add_packet_to_queue

        def publish_while_formatting(packet: Packet, synchronous: bool, more: bool) -> None:
            if packet is first:
                # The source already reported an empty queue. Wake it for the next packet.
                packets.append(second)
                proto.source_has_more()
            add_packet(packet, synchronous, more)
            if packet is second:
                second_sent.set()

        with patch.object(proto, "add_packet_to_queue", side_effect=publish_while_formatting), patch.object(proto, "raw_write"):
            proto.source_has_more()
            format_thread = proto._write_format_thread
            try:
                self.assertTrue(second_sent.wait(2), "the formatter missed the second packet's wakeup")
            finally:
                proto.close()
                format_thread.join(2)

    def test_format_thread(self) -> None:
        packets = self.make_test_packets()
        N = 10 if not SHOW_PERF else 1000
        many = self.repeat_list(packets, N)

        def get_packet_cb() -> tuple[Packet, bool, bool]:
            try:
                packet = many.pop(0)
                return packet, False, True
            except IndexError:
                proto.close()
                return Packet(), False, False

        def process_packet_cb(_proto, packet: Packet):
            if isinstance(packet, (tuple, list)):
                packet = Packet(*packet)
            if packet.get_type() == CONNECTION_LOST:
                GLib.timeout_add(1000, loop.quit)

        proto = self.make_memory_protocol(None, process_packet_cb=process_packet_cb, get_packet_cb=get_packet_cb)
        conn = proto._conn
        loop = GLib.MainLoop()
        GLib.timeout_add(TIMEOUT*1000, loop.quit)
        proto.enable_compressor("lz4")
        proto.enable_encoder("rencodeplus")
        proto.start()
        proto.source_has_more()
        start = time.monotonic()
        loop.run()
        end = time.monotonic()
        assert proto.is_closed()
        log("protocol: %s", socket_handler.SocketProtocol)
        log("%s write-data=%s", conn, len(conn.write_data))
        total_size = sum(len(packet) for packet in conn.write_data)
        elapsed = end-start
        log("bytes=%s, elapsed=%s", total_size, elapsed)
        if SHOW_PERF:
            print("\n")
            print("%-9s format thread:\t\t\t%iMB/s" % (proto.TYPE, int(total_size/elapsed//1024//1024)))
            n_packets = len(packets)*N
            print("%-9s packets formatted per second:\t\t%i" % (proto.TYPE, int(n_packets/elapsed)))
        assert conn.write_data


try:
    from xpra.net.websockets.protocol import ClientWebSocketProtocol, WebSocketProtocol
    from xpra.net.websockets.common import OPCODE
    from xpra.net.websockets.header import close_packet, decode_hybi

    class WebsocketProtocolTest(ProtocolTest):
        protocol_class = WebSocketProtocol

        def test_local_close_waits_for_both_sides(self) -> None:
            for completion in ("peer-first", "write-first", "timeout"):
                with self.subTest(completion=completion):
                    proto = self.make_memory_protocol()
                    conn = proto._conn
                    completed = []

                    def write(buf, _packet_type) -> int:
                        chunk = bytes(buf[:3])
                        conn.write_data.append(chunk)
                        return len(chunk)

                    with patch.object(proto, "idle_add", side_effect=lambda fn, *args: fn(*args)), \
                            patch.object(proto, "timeout_add") as timer, patch.object(proto, "start_write_thread"), \
                            patch.object(conn, "write", side_effect=write):
                        proto.send_disconnect(("done", ), lambda: completed.append(True))
                        if completion == "peer-first":
                            proto.parse_ws_frame(close_packet())
                        self.assertTrue(conn.active)
                        proto._write()
                        if completion in ("write-first", "timeout"):
                            self.assertTrue(conn.active)
                        if completion == "write-first":
                            proto.parse_ws_frame(close_packet())
                        timer.assert_called_once()
                        if completion != "timeout":
                            self.assertFalse(conn.active)
                        timer.call_args.args[1]()
                        self.assertFalse(conn.active)
                    self.assertEqual(completed, [True])
                    wire = b"".join(conn.write_data)
                    opcode, _, consumed, _ = decode_hybi(wire)
                    self.assertEqual(opcode, OPCODE.BINARY)
                    self.assertEqual(wire[consumed:], close_packet())

        def test_peer_close_after_xpra_packet_in_same_read(self) -> None:
            packets = []
            proto = self.make_memory_protocol(read_buffer_size=8192, process_packet_cb=lambda _proto, packet: packets.append(packet))
            conn = proto._conn
            packet = Packet(CONNECTION_CLOSE, "done")
            disconnect = b"".join(proto.format_chunks(CONNECTION_CLOSE, proto.encode(packet)))
            conn.read_buffers = [disconnect + close_packet() + disconnect]
            with patch.object(proto, "idle_add", side_effect=lambda fn, *args: fn(*args)), \
                    patch.object(proto, "timeout_add"), patch.object(proto, "start_write_thread"):
                proto.do_read_parse_thread_loop()
                self.assertEqual([p.get_type() for p in packets], [CONNECTION_CLOSE])
                self.assertTrue(conn.active)
                proto._write()
            self.assertEqual(b"".join(conn.write_data), close_packet())
            self.assertEqual([p.get_type() for p in packets], [CONNECTION_CLOSE, CONNECTION_LOST])

        def test_client_replies_before_delivering_disconnect(self) -> None:
            server = self.make_memory_protocol()
            packet = Packet(CONNECTION_CLOSE, "done")
            data = b"".join(server.format_chunks(CONNECTION_CLOSE, server.encode(packet))) + close_packet()
            conn = FastMemoryConnection([data])
            packets = []
            proto = ClientWebSocketProtocol(conn, lambda _proto, p: packets.append(p))
            proto.enable_default_encoder()
            with patch.object(proto, "idle_add", side_effect=lambda fn, *args: fn(*args)), \
                    patch.object(proto, "timeout_add"), patch.object(proto, "start_write_thread"):
                proto.do_read_parse_thread_loop()
                self.assertEqual(packets, [])
                self.assertTrue(conn.active)
                proto._write()
            wire = b"".join(conn.write_data)
            self.assertTrue(wire[1] & 0x80)
            opcode, _, consumed, _ = decode_hybi(wire)
            self.assertEqual(opcode, OPCODE.CLOSE)
            self.assertEqual(consumed, len(wire))
            self.assertFalse(conn.active)
            self.assertEqual([p.get_type() for p in packets], [CONNECTION_CLOSE, CONNECTION_LOST])
except ImportError as e:
    log.warn("Warning: skipped websocket test")
    log.warn(" %s", e)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
