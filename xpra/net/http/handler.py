# This file is part of Xpra.
# Copyright (C) 2016 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import io
import os
import sys
import glob
import hmac
import time
from time import monotonic
import hashlib
import posixpath
import socket
from urllib.parse import unquote
from email.utils import formatdate
from urllib.request import parse_http_list, parse_keqv_list
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler
from typing import Any
from threading import Lock
from collections.abc import Iterable, Callable

from xpra.net.common import HttpResponse, FULL_INFO, pretty_socket
from xpra.net.http.common import EXTENSION_TO_MIMETYPE
from xpra.util.io import load_binary_file
from xpra.util.objects import AdHocStruct
from xpra.util.str_fn import std, csv, obsc, repr_ellipsized
from xpra.util.env import envbool, envint
from xpra.log import Logger

log = Logger("http")

HTTP_ACCEPT_ENCODING = os.environ.get("XPRA_HTTP_ACCEPT_ENCODING", "br,gzip").split(",")
DIRECTORY_LISTING = envbool("XPRA_HTTP_DIRECTORY_LISTING", False)
# files without a pre-compressed copy are compressed on every request, so keep this cheap (0 to disable):
GZIP_LEVEL = envint("XPRA_HTTP_GZIP_LEVEL", 1)

AUTH_REALM = os.environ.get("XPRA_HTTP_AUTH_REALM", "Xpra")
AUTH_USERNAME = os.environ.get("XPRA_HTTP_AUTH_USERNAME", "")
AUTH_PASSWORD = os.environ.get("XPRA_HTTP_AUTH_PASSWORD", "")
AUTH_DIGEST_ALGORITHM = "SHA-256"
AUTH_DIGEST_QOP = "auth"
AUTH_DIGEST_NONCE_TTL = envint("XPRA_HTTP_AUTH_DIGEST_NONCE_TTL", 300)
# how long clients have to send the request line, headers and body:
REQUEST_TIMEOUT = envint("XPRA_HTTP_REQUEST_TIMEOUT", 10)
# the request is read before authentication, so it must be bounded:
# (`http.server` only limits each line to 64KB and the number of headers to 100, so up to 6.5MB in total)
MAX_HEADER_SIZE = envint("XPRA_HTTP_MAX_HEADER_SIZE", 64 * 1024)  # the request line and headers combined
MAX_POST_SIZE = envint("XPRA_HTTP_MAX_POST_SIZE", 64 * 1024)
# HTTP request lines can contain terminal controls even when a request is rejected.
# Escape them here so HTTP logs remain safe if the global log escaping is disabled.
HTTP_LOG_ESCAPE = str.maketrans({c: f"\\x{c:02x}" for c in (*range(0x20), *range(0x7f, 0xa0))})
HTTP_LOG_ESCAPE[ord("\\")] = "\\\\"


http_headers_cache: dict[str, str] = {}
http_headers_time: dict[str, float] = {}
auth_digest_nonces: dict[str, float] = {}
lock = Lock()


def may_reload_headers(http_headers_dirs: Iterable[str]) -> dict[str, str]:
    with lock:
        return locked_reload_headers(http_headers_dirs)


