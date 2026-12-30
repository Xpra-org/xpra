#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2013 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import struct
from types import ModuleType
from typing import NoReturn

# only minimal imports go at the top
# so that this file can be included everywhere
# without too many side effects
# pylint: disable=import-outside-toplevel

WIN32: bool = sys.platform.startswith("win")
OSX: bool = sys.platform.startswith("darwin")
LINUX: bool = sys.platform.startswith("linux")
NETBSD: bool = sys.platform.startswith("netbsd")
OPENBSD: bool = sys.platform.startswith("openbsd")
FREEBSD: bool = sys.platform.startswith("freebsd")
POSIX: bool = os.name == "posix"
BITS: int = struct.calcsize(b"P")*8

GI_BLOCK = tuple(x for x in os.environ.get("XPRA_GI_BLOCK", "").split(",") if x)

GIR_VERSIONS: dict[str, str] = {
    "Gtk": "3.0",
    "Gdk": "3.0",
    "GdkX11": "3.0",
    "Pango": "1.0",
    "PangoCairo": "1.0",
    "GLib": "2.0",
    "GLibUnix": "2.0",
    "GObject": "2.0",
    "GdkPixbuf": "2.0",
    "IBus": "1.0",
    "Gio": "2.0",
    "Rsvg": "2.0",
    "Gst": "1.0",
    "NM": "1.0",
    "GtkosxApplication": "1.0",
    "Notify": "0.7",
}


def gi_import(mod="Gtk", version="") -> ModuleType:
    if mod in GI_BLOCK or "*" in GI_BLOCK:
        raise ImportError(f"import of {mod!r} is blocked")
    version = version or GIR_VERSIONS.get(mod, "")
    from xpra.util.env import SilenceWarningsContext
    with SilenceWarningsContext(DeprecationWarning, ImportWarning):
        if OSX:
            # on macos, we must ensure the environment has been setup correctly
            # before we can load any gi bindings,
            # this is done as a side-effect of loading the darwin module:
            import xpra.platform.darwin
            if not xpra.platform.darwin:
                # cythonized code can bind None for missing imports
                raise ImportError("xpra.platform.darwin")
        import gi
        # `require_version` always enumerates the typelib directories on disk,
        # even for namespaces that are already loaded - which the seccomp filters
        # forbid (see `docs/Usage/Seccomp.md`).
        # Skip it if this exact version has already been required,
        # `import_module` will then just return the module from the import cache:
        if gi.get_required_version(mod) != version:
            try:
                gi.require_version(mod, version)
            except (ValueError, AssertionError) as e:
                raise ImportError(f"unable to import {mod!r} {version=!r}: {e}") from None
        import importlib
        module = importlib.import_module(f"gi.repository.{mod}")
        if mod == "GLib":
            from xpra.util.glib_idle import install
            install(module)
        return module


def get_gio() -> ModuleType | None:
    """ `Gio` or None if it cannot be imported """
    try:
        return gi_import("Gio")
    except (ImportError, ValueError) as e:
        from xpra.log import Logger
        Logger("util").debug("no Gio: %s", e)
        return None


def is_container() -> bool:
    if os.getpid() == 1:
        return True
    from xpra.util.io import load_binary_file
    cg = load_binary_file("/proc/1/cgroup")
    if any(cg.find(pattern) >= 0 for pattern in (b"docker", b"container", )):
        return True
    from xpra.util.env import get_saved_env
    return bool(get_saved_env().get("container"))


def is_admin() -> bool:
    if WIN32:
        from ctypes import windll, c_int
        from xpra.util.cfunc import makefunc
        is_user_an_admin = makefunc(windll.shell32.IsUserAnAdmin, [], c_int)
        return is_user_an_admin() != 0
    return os.geteuid() == 0


def getuid() -> int:
    if POSIX:
        return os.getuid()
    return 0


def getgid() -> int:
    if POSIX:
        return os.getgid()
    return 0


def get_shell_for_uid(uid: int) -> str:
    if POSIX:
        from pwd import getpwuid
        try:
            return getpwuid(uid).pw_shell
        except KeyError:
            pass
    return ""


def get_username_for_uid(uid: int) -> str:
    if POSIX:
        from pwd import getpwuid
        try:
            return getpwuid(uid).pw_name
        except KeyError:
            pass
    return ""


def get_home_for_uid(uid: int) -> str:
    if POSIX:
        from pwd import getpwuid
        try:
            return getpwuid(uid).pw_dir
        except KeyError:
            pass
    return ""


def get_groups(username: str) -> list[str]:
    if POSIX:
        import grp
        return [gr.gr_name for gr in grp.getgrall() if username in gr.gr_mem]
    return []


def get_group_id(group: str) -> int:
    try:
        import grp
        gr = grp.getgrnam(group)
        return gr.gr_gid
    except (ImportError, KeyError):
        return -1


