# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# oh gods, it's threads

# but it works on win32, for whatever that's worth.

import os
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from time import monotonic
from threading import Lock, RLock, Event, Thread, current_thread
from queue import Queue, SimpleQueue, Empty, Full
from typing import Any
from collections.abc import Callable, Iterable, Sequence, Mapping

from xpra.exit_codes import ExitCode
from xpra.net.packet_type import (
    CONNECTION_CLOSE, CONNECTION_LOST, INVALID, GIBBERISH, AUDIO_DATA, CLIPBOARD_CONTENTS, CLIPBOARD_DATA,
    CLIPBOARD_RECORD, DISPLAY_CONFIGURE, ENCODING_SET, HELLO, INFO_RESPONSE, NOTIFICATION_SHOW, SETTING_CHANGE,
    SHELL_REPLY, WINDOW_METADATA,
)
from xpra.util.objects import typedict, Scheduler
from xpra.util.str_fn import (
    csv, hexstr,
    Ellipsizer, repr_ellipsized, strtobytes, memoryview_to_bytes, single_line, truncate,
)
from xpra.util.env import envint, envbool, first_time
from xpra.util.thread import make_thread, start_thread, is_main_thread
from xpra.common import noop, SizedBuffer
from xpra.util.parsing import TRUE_OPTIONS
from xpra.net.bytestreams import SOCKET_TIMEOUT, set_socket_timeout
from xpra.net.protocol.header import (
    unpack_header, pack_header, find_xpra_header, validate_packet_header,
    FLAGS_CIPHER, FLAGS_NOHEADER, FLAGS_FLUSH, HEADER_SIZE,
)
from xpra.net.common import (
    ConnectionClosedException, may_log_packet, no_packet,
    Packet, NetPacketType, PacketElement, BACKWARDS_COMPATIBLE, DATAGRAM_ACCEPT_PACKET_TYPES, MAX_DISCONNECT_MESSAGE,
)
from xpra.net.constants import MAX_PACKET_SIZE, SOCKET_TYPES
from xpra.net.bytestreams import ABORT
from xpra.net import compression
from xpra.net.compression import (
    decompress, compressors_from_header_flags, MIN_COMPRESS_SIZE, MAX_DECOMPRESSED_SIZE,
    InvalidCompressionException, Compressed, LevelCompressed, Compressible, LargeStructure,
)
from xpra.net import packet_encoding
from xpra.net.socket_util import guess_packet_type
from xpra.net.packet_encoding import decode, encoders_from_header_flags, InvalidPacketEncodingException
from xpra.net.protocol.check import packet_structure_error
from xpra.net.crypto import get_cipher, get_key, get_mode, pad, get_block_size, INITIAL_PADDING
from xpra.log import Logger

log = Logger("network", "protocol")
cryptolog = Logger("network", "crypto")
eventlog = Logger("network", "events")

USE_ALIASES = envbool("XPRA_USE_ALIASES", True)
READ_BUFFER_SIZE = envint("XPRA_READ_BUFFER_SIZE", 65536)
# merge header and packet if packet is smaller than:
PACKET_JOIN_SIZE = envint("XPRA_PACKET_JOIN_SIZE", READ_BUFFER_SIZE)
LARGE_PACKET_SIZE = envint("XPRA_LARGE_PACKET_SIZE", 16384)
LOG_RAW_PACKET_SIZE = envbool("XPRA_LOG_RAW_PACKET_SIZE", False)
MODERN_INITIAL_PACKET_SIZE = 16 * 1024
# the server uses this limit until it has accepted the peer's `hello`,
# so that a small compressed packet cannot make it allocate up to `MAX_DECOMPRESSED_SIZE`,
# and it also limits the size of the packets it reads until then:
INITIAL_DECOMPRESSED_SIZE = envint("XPRA_INITIAL_DECOMPRESSED_SIZE", 64 * 1024)
# Infrequent packets containing text or nested dictionaries benefit from Brotli.
# These are preferences: both ends must support the compressor, and level zero still disables compression.
PACKET_COMPRESSORS: dict[str, str] = {
    CLIPBOARD_DATA: "brotli",
    CLIPBOARD_RECORD: "brotli",
    NOTIFICATION_SHOW: "brotli",
    INFO_RESPONSE: "brotli",
    ENCODING_SET: "brotli",
}
# Packets whose payload is already compressed by their own codec (ie: audio, video),
# compressing them again only wastes CPU, and these packets may be sent as datagrams:
NO_COMPRESS_PACKET_TYPES: tuple[str, ...] = tuple(x.strip() for x in os.environ.get(
    "XPRA_NO_COMPRESS_PACKET_TYPES",
    "audio-data,window-draw-fragment",
).split(",") if x.strip())
# inline compressed data in packet if smaller than:
INLINE_SIZE = envint("XPRA_INLINE_SIZE", 32768)
FAKE_JITTER = envint("XPRA_FAKE_JITTER", 0)
SEND_INVALID_PACKET = envint("XPRA_SEND_INVALID_PACKET", 0)
SEND_INVALID_PACKET_DATA = strtobytes(os.environ.get("XPRA_SEND_INVALID_PACKET_DATA", b"ZZinvalid-packetZZ"))
ALIAS_INFO = envbool("XPRA_ALIAS_INFO", False)

PACKET_HEADER_CHAR = ord("P")
# packet types the protocol generates itself, never valid on the wire:
LOCAL_PACKET_TYPES: frozenset[str] = frozenset((CONNECTION_LOST, GIBBERISH, INVALID))


def cleanup_authenticators(authenticators: Iterable) -> None:
    for authenticator in authenticators:
        with log.trap_error("Error cleaning up authenticator %s", authenticator):
            getattr(authenticator, "cleanup", noop)()


WriteRequest = tuple[Sequence, str | int, bool, bool, Callable[[], None] | None]


def exit_queue() -> SimpleQueue[WriteRequest | None]:
    queue: SimpleQueue[WriteRequest | None] = SimpleQueue()
    for _ in range(10):  # just 2 should be enough!
        queue.put(None)
    return queue


def force_flush_queue(q: Queue) -> None:
    # discard all elements in the old queue and push the None marker:
    try:
        while q.qsize() > 0:
            q.get(False)
    except Empty:
        log("force_flush_queue(%s)", q, exc_info=True)
    try:
        q.put_nowait(None)
    except Full:
        log("force_flush_queue(%s)", q, exc_info=True)


@dataclass
class PacketReadInfo:
    protocol_flags: int
    compression_level: int
    packet_index: int
    data_size: int
    padding_size: int
    payload_size: int


@dataclass
class ReceiveState:
    raw_packets: dict[int, SizedBuffer] = field(default_factory=dict)


def install_parse_thread_seccomp(socktype: str) -> None:
    # install the network parse thread seccomp filter (thread-local, runs once at thread start)
    # this is a no-op unless enabled via the `XPRA_SECCOMP_PARSE` / `XPRA_SECCOMP` environment variables
    sclog = Logger("seccomp")
    # only sandbox real network connections, which carry untrusted input:
    # internal subprocess-wrapper pipes (audio, ...) are trusted and their handlers
    # legitimately spawn subprocesses / emit signals inline on this thread
    if socktype not in SOCKET_TYPES:
        sclog("not installing parse thread seccomp filter for %r connection", socktype)
        return
    try:
        from xpra.seccomp import parse as seccomp_parse
    except ImportError:
        return
    try:
        seccomp_parse.install_thread()
    except Exception:
        sclog.error("Error installing parse thread seccomp filter", exc_info=True)


def prepare_parse_thread_seccomp(conn) -> None:
    # runs on the main thread, before the parse thread is started:
    # look up now what the parse thread would otherwise look up lazily,
    # from files that its seccomp filter does not allow it to open
    if conn.socktype not in SOCKET_TYPES:
        return
    try:
        from xpra.seccomp import parse as seccomp_parse
    except ImportError:
        return
    if not seccomp_parse.is_enabled():
        return
    sclog = Logger("seccomp")
    # SocketConnection.get_socket_info() imports this lazily for TCP_INFO:
    try:
        from xpra.platform import netdev_query
    except ImportError as e:
        sclog("no netdev_query: %s", e)
    else:
        sclog("preloaded %s", netdev_query)
    # `/proc/net/tcp{,6}` for network sockets, cached by the connection:
    with sclog.trap_error("Error looking up the peer uid of %s", conn):
        sclog("peer uid=%i", conn.get_peer_uid())


