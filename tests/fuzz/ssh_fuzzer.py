#!/usr/bin/env python3
# ABOUTME: OSS-Fuzz / Atheris harness for Paramiko's SSH banner and packet
# ABOUTME: parsers, which the built-in SSH server invokes before authentication.

# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# https://github.com/Xpra-org/xpra/issues/5148

import sys

import atheris

with atheris.instrument_imports():
    from paramiko import SSHException, Transport
    from paramiko.packet import NeedRekeyException, Packetizer


class FuzzSocket:

    def __init__(self, data: bytes):
        self.data = data

    def recv(self, size: int) -> bytes:
        data = self.data[:size]
        self.data = self.data[len(data):]
        return data

    def close(self) -> None:
        self.data = b""

    def settimeout(self, _timeout: float) -> None:
        pass


EXPECTED = (EOFError, OSError, UnicodeDecodeError, SSHException, NeedRekeyException)


def TestOneInput(data: bytes) -> None:
    if not data:
        return
    sock = FuzzSocket(data[1:])
    parser = Packetizer(sock) if data[0] & 1 else Transport(sock)
    try:
        if data[0] & 1:
            parser.read_message()
        else:
            parser._check_banner()
    except EXPECTED:
        pass
    finally:
        parser.close()


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
