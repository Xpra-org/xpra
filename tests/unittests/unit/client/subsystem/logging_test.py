#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from threading import Thread
from types import SimpleNamespace

from xpra.common import noop
from xpra.util.objects import AdHocStruct
from xpra.net.common import Packet
from xpra.client.subsystem import logging
from xpra.net.packet_type import LOGGING_EVENT
from unit.test_util import silence_info
from unit.client.subsystem.clientmixintest_util import ClientMixinTest


class MixinsTest(ClientMixinTest):

    def test_logging(self) -> None:
        from xpra.log import Logger, is_debug_enabled
        for x in ("network", "crypto"):
            if is_debug_enabled(x):
                # remote logging will be disabled,
                # so we have to skip this test
                return
        opts = AdHocStruct()
        opts.remote_logging = "yes"
        with silence_info(logging):
            self._test_mixin_class(logging.LoggingClient, opts, {
                "remote-logging" : {"receive"    : True},
            })
        assert len(self.packets)==0
        logger = Logger("util")
        # Logger construction may emit a "debug enabled for ..." message
        # if the category has XPRA_<CAT>_DEBUG=1 set in the environment,
        # which is the default in tests/unittests/run - discard it:
        self.packets = []
        message = "hello"
        logger.info(message)
        assert len(self.packets)==1
        packet = self.packets[0]
        assert packet[0] == LOGGING_EVENT, "expected %r packet but got %r" % (LOGGING_EVENT, packet[0])
        assert packet[1] == 20, "expected INFO level (20) but got %s" % (packet[1],)
        # data might be using a compressed wrapper:
        data = getattr(packet[2], "data", packet[2]).decode("utf8")
        assert data == message, "expected message '%s' but got '%s'" % (message, data)
        # after cleanup, log messages should not be intercepted:
        self.packets = []
        self.mixin.cleanup()
        with silence_info(logging):
            logger.info("foo")
        assert len(self.packets) == 0

    def test_messages_from_other_threads(self) -> None:
        sent = []

        def log_message(message: str) -> None:
            client.remote_logging_handler(None, 20, message)

        def send(_packet_type: str, _level: int, data, _dtime: int) -> None:
            sent.append(data)
            if data == b"first":
                # this would cause a loop:
                log_message("nested")
                # but messages from other threads must not be lost:
                thread = Thread(target=log_message, args=("other",))
                thread.start()
                thread.join()

        client = logging.LoggingClient(SimpleNamespace(
            send=send, exit_code=None, idle_add=noop, timeout_add=noop, source_remove=noop,
        ))
        log_message("first")
        log_message("last")
        self.assertEqual(sent, [b"first", b"other", b"last"])

    def test_receive_strips_control_characters(self) -> None:
        lines = []
        client = SimpleNamespace(local_logging=noop, do_log=lambda level, line: lines.append((level, line)))
        packet = Packet(LOGGING_EVENT, 20, "line1\x1b[2J\nline2\u202e", 1000)
        logging.LoggingClient._process_event(client, packet)  # pylint: disable=protected-access
        self.assertEqual(lines, [(20, "server: @01.000 line1[2J"), (20, "server: @01.000 line2")])


def main():
    unittest.main()


if __name__ == '__main__':
    main()
