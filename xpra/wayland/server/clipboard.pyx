#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# cython: language_level=3


import os
from collections import defaultdict

from libc.stdint cimport uintptr_t, uint32_t
from libc.stdlib cimport calloc, free, malloc
from libc.string cimport memcpy
from cpython.ref cimport Py_INCREF, Py_DECREF

from xpra.clipboard.common import ClipboardCallback, env_timeout
from xpra.clipboard.core import MAX_CLIPBOARD_PACKET_SIZE
from xpra.clipboard.proxy import ClipboardProxyCore
from xpra.clipboard.timeout import ClipboardTimeoutHelper
from xpra.os_util import gi_import
from xpra.util.gobject import n_arg_signal, one_arg_signal
from xpra.util.str_fn import Ellipsizer, bytestostr
from xpra.log import Logger

from xpra.wayland.server.display cimport Display
from xpra.wayland.server.wlroots cimport (
    wl_array_add,
    wl_display_next_serial,
    wl_array,
    wlr_data_source, wlr_data_source_impl,
    wlr_data_source_init, wlr_data_source_destroy, wlr_data_source_send,
    wlr_seat_set_selection,
    wlr_seat, wlr_seat_set_primary_selection,
    wlr_primary_selection_source, wlr_primary_selection_source_impl,
    wlr_primary_selection_source_init, wlr_primary_selection_source_destroy,
    wlr_primary_selection_source_send,
)


GLib = gi_import("GLib")
GObject = gi_import("GObject")

log = Logger("wayland", "clipboard")

WAYLAND_CLIPBOARDS = ("CLIPBOARD", "PRIMARY")
ORIGIN_MIME_TYPE = "application/x-xpra-clipboard-origin"
MAX_ORIGIN_SIZE = 64
# how long to wait for the application to send us more data:
READ_TIMEOUT = env_timeout("READ", 1000)


cdef wlr_data_source_impl DATA_SOURCE_IMPL
cdef wlr_primary_selection_source_impl PRIMARY_SOURCE_IMPL
DATA_SOURCE_OWNERS = {}


cdef bytes bstr(value):
    if value is None:
        return b""
    if isinstance(value, bytes):
        return value
    return str(value).encode("utf8")


cdef void add_mime_type(wl_array *mime_types, bytes mime):
    cdef char **slot
    cdef char *value
    cdef size_t size
    if mime_types == NULL or not mime:
        return
    size = len(mime) + 1
    value = <char*> malloc(size)
    if value == NULL:
        raise MemoryError("failed to allocate selection mime type")
    memcpy(value, <const char*> mime, size - 1)
    value[size - 1] = 0
    slot = <char**> wl_array_add(mime_types, sizeof(char*))
    if slot == NULL:
        free(value)
        raise MemoryError("failed to append selection mime type")
    slot[0] = value


cdef tuple source_mime_types(wl_array *mime_types):
    cdef char **values
    cdef size_t count
    cdef size_t i
    if mime_types == NULL:
        return ()
    values = <char**> mime_types.data
    count = mime_types.size // sizeof(char*)
    return tuple(values[i].decode("utf8", "replace") for i in range(count) if values[i] != NULL)


cdef void data_source_send(wlr_data_source *source, const char *mime_type, int fd) noexcept:
    try:
        owner = DATA_SOURCE_OWNERS.get(<uintptr_t> source) if source != NULL else None
        if owner is None:
            os.close(fd)
            return
        owner.send(mime_type.decode("utf8", "replace") if mime_type != NULL else "", fd)
    except Exception:
        log.error("Error sending selection contents", exc_info=True)
        try:
            os.close(fd)
        except OSError:
            pass


cdef void data_source_destroy(wlr_data_source *source) noexcept:
    try:
        owner = DATA_SOURCE_OWNERS.pop(<uintptr_t> source, None) if source != NULL else None
        if owner is not None:
            owner.destroyed()
    except Exception:
        log.error("Error destroying selection source", exc_info=True)
    free(source)


cdef void primary_source_send(wlr_primary_selection_source *source, const char *mime_type, int fd) noexcept:
    try:
        owner = <object> source.data if source != NULL and source.data != NULL else None
        if owner is None:
            os.close(fd)
            return
        owner.send(mime_type.decode("utf8", "replace") if mime_type != NULL else "", fd)
    except Exception:
        log.error("Error sending primary selection contents", exc_info=True)
        try:
            os.close(fd)
        except OSError:
            pass


