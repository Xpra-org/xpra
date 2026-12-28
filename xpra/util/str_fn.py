# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import binascii
import re
from collections.abc import Iterable, Callable, Mapping

from xpra.util.env import envbool


def get_rand_chars(length=16, chars=b"0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ") -> bytes:
    import random
    return b"".join(chars[random.randint(0, len(chars) - 1):][:1] for _ in range(length))


def std(v, extras="-+,./: ") -> str:
    def f(c):
        return str.isalnum(c) or c in extras

    return "".join(filter(f, bytestostr(v or "")))


def alnum(v: str | bytes) -> str:
    s = bytestostr(v)
    # noinspection PyTypeChecker
    return "".join(filter(str.isalnum, s))


def nonl(x) -> str:
    if not x:
        return ""
    return str(x).replace("\n", "\\n").replace("\r", "\\r")


# control characters, except for line breaks and tabs:
TEXT_STRIP: dict[int, str | None] = dict.fromkeys(c for c in (*range(0x00, 0x20), *range(0x7f, 0xa0)) if chr(c) not in "\t\n")
# control characters, line separators and bidi controls,
# which can be used to hide or reverse the text that follows, ie: the " (via Xpra)" suffix of a notification
# or the " on @hostinfo@" suffix of a window title:
SINGLE_LINE_STRIP: dict[int, str | None] = dict.fromkeys((
    *range(0x00, 0x20), *range(0x7f, 0xa0),
    0x061c, 0x200e, 0x200f, *range(0x202a, 0x202f), *range(0x2066, 0x206a),
))
# line breaks and tabs become spaces:
SINGLE_LINE_STRIP |= dict.fromkeys(map(ord, "\t\n\v\f\r\x85\u2028\u2029"), " ")


ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def ascii_lower(text: str) -> str:
    """
    Lowercase the ASCII letters only, for case-insensitive matching of untrusted strings.
    Unlike `str.lower()` - which maps the kelvin sign `\u212a` to `k` - or `str.casefold()`
    - which also maps the long s `\u017f` to `s` -,
    a non-ASCII character can never fold into an ASCII one and pass an ASCII allowlist check.
    """
    return text.translate(ASCII_LOWER)


def valid_text(text: str) -> str:
    # lone surrogates cannot be encoded, and dbus or the toolkits would refuse the whole string:
    return text.encode("utf8", "replace").decode("utf8")


def clean_text(text: str) -> str:
    """ for untrusted text we show: remove the control characters, except for line breaks and tabs """
    return valid_text(text).translate(TEXT_STRIP)


def single_line(text: str) -> str:
    """ for untrusted text we show as a label or title """
    return valid_text(text).translate(SINGLE_LINE_STRIP)


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:max(0, limit - 1)] + "\u2026"


def obsc(v) -> str:
    if envbool("XPRA_OBSCURE_PASSWORDS", True):
        return "".join("*" for _ in (bytestostr(v) or ""))
    return v


def obsc_caps(caps: dict) -> dict:
    """
    Return a copy of the `hello` capabilities which is suitable for logging:
    with `xor`, the challenge response and the salts are enough to recover the password.
    """
    return {k: obsc(v) if bytestostr(k) == "challenge_response" else v for k, v in caps.items()}