def locked_reload_headers(http_headers_dirs: Iterable[str]) -> dict[str, str]:
    mtimes: dict[str, float] = {}
    global http_headers_cache
    if http_headers_cache:
        # do we need to refresh the cache?
        for d in http_headers_dirs:
            if os.path.exists(d) and os.path.isdir(d):
                mtime = float(os.path.getmtime(d))
                if mtime > http_headers_time.get(d, -1):
                    mtimes[d] = mtime
        if not mtimes:
            return http_headers_cache.copy()
        log("headers directories have changed: %s", mtimes)
    headers: dict[str, str] = {}
    for d in http_headers_dirs:
        if not os.path.exists(d) or not os.path.isdir(d):
            continue
        mtime = os.path.getmtime(d)
        for f in sorted(os.listdir(d)):
            header_file = os.path.join(d, f)
            if not os.path.isfile(header_file):
                continue
            log("may_reload_headers() loading from '%s'", header_file)
            h: dict[str, str] = {}
            with open(header_file, encoding="latin1") as hf:
                for line in hf:
                    sline = line.strip().rstrip("\r\n").strip()
                    if sline.startswith("#") or not sline:
                        continue
                    parts = sline.split("=", 1)
                    if len(parts) != 2 and sline.find(":") > 0:
                        parts = sline.split(":", 1)
                    if len(parts) != 2:
                        continue
                    h[parts[0].strip()] = parts[1].strip()
            log(f"may_reload_headers() {header_file}={h!r}")
            headers.update(h)
        http_headers_time[d] = mtime
    log(f"may_reload_headers() headers={headers!r}, mtime={mtimes}")
    http_headers_cache = headers
    return headers.copy()


def digest_hash(algorithm: str, value: str) -> str:
    alg = (algorithm or "MD5").lower()
    if alg == "sha-256":
        alg = "sha256"
    if alg not in ("md5", "sha256"):
        raise ValueError(f"unsupported HTTP digest algorithm: {algorithm!r}")
    h = hashlib.new(alg)
    h.update(value.encode("utf-8"))
    return h.hexdigest()


def make_digest_nonce() -> str:
    now = time.monotonic()
    nonce = os.urandom(24).hex()
    with lock:
        # opportunistic cleanup avoids unbounded cache growth
        for value, expires in tuple(auth_digest_nonces.items()):
            if expires <= now:
                auth_digest_nonces.pop(value, None)
        auth_digest_nonces[nonce] = now + AUTH_DIGEST_NONCE_TTL
    return nonce


def validate_digest_nonce(nonce: str) -> tuple[bool, bool]:
    now = time.monotonic()
    with lock:
        expires = auth_digest_nonces.get(nonce, 0)
        if expires > now:
            return True, False
        if nonce in auth_digest_nonces:
            auth_digest_nonces.pop(nonce, None)
            return False, True
    return False, False


def parse_digest_authorization(auth: str) -> dict[str, str]:
    if not auth.startswith("Digest "):
        return {}
    try:
        return parse_keqv_list(parse_http_list(auth.split("Digest ", 1)[1]))
    except (IndexError, ValueError):
        return {}


def make_digest_challenge(stale: bool = False) -> str:
    fields = [
        f'realm="{AUTH_REALM}"',
        f'nonce="{make_digest_nonce()}"',
        f'algorithm={AUTH_DIGEST_ALGORITHM}',
        f'qop="{AUTH_DIGEST_QOP}"',
    ]
    if stale:
        fields.append("stale=true")
    return "Digest " + ", ".join(fields)


def translate_path(path: str, web_root: str = "/usr/share/xpra/www") -> str:
    if not web_root:
        return ""
    # code duplicated from superclass since we can't easily inject the web_root..
    s = path
    # abandon query parameters
    path = path.split('?', 1)[0]
    path = path.split('#', 1)[0]
    # Don't forget explicit trailing slash when normalizing. Issue17324
    trailing_slash = path.rstrip().endswith('/')
    path = posixpath.normpath(unquote(path))
    words = path.split('/')
    words = list(filter(None, words))
    path = web_root
    for word in words:
        word = os.path.splitdrive(word)[1]
        word = os.path.split(word)[1]
        if word in (os.curdir, os.pardir):
            continue
        path = os.path.join(path, word)
    if trailing_slash:
        path += '/'
    # hack for locating the default desktop background at runtime:
    if not os.path.exists(path) and (s.endswith("/background.png") or s.endswith("/background.jpg")):
        ext = s.split(".")[-1]
        path = find_background_path(ext)
        if not os.path.exists(path):
            # better send something than a 404,
            # use a transparent 1x1 image:
            path = os.path.join(web_root, "icons", "empty.png")
    log("translate_path(%s)=%s", s, path)
    return path


