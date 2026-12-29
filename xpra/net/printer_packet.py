# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
Validation of the printer definitions found in `printer-devices` packets.
The client uses it to send only what the server needs, ie: the `device-uri` stays local,
and the server uses it before running `lpadmin`, as it does not trust the client.
"""

import string
import unicodedata
from typing import Any

from xpra.util.str_fn import bytestostr, repr_ellipsized, single_line, truncate

# this is only a sanity check, the limit for cups queue names is enforced by `add_printer`:
MAX_PRINTER_NAME: int = 512
MAX_PRINTER_INFO: int = 128
MAX_PRINTER_MIMETYPES: int = 16
MAX_PRINTER_MIMETYPE: int = 127


def sanitize_name(name: str) -> str:
    name = name.replace(" ", "-")
    valid_chars = f"-_.:{string.ascii_letters}{string.digits}"
    return ''.join(c for c in name if c in valid_chars)


def check_name(name) -> None:
    if not isinstance(name, str) or not 0 < len(name) <= MAX_PRINTER_NAME:
        raise ValueError(f"invalid name {repr_ellipsized(name)}")
    # control characters, lone surrogates and line breaks,
    # the text direction marks are allowed: `sanitize_name` strips them
    if any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in name):
        raise ValueError(f"invalid characters in name {repr_ellipsized(name)}")
    if not sanitize_name(name):
        raise ValueError("the name does not contain any of the characters supported by cups")


def check_mimetype(value) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= MAX_PRINTER_MIMETYPE or single_line(value) != value:
        raise ValueError(f"invalid mimetype {repr_ellipsized(value)}")
    return value


def parse_printer(name, attributes) -> dict[str, Any]:
    """ returns only the attributes we use, raises `ValueError` if the definition is not acceptable """
    # the arguments are deliberately not annotated, as with `check_name`:
    # cython would reject invalid types before the validation below runs
    check_name(name)
    if not isinstance(attributes, dict):
        raise ValueError(f"invalid attributes: {type(attributes)}")
    props: dict[str, Any] = {}
    if info := attributes.get("printer-info"):
        # the description is visible to all the users of the server's printing system:
        props["printer-info"] = truncate(single_line(bytestostr(info)), MAX_PRINTER_INFO)
    mimetypes = attributes.get("mimetypes")
    if mimetypes is not None:
        if not isinstance(mimetypes, (tuple, list)) or not 0 < len(mimetypes) <= MAX_PRINTER_MIMETYPES:
            raise ValueError("invalid mimetypes")
        props["mimetypes"] = tuple(check_mimetype(x) for x in mimetypes)
    return props


def parse_printers(printers) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """ returns the valid printer definitions, and the reason why each of the other ones was rejected """
    if not isinstance(printers, dict):
        raise ValueError(f"invalid printers: {type(printers)}")
    valid: dict[str, dict[str, Any]] = {}
    rejected: dict[str, str] = {}
    queues: set[str] = set()
    for name, attributes in printers.items():
        try:
            props = parse_printer(name, attributes)
            # cups queue names are not case-sensitive:
            queue = sanitize_name(name).lower()
            if queue in queues:
                raise ValueError("the name conflicts with another printer")
        except ValueError as e:
            rejected[name] = str(e)
            continue
        queues.add(queue)
        valid[name] = props
    return valid, rejected
