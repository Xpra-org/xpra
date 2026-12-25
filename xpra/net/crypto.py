# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
from base64 import b64decode
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from xpra.config import InitExit
from xpra.exit_codes import ExitCode
from xpra.util.parsing import FALSE_OPTIONS
from xpra.util.str_fn import csv, print_nested_dict
from xpra.log import Logger, consume_verbose_argv

log = Logger("network", "crypto")

CIPHER = "AES"
KEY_SIZE = 32
KEY_VAR = "XPRA_ENCRYPTION_KEY"
KEY_HELP = "it must be 32 random bytes, encoded as 64 hexadecimal characters or as base64, ie: `openssl rand -hex 32`"
KEYDATA_OPTIONS = ("keydata", "encryption-keydata")
KEYFILE_OPTIONS = ("keyfile", "encryption-keyfile")
ENCRYPTION_OPTIONS = ("encryption", "padding") + KEYDATA_OPTIONS + KEYFILE_OPTIONS
# `quic` and `ssh` are already encrypted, `rfb` and `rdp` do not use the xpra protocol:
ENCRYPTION_SOCKET_TYPES = ("tcp", "ws", "ssl", "wss", "vsock", "hyperv", "socket", "named-pipe")

# packets are padded to a multiple of this size, to hide the size of the small ones:
DEFAULT_PAD_SIZE = 256
MAX_PAD_SIZE = 4096


@dataclass(frozen=True)
class EncryptionOptions:
    """ The encryption settings of a socket or connection, the password is used if there is no key """
    key: bytes = field(default=b"", repr=False)
    padding: int = DEFAULT_PAD_SIZE


def parse_key(text: str) -> bytes:
    """ Passwords and other weak keys are rejected: they could be found using recorded traffic """
    text = text.strip()
    try:
        key = bytes.fromhex(text) if len(text) == 2 * KEY_SIZE else b64decode(text, validate=True)
    except ValueError:
        key = b""
    if len(key) != KEY_SIZE:
        raise ValueError(f"invalid encryption key, {KEY_HELP}")
    # the odds of this happening with a random key are negligible:
    if len(set(key)) < KEY_SIZE // 2 or all(32 <= c < 127 for c in key):
        raise ValueError(f"this encryption key is not random, {KEY_HELP}")
    return key


def load_keyfile(filename: str, cwd: str = "") -> bytes:
    path = os.path.join(cwd, os.path.expandvars(os.path.expanduser(filename)))
    log("load_keyfile(%r, %r) path=%r", filename, cwd, path)
    try:
        with open(path, "rb") as f:
            data = f.read(1024)
    except OSError as e:
        raise ValueError(f"cannot read the encryption key file: {e}") from None
    try:
        return parse_key(data.decode("latin1"))
    except ValueError as e:
        raise ValueError(f"{path!r}: {e}") from None


def parse_encryption_options(socktype: str, options: dict[str, Any], cwd: str = "") -> EncryptionOptions | None:
    """
    Removes the encryption settings from the socket `options` or connection description,
    and replaces them with a single `EncryptionOptions` value which can be logged safely.
    It is safe to call this more than once.
    Anything that is not valid is an error, so that we never end up with an unencrypted connection by mistake.
    """
    encryption = options.get("encryption")
    if isinstance(encryption, EncryptionOptions):
        return encryption
    values = {k: options.pop(k) for k in ENCRYPTION_OPTIONS if k in options}
    if not values:
        return None
    try:
        encryption = do_parse_encryption_options(socktype, values, cwd)
    except ValueError as e:
        raise InitExit(ExitCode.ENCRYPTION, str(e)) from None
    if encryption:
        options["encryption"] = encryption
    return encryption


def do_parse_encryption_options(socktype: str, values: dict[str, Any], cwd: str) -> EncryptionOptions | None:
    for k, v in values.items():
        if not v or not isinstance(v, str):
            raise ValueError(f"the {k!r} option requires a single value")
    keydata = [values[k] for k in KEYDATA_OPTIONS if k in values]
    keyfiles = [values[k] for k in KEYFILE_OPTIONS if k in values]
    cipher = values.get("encryption", CIPHER if keydata or keyfiles else "")
    if not cipher or (cipher.lower() in FALSE_OPTIONS and len(values) > 1):
        raise ValueError(f"encryption is not enabled, so these options cannot be used: {csv(k for k in values if k != 'encryption')}")
    if cipher.lower() in FALSE_OPTIONS:
        return None
    if cipher.upper() != CIPHER:
        raise ValueError(f"unsupported encryption {cipher!r}, only {CIPHER!r} is supported")
    if socktype not in ENCRYPTION_SOCKET_TYPES:
        raise ValueError(f"encryption cannot be used with {socktype!r} connections")
    if len(keydata) + len(keyfiles) > 1:
        raise ValueError("more than one encryption key was specified")
    padding = values.get("padding", str(DEFAULT_PAD_SIZE))
    if not padding.isdecimal() or int(padding) > MAX_PAD_SIZE:
        raise ValueError(f"invalid encryption padding {padding!r}, it must be a number between 0 and {MAX_PAD_SIZE}")
    key = b""
    if keydata:
        key = parse_key(keydata[0])
    elif keyfiles:
        key = load_keyfile(keyfiles[0], cwd)
    elif env_key := os.environ.get(KEY_VAR, ""):
        key = parse_key(env_key)
    init_secure_channel()
    return EncryptionOptions(key, int(padding))


@lru_cache(maxsize=1)
def init_secure_channel() -> None:
    try:
        from xpra.net.secure_channel import self_test
    except ImportError as e:
        raise ValueError(f"encryption requires the python `cryptography` library: {e}") from None
    self_test()


def get_crypto_info() -> dict[str, str]:
    init_secure_channel()
    from importlib.metadata import version
    from xpra.net.noise import PROTOCOL_NAME
    from xpra.net.secure_channel import CIPHER_NAME
    return {
        "backend": "python-cryptography",
        "version": version("cryptography"),
        "cipher": CIPHER_NAME,
        "protocol": PROTOCOL_NAME.decode("latin1"),
        "password-protocol": "CPace-X25519-SHA512",
    }


def main() -> ExitCode:
    from xpra.platform import program_context
    with program_context("Encryption Properties"):
        consume_verbose_argv(sys.argv, "crypto")
        print_nested_dict(get_crypto_info())
    return ExitCode.OK


if __name__ == "__main__":
    main()