def directory_location(url: str) -> str:
    """
    Where to redirect a request for a directory without its trailing slash:
    the request's own path with the slash appended, and its query string.
    Leading slashes are collapsed, so this is never a network-path reference to another host (`//host/dir/`).
    """
    path, sep, query = url.split("#", 1)[0].partition("?")
    return "/" + path.lstrip("/") + "/" + sep + query


def find_background_path(fmt="png") -> str:
    assert fmt in ("png", "jpg"), f"unsupported background image type: {fmt!r}"
    from xpra.platform.paths import get_desktop_background_paths
    paths = get_desktop_background_paths()
    path = ""
    for p in paths:
        matches = glob.glob(p)
        if matches:
            path = matches[0]
            break
    session_dir = os.environ.get("XPRA_SESSION_DIR", "")
    if path.endswith(".jxl") and session_dir:
        filename = os.path.join(session_dir, f"background.{fmt}")
        if os.path.exists(filename):
            return filename
        # try to convert it to png:
        from xpra.util.io import which
        djxl = which("djxl")
        log(f"found jxl: {path!r}, {djxl=}")
        if djxl:
            from subprocess import run, PIPE
            result = run([djxl, path, "-", "--output_format", fmt], stdout=PIPE, stderr=PIPE)
            if result.returncode == 0:
                img_data = result.stdout
                with open(filename, "wb") as f:
                    f.write(img_data)
                return filename
    if not path:
        log(f"no background images found matching {paths!r}")
    return path


def load_path(accept_encoding: list[str], path: str) -> tuple[int, dict[str, Any], bytes]:
    ext = os.path.splitext(path)[1]
    extra_headers: dict[str, Any] = {}
    with open(path, "rb") as f:
        # Always read in binary mode. Opening files in text mode may cause
        # newline translations, making the actual size of the content
        # transmitted *less* than the content-length!
        fs = os.fstat(f.fileno())
        content_length = fs[6]
        content_type = EXTENSION_TO_MIMETYPE.get(ext, "")
        if not content_type:
            import mimetypes
            if not mimetypes.inited:
                mimetypes.init()
            ctype = mimetypes.guess_type(path, False)
            if ctype and ctype[0]:
                content_type = ctype[0]
        log("guess_type(%s)=%s", path, content_type)
        if content_type:
            extra_headers["Content-type"] = content_type
        accept = tuple(accept_encoding)
        accept = tuple(x.split(";")[0].strip() for x in accept)
        content = None
        log("accept-encoding=%s", csv(accept))
        for enc in HTTP_ACCEPT_ENCODING:
            # find a matching pre-compressed file:
            if enc not in accept:
                continue
            compressed_path = f"{path}.{enc}"  # ie: "/path/to/index.html.br"
            if not os.path.exists(compressed_path):
                continue
            if not os.path.isfile(compressed_path):
                log.warn(f"Warning: {compressed_path!r} is not a file!")
                continue
            if not os.access(compressed_path, os.R_OK):
                log.warn(f"Warning: {compressed_path!r} is not readable")
                continue
            st = os.stat(compressed_path)
            if st.st_size == 0:
                log.warn(f"Warning: {compressed_path!r} is empty")
                continue
            log("sending pre-compressed file '%s'", compressed_path)
            # read pre-gzipped file:
            with open(compressed_path, "rb") as cf:
                content = cf.read()
            assert content, f"no data in {compressed_path!r}"
            extra_headers["Content-Encoding"] = enc
            break
        if not content:
            content = f.read()
            if len(content) != content_length:
                raise RuntimeError(f"expected {path!r} to contain {content_length} bytes but read {len(content)} bytes")
            if all((
                    GZIP_LEVEL > 0,
                    content_length > 128,
                    "gzip" in accept,
                    "gzip" in HTTP_ACCEPT_ENCODING,
                    ext not in (".png",),
            )):
                # gzip it on the fly:
                import zlib  # pylint: disable=import-outside-toplevel
                gzip_compress = zlib.compressobj(GZIP_LEVEL, zlib.DEFLATED, zlib.MAX_WBITS | 16)
                compressed_content = gzip_compress.compress(content) + gzip_compress.flush()
                if len(compressed_content) < content_length:
                    log("gzip compressed '%s': %i down to %i bytes", path, content_length, len(compressed_content))
                    extra_headers["Content-Encoding"] = "gzip"
                    content = compressed_content
        extra_headers |= {
            "Content-Length": len(content),
            # ie: "Sun, 06 Nov 1994 08:49:37 GMT", the "IMF-fixdate" format of RFC 9110:
            "Last-Modified": formatdate(fs.st_mtime, usegmt=True),
        }
        return 200, extra_headers, content


