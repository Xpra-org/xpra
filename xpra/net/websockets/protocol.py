# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import struct
from collections.abc import Callable
from enum import Enum, auto

from xpra.common import SizedBuffer, noop
from xpra.net.websockets.mask import hybi_mask
from xpra.net.websockets.header import (
    encode_hybi_header, decode_hybi_header, decode_hybi, close_packet, control_frame, MAX_CONTROL_FRAME_SIZE,
)
from xpra.net.websockets.common import OPCODE, OPCODE_STR
from xpra.net.common import Packet
from xpra.net.packet_type import CONNECTION_CLOSE, CONNECTION_LOST
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.util.env import envbool, envint, first_time
from xpra.util.str_fn import hexstr, memoryview_to_bytes, single_line
from xpra.log import Logger

log = Logger("websocket")
eventlog = Logger("websocket", "events")

MASK = envbool("XPRA_WEBSOCKET_MASK", False)
# how many control frames and data frames too small to hold an xpra packet header
# we accept between two packets:
MAX_SMALL_FRAMES = envint("XPRA_WEBSOCKET_MAX_SMALL_FRAMES", 10)
CLOSE_TIMEOUT = 1000


class ClosePhase(Enum):
    OPEN = auto()
    WRITING_CLOSE = auto()
    WAITING_FOR_PEER = auto()
    PEER_CLOSE_RECEIVED = auto()
    PEER_EOF = auto()
    WAITING_FOR_EOF = auto()


