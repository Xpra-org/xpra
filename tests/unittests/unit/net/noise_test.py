#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from xpra.net.noise import Handshake, CipherState, MAX_NONCE, MESSAGE_SIZE

H = bytes.fromhex

# from https://github.com/haskell-cryptography/cacophony/blob/master/vectors/cacophony.txt
PSK = H("54686973206973206d7920417573747269616e20706572737065637469766521")
PROLOGUE = H("4a6f686e2047616c74")
INITIATOR_KEY = H("893e28b9dc6ca8d611ab664754b8ceb7bac5117349a4439a6b0569da977c464a")
RESPONDER_KEY = H("bbdb4cdbd309f1a1f2e1456967fe288cadd6f712d65dc7b7793d5e63da6b375b")
HANDSHAKE_HASH = H("9f3b1f9afd7767767b5b9d1069844a6154fdbdcc36dfb3e31c0fffc5c973d530")
MESSAGES = (
    (b"Ludwig von Mises",
     H("ca35def5ae56cec33dc2036731ab14896bc4c75dbb07a61f879f8e3afa4c7944"
       "7c37a89fc17813788d30df2d59501d6066f5f8aecc3406bbd9829f2d24a531b1")),
    (b"Murray Rothbard",
     H("95ebc60d2b1fa672c1f46a8aa265ef51bfe38e7ccb39ec5be34069f144808843"
       "2f29d79368ef9de4e1ae7a362fb05bf0ad668e026bf5714554497b3a720461")),
    (b"F. A. Hayek",
     H("7c01e898a6201f36aecee532e29cd0b7f8ffa29d3366ad0dce39a6")),
    (b"Carl Menger",
     H("a9ff535aace3db6a1da1a7fb00fe2de2622bb373abad9fb42c00e0")),
    (b"Jean-Baptiste Say",
     H("6cfc49a3e65472edc2d0152abe5ce950170a8a47c959f30bd48b5f0aacf29adbfd")),
    (b"Eugen B\xf6hm von Bawerk",
     H("9bc86e6d974ed21ba04604a94aa68de21677eb409ead070c0cd569b069ee19ba142aa4c1a9")),
)


def handshake(initiator: Handshake, responder: Handshake) -> tuple[CipherState, CipherState]:
    responder.read_first(initiator.write_first())
    initiator.read_second(responder.write_second())
    return initiator.split(), responder.split()


class NoiseTest(unittest.TestCase):

    def test_vectors(self) -> None:
        initiator = Handshake(PSK, PROLOGUE, INITIATOR_KEY)
        responder = Handshake(PSK, PROLOGUE, RESPONDER_KEY)
        payload, message = MESSAGES[0]
        self.assertEqual(initiator.write_first(payload), message)
        self.assertEqual(responder.read_first(message), payload)
        payload, message = MESSAGES[1]
        self.assertEqual(responder.write_second(payload), message)
        self.assertEqual(initiator.read_second(message), payload)
        self.assertEqual(initiator.hash, HANDSHAKE_HASH)
        self.assertEqual(responder.hash, HANDSHAKE_HASH)
        initiator_ciphers = initiator.split()
        responder_ciphers = responder.split()
        for i, (payload, message) in enumerate(MESSAGES[2:]):
            self.assertEqual((initiator_ciphers, responder_ciphers)[i % 2][i % 2].encrypt(b"", payload), message)
            self.assertEqual((responder_ciphers, initiator_ciphers)[i % 2][i % 2].decrypt(b"", message), payload)

    def test_unique_keys(self) -> None:
        # same `psk`, but the session keys must be different every time:
        messages = set()
        for _ in range(4):
            (c2s, s2c), _responder = handshake(Handshake(PSK), Handshake(PSK))
            messages.add(c2s.encrypt(b"", b"hello"))
            messages.add(s2c.encrypt(b"", b"hello"))
        self.assertEqual(len(messages), 8)

    def test_mismatch(self) -> None:
        for psk, prologue in (
                (os.urandom(32), PROLOGUE),
                (PSK, b"other"),
        ):
            message = Handshake(PSK, PROLOGUE).write_first()
            with self.assertRaises(InvalidTag):
                Handshake(psk, prologue).read_first(message)

    def test_tampering(self) -> None:
        for i in range(MESSAGE_SIZE):
            initiator = Handshake(PSK)
            responder = Handshake(PSK)
            message = initiator.write_first()
            self.assertEqual(len(message), MESSAGE_SIZE)
            bad = bytearray(message)
            bad[i] ^= 1
            with self.assertRaises(InvalidTag):
                responder.read_first(bytes(bad))
            responder = Handshake(PSK)
            responder.read_first(message)
            message = responder.write_second()
            self.assertEqual(len(message), MESSAGE_SIZE)
            bad = bytearray(message)
            bad[i] ^= 1
            with self.assertRaises(InvalidTag):
                initiator.read_second(bytes(bad))

    def test_reflection(self) -> None:
        initiator = Handshake(PSK)
        message = initiator.write_first()
        with self.assertRaises(InvalidTag):
            initiator.read_second(message)

    def test_low_order_points(self) -> None:
        p = 2 ** 255 - 19
        for point in (0, 1, p - 1, p, p + 1):
            responder = Handshake(PSK)
            responder.remote_key = point.to_bytes(32, "little")
            with self.assertRaises(ValueError):
                responder.mix_shared_secret()

    def test_invalid_arguments(self) -> None:
        for size in (0, 16, 31, 33):
            with self.assertRaises(ValueError):
                Handshake(bytes(size))
            with self.assertRaises(ValueError):
                CipherState(bytes(size))
        for size in (0, 32, MESSAGE_SIZE - 1):
            with self.assertRaises(ValueError):
                Handshake(PSK).read_first(bytes(size))
        with self.assertRaises(RuntimeError):
            Handshake(PSK).split()

    def test_order(self) -> None:
        # replayed, dropped or re-ordered messages do not decrypt:
        for order in ((0, 0), (1, ), (0, 2)):
            initiator, responder = handshake(Handshake(PSK), Handshake(PSK))
            messages = [initiator[0].encrypt(b"", b"%i" % i) for i in range(3)]
            with self.assertRaises(InvalidTag):
                for i in order:
                    self.assertEqual(responder[0].decrypt(b"", messages[i]), b"%i" % i)

    def test_rekey(self) -> None:
        key = os.urandom(32)
        tx = CipherState(key)
        rx = CipherState(key)
        self.assertEqual(rx.decrypt(b"", tx.encrypt(b"", b"before")), b"before")
        tx.rekey()
        message = tx.encrypt(b"ad", b"after")
        new_key = AESGCM(key).encrypt(b"\0" * 4 + b"\xff" * 8, b"\0" * 32, b"")[:32]
        self.assertEqual(message, AESGCM(new_key).encrypt(b"\0" * 11 + b"\1", b"after", b"ad"))
        rx.rekey()
        self.assertEqual(rx.decrypt(b"ad", message), b"after")

    def test_nonces_exhausted(self) -> None:
        cipher = CipherState(PSK)
        cipher.nonce = MAX_NONCE - 1
        cipher.encrypt(b"", b"last")
        for fn in (cipher.encrypt, cipher.decrypt):
            with self.assertRaises(RuntimeError):
                fn(b"", b"\0" * 32)


def main() -> None:
    unittest.main()


if __name__ == '__main__':
    main()
