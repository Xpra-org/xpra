# This file is part of Xpra.
# Copyright (C) 2016 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import io
import os
import sys
import glob
import hmac
from time import monotonic
import hashlib
import posixpath
from urllib.parse import unquote, urlsplit, urlunsplit
from email.utils import formatdate
from urllib.request import parse_http_list, parse_keqv_list
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler
from typing import Any
from threading import Lock
from collections.abc import Iterable, Callable

from xpra.os_util import WIN32
from xpra.net.common import HttpResponse, FULL_INFO, pretty_socket
from xpra.net.http.common import DEFAULT_HTTP_HOSTS, EXTENSION_TO_MIMETYPE, http_host_allowed, parse_http_authority
from xpra.util.io import load_binary_file
from xpra.util.objects import AdHocStruct
from xpra.util.str_fn import std, csv, obsc, repr_ellipsized
from xpra.util.env import envbool, envint, first_time
from xpra.log import Logger

log = Logger("http")

HTTP_ACCEPT_ENCODING = os.environ.get("XPRA_HTTP_ACCEPT_ENCODING", "br,gzip").split(",")
DIRECTORY_LISTING = envbool("XPRA_HTTP_DIRECTORY_LISTING", False)
# files without a pre-compressed copy are compressed on every request, so keep this cheap (0 to disable):
GZIP_LEVEL = envint("XPRA_HTTP_GZIP_LEVEL", 1)
# static files up to this size are kept in memory, and so is their on-the-fly compressed version:
MAX_CACHE_FILE_SIZE = envint("XPRA_HTTP_MAX_CACHE_FILE_SIZE", 1024 * 1024)

AUTH_REALM = os.environ.get("XPRA_HTTP_AUTH_REALM", "Xpra")
AUTH_USERNAME = os.environ.get("XPRA_HTTP_AUTH_USERNAME", "")
AUTH_PASSWORD = os.environ.get("XPRA_HTTP_AUTH_PASSWORD", "")
# basic authentication sends the password in clear, unless the connection uses TLS,
# all browsers support digest authentication instead (Safari and iOS browsers: MD5 only):
AUTH_BASIC = envbool("XPRA_HTTP_AUTH_BASIC", False)
# the digest algorithms we know how to verify, and the `hashlib` name for each:
DIGEST_HASHES: dict[str, str] = {
    "SHA-256": "sha256",
    "MD5": "md5",
}


def get_digest_algorithms() -> tuple[str, ...]:
    algorithms: list[str] = []
    for name in os.environ.get("XPRA_HTTP_AUTH_DIGEST_ALGORITHMS", "SHA-256,MD5").split(","):
        name = name.strip().upper()
        if not name or name in algorithms:
            continue
        if name not in DIGEST_HASHES:
            log.warn(f"Warning: unsupported HTTP digest algorithm {name!r} ignored")
            log.warn(" use: %s", csv(DIGEST_HASHES))
            continue
        algorithms.append(name)
    if not algorithms:
        log.warn("Warning: no valid HTTP digest algorithms, digest authentication is disabled")
    return tuple(algorithms)


# the digest algorithms we offer and accept, in order of preference
# (Safari and all iOS browsers only support MD5):
AUTH_DIGEST_ALGORITHMS = get_digest_algorithms()
AUTH_DIGEST_QOP = "auth"
AUTH_DIGEST_NONCE_TTL = envint("XPRA_HTTP_AUTH_DIGEST_NONCE_TTL", 300)
# how many nonces we track the nonce-counts of, to detect replays:
AUTH_DIGEST_MAX_NONCES = envint("XPRA_HTTP_AUTH_DIGEST_MAX_NONCES", 1024)
# how far out of order concurrent requests using the same nonce may arrive:
AUTH_DIGEST_NC_WINDOW = 64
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
# (path, encoding): ((inode, size, mtime), content)
# the encoding is "gzip" for the files compressed on the fly, empty otherwise:
file_cache: dict[tuple[str, str], tuple[tuple[int, int, int], bytes]] = {}
lock = Lock()
# digest nonces are stateless: they carry their issue time, authenticated with this per-process key
AUTH_DIGEST_NONCE_KEY = os.urandom(32)
# counted from here rather than from boot, so nonces do not reveal the host's uptime:
AUTH_DIGEST_NONCE_EPOCH = monotonic()
# nonce: (highest nonce-count, bitmap of the nonce-counts seen below it)
# only requests that have authenticated add entries:
auth_digest_nonce_counts: dict[str, tuple[int, int]] = {}
# the state of nonces issued at or before this time has been discarded:
auth_digest_nonce_floor = -1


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
    hash_name = DIGEST_HASHES.get(algorithm.upper(), "")
    if not hash_name:
        raise ValueError(f"unsupported HTTP digest algorithm: {algorithm!r}")
    return hashlib.new(hash_name, value.encode("utf-8")).hexdigest()