def redact_uri(uri: str) -> str:
    """
    Return a copy of `uri` which is suitable for logging, error messages and `xpra info`:
    the password is replaced with `***` and the options (which may carry `password=`, `token=`, etc)
    are replaced with `..`, ie: `tcp://bob:***@host/10?..`, `tcp://host/10,..` or `tcp://host/..`
    The URI may not be valid, so this errs on the side of hiding too much.
    """
    if not uri:
        return uri
    scheme = re.match(r"([a-zA-Z][\w+.-]*://)?", uri).group()
    address = uri[len(scheme):]
    netloc = re.split("[/?#]", address, maxsplit=1)[0]
    if scheme == "socket://" and ":" in netloc and "@" not in address:
        # there is no host, so this must be: "socket://username:password/path"
        address = netloc + "@" + address[len(netloc):]
        netloc += "@"
    end = netloc.rfind("@")
    last = address.rfind("@")
    if last > end and ":" in address[:last]:
        # this could be a password containing an unescaped "/", "?" or "#",
        # or just an option, ie: "tcp://host:10000/?password=p@ssword"
        if "=" not in address[len(netloc):last]:
            end = last
        elif not re.fullmatch(r"([^:@]*@)?(\[[^]]*]|[^:@]*)(:\d+)?", netloc):
            # not just "username@host:port", so we can't tell where the password ends:
            return scheme + address.partition(":")[0] + ":***@.."
    userinfo, address = address[:end + 1], address[end + 1:]
    if ":" in userinfo:
        userinfo = userinfo.partition(":")[0] + ":***@"
    # options can also be found in the path, see `add_path`:
    return scheme + userinfo + re.sub(r"(?s)(?:([?#,;])|[^/?#,;]*=).+", r"\1..", address)


def convert(text: str) -> float | str:
    # `isdigit()` also accepts characters that `float` cannot parse, ie: superscripts
    return float(text) if text.isdecimal() else text


def alphanum(key: str) -> list:
    return [convert(c) for c in re.split(r"(\d+)", key)]


def sort_human(lst: list[str]) -> list:
    lst.sort(key=alphanum)
    return lst


def sorted_nicely(items: Iterable) -> Iterable[str]:
    """ Sort the given iterable in the way that humans expect."""

    def alphanum_key(key) -> list:
        return [convert(c) for c in re.split(r"(\d+)", bytestostr(key))]

    return sorted(items, key=alphanum_key)


def csv(v: Iterable) -> str:
    try:
        return ", ".join(str(x) for x in v)
    except TypeError:
        return str(v)


def is_valid_hostname(hostname: str) -> bool:
    if not hostname or len(hostname) > 255:
        return False
    if hostname[-1] == ".":
        hostname = hostname[:-1]  # strip exactly one dot from the right, if present
    allowed = re.compile(r"(?!-)[A-Z\d-]{1,63}(?<!-)$", re.IGNORECASE)
    return all(allowed.match(x) for x in hostname.split("."))


class Ellipsizer:
    __slots__ = ("obj", "limit")

    def __init__(self, obj, limit=100):
        self.obj = obj
        self.limit = limit

    def __str__(self):
        return self.__repr__()

    def __repr__(self):
        if self.obj is None:
            return "None"
        return repr_ellipsized(self.obj, self.limit)


def repr_ellipsized(obj, limit=100) -> str:
    if isinstance(obj, memoryview):
        obj = obj.tobytes()
    if isinstance(obj, bytes):
        try:
            s = repr(obj)
        except TypeError:
            s = binascii.hexlify(obj).decode()
        return ellipsize(s, limit)
    return ellipsize(repr(obj), limit)


