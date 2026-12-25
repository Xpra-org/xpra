#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey

from xpra.net.cpace import CPace, calculate_generator, elligator2, lv_cat, A, P

H = bytes.fromhex

# from draft-irtf-cfrg-cpace-21 appendix B.1:
PASSWORD = b"Password"
CHANNEL_ID = b"\x0bA_initiator\x0bB_responder"
SESSION_ID = H("7e4b4791d6a8ef019b936c79fb7f2c57")
GENERATOR = H("d04bf6d41f6a289632a2e929fa29bebd51092512a7829fdde7d314b62f05a73f")
INITIATOR_PRIVATE = H("21b4f4bd9e64ed355c3eb676a28ebedaf6d8f17bdc365995b319097153044080")
INITIATOR_PUBLIC = H("1d13c89278cdadd826f6d8d7f887701430f8380ddc17611cdd6dc989ce0c9f32")
RESPONDER_PRIVATE = H("848b0779ff415f0af4ea14df9dd1d3c29ac41d836c7808896c4eba19c51ac40a")
RESPONDER_PUBLIC = H("248cccf6d5cdc3646f0ad593f9e6cef4e69d4945f8372e623512ecea32185623")
SHARED_SECRET = H("5b067effbdc0b2a0e1d907b21ebb25cfedb96a852179a847c37e43ee71322c6b")
SESSION_KEY = H("6e19b875f7a561d6b3ca3dbb9ef42ac55de3e717881018204b8922b4d5e53bb2"
                "aa82c300bea7b65d2b671da71922ddf6472301b79bc270adfa8bf413285f2263")

LOW_ORDER_PRIVATE = H("af46e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449aff")
LOW_ORDER_POINTS = (
    "0000000000000000000000000000000000000000000000000000000000000000",
    "0100000000000000000000000000000000000000000000000000000000000000",
    "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
    "e0eb7a7c3b41b8ae1656e3faf19fc46ada098deb9c32b1fd866205165f49b800",
    "5f9c95bca3508c24b1d0b1559c83ef5b04445cc4581c8e86d8224eddd09f1157",
    "edffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
    "eeffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
)
# these do not encode low order points because bit 255 must be ignored:
NON_CANONICAL_POINTS = {
    "daffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff":
        "d8e2c776bbacd510d09fd9278b7edcd25fc5ae9adfba3b6e040e8d3b71b21806",
    "dbffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff":
        "c85c655ebe8be44ba9c0ffde69f2fe10194458d137f09bbff725ce58803cdb38",
    "d9ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff":
        "db64dafa9b8fdd136914e61461935fe92aa372cb056314e1231bc4ec12417456",
    "cdeb7a7c3b41b8ae1656e3faf19fc46ada098deb9c32b1fd866205165f49b880":
        "e062dcd5376d58297be2618c7498f55baa07d7e03184e8aada20bca28888bf7a",
    "4c9c95bca3508c24b1d0b1559c83ef5b04445cc4581c8e86d8224eddd09f11d7":
        "993c6ad11c4c29da9a56f7691fd0ff8d732e49de6250b6c2e80003ff4629a175",
}