def nonce_time() -> int:
    # in milliseconds
    return int((monotonic() - AUTH_DIGEST_NONCE_EPOCH) * 1000)


def sign_digest_nonce(value: str) -> str:
    return value + "-" + hmac.new(AUTH_DIGEST_NONCE_KEY, value.encode(), hashlib.sha256).hexdigest()


def make_digest_nonce(issued: int | None = None) -> str:
    # RFC 7616 section 3.3: "time-stamp H(time-stamp ":" secret-data)",
    # so unauthenticated clients cannot make us store anything,
    # plus a random part so that clients never share a nonce:
    if issued is None:
        issued = nonce_time()
    return sign_digest_nonce("%x.%s" % (issued, os.urandom(8).hex()))


def digest_nonce_issued(nonce: str) -> int:
    # only for nonces that `validate_digest_nonce` has accepted
    return int(nonce.split(".", 1)[0], 16)


def validate_digest_nonce(nonce: str) -> tuple[bool, bool]:
    # compare bytes: `compare_digest` raises `TypeError` for non-ascii strings
    if not hmac.compare_digest(sign_digest_nonce(nonce.rsplit("-", 1)[0]).encode(), nonce.encode()):
        return False, False
    if nonce_time() - digest_nonce_issued(nonce) >= AUTH_DIGEST_NONCE_TTL * 1000:
        return False, True
    return True, False


def record_digest_nonce_count(nonce: str, count: int) -> bool:
    """
    Records a nonce-count used with a valid nonce, by a request that has authenticated.
    Returns `False` if it may have been used with this nonce before.
    """
    issued = digest_nonce_issued(nonce)
    with lock:
        # checked again with the lock held, so we never discard the state of a nonce that is still accepted:
        if issued <= auth_digest_nonce_floor or nonce_time() - issued >= AUTH_DIGEST_NONCE_TTL * 1000:
            return False
        highest, seen = auth_digest_nonce_counts.get(nonce, (0, 0))
        if count > highest:
            shift = count - highest
            seen = ((seen << shift) | 1) & ((1 << AUTH_DIGEST_NC_WINDOW) - 1) if shift < AUTH_DIGEST_NC_WINDOW else 1
            highest = count
        else:
            offset = highest - count
            if offset >= AUTH_DIGEST_NC_WINDOW or seen & (1 << offset):
                return False
            seen |= 1 << offset
        if nonce not in auth_digest_nonce_counts and len(auth_digest_nonce_counts) >= AUTH_DIGEST_MAX_NONCES:
            expire_digest_nonce_counts()
        if issued > auth_digest_nonce_floor:
            auth_digest_nonce_counts[nonce] = (highest, seen)
    return True


def expire_digest_nonce_counts() -> None:
    # called with the lock held, when the cache is full
    global auth_digest_nonce_floor
    now = nonce_time()
    for nonce in tuple(auth_digest_nonce_counts):
        if now - digest_nonce_issued(nonce) >= AUTH_DIGEST_NONCE_TTL * 1000:
            del auth_digest_nonce_counts[nonce]
    if len(auth_digest_nonce_counts) >= AUTH_DIGEST_MAX_NONCES:
        # still full: start again, and make clients fetch new nonces
        auth_digest_nonce_counts.clear()
        auth_digest_nonce_floor = now


def parse_digest_authorization(auth: str) -> dict[str, str]:
    if not auth.startswith("Digest "):
        return {}
    try:
        return parse_keqv_list(parse_http_list(auth.split("Digest ", 1)[1]))
    except (IndexError, ValueError):
        return {}


