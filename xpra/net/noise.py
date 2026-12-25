# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
`Noise_NNpsk0_25519_AESGCM_SHA256`, see https://noiseprotocol.org/noise.html
Both ends must have the same 32-byte pre-shared key (`psk`),
the ephemeral keys provide forward secrecy.
There is no I/O here: every message that fails to verify raises an exception,
and the handshake or cipher state must not be used after that.
"""

import hashlib
import hmac

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROTOCOL_NAME = b"Noise_NNpsk0_25519_AESGCM_SHA256"
KEY_SIZE = 32
TAG_SIZE = 16
# the size of a handshake message with an empty payload:
MESSAGE_SIZE = KEY_SIZE + TAG_SIZE
# reserved for `rekey`:
MAX_NONCE = 2 ** 64 - 1


def hkdf(chaining_key: bytes, key_material: bytes, count: int) -> list[bytes]:
    temp_key = hmac.digest(chaining_key, key_material, "sha256")
    outputs = []
    output = b""
    for i in range(1, count + 1):
        output = hmac.digest(temp_key, output + bytes((i, )), "sha256")
        outputs.append(output)
    return outputs


class CipherState:
    """
    AES-256-GCM with a counter for the nonce:
    messages must be decrypted in the order they were encrypted.
    """
    __slots__ = ("aead", "nonce")

    def __init__(self, key: bytes):
        if len(key) != KEY_SIZE:
            raise ValueError(f"invalid key size: {len(key)}, expected {KEY_SIZE}")
        self.aead = AESGCM(key)
        self.nonce = 0

    @staticmethod
    def format_nonce(nonce: int) -> bytes:
        return b"\0" * 4 + nonce.to_bytes(8, "big")

    def next_nonce(self) -> bytes:
        nonce = self.nonce
        if nonce >= MAX_NONCE:
            raise RuntimeError("nonces exhausted")
        self.nonce += 1
        return self.format_nonce(nonce)

    def encrypt(self, ad: bytes, plaintext) -> bytes:
        return self.aead.encrypt(self.next_nonce(), plaintext, ad)

    def decrypt(self, ad: bytes, ciphertext) -> bytes:
        return self.aead.decrypt(self.next_nonce(), ciphertext, ad)

    def rekey(self) -> None:
        # the old key cannot be recovered from the new one
        self.aead = AESGCM(self.aead.encrypt(self.format_nonce(MAX_NONCE), bytes(KEY_SIZE), b"")[:KEY_SIZE])


class Handshake:
    """
    The initiator calls `write_first` then `read_second`,
    the responder calls `read_first` then `write_second`,
    then both call `split` to get the transport ciphers.
    """
    __slots__ = ("private_key", "public_key", "remote_key", "chaining_key", "hash", "cipher")

    def __init__(self, psk: bytes, prologue: bytes = b"", private_key: bytes = b""):
        if len(psk) != KEY_SIZE:
            raise ValueError(f"invalid pre-shared key size: {len(psk)}, expected {KEY_SIZE}")
        # `private_key` is only specified by the unit tests:
        if private_key:
            self.private_key = X25519PrivateKey.from_private_bytes(private_key)
        else:
            self.private_key = X25519PrivateKey.generate()
        self.public_key = self.private_key.public_key().public_bytes_raw()
        self.remote_key = b""
        # the protocol name is exactly 32 bytes, so it is not hashed:
        self.chaining_key = self.hash = PROTOCOL_NAME
        self.mix_hash(prologue)
        # the `psk` token is the first one for `psk0`:
        self.chaining_key, temp_hash, key = hkdf(self.chaining_key, psk, 3)
        self.mix_hash(temp_hash)
        self.cipher = CipherState(key)

    def mix_hash(self, data: bytes) -> None:
        self.hash = hashlib.sha256(self.hash + data).digest()

    def mix_key(self, key_material: bytes) -> None:
        self.chaining_key, key = hkdf(self.chaining_key, key_material, 2)
        self.cipher = CipherState(key)

    def mix_public_key(self, public_key: bytes) -> None:
        # with a `psk`, the ephemeral public keys are also mixed into the key
        self.mix_hash(public_key)
        self.mix_key(public_key)

    def mix_shared_secret(self) -> None:
        # raises a `ValueError` if the remote key is a low order point:
        self.mix_key(self.private_key.exchange(X25519PublicKey.from_public_bytes(self.remote_key)))

    def seal(self, payload: bytes) -> bytes:
        ciphertext = self.cipher.encrypt(self.hash, payload)
        self.mix_hash(ciphertext)
        return ciphertext

    def open(self, ciphertext: bytes) -> bytes:
        payload = self.cipher.decrypt(self.hash, ciphertext)
        self.mix_hash(ciphertext)
        return payload

    def read_public_key(self, message: bytes) -> bytes:
        if len(message) < MESSAGE_SIZE:
            raise ValueError(f"handshake message is too small: {len(message)} bytes")
        self.remote_key = message[:KEY_SIZE]
        self.mix_public_key(self.remote_key)
        return message[KEY_SIZE:]

    def write_first(self, payload: bytes = b"") -> bytes:
        self.mix_public_key(self.public_key)
        return self.public_key + self.seal(payload)

    def read_first(self, message: bytes) -> bytes:
        ciphertext = self.read_public_key(message)
        return self.open(ciphertext)

    def write_second(self, payload: bytes = b"") -> bytes:
        self.mix_public_key(self.public_key)
        self.mix_shared_secret()
        return self.public_key + self.seal(payload)

    def read_second(self, message: bytes) -> bytes:
        ciphertext = self.read_public_key(message)
        self.mix_shared_secret()
        return self.open(ciphertext)

    def split(self) -> tuple[CipherState, CipherState]:
        """ the ciphers for initiator to responder, and responder to initiator """
        if not self.remote_key:
            raise RuntimeError("the handshake is not complete")
        initiator_key, responder_key = hkdf(self.chaining_key, b"", 2)
        return CipherState(initiator_key), CipherState(responder_key)
