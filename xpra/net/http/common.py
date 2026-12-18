# This file is part of Xpra.
# Copyright (C) 2023 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from urllib.parse import urlsplit
from collections.abc import Sequence
from ipaddress import IPv6Address
from threading import Lock

from xpra.log import Logger
from xpra.net.common import HttpResponse
from xpra.util.env import first_time
from xpra.util.str_fn import is_valid_hostname

log = Logger("http")

DEFAULT_HTTP_HOSTS = frozenset({"*"})
http_hosts_warning_lock = Lock()

EXTENSION_TO_MIMETYPE: dict[str, str] = {
    ".wasm": "application/wasm",
    ".js": "text/javascript",
    ".css": "text/css",
}

# values of the `http-origin` option which disable the origin check,
# or which reject every request that carries an `Origin` header:
ORIGIN_ANY: Sequence[str] = ("any", "all", "*")
ORIGIN_NONE: Sequence[str] = ("none", "no", "off", "false")
ORIGIN_AUTO = "auto"
# `strict` can be combined with any of the values above,
# it rejects the requests which don't have an `Origin` header at all:
ORIGIN_STRICT = "strict"

DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}


def format_http_host(host: str) -> str:
    if ":" in host:
        address = host.removeprefix("[").removesuffix("]").split("%", 1)[0]
        return f"[{address}]"
    return host.encode("idna").decode("ascii")


def parse_http_authority(value: str) -> tuple[str, int | None]:
    """Return the normalized hostname and optional port of an HTTP authority."""
    if not value.isascii() or not value.isprintable():
        raise ValueError("invalid HTTP authority")
    if value.startswith("["):
        address, end, suffix = value[1:].partition("]")
        if not end or "%" in address or (suffix and not suffix.startswith(":")):
            raise ValueError("invalid IPv6 authority")
        hostname = str(IPv6Address(address))
        colon, port = suffix[:1], suffix[1:]
    else:
        hostname, colon, port = value.partition(":")
        if not hostname or not is_valid_hostname(hostname):
            raise ValueError("invalid HTTP hostname")
        hostname = hostname.lower().removesuffix(".")
    if not colon:
        return hostname, None
    if not port.isdecimal() or len(port) > 5 or int(port) > 65535:
        raise ValueError("invalid HTTP port")
    return hostname, int(port)


def parse_http_hosts(value: str) -> frozenset[str]:
    hosts = set()
    for item in value.split(","):
        entry = item.strip()
        if entry == "*":
            hosts.add(entry)
            continue
        try:
            host, port = parse_http_authority(entry)
            if port is not None:
                raise ValueError("unexpected port")
        except ValueError as e:
            raise ValueError(f"invalid http-hosts entry {entry!r}, expected a hostname, IP literal or '*'") from e
        hosts.add(host)
    return frozenset(hosts)


def http_host_allowed(host: str, hosts: frozenset[str]) -> bool:
    if host in hosts:
        return True
    if "*" not in hosts:
        return False
    with http_hosts_warning_lock:
        warn = first_time("http-hosts-wildcard")
    if warn:
        log.warn("Warning: http-hosts=* accepts any HTTP hostname. Configure http-hosts to protect against DNS rebinding.")
    return True


def parse_origin(origin: str) -> tuple[str, str, int]:
    """
    Parse an origin (ie: `https://desktop.example:8443`) into a `(scheme, hostname, port)` tuple.
    The `ws` and `wss` schemes are normalized to their http equivalents,
    and the port is filled in from the scheme when it is not specified.
    Origins we cannot parse - ie: the `null` origin sent by sandboxed iframes - return empty values.
    """
    try:
        parts = urlsplit(origin.strip().lower())
        hostname = parts.hostname or ""
        port = parts.port or 0
    except ValueError:  # invalid port
        return "", "", 0
    scheme = {"ws": "http", "wss": "https"}.get(parts.scheme, parts.scheme)
    if not scheme or not hostname:
        return "", "", 0
    return scheme, hostname, port or DEFAULT_PORTS.get(scheme, 0)


def same_origin(origin: str, host: str) -> bool:
    """
    Verify that the `Origin` header matches the `Host` header of the same request.
    The scheme is not compared: the server may be behind a TLS terminating proxy,
    in which case the browser's origin is `https` even though the connection we see is not.
    The port is only compared when the `Host` header specifies one explicitly,
    which browsers always do for non-default ports - ie: `--bind-ws=localhost:14500`.
    """
    oscheme, ohost, oport = parse_origin(origin)
    if not oscheme or not ohost:
        return False
    try:
        hparts = urlsplit(f"//{host.strip().lower()}")
        hhost = hparts.hostname or ""
        hport = hparts.port or 0
    except ValueError:
        return False
    if not hhost or hhost != ohost:
        return False
    return not hport or hport == oport


def check_origin(origin: str, host: str, policy: str) -> bool:
    """
    Verify the `Origin` header of an http request against the `http-origin` policy.
    Browsers always send an `Origin` header when initiating a websocket connection,
    and scripts cannot omit or forge it,
    so requests without one are never cross-site requests from a browser:
    they are only rejected by the `strict` policy.
    (xpra clients only send an `Origin` header if they are configured to do so:
    see the `xpra.net.websockets.headers.origin` module)
    """
    tokens = [x.strip().lower() for x in (policy or ORIGIN_AUTO).split(",") if x.strip()]
    values = [x for x in tokens if x != ORIGIN_STRICT]
    strict = len(values) < len(tokens)
    if not values:
        # `strict` on its own is a shortcut for `auto,strict`:
        values = [ORIGIN_AUTO]
    if not origin:
        return not strict
    if any(v in ORIGIN_ANY for v in values):
        return True
    if any(v in ORIGIN_NONE for v in values):
        return False
    parsed = parse_origin(origin)
    if not parsed[1]:
        # unparsable, ie: `null` from a sandboxed iframe or a `file://` page
        return False
    if ORIGIN_AUTO in values and same_origin(origin, host):
        return True
    return parsed in tuple(parse_origin(v) for v in values if v != ORIGIN_AUTO)


def http_response(content, content_type: str = "text/plain") -> HttpResponse:
    if not content:
        return 404, {}, b""
    if isinstance(content, str):
        content = content.encode("latin1")
    return 200, {
        "Content-type": content_type,
        "Content-Length": len(content),
    }, content


def http_status_request(_uri: str, _post_data: bytes) -> HttpResponse:
    return http_response("ready")


def json_response(data) -> HttpResponse:
    import json  # pylint: disable=import-outside-toplevel
    return http_response(json.dumps(data), "application/json")
