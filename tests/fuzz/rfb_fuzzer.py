#!/usr/bin/env python3
# ABOUTME: OSS-Fuzz / Atheris harness for the RFB server parsers,
# ABOUTME: including the unauthenticated handshake and client message parser.

# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# https://github.com/Xpra-org/xpra/issues/5148

import struct
import sys
from types import SimpleNamespace

import atheris

with atheris.instrument_imports():
    from xpra.common import noop
    from xpra.net.rfb.const import RFBVeNCrypt
    from xpra.server.rfb import protocol as rfb_protocol

RFBServerProtocol = rfb_protocol.RFBServerProtocol


class NullLogger:

    def __call__(self, *_args, **_kwargs) -> None:
        pass

    warn = error = estr = __call__


# Invalid challenge lengths are logged at error level by the production parser;
# avoid turning expected fuzz input into unbounded log output.
rfb_protocol.authlog = NullLogger()


class Authenticator:

    def requires_challenge(self) -> bool:
        return True

    def get_challenge(self, _digests) -> tuple[bytes, str]:
        return b"0123456789abcdef", "des"

    def authenticate(self, _caps) -> bool:
        return True


class FuzzRFBServerProtocol(RFBServerProtocol):

    def __init__(self) -> None:
        # Only initialize state read by the parsing methods. Constructing the
        # regular protocol also creates its I/O queues and thread objects.
        self._conn = SimpleNamespace(target="fuzzer")
        self._authenticator = Authenticator()
        self._get_rfb_pixelformat = lambda: (640, 480, 32, 24, False, True, 255, 255, 255, 16, 8, 0)
        self._process_packet_cb = noop
        self.session_name = "fuzzer"
        self._ssl_options = {"cert": "fuzzer"}
        self._vencrypt_subtypes = (RFBVeNCrypt.X509NONE, RFBVeNCrypt.X509VNC)
        self._vencrypt_subtype = 0
        self._challenge = b"0123456789abcdef"
        self.share = False
        self.input_packetcount = 0
        self.read_buffer_size = 65536
        self._packet_parser = self._parse_protocol_handshake
        self.timeout_add = lambda *_args: 0

    def send(self, _data) -> None:
        pass

    def invalid(self, _msg, _data) -> None:
        self._packet_parser = self._parse_invalid

    def _internal_error(self, *_args, **_kwargs) -> None:
        self._packet_parser = self._parse_invalid

    def _send_vencrypt_subtype_ack(self, _accepted: bool) -> bool:
        return True

    def _upgrade_to_tls(self) -> None:
        if self._vencrypt_subtype == RFBVeNCrypt.X509VNC:
            self._send_challenge()
        else:
            self._packet_parser = self._parse_security_result


PARSERS = (
    FuzzRFBServerProtocol._parse_protocol_handshake,
    FuzzRFBServerProtocol._parse_security_handshake,
    FuzzRFBServerProtocol._parse_vencrypt_version,
    FuzzRFBServerProtocol._parse_vencrypt_subtype,
    FuzzRFBServerProtocol._parse_challenge,
    FuzzRFBServerProtocol._parse_security_result,
    FuzzRFBServerProtocol._parse_rfb,
)


def TestOneInput(data: bytes) -> None:
    if not data:
        return
    parser = PARSERS[data[0] % len(PARSERS)]
    buf = bytearray(data[1:])
    if not buf:
        return
    proto = FuzzRFBServerProtocol()
    try:
        consumed = parser(proto, buf)
    except (ValueError, TypeError, IndexError, struct.error):
        return
    assert isinstance(consumed, int), f"parser returned {consumed!r}"
    assert 0 <= consumed <= len(buf), f"parser consumed {consumed} of {len(buf)} bytes"


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