def get_xpra_group() -> str:
    return os.environ.get("XPRA_GROUP", "xpra")


def find_group(uid: int) -> int:
    # try harder to use a valid group,
    # since we're going to chown files:
    username = get_username_for_uid(uid)
    groups = get_groups(username)
    xpra_group = get_xpra_group()
    if xpra_group in groups:
        return get_group_id(xpra_group)
    try:
        import pwd
        pw = pwd.getpwuid(uid)
        return pw.pw_gid
    except KeyError:
        if groups:
            return get_group_id(groups[0])
        return os.getgid()


def get_hex_uuid() -> str:
    import uuid
    return uuid.uuid4().hex


def get_int_uuid() -> int:
    import uuid
    return uuid.uuid4().int


# the html5 client's uuids can be longer than 128 characters,
# but they must still fit in a filename (`NAME_MAX`):
MAX_UUID_LENGTH = 255
UUID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.")
# names reserved for the ssh agent control symlinks (`ssh/agent` and `ssh/agent.default`):
# a client-supplied uuid must never collide with these, or it could clobber them,
# see `get_ssh_agent_path` and `clean_agent_socket`
RESERVED_UUIDS = frozenset(("agent", "agent.default"))


def valid_uuid(uuid: str) -> bool:
    """
        Our own clients use a hex digest, but the uuid can also be chosen
        by the user (`XPRA_USER_UUID`) or by other client implementations,
        so just rule out the characters that would be problematic
        when the uuid ends up in a filename: ie the `ssh/$UUID` agent symlinks
    """
    if not uuid or len(uuid) > MAX_UUID_LENGTH:
        return False
    if uuid in RESERVED_UUIDS:
        # would collide with the ssh agent control symlinks
        return False
    if uuid.startswith(".") or ".." in uuid:
        # no dotfiles, no path traversal - matches `get_ssh_agent_path`
        return False
    return all(c in UUID_CHARS for c in uuid)


# the application id used for deriving `get_machine_id()`, never change it:
MACHINE_APP_ID = bytes.fromhex("4f639b2d39e4474ca0439c8176e8f0f0")


def get_machine_id() -> str:
    """
        An id which uniquely identifies this machine and which can be sent to peers.
        systemd documents the machine-id as confidential, so this derives an application specific id from it,
        the same way as `sd_id128_get_machine_app_specific()`:
        `systemd-id128 machine-id --app-specific=4f639b2d39e4474ca0439c8176e8f0f0`
    """
    import hmac
    import uuid
    if not (mid := load_machine_id()):
        return ""
    try:
        key = bytes.fromhex(mid)
    except ValueError:
        key = mid.encode("latin1")
    return uuid.UUID(bytes=hmac.digest(key, MACHINE_APP_ID, "sha256")[:16], version=4).hex


def load_machine_id() -> str:
    """
        Try to get uuid string which uniquely identifies this machine.
        This value must not be sent to peers, use `get_machine_id()` instead.
        Warning: only works on posix!
        (which is ok since we only used it on posix at present)
    """
    v = ""
    if POSIX:
        from xpra.util.io import load_binary_file
        MACHINE_ID_FILES = ("/etc/machine-id", "/var/lib/dbus/machine-id")
        for filename in MACHINE_ID_FILES:
            if not os.path.exists(filename):
                continue
            if b := load_binary_file(filename):
                v = b.decode("latin1").strip("\n\r")
                if v:
                    break
        if not v and not OSX:
            from xpra.util.env import first_time
            if first_time("machine-id"):
                from xpra.util.str_fn import csv
                from xpra.util.io import get_util_logger
                log = get_util_logger()
                log.warn("Warning: no machine-id data found")
                log.warn(" tried: %s", csv(MACHINE_ID_FILES))
    elif WIN32:
        import uuid
        v = str(uuid.getnode())
    return v


def get_user_uuid() -> str:
    """
        Try to generate an uuid string which is unique to this user.
        (relies on load_machine_id to uniquely identify a machine)
    """
    if user_uuid := os.environ.get("XPRA_USER_UUID", ""):
        return user_uuid
    import hashlib
    u = hashlib.sha256()

    def uupdate(val: int | str) -> None:
        u.update(str(val).encode("utf-8"))
    uupdate(load_machine_id())
    if POSIX:
        uupdate("/")
        uupdate(os.getuid())
        uupdate("/")
        uupdate(os.getgid())
        uupdate("/")
        uupdate(os.environ.get("DISPLAY", "") or os.environ.get("WAYLAND_DISPLAY", ""))
    uupdate(os.path.expanduser("~/"))
    return u.hexdigest()


# here so we can override it when needed
def force_quit(status=1) -> NoReturn:
    # noinspection PyProtectedMember
    os._exit(int(status))  # pylint: disable=protected-access


def crash() -> NoReturn:
    import ctypes  # pylint: disable=import-outside-toplevel
    ctypes.string_at(0)