cdef void primary_source_destroy(wlr_primary_selection_source *source) noexcept:
    try:
        owner = <object> source.data if source != NULL and source.data != NULL else None
        if owner is not None:
            source.data = NULL
            owner.destroyed()
            Py_DECREF(owner)
    except Exception:
        log.error("Error destroying primary selection source", exc_info=True)
    free(source)


cdef class WaylandSelectionSource:
    cdef wlr_data_source *source
    cdef object proxy
    cdef object target_data

    def __cinit__(self):
        self.source = NULL
        self.proxy = None
        self.target_data = {}

    def __init__(self, proxy, targets, target_data=None):
        cdef bytes mime
        if DATA_SOURCE_IMPL.send == NULL:
            DATA_SOURCE_IMPL.send = data_source_send
            DATA_SOURCE_IMPL.destroy = data_source_destroy
        self.proxy = proxy
        self.target_data = target_data or {}
        self.source = <wlr_data_source*> calloc(1, sizeof(wlr_data_source))
        if self.source == NULL:
            raise MemoryError("failed to allocate selection source")
        wlr_data_source_init(self.source, &DATA_SOURCE_IMPL)
        DATA_SOURCE_OWNERS[self.ptr()] = self
        for target in targets or ():
            mime = bstr(target)
            add_mime_type(&self.source.mime_types, mime)

    def ptr(self) -> int:
        return <uintptr_t> self.source

    def destroy(self) -> None:
        cdef wlr_data_source *source = self.source
        if source != NULL:
            self.source = NULL
            wlr_data_source_destroy(source)

    def destroyed(self) -> None:
        proxy = self.proxy
        self.source = NULL
        self.proxy = None
        if proxy is not None:
            proxy.source_destroyed(self)

    def send(self, mime_type: str, fd: int) -> None:
        proxy = self.proxy
        if proxy is None:
            os.close(fd)
            return
        proxy.send_remote_contents(mime_type, fd, self.target_data)


cdef class WaylandPrimarySource:
    cdef wlr_primary_selection_source *source
    cdef object proxy
    cdef object target_data

    def __cinit__(self):
        self.source = NULL
        self.proxy = None
        self.target_data = {}

    def __init__(self, proxy, targets, target_data=None):
        cdef bytes mime
        if PRIMARY_SOURCE_IMPL.send == NULL:
            PRIMARY_SOURCE_IMPL.send = primary_source_send
            PRIMARY_SOURCE_IMPL.destroy = primary_source_destroy
        self.proxy = proxy
        self.target_data = target_data or {}
        self.source = <wlr_primary_selection_source*> calloc(1, sizeof(wlr_primary_selection_source))
        if self.source == NULL:
            raise MemoryError("failed to allocate primary selection source")
        wlr_primary_selection_source_init(self.source, &PRIMARY_SOURCE_IMPL)
        Py_INCREF(self)
        self.source.data = <void*> self
        for target in targets or ():
            mime = bstr(target)
            add_mime_type(&self.source.mime_types, mime)

    def ptr(self) -> int:
        return <uintptr_t> self.source

    def destroy(self) -> None:
        cdef wlr_primary_selection_source *source = self.source
        if source != NULL:
            self.source = NULL
            wlr_primary_selection_source_destroy(source)

    def destroyed(self) -> None:
        proxy = self.proxy
        self.source = NULL
        self.proxy = None
        if proxy is not None:
            proxy.source_destroyed(self)

    def send(self, mime_type: str, fd: int) -> None:
        proxy = self.proxy
        if proxy is None:
            os.close(fd)
            return
        proxy.send_remote_contents(mime_type, fd, self.target_data)


cdef class WaylandSelection:
    cdef wlr_seat *seat
    cdef Display display

    def __init__(self, Display display not None, uintptr_t seat_ptr):
        self.display = display
        self.seat = <wlr_seat*> seat_ptr

    def set_source(self, WaylandSelectionSource source) -> None:
        cdef uint32_t serial
        if self.display.display == NULL or self.seat == NULL:
            return
        serial = wl_display_next_serial(self.display.display)
        wlr_seat_set_selection(self.seat, source.source, serial)
        self.flush()

    def clear(self) -> None:
        cdef uint32_t serial
        if self.display.display == NULL or self.seat == NULL:
            return
        serial = wl_display_next_serial(self.display.display)
        wlr_seat_set_selection(self.seat, NULL, serial)
        self.flush()

    def source_targets(self, uintptr_t source_ptr) -> tuple:
        cdef wlr_data_source *source = <wlr_data_source*> source_ptr
        if source == NULL or self.display.display == NULL:
            return ()
        return source_mime_types(&source.mime_types)

    def send_source(self, uintptr_t source_ptr, str target, int fd) -> None:
        cdef bytes mime = bstr(target)
        cdef wlr_data_source *source = <wlr_data_source*> source_ptr
        # the sources are freed with the compositor:
        if source == NULL or self.display.display == NULL:
            os.close(fd)
            return
        wlr_data_source_send(source, <const char*> mime, fd)
        self.flush()

    cdef void flush(self) noexcept:
        # the wlroots calls above only queue events on the native clients' connections.
        # We usually get here from xpra packet handlers and GLib callbacks, so the compositor's
        # own dispatch is not about to run and flush them for us:
        # an unflushed `selection` event leaves the client unaware that the clipboard
        # changed, and an unflushed `send` event leaves it waiting on a pipe
        # that nobody told it to write to.
        self.display.flush_clients()


