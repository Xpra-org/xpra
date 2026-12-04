# This file is part of Xpra.
# Copyright (C) 2013 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import socket
from time import sleep, time, monotonic
from queue import Empty, Queue
from typing import Any
from collections.abc import Callable, Iterable

from xpra.audio.common import AUDIO_DATA_PACKET
from xpra.net.net_util import get_network_caps
from xpra.net.compression import Compressed, compressed_wrapper, MIN_COMPRESS_SIZE
from xpra.net.packet_type import (
    INFO_RESPONSE, CHALLENGE, WINDOW_ICON, FILE_SEND, FILE_SEND_CHUNK, CURSOR_DATA,
    CONNECTION_LOST, CONNECTION_CLOSE, POINTER_DEVICES,
)
from xpra.net.common import Packet, FULL_INFO, BACKWARDS_COMPATIBLE
from xpra.net.constants import MAX_PACKET_SIZE, ConnectionMessage
from xpra.net.digest import get_salt, gendigest, get_caps as get_digest_caps
from xpra.util.parsing import str_to_bool, parse_number
from xpra.os_util import get_hex_uuid, gi_import, get_machine_id
from xpra.exit_codes import ExitValue
from xpra.util.objects import typedict
from xpra.util.str_fn import csv, Ellipsizer, nicestr
from xpra.util.env import envint, envbool
from xpra.util.version import XPRA_VERSION, vparts, get_platform_info
from xpra.common import skipkeys
from xpra.log import Logger

GLib = gi_import("GLib")

log = Logger("proxy")

PROXY_QUEUE_SIZE = envint("XPRA_PROXY_QUEUE_SIZE", 0)
PASSTHROUGH_AUTH = envbool("XPRA_PASSTHROUGH_AUTH", True)

PING_INTERVAL = max(1, envint("XPRA_PROXY_PING_INTERVAL", 5)) * 1000
PING_WARNING = max(5, envint("XPRA_PROXY_PING_WARNING", 5))
PING_TIMEOUT = max(5, envint("XPRA_PROXY_PING_TIMEOUT", 90))
# Peers can send either spelling regardless of the proxy compatibility mode.
PING_ECHO_TYPES = ("ping-echo", "ping_echo")

CLIENT_REMOVE_CAPS = ("cipher", "challenge", "digest", "aliases", "compression", "lz4", "lz0", "zlib")
CLIENT_REMOVE_CAPS_CHALLENGE = ("cipher", "digest", "aliases", "compression", "lz4", "lz0", "zlib")

# draw packets can arrive under the current name or the legacy one:
DRAW_PACKETS = ("window-draw", "draw") if BACKWARDS_COMPATIBLE else ("window-draw", )


def number(k, v) -> int:
    return parse_number(int, k, v)


SESSION_OPTION_WHITELIST: dict[str, Callable] = {
    "compression_level": number,
    "lz4": str_to_bool,
    "rencodeplus": str_to_bool,
}


def sanitize_session_options(options: dict[str, str]) -> dict[str, Any]:
    d = {}
    for k, v in options.items():
        parser = SESSION_OPTION_WHITELIST.get(k)
        if parser:
            log("trying to add %s=%s using %s", k, v, parser)
            try:
                d[k] = parser(k, v)
            except Exception as e:
                log.warn("failed to parse value %s for %s using %s: %s", v, k, parser, e)
    return d


def replace_packet_item(packet: Packet,
                        index: int,
                        new_value: Compressed | str | dict | int) -> Packet:
    # make the packet data mutable and replace the contents at `index`:
    assert index > 0
    lpacket = list(packet)
    lpacket[index] = new_value
    # Packet(packet_type, *data) — unpack rather than passing the list as
    # a single argument (which would bind it to packet_type and fail).
    return Packet(*lpacket)