class WebSocketProtocol(SocketProtocol):
    TYPE = "websocket"
    CLIENT = False

    def __init__(self, *args, **kwargs):
        self._close_phase = ClosePhase.OPEN
        super().__init__(*args, **kwargs)
        self.ws_data = bytearray()
        # the fragments of a message we have received so far:
        self.ws_payload = bytearray()
        self.ws_xpra_data: list[SizedBuffer] = []
        self.ws_payload_opcode: int = 0
        self.ws_mask: bool = MASK
        self.ws_small_frames = 0
        self.ws_small_frames_packet = 0
        self._close_message = ""
        self._close_callback = noop
        self.make_chunk_header: Callable = self.make_xpra_header
        self.make_frame_header: Callable = self.make_wsframe_header

    def __repr__(self):
        return f"WebSocket({self._conn})"

    def close(self, message="") -> None:
        super().close(message or self._close_message)

    def close_completed(self) -> None:
        self.ws_data = bytearray()
        self.ws_payload = bytearray()
        self.ws_xpra_data = []
        done, self._close_callback = self._close_callback, noop
        done()

    def application_data_allowed(self) -> bool:
        return self._close_phase is ClosePhase.OPEN and super().application_data_allowed()

    def read_eof(self) -> None:
        with self._threading_lock:
            if self._close_phase is ClosePhase.PEER_CLOSE_RECEIVED:
                # The writer still owns the Close. It must be allowed to reply
                # even if the peer has already ended its sending side.
                if self.CLIENT:
                    self._close_phase = ClosePhase.PEER_EOF
                return
        super().read_eof()

    def recv_into(self, buf) -> int:
        parse_buffered = True
        while not self._closed:
            phase = self._close_phase
            data_queue = self.ws_xpra_data
            if phase is ClosePhase.OPEN and data_queue:
                data = data_queue.pop(0)
                n = min(len(data), len(buf))
                buf[:n] = data[:n]
                if n < len(data):
                    data_queue.insert(0, data[n:])
                return n
            if phase is ClosePhase.PEER_CLOSE_RECEIVED and not self.CLIENT:
                # The server closes the transport from the writer callback.
                return 0
            if parse_buffered and self.ws_data:
                parse_buffered = False
                self.parse_ws_frame(b"")
                if self._close_phase is not phase or self.application_data_allowed() and self.ws_xpra_data:
                    continue
            raw_buf = bytearray(self.read_buffer_size)
            n = SocketProtocol.recv_into(self, raw_buf)
            if not n:
                return 0
            if self._close_phase in (ClosePhase.OPEN, ClosePhase.WRITING_CLOSE, ClosePhase.WAITING_FOR_PEER):
                self.parse_ws_frame(memoryview(raw_buf)[:n])
        return 0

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
        self._start_close(close_packet(code, reason, masked=self.CLIENT), reason)

    def send_disconnect(self, reasons, done_callback=noop) -> None:
        packet = [CONNECTION_CLOSE] + [str(x) for x in reasons]
        self._start_close(close_packet(masked=self.CLIENT), "", packet, done_callback)

    def send_final_packet(self, packet: Packet) -> None:
        self._start_close(close_packet(masked=self.CLIENT), "", packet)

    def _start_close(self, frame: bytes, message: str, packet=(), done_callback=noop) -> None:
        with self._threading_lock:
            closed = self._closed
            if not closed:
                if self._close_phase is not ClosePhase.OPEN:
                    return
                self._close_phase = ClosePhase.WRITING_CLOSE
                self._close_message = message
                self._close_callback = done_callback
        if closed:
            done_callback()
        else:
            self._queue_close(frame, packet)

    def _queue_close(self, frame: bytes, packet=()) -> None:
        def enqueue() -> None:
            lock = self._write_lock
            if self._closed or lock is None:
                return
            try:
                if lock.acquire(blocking=False):
                    try:
                        if self._closed:
                            return
                        if self._write_queue.empty():
                            # we can't send packets before the encryption is ready
                            send_packet = packet and self._ready_to_send.is_set()
                            items = self.format_chunks(packet[0], self.encode(packet)) if send_packet else []
                            items.append(frame)
                            self.raw_write(items, "ws-close", on_written=self._close_written, block=False)
                            return
                    finally:
                        lock.release()
                self.timeout_add(20, enqueue)
            except Exception:
                log("error queuing WebSocket Close", exc_info=True)
                self.close()

        self.timeout_add(CLOSE_TIMEOUT, self.close)
        self.idle_add(enqueue)

    def _close_written(self) -> None:
        with self._threading_lock:
            if self._closed:
                return
            if self._close_phase is ClosePhase.WRITING_CLOSE:
                self._close_phase = ClosePhase.WAITING_FOR_PEER
                return
        self._finish_handshake()

    def _finish_handshake(self) -> None:
        with self._threading_lock:
            if self._closed:
                return
            if self.CLIENT and self._close_phase is not ClosePhase.PEER_EOF:
                self._close_phase = ClosePhase.WAITING_FOR_EOF
                return
        self.idle_add(self.close)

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
        if self._close_phase in (ClosePhase.PEER_CLOSE_RECEIVED, ClosePhase.WAITING_FOR_EOF):
            return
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
            if opcode == OPCODE.CLOSE and self.ws_xpra_data and self.application_data_allowed():
                # Deliver earlier data before handling Close. The Xpra
                # disconnect packet can arrive in the same transport read.
                break
            pos += processed
            # A partial frame can pass the header checks on multiple reads. Count it only once.
            if opcode & 0x8 or len(payload) < 8:
                self.count_small_frame()
            log("parse_ws_frame(%i bytes) payload=%i bytes, processed=%i, remaining=%i, opcode=%s, fin=%s",
                len(buf), len(payload), processed, len(ws_data) - pos, OPCODE_STR.get(opcode, opcode), fin)
            if opcode == OPCODE.CLOSE:
                self._process_ws_close(payload)
                pos = len(ws_data)
                break
            if not opcode & 0x8 and not self.application_data_allowed():
                continue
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
        limit = self.max_packet_size
        if self.secure_channel:
            limit += self.secure_channel.MAX_OVERHEAD
        if size > limit:
            raise ValueError(f"{op} websocket frame of {size} bytes exceeds the {limit} bytes limit")

    def _process_ws_ping(self, payload: SizedBuffer) -> None:
        log("_process_ws_ping(%r)", payload)
        wl = self._write_lock
        if not wl:
            # cleaned up already
            return
        item = control_frame(OPCODE.PONG, memoryview_to_bytes(payload), masked=self.CLIENT)
        items = (item,)
        with wl:
            if not self._closed and self._close_phase not in (ClosePhase.PEER_CLOSE_RECEIVED, ClosePhase.WAITING_FOR_EOF):
                self.raw_write(items, "ws-ping")

    @staticmethod
    def _process_ws_pong(payload: SizedBuffer) -> None:
        log("_process_ws_pong(%r)", payload)

    def _process_ws_close(self, payload: SizedBuffer) -> None:
        eventlog("_process_ws_close(%r)", payload)
        code = None
        message = ""
        if len(payload) == 1:
            code, message = 1002, "incomplete WebSocket close status"
        elif payload:
            code = struct.unpack_from(">H", payload)[0]
            standard_code = code in (1000, 1001, 1002, 1003) or 1007 <= code <= 1014
            if (not standard_code and not 3000 <= code <= 4999) or (code == 1010 and self.CLIENT):
                code, message = 1002, "invalid WebSocket close status"
            else:
                try:
                    reason = memoryview_to_bytes(payload[2:]).decode("utf8")
                    message = f"code {code}: {single_line(reason)}"
                except UnicodeDecodeError:
                    code, message = 1007, "invalid WebSocket close reason"
        self._received_close(code, message)

    def _received_close(self, code: int | None, message: str) -> None:
        with self._threading_lock:
            phase = self._close_phase
            if self._closed or phase in (ClosePhase.PEER_CLOSE_RECEIVED, ClosePhase.WAITING_FOR_EOF):
                return
            self._close_phase = ClosePhase.PEER_CLOSE_RECEIVED
            self._close_message = message
        if phase is ClosePhase.OPEN:
            # 1010 is a client-only status.
            reply_code = 1000 if code == 1010 and not self.CLIENT else code
            self._queue_close(close_packet(reply_code, masked=self.CLIENT))
        elif phase is ClosePhase.WAITING_FOR_PEER:
            self._finish_handshake()


class ClientWebSocketProtocol(WebSocketProtocol):
    CLIENT = True

    def __init__(self, conn, process_packet_cb, *args, **kwargs):
        disconnect: Packet | None = None

        def process_packet(proto, packet: Packet) -> None:
            nonlocal disconnect
            packet_type = packet.get_type()
            if packet_type == CONNECTION_CLOSE:
                with self._threading_lock:
                    defer = not self._closed
                    if defer:
                        disconnect = packet
                if defer:
                    # The client may quit as soon as it handles the Xpra
                    # disconnect. Finish the WebSocket exchange first.
                    self.send_ws_close(reason="")
                    return
            if packet_type == CONNECTION_LOST and disconnect is not None:
                pending, disconnect = disconnect, None
                try:
                    process_packet_cb(proto, pending)
                finally:
                    process_packet_cb(proto, packet)
            else:
                process_packet_cb(proto, packet)

        super().__init__(conn, process_packet, *args, **kwargs)