cdef class WaylandPrimarySelection:
    cdef wlr_seat *seat
    cdef Display display

    def __init__(self, Display display not None, uintptr_t seat_ptr):
        self.display = display
        self.seat = <wlr_seat*> seat_ptr

    def set_source(self, WaylandPrimarySource source) -> None:
        cdef uint32_t serial
        if self.display.display == NULL or self.seat == NULL:
            return
        serial = wl_display_next_serial(self.display.display)
        wlr_seat_set_primary_selection(self.seat, source.source, serial)
        self.flush()

    def clear(self) -> None:
        cdef uint32_t serial
        if self.display.display == NULL or self.seat == NULL:
            return
        serial = wl_display_next_serial(self.display.display)
        wlr_seat_set_primary_selection(self.seat, NULL, serial)
        self.flush()

    def source_targets(self, uintptr_t source_ptr) -> tuple:
        cdef wlr_primary_selection_source *source = <wlr_primary_selection_source*> source_ptr
        if source == NULL or self.display.display == NULL:
            return ()
        return source_mime_types(&source.mime_types)

    def send_source(self, uintptr_t source_ptr, str target, int fd) -> None:
        cdef bytes mime = bstr(target)
        cdef wlr_primary_selection_source *source = <wlr_primary_selection_source*> source_ptr
        # the sources are freed with the compositor:
        if source == NULL or self.display.display == NULL:
            os.close(fd)
            return
        wlr_primary_selection_source_send(source, <const char*> mime, fd)
        self.flush()

    cdef void flush(self) noexcept:
        # the wlroots calls above only queue events on the native clients' connections.
        # We usually get here from xpra packet handlers and GLib callbacks, so the compositor's
        # own dispatch is not about to run and flush them for us:
        # an unflushed `selection` event leaves the client unaware that the clipboard
        # changed, and an unflushed `send` event leaves it waiting on a pipe
        # that nobody told it to write to.
        self.display.flush_clients()


