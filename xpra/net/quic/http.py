# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import asyncio
import os.path
from collections.abc import Callable

from aioquic.asyncio import QuicConnectionProtocol
from aioquic.h3.connection import H3Connection
from aioquic.h3.events import DataReceived, H3Event
from aioquic.h3.exceptions import H3Error
from aioquic.quic.packet import QuicErrorCode

from xpra.net.quic.common import SERVER_NAME, http_date, binary_headers
from xpra.net.http.directory_listing import list_directory
from xpra.net.http.handler import DIRECTORY_LISTING, translate_path, directory_location, load_path, may_reload_headers
from xpra.net.common import HttpResponse
from xpra.util.str_fn import Ellipsizer
from xpra.log import Logger

log = Logger("quic")


class HttpRequestHandler:
    def __init__(self, xpra_server: object,
                 authority: bytes,
                 connection: H3Connection,
                 protocol: QuicConnectionProtocol,
                 scope: dict,
                 stream_id: int,
                 transmit: Callable[[], None],
                 ):
        self.xpra_server = xpra_server
        self.authority = authority
        self.connection = connection
        self.protocol = protocol
        self.scope = scope
        self.stream_id = stream_id
        self.transmit = transmit

    def send_http3_response(self, code, headers: dict, body: bytes = b"") -> None:
        # the stream must always be ended, or the client keeps on waiting:
        self.send_response_header(code, headers, end_stream=not body)
        if body:
            self.send_response_body(body)
        self.transmit()

    def send_response_header(self, status: int, headers: dict, end_stream: bool = False) -> None:
        full_headers = {
            ":status": str(status),
            "server": SERVER_NAME.encode(),
            "date": http_date().encode(),
        }
        full_headers.update(headers)
        self.connection.send_headers(stream_id=self.stream_id, headers=binary_headers(full_headers),
                                     end_stream=end_stream)

    def send_response_body(self, body: bytes = b"", more_body: bool = False) -> None:
        self.connection.send_data(stream_id=self.stream_id, data=body, end_stream=not more_body)

    def http_event_received(self, event: H3Event) -> None:
        log(f"http_event_received(%s) scope={self.scope}", Ellipsizer(event))
        if isinstance(event, DataReceived):
            # the request has already been answered, ie: when the stream is ended separately from the headers
            return
        method = self.scope.get("method", "")
        req_path = self.scope.get("path", "")
        log.info(f"HTTP request {method} {req_path}")
        scripts = self.xpra_server.get_http_scripts()
        # strip the path after the second slash, ie: `/MenuIcon/category/app`
        script = scripts.get("/" + req_path[1:].split("/", 1)[0])
        log(f"req_path={req_path}, scripts={scripts}")
        if script:
            log(f"request for {req_path} handled using {script}")
            # scripts can block, so they must not run in the asyncio thread:
            future = asyncio.get_running_loop().run_in_executor(None, self.run_script, script, req_path)
            future.add_done_callback(self.script_done)
            return
        if method != "GET":
            message = f"http {method} requests are not supported"
            log.warn(f"Warning: {message}")
            self.protocol.close(QuicErrorCode.APPLICATION_ERROR, message)
            return
        self.handle_get_request(req_path)

    @staticmethod
    def run_script(script: Callable[[str, bytes], HttpResponse], req_path: str) -> HttpResponse:
        try:
            return script(req_path, b"")
        except Exception:
            log.error(f"Error calling script {script}", exc_info=True)
            return 500, {}, b"Server error"

    def script_done(self, future: asyncio.Future) -> None:
        try:
            self.send_http3_response(*future.result())
        except H3Error as e:
            log("script_done(%s) client is gone: %s", future, e)

    def handle_get_request(self, req_path: str) -> None:
        web_root = self.xpra_server._www_dir
        headers_dirs = self.xpra_server._http_headers_dirs
        headers = may_reload_headers(headers_dirs)
        log(f"handle_get_request({req_path}) web_root={web_root}, headers_dir={headers_dirs}")
        path = translate_path(req_path, web_root)
        if not path or not os.path.exists(path):
            self.send_http3_response(404, headers, body=b"Path not found")
            return
        if os.path.isdir(path):
            if not path.endswith('/'):
                # redirect browser - doing basically what apache does
                headers["Location"] = directory_location(req_path)
                self.send_http3_response(301, headers)
                return
            for index in "index.html", "index.htm":
                index = os.path.join(path, index)
                if os.path.exists(index):
                    path = index
                    break
            else:
                if not DIRECTORY_LISTING:
                    self.send_http3_response(403, headers, body=b"Directory listing forbidden")
                    return
                code, extra_headers, body = list_directory(path, req_path)
                headers.update(extra_headers)
                self.send_http3_response(code, headers, body)
                return
        # the headers are a list of `(name, value)` tuples, as bytes:
        accept_encoding = dict(self.scope["headers"]).get(b"accept-encoding", b"").decode("latin1").split(",")
        try:
            code, path_headers, body = load_path(accept_encoding, path)
        except OSError as e:
            log("handle_get_request()", exc_info=True)
            log.error("Error reading '%s':", path)
            log.estr(e)
            self.send_http3_response(404, headers, body=b"File not found")
            return
        headers.update(path_headers)
        self.send_http3_response(code, headers, body)