class RequestReader(io.RawIOBase):
    """
    Reads from the socket, but only until the deadline:
    the socket timeout only applies to each read,
    so a client sending its request slowly enough could hold on to the connection forever.
    """

    def __init__(self, sock, timeout: float):
        self.sock = sock
        self.sock_timeout = sock.gettimeout()
        self.deadline = monotonic() + timeout

    def readable(self) -> bool:
        return True

    def readinto(self, buf) -> int:
        if self.deadline:
            remaining = self.deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("the http request is incomplete")
            timeout = self.sock_timeout
            self.sock.settimeout(remaining if timeout is None else min(timeout, remaining))
        return self.sock.recv_into(buf)

    def clear_deadline(self) -> None:
        if self.deadline:
            self.deadline = 0
            self.sock.settimeout(self.sock_timeout)


class RequestTooLarge(HTTPException):
    pass


class RequestFile(io.BufferedReader):
    """
    Limits the combined size of the lines read: the request line and the headers.
    """

    def __init__(self, raw, limit: int):
        super().__init__(raw)
        self.limit = limit
        self.remaining = limit

    def readline(self, size: int | None = -1) -> bytes:
        remaining = self.remaining
        if remaining < 0:
            return super().readline(size)
        # read one more byte than we allow, to detect lines that exceed the limit:
        if size is None or size < 0 or size > remaining + 1:
            size = remaining + 1
        line = super().readline(size)
        if len(line) > remaining:
            raise RequestTooLarge(f"the request line and headers exceed the {self.limit} bytes limit")
        self.remaining = remaining - len(line)
        return line

    def clear_limit(self) -> None:
        self.remaining = -1


