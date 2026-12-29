#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from threading import Thread
from time import monotonic

from xpra.net.common import Packet, BACKWARDS_COMPATIBLE
from xpra.net.packet_type import LOGGING_EVENT
from xpra.util.objects import AdHocStruct
from xpra.server.source.stub import StubClientConnection
from xpra.server.subsystem import logging
from unit.test_util import silence_info
from unit.server.subsystem.servermixintest_util import ServerMixinTest, FakeServerBase


class nostr():
    def __str__(self):
        raise Exception("test format failure")


class InputMixinTest(ServerMixinTest):

    def test_logging(self) -> None:
        opts = AdHocStruct()
        opts.remote_logging = "yes"
        log_messages = []

        def FakeSource():
            s = StubClientConnection()
            s.counter = 0
            return s

        def do_log(level, line):
            log_messages.append((level, line))

        class TestLoggingManager(logging.LoggingManager):
            def __init__(self, server):
                super().__init__(server)
                self.do_log = do_log

        self._test_mixin_class(TestLoggingManager, opts, {}, FakeSource)
        self.handle_packet(Packet(LOGGING_EVENT, 10, "hello", int(monotonic())))
        message = log_messages[0]
        assert message[0] == 10
        assert message[1].endswith("hello")
        # control characters and escape sequences are stripped:
        self.handle_packet(Packet(LOGGING_EVENT, 20, "line1\x1b[2J\nline2\u202e", int(monotonic())))
        self.assertTrue(log_messages[1][1].endswith("line1[2J"))
        self.assertTrue(log_messages[2][1].endswith("line2"))
        self.assertTrue(all(line.isprintable() for _, line in log_messages))
        if BACKWARDS_COMPATIBLE:
            # multi-part messages are a legacy shape:
            # modern clients send a single buffer (see `_process_event`)
            self.handle_packet(Packet(LOGGING_EVENT, 20, ["multi", "messages"], int(monotonic())))
        # limits:
        del log_messages[:]
        self.handle_packet(Packet(LOGGING_EVENT, 20, "\n" * 1000000, int(monotonic())))
        self.assertEqual(len(log_messages), logging.MAX_EVENT_LINES + 1)
        self.assertTrue(log_messages[-1][1].endswith(" more lines)"))
        del log_messages[:]
        self.handle_packet(Packet(LOGGING_EVENT, 20, "x" * 1000000, int(monotonic())))
        self.assertEqual(len(log_messages), 1)
        self.assertLess(len(log_messages[0][1]), logging.MAX_EVENT_SIZE + 100)
        # invalid:
        try:
            self.handle_packet(Packet(LOGGING_EVENT, 20, nostr(), int(monotonic())))
        except TypeError:
            pass
        else:
            raise Exception("invalid type was allowed: %s" % (nostr, ))

    def test_disconnect_stops_capture(self) -> None:
        from xpra import log
        saved = log.global_logging_handler
        server = FakeServerBase()
        # needed when the log messages are not silenced (`XPRA_TEST_DEBUG=1`):
        server.get_server_source = lambda _proto: None
        manager = logging.LoggingManager(server)
        opts = AdHocStruct()
        opts.remote_logging = "send"
        manager.init(opts)
        try:
            with silence_info(logging):
                for proto in ("client1", "client2"):
                    manager._process_control(proto, Packet("logging-control", "start"))
            self.assertNotEqual(log.global_logging_handler, saved)
            manager.cleanup_protocol("client1")
            manager.cleanup_protocol("not-a-logging-client")
            self.assertNotEqual(log.global_logging_handler, saved)
            # the last one disconnects without sending "stop":
            manager.cleanup_protocol("client2")
            self.assertEqual(log.global_logging_handler, saved)
        finally:
            log.set_global_logging_handler(saved)

    def test_messages_from_other_threads(self) -> None:
        sent = []
        server = FakeServerBase()
        manager = logging.LoggingManager(server)
        manager.clients = {"client1": 0}

        def log_message(message: str) -> None:
            manager.remote_logging_handler(None, 20, message)

        def send(_packet_type: str, _level: int, data, _dtime: int) -> None:
            sent.append(data)
            if data == "first":
                # this would cause a loop:
                log_message("nested")
                # but messages from other threads must not be lost:
                thread = Thread(target=log_message, args=("other",))
                thread.start()
                thread.join()

        source = AdHocStruct()
        source.send = send
        server.get_server_source = lambda _proto: source
        log_message("first")
        log_message("last")
        self.assertEqual(sent, ["first", "other", "last"])

    def test_invalid(self) -> None:
        class FakeServer(FakeServerBase):

            @staticmethod
            def get_server_source(_proto):
                return None
        l = logging.LoggingManager(FakeServer())
        opts = AdHocStruct()
        opts.remote_logging = "on"
        l.init(opts)
        l._process_event(None, ())  # pylint: disable=protected-access


def main():
    unittest.main()


if __name__ == '__main__':
    main()
