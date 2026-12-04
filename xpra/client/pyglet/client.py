# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import uuid
import signal
from typing import Any
from time import monotonic
from collections.abc import Callable

from pyglet import app, clock

from xpra import __version__
from xpra.common import noop
from xpra.exit_codes import ExitValue
from xpra.net.packet_type import WINDOW_FOCUS, WINDOW_DRAW_ACK
from xpra.net.protocol.factory import get_client_protocol_class
from xpra.net.common import Packet, BACKWARDS_COMPATIBLE
from xpra.util.objects import AtomicInteger
from xpra.log import Logger

log = Logger("client")
netlog = Logger("client", "network")


class scheduled:
    def __init__(self, tid: int, scheduler: "PygletScheduler", fn: Callable, args, kwargs):
        self.tid = tid
        self.scheduler = scheduler
        self.function = fn
        self.args = args
        self.kwargs = kwargs

    def run(self, elapsed: float):
        try:
            log(f"scheduled.run({elapsed}) calling {self.function}{self.args}{self.kwargs}")
            ret = self.function(*self.args, **self.kwargs)
        except Exception:
            log(f"scheduled error calling {self.function}{self.args}{self.kwargs}", exc_info=True)
            ret = False
        if not ret:
            self.scheduler.source_remove(self.tid)


class PygletScheduler:

    def __init__(self):
        self.timer_id = AtomicInteger()
        self.scheduled: dict[int, scheduled] = {}

    def idle_add(self, fn: Callable, *args, **kwargs) -> int:
        return self.timeout_add(0, fn, *args, **kwargs)

    def timeout_add(self, delay: int, fn: Callable, *args, **kwargs) -> int:
        # interval is in seconds:
        interval = delay / 1000
        tid = self.timer_id.increase()
        instance = scheduled(tid, self, fn, args, kwargs)
        self.scheduled[tid] = instance
        log(f"pyglet_clock_scheduler: {instance} in {interval} seconds")
        clock.schedule_interval(instance.run, interval)
        return tid

    def source_remove(self, tid: int) -> None:
        instance = self.scheduled.pop(tid, None)
        log(f"source_remove({tid}) instance={instance}")
        if instance is not None:
            clock.unschedule(instance.run)