def make_digest_challenge(algorithm: str, nonce: str, stale: bool = False) -> str:
    fields = [
        f'realm="{AUTH_REALM}"',
        f'nonce="{nonce}"',
        f'algorithm={algorithm}',
        f'qop="{AUTH_DIGEST_QOP}"',
    ]
    if stale:
        fields.append("stale=true")
    return "Digest " + ", ".join(fields)


# the rules of Python's `ntpath.isreserved()` for a single name, plus `COM0` and `LPT0` on the side of caution:
# a name with a drive (`C:`), a stream (`::$DATA`) or a separator is reserved too
RESERVED_CHARS = frozenset({chr(i) for i in range(32)} | set('"*/:<>?\\|'))
RESERVED_NAMES = frozenset((
    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
    *(f"{device}{n}" for device in ("COM", "LPT") for n in "0123456789\xb9\xb2\xb3"),
))


def is_reserved_name(name: str) -> bool:
    """
    Names that MS Windows would not open as a plain file of that name:
    devices (`NUL`, `com1.txt`), streams (`index.html::$DATA`), drives, UNC and device paths,
    and names ending with dots or spaces, which it strips.
    """
    if name[-1:] in (".", " "):
        return True
    if RESERVED_CHARS.intersection(name):
        return True
    return name.partition(".")[0].rstrip(" ").upper() in RESERVED_NAMES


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
        if word in (os.curdir, os.pardir):
            continue
        if WIN32 and is_reserved_name(word):
            log("translate_path(%r) refused %r", s, word)
            return ""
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
    if fmt not in ("png", "jpg"):
        raise ValueError(f"unsupported background image type: {fmt!r}")
    from xpra.platform.paths import get_desktop_background_paths
    paths = get_desktop_background_paths()
    path = ""
    for p in paths:
        if matches := glob.glob(p):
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
            from subprocess import run
            result = run([djxl, path, "-", "--output_format", fmt], capture_output=True)
            if result.returncode == 0:
                img_data = result.stdout
                with open(filename, "wb") as f:
                    f.write(img_data)
                return filename
    if not path:
        log(f"no background images found matching {paths!r}")
    return path


def file_cache_key(st: os.stat_result) -> tuple[int, int, int]:
    # a file that has been modified or replaced must not be served from the cache:
    return st.st_ino, st.st_size, st.st_mtime_ns


def get_cached(path: str, encoding: str, st: os.stat_result) -> bytes | None:
    entry = file_cache.get((path, encoding))
    if entry and entry[0] == file_cache_key(st):
        return entry[1]
    return None


def set_cached(path: str, encoding: str, st: os.stat_result, content: bytes) -> None:
    if st.st_size <= MAX_CACHE_FILE_SIZE:
        file_cache[(path, encoding)] = (file_cache_key(st), content)
        return
    file_cache.pop((path, encoding), None)
    if first_time(f"http-not-cached-{path}"):
        log.warn(f"Warning: {path!r} is too large to be cached, it will be read on every request")
        log.warn(f" {st.st_size} bytes, the limit is {MAX_CACHE_FILE_SIZE} (XPRA_HTTP_MAX_CACHE_FILE_SIZE)")