# noinspection PyPep8Naming
class HTTPRequestHandler(BaseHTTPRequestHandler):
    """
    Xpra's builtin HTTP server.
    * locates the desktop background file at "/background.png" dynamically if missing,
    * supports the magic ?echo-headers query,
    * loads http headers from a directory (and caches the data),
    * sets cache headers on responses,
    * supports delegation to external script classes,
    * supports pre-compressed brotli and gzip, can gzip on-the-fly,
    (subclassed in WebSocketRequestHandler to add WebSocket support)
    """

    wbufsize = 0  # we flush explicitly when needed
    server_version = "Xpra-HTTP-Server"
    sys_version = "Python/" + ".".join(str(vnum) for vnum in sys.version_info[:FULL_INFO+1])

    def __init__(self, sock, addr,
                 web_root: str = "/usr/share/xpra/www/",
                 http_headers_dirs: Iterable[str] = ("/etc/xpra/http-headers", ),
                 script_paths: dict[str, Callable[[str, bytes], HttpResponse]] = None,
                 username: str = AUTH_USERNAME,
                 password: str = AUTH_PASSWORD):
        self.web_root = web_root
        self.http_headers_dirs = http_headers_dirs
        self.script_paths = script_paths or {}
        self.username = username
        self.password = password
        server = AdHocStruct()
        server.logger = log
        self.directory_listing = DIRECTORY_LISTING
        self.extra_headers: dict[str, Any] = {}
        self.post_data = b""
        super().__init__(sock, addr, server)

    def setup(self) -> None:
        super().setup()
        self.rfile.close()
        self.rfile = RequestFile(RequestReader(self.connection, REQUEST_TIMEOUT), MAX_HEADER_SIZE)

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except RequestTooLarge as e:
            # `parse_request` handles this error for the headers, so this is the request line:
            log("handle_one_request() %s", e)
            self.requestline = self.request_version = self.command = ""
            self.close_connection = True
            self.send_error(414)

    def parse_request(self) -> bool:
        ok = False
        try:
            # a `RequestTooLarge` exception raised while reading the headers is sent as a 431 error:
            ok = super().parse_request()
            return ok
        finally:
            # the request line and headers have been read:
            if isinstance(self.rfile, RequestFile):
                self.rfile.clear_limit()
            # a POST request remains subject to the deadline until `do_POST` has read its body:
            if not ok or self.command != "POST":
                self.clear_request_deadline()

    def clear_request_deadline(self) -> None:
        if isinstance(raw := getattr(self.rfile, "raw", None), RequestReader):
            raw.clear_deadline()

    def log_error(self, fmt, *args) -> None:  # pylint: disable=arguments-differ
        # don't log 404s at error level:
        if len(args) == 1 and isinstance(args[0], TimeoutError):
            log(fmt, *args)
        elif len(args) == 2 and args[0] == 404:
            log(fmt, *args)
        else:
            log.error(fmt, *args)

    def log_message(self, fmt, *args) -> None:  # pylint: disable=arguments-differ
        if args and len(args) == 3 and fmt == '"%s" %s %s' and args[1] == "400":
            fmt = '"%r" %s %s'
            largs = list(args)
            largs[0] = repr_ellipsized(args[0])
            args = tuple(largs)
        log("%s", (fmt % args).translate(HTTP_LOG_ESCAPE))

    def end_headers(self) -> None:
        # magic for querying request header values:
        path = getattr(self, "path", "")
        if path.endswith("?echo-headers"):
            # ie: "en-GB,en-US;q=0.8,en;q=0.6"
            if accept := self.headers.get("Accept-Language"):
                self.extra_headers["Echo-Accept-Language"] = std(accept, extras="-,./:;=")
        headers = self.get_headers()
        if self.extra_headers:
            headers.update(self.extra_headers)
        if headers:
            for k, v in headers.items():
                self.send_header(k, v)
        super().end_headers()

    def get_headers(self) -> dict[str, str]:
        return may_reload_headers(self.http_headers_dirs)

    def do_POST(self) -> None:
        # the body is read before authentication,
        # so it must be bounded in size and still be subject to the request deadline:
        value = self.headers.get("Content-Length", "0").strip()
        if not (value.isascii() and value.isdigit()):
            self.send_error(400, "Invalid Content-Length")
            return
        try:
            length = int(value)
        except ValueError:
            # Python limits the number of digits converted to an integer.
            self.send_error(400, "Invalid Content-Length")
            return
        if length > MAX_POST_SIZE:
            self.send_error(413, f"Request body exceeds the {MAX_POST_SIZE} bytes limit")
            return
        # a `TimeoutError` is handled by `handle_one_request`:
        data = self.rfile.read(length)
        if len(data) != length:
            log("POST request body truncated: %i bytes instead of %i", len(data), length)
            self.close_connection = True
            return
        self.clear_request_deadline()
        log("POST data=%s (%i bytes)", repr_ellipsized(data), length)
        self.post_data = data
        with log.trap_error("Error processing POST request"):
            self.handle_request()

    def do_GET(self) -> None:
        self.handle_request()

    def handle_authentication(self) -> bool:
        if not self.password:
            return True
        authlog = Logger("auth")

        def auth_err(msg: str, stale: bool = False) -> bool:
            self.do_AUTHHEAD(stale=stale)
            authlog.warn(f"http authentication failed: {msg}")
            try:
                peername = self.request.getpeername()
                authlog.warn(" from %s", pretty_socket(peername))
            except (AttributeError, OSError):
                pass
            return False

        auth = self.headers.get("Authorization")
        authlog("handle_request() auth header=%s", auth)
        if not auth:
            return auth_err("missing authentication header")
        if auth.startswith("Digest "):
            valid, msg, stale = self.verify_digest_authentication(auth)
            if valid:
                authlog("http digest authentication passed")
                return True
            return auth_err(msg, stale)
        if auth.startswith("Basic "):
            valid, msg = self.verify_basic_authentication(auth)
            if valid:
                authlog("http basic authentication passed")
                return True
            return auth_err(msg)
        return auth_err("invalid authentication header")

    def verify_basic_authentication(self, auth: str) -> tuple[bool, str]:
        b64str = auth.split("Basic ", 1)[1]
        import base64
        try:
            s = base64.b64decode(b64str).decode("utf8")
        except ValueError:
            s = ""
        if s.find(":") < 0:
            return False, "invalid authentication format"
        username, password = s.split(":", 1)
        if not self.check_http_credentials(username, password):
            return False, "invalid credentials"
        return True, ""

    def check_http_credentials(self, username: str, password: str) -> bool:
        # compare bytes in constant time: `compare_digest` raises `TypeError` for non-ascii strings,
        # and check both so the time taken does not reveal whether the username matched:
        username_ok = not self.username or hmac.compare_digest(username.encode(), self.username.encode())
        password_ok = hmac.compare_digest(password.encode(), self.password.encode())
        if not (username_ok and password_ok):
            authlog = Logger("auth")
            authlog("http authentication: expected %s:%s but received %s:%s",
                    self.username or "", obsc(self.password), username, obsc(password))
            return False
        return True

    def verify_digest_authentication(self, auth: str) -> tuple[bool, str, bool]:
        fields = parse_digest_authorization(auth)
        if not fields:
            return False, "invalid digest authentication format", False
        username = fields.get("username", "")
        realm = fields.get("realm", "")
        nonce = fields.get("nonce", "")
        uri = fields.get("uri", "")
        response = fields.get("response", "")
        qop = fields.get("qop", "")
        nc = fields.get("nc", "")
        cnonce = fields.get("cnonce", "")
        algorithm = fields.get("algorithm", "MD5")
        if not all((username, realm, nonce, uri, response, qop, nc, cnonce)):
            return False, "missing digest authentication field", False
        if realm != AUTH_REALM:
            return False, "invalid digest authentication realm", False
        if qop != AUTH_DIGEST_QOP:
            return False, "invalid digest authentication qop", False
        if uri != self.path:
            return False, "invalid digest authentication uri", False
        try:
            if int(nc, 16) <= 0:
                return False, "invalid digest authentication nonce-count", False
        except ValueError:
            return False, "invalid digest authentication nonce-count", False
        nonce_valid, stale = validate_digest_nonce(nonce)
        if not nonce_valid and not stale:
            return False, "invalid digest authentication nonce", False
        try:
            ha1 = digest_hash(algorithm, f"{username}:{realm}:{self.password}")
            ha2 = digest_hash(algorithm, f"{self.command}:{uri}")
            expected = digest_hash(algorithm, f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")
        except ValueError:
            return False, "unsupported digest authentication algorithm", False
        # compare bytes: `compare_digest` raises `TypeError` for non-ascii strings
        response_ok = hmac.compare_digest(expected.encode(), response.encode())
        username_ok = not self.username or hmac.compare_digest(username.encode(), self.username.encode())
        if not (username_ok and response_ok):
            return False, "invalid credentials", False
        # Only clients with valid credentials should be prompted to retry with a new nonce.
        if stale:
            return False, "stale digest authentication nonce", True
        return True, "", False

    def handle_request(self) -> None:
        if not self.handle_authentication():
            return
        if content := self.send_head():
            try:
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError, socket.error) as e:
                # ssl.SSLEOFError is a socket.error
                log("handle_request() %s", e)
            except TypeError:
                self.close_connection = True
                log("handle_request()", exc_info=True)
                log.error("Error handling http request")
                log.error(" for '%s'", self.path)
                log.error(" content type is %s", type(content))
            except Exception:
                self.close_connection = True
                log.error("Error handling http request")
                log.error(" for '%s'", self.path, exc_info=True)

    def do_HEAD(self) -> None:
        self.send_head()

    def do_AUTHHEAD(self, stale: bool = False) -> None:
        body = b"Authentication required\n"
        self.send_response(401)
        if self.password:
            self.send_header("WWW-Authenticate", make_digest_challenge(stale))
            self.send_header("WWW-Authenticate", f"Basic realm=\"{AUTH_REALM}\"")
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None) -> None:
        custom = os.path.join(self.web_root, f"{code}.html")
        if os.path.exists(custom) and os.path.isfile(custom):
            body = load_binary_file(custom)
            if body:
                self.send_response(code, message)
                self.send_header('Connection', 'close')
                self.send_header("Content-Type", self.error_content_type)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                if self.command != 'HEAD' and body:
                    self.wfile.write(body)
                return
        try:
            super().send_error(code, message, explain)
        except OSError:
            log(f"failed to send {code} error - maybe some of the headers were already sent?", exc_info=True)

    # code taken from MIT licensed code in GzipSimpleHTTPServer.py
    def send_head(self) -> bytes:
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        # strip path after second slash:
        script_path = path
        while script_path.rfind("/", 1) > 0:
            script_path = script_path[:script_path.rfind("/", 1)]
        script = self.script_paths.get(script_path)
        log("send_head() script(%s)=%s", script_path, script)
        if script:
            log("request for %s handled using %s", path, script)
            try:
                code, headers, body = script(path, self.post_data)
            except Exception:
                log.error(f"Error calling script {script}", exc_info=True)
                self.send_error(500, "Server error")
                return b""
            self.send_response(code)
            self.extra_headers.update(headers or {})
            self.end_headers()
            return body
        path = translate_path(self.path, self.web_root)
        if not path or not os.path.exists(path):
            self.send_error(404, "Path not found")
            return b""
        if os.path.isdir(path):
            if not path.endswith('/'):
                # redirect browser - doing basically what apache does
                self.send_response(301)
                self.send_header("Location", directory_location(self.path))
                self.end_headers()
                return b""
            for index in "index.html", "index.htm":
                index = os.path.join(path, index)
                if os.path.exists(index):
                    path = index
                    break
            else:
                if not self.directory_listing:
                    self.send_error(403, "Directory listing forbidden")
                    return b""
                from xpra.net.http.directory_listing import list_directory
                code, headers, body = list_directory(path, self.path)
                self.send_response(code)
                self.extra_headers.update(headers)
                self.end_headers()
                return body
        try:
            accept_encoding = self.headers.get("accept-encoding", "").split(",")
            code, extra_headers, content = load_path(accept_encoding, path)
            self.send_response(code)
            self.extra_headers.update(extra_headers)
            self.end_headers()
            return content
        except OSError as e:
            self.close_connection = True
            log("send_head()", exc_info=True)
            if not isinstance(e, ConnectionResetError):
                log.error("Error sending '%s':", path)
                emsg = str(e)
                if emsg.endswith(f": '{path}'"):
                    log.error(" %s", emsg.rsplit(":", 1)[0])
                else:
                    log.estr(e)
                self.send_error(404, "File not found")
            return b""
