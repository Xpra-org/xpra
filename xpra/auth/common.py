#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2013 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
from functools import cache
from typing import TypeAlias

from xpra.util.env import get_saved_env
from xpra.auth.sys_auth_base import log, DEFAULT_UID, DEFAULT_GID
from xpra.os_util import POSIX
from xpra.util.parsing import parse_str_dict
from xpra.util.str_fn import obsc

SessionData: TypeAlias = tuple[int, int, list[str], dict[str, str], dict[str, str]]
AuthLine: TypeAlias = tuple[str, str, int, int, list[str], dict[str, str], dict[str, str]]


def parse_uid(v) -> int:
    if v:
        try:
            return int(v)
        except (TypeError, ValueError):
            log(f"uid {v!r} is not an integer")
    if POSIX:
        try:
            import pwd  # pylint: disable=import-outside-toplevel
            return pwd.getpwnam(v or DEFAULT_UID).pw_uid
        except Exception as e:
            log(f"parse_uid({v})", exc_info=True)
            log.error(f"Error: cannot find uid of {v!r}: {e}")
        return os.getuid()
    return -1


def parse_gid(v) -> int:
    if v:
        try:
            return int(v)
        except (TypeError, ValueError):
            log(f"gid {v!r} is not an integer")
    if POSIX:
        try:
            import grp  # pylint: disable=import-outside-toplevel
            return grp.getgrnam(v or DEFAULT_GID).gr_gid
        except Exception as e:
            log(f"parse_gid({v})", exc_info=True)
            log.error(f"Error: cannot find gid of {v!r}: {e}")
        return os.getgid()
    return -1


@cache
def load_krb5():
    # only once: `find_library` may run `ldconfig`
    # pylint: disable=import-outside-toplevel
    from ctypes import CDLL, POINTER, c_char_p, c_int32, c_size_t, c_void_p
    from ctypes.util import find_library
    libname = find_library("krb5")
    try:
        if not libname:
            raise OSError("library not found")
        lib = CDLL(libname)
    except OSError as e:
        log("load_krb5()", exc_info=True)
        log.warn("Warning: cannot map kerberos principals to local users")
        log.warn(" no krb5 library: %s", e)
        return None
    lib.krb5_init_context.argtypes = (POINTER(c_void_p), )
    lib.krb5_init_context.restype = c_int32
    lib.krb5_free_context.argtypes = (c_void_p, )
    lib.krb5_free_context.restype = None
    lib.krb5_parse_name.argtypes = (c_void_p, c_char_p, POINTER(c_void_p))
    lib.krb5_parse_name.restype = c_int32
    lib.krb5_free_principal.argtypes = (c_void_p, c_void_p)
    lib.krb5_free_principal.restype = None
    # MIT declares the size as an `int`, Heimdal as a `size_t`: `size_t` is safe for both
    lib.krb5_aname_to_localname.argtypes = (c_void_p, c_void_p, c_size_t, c_char_p)
    lib.krb5_aname_to_localname.restype = c_int32
    return lib


def kerberos_localname(principal: str) -> str:
    """
    The local username that the Kerberos library maps this principal to,
    using the `auth_to_local` rules of the default realm (`krb5_aname_to_localname`),
    or an empty string if it does not map to any.
    Without any rules, only `user@DEFAULT.REALM` maps to `user`.
    """
    if not POSIX or not principal or "\0" in principal:
        return ""
    lib = load_krb5()
    if not lib:
        return ""
    # pylint: disable=import-outside-toplevel
    from ctypes import byref, c_void_p, create_string_buffer
    context = c_void_p()
    if r := lib.krb5_init_context(byref(context)):
        log("krb5_init_context()=%i", r)
        return ""
    try:
        aname = c_void_p()
        if r := lib.krb5_parse_name(context, principal.encode("utf8"), byref(aname)):
            log("krb5_parse_name(%r)=%i", principal, r)
            return ""
        try:
            localname = create_string_buffer(256)
            if r := lib.krb5_aname_to_localname(context, aname, len(localname), localname):
                log("krb5_aname_to_localname(%r)=%i", principal, r)
                return ""
            return localname.value.decode("utf8")
        finally:
            lib.krb5_free_principal(context, aname)
    finally:
        lib.krb5_free_context(context)


def check_kerberos_principal(principal: str, username: str) -> bool:
    """
    Whether this authenticated Kerberos principal can log in as this local user:
    the Kerberos library must map it to exactly this username, see `kerberos_localname`.
    """
    localname = kerberos_localname(principal)
    log("kerberos principal %r maps to local user %r", principal, localname)
    if not localname or localname != username:
        log.warn("Warning: kerberos principal %r cannot log in as %r", principal, username)
        return False
    return True


def get_auth_exec_env(display="auto") -> dict[str, str]:
    env = os.environ.copy()
    # remove usless vars:
    for k in ("LS_COLORS", ""):
        env.pop(k, "")
    if display == "auto":
        # if the server was started from an existing display,
        # show the OTP there
        saved_env = get_saved_env()
        for key in ("DISPLAY", "WAYLAND_DISPLAY"):
            if key in saved_env:
                env[key] = saved_env[key]
    elif display:
        env["DISPLAY"] = display
    return env


def parse_auth_line(line: str) -> AuthLine:
    fields = line.split("|")
    if len(fields) < 2:
        raise ValueError(f"not enough fields: {len(fields)}, minimum is 2")
    log(f"found {len(fields)} fields")
    username = fields[0]
    password = fields[1]
    if len(fields) >= 5:
        uid = parse_uid(fields[2])
        gid = parse_gid(fields[3])
        displays = fields[4].split(",")
    else:
        uid = parse_uid(None)
        gid = parse_gid(None)
        displays = []
    env_options: dict[str, str] = {}
    session_options: dict[str, str] = {}
    if len(fields) >= 6:
        env_options = parse_str_dict(fields[5], ";")
    if len(fields) >= 7:
        session_options = parse_str_dict(fields[6], ";")
    return username, password, uid, gid, displays, env_options, session_options


def parse_filedata(data: str, password_filename: str = "", allow_plain: bool = False,
                   reject_duplicates: bool = False) -> str | dict[str, AuthLine]:
    if not data.strip():
        return "" if allow_plain else {}
    # keep the line numbers of the file, for the error messages:
    lines = {i: x.strip() for i, x in enumerate(data.splitlines(), start=1) if x.strip() and not x.strip().startswith("#")}
    if allow_plain and not any("|" in x for x in lines.values()):
        return "\n".join(lines.values())
    auth_data: dict[str, AuthLine] = {}
    for i, line in lines.items():
        log(f"line {i}: {obsc(line)!r}")
        try:
            entry = parse_auth_line(line)
        except Exception as e:
            log("parsing error", exc_info=True)
            log.error(f"Error parsing password file {password_filename!r} at line {i}:")
            log.error(f" {obsc(line)!r}")
            log.estr(e)
            continue
        username = entry[0]
        if reject_duplicates and username in auth_data:
            log.error(f"Error: duplicate entry for username {username!r} in {password_filename!r}")
            continue
        auth_data[username] = entry
    log(f"parsed auth data from file {password_filename!r}: {len(auth_data)} entries")
    return auth_data
