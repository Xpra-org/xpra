#!/usr/bin/env python3
# ABOUTME: OSS-Fuzz / Atheris harness for the bounded HTTP request reader
# ABOUTME: and the request-line and header parser used before authentication.

# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# https://github.com/Xpra-org/xpra/issues/5148

import io
import sys

import atheris

with atheris.instrument_imports():
    from xpra.net.http.handler import HTTPRequestHandler, MAX_HEADER_SIZE, RequestFile


class FuzzHTTPRequestHandler(HTTPRequestHandler):
    """Parse requests without serving files or writing an error response."""

    def handle_request(self) -> None:
        pass

    def do_HEAD(self) -> None:
        pass

    def send_error(self, *_args, **_kwargs) -> None:
        self.close_connection = True

    def log_error(self, *_args) -> None:
        pass

    def log_message(self, *_args) -> None:
        pass


def TestOneInput(data: bytes) -> None:
    handler = object.__new__(FuzzHTTPRequestHandler)
    handler.rfile = RequestFile(io.BytesIO(data), MAX_HEADER_SIZE)
    handler.wfile = io.BytesIO()
    handler.close_connection = True
    handler.handle_one_request()


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
