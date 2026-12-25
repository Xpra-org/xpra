# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
The encrypted channel used by `SocketProtocol`.
Both ends must share a key or a password, see `docs/Network/AES.md`.
There is no I/O here, and no negotiation: any error is fatal to the connection.
"""

from collections.abc import Callable
from secrets import token_bytes
from typing import Any

from cryptography.exceptions import InvalidTag

from xpra.common import noop
from xpra.net.cpace import CPace, lv_cat, SESSION_ID_SIZE
from xpra.net.crypto import DEFAULT_PAD_SIZE, MAX_PAD_SIZE
from xpra.net.noise import Handshake, CipherState, KEY_SIZE, MESSAGE_SIZE, TAG_SIZE
from xpra.net.protocol.header import pack_header, unpack_header, FLAGS_CIPHER, HEADER_SIZE

CIPHER_NAME = "AES-256-GCM"

# any change to the messages below must use a different value:
PROLOGUE = b"xpra-secure-channel-1"
CHANNEL_ID = lv_cat(b"xpra-client", b"xpra-server")

# the first byte sent by the initiator:
KEY_MODE = 1
PASSWORD_MODE = 2
MODES = {KEY_MODE: "key", PASSWORD_MODE: "password"}
# the first message has the same size in both modes:
FIRST_MESSAGE_SIZE = 1 + MESSAGE_SIZE

# replace the keys well before the AES-GCM usage limits,
# this also means that they cannot be used to decrypt what was sent earlier:
REKEY_MESSAGES = 2 ** 20
REKEY_BYTES = 2 ** 32


class ChannelError(ValueError):
    """ the peer is not following the protocol """


class ChannelAuthenticationError(ChannelError):
    """ the peer does not have the same key or password """


class DirectionCipher:
    """
    Both ends count the same messages and the same bytes,
    so they always replace their keys at the same time.
    """
    __slots__ = ("cipher", "messages", "total")

    def __init__(self, cipher: CipherState):
        self.cipher = cipher
        self.messages = 0
        self.total = 0

    def next(self, size: int) -> CipherState:
        if self.messages >= REKEY_MESSAGES or self.total >= REKEY_BYTES:
            self.cipher.rekey()
            self.messages = self.total = 0
        self.messages += 1
        self.total += size
        return self.cipher


class SecureChannel:
    """
    `handshake` must complete before `seal` and `open` can be used.
    `seal` must be called in the order the chunks are sent,
    and `open` in the order they are received.
    """
    __slots__ = ("initiator", "key", "password", "padding", "established", "sender", "receiver", "auth_failed")
    # how much bigger than the packet chunk it contains an encrypted chunk can be:
    MAX_OVERHEAD = HEADER_SIZE + MAX_PAD_SIZE + TAG_SIZE

    def __init__(self, initiator: bool, key: bytes = b"", password: bytes = b"", padding: int = DEFAULT_PAD_SIZE):
        if key and len(key) != KEY_SIZE:
            raise ValueError(f"invalid key size: {len(key)}, expected {KEY_SIZE}")
        if not key and not password:
            raise ValueError("encryption requires a key or a password")
        if not 0 <= padding <= MAX_PAD_SIZE:
            raise ValueError(f"invalid padding: {padding}, must be between 0 and {MAX_PAD_SIZE}")
        self.initiator = initiator
        self.key = key
        self.password = password
        self.padding = padding
        self.established = False
        self.sender: DirectionCipher | None = None
        self.receiver: DirectionCipher | None = None
        # called when the peer does not have the same key or password:
        self.auth_failed: Callable[[], None] = noop

    def __repr__(self):
        return f"SecureChannel({CIPHER_NAME}, established={self.established})"

    def get_info(self) -> dict[str, Any]:
        return {
            "": CIPHER_NAME,
            "established": self.established,
            "padding": self.padding,
        }

    def handshake(self, send: Callable[[bytes], None], receive: Callable[[int], bytes]) -> None:
        """ `receive` is given the exact size of the message to return """
        if self.established:
            raise RuntimeError("the handshake has already completed")
        try:
            if self.initiator:
                self.initiate(send, receive)
            else:
                self.respond(send, receive)
        except InvalidTag:
            self.auth_failed()
            raise ChannelAuthenticationError(f"the encryption {self.get_mode()} does not match") from None
        finally:
            self.key = self.password = b""
        self.established = True

    def get_mode(self) -> str:
        return MODES[KEY_MODE if self.key else PASSWORD_MODE]

    def new_cpace(self, session_id: bytes) -> CPace:
        return CPace(self.password, CHANNEL_ID, session_id)

    def new_handshake(self, mode: int, key: bytes) -> Handshake:
        return Handshake(key, PROLOGUE + bytes((mode, )))

    def initiate(self, send: Callable[[bytes], None], receive: Callable[[int], bytes]) -> None:
        if self.key:
            noise = self.new_handshake(KEY_MODE, self.key)
            send(bytes((KEY_MODE, )) + noise.write_first())
        else:
            session_id = token_bytes(SESSION_ID_SIZE)
            cpace = self.new_cpace(session_id)
            send(bytes((PASSWORD_MODE, )) + session_id + cpace.public_key)
            session_key = cpace.derive_key(receive(KEY_SIZE), True)
            noise = self.new_handshake(PASSWORD_MODE, session_key[:KEY_SIZE])
            send(noise.write_first())
        noise.read_second(receive(MESSAGE_SIZE))
        sender, receiver = noise.split()
        self.set_ciphers(sender, receiver)

    def respond(self, send: Callable[[bytes], None], receive: Callable[[int], bytes]) -> None:
        message = receive(FIRST_MESSAGE_SIZE)
        mode, message = message[0], message[1:]
        if MODES.get(mode, "") != self.get_mode():
            raise ChannelError(f"expected an encryption {self.get_mode()}, not {MODES.get(mode, mode)!r}")
        if mode == KEY_MODE:
            noise = self.new_handshake(KEY_MODE, self.key)
        else:
            session_id, remote_key = message[:SESSION_ID_SIZE], message[SESSION_ID_SIZE:]
            cpace = self.new_cpace(session_id)
            session_key = cpace.derive_key(remote_key, False)
            send(cpace.public_key)
            noise = self.new_handshake(PASSWORD_MODE, session_key[:KEY_SIZE])
            message = receive(MESSAGE_SIZE)
        noise.read_first(message)
        send(noise.write_second())
        receiver, sender = noise.split()
        self.set_ciphers(sender, receiver)

    def set_ciphers(self, sender: CipherState, receiver: CipherState) -> None:
        self.sender = DirectionCipher(sender)
        self.receiver = DirectionCipher(receiver)

    def seal(self, header: bytes, data) -> tuple[bytes, bytes]:
        """
        Encrypts a packet chunk, including its header.
        Returns the header and data to send instead: the new header only contains the encrypted size.
        """
        if not self.established or not self.sender:
            raise RuntimeError("the encrypted channel is not ready")
        size = len(header) + len(data)
        padding = -size % self.padding if self.padding else 0
        size += padding + TAG_SIZE
        outer_header = pack_header(FLAGS_CIPHER, 0, 0, size)
        plaintext = b"".join((header, data, bytes(padding)))
        return outer_header, self.sender.next(size).encrypt(outer_header, plaintext)

    @staticmethod
    def get_sealed_size(header: bytes) -> int:
        """ the size of the encrypted data that follows this header """
        _, flags, level, index, size = unpack_header(header)
        if flags != FLAGS_CIPHER or level or index:
            raise ChannelError("received a packet that is not encrypted")
        return size

    def open(self, outer_header: bytes, ciphertext) -> tuple[bytes, memoryview]:
        """ Returns the header and data that were given to `seal` """
        if not self.established or not self.receiver:
            raise RuntimeError("the encrypted channel is not ready")
        # this is restored only if everything is valid,
        # so that the channel cannot be used again after an error:
        receiver, self.receiver = self.receiver, None
        size = self.get_sealed_size(outer_header)
        if size != len(ciphertext) or size < HEADER_SIZE + TAG_SIZE:
            raise ChannelError(f"invalid encrypted data size: {size}")
        try:
            plaintext = receiver.next(size).decrypt(outer_header, ciphertext)
        except InvalidTag:
            raise ChannelError("invalid encrypted data") from None
        header = plaintext[:HEADER_SIZE]
        end = HEADER_SIZE + unpack_header(header)[-1]
        if end > len(plaintext):
            raise ChannelError("invalid packet size in encrypted data")
        self.receiver = receiver
        return header, memoryview(plaintext)[HEADER_SIZE:end]


def self_test() -> None:
    """
    Verifies that the cryptography backend works.
    This must be called before the protocol threads are started, as they may not be able to load files.
    """
    session_id = bytes(SESSION_ID_SIZE)
    client = CPace(b"password", CHANNEL_ID, session_id)
    server = CPace(b"password", CHANNEL_ID, session_id)
    initiator = Handshake(client.derive_key(server.public_key, True)[:KEY_SIZE], PROLOGUE)
    responder = Handshake(server.derive_key(client.public_key, False)[:KEY_SIZE], PROLOGUE)
    responder.read_first(initiator.write_first())
    initiator.read_second(responder.write_second())
    message = token_bytes(32)
    if responder.split()[0].decrypt(b"", initiator.split()[0].encrypt(b"", message)) != message:
        raise RuntimeError("cryptography self test failed")