class SocketProtocol:
    """
        This class handles sending and receiving packets,
        it will encode and compress them before sending,
        and decompress and decode when receiving.
    """

    TYPE = "xpra"

    def __init__(self, conn,
                 process_packet_cb: Callable[[Any, Packet], None],
                 get_packet_cb: Callable[[], tuple[Packet, bool, bool]] = no_packet,
                 scheduler: Scheduler=None):
        """
            You must call this constructor and source_has_more() from the main thread.
        """
        if not conn:
            raise ValueError(f"missing connection: {conn}")
        for fn in ("read", "write", "close", "peek", "recv_into"):
            if not hasattr(conn, fn):
                raise ValueError(f"{conn} doesn't look like a connection object: no {fn!r}")
            if not callable(getattr(conn, fn)):
                raise ValueError(f"{fn!r} is not callable")
        if scheduler is None:
            from xpra.util.glib_scheduler import GLibScheduler
            scheduler = GLibScheduler()
        self.idle_add = scheduler.idle_add
        self.timeout_add = scheduler.timeout_add
        # self.source_remove = scheduler.source_remove

        self.start_time = monotonic()
        self.read_buffer_size: int = READ_BUFFER_SIZE
        self.hangup_delay: int = 1000
        self._conn = conn
        self.error: ExitCode = ExitCode.OK
        self._process_packet_cb: Callable[[Any, Packet], None] = process_packet_cb
        self.make_chunk_header: Callable[[str | int, int, int, int, int], bytes] = self.make_xpra_header
        self.make_frame_header: Callable[[str | int, list[SizedBuffer]], SizedBuffer] = self.noframe_header
        self._write_queue: Queue[WriteRequest | None] = Queue(1)
        self._pre_read: list[SizedBuffer] = []
        self._get_packet_cb: Callable[[], tuple[Packet, bool, bool]] = get_packet_cb
        # counters:
        self.input_stats: dict[str, int] = {}
        self.input_packetcount = 0
        self.input_raw_packetcount = 0
        self.output_stats: dict[str, int] = {}
        self.output_packetcount = 0
        self.output_raw_packetcount = 0
        # initial value which is increased once we have parsed the peer's `hello`,
        # v7 clients running in backwards compatible mode send a bigger `hello` (we don't know who we are talking to yet):
        self.max_packet_size = MAX_PACKET_SIZE if BACKWARDS_COMPATIBLE else min(MAX_PACKET_SIZE, MODERN_INITIAL_PACKET_SIZE)
        self.abs_max_packet_size = 256 * 1024 * 1024
        self.max_decompressed_size = MAX_DECOMPRESSED_SIZE
        # the server disables this until it has accepted the peer's `hello`:
        self.allow_raw_chunks = True
        # the socket timeout to use once the connection is accepted:
        # a read already in progress keeps the timeout it started with,
        # so this must stay short when `set_active(False)` has to be noticed promptly (ie: proxy handover)
        self.socket_timeout: float = SOCKET_TIMEOUT
        self.large_packets = [
            HELLO, WINDOW_METADATA, AUDIO_DATA, NOTIFICATION_SHOW, SETTING_CHANGE,
            SHELL_REPLY, DISPLAY_CONFIGURE,
            ENCODING_SET, INFO_RESPONSE,
            CLIPBOARD_DATA, CLIPBOARD_CONTENTS, CLIPBOARD_RECORD,
        ]
        self._log_stats = None  # None here means auto-detect
        if "XPRA_LOG_SOCKET_STATS" in os.environ:
            self._log_stats = envbool("XPRA_LOG_SOCKET_STATS")
        self._closed = False
        # the protocol flags and compression level of the last main packet received:
        self._last_flags = 0
        self._last_compression = 0
        self.encoder = "none"
        self._encoder = packet_encoding.get_encoder("none")
        self.compressor = "none"
        self._compress = compression.get_compressor("none")
        self.remote_compressors: tuple[str, ...] = ()
        self.compression_level = 0
        self.chunks = True
        self.authenticators = ()
        self._auth_cleanup_pending = False
        self.encryption = ""
        self.keyfile = ""
        self.keydata = b""
        self.cipher_in = None
        self.cipher_in_name = ""
        self.cipher_in_block_size = 0
        self.cipher_in_padding = INITIAL_PADDING
        self.cipher_in_always_pad = False
        self.cipher_in_stream = True
        self.cipher_in_key = b""
        self.cipher_in_decryptor = None
        self.cipher_out = None
        self.cipher_out_name = ""
        self.cipher_out_block_size = 0
        self.cipher_out_padding = INITIAL_PADDING
        self.cipher_out_always_pad = False
        self.cipher_out_stream = True
        self.cipher_out_key = b""
        self.cipher_out_encryptor = None
        self._threading_lock = RLock()
        self._write_lock = Lock()
        self._flush_started = False
        self._finish_flush: Callable[[], None] = noop
        self._write_thread: Thread | None = None
        self._read_parser_thread: Thread | None = make_thread(self._read_parse_thread_loop, "parse", daemon=True)
        self._write_format_thread: Thread | None = None  # started when needed
        self._source_has_more = Event()
        self.receive_pending = False
        # packet types we accept as datagrams,
        # empty until we have parsed the peer's `hello` (see `parse_datagram_caps`):
        self.datagram_packet_types: Sequence[str] = ()
        self.datagram_stats: dict[str, int] = {"received": 0, "invalid": 0, "dropped": 0}
        if hasattr(conn, "datagram_received"):
            # each datagram is a self-contained record, parsed and dispatched straight away:
            conn.datagram_received = self.process_datagram
        # ssh channels and wsl processes may output garbage initially,
        # tell the protocol to wait for a valid header:
        self.wait_for_header = envbool("XPRA_WAIT_FOR_HEADER", conn.socktype in ("ssh", "wsl"))
        # encrypts everything we send and receive, set by `connect_to` or by the server's `make_protocol`:
        self.secure_channel = conn.secure_channel
        # nothing is sent until the encryption handshake has completed:
        self._ready_to_send = Event()
        if not self.secure_channel:
            self._ready_to_send.set()
        self.source_has_more = self.source_has_more_start
        self.flush_then_close = self.do_flush_then_close

    STATE_FIELDS: Sequence[str] = (
        "max_packet_size", "large_packets",
        "cipher_in", "cipher_in_name", "cipher_in_block_size", "cipher_in_padding",
        "cipher_in_always_pad", "cipher_in_stream", "cipher_in_key",
        "cipher_out", "cipher_out_name", "cipher_out_block_size", "cipher_out_padding",
        "cipher_out_always_pad", "cipher_out_stream", "cipher_out_key",
        "compression_level", "chunks", "encoder", "compressor", "remote_compressors",
    )

    def save_state(self) -> dict[str, Any]:
        if self.secure_channel:
            raise RuntimeError("the state of an encrypted connection cannot be transferred")
        state = {}
        for x in self.STATE_FIELDS:
            state[x] = getattr(self, x)
        return state

    def restore_state(self, state: dict[str, Any]) -> None:
        assert state is not None
        for x in self.STATE_FIELDS:
            assert x in state, f"field {x!r} is missing"
            setattr(self, x, state[x])
        # special handling for compressor / encoder which are named objects:
        self.enable_compressor(self.compressor)
        self.enable_encoder(self.encoder)

    def is_closed(self) -> bool:
        return self._closed

    def is_transport_encrypted(self) -> bool:
        if self.secure_channel:
            return True
        return bool(self._conn and self._conn.socktype in ("ssl", "wss", "ssh", "quic", "wsl"))

    def is_sending_encrypted(self) -> bool:
        options = getattr(self._conn, "options", {})
        if trusted := options.get("trusted"):
            return trusted.lower() in TRUE_OPTIONS
        http_headers = options.get("http-headers", {})
        if http_headers and isinstance(http_headers, dict):
            forwarded_proto = http_headers.get("X-Forwarded-Proto", "")
            trust_proxy_headers = options.get("trust-proxy-headers", "no")
            log(f"is_sending_encrypted() trust-proxy-headers={trust_proxy_headers}, http-headers={http_headers}")
            if forwarded_proto and trust_proxy_headers.lower() in TRUE_OPTIONS:
                return forwarded_proto == "https"
        return bool(self.cipher_out_name) or self.is_transport_encrypted()

    def wait_for_io_threads_exit(self, timeout=None) -> bool:
        io_threads = (self._write_thread, self._read_parser_thread, self._write_format_thread)
        current = current_thread()
        for t in io_threads:
            if t and t != current and t.is_alive():
                t.join(timeout)
        exited = True
        cinfo = self._conn or "cleared connection"
        for t in io_threads:
            if t and t != current and t.is_alive():
                log.warn("Warning: %s thread of %s is still alive (timeout=%s)", t.name, cinfo, timeout)
                exited = False
        return exited

    def set_packet_source(self, get_packet_cb: Callable[[], [Packet, bool, bool]]) -> None:
        self._get_packet_cb = get_packet_cb

    def set_cipher_in(self, ciphername: str, iv: bytes, key_data: bytes, key_salt: bytes, key_hash: str, key_size: int,
                      iterations: int, padding: str, always_pad: bool, stream: bool) -> None:
        cryptolog("set_cipher_in%s", (ciphername, iv,
                                      hexstr(key_data), hexstr(key_salt), key_hash, key_size,
                                      iterations, padding, always_pad))
        mode = get_mode(ciphername)
        self.cipher_in_block_size = get_block_size(mode)
        self.cipher_in_padding = padding
        self.cipher_in_always_pad = always_pad
        self.cipher_in_stream = stream
        self.cipher_in_key = get_key(key_data, key_salt, key_hash, key_size, iterations)
        if stream:
            self.cipher_in_decryptor = get_cipher(self.cipher_in_key, iv, mode).decryptor()
        if self.cipher_in_name != ciphername:
            cryptolog.info(f"receiving data using {ciphername!r} %sencryption", "stream " if stream else "")
            self.cipher_in_name = ciphername

    def set_cipher_out(self, ciphername: str, iv: bytes, key_data: bytes, key_salt: bytes, key_hash: str, key_size: int,
                       iterations: int, padding: str, always_pad: bool, stream: bool) -> None:
        cryptolog("set_cipher_out%s", (ciphername, iv,
                                       hexstr(key_data), hexstr(key_salt), key_hash, key_size,
                                       iterations, padding, always_pad))
        mode = get_mode(ciphername)
        self.cipher_out_block_size = get_block_size(mode)
        self.cipher_out_padding = padding
        self.cipher_out_always_pad = always_pad
        self.cipher_out_stream = stream
        self.cipher_out_key = get_key(key_data, key_salt, key_hash, key_size, iterations)
        if stream:
            self.cipher_out_encryptor = get_cipher(self.cipher_out_key, iv, mode).encryptor()
        if self.cipher_out_name != ciphername:
            cryptolog.info(f"sending data using {ciphername!r} %sencryption", "stream " if stream else "")
            self.cipher_out_name = ciphername

    def decrypt(self, encrypted: SizedBuffer, padding_size: int) -> SizedBuffer:
        cryptolog("received %6i %s encrypted bytes with %i bytes of padding",
                  len(encrypted), self.cipher_in_name, padding_size)
        mode = get_mode(self.cipher_in_name)
        info_options = {
            "always-pad": self.cipher_in_always_pad,
            "stream": self.cipher_in_stream,
            "block-size": self.cipher_in_block_size,
            "mode": mode,
        }

        if self.cipher_in_stream:
            assert self.cipher_in_decryptor
            data = self.cipher_in_decryptor.update(encrypted)
        else:
            iv = encrypted[:16]
            decryptor = get_cipher(self.cipher_in_key, iv, mode).decryptor()
            data = decryptor.update(encrypted[16:]) + decryptor.finalize()
            info_options["iv"] = iv

        # remove the padding:
        if not padding_size:
            return data

        # pad byte value is number of padding bytes added
        padtext = pad(self.cipher_in_padding, padding_size)
        if data.endswith(padtext):
            cryptolog("removing %i bytes of %s padding", padding_size, self.cipher_in_name)
            return data[:-padding_size]

        def debug_str(s) -> str:
            try:
                return repr_ellipsized(hexstr(s))
            except (TypeError, ValueError):
                return repr_ellipsized(csv(tuple(s)))

        actual_padding = data[-padding_size:]
        cryptolog.warn("Warning: %s decryption failed: invalid padding", self.cipher_in_name)
        cryptolog(" cipher block size=%i", self.cipher_in_block_size)
        cryptolog(" data does not end with %i %s padding bytes %s (%s)",
                  padding_size, self.cipher_in_padding, debug_str(padtext), type(padtext))
        cryptolog(" but with %i bytes: %s (%s)",
                  len(actual_padding), debug_str(actual_padding), type(data))
        cryptolog(" encrypted data (%i bytes): %r..", len(encrypted), memoryview_to_bytes(encrypted[:128]))
        cryptolog(" encrypted data (hex): %s..", debug_str(encrypted))
        cryptolog(" decrypted data (%i bytes): %r..", len(data), data[:128])
        cryptolog(" decrypted data (hex): %s..", debug_str(data))
        cryptolog(" options: %s", info_options)
        self._internal_error(f"{self.cipher_in_name} encryption padding error - wrong key?")
        return b""

    def encrypt(self, data) -> tuple[bytes, int]:
        # add padding:
        payload_size = len(data)
        if self.cipher_out_block_size == 0:
            padding_size = 0
        else:
            padding_size = self.cipher_out_block_size - (payload_size % self.cipher_out_block_size)
            if self.cipher_out_always_pad and padding_size == 0:
                padding_size = self.cipher_out_block_size
        if padding_size == 0:
            padded = data
        else:
            # pad byte value is number of padding bytes added
            padded = memoryview_to_bytes(data) + pad(self.cipher_out_padding, padding_size)

        # create cipher if needed:
        assert self.cipher_out_name
        if self.cipher_out_stream:
            assert self.cipher_out_encryptor
            payload = self.cipher_out_encryptor.update(padded)
            iv_size = 0
        else:
            iv = os.urandom(16)
            iv_size = len(iv)
            payload_size += iv_size
            mode = get_mode(self.cipher_out_name)
            encryptor = get_cipher(self.cipher_out_key, iv, mode).encryptor()
            encrypted = encryptor.update(padded)
            extra = encryptor.finalize()
            payload = iv + encrypted + extra
        cryptolog("sending %6s bytes %s encrypted with %2s bytes of padding, %2s bytes of iv",
                  len(payload), self.cipher_out_name, padding_size, iv_size)
        # cryptolog("encrypted(%s)=%s", repr_ellipsized(hexstr(padded)), repr_ellipsized(hexstr(payload)))
        return payload, payload_size

    def __repr__(self):
        return f"Protocol({self._conn})"

    def get_threads(self) -> Sequence[Thread]:
        return tuple(x for x in (
            self._write_thread,
            self._read_parser_thread,
            self._write_format_thread,
        ) if x is not None)

    def can_receive_datagrams(self) -> bool:
        conn = self._conn
        return bool(getattr(conn, "datagram", False)) and hasattr(conn, "datagram_received")

    def get_datagram_caps(self) -> dict[str, Any]:
        """ the packet types we accept as datagrams, only for connections that can deliver them """
        if not self.can_receive_datagrams():
            return {}
        return {"datagram-packet-types": DATAGRAM_ACCEPT_PACKET_TYPES}

    def parse_remote_caps(self, caps: typedict) -> None:
        self.max_packet_size = max(self.max_packet_size, MAX_PACKET_SIZE)
        set_socket_timeout(self._conn, self.socket_timeout)
        self.parse_datagram_caps(caps)

    def parse_datagram_caps(self, caps: typedict) -> None:
        """
        Called once the peer's `hello` has been processed (and authenticated),
        only then do we accept datagrams, and only if the connection can deliver them.
        """
        if not self.can_receive_datagrams():
            return
        conn = self._conn
        self.datagram_packet_types = DATAGRAM_ACCEPT_PACKET_TYPES
        remote_types = caps.strtupleget("datagram-packet-types")
        if set_remote := getattr(conn, "set_remote_datagram_packet_types", None):
            set_remote(remote_types)
        log("datagram packet types: accepted=%s, remote=%s", self.datagram_packet_types, remote_types)

    def get_info(self) -> dict[str, Any]:
        shm = self._source_has_more
        info: dict[str, str | int | bool | dict | list[str]] = {
            "large_packets": self.large_packets,
            "compression_level": self.compression_level,
            "chunks": self.chunks,
            "max_packet_size": self.max_packet_size,
            "has_more": bool(shm) and shm.is_set(),
            "receive-pending": self.receive_pending,
            "closed": self._closed,
        }
        if self.secure_channel:
            info["encryption"] = self.secure_channel.get_info()
        if comp := self.compressor:
            info["compressor"] = comp
        if encoder := self.encoder:
            info["encoder"] = encoder
        if conn := self._conn:
            with log.trap_error("Error collecting connection information on %s", conn):
                info.update(conn.get_info())
        # add stats to connection info:
        info["input"] = {
            "buffer-size": self.read_buffer_size,
            "hangup-delay": self.hangup_delay,
            "packetcount": self.input_packetcount,
            "raw_packetcount": self.input_raw_packetcount,
            "count": self.input_stats,
            "datagram": dict(self.datagram_stats),
            "cipher": {
                "": self.cipher_in_name,
                "padding": self.cipher_in_padding,
            },
        }
        info["output"] = {
            "packet-join-size": PACKET_JOIN_SIZE,
            "large-packet-size": LARGE_PACKET_SIZE,
            "inline-size": INLINE_SIZE,
            "min-compress-size": MIN_COMPRESS_SIZE,
            "no-compress": NO_COMPRESS_PACKET_TYPES,
            "packetcount": self.output_packetcount,
            "raw_packetcount": self.output_raw_packetcount,
            "count": self.output_stats,
            "cipher": {
                "": self.cipher_out_name or "",
                "padding": self.cipher_out_padding
            },
        }
        thread_info: dict[str, bool] = {}
        for t in self.get_threads():
            thread_info[t.name] = t.is_alive()
        info["thread"] = thread_info
        return info

    def start(self) -> None:
        def start_network_parse_thread() -> None:
            eventlog(f"start_network_parse_thread() closed={self._closed}")
            conn = self._conn
            rpt = self._read_parser_thread
            # idempotent: only start the parse thread if it isn't running already
            # (start() may be called more than once - ie: by both the caller and the client's `run()`)
            if not self._closed and rpt and not rpt.is_alive():
                prepare_parse_thread_seccomp(conn)
                if self.secure_channel:
                    # the parse thread sends the handshake messages,
                    # the write thread must not be started from there as it would inherit its seccomp filter:
                    self.start_write_thread()
                rpt.start()

        self.idle_add(start_network_parse_thread)
        if SEND_INVALID_PACKET:
            self.timeout_add(SEND_INVALID_PACKET * 1000, self.raw_write, SEND_INVALID_PACKET_DATA)

    def send_disconnect(self, reasons, done_callback=noop) -> None:
        packet = [CONNECTION_CLOSE] + [str(x) for x in reasons]
        eventlog("send_disconnect(%r, %r)", reasons, done_callback)
        self.flush_then_close(self.encode, packet, done_callback=done_callback)

    def send_final_packet(self, packet: Packet) -> None:
        self.flush_then_close(self.encode, packet)

    def send_now(self, packet: Packet) -> bool:
        """Return whether the packet was accepted for sending."""
        if self._closed:
            log("send_now(%s ...) connection is closed already, not sending", packet[0])
            return False
        log("send_now(%s ...)", packet[0])
        if self._get_packet_cb != no_packet:
            # `send_now` injects a single packet directly, so it can only run when no
            # packet source is active - either a per-client source, or an earlier
            # `send_now` whose packet the write thread has not drained yet.
            # drop the packet rather than raise: raising trips the packet error policy,
            # and a client flooding one-shot requests can reach this re-entrantly
            # (see hello-flood-DoS-client.py):
            if first_time(f"send-now-busy-{self._conn}"):
                log.warn("Warning: cannot send %r packet immediately, the connection is busy", packet[0])
            return False
        tmp_queue = [packet]

        def packet_cb() -> tuple[Packet, bool, bool]:
            self._get_packet_cb = no_packet
            if not tmp_queue:
                raise RuntimeError("packet callback used more than once!")
            qpacket = tmp_queue.pop()
            return qpacket, True, False

        self._get_packet_cb = packet_cb
        self.source_has_more()
        return True

    def source_has_more_start(self) -> None:  # pylint: disable=method-hidden
        shm = self._source_has_more
        if not shm or self._closed:
            return
        # from now on, take the shortcut:
        self.source_has_more = shm.set
        shm.set()
        # start the format thread:
        if self._write_format_thread or self._closed:
            return
        with self._threading_lock:
            if self._write_format_thread or self._closed:
                return
            self._write_format_thread = start_thread(self.write_format_thread_loop, "format", daemon=True)

    def write_format_thread_loop(self) -> None:
        log("write_format_thread_loop starting")
        self._ready_to_send.wait()
        try:
            wakeup = self._source_has_more
            more = False
            while not self._closed:
                if not more:
                    wakeup.wait()
                # Cover any pending wakeup with the packet check that follows.
                wakeup.clear()
                gpc = self._get_packet_cb
                if self._closed or not gpc:
                    return
                packet, synchronous, more = gpc()
                self.add_packet_to_queue(packet, synchronous, more)
        except Exception as e:
            if self._closed:
                return
            self._internal_error("error in network packet write/format", e, exc_info=True)

    def add_packet_to_queue(self, packet: Packet, synchronous=True, more=False) -> None:
        if not packet:
            return
        packet_type: str | int = packet[0]
        if packet_type in ("closed", "none"):
            return
        chunks: tuple[NetPacketType, ...] = tuple(self.encode(packet))
        with self._write_lock:
            if not self.application_data_allowed():
                return
            try:
                self._add_chunks_to_queue(packet_type, chunks, synchronous, more)
            except Exception:
                log.error("Error: failed to queue %r packet", packet[0])
                log("add_chunks_to_queue%s", (chunks, ), exc_info=True)
                raise

    def _add_chunks_to_queue(self, packet_type: str | int,
                             chunks: Iterable[NetPacketType],
                             synchronous=True, more=False) -> None:
        """ the write_lock must be held when calling this function """
        items = self.format_chunks(packet_type, chunks, more)
        self.raw_write(items, packet_type, synchronous, more)

    def format_chunks(self, packet_type: str | int, chunks: Iterable[NetPacketType], more=False) -> list[SizedBuffer]:
        """Build the wire representation under the write lock."""
        channel = self.secure_channel
        items = []
        for proto_flags, index, level, data in chunks:
            if not data:
                raise RuntimeError(f"missing data in chunk {index}")
            payload = data
            size = len(payload)
            if self.cipher_out_name:
                if proto_flags & FLAGS_NOHEADER:
                    raise RuntimeError(f"cannot send {packet_type!r} without a header when using encryption")
                proto_flags |= FLAGS_CIPHER
                payload, size = self.encrypt(data)
            if proto_flags & FLAGS_NOHEADER:
                if channel:
                    raise RuntimeError(f"cannot send {packet_type!r} without a header when using encryption")
                # for plain/text packets (ie: gibberish response)
                log("sending %s bytes without header", size)
                items.append(payload)
            else:
                # if the other end can use this flag, expose it:
                if index == 0 and not more:
                    proto_flags |= FLAGS_FLUSH
                # the xpra packet header:
                # (WebSocketProtocol may also add a websocket header too)
                header = self.make_chunk_header(packet_type, proto_flags, level, index, size)
                if channel:
                    header, payload = channel.seal(header, payload)
                    size = len(payload)
                if size < PACKET_JOIN_SIZE:
                    if not isinstance(payload, bytes):
                        payload = memoryview_to_bytes(payload)
                    items.append(header + payload)
                else:
                    items.append(header)
                    items.append(payload)
        return self.add_frame_header(packet_type, items)

    def add_frame_header(self, packet_type: str | int, items: list[SizedBuffer]) -> list[SizedBuffer]:
        # WebSocket header may be added here:
        if frame_header := self.make_frame_header(packet_type, items):  # pylint: disable=assignment-from-none
            item0 = items[0]
            if len(item0) < PACKET_JOIN_SIZE:
                if not isinstance(item0, bytes):
                    item0 = memoryview_to_bytes(item0)
                items[0] = frame_header + item0
            else:
                items.insert(0, frame_header)
        return items

    @staticmethod
    def make_xpra_header(_packet_type: str | int,
                         proto_flags: int, level: int, index: int, payload_size: int) -> bytes:
        return pack_header(proto_flags, level, index, payload_size)

    @staticmethod
    def noframe_header(_packet_type: str | int, _items) -> bytes:
        return b""

    def start_write_thread(self) -> None:
        with self._threading_lock:
            if not self._closed and self._write_thread is None:
                self._write_thread = start_thread(self._write_thread_loop, "write", daemon=True)

    def raw_write(self, items: Sequence, packet_type="", synchronous=True, more=False,
                  on_written: Callable[[], None] | None = None, block=True) -> None:
        """ Warning: this bypasses the compression and packet encoder! """
        if self._closed:
            return
        if self._write_thread is None:
            log("raw_write for %s, starting write thread", packet_type)
            self.start_write_thread()
        request = (items, packet_type, synchronous, more, on_written)
        queue = self._write_queue
        if not block:
            queue.put_nowait(request)
            return
        while not self._closed:
            try:
                queue.put(request, timeout=0.1)
                return
            except Full:
                continue

    def enable_default_encoder(self) -> None:
        opts = packet_encoding.get_enabled_encoders()
        if not opts:
            raise RuntimeError("no packet encoders available")
        self.enable_encoder(opts[0])

    def enable_encoder_from_caps(self, caps: typedict) -> bool:
        options = packet_encoding.get_enabled_encoders(order=packet_encoding.PERFORMANCE_ORDER)
        if "encoders" in caps:
            encoders = caps.strtupleget("encoders")
        elif self._last_flags:
            encoders = encoders_from_header_flags(self._last_flags)
        else:
            encoders = ()
        log(f"enable_encoder_from_caps(..) options={options}, encoders from caps={encoders}")
        self.chunks = caps.boolget("chunks", True)
        for e in options:
            if e in encoders:
                self.enable_encoder(e)
                return True
            log(f"client does not support {e}")
        log.error("no matching packet encoder found!")
        if encoders:
            log.error(f" peer capabilities: {csv(encoders)}")
        return False

    def enable_encoder(self, e: str) -> None:
        self._encoder = packet_encoding.get_encoder(e)
        self.encoder = e
        log(f"enable_encoder({e}): {self._encoder}")

    def enable_default_compressor(self) -> None:
        if opts := compression.get_enabled_compressors():
            self.enable_compressor(opts[0])
        else:
            self.enable_compressor("none")

    def enable_compressor_from_caps(self, caps: typedict) -> None:
        if "compressors" in caps:
            self.remote_compressors = caps.strtupleget("compressors")
        else:
            self.remote_compressors = compressors_from_header_flags(self._last_compression)
        if self.compression_level == 0:
            self.enable_compressor("none")
            return
        opts = compression.get_enabled_compressors(order=compression.PERFORMANCE_ORDER)
        compressors = self.remote_compressors
        log(f"enable_compressor_from_caps(..) options={opts}, compressors from caps={compressors}")
        for c in opts:  # ie: ["lz4", "none"]
            if c == "none":
                continue
            if c in compressors:
                self.enable_compressor(c)
                return
            log(f"client does not support {c}")
        if not compressors:
            log.info("peer does not support packet compression")
        else:
            log.info("compression disabled, no matching compressor found")
            log.info(f" peer capabilities: {csv(compressors)}")
            log.info(f" enabled compressors: {csv(opts)}")
        self.enable_compressor("none")

    def enable_compressor(self, compressor: str) -> None:
        self._compress = compression.get_compressor(compressor)
        self.compressor = compressor
        log(f"enable_compressor({compressor}): {self._compress}")

    def encode(self, packet_in: Packet) -> list[NetPacketType]:
        """
        Given a packet (tuple or list of items), converts it for the wire.
        This method returns all the binary packets to send, as an array of:
        (index, compression_level and compression flags, binary_data)
        The index, if positive indicates the item to populate in the packet
        whose index is zero.
        ie: ["blah", [large binary data], "hello", 200]
        may get converted to:
        ```
        [
            (1, compression_level, [large binary data now lz4 compressed]),
            (0,                 0, rencoded(["blah", '', "hello", 200]))
        ]
        ```
        """
        packets: list[NetPacketType] = []
        packet = list(packet_in)
        packet_type = str(packet[0])
        log(f"encode({packet_type}, ...)")
        inlined_size = 0
        for i, item in enumerate(packet):
            if item is None:
                raise TypeError(f"invalid None value in {packet_type!r} packet at index {i}")
            if isinstance(item, IntEnum):
                if first_time(f"enum-{packet_type}-%s" % type(item)):
                    log.warn(f"Warning: found IntEnum value in {packet_type!r} packet at index {i}")
                packet[i] = int(item)
                continue
            if isinstance(item, (int, bool, Mapping, Sequence)):
                continue
            if isinstance(item, Enum):
                packet[i] = str(item)
                continue
            try:
                size = len(item)
            except TypeError as e:
                raise TypeError(f"invalid type {type(item)} in {packet_type!r} packet at index {i}: {e}") from None
            if isinstance(item, Compressible):
                # this is a marker used to tell us we should compress it now
                # (used by the client for clipboard data)
                item = item.compress()
                packet[i] = item
                # (it may now be a "Compressed" item and be processed further)
            if isinstance(item, memoryview):
                if self.encoder != "rencodeplus":
                    packet[i] = item.tobytes()
                continue
            if isinstance(item, LargeStructure):
                packet[i] = item.data
                continue
            if isinstance(item, Compressed):
                # already compressed data (usually pixels, cursors, etc)
                if self.chunks and (not item.can_inline or size > INLINE_SIZE):
                    il = 0
                    if isinstance(item, LevelCompressed):
                        # unlike `Compressed` (usually pixels, decompressed in the paint thread),
                        # `LevelCompressed` is decompressed by the network layer,
                        # so we must tell it how to do that and using the level flag:
                        il = item.level
                    packets.append((0, i, il, item.data))
                    packet[i] = b''
                else:
                    # data is small enough, inline it:
                    packet[i] = item.data
                    if isinstance(item.data, memoryview) and self.encoder != "rencodeplus":
                        packet[i] = item.data.tobytes()
                    inlined_size += size
                continue
            if self.chunks and isinstance(item, bytes) and self.compression_level > 0 and size > LARGE_PACKET_SIZE:
                log.warn("Warning: found a large uncompressed item")
                log.warn(f" in packet {packet_type!r} at position {i}: {len(item)} bytes")
                # add new binary packet with large item:
                cl, cdata = self._compress(item, self.compression_level)
                packets.append((0, i, cl, cdata))
                # replace this item with an empty string placeholder:
                packet[i] = ''
                continue
            if not isinstance(item, (str, bytes)):
                log.warn(f"Warning: unexpected data type {type(item)}")
                log.warn(f" in {packet_type!r} packet at position {i}: {repr_ellipsized(item)}")
        # now the main packet (or what is left of it):
        self.output_stats[packet_type] = self.output_stats.get(packet_type, 0) + 1
        return self.do_encode(packet, packets, inlined_size)

    def do_encode(self, packet: list[PacketElement], packets: list[NetPacketType], inlined_size: int):
        try:
            main_packet, proto_flags = self._encoder(packet)
        except Exception:
            if self._closed:
                return []
            log.error(f"Error: failed to encode packet: {packet}", exc_info=True)
            from xpra.net.protocol.check import verify_packet
            verify_packet(packet)
            raise
        packet_type = str(packet[0])
        size = len(main_packet)
        if self.chunks and size > (LARGE_PACKET_SIZE + inlined_size) and packet_type not in self.large_packets:
            log.warn("Warning: found large packet")
            log.warn(f" {packet_type!r} packet is {size} bytes: ")
            log.warn(" argument types: %s", csv(type(x) for x in packet[1:]))
            log.warn(" sizes: %s", csv(len(strtobytes(x)) for x in packet[1:]))
            log.warn(f" packet: {repr_ellipsized(packet, limit=4096)}")
        # compress, but don't bother for small packets:
        level = 0
        if self.compression_level > 0 and size > MIN_COMPRESS_SIZE + inlined_size and packet_type not in NO_COMPRESS_PACKET_TYPES:
            try:
                compress = self._compress
                preferred = PACKET_COMPRESSORS.get(packet_type)
                if preferred in self.remote_compressors and compression.use(preferred):
                    compress = compression.get_compressor(preferred)
                cl, cdata = compress(main_packet, self.compression_level)
                if len(cdata) < size:
                    level, main_packet = cl, cdata
                if LOG_RAW_PACKET_SIZE and packet_type != "logging":
                    log.info(f"         {packet_type!r:<32}: %i bytes compressed, from %i", len(main_packet), size)
            except Exception as e:
                log.error(f"Error compressing {packet_type!r} packet")
                log.estr(e)
                raise
        packets.append((proto_flags, 0, level, main_packet))
        may_log_packet(True, packet_type, packet)
        if LOG_RAW_PACKET_SIZE and packet_type != "logging":
            raw_payloads_sizes = tuple(HEADER_SIZE + len(netpacket[3]) for netpacket in packets)
            payload_size = HEADER_SIZE + len(main_packet)
            log.info(f"sending  {packet_type!r:<32}: %i bytes, raw: %s", payload_size, raw_payloads_sizes)
        return packets

    def set_compression_level(self, level: int) -> None:
        # this may be used next time encode() is called
        if level < 0 or level > 10:
            raise ValueError(f"invalid compression level: {level} (must be between 0 and 10")
        self.compression_level = level

    def _io_thread_loop(self, name: str, callback: Callable) -> None:
        try:
            log(f"io_thread_loop({name}, {callback}) loop starting")
            while not self._closed and callback():
                "wait for an exit condition"
            log(f"io_thread_loop({name}, {callback}) loop ended, closed={self._closed}")
        except ConnectionClosedException as e:
            log(f"{self._conn} closed in {name} loop", exc_info=True)
            if not self._closed:
                # ConnectionClosedException means the warning has been logged already
                self._connection_lost(str(e))
        except OSError as e:
            if not self._closed:
                self._internal_error(f"{name} connection {e} reset", exc_info=e.args[0] not in ABORT)
        except Exception as e:
            # can happen during close(), in which case we just ignore:
            if not self._closed:
                log.error(f"Error: {name} on {self._conn} failed: {type(e)}", exc_info=True)
                self.close()

    def flush_write_queue(self) -> None:
        while self._write_queue.qsize() and not self._closed:
            if not self._write():
                return

    def _write_thread_loop(self) -> None:
        self._io_thread_loop("write", self._write)

    def _write(self) -> bool:
        items = self._write_queue.get()
        # Used to signal that we should exit:
        if not items:
            log("write thread: empty marker, exiting")
            self.close()
            return False
        buffers, packet_type, synchronous, more, on_written = items
        if on_written:
            conn = self._conn
            if write_with_callback := getattr(conn, "write_with_callback", None):
                write_with_callback(b"".join(buffers), packet_type, on_written)
                self.output_packetcount += 1
                self.output_raw_packetcount += 1
                return True
        written = self.write_items(buffers, packet_type, synchronous, more)
        if on_written:
            if written:
                on_written()
            elif not self._closed:
                self.close("final write failed")
        return not self._closed

    def write_items(self, buf_data, packet_type: str | int = "", synchronous: bool = True, more: bool = False) -> bool:
        conn = self._conn
        if not conn:
            return False
        try:
            if more or len(buf_data) > 1:
                conn.set_nodelay(False)
            if len(buf_data) > 1:
                conn.set_cork(True)
        except OSError:
            log("write_items(..)", exc_info=True)
            if not self._closed:
                raise
        written = False
        try:
            written = self.write_buffers(buf_data, packet_type, synchronous)
        except TypeError:
            log("%s%s", self.write_buffers, (buf_data, packet_type, synchronous), exc_info=True)
            log.error(f"Error writing {packet_type!r} packet to {conn!r}")
            log.error(" data=%s (%s)", Ellipsizer(buf_data), type(buf_data))
        try:
            if len(buf_data) > 1:
                conn.set_cork(False)
            if not more:
                conn.set_nodelay(True)
        except OSError:
            log("write_items(..)", exc_info=True)
            if not self._closed:
                raise
        return written

    def write_buffers(self, buf_data, packet_type: str | int, _synchronous: bool) -> bool:
        con = self._conn
        if not con:
            return False
        if len(buf_data) > 1 and packet_type in getattr(con, "datagram_packet_types", ()):
            # the connection decides whether to send a datagram or use the stream for each write,
            # so all the items of the packet must be written in one go:
            buf_data = (b"".join(memoryview_to_bytes(buf) for buf in buf_data), )
        for buf in buf_data:
            while buf and not self._closed:
                written = con.write(buf, packet_type)
                # example test code, for sending small chunks very slowly:
                # written = con.write(buf[:1024])
                # import time
                # time.sleep(0.05)
                if written:
                    buf = buf[written:]
                    self.output_raw_packetcount += 1
            if buf:
                return False
        self.output_packetcount += 1
        return True

    def recv_into(self, buf) -> int:
        if self._pre_read:
            data = self._pre_read.pop(0)
            n = min(len(data), len(buf))
            log("recv_into() using pre_read value: %r", Ellipsizer(data[:n]))
            buf[:n] = data[:n]
            if n < len(data):
                self._pre_read.insert(0, data[n:])
            return n
        conn = self._conn
        if not conn:
            return 0
        try:
            n = conn.recv_into(buf)
        except ConnectionClosedException as e:
            eventlog("recv_into() connection closed: %s", e)
            return 0
        if n:
            self.input_raw_packetcount += 1
        return n

    def read_exact(self, size: int) -> memoryview | None:
        data = bytearray(size)
        view = memoryview(data)
        pos = 0
        while pos < size and not self._closed:
            n = self.recv_into(view[pos:])
            if not n:
                eventlog("read_exact(%i) eof at %i", size, pos)
                return None
            pos += n
        return view

    def read_header(self) -> bytes | None:
        if self.wait_for_header:
            data = bytearray()
            buf = bytearray(self.read_buffer_size)
            while not self._closed:
                n = self.recv_into(buf)
                if not n:
                    return None
                data += buf[:n]
                max_data_size = 256*1024
                pos = find_xpra_header(data, max_data_size=max_data_size)
                eventlog("waiting for xpra header: pos=%i (len=%i max=%i data=%s)",
                         pos, len(data), self.abs_max_packet_size, Ellipsizer(data))
                if pos < 0:
                    continue
                end = pos + HEADER_SIZE
                self.wait_for_header = False
                if end < len(data):
                    self._pre_read.insert(0, bytes(data[end:]))
                return bytes(data[pos:end])
            return None
        header = self.read_exact(HEADER_SIZE)
        if header is None:
            return None
        return bytes(header)

    def _internal_error(self, message="", exc=None, exc_info=False) -> None:
        eventlog("_internal_error(%r, %r, %r)", message, exc, exc_info)
        # log exception info with last log message
        if self._closed:
            return
        ei = exc_info
        if exc:
            ei = None  # log it separately below
        log.error(f"Error: {message}", exc_info=ei)
        if exc:
            log.error(f" {exc}", exc_info=exc_info)
        self.idle_add(self._connection_lost, message)

    def _connection_lost(self, message="", exc_info=False) -> bool:
        eventlog(f"connection lost: {message}", exc_info=exc_info)
        self.close(message)
        return False

    def read_eof(self) -> None:
        self.idle_add(self.close)

    def application_data_allowed(self) -> bool:
        return not self._closed

    def invalid(self, msg: str, data: SizedBuffer) -> None:
        message = single_line(truncate(msg, MAX_DISCONNECT_MESSAGE))
        if eventlog.is_debug_enabled():
            eventlog("invalid: %s, full packet data (%i bytes): %s", message, len(data), hexstr(data))
        self.idle_add(self._process_packet_cb, self, Packet(INVALID, msg, data))
        # Then hang up:
        self.timeout_add(1000, self._connection_lost, message)

    def gibberish(self, msg: str, data: SizedBuffer) -> None:
        message = single_line(truncate(msg, MAX_DISCONNECT_MESSAGE))
        if eventlog.is_debug_enabled():
            eventlog("gibberish: %s, full packet data (%i bytes): %s", message, len(data), hexstr(data))
        self.idle_add(self._process_packet_cb, self, Packet(GIBBERISH, msg, data))
        # Then hang up:
        self.timeout_add(self.hangup_delay, self._connection_lost, message)

    # delegates to invalid_header()
    # (so this can more easily be intercepted and overridden)
    def invalid_header(self, proto, data: SizedBuffer, msg="invalid packet header") -> None:
        eventlog("invalid_header(%s, %i bytes: %s)",
                 single_line(truncate(msg, MAX_DISCONNECT_MESSAGE)), len(data), Ellipsizer(data[:128]))
        self._invalid_header(proto, data, msg)

    def _invalid_header(self, proto, data: SizedBuffer, msg="invalid packet header") -> None:
        log("invalid_header(%s, %s bytes: '%s', %s)",
            proto, len(data), single_line(truncate(msg, MAX_DISCONNECT_MESSAGE)), Ellipsizer(data[:128]))
        if guess := guess_packet_type(data):
            err = f"{msg}: {guess}"
        else:
            err = "%s: 0x%s" % (msg, hexstr(data[:HEADER_SIZE]))
            if len(data) > 1:
                err += " read buffer=%s (%i bytes)" % (repr_ellipsized(data[:128]), len(data))
        self.gibberish(err, data)

    def _read_parse_thread_loop(self) -> None:
        log("read_parse_thread_loop starting")
        # The connection may have been closed or transferred before this thread runs.
        conn = self._conn
        if conn is None:
            return
        install_parse_thread_seccomp(conn.socktype)
        try:
            self.do_read_parse_thread_loop()
        except Exception as e:
            if self._closed:
                return
            self._internal_error("error in network packet reading/parsing", e, exc_info=True)

    def channel_error(self, message: str) -> None:
        if not self._closed:
            self.error = ExitCode.ENCRYPTION
            self._internal_error(message)

    def do_channel_handshake(self) -> bool:
        """
        Sets up the encryption, before sending or receiving any packets.
        This runs on the parse thread, the login timeout applies.
        """
        channel = self.secure_channel
        plaintext_header = b""

        def send(message: bytes) -> None:
            header = pack_header(FLAGS_CIPHER, 0, 0, len(message))
            self.raw_write(self.add_frame_header("encryption", [header + message]), "encryption")

        def receive(size: int) -> bytes:
            nonlocal plaintext_header
            header = self.read_header()
            if not header:
                raise ConnectionClosedException("the connection was closed during the encryption handshake")
            if header[0] != PACKET_HEADER_CHAR or header[1] != FLAGS_CIPHER:
                plaintext_header = header
                raise ValueError("the other end is not using encryption")
            if channel.get_sealed_size(header) != size:
                raise ValueError("invalid encryption handshake message size")
            message = self.read_exact(size)
            if message is None:
                raise ConnectionClosedException("the connection was closed during the encryption handshake")
            return bytes(message)

        try:
            channel.handshake(send, receive)
        except Exception as e:
            cryptolog("do_channel_handshake()", exc_info=True)
            if plaintext_header and not channel.initiator:
                self.send_encryption_required(plaintext_header)
                # the server may be able to handle it, ie: http requests
                self.invalid_header(self, plaintext_header, str(e))
            elif not isinstance(e, ConnectionClosedException):
                self.channel_error(str(e))
            elif channel.initiator:
                # the server does not tell us why it rejects us:
                self.channel_error(f"{e}, verify the key or password")
            else:
                self.read_eof()
            return False
        cryptolog("%s is ready", channel)
        self._ready_to_send.set()
        return True

    def send_encryption_required(self, header: bytes) -> None:
        # tell xpra clients why we are going to close the connection, this is not encrypted:
        if guess_packet_type(header) == "xpra":
            packet = packet_encoding.pack_one_packet((CONNECTION_CLOSE, "this server requires encryption"))
            self.raw_write(self.add_frame_header(CONNECTION_CLOSE, [packet]), CONNECTION_CLOSE)

    def read_encrypted(self, header: bytes) -> tuple[bytes, SizedBuffer] | None:
        """ Returns the packet header and data found in the encrypted chunk that starts with `header` """
        channel = self.secure_channel
        try:
            size = channel.get_sealed_size(header)
            if size > self.max_packet_size + channel.MAX_OVERHEAD:
                raise ValueError(f"packet size requested is {size} but maximum allowed is {self.max_packet_size}")
            data = self.read_exact(size)
            if data is None:
                eventlog("parse thread: eof during encrypted payload, exiting")
                self.read_eof()
                return None
            return channel.open(header, data)
        except ValueError as e:
            self.channel_error(f"{e}")
            return None

    def do_read_parse_thread_loop(self) -> None:
        """
            Read and process individual network packets.
            The packet header is read first, then the reception buffer is allocated
            using the payload size from the header and filled using recv_into.
            If the connection is encrypted, then the real header and data are found in this payload.
            Optionally decompress this data and re-construct the one
            python-object-packet from potentially multiple packets (see packet_index).
            The 8 bytes packet header gives us information on the packet index, packet size and compression.
            The actual processing of the packet is done via the callback process_packet_cb,
            this will be called from this parsing thread so any calls that need to be made
            from the UI thread will need to use a callback (usually via 'idle_add')
        """
        if self.secure_channel and not self.do_channel_handshake():
            return
        state = ReceiveState()
        while not self._closed:
            header = self.read_header()
            if not header:
                eventlog("parse thread: eof marker, exiting")
                self.read_eof()
                return
            payload = None
            if self.secure_channel:
                decrypted = self.read_encrypted(header)
                if decrypted is None:
                    return
                header, payload = decrypted
            if header[0] != PACKET_HEADER_CHAR:
                self.invalid_header(self, header, f"invalid packet header byte {hex(header[0])}")
                return
            info = self.parse_packet_header(header)
            if info is None:
                return
            if payload is None:
                payload = self.read_exact(info.payload_size)
            if payload is None:
                eventlog("parse thread: eof during payload, exiting")
                self.read_eof()
                return
            if not self.process_payload(state, info, payload):
                return

    def process_datagram(self, record: SizedBuffer) -> None:
        """
        Datagrams may be lost or re-ordered, so each one must be a complete packet.
        Invalid or unwanted datagrams are dropped without closing the connection.
        This is called from the thread that receives the datagrams (ie: the asyncio loop thread).
        """
        if not self.application_data_allowed():
            return
        if not self.datagram_packet_types:
            self.datagram_stats["dropped"] += 1
            return
        try:
            packet = self.parse_datagram(record)
        except Exception as e:
            self.datagram_stats["invalid"] += 1
            log("parse_datagram(%s)", Ellipsizer(record), exc_info=True)
            if first_time(f"invalid-datagram-{self._conn}"):
                log.warn(f"Warning: invalid datagram dropped: {e}")
            return
        packet_type = packet.get_type()
        if packet_type not in self.datagram_packet_types:
            self.datagram_stats["dropped"] += 1
            log("datagram %r dropped, accepted packet types: %s", packet_type, self.datagram_packet_types)
            return
        if not self.application_data_allowed():
            return
        self.datagram_stats["received"] += 1
        self.input_stats[packet_type] = self.input_stats.get(packet_type, 0) + 1
        self.input_packetcount += 1
        self._process_packet_cb(self, packet)

    def parse_datagram(self, record: SizedBuffer) -> Packet:
        """
        One-shot parsing of a datagram record:
        a single xpra chunk (no raw chunks), not encrypted, optionally compressed.
        Raises an exception if the record is not valid.
        """
        if len(record) < HEADER_SIZE:
            raise ValueError(f"datagram too small: {len(record)} bytes")
        if record[0] != PACKET_HEADER_CHAR:
            raise ValueError(f"invalid packet header byte {hex(record[0])}")
        _, protocol_flags, compression_level, packet_index, data_size = unpack_header(record)
        if error := validate_packet_header(protocol_flags, compression_level, packet_index, modern=True):
            raise ValueError(f"invalid packet header: {error}")
        if packet_index:
            raise ValueError(f"datagrams cannot contain raw chunks (index {packet_index})")
        if protocol_flags & FLAGS_CIPHER:
            raise ValueError("datagrams cannot be encrypted")
        if data_size != len(record) - HEADER_SIZE:
            raise ValueError(f"datagram size mismatch: header says {data_size} bytes, found {len(record) - HEADER_SIZE}")
        data = memoryview(record)[HEADER_SIZE:]
        if compression_level:
            data = decompress(data, compression_level, self.max_decompressed_size)
        return Packet(*decode(data, protocol_flags))

    def parse_packet_header(self, header: bytes) -> PacketReadInfo | None:
        # format: struct.pack(b'cBBBL', ...) - HEADER_SIZE bytes
        _, protocol_flags, compression_level, packet_index, data_size = unpack_header(header)

        if protocol_flags == FLAGS_CIPHER and packet_index == 0:
            self.invalid_header(self, header, "the other end is using encryption, but it is not enabled here")
            return None
        if error := validate_packet_header(protocol_flags, compression_level, packet_index,
                                           modern=True):
            self.invalid_header(self, header, f"invalid packet header: {error}")
            return None
        if packet_index == 0:
            # raw chunks don't carry the encoder flag, only main packets do:
            self._last_flags = protocol_flags
            self._last_compression = compression_level

        # sanity check size (will often fail if not an xpra client):
        if data_size > self.abs_max_packet_size:
            self.invalid_header(self, header, f"invalid size in packet header: {data_size}")
            return None

        if packet_index >= 16:
            self.invalid_header(self, header, f"invalid packet index: {packet_index}")
            return None
        if packet_index and not self.allow_raw_chunks:
            self.invalid_header(self, header, "raw packet chunks are not allowed before the hello is accepted")
            return None

        if protocol_flags & FLAGS_CIPHER:
            if not self.cipher_in_name:
                cryptolog.warn("Warning: received cipher block,")
                cryptolog.warn(" but we don't have a cipher to decrypt it with,")
                cryptolog.warn(" not an xpra client?")
                self.invalid_header(self, header, "invalid encryption packet flag (no cipher configured)")
                return None
            if self.cipher_in_block_size == 0:
                padding_size = 0
            else:
                padding_size = self.cipher_in_block_size - (data_size % self.cipher_in_block_size)
                if self.cipher_in_always_pad and padding_size == 0:
                    padding_size = self.cipher_in_block_size
            payload_size = data_size + padding_size
        else:
            padding_size = 0
            payload_size = data_size
        if payload_size <= 0:
            raise ValueError(f"invalid payload size {payload_size} for header {header!r}")

        if payload_size > self.max_packet_size:
            msg = f"packet size requested is {payload_size} but maximum allowed is {self.max_packet_size}"
            self.invalid_header(self, header, msg)
            return None
        return PacketReadInfo(protocol_flags, compression_level, packet_index,
                              data_size, padding_size, payload_size)

    def process_payload(self, state: ReceiveState, info: PacketReadInfo, raw_data: SizedBuffer) -> bool:
        data = raw_data
        # decrypt if needed:
        if self.cipher_in_name:
            if not info.protocol_flags & FLAGS_CIPHER:
                self.invalid("unencrypted packet dropped", data)
                return False
            data = self.decrypt(raw_data, info.padding_size)
            if not data:
                return False

        # uncompress if needed:
        if info.compression_level > 0:
            try:
                data = decompress(data, info.compression_level, self.max_decompressed_size)
            except InvalidCompressionException as e:
                self.invalid(f"invalid compression: {e}", data)
                return False
            except Exception as e:
                ctype = compression.get_compression_type(info.compression_level)
                msg = f"{ctype} packet decompression failed"
                log(msg, exc_info=True)
                if self.cipher_in:
                    msg += " (invalid encryption key?)"
                else:
                    # only include the exception text when not using encryption
                    # as this may leak crypto information:
                    msg += f" {e}"
                del e
                self.gibberish(msg, data)
                return False

        if self._closed:
            return False

        if info.packet_index > 0:
            if info.packet_index in state.raw_packets:
                self.invalid(f"duplicate raw packet at index {info.packet_index}", data)
                return False
            # raw packet, store it and continue:
            state.raw_packets[info.packet_index] = data
            if len(state.raw_packets) >= 4:
                self.invalid(f"too many raw packets: {len(state.raw_packets)}", data)
                return False
            # we know for sure that another packet should follow immediately
            # the one with packet_index=0 for this raw packet
            self.receive_pending = True
            return True
        # final packet (packet_index==0), decode it:
        try:
            decoded = decode(data, info.protocol_flags)
            if not isinstance(decoded, (list, tuple)):
                raise TypeError(f"decoded packet is a {type(decoded).__name__}, expected a list or tuple")
            packet = list(decoded)
        except InvalidPacketEncodingException as e:
            self.invalid(f"invalid packet encoding: {e}", data)
            return False
        except (ValueError, TypeError, IndexError) as e:
            etype = packet_encoding.get_packet_encoding_type(info.protocol_flags)
            log.error("Error parsing %s packet: %s", etype, single_line(truncate(str(e), MAX_DISCONNECT_MESSAGE)))
            if self._closed:
                return False
            eventlog("failed to parse %s packet: packet_index=%i, payload_size=%i",
                     etype, info.packet_index, info.payload_size, exc_info=True)
            self.may_log_stats()
            self.gibberish(f"failed to parse {etype} packet", data)
            return False

        if self._closed:
            return False
        payload_size = len(data)
        # add any raw packets back into it:
        if state.raw_packets:
            for index, raw_packet_data in state.raw_packets.items():
                if index >= len(packet):
                    self.invalid(f"invalid raw packet index {index} for packet of length {len(packet)}", data)
                    return False
                if packet[index]:
                    self.invalid(f"raw packet index {index} does not reference an empty packet value", data)
                    return False
                # replace placeholder with the raw_data packet data:
                packet[index] = raw_packet_data
                payload_size += len(raw_packet_data)
            state.raw_packets = {}

        try:
            wrapped = Packet(*packet)
        except (TypeError, ValueError) as e:
            log.error("Error parsing packet: %s", single_line(truncate(str(e), MAX_DISCONNECT_MESSAGE)))
            log("Error constructing parsed packet", exc_info=True)
            self.invalid("invalid packet structure", data)
            return False
        if error := packet_structure_error(wrapped):
            self.invalid(f"invalid packet structure: {error}", data)
            return False
        packet_type = wrapped.get_type()
        if packet_type in LOCAL_PACKET_TYPES:
            self.invalid(f"invalid packet type {packet_type!r}", data)
            return False
        if not self.application_data_allowed():
            return False
        self.input_stats[packet_type] = self.input_stats.get(packet_type, 0) + 1
        if LOG_RAW_PACKET_SIZE and packet_type != "logging":
            log.info(f"received {packet_type:<32}: %i bytes", HEADER_SIZE + payload_size)
        self.input_packetcount += 1
        self.receive_pending = not bool(info.protocol_flags & FLAGS_FLUSH)
        log("processing packet %s for %s", packet_type, self)
        self._process_packet_cb(self, wrapped)
        return True

    def do_flush_then_close(self, encoder: Callable | None = None,
                            last_packet=None,
                            done_callback: Callable = noop) -> None:  # pylint: disable=method-hidden
        """Try to flush the write queue and queue a final packet before closing."""
        with self._threading_lock:
            if self._flush_started:
                return
            self._flush_started = True
            write_lock = self._write_lock
        eventlog("flush_then_close%s closed=%s", (encoder, last_packet, done_callback), self._closed)
        if not self._ready_to_send.is_set():
            # we can't send anything before the encryption is ready
            last_packet = None
        if self._closed or write_lock is None or not write_lock.acquire(timeout=0.1):
            try:
                self.close()
            finally:
                done_callback()
            return

        def finish() -> None:
            try:
                self.close()
            finally:
                # clean() may already have cleared self._write_lock.
                write_lock.release()
                done_callback()

        deadline = monotonic() + 1
        packet_queued = False
        packet_written = Event()

        def flush_pending() -> bool:
            nonlocal deadline, packet_queued
            if self._closed or monotonic() >= deadline:
                return False
            if packet_queued:
                return not packet_written.is_set()
            if not self._write_queue.empty():
                return True
            if not last_packet:
                return False
            if encoder:
                packet_type = last_packet[0]
                items = self.format_chunks(packet_type, encoder(last_packet))
            else:
                packet_type = "flush-then-close"
                items = (last_packet,)
            self.raw_write(items, packet_type, synchronous=encoder is None, on_written=packet_written.set, block=False)
            packet_queued = True
            deadline = monotonic() + 5
            return not packet_written.is_set()

        def claim_pending_flush() -> bool:
            with self._threading_lock:
                # Either the timer or close() takes ownership of the pending flush.
                if self._finish_flush is not finish:
                    return False
                self._finish_flush = noop
                return True

        def resume() -> None:
            if claim_pending_flush():
                poll()

        def poll() -> None:
            with log.trap_error("Error flushing the write queue for %s", self):
                if flush_pending():
                    with self._threading_lock:
                        pending = not self._closed
                        if pending:
                            self._finish_flush = finish
                    if pending:
                        try:
                            self.timeout_add(100, resume)
                        except Exception:
                            if claim_pending_flush():
                                raise
                        return
            finish()

        poll()

    def close(self, message="") -> None:
        c = self._conn
        eventlog("Protocol.close(%s) closed=%s, connection=%s", message, self._closed, c)
        if self._closed:
            return
        if not is_main_thread():
            try:
                from xpra.seccomp import thread_state
            except ImportError:
                pass
            else:
                if thread_state.filtered:
                    # Keep transport cleanup (SSH termination, ...) off filtered threads.
                    # Leave the protocol open so main-thread cleanup can still close it
                    # if it runs before this callback and stops the main loop.
                    self.idle_add(self.close, message)
                    return
        with self._threading_lock:
            if self._closed:
                return
            self._closed = True
            c = self._conn
            finish_flush, self._finish_flush = self._finish_flush, noop
        packet_data = (message,) if message else ()
        try:
            if self.error == ExitCode.OK:
                # mirror any transport-supplied exit code onto the protocol so the
                # connection-lost handler can still read it after _conn is cleared:
                self.error = getattr(c, "error", ExitCode.OK)
            self.may_log_stats()
            if c:
                self._conn = None
                with log.trap_error("Error closing %s", c):
                    eventlog("Protocol.close(%s) calling %s", message, c.close)
                    c.close()
            self._auth_cleanup_pending = True
            if is_main_thread():
                self.clean_closed_authenticators()
            else:
                self.idle_add(self.clean_closed_authenticators)
        finally:
            try:
                self.terminate_queue_threads()
                # The connection-lost handler may quit the main loop.
                self.idle_add(self._process_packet_cb, self, Packet(CONNECTION_LOST, *packet_data))
                self.idle_add(self.clean)
            finally:
                try:
                    finish_flush()
                finally:
                    self.close_completed()
        eventlog("Protocol.close(%s) done", message)

    def close_completed(self) -> None:
        """Called once after the transport and queue threads have been shut down."""

    def clean_authenticators(self) -> None:
        cleanup_authenticators(self.authenticators)

    def clean_closed_authenticators(self) -> None:
        # Called on the main thread. A queued or running authentication round
        # can still be using or creating these objects.
        if not self._auth_cleanup_pending or getattr(self, "authentication_pending", False):
            return
        self._auth_cleanup_pending = False
        authenticators, self.authenticators = self.authenticators, ()
        cleanup_authenticators(authenticators)

    def may_log_stats(self, log_fn: Callable = log.info) -> None:
        # noinspection PySimplifyBooleanCheck
        if self._log_stats is False:
            return
        icount = self.input_packetcount
        ocount = self.output_packetcount
        if self._log_stats is None and icount == ocount == 0:
            # no data sent or received, skip logging of stats:
            return
        ibytes = getattr(self._conn, "input_bytecount", -1)
        obytes = getattr(self._conn, "output_bytecount", -1)
        if self._log_stats is None and icount == ocount == 1 and 0 <= ibytes < 1_000 and 0 <= obytes < 1_000_000:
            return
        # pylint: disable=import-outside-toplevel
        from xpra.util.stats import std_unit, std_unit_dec

        def log_count(ptype="received", count: int = 0, bytecount: int = -1) -> None:
            msg = std_unit(count) + f" packets {ptype}"
            if bytecount > 0:
                msg += " (%s bytes)" % std_unit_dec(bytecount)
            log_fn(msg)

        log_count("received", icount, ibytes)
        log_count("sent", ocount, obytes)

    def steal_connection(self, read_callback: Callable[[SizedBuffer], None] = noop):
        # so we can re-use this connection somewhere else
        # (frees all protocol threads and resources)
        # Note: this method can only be used with non-blocking sockets,
        # and if more than one packet can arrive, the read_callback should be used
        # to ensure that no packets get lost.
        # The caller must call wait_for_io_threads_exit() to ensure that this
        # class is no longer reading from the connection before it can re-use it
        eventlog("steal_connection(%r)", read_callback)
        assert not self._closed, "cannot steal a closed connection"
        conn = self._conn
        self._closed = True
        self._conn = None
        if read_callback:
            for data in self._pre_read:
                read_callback(data)
        self._pre_read = []
        if conn:
            # this ensures that we exit the untilConcludes() read/write loop
            conn.set_active(False)
        self.terminate_queue_threads()
        return conn

    def clean(self) -> None:
        # clear all references to ensure we can get garbage collected quickly:
        self._get_packet_cb = no_packet
        self._encoder = noop
        self._write_thread = None
        self._read_parser_thread = None
        self._write_format_thread = None
        self._process_packet_cb = noop
        self._compress = noop
        self._write_lock = None
        self._conn = None  # should be redundant
        self.source_has_more = noop

    def terminate_queue_threads(self) -> None:
        eventlog("terminate_queue_threads()")
        # the format thread will exit:
        self._get_packet_cb = no_packet
        self._ready_to_send.set()
        self._source_has_more.set()
        # make all the queue based threads exit by adding the empty marker:
        # write queue:
        owq = self._write_queue
        self._write_queue = exit_queue()
        force_flush_queue(owq)
        # just in case the read thread is waiting again:
        self._source_has_more.set()
