# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
Workaround for https://github.com/Xpra-org/xpra/issues/5044

PyGObject versions older than 3.44.2 free callback closures using `g_callable_info_free_closure()`,
which is a no-op with GObject-Introspection 1.72 onwards (ie: Debian Bookworm).
So every call to `GLib.idle_add` leaks an executable libffi closure.

Instead, we route `GLib.idle_add` through a single persistent custom `GLib.Source`:
its `prepare` / `check` / `dispatch` methods are called from PyGObject's C code
without creating any new closures.
"""

import os
from threading import Lock
from typing import Any
from collections.abc import Callable

from xpra.util.env import envbool
from xpra.util.cfunc import makefunc

# GLib allocates source ids incrementally from 1, stay well clear of those:
FIRST_ID = 2 ** 32 - 1
LAST_ID = 2 ** 31


def get_env_value() -> bool | None:
    value = os.environ.get("XPRA_GLIB_IDLE_QUEUE", "")
    if not value:
        return None
    return envbool("XPRA_GLIB_IDLE_QUEUE")


def get_girepository_library():
    # PyGObject is already loaded, so this finds the library it is using without touching the filesystem:
    from ctypes import CDLL
    for name in ("libgirepository-1.0.so.1", "libgirepository-1.0-1.dll", "libgirepository-1.0.1.dylib"):
        try:
            return CDLL(name)
        except OSError:
            continue
    return None


def get_girepository_version() -> str:
    from ctypes import c_uint
    lib = get_girepository_library()
    if not lib:
        return "unknown"
    try:
        version = []
        for component in ("major", "minor", "micro"):
            get_version = getattr(lib, f"gi_get_{component}_version")
            makefunc(get_version, [], c_uint)
            version.append(str(get_version()))
        return ".".join(version)
    except AttributeError:
        return "unknown"


def has_create_closure() -> bool:
    # `g_callable_info_create_closure` was added in GObject-Introspection 1.72,
    # at the same time as `g_callable_info_free_closure` stopped freeing anything.
    lib = get_girepository_library()
    return bool(lib and hasattr(lib, "g_callable_info_create_closure"))


def needs_idle_queue(gi) -> bool:
    env = get_env_value()
    if env is not None:
        return env
    # PyGObject 3.44.2 switched to `g_callable_info_create_closure` / `g_callable_info_destroy_closure`:
    if tuple(gi.version_info) >= (3, 44, 2):
        return False
    return has_create_closure()


def install(GLib) -> None:
    if getattr(GLib, "_xpra_idle_queue", None):
        return
    import gi
    if not needs_idle_queue(gi):
        return

    from xpra.log import Logger
    log = Logger("util")

    glib_idle_add = GLib.idle_add
    glib_source_remove = GLib.source_remove

    class IdleQueueSource(GLib.Source):

        def __init__(self):
            super().__init__()
            self.set_priority(GLib.PRIORITY_DEFAULT_IDLE)
            # a callback may run a nested main loop (ie: the launcher running the client, or `Gtk.Dialog.run`),
            # which must still be able to dispatch the other callbacks - just like separate native idle sources:
            self.set_can_recurse(True)
            self.lock = Lock()
            self.counter = FIRST_ID
            self.pending: dict[int, tuple[Callable, tuple]] = {}
            # the callbacks currently executing, which a nested dispatch must skip:
            self.running: set[int] = set()

        def has_pending(self) -> bool:
            with self.lock:
                return bool(self.pending.keys() - self.running)

        def prepare(self):
            return self.has_pending(), -1

        def check(self):
            return self.has_pending()

        def dispatch(self, _callback, _args) -> bool:
            with self.lock:
                calls = tuple(self.pending.items())
            for sid, (fn, args) in calls:
                with self.lock:
                    if sid not in self.pending or sid in self.running:
                        # removed by one of the previous callbacks, or already running further up the stack
                        continue
                    self.running.add(sid)
                try:
                    repeat = fn(*args)
                except Exception:
                    log.error("Error calling %s%s", fn, args, exc_info=True)
                    repeat = False
                with self.lock:
                    self.running.discard(sid)
                    if not repeat:
                        self.pending.pop(sid, None)
            return GLib.SOURCE_CONTINUE

        def add(self, fn: Callable, args: tuple) -> int:
            wakeup = False
            with self.lock:
                self.counter -= 1
                if self.counter < LAST_ID:
                    self.counter = FIRST_ID
                sid = self.counter
                wakeup = not (self.pending.keys() - self.running)
                self.pending[sid] = (fn, args)
            if wakeup:
                # we may be called from a different thread:
                GLib.MainContext.default().wakeup()
            return sid

        def remove(self, sid: int) -> bool:
            with self.lock:
                return self.pending.pop(sid, None) is not None

    source = IdleQueueSource()
    source.attach(GLib.MainContext.default())

    def destroy_source() -> None:
        # same as `Source.__del__`, which would otherwise run during interpreter shutdown
        # and fail with "ImportError: sys.meta_path is None":
        source.destroy()
        source._clear_boxed()
        delattr(source, "__pygi_custom_source")

    import atexit
    atexit.register(destroy_source)

    def idle_add(function: Callable, *user_data: Any, **kwargs) -> int:
        priority = kwargs.get("priority", GLib.PRIORITY_DEFAULT_IDLE)
        if priority != GLib.PRIORITY_DEFAULT_IDLE:
            return glib_idle_add(function, *user_data, **kwargs)
        return source.add(function, user_data)

    def source_remove(sid: int) -> bool:
        if sid >= LAST_ID and source.remove(sid):
            return True
        return glib_source_remove(sid)

    GLib._xpra_idle_queue = source
    GLib.idle_add = idle_add
    GLib.source_remove = source_remove
    log.warn("Warning: PyGObject %s leaks memory with GObject-Introspection %s", gi.__version__, get_girepository_version())
    log.warn(" every GLib callback leaks an executable closure, PyGObject 3.44.2 or later fixes this")
    log.warn(" xpra will use a workaround for `GLib.idle_add`, but other callbacks still leak")
    log.warn(" see https://github.com/Xpra-org/xpra/issues/5044")