class XpraPygletClient:

    def __init__(self):
        self.windows: dict[int, Any] = {}
        self.hello = {}
        self.focused = 0
        self._ordinary_packets = []
        self.protocol = None
        self.have_more = noop

    def run(self) -> int:
        app.run()
        return 0

    def quit(self, exit_code: ExitValue):
        sys.exit(int(exit_code))

    def init(self, opts) -> None:
        """ we don't handle any options yet! """

    def init_ui(self, opts) -> None:
        """ we don't handle any options yet! """

    def load(self):
        """ nothing to do here """

    def cleanup(self) -> None:
        """ client classes must define this method """

    def make_protocol(self, conn):
        protocol_class = get_client_protocol_class(conn.socktype)
        protocol = protocol_class(conn, self.process_packet, self.next_packet, scheduler=PygletScheduler())
        log(f"setup_connection({conn}) {protocol=}")
        protocol.enable_default_encoder()
        protocol.enable_default_compressor()
        self._protocol = protocol
        self.have_more = protocol.source_has_more
        clock.schedule_once(self.send_hello, 1)
        return protocol

    def send_hello(self, elapsed) -> None:
        log(f"send_hello({elapsed})")
        hello = {
            "version": __version__,
            "client_type": "pyglet",
            "rencodeplus": True,
            "session-id": uuid.uuid4().hex,
            "window": {"enabled": True},
            "keyboard": True,
            "pointer": {"double_click": {}},
            "encodings": ("png", "jpeg", "webp"),    # "rgb32", "rgb24"
            "display": {"refresh-rate": 50},
        }
        if BACKWARDS_COMPATIBLE:
            # older servers look for this flag outside the `window` namespace:
            hello["windows"] = True
            hello["mouse"] = True
        self.send("hello", hello)

    def send(self, packet_type: str, *args) -> None:
        packet = (packet_type, *args)
        # data = dumps(packet)
        # header = pack_header(FLAGS_RENCODEPLUS, 0, 0, len(data))
        # bin_packet = header+data
        netlog(f"sent {packet_type!r}: {packet!r}")
        self._ordinary_packets.append(packet)
        self.have_more()

    def next_packet(self) -> tuple[Packet, bool, bool]:
        if not self._ordinary_packets:
            return Packet("none"), True, False
        packet = self._ordinary_packets.pop(0)
        return packet, True, bool(self._ordinary_packets)

    def process_packet(self, _protocol, packet: Packet) -> None:
        packet_type = packet.get_type()
        packet_type_fn_name = packet_type.replace("-", "_")
        meth = getattr(self, f"_process_{packet_type_fn_name}", None)
        if not callable(meth):
            netlog.warn(f"Warning: missing handler for {packet_type!r}")
            netlog("packet=%r", packet)
            return

        def call_handler(_elapsed) -> None:
            # noinspection calling-non-callable
            meth(packet)
        clock.schedule_once(call_handler, 0)

    def _process_hello(self, packet: Packet) -> None:
        self.hello = packet.get_dict(1)
        netlog.info("got hello from %s server" % self.hello.get("version", ""))

    def _process_connection_close(self, packet: Packet):
        log("%s", packet)
        self.quit(0)

    def _process_disconnect(self, packet: Packet) -> None:
        assert BACKWARDS_COMPATIBLE  # legacy packet name
        self._process_connection_close(packet)

    def _process_setting_change(self, packet: Packet) -> None:
        setting = packet.get_str(1)
        netlog.info(f"ignoring setting-change for {setting!r}")

    def _process_startup_complete(self, _packet: Packet) -> None:
        netlog.info("client is connected")

    def _process_encodings(self, packet: Packet) -> None:
        log(f"server encodings: {packet.get_strs(1)}")

    def _process_window_create(self, packet: Packet):
        self.new_window(packet)

    def _process_new_window(self, packet: Packet) -> None:
        assert BACKWARDS_COMPATIBLE  # legacy packet name
        self.new_window(packet)

    def _process_new_override_redirect(self, packet: Packet) -> None:
        assert BACKWARDS_COMPATIBLE  # legacy packet name
        self.new_window(packet, True)

    def new_window(self, packet: Packet, is_or=False) -> None:
        from xpra.client.pyglet.window import ClientWindow
        wid = packet.get_wid()
        x = packet.get_i16(2)
        y = packet.get_i16(3)
        w = packet.get_i16(4)
        h = packet.get_i16(5)
        metadata = packet.get_dict(6)
        if is_or:
            metadata["override-redirect"] = is_or
        window = ClientWindow(self, wid, x, y, w, h, metadata)
        self.windows[wid] = window
        window.show()

    def _process_window_destroy(self, packet: Packet) -> None:
        wid = packet.get_wid()
        if window := self.windows.get(wid):
            window.close()
            del self.windows[wid]

    def _process_lost_window(self, packet: Packet) -> None:
        assert BACKWARDS_COMPATIBLE  # legacy packet name
        self._process_window_destroy(packet)

    def _process_window_initiate_moveresize(self, packet: Packet) -> None:
        log(f"ignoring initiate-moveresize: {packet[1:]}")

    def _process_initiate_moveresize(self, packet: Packet) -> None:
        assert BACKWARDS_COMPATIBLE  # legacy packet name
        self._process_window_initiate_moveresize(packet)

    def _process_window_raise(self, packet: Packet) -> None:
        wid = packet.get_wid()
        if window := self.windows.get(wid):
            if not window.has_toplevel_focus():
                window.present()

    def _process_raise_window(self, packet: Packet) -> None:
        assert BACKWARDS_COMPATIBLE  # legacy packet name
        self._process_window_raise(packet)

    def _process_window_restack(self, packet: Packet) -> None:
        wid = packet.get_wid()
        detail = packet.get_i8(2)
        other_wid = packet.get_wid(3)
        above = int(detail == 0)
        if window := self.windows.get(wid):
            other_window = self.windows.get(other_wid)
            window.restack(other_window, above)

    def _process_restack_window(self, packet: Packet) -> None:
        assert BACKWARDS_COMPATIBLE  # legacy packet name
        self._process_window_restack(packet)

    def _process_draw(self, packet: Packet) -> None:
        assert BACKWARDS_COMPATIBLE  # legacy packet name
        self._process_window_draw(packet)

    def _process_window_draw(self, packet: Packet) -> None:
        wid = packet.get_wid()
        x = packet.get_i16(2)
        y = packet.get_i16(3)
        width = packet.get_i16(4)
        height = packet.get_i16(5)
        coding = packet.get_str(6)
        data = packet.get_buffer(7)
        packet_sequence = packet.get_u64(8)
        rowstride = packet.get_u32(9)
        window = self.windows.get(wid)
        now = monotonic()
        if window:
            message = ""
            window.draw(x, y, width, height, coding, data, rowstride)
            decode_time = max(1, round((monotonic() - now) * 1_000_000))
        else:
            message = f"Warning: window {wid:#x} not found"
            log.warn(message)
            decode_time = -1
        self.send(WINDOW_DRAW_ACK, packet_sequence, wid, width, height, decode_time, message)

    def _process_window_metadata(self, packet: Packet) -> None:
        wid = packet.get_wid()
        metadata = packet.get_dict(2)
        log.info(f"window {wid:#x}: {metadata}")

    def update_focus(self, wid=0) -> None:
        if self.focused == wid:
            return
        self.focused = wid

        def recheck_focus(_elapsed) -> None:
            if self.focused == wid:
                self.send(WINDOW_FOCUS, wid)
        clock.schedule_once(recheck_focus, 0.01)


def make_client() -> XpraPygletClient:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    client = XpraPygletClient()
    return client


def run_client(host: str, port: int) -> int:
    client = make_client()
    client.connect(host, port)
    return client.run()