def read_file(f, path: str, st: os.stat_result) -> bytes:
    # the file is opened even when it is cached, so that its permissions are still checked:
    content = get_cached(path, "", st)
    if content is None:
        content = f.read()
        if len(content) != st.st_size:
            raise RuntimeError(f"expected {path!r} to contain {st.st_size} bytes but read {len(content)} bytes")
        set_cached(path, "", st, content)
    return content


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
                content = read_file(cf, compressed_path, os.fstat(cf.fileno()))
            if not content:
                # ie: it is being re-generated
                log.warn(f"Warning: no data in {compressed_path!r}")
                continue
            extra_headers["Content-Encoding"] = enc
            break
        if not content:
            content = read_file(f, path, fs)
            if all((
                    GZIP_LEVEL > 0,
                    content_length > 128,
                    "gzip" in accept,
                    "gzip" in HTTP_ACCEPT_ENCODING,
                    ext not in (".png",),
            )):
                # gzip it on the fly, unless we already have:
                compressed_content = get_cached(path, "gzip", fs)
                if compressed_content is None:
                    import zlib  # pylint: disable=import-outside-toplevel
                    gzip_compress = zlib.compressobj(GZIP_LEVEL, zlib.DEFLATED, zlib.MAX_WBITS | 16)
                    compressed_content = gzip_compress.compress(content) + gzip_compress.flush()
                    if len(compressed_content) >= content_length:
                        # not worth it, cache that too:
                        compressed_content = b""
                    set_cached(path, "gzip", fs, compressed_content)
                if compressed_content:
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
                 password: str = AUTH_PASSWORD,
                 http_hosts: frozenset[str] = DEFAULT_HTTP_HOSTS):
        self.web_root = web_root
        self.http_headers_dirs = http_headers_dirs
        self.script_paths = script_paths or {}
        self.username = username
        self.password = password
        self.http_hosts = http_hosts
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
            if not super().parse_request():
                return False
            try:
                host = self.parse_request_host()
            except ValueError:
                self.close_connection = True
                self.send_error(400, "Invalid request authority")
                return False
            if not http_host_allowed(host, self.http_hosts):
                self.close_connection = True
                self.send_error(421, "HTTP hostname not served")
                return False
            ok = True
            return True
        finally:
            # the request line and headers have been read:
            if isinstance(self.rfile, RequestFile):
                self.rfile.clear_limit()
            # a POST request remains subject to the deadline until `do_POST` has read its body:
            if not ok or self.command != "POST":
                self.clear_request_deadline()

    def parse_request_host(self) -> str:
        hosts = self.headers.get_all("Host", ())
        if len(hosts) > 1:
            raise ValueError("duplicate Host header")
        hostname = ""
        if hosts:
            hostname, _port = parse_http_authority(hosts[0].strip(" \t"))
        elif self.request_version not in ("HTTP/0.9", "HTTP/1.0"):
            raise ValueError("missing Host header")
        if self.path.startswith("/") or self.path == "*":
            return hostname
        if not self.path.isprintable() or "#" in self.path:
            raise ValueError("invalid request target")
        target = urlsplit(self.path)
        if target.scheme not in ("http", "https"):
            raise ValueError("unsupported request target")
        hostname, _port = parse_http_authority(target.netloc)
        # Absolute-form requests use the authority from the target for routing and upgrades.
        del self.headers["Host"]
        self.headers["Host"] = target.netloc
        self.path = urlunsplit(("", "", "/" + target.path.lstrip("/"), target.query, ""))
        return hostname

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
            if not AUTH_BASIC:
                return auth_err("basic authentication is disabled")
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
        if algorithm.upper() not in AUTH_DIGEST_ALGORITHMS:
            return False, "unsupported digest authentication algorithm", False
        if realm != AUTH_REALM:
            return False, "invalid digest authentication realm", False
        if qop != AUTH_DIGEST_QOP:
            return False, "invalid digest authentication qop", False
        if uri != self.path:
            return False, "invalid digest authentication uri", False
        # RFC 7616: `nc-value = 8LHEX`
        if len(nc) != 8 or any(c not in "0123456789abcdefABCDEF" for c in nc) or int(nc, 16) <= 0:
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
        # only now that the request has authenticated, so unauthenticated clients cannot add entries:
        if not record_digest_nonce_count(nonce, int(nc, 16)):
            # `stale` makes clients retry with a new nonce instead of prompting for the password:
            return False, "replayed digest authentication nonce-count", True
        return True, "", False

    def handle_request(self) -> None:
        if not self.handle_authentication():
            return
        if content := self.send_head():
            try:
                self.wfile.write(content)
            except OSError as e:
                # includes BrokenPipeError, ConnectionResetError and ssl.SSLEOFError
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
            # one challenge per algorithm, in order of preference (RFC 7616 section 3.7):
            nonce = make_digest_nonce()
            for algorithm in AUTH_DIGEST_ALGORITHMS:
                self.send_header("WWW-Authenticate", make_digest_challenge(algorithm, nonce, stale))
            if AUTH_BASIC:
                self.send_header("WWW-Authenticate", f"Basic realm=\"{AUTH_REALM}\"")
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None) -> None:
        custom = os.path.join(self.web_root, f"{code}.html")
        if os.path.exists(custom) and os.path.isfile(custom):
            if body := load_binary_file(custom):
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
