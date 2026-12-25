# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
`CPACE-X25519-SHA512` in initiator-responder mode,
see https://datatracker.ietf.org/doc/draft-irtf-cfrg-cpace/
This turns a password into a strong key that is unique to each connection:
recording the messages does not help with guessing the password,
and each connection can only be used to try one password.
Both ends always get a key, but it is only the same key if they used the same password:
the caller must verify this before using it for anything else.
"""

import hashlib
import secrets

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey

KEY_SIZE = 32
SESSION_ID_SIZE = 16
DOMAIN = b"CPace255"
SHA512_BLOCK_SIZE = 128

P = 2 ** 255 - 19
# curve25519 is `v ** 2 = u ** 3 + A * u ** 2 + u`
A = 486662
HALF = pow(2, -1, P)


def lv_cat(*args: bytes) -> bytes:
    """ concatenates the arguments, each one prefixed with its length in LEB128 format """
    data = b""
    for arg in args:
        length = len(arg)
        while length > 127:
            data += bytes((length & 127 | 128, ))
            length >>= 7
        data += bytes((length, )) + arg
    return data


def random_field_element() -> int:
    return secrets.randbelow(P - 1) + 1


def elligator2(r: int) -> int:
    """
    Maps a field element to the `u` coordinate of a point on curve25519, see RFC 9380 section 6.7.1.
    Python integers are not constant-time, so the two operations that take the longest
    are blinded with random values, and there are no branches that depend on `r`.
    """
    blind = random_field_element()
    # -A / (1 + 2 * r ** 2)
    v = -A * blind * pow((1 + 2 * r * r) * blind, -1, P) % P
    # Legendre symbol: 1 if `v` is on the curve, -1 if it is on its twist
    # (multiplying by a square does not change it)
    blind = random_field_element()
    e = pow((v * v * v + A * v * v + v) * blind * blind, (P - 1) // 2, P)
    # `v` or `-v - A`
    return (e * v - (1 - e) * A * HALF) % P


def calculate_generator(password: bytes, channel_id: bytes, session_id: bytes) -> bytes:
    # the padding ensures that the first block only contains the password:
    padding = bytes(max(0, SHA512_BLOCK_SIZE - 1 - len(lv_cat(password)) - len(lv_cat(DOMAIN))))
    digest = hashlib.sha512(lv_cat(DOMAIN, password, padding, channel_id, session_id)).digest()
    r = int.from_bytes(digest[:KEY_SIZE], "little") % 2 ** 255
    return elligator2(r % P).to_bytes(KEY_SIZE, "little")


class CPace:
    """
    Send `public_key` to the other end,
    and give the one it sent to `derive_key`
    """
    __slots__ = ("session_id", "private_key", "public_key")

    def __init__(self, password: bytes, channel_id: bytes, session_id: bytes, private_key: bytes = b""):
        if not password:
            raise ValueError("no password")
        self.session_id = session_id
        # `private_key` is only specified by the unit tests:
        if private_key:
            self.private_key = X25519PrivateKey.from_private_bytes(private_key)
        else:
            self.private_key = X25519PrivateKey.generate()
        self.public_key = self.exchange(calculate_generator(password, channel_id, session_id))

    def exchange(self, public_key: bytes) -> bytes:
        # raises a `ValueError` if this is a low order point:
        return self.private_key.exchange(X25519PublicKey.from_public_bytes(public_key))

    def derive_key(self, remote_key: bytes, initiator: bool, initiator_data=b"", responder_data=b"") -> bytes:
        """ returns 64 bytes """
        shared_secret = self.exchange(remote_key)
        initiator_key, responder_key = (self.public_key, remote_key) if initiator else (remote_key, self.public_key)
        return hashlib.sha512(
            lv_cat(DOMAIN + b"_ISK", self.session_id, shared_secret)
            + lv_cat(initiator_key, initiator_data)
            + lv_cat(responder_key, responder_data)
        ).digest()
