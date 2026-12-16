#!/usr/bin/env python3
# ABOUTME: OSS-Fuzz / Atheris harness for the RDP TPKT framing and X.224
# ABOUTME: connection handshake parsers, which process unauthenticated input.

# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# https://github.com/Xpra-org/xpra/issues/5148

import sys

import atheris

with atheris.instrument_imports():
    from xpra.net.rdp.protocol import (
        parse_tpkt, parse_x224_connection_request, parse_x224_connection_confirm,
    )


def TestOneInput(data: bytes) -> None:
    try:
        payload, consumed = parse_tpkt(data)
    except ValueError:
        return
    assert 0 <= consumed <= len(data), f"parser consumed {consumed} of {len(data)} bytes"
    if not consumed:
        assert not payload
        return
    for parser in (parse_x224_connection_request, parse_x224_connection_confirm):
        try:
            parser(payload)
        except ValueError:
            pass


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
