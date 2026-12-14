# This file is part of Xpra.
# Copyright (C) 2017 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
from threading import RLock
from collections.abc import Iterator
from typing import Any
from contextlib import contextmanager, nullcontext, AbstractContextManager

from xpra.os_util import POSIX
from xpra.platform.dotxpra import norm_makefilename
from xpra.config import InitException
from xpra.util.env import shellsub
from xpra.util.io import get_util_logger


# Redirects stdin from /dev/null, and stdout and stderr to the file with the
# given file descriptor. Returns file objects pointing to the old stdout and
# stderr, which can be used to write a message about the redirection.

def open_log_file(logpath: str):
    """ renames the existing log file if it exists,
        then opens it for writing.
    """
    if os.path.exists(logpath):
        try:
            os.rename(logpath, logpath + ".old")
        except OSError:
            pass
    try:
        return os.open(logpath, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    except OSError as e:
        raise InitException(f"cannot open log file {logpath!r}: {e}") from None


def select_log_file(log_dir: str, log_file: str, display_name: str) -> str:
    """ returns the log file path we should be using given the parameters,
        this may return a temporary logpath if display_name is not available.
    """
    if log_file:
        if os.path.isabs(log_file):
            logpath = log_file
        else:
            logpath = os.path.join(log_dir, log_file)
        v = shellsub(logpath, {"DISPLAY": display_name})
        if display_name or v == logpath:
            # we have 'display_name', or we just don't need it:
            return v
    if display_name:
        session_dir = os.environ.get("XPRA_SESSION_DIR", "")
        if log_dir == session_dir:
            logpath = os.path.join(log_dir, "server.log")
        else:
            logpath = os.path.join(log_dir, norm_makefilename(f"{display_name}.log"))
    else:
        logpath = os.path.join(log_dir, f"tmp_{os.getpid()}.log")
    return logpath


def redirect_std_to_log(logfd: int) -> tuple:
    # preserve old stdio in new filehandles for use (and subsequent closing)
    # by the caller
    old_fd_stdout = os.dup(1)
    old_fd_stderr = os.dup(2)
    stdout = os.fdopen(old_fd_stdout, "w", 1)
    stderr = os.fdopen(old_fd_stderr, "w", 1)

    # close the old stdio file handles
    os.close(0)
    os.close(1)
    os.close(2)

    # replace stdin with /dev/null
    fd0 = os.open("/dev/null", os.O_RDONLY)
    if fd0 != 0:
        os.dup2(fd0, 0)
        os.close(fd0)

    # replace standard stdout/stderr by the log file
    os.dup2(logfd, 1)
    os.dup2(logfd, 2)
    os.close(logfd)

    # Make these line-buffered:
    sys.stdout = os.fdopen(1, "w", 1)
    sys.stderr = os.fdopen(2, "w", 1)
    return stdout, stderr


def daemonize() -> None:
    if os.fork():
        os._exit(0)  # pylint: disable=protected-access
    os.setsid()
    if os.fork():
        os._exit(0)  # pylint: disable=protected-access


def setuidgid(uid: int, gid: int) -> None:
    if not POSIX:
        return
    log = get_util_logger()
    if os.getuid() != uid or os.getgid() != gid:
        # find the username for the given uid:
        from pwd import getpwuid
        try:
            username = getpwuid(uid).pw_name
        except KeyError:
            raise ValueError(f"uid {uid} not found") from None
        # set the groups:
        os.initgroups(username, gid)
    # change uid and gid:
    try:
        if os.getgid() != gid:
            os.setgid(gid)
    except OSError as e:
        log.error(f"Error: cannot change gid to {gid}")
        if os.getgid() == 0:
            # don't run as root!
            raise
        log.estr(e)
        log.error(f" continuing with gid={os.getgid()}")
    try:
        if os.getuid() != uid:
            os.setuid(uid)
    except OSError as e:
        log.error(f"Error: cannot change uid to {uid}")
        if os.getuid() == 0:
            # don't run as root!
            raise
        log.estr(e)
        log.error(f" continuing with uid={os.getuid()}")
    log(f"new uid={os.getuid()}, gid={os.getgid()}")


# the effective uid, gid and groups are shared by all the threads of the process,
# so `user_context()` must not be used by more than one thread at a time:
user_context_lock = RLock()

# threads which can safely run with the user's credentials while `user_context()` is active:
# the splash keepalive thread only writes to a pipe it already holds
USER_CONTEXT_SAFE_THREADS = ("splash-keepalive", )


def warn_other_threads() -> None:
    """
    Any other thread would also run with the user's permissions while `user_context()` is active.
    Only threads created by Python are visible here, not those started by native libraries.
    """
    from threading import enumerate as enumerate_threads, current_thread
    current = current_thread()
    others = [t.name for t in enumerate_threads() if t is not current and t.name not in USER_CONTEXT_SAFE_THREADS]
    if others:
        log = get_util_logger()
        log.warn("Warning: changing the effective uid and gid with other threads running:")
        log.warn(" %s", ", ".join(others))


@contextmanager
def user_context(uid: int, gid: int) -> Iterator[None]:
    """
    Temporarily switch the effective uid, gid and supplementary groups to the user's.

    A server started as root with `--uid` and `--gid` only calls `setuidgid()` once the parts of its setup
    which need root privileges are done, but some of the files it creates before that are located
    in directories which the user controls, ie: the session directory in `$XDG_RUNTIME_DIR`.
    Running as root, any symlink or hardlink planted there by the user would be followed,
    and the files we create are then handed over to the user with `fchown`.
    Within this context, the kernel checks every filesystem access against the user's permissions instead,
    so these files can only ever be ones which the user could have created or read themselves.

    The real and saved uid remain 0, so the user cannot signal or trace the process meanwhile,
    and code which checks `os.getuid()` still sees root - but without its capabilities:
    nothing which actually requires root privileges can be done within this context.
    This does nothing when we're not running as root or when the target user is root.

    The credentials are changed for every thread of the process, not just the calling one:
    any other thread also runs with the user's permissions until we exit this context.
    And so, two threads must not use this context at the same time:
    the second one would find that we are no longer root and do nothing, then the first one would
    switch back to root while the second one still relies on the user's permissions.
    `user_context_lock` prevents that: the other threads wait until we exit this context.
    (nested calls from the same thread are allowed, and do nothing)
    """
    with user_context_lock:
        if not POSIX or os.geteuid() != 0 or (uid == 0 and gid == 0):
            yield
            return
        from pwd import getpwuid
        try:
            username = getpwuid(uid).pw_name
        except KeyError:
            raise ValueError(f"uid {uid} not found") from None
        warn_other_threads()
        groups = os.getgroups()
        egid = os.getegid()
        log = get_util_logger()
        log("user_context(%i, %i) for %r", uid, gid, username)
        os.setgroups(os.getgrouplist(username, gid))
        try:
            os.setegid(gid)
            try:
                # this must be done last, as changing the groups requires root:
                os.seteuid(uid)
                try:
                    yield
                finally:
                    # and this must be done first, for the same reason:
                    os.seteuid(0)
            finally:
                os.setegid(egid)
        finally:
            os.setgroups(groups)


def is_user_location(path: str, uid: int) -> bool:
    """
    Whether the path is in one of the locations which the user controls:
    the session directory, the runtime directory or their home directory.
    (`$XPRA_SESSION_DIR` and `$XDG_RUNTIME_DIR` are the user's by the time we create any files)
    """
    path = os.path.normpath(os.path.abspath(path))
    from pwd import getpwuid
    try:
        home = getpwuid(uid).pw_dir
    except KeyError:
        home = ""
    for location in (os.environ.get("XPRA_SESSION_DIR", ""), os.environ.get("XDG_RUNTIME_DIR", ""), home):
        if location and location != "/":
            location = os.path.normpath(os.path.abspath(location))
            if path == location or path.startswith(location + os.path.sep):
                return True
    return False


def user_file_context(path: str, uid: int, gid: int) -> AbstractContextManager:
    """
    The context in which a server started as root with `--uid` should create the file at `path`,
    before it switches uid: `user_context()` for the locations which the user controls,
    since any symlink they planted there would otherwise be followed with root privileges -
    but not for other locations, like a `--log-dir=/var/log/xpra` chosen by the administrator,
    which the user may not have permission to write to.
    (these paths cannot be chosen by the clients of the system proxy server)
    """
    if POSIX and os.geteuid() == 0 and (uid != 0 or gid != 0) and is_user_location(path, uid):
        return user_context(uid, gid)
    return nullcontext()


def get_user_popen_args(uid: int, gid: int) -> dict[str, Any]:
    """
    The `Popen` arguments for running a command as the user `uid` and `gid` when we're running as root.
    `Popen` switches uid, gid and groups after forking, in C, which is safe even when we have other threads,
    unlike calling `setuidgid()` from a `preexec_fn`: running python code in the child of a multithreaded
    process can deadlock, ie: if another thread was holding a lock used by `os.initgroups()`.
    The groups are looked up here, in the parent process.
    A negative `uid` or `gid` means that there is no user to switch to.
    """
    if not POSIX or os.getuid() != 0 or uid < 0 or gid < 0 or (uid == 0 and gid == 0):
        return {}
    from pwd import getpwuid
    try:
        username = getpwuid(uid).pw_name
    except KeyError:
        raise ValueError(f"uid {uid} not found") from None
    return {
        "user": uid,
        "group": gid,
        "extra_groups": os.getgrouplist(username, gid),
    }