# noinspection PyMethodMayBeStatic
class ProxyInstance:

    def __init__(self, session_options: dict[str, str],
                 pings: int,
                 disp_desc: dict, cipher: str, cipher_mode: str, encryption_key: bytes, caps: typedict):
        self.session_options = session_options
        self.pings = pings
        self.disp_desc = disp_desc
        self.cipher = cipher
        self.cipher_mode = cipher_mode
        self.encryption_key = encryption_key
        self.caps = caps
        log("ProxyInstance%s", (
            session_options,
            disp_desc, cipher, cipher_mode, encryption_key,
            "%s: %s.." % (type(caps), Ellipsizer(caps))))
        self.uuid: str = get_hex_uuid()
        self.client_protocol = None
        self.client_has_more = False
        self.server_protocol = None
        self.server_has_more = False
        # ping handling:
        self.client_last_ping: float = 0
        self.server_last_ping: float = 0
        self.client_last_ping_echo: float = 0
        self.server_last_ping_echo: float = 0
        self.client_last_ping_latency: float = 0
        self.server_last_ping_latency: float = 0
        self.client_ping_timer = 0
        self.server_ping_timer = 0
        self.client_challenge_packet: tuple = ()
        self.exit = False
        self.server_packets: Queue[Packet] = Queue(PROXY_QUEUE_SIZE)
        self.client_packets: Queue[Packet] = Queue(PROXY_QUEUE_SIZE)
        # gathered now, because `filter_caps` runs on the network parse threads,
        # whose seccomp filter does not allow reading '/etc/machine-id' or calling `uname`:
        self.proxy_info: dict[str, Any] = {
            "session-type": "proxy",
            "machine-id": get_machine_id(),
            "version": vparts(XPRA_VERSION, FULL_INFO + 1),
        }
        if FULL_INFO > 0:
            self.proxy_info["hostname"] = socket.gethostname()
            # same format and filtering as the client's own platform caps:
            pi = get_platform_info()
            if FULL_INFO < 2:
                pi = skipkeys(pi, "release", "sysrelease", "platform", "processor", "architecture")
            self.proxy_info["platform"] = pi

    def is_alive(self) -> bool:
        return not self.exit

    def log_start(self) -> None:
        assert self.client_protocol and self.server_protocol
        log.info("started %s", self)
        log.info(" for client %s", self.client_protocol._conn)
        log.info(" and server %s", self.server_protocol._conn)

    def run(self) -> ExitValue:
        # server connection tweaks:
        # packets forwarded to the server (client -> server direction):
        self.server_protocol.large_packets += [POINTER_DEVICES, "keymap-changed", "server-settings"]
        # packets forwarded to the client (server -> client direction) - draw packets
        # and window icons flow this way, so their large-packet exemption belongs on
        # the client protocol (where they are actually sent):
        self.client_protocol.large_packets += [WINDOW_ICON, INFO_RESPONSE, *DRAW_PACKETS]
        if self.caps.boolget("file-transfer"):
            file_large = [FILE_SEND, FILE_SEND_CHUNK]
            if BACKWARDS_COMPATIBLE:
                file_large += ["send-file", "send-file-chunk"]
            self.server_protocol.large_packets += file_large
            self.client_protocol.large_packets += file_large
        # the client's requested level has already been capped by the proxy's own setting
        # when its hello was processed, session options can only lower it further:
        level = self.client_protocol.compression_level
        level = min(level, sanitize_session_options(self.session_options).get("compression_level", level))
        self.server_protocol.set_compression_level(max(0, level))
        self.server_protocol.enable_default_encoder()

        self.start_network_threads()
        self.schedule_client_ping()

        self.send_hello()
        return 0

    def start_network_threads(self) -> None:
        raise NotImplementedError()

    ################################################################################

    def close_connections(self, skip_proto, *reasons) -> None:
        for proto in (self.client_protocol, self.server_protocol):
            if proto and proto != skip_proto:
                log("sending disconnect to %s", proto)
                rstr = [nicestr(reason) for reason in reasons]
                proto.send_disconnect([ConnectionMessage.SERVER_SHUTDOWN] + rstr)
        # wait for connections to close down cleanly before we exit
        cp = self.client_protocol
        sp = self.server_protocol
        for i in range(10):
            if cp.is_closed() and sp.is_closed():
                return
            if i == 0:
                log("waiting for network connections to close")
            elif i == 1:
                log.info("waiting for network connections to close")
            else:
                log("still waiting %i/10 - client.closed=%s, server.closed=%s",
                    i + 1, cp.is_closed(), sp.is_closed())
            sleep(0.1)
        if not cp.is_closed():
            log("proxy instance client connection has not been closed yet:")
            log(" %s", cp)
            cp.close()
        if not sp.is_closed():
            log("proxy instance server connection has not been closed yet:")
            log(" %s", sp)
            sp.close()

    def send_disconnect(self, proto, *reasons) -> None:
        log("send_disconnect(%s, %s)", proto, reasons)
        if proto.is_closed():
            return
        proto.send_disconnect(reasons)
        self.timeout_add(1000, self.force_disconnect, proto)

    def force_disconnect(self, proto) -> None:
        proto.close()

    def stop(self, skip_proto, *reasons) -> None:
        log("stop(%s, %s)", skip_proto, reasons)
        if not self.exit:
            log.info("stopping %s", self)
            for x in reasons:
                log.info(" %s", x)
            self.exit = True
        self.cancel_client_ping_timer()
        self.cancel_server_ping_timer()
        self.close_connections(skip_proto, *reasons)
        self.stopped()

    def stopped(self) -> None:
        pass

    ################################################################################

    def get_proxy_info(self, _proto) -> dict[str, Any]:
        linfo = {}
        if self.client_last_ping_latency:
            linfo["client"] = round(self.client_last_ping_latency)
        if self.server_last_ping_latency:
            linfo["server"] = round(self.server_last_ping_latency)
        return {
            "proxy": {
                "version": vparts(XPRA_VERSION, FULL_INFO + 1),
                "latency": linfo,
            },
        }

    def get_connection_info(self) -> dict[str, Any]:
        return {
            "client": self.client_protocol.get_info(),
            "server": self.server_protocol.get_info(),
        }

    def get_info(self) -> dict[str, Any]:
        return {"connection": self.get_connection_info()}

    ################################################################################

    def send_hello(self, challenge_response=b"", client_salt=b"") -> None:
        hello = self.filter_client_caps()
        if challenge_response:
            hello.update({
                "challenge_response": challenge_response,
                "challenge_client_salt": client_salt,
            })
        hello.setdefault("network", {})["pings"] = self.pings
        self.queue_server_packet(Packet("hello", hello))

    def filter_client_caps(self, remove=CLIENT_REMOVE_CAPS) -> dict:
        fc = self.filter_caps(self.caps, remove, self.server_protocol)
        # the display string may override the username:
        if username := self.disp_desc.get("username"):
            fc["username"] = username
        # update with options provided via config if any:
        fc.update(sanitize_session_options(self.session_options))
        return fc

    def filter_server_caps(self, caps: typedict) -> dict:
        self.server_protocol.enable_encoder_from_caps(caps)
        self.server_protocol.remote_compressors = caps.strtupleget("compressors")
        return self.filter_caps(caps, ("aliases",), self.client_protocol)

    def filter_caps(self, caps: typedict, prefixes: Iterable[str], proto=None) -> dict:
        # removes caps that overrides / does not use:
        pcaps = {}
        removed = []
        for k in caps.keys():
            if any(e for e in prefixes if str(k).startswith(e)):
                removed.append(k)
            else:
                pcaps[k] = caps[k]
        log("filtered out %s matching %s", removed, prefixes)
        # replace the network caps with the proxy's own:
        pcaps |= get_network_caps() | get_digest_caps()
        if self.cipher_mode:
            from xpra.server.subsystem.encryption import proto_crypto_caps
            pcaps |= proto_crypto_caps(proto)
        # then add the proxy info:
        pcaps["proxy"] = dict(self.proxy_info)
        return pcaps

    ################################################################################

    def queue_client_packet(self, packet: Packet) -> None:
        log("queueing client packet: %s (queue size=%s)", packet, self.client_packets.qsize())
        self.client_packets.put(packet)
        self.client_protocol.source_has_more()

    def get_client_packet(self) -> tuple[Packet, bool, bool]:
        # server wants a packet
        try:
            p = self.client_packets.get_nowait()
        except Empty:
            return Packet("none"), True, False
        s = self.client_packets.qsize()
        log("sending to client: %s (queue size=%i)", p[0], s)
        return p, True, s > 0 or self.server_has_more

    def process_client_packet(self, proto, packet: Packet) -> None:
        packet_type = packet.get_type()
        log("process_client_packet: %s", packet_type)
        if packet_type == CONNECTION_LOST:
            self.stop(proto, "client connection lost")
            return
        self.client_has_more = proto.receive_pending
        if packet_type == "hello":
            if BACKWARDS_COMPATIBLE and not self.client_challenge_packet:
                log.warn("Warning: invalid hello packet from client")
                log.warn(" received after initial authentication (dropped)")
                return
            log("forwarding client hello")
            log(" for challenge packet %s", self.client_challenge_packet)
            # update caps with latest hello caps from client:
            self.caps = typedict(packet.get_dict(1))
            # keep challenge data in the hello response:
            hello = self.filter_client_caps(CLIENT_REMOVE_CAPS_CHALLENGE)
            self.queue_server_packet(Packet("hello", hello))
            return
        if packet_type in PING_ECHO_TYPES and self.client_ping_timer and len(packet) >= 7 and packet[6] == self.uuid:
            # this is one of our ping packets:
            # the echo carries our ping timestamp in milliseconds, but we track time in seconds:
            self.client_last_ping_echo = float(packet[1]) / 1000
            self.client_last_ping_latency = 1000 * (monotonic() - self.client_last_ping_echo)
            log("ping-echo: client latency=%.1fms", self.client_last_ping_latency)
            return
        # the packet types below are forwarded:
        if packet_type == CONNECTION_CLOSE:
            reasons = tuple(str(x) for x in packet[1:])
            log("got disconnect from client: %s", csv(reasons))
            if self.exit:
                self.client_protocol.close()
            else:
                self.stop(None, "disconnect from client", *reasons)
        elif packet_type == FILE_SEND and packet[6]:
            packet = self.compressed_marker(packet, 6, "file-data")
        elif packet_type == FILE_SEND_CHUNK and packet[3]:
            packet = self.compressed_marker(packet, 3, "file-chunk-data")
        self.queue_server_packet(packet)

    def compressed_marker(self, packet: Packet, index: int, description: str) -> Packet:
        return replace_packet_item(packet, index, Compressed(description, packet[index]))

    def queue_server_packet(self, packet: Packet) -> None:
        log("queueing server packet: %s (queue size=%s)", packet, self.server_packets.qsize())
        self.server_packets.put(packet)
        self.server_protocol.source_has_more()

    def get_server_packet(self) -> tuple[Packet, bool, bool]:
        # server wants a packet
        try:
            p = self.server_packets.get_nowait()
        except Empty:
            return Packet("none"), True, False
        s = self.server_packets.qsize()
        log("sending to server: %s (queue size=%i)", p[0], s)
        return p, True, s > 0 or self.client_has_more

    def _packet_recompress(self, packet: Packet, index: int, name: str) -> Packet:
        if len(packet) <= index:
            return packet
        data = packet[index]
        if len(data) < MIN_COMPRESS_SIZE:
            return packet
        # this is ugly and not generic!
        kw = {"lz4": self.caps.boolget("lz4")}
        return replace_packet_item(packet, index, compressed_wrapper(name, data, can_inline=False, **kw))

    def cancel_server_ping_timer(self) -> None:
        if spt := self.server_ping_timer:
            log("cancel_server_ping_timer() server_ping_timer=%s", spt)
            self.server_ping_timer = 0
            self.source_remove(spt)

    def cancel_client_ping_timer(self) -> None:
        if cpt := self.client_ping_timer:
            log("cancel_client_ping_timer() client_ping_timer=%s", cpt)
            self.client_ping_timer = 0
            self.source_remove(cpt)

    def schedule_server_ping(self) -> None:
        log("schedule_server_ping()")
        self.cancel_server_ping_timer()
        self.server_last_ping_echo = monotonic()
        self.server_ping_timer = self.timeout_add(PING_INTERVAL, self.send_server_ping)

    def schedule_client_ping(self) -> None:
        log("schedule_client_ping()")
        self.cancel_client_ping_timer()
        self.client_last_ping_echo = monotonic()
        self.client_ping_timer = self.timeout_add(PING_INTERVAL, self.send_client_ping)

    def send_server_ping(self) -> bool:
        log("send_server_ping() server_last_ping=%s", self.server_last_ping)
        # if we've already sent one, check for the echo:
        if self.server_last_ping:
            delta = self.server_last_ping - self.server_last_ping_echo
            if delta > PING_WARNING:
                log.warn("Warning: late server ping, %i seconds", delta)
            if delta > PING_TIMEOUT:
                log.error("Error: server ping timeout, %i seconds", delta)
                self.stop(None, "proxy to server ping timeout")
                return False
        now = monotonic()
        self.server_last_ping = now
        packet = Packet("ping", int(now * 1000), int(time() * 1000), self.uuid)
        self.queue_server_packet(packet)
        return True

    def send_client_ping(self) -> bool:
        log("send_client_ping() client_last_ping=%s", self.client_last_ping)
        # if we've already sent one, check for the echo:
        if self.client_last_ping:
            delta = self.client_last_ping - self.client_last_ping_echo
            if delta > PING_WARNING:
                log.warn("Warning: late client ping, %i seconds", delta)
            if delta > PING_TIMEOUT:
                log.error("Error: client ping timeout, %i seconds", delta)
                self.stop(None, "proxy to client ping timeout")
                return False
        now = monotonic()
        self.client_last_ping = now
        packet = Packet("ping", int(now * 1000), int(time() * 1000), self.uuid)
        self.queue_client_packet(packet)
        return True

    def process_server_packet(self, proto, packet: Packet) -> None:
        packet_type = packet.get_type()
        log("process_server_packet: %s", packet_type)
        if packet_type == CONNECTION_LOST:
            self.stop(proto, "server connection lost")
            return
        self.server_has_more = proto.receive_pending
        if packet_type == CONNECTION_CLOSE:
            reason = packet.get_str(1)
            log("got disconnect from server: %s", reason)
            if self.exit:
                self.server_protocol.close()
            else:
                self.stop(None, "disconnect from server", reason)
        elif packet_type == "hello":
            c = typedict(packet.get_dict(1))
            self.schedule_server_ping()
            maxw, maxh = c.intpair("max_desktop_size", (4096, 4096))
            caps = self.filter_server_caps(c)
            # add new encryption caps:
            if self.cipher:
                # pylint: disable=import-outside-toplevel
                from xpra.net.crypto import crypto_backend_init, new_cipher_caps, DEFAULT_PADDING
                crypto_backend_init()
                enc_caps = self.caps.dictget("encryption")
                padding_options = typedict(enc_caps or {}).strtupleget("padding.options", [DEFAULT_PADDING])
                caps["encryption"] = new_cipher_caps(self.client_protocol,
                                                     self.cipher, self.cipher_mode, self.encryption_key,
                                                     padding_options,
                                                     enc_caps.boolget("always-pad", False),
                                                     enc_caps.boolget("stream", True))
            # may need to bump packet size:
            proto.max_packet_size = max(MAX_PACKET_SIZE, maxw * maxh * 4 * 4)
            packet = ("hello", caps)
        elif packet_type in PING_ECHO_TYPES and self.server_ping_timer and len(packet) >= 7 and packet[6] == self.uuid:
            # this is one of our ping packets:
            # the echo carries our ping timestamp in milliseconds, but we track time in seconds:
            self.server_last_ping_echo = packet.get_u64(1) / 1000
            self.server_last_ping_latency = 1000 * (monotonic() - self.server_last_ping_echo)
            log("ping-echo: server latency=%.1fms", self.server_last_ping_latency)
            return
        elif packet_type == INFO_RESPONSE:
            # adds proxy info:
            # note: this is only seen by the client application
            # "xpra info" is a new connection, which talks to the proxy server...
            info = packet.get_dict(1)
            info.update(self.get_proxy_info(proto))
        elif packet_type in DRAW_PACKETS:
            size = 0
            if BACKWARDS_COMPATIBLE:
                # older servers can have mmap offsets or scroll data sent as `pixel_data`:
                pixel_data = packet[7]
                if isinstance(pixel_data, (bytes, bytearray, memoryview)):
                    size = len(pixel_data)
            else:
                pixel_data = packet.get_buffer(7)
                size = len(pixel_data)
            if size > 1024:
                packet = self.compressed_marker(packet, 7, "pixel-data")
        elif packet_type == AUDIO_DATA_PACKET:
            if packet[2]:
                # best if we use raw packets for the actual sound-data chunk:
                packet = self.compressed_marker(packet, 2, AUDIO_DATA_PACKET)
        # we do want to reformat cursor packets...
        # as they will have been uncompressed by the network layer already:
        elif packet_type == "cursor" and BACKWARDS_COMPATIBLE:
            # packet = ["cursor", "png", x, y, width, height, xhot, yhot, serial, pixels, name]
            # or:
            # packet = ["cursor", ""]
            if len(packet) >= 8:
                packet = self._packet_recompress(packet, 9, "cursor")
        elif packet_type == CURSOR_DATA:
            packet = self._packet_recompress(packet, 7, "cursor")
        elif packet_type == WINDOW_ICON:
            if not isinstance(packet[5], str):
                packet = self._packet_recompress(packet, 5, "icon")
        elif packet_type == FILE_SEND:
            if packet[6]:
                packet = self.compressed_marker(packet, 6, "file-data")
        elif packet_type == FILE_SEND_CHUNK:
            if packet[3]:
                packet = self.compressed_marker(packet, 3, "file-chunk-data")
        elif packet_type == CHALLENGE:
            self.handle_server_challenge(packet)
            return
        self.queue_client_packet(packet)

    def handle_server_challenge(self, packet: Packet) -> None:
        password = self.disp_desc.get("password", self.session_options.get("password", ""))
        log("password from %s / %s = %s", self.disp_desc, self.session_options, password)
        if not password:
            # we don't have a password to send back to the server
            if not PASSTHROUGH_AUTH:
                self.stop(None, "authentication requested by the server,",
                          "but no password is available for this session")
            # pass-through: just forward the authentication request to the client
            self.client_challenge_packet = packet
            self.queue_client_packet(packet)
            return
        # client may have already responded to the challenge,
        # so we have to handle authentication from this end
        server_salt = packet.get_bytes(1)
        length = len(server_salt)
        digest = packet.get_str(3)
        salt_digest = "xor"
        if len(packet) >= 5:
            salt_digest = packet.get_str(4)
        if salt_digest in ("xor", "des"):
            self.stop(None, f"server uses legacy salt digest {salt_digest!r}")
            return
        if salt_digest == "xor":
            # with xor, we have to match the size
            if length < 16:
                raise ValueError(f"server salt is too short: only {length} bytes, minimum is 16")
            if length > 256:
                raise ValueError(f"server salt is too long: {length} bytes, maximum is 256")
        else:
            # other digest, 32 random bytes is enough:
            length = 32
        client_salt = get_salt(length)
        salt = gendigest(salt_digest, client_salt, server_salt)
        challenge_response = gendigest(digest, password, salt)
        if not challenge_response:
            log("invalid digest module %r: %s", digest)
            self.stop(None, f"server requested {digest!r} digest but it is not supported")
            return
        log.info("sending %s challenge response", digest)
        self.send_hello(challenge_response, client_salt)