class CPaceTest(unittest.TestCase):

    def test_vectors(self) -> None:
        self.assertEqual(calculate_generator(PASSWORD, CHANNEL_ID, SESSION_ID), GENERATOR)
        initiator = CPace(PASSWORD, CHANNEL_ID, SESSION_ID, INITIATOR_PRIVATE)
        responder = CPace(PASSWORD, CHANNEL_ID, SESSION_ID, RESPONDER_PRIVATE)
        self.assertEqual(initiator.public_key, INITIATOR_PUBLIC)
        self.assertEqual(responder.public_key, RESPONDER_PUBLIC)
        self.assertEqual(initiator.exchange(RESPONDER_PUBLIC), SHARED_SECRET)
        self.assertEqual(responder.exchange(INITIATOR_PUBLIC), SHARED_SECRET)
        self.assertEqual(initiator.derive_key(RESPONDER_PUBLIC, True, b"ADa", b"ADb"), SESSION_KEY)
        self.assertEqual(responder.derive_key(INITIATOR_PUBLIC, False, b"ADa", b"ADb"), SESSION_KEY)

    def test_low_order_points(self) -> None:
        cpace = CPace(PASSWORD, CHANNEL_ID, SESSION_ID, LOW_ORDER_PRIVATE)
        for point in LOW_ORDER_POINTS:
            with self.assertRaises(ValueError):
                cpace.derive_key(H(point), True)
        for point, expected in NON_CANONICAL_POINTS.items():
            self.assertEqual(cpace.exchange(H(point)), H(expected))

    def test_lv_cat(self) -> None:
        self.assertEqual(lv_cat(b"1234", b"5", b"", b"678"), b"\x041234\x015\x00\x03678")
        self.assertEqual(lv_cat(bytes(127)), b"\x7f" + bytes(127))
        self.assertEqual(lv_cat(bytes(128)), b"\x80\x01" + bytes(128))
        self.assertEqual(lv_cat(bytes(300)), b"\xac\x02" + bytes(300))

    def test_elligator2(self) -> None:
        def is_square(x: int) -> bool:
            return pow(x, (P - 1) // 2, P) in (0, 1)

        branches = set()
        for i in range(64):
            r = int.from_bytes(os.urandom(32)) % P if i else 0
            u = elligator2(r)
            # the blinding must not change the result:
            self.assertEqual(elligator2(r), u)
            self.assertEqual(elligator2(P - r), u)
            # it must be on the curve, not on its twist:
            self.assertTrue(is_square(u * u * u + A * u * u + u))
            branches.add(u == -A * pow(1 + 2 * r * r, -1, P) % P)
        self.assertEqual(branches, {True, False})
        # there is no valid generator for zero, `X25519` rejects it:
        self.assertEqual(elligator2(0), 0)

    def test_long_passwords(self) -> None:
        for size in (1, 50, 100, 127, 128, 200, 1000):
            initiator = CPace(b"p" * size, b"", SESSION_ID)
            responder = CPace(b"p" * size, b"", SESSION_ID)
            self.assertEqual(initiator.derive_key(responder.public_key, True),
                             responder.derive_key(initiator.public_key, False))

    def test_mismatch(self) -> None:
        def keys(initiator: CPace, responder: CPace) -> tuple[bytes, bytes]:
            return initiator.derive_key(responder.public_key, True), responder.derive_key(initiator.public_key, False)

        key1, key2 = keys(CPace(PASSWORD, b"c", b"s"), CPace(PASSWORD, b"c", b"s"))
        self.assertEqual(key1, key2)
        self.assertEqual(len(key1), 64)
        # unique to each connection:
        self.assertNotEqual(key1, keys(CPace(PASSWORD, b"c", b"s"), CPace(PASSWORD, b"c", b"s"))[0])
        for other in ((b"password", b"c", b"s"), (PASSWORD, b"C", b"s"), (PASSWORD, b"c", b"S")):
            key1, key2 = keys(CPace(PASSWORD, b"c", b"s"), CPace(*other))
            self.assertNotEqual(key1, key2)

    def test_no_password(self) -> None:
        with self.assertRaises(ValueError):
            CPace(b"", CHANNEL_ID, SESSION_ID)

    def test_x25519_clamping(self) -> None:
        # the scalars must be clamped, to clear the cofactor:
        private = bytearray(INITIATOR_PRIVATE)
        private[0] ^= 1
        key = X25519PrivateKey.from_private_bytes(bytes(private))
        self.assertEqual(key.exchange(X25519PublicKey.from_public_bytes(GENERATOR)), INITIATOR_PUBLIC)


def main() -> None:
    unittest.main()


if __name__ == '__main__':
    main()
