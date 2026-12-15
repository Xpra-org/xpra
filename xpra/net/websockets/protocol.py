# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import struct
from collections.abc import Callable

from xpra.common import SizedBuffer
from xpra.net.websockets.mask import hybi_mask
from xpra.net.websockets.header import (
    encode_hybi_header, decode_hybi_header, decode_hybi, close_packet, MAX_CONTROL_FRAME_SIZE,
)
from xpra.net.websockets.common import OPCODE, OPCODE_STR
from xpra.net.common import Packet
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.util.env import envbool, envint, first_time
from xpra.util.str_fn import hexstr, memoryview_to_bytes
from xpra.log import Logger

log = Logger("websocket")
eventlog = Logger("websocket", "events")

MASK = envbool("XPRA_WEBSOCKET_MASK", False)
# how many control frames and data frames too small to hold an xpra packet header
# we accept between two packets:
MAX_SMALL_FRAMES = envint("XPRA_WEBSOCKET_MAX_SMALL_FRAMES", 10)


class WebSocketProtocol(SocketProtocol):
    TYPE = "websocket"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ws_data = bytearray()
        # the fragments of a message we have received so far:
        self.ws_payload = bytearray()
        self.ws_xpra_data: list[SizedBuffer] = []
        self.ws_payload_opcode: int = 0
        self.ws_mask: bool = MASK
        self.ws_small_frames = 0
        self.ws_small_frames_packet = 0
        self.make_chunk_header: Callable = self.make_xpra_header
        self.make_frame_header: Callable = self.make_wsframe_header

    def __repr__(self):
        return f"WebSocket({self._conn})"

    def close(self, message="closing") -> None:
        eventlog("close(%s) closed=%s", message, self._closed)
        if self._closed:
            return
        self.send_ws_close(reason=message)
        super().close(message)
        self.ws_data = bytearray()
        self.ws_payload = bytearray()
        self.ws_xpra_data = []

    def recv_into(self, buf) -> int:
        while not self.ws_xpra_data and not self._closed:
            raw_buf = bytearray(self.read_buffer_size)
            n = SocketProtocol.recv_into(self, raw_buf)
            if not n:
                return 0
            self.parse_ws_frame(memoryview(raw_buf)[:n])
        if not self.ws_xpra_data:
            return 0
        data = self.ws_xpra_data.pop(0)
        n = min(len(data), len(buf))
        buf[:n] = data[:n]
        if n < len(data):
            self.ws_xpra_data.insert(0, data[n:])
        return n

    def parse_datagram(self, record: SizedBuffer) -> Packet:
        # datagrams contain exactly one complete websocket binary frame:
        parsed = decode_hybi(record)
        if parsed is None:
            raise ValueError("incomplete websocket frame")
        opcode, payload, processed, fin = parsed
        if opcode != OPCODE.BINARY or not fin:
            raise ValueError(f"invalid websocket frame: {OPCODE_STR.get(opcode, opcode)}, fin={fin}")
        if processed != len(record):
            raise ValueError(f"websocket frame is {processed} bytes, datagram is {len(record)} bytes")
        return super().parse_datagram(payload)

    def send_ws_close(self, code: int = 1000, reason: str = "closing") -> None:
        data = close_packet(code, reason)
        eventlog(f"send_ws_close({code}, {reason}) {data=!r}")
        self.flush_then_close(None, data)

    def make_wsframe_header(self, packet_type: str, items: list[SizedBuffer]) -> bytes:
        payload_len = sum(len(item) for item in items)
        header = encode_hybi_header(OPCODE.BINARY, payload_len, self.ws_mask)
        log("make_wsframe_header(%s, %i items) %i bytes, ws_mask=%s, header=0x%s (%i bytes)",
            packet_type, len(items), payload_len, self.ws_mask, hexstr(header), len(header))
        if self.ws_mask:
            mask = os.urandom(4)
            # now mask all the items,
            # the mask applies to the payload as a whole, so rotate it to match each item's offset:
            offset = 0
            for i, item in enumerate(items):
                rot = offset & 0x3
                items[i] = hybi_mask(mask[rot:] + mask[:rot], item)
                offset += len(item)
            return header + mask
        return header

    def parse_ws_frame(self, buf: SizedBuffer) -> None:
        # append to the data we have not parsed yet, without copying it again:
        ws_data = self.ws_data
        ws_data += buf
        # parse the frames from `pos`, without copying the rest of the buffer after each one:
        pos = 0
        while self.input_packetcount == 0 and ws_data.startswith(b"\r\n", pos):
            pos += 2
        log("parse_ws_frame(%i bytes) total buffer is %i bytes", len(buf), len(ws_data))
        while pos < len(ws_data) and not self._closed:
            if header := decode_hybi_header(ws_data, pos):
                # validate the frame before buffering its payload:
                opcode, fin, _, _, payload_len = header
                self.check_frame(opcode, fin, payload_len)
            parsed = decode_hybi(ws_data, pos)
            if parsed is None:
                # not enough data to get a full websocket frame,
                # keep it for later:
                log("parse_ws_frame(%i bytes) not enough data: %i bytes", len(buf), len(ws_data) - pos)
                break
            opcode, payload, processed, fin = parsed
            pos += processed
            # A partial frame can pass the header checks on multiple reads. Count it only once.
            if opcode & 0x8 or len(payload) < 8:
                self.count_small_frame()
            log("parse_ws_frame(%i bytes) payload=%i bytes, processed=%i, remaining=%i, opcode=%s, fin=%s",
                len(buf), len(payload), processed, len(ws_data) - pos, OPCODE_STR.get(opcode, opcode), fin)
            if opcode == OPCODE.CONTINUE:
                if not self.ws_payload_opcode:
                    raise ValueError("unexpected continuation frame, there is no fragmented message to continue")
                self.ws_payload += payload
                if not fin:
                    # wait for more
                    continue
                # the message is complete, process it:
                full_payload = self.ws_payload
                self.ws_payload = bytearray()
                opcode = self.ws_payload_opcode
                self.ws_payload_opcode = 0
            else:
                # RFC 6455 section 5.4: control frames may be injected in the middle of a fragmented message,
                # `check_frame` ensures that they are not fragmented themselves:
                if self.ws_payload_opcode and not opcode & 0x8:
                    op = OPCODE_STR.get(opcode, opcode)
                    raise ValueError(f"expected a continuation frame not {op}")
                full_payload = payload
                if not fin:
                    if opcode not in (OPCODE.BINARY, OPCODE.TEXT):
                        op = OPCODE_STR.get(opcode, opcode)
                        log(f"invalid opcode {opcode} from {buf!r}")
                        log(f"parsed as {parsed}")
                        raise RuntimeError(f"cannot handle fragmented {op} frames")
                    # fragmented, keep this payload for later
                    self.ws_payload_opcode = opcode
                    self.ws_payload += payload
                    continue
            if opcode == OPCODE.BINARY:
                if not full_payload:
                    # valid, but useless: don't log a warning for each one
                    log("ignoring empty websocket binary payload")
                    continue
                self.ws_xpra_data.append(full_payload)
            elif opcode == OPCODE.TEXT:
                if first_time(f"ws-text-frame-from-{self._conn}"):
                    log.warn("Warning: handling text websocket frame as binary")
                if not full_payload:
                    log("ignoring empty websocket text payload")
                    continue
                self.ws_xpra_data.append(full_payload)
            elif opcode == OPCODE.CLOSE:
                log.info("websocket close opcode received")
                self._process_ws_close(full_payload)
            elif opcode == OPCODE.PING:
                log("websocket ping opcode received")
                self._process_ws_ping(full_payload)
            elif opcode == OPCODE.PONG:
                log("websocket pong opcode received")
                self._process_ws_pong(full_payload)
            else:
                log.warn("Warning unhandled websocket opcode %r", OPCODE_STR.get(opcode, f"{opcode:x}"))
                log("payload=%r", payload)
        # drop what we have parsed, deleting from the start of a `bytearray` does not copy the rest:
        del ws_data[:pos]

    def count_small_frame(self) -> None:
        if self.ws_small_frames_packet != self.input_packetcount:
            # a packet has been received since the last small frame:
            self.ws_small_frames_packet = self.input_packetcount
            self.ws_small_frames = 0
        self.ws_small_frames += 1
        if self.ws_small_frames > MAX_SMALL_FRAMES:
            raise ValueError(f"too many small websocket frames: {self.ws_small_frames}")

    def check_frame(self, opcode: int, fin: bool, payload_len: int) -> None:
        op = OPCODE_STR.get(opcode, opcode)
        if opcode & 0x8:
            # RFC 6455 section 5.5:
            if payload_len > MAX_CONTROL_FRAME_SIZE:
                raise ValueError(f"invalid {op} control frame: {payload_len} bytes")
            if not fin:
                raise ValueError(f"invalid fragmented {op} control frame")
            return
        size = payload_len
        if opcode == OPCODE.CONTINUE:
            # the size of the whole fragmented message:
            size += len(self.ws_payload)
        if size > self.max_packet_size:
            raise ValueError(f"{op} websocket frame of {size} bytes exceeds the {self.max_packet_size} bytes limit")

    def _process_ws_ping(self, payload: SizedBuffer) -> None:
        log("_process_ws_ping(%r)", payload)
        wl = self._write_lock
        if not wl:
            # cleaned up already
            return
        item = encode_hybi_header(OPCODE.PONG, len(payload)) + memoryview_to_bytes(payload)
        items = (item,)
        with wl:
            self.raw_write(items, "ws-ping")

    @staticmethod
    def _process_ws_pong(payload: SizedBuffer) -> None:
        log("_process_ws_pong(%r)", payload)

    def _process_ws_close(self, payload: SizedBuffer) -> None:
        eventlog("_process_ws_close(%r)", payload)
        if len(payload) < 2:
            self._connection_lost("unknown reason")
            return
        code = struct.unpack(">H", payload[:2])[0]
        try:
            reason = memoryview_to_bytes(payload[2:]).decode("utf8")
        except UnicodeDecodeError:
            reason = str(payload[2:])
        self._connection_lost(f"code {code}: {reason}")