class WaylandPrimaryClipboardProxy(ClipboardProxyCore, GObject.GObject):
    __gsignals__ = {
        "send-clipboard-token": one_arg_signal,
        "send-clipboard-request": n_arg_signal(2),
    }

    # the two selections differ only in which native objects they are made of:
    SELECTION_SIGNAL = "primary-selection"
    SELECTION_API = WaylandPrimarySelection
    SOURCE_CLASS = WaylandPrimarySource

    def __init__(self, selection, compositor):
        ClipboardProxyCore.__init__(self, selection)
        GObject.GObject.__init__(self)
        self.compositor = compositor
        self.selection_api = self.SELECTION_API(compositor.get_display(), compositor.get_seat_ptr())
        self.local_source_ptr = 0
        self.source_generation = 0
        self.remote_source = None
        self.remote_source_ptr = 0
        self.targets = ()
        self.target_data = {}
        self.pending_reads = {}
        self.pending_writes = defaultdict(list)
        self.pending_sends = {}
        compositor.connect(self.SELECTION_SIGNAL, self.selection_changed)

    def __repr__(self):
        return "WaylandPrimaryClipboardProxy(%s)" % self._selection

    def cleanup(self) -> None:
        super().cleanup()
        for rfd in tuple(self.pending_reads):
            self.stop_reading(rfd)
        for fds in tuple(self.pending_writes.values()):
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.pending_writes.clear()
        for fd, source_id in tuple(self.pending_sends.items()):
            GLib.source_remove(source_id)
            os.close(fd)
        self.pending_sends.clear()
        if self.remote_source:
            self.remote_source.destroy()
            self.remote_source = None
            self.remote_source_ptr = 0

    def selection_changed(self, source_ptr: int) -> None:
        log("%s selection_changed(%#x) remote=%#x", self._selection, source_ptr, self.remote_source_ptr)
        # wlroots frees the outgoing source before a new one is allocated, and both are
        # fixed-size heap objects - so the next source can land at the address the last
        # one had. Only this counter can tell an asynchronous read that it is stale:
        self.source_generation += 1
        self.local_source_ptr = source_ptr
        if source_ptr == self.remote_source_ptr:
            return
        if source_ptr == 0:
            self.targets = ()
            self.target_data = {}
            return
        self.local_source_changed(source_ptr)

    def local_source_changed(self, source_ptr: int) -> None:
        targets = self.selection_api.source_targets(source_ptr)
        generation = self.source_generation
        self.targets = tuple(x for x in targets if x != ORIGIN_MIME_TYPE)
        self.target_data = {}

        def got_origin(_dtype: str, dformat: int, data) -> None:
            if generation != self.source_generation:
                return
            origin = bytestostr(data) if dformat == 8 and data else ""
            if len(origin) > MAX_ORIGIN_SIZE:
                log.warn("Warning: ignoring oversized Wayland clipboard origin")
                origin = ""
            self._clipboard_origin = origin
            self.do_owner_changed()

        if ORIGIN_MIME_TYPE in targets:
            self.get_contents(ORIGIN_MIME_TYPE, got_origin)
        else:
            self._clipboard_origin = ""
            self.do_owner_changed()

    def source_destroyed(self, source) -> None:
        if source is self.remote_source:
            self.remote_source = None
            self.remote_source_ptr = 0

    def do_owner_changed(self) -> None:
        if not self._enabled or not self._can_send:
            return
        self.schedule_emit_token()

    def do_emit_token(self) -> bool:
        targets = self.targets if (self._want_targets or self._greedy_client) else ()
        if not self._greedy_client:
            self.emit("send-clipboard-token", {"targets": tuple(targets), "data": {}})
            return True
        eager_targets = self.get_eager_targets(targets)
        generation = self.source_generation

        def got_target_data(target_data) -> None:
            if generation != self.source_generation:
                return
            self.emit("send-clipboard-token", {
                "targets": tuple(targets),
                "data": target_data,
            })

        self.collect_contents(eager_targets, got_target_data)
        return True

    def get_contents(self, target: str, got_contents: ClipboardCallback) -> None:
        log("get_contents(%s, %s) source=%#x", target, got_contents, self.local_source_ptr)
        if target == "TARGETS":
            got_contents("ATOM", 32, self.targets)
            return
        if target_data := self.target_data.get(target):
            dtype, dformat, data = target_data
            got_contents(dtype, dformat, data)
            return
        source_ptr = self.local_source_ptr
        if not source_ptr or source_ptr == self.remote_source_ptr:
            got_contents(target, 0, b"")
            return
        rfd, wfd = os.pipe()
        os.set_blocking(rfd, False)
        data = bytearray()

        def io_callback(fd, condition):
            if condition & GLib.IO_IN:
                try:
                    chunk = os.read(fd, 65536)
                except BlockingIOError:
                    return True
                if chunk:
                    data.extend(chunk)
                    if len(data) > MAX_CLIPBOARD_PACKET_SIZE:
                        return failed("more than %i bytes" % MAX_CLIPBOARD_PACKET_SIZE)
                    watch, timer = self.pending_reads[fd]
                    GLib.source_remove(timer)
                    self.pending_reads[fd] = (watch, GLib.timeout_add(READ_TIMEOUT, timeout))
                    return True
            self.stop_reading(fd)
            got_contents(target, 8, bytes(data))
            return False

        def timeout():
            return failed("no data for %ims" % READ_TIMEOUT)

        def failed(reason: str):
            log.warn("Warning: failed to read the %s contents", self._selection)
            log.warn(" as %r: %s", target, reason)
            self.stop_reading(rfd)
            got_contents(target, 0, b"")
            return False

        self.pending_reads[rfd] = (
            GLib.io_add_watch(rfd, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, io_callback),
            GLib.timeout_add(READ_TIMEOUT, timeout),
        )
        # this closes `wfd`: we must not do it again,
        # another thread may already be using the same file descriptor number
        self.selection_api.send_source(source_ptr, target, wfd)

    def stop_reading(self, rfd: int) -> None:
        for source_id in self.pending_reads.pop(rfd):
            GLib.source_remove(source_id)
        os.close(rfd)

    def got_token(self, targets, target_data=None, claim=True, _synchronous_client=False) -> None:
        self.cancel_emit_token()
        if not self._enabled:
            return
        self._got_token_events += 1
        log("got_token(%s, %s, claim=%s)", targets, Ellipsizer(target_data), claim)
        self.targets = tuple(
            x for x in (bytestostr(y) for y in (targets or ()))
            if x != ORIGIN_MIME_TYPE
        )
        self.target_data = dict(target_data or {})
        self.target_data.pop(ORIGIN_MIME_TYPE, None)
        has_contents = bool(self.targets or self.target_data)
        if self._clipboard_origin:
            self.target_data[ORIGIN_MIME_TYPE] = (ORIGIN_MIME_TYPE, 8, self._clipboard_origin.encode())
        if not claim or not self._can_receive:
            return
        if not has_contents:
            if self.remote_source:
                self.remote_source.destroy()
                self.remote_source = None
                self.remote_source_ptr = 0
            self._have_token = False
            return
        source_targets = tuple(dict.fromkeys(self.targets + tuple(self.target_data)))
        source = self.SOURCE_CLASS(self, source_targets, self.target_data)
        self.remote_source = source
        self.remote_source_ptr = source.ptr()
        self.selection_api.set_source(source)
        self._have_token = True

    def send_remote_contents(self, target: str, fd: int, target_data=None) -> None:
        if target_data and target in target_data:
            dtype, dformat, data = target_data[target]
            self.write_fd(fd, data)
            return
        self.pending_writes[target].append(fd)
        self.emit("send-clipboard-request", self._selection, target)

    def got_contents(self, target: str, dtype="", dformat=0, data=b"") -> None:
        if target == "TARGETS" and data:
            self.targets = tuple(bytestostr(x) for x in data)
        fds = self.pending_writes.pop(target, ())
        for fd in fds:
            self.write_fd(fd, data or b"")

    def write_fd(self, fd: int, data) -> None:
        """
        Send the data to the application, then close the file descriptor.
        The application may be slow to read it, or never do, and we must not wait for it.
        """
        try:
            buf = memoryview(data.encode("utf8") if isinstance(data, str) else bytes(data or b""))
        except (TypeError, ValueError):
            log.error("Error: cannot send %s as %s contents", type(data), self._selection)
            buf = memoryview(b"")

        def write(*_args) -> bool:
            nonlocal buf
            try:
                while buf:
                    buf = buf[os.write(fd, buf):]
            except BlockingIOError:
                return True
            except OSError as e:
                log("write_fd(%i, ..) %i bytes not sent: %s", fd, len(buf), e)
            self.pending_sends.pop(fd, None)
            os.close(fd)
            return False

        os.set_blocking(fd, False)
        if write():
            self.pending_sends[fd] = GLib.io_add_watch(fd, GLib.IO_OUT | GLib.IO_HUP | GLib.IO_ERR, write)


