#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from base64 import b64encode
from secrets import token_bytes
from tempfile import TemporaryDirectory
from unittest.mock import patch

from xpra.config import InitExit
from xpra.exit_codes import ExitCode
from xpra.net.crypto import (
    EncryptionOptions, get_crypto_info, parse_encryption_options, parse_key,
    DEFAULT_PAD_SIZE, KEY_VAR,
)
from xpra.net.socket_util import parse_bind_ip

KEY = token_bytes(32)
HEXKEY = KEY.hex()


class EncryptionOptionsTest(unittest.TestCase):

    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(KEY_VAR, None)

    def verify_invalid(self, options: dict, message: str, socktype="tcp") -> None:
        with self.assertRaises(InitExit) as raised:
            parse_encryption_options(socktype, dict(options))
        assert raised.exception.status == ExitCode.ENCRYPTION
        assert message in str(raised.exception), f"unexpected error for {options}: {raised.exception}"

    def test_parse_key(self) -> None:
        for text in (HEXKEY, HEXKEY.upper(), f"{HEXKEY}\n", b64encode(KEY).decode(), b64encode(KEY).decode() + "\r\n"):
            self.assertEqual(parse_key(text), KEY)

    def test_invalid_key(self) -> None:
        for text in (
            "", "secret", HEXKEY[:-1], HEXKEY[:-2], HEXKEY + "00", "g" * 64, "é" * 64,
            HEXKEY[:32], b64encode(KEY[:16]).decode(), b64encode(KEY + b"0").decode(), KEY.decode("latin1"),
        ):
            with self.assertRaises(ValueError) as raised:
                parse_key(text)
            assert "invalid encryption key" in str(raised.exception)

    def test_weak_key(self) -> None:
        # a password does not become a good key when it is encoded:
        for weak in (bytes(32), b"\xff" * 32, bytes(range(8)) * 4, b"correct horse battery staple 123"):
            assert len(weak) == 32
            for text in (weak.hex(), b64encode(weak).decode()):
                with self.assertRaises(ValueError) as raised:
                    parse_key(text)
                assert "not random" in str(raised.exception)

    def test_disabled(self) -> None:
        for options in ({}, {"auth": "none"}, {"encryption": "no"}, {"encryption": "off"}):
            parsed = dict(options)
            self.assertIsNone(parse_encryption_options("tcp", parsed))
            assert "encryption" not in parsed
        # this does not enable encryption:
        os.environ[KEY_VAR] = HEXKEY
        self.assertIsNone(parse_encryption_options("tcp", {}))

    def test_enabled(self) -> None:
        for name in ("AES", "aes"):
            self.assertEqual(parse_encryption_options("tcp", {"encryption": name}), EncryptionOptions())
        for key_option in ("keydata", "encryption-keydata"):
            for extra in ({}, {"encryption": "AES"}):
                options = {key_option: HEXKEY, "auth": "none"} | extra
                parsed = parse_encryption_options("tcp", options)
                self.assertEqual(parsed, EncryptionOptions(KEY, DEFAULT_PAD_SIZE))
                # the key can no longer be found in the options, and calling it again changes nothing:
                self.assertEqual(options, {"encryption": parsed, "auth": "none"})
                assert HEXKEY not in repr(options) and repr(KEY) not in repr(options)
                self.assertIs(parse_encryption_options("tcp", options), parsed)

    def test_keyfile(self) -> None:
        with TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "key.txt")
            with open(path, "w", encoding="latin1") as f:
                f.write(f"{HEXKEY}\n")
            for key_option in ("keyfile", "encryption-keyfile"):
                self.assertEqual(parse_encryption_options("tcp", {key_option: path}), EncryptionOptions(KEY))
                self.assertEqual(parse_encryption_options("tcp", {key_option: "./key.txt"}, tmpdir), EncryptionOptions(KEY))
            os.environ["TEST_KEY_DIR"] = tmpdir
            self.assertEqual(parse_encryption_options("tcp", {"keyfile": "$TEST_KEY_DIR/key.txt"}), EncryptionOptions(KEY))
            # the environment is only used when there is nothing else:
            os.environ[KEY_VAR] = token_bytes(32).hex()
            self.assertEqual(parse_encryption_options("tcp", {"keyfile": path}), EncryptionOptions(KEY))
            # raw binary data is not supported:
            with open(path, "wb") as f:
                f.write(KEY)
            self.verify_invalid({"keyfile": path}, "invalid encryption key")
            self.verify_invalid({"keyfile": os.path.join(tmpdir, "missing")}, "cannot read")
            self.verify_invalid({"keyfile": tmpdir}, "cannot read")

    def test_environment(self) -> None:
        os.environ[KEY_VAR] = HEXKEY
        self.assertEqual(parse_encryption_options("tcp", {"encryption": "AES"}), EncryptionOptions(KEY))
        os.environ[KEY_VAR] = "secret"
        self.verify_invalid({"encryption": "AES"}, "invalid encryption key")

    def test_padding(self) -> None:
        for padding in (0, 1, 1024, 4096):
            self.assertEqual(parse_encryption_options("tcp", {"encryption": "AES", "padding": str(padding)}).padding, padding)
        for padding in ("-1", "4097", "yes", "1.5", " "):
            self.verify_invalid({"encryption": "AES", "padding": padding}, "invalid encryption padding")

    def test_invalid(self) -> None:
        for cipher in ("AES-CBC", "AES-CTR", "AES-GCM", "yes", "auto", "chacha20", "DES"):
            self.verify_invalid({"encryption": cipher, "keydata": HEXKEY}, "unsupported encryption")
        self.verify_invalid({"encryption": "AES", "keydata": "secret"}, "invalid encryption key")
        for options in (
            {"encryption": ""},
            {"encryption": ["AES", "no"]},
            {"encryption": "AES", "keydata": ""},
            {"keyfile": ""},
        ):
            self.verify_invalid(options, "requires a single value")
        self.verify_invalid({"padding": "256"}, "not enabled")
        self.verify_invalid({"encryption": "no", "keydata": HEXKEY}, "not enabled")
        self.verify_invalid({"keydata": HEXKEY, "keyfile": "/dev/null"}, "more than one")
        self.verify_invalid({"keydata": HEXKEY, "encryption-keydata": HEXKEY}, "more than one")

    def test_socket_types(self) -> None:
        for socktype in ("tcp", "ws", "ssl", "wss", "vsock", "socket", "named-pipe"):
            assert parse_encryption_options(socktype, {"encryption": "AES"})
        for socktype in ("quic", "wt", "ssh", "rfb", "rdp", "vnc", "vnc+ssh", "wsl"):
            self.verify_invalid({"encryption": "AES"}, "cannot be used", socktype)
            self.verify_invalid({"keydata": HEXKEY}, "cannot be used", socktype)
            self.assertIsNone(parse_encryption_options(socktype, {}))

    def test_bind_options(self) -> None:
        for spec, expected in {
            f"0.0.0.0:10000,encryption=AES,keydata={HEXKEY}": EncryptionOptions(KEY),
            # base64 padding also uses the "=" character:
            f"0.0.0.0:10000,keydata={b64encode(KEY).decode()},padding=0": EncryptionOptions(KEY, 0),
            "0.0.0.0:10000,auth=password(value=foo),encryption=AES": EncryptionOptions(),
            "0.0.0.0:10000,auth=none": None,
        }.items():
            options = parse_bind_ip([spec])[("0.0.0.0", 10000)]
            self.assertEqual(parse_encryption_options("tcp", options), expected)

    def test_info(self) -> None:
        info = get_crypto_info()
        self.assertEqual(info["cipher"], "AES-256-GCM")
        self.assertIn("version", info)

    def test_missing_library(self) -> None:
        from xpra.net import crypto
        crypto.init_secure_channel.cache_clear()
        self.addCleanup(crypto.init_secure_channel.cache_clear)
        with patch.dict("sys.modules", {"xpra.net.secure_channel": None}):
            self.verify_invalid({"encryption": "AES"}, "cryptography")


def main() -> None:
    unittest.main()


if __name__ == "__main__":
    main()