def ellipsize(astr, limit=100) -> str:
    if len(astr) > limit > 6:
        return astr[:limit // 2 - 2] + " .. " + astr[2 - limit // 2:]
    return astr


def print_nested_dict(d: Mapping, prefix: str = "", lchar: str = "*", pad: int = 32,
                      vformat=None, print_fn: Callable[[str], None] = print,
                      version_keys=("version", "revision"), hex_keys=("data",)) -> None:
    # "smart" value formatting function:
    sprint = print_fn

    def vf(k, v) -> str:
        if vformat:
            fmt = vformat
            if isinstance(vformat, dict):
                fmt = vformat.get(k)
            if callable(fmt):
                # noinspection calling-non-callable
                return nonl(fmt(v))
        if isinstance(k, str):
            try:
                if any(k.find(x) >= 0 for x in version_keys):
                    return nonl(pver(v)).lstrip("v")
                if any(k.find(x) >= 0 for x in hex_keys):
                    return binascii.hexlify(v).decode("latin1")
            except TypeError:
                pass
        if isinstance(v, (bytes, bytearray)):
            v = repr(v)
        return nonl(pver(v, ", ", ", "))

    indent = pad - len(prefix) - len(lchar)
    for k in sorted_nicely(d.keys()):
        v = d[k]
        if isinstance(v, dict):
            nokey = v.get("", (v.get(None)))
            if nokey is not None:
                sprint("%s%s %s : %s" % (prefix, lchar, bytestostr(k).ljust(indent), vf(k, nokey)))
                v = {key: value for key, value in v.items() if key not in ("", None)}
            else:
                sprint("%s%s %s" % (prefix, lchar, bytestostr(k)))
            print_nested_dict(v, prefix + "  ", "-", pad=pad, vformat=vformat, print_fn=print_fn,
                              version_keys=version_keys, hex_keys=hex_keys)
        else:
            sprint("%s%s %s : %s" % (prefix, lchar, bytestostr(k).ljust(indent), vf(k, v)))


def strtobytes(x) -> bytes:
    if isinstance(x, bytes):
        return x
    try:
        return str(x).encode("latin1")
    except UnicodeEncodeError:
        return str(x).encode("utf8")


def bytestostr(x) -> str:
    if isinstance(x, (bytes, bytearray)):
        return x.decode("latin1")
    return str(x)


def hexstr(v) -> str:
    return bytestostr(binascii.hexlify(memoryview_to_bytes(v)))


def decode_str(x, try_encoding="utf8") -> str:
    """
    When we want to decode something (usually a byte string) no matter what.
    Try with utf8 first then fallback to just bytestostr().
    """
    try:
        return x.decode(try_encoding)
    except (AttributeError, UnicodeDecodeError):
        return bytestostr(x)


def pver(v, numsep: str = ".", strsep: str = ", ") -> str:
    # print for lists with version numbers, or CSV strings
    if isinstance(v, (list, tuple)):
        types = list(set(type(x) for x in v))
        if len(types) == 1:
            if types[0] is int:
                return numsep.join(str(x) for x in v)
            if types[0] is str:
                return strsep.join(str(x) for x in v)
            if types[0] is bytes:
                def s(x) -> str:
                    try:
                        return x.decode("utf8")
                    except UnicodeDecodeError:
                        return bytestostr(x)

                return strsep.join(s(x) for x in v)
        return numsep.join(bytestostr(x) for x in v)
    return bytestostr(v)


def memoryview_to_bytes(v) -> bytes:
    if isinstance(v, bytes):
        return v
    if isinstance(v, memoryview):
        return v.tobytes()
    if isinstance(v, bytearray):
        return bytes(v)
    try:
        # other buffers, ie: ctypes arrays, which `strtobytes` would turn into their repr
        return memoryview(v).tobytes()
    except TypeError:
        return strtobytes(v)


def split_arguments(s: str) -> list[str]:
    """
    Split on the commas that are not within brackets or quotes,
    ie: "size=(3, 3), p=1" -> ["size=(3, 3)", " p=1"]
    """
    parts = []
    start = depth = 0
    quote = ""
    for i, c in enumerate(s):
        if quote:
            if c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(s[start:i])
            start = i + 1
    parts.append(s[start:])
    return parts


def parse_function_call(s: str) -> tuple[str, dict]:
    """
    Parse a function call string into function name and arguments dictionary.

    Args:
        s: String like "RandomInvert(p=0.5, q=2)"

    Returns:
        tuple: (function_name, args_dict)
        e.g., ("RandomInvert", {'p': 0.5, 'q': 2})
    """
    import ast
    # Extract function name (everything before first '(')
    try:
        open_paren = s.index('(')
    except ValueError:
        return s, {}
    func_name = s[:open_paren].strip()

    # Extract arguments string (between '(' and last ')')
    args_str = s[open_paren + 1:s.rindex(')')].strip()

    # Parse arguments into dictionary
    args_dict = {}
    if args_str:
        # Split by comma and parse each key=value pair
        for part in split_arguments(args_str):
            part = part.strip()
            if '=' in part:
                key, value = part.split('=', 1)
                key = key.strip()
                value = value.strip()

                # Use ast.literal_eval to safely convert string to Python type
                try:
                    args_dict[key] = ast.literal_eval(value)
                except (ValueError, SyntaxError):
                    # If parsing fails, keep as string
                    args_dict[key] = value

    return func_name, args_dict