class WaylandClipboardProxy(WaylandPrimaryClipboardProxy):

    SELECTION_SIGNAL = "selection"
    SELECTION_API = WaylandSelection
    SOURCE_CLASS = WaylandSelectionSource

    def __repr__(self):
        return "WaylandClipboardProxy(%s)" % self._selection


GObject.type_register(WaylandPrimaryClipboardProxy)
GObject.type_register(WaylandClipboardProxy)


class WaylandClipboard(ClipboardTimeoutHelper):

    def __init__(self, *args, compositor=None, **kwargs):
        self.compositor = compositor
        kwargs["clipboards.local"] = WAYLAND_CLIPBOARDS
        kwargs["clipboards.remote"] = WAYLAND_CLIPBOARDS
        super().__init__(*args, **kwargs)
        self.local_selections = WAYLAND_CLIPBOARDS
        self.remote_clipboards = WAYLAND_CLIPBOARDS
        self.local_want_targets = WAYLAND_CLIPBOARDS
        self.local_greedy = WAYLAND_CLIPBOARDS

    def __repr__(self):
        return "WaylandClipboard"

    def make_proxy(self, selection):
        if selection == "CLIPBOARD" and self.compositor is not None:
            proxy = WaylandClipboardProxy(selection, self.compositor)
        elif selection == "PRIMARY" and self.compositor is not None:
            proxy = WaylandPrimaryClipboardProxy(selection, self.compositor)
        else:
            raise RuntimeError(f"unsupported Wayland clipboard selection: {selection!r}")
        proxy.set_want_targets(self.proxy_want_targets(selection))
        proxy.set_direction(self.can_send, self.can_receive)
        proxy.connect("send-clipboard-token", self._send_clipboard_token_handler)
        proxy.connect("send-clipboard-request", self._send_clipboard_request_handler)
        return proxy
