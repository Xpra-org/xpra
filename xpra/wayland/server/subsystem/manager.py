# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
from collections.abc import Callable

from xpra.exit_codes import ExitCode
from xpra.server.subsystem.stub import StubSubsystem
from xpra.scripts.server import VFBStartResult
from xpra.log import Logger

log = Logger("server", "wayland")

# the GPU may not be usable straight after a reset:
RENDERER_ATTEMPTS = 5
RENDERER_RETRY_DELAY = 1000


class WaylandManager(StubSubsystem):
    """
    Owns the in-process wayland compositor and its display-socket binding.

    This is the wayland analogue of `XvfbManager`: it allocates the display
    name. Because the compositor creates its socket inside the target user's
    `$XDG_RUNTIME_DIR`, `setup_display()` must run *after* privileges have been
    dropped (see `do_run_server`), so that the socket is owned by that user.
    """
    __slots__ = ("compositor", "displayfd", "renderer_attempts", "renderer_timer", "socket_name", "started")
    # the session-files subsystem subscribes to this before the socket is bound,
    # and renames the session directory when it hears the name we picked:
    __signals__ = ["display-name"]
    PREFIX = "wayland"

    def __init__(self, server=None):
        super().__init__(server)
        self.compositor = None
        self.displayfd = ""
        self.socket_name = ""
        self.started = False
        self.renderer_timer = 0
        self.renderer_attempts = 0

    def init(self, opts) -> None:
        self.displayfd = str(opts.displayfd or "")
        # `init` is dispatched to every subsystem (and also called explicitly
        # from do_run_server), so guard against re-creating the compositor:
        if self.compositor is None:
            from xpra.wayland.server.compositor import WaylandCompositor
            self.compositor = WaylandCompositor()
            self.compositor.connect("renderer-lost", self.renderer_lost)

    def setup_display(self, progress: Callable) -> VFBStartResult:
        # bind the wayland display socket *only* (no backend start yet). The
        # backend is started later from this subsystem's `setup()`, after
        # `init_subsystems()` has connected the display/window subsystems to
        # the compositor - otherwise the initial `new-output` event would fire
        # with no Python listener attached and be lost.
        progress(40, "binding the wayland display socket")
        socket_name = self.bind_display()
        log("wayland display socket bound to WAYLAND_DISPLAY=%r", socket_name)
        # drive the session-dir rename + daemon log update, same wiring as
        # XvfbManager (consumed by session-files via the "display-name" signal):
        self.emit("display-name", socket_name)
        return VFBStartResult(None, 0, {}, socket_name, (), int(self.displayfd or 0))

    def setup(self) -> None:
        # LandLock.setup runs first. The display/window subsystems have already
        # connected to the compositor during init_subsystems, before setup.
        self.bind_display()
        self.start_display()

    def bind_display(self) -> str:
        # idempotent: the compositor's wl_display_add_socket_auto() picks the
        # first free `wayland-N` slot and is only invoked once.
        if not self.socket_name:
            self.socket_name = self.compositor.add_socket()
            os.environ["WAYLAND_DISPLAY"] = self.socket_name
        return self.socket_name

    def start_display(self) -> None:
        # idempotent: start the wlroots backend; this emits `new-output` for
        # the initial output, which is delivered to the display subsystem
        # (already connected via `init_subsystems`).
        if not self.started:
            self.compositor.start_backend()
            self.started = True

    def renderer_lost(self) -> None:
        # this fires every time wlroots tries to render a frame
        if self.renderer_timer:
            return
        log.warn("Warning: the GPU was reset, the wayland renderer is lost")
        self.renderer_attempts = 0
        self.renderer_timer = self.idle_add(self.recreate_renderer)

    def recreate_renderer(self) -> bool:
        self.renderer_timer = 0
        self.renderer_attempts += 1
        try:
            self.compositor.recreate_renderer()
        except RuntimeError as e:
            log("recreate_renderer()", exc_info=True)
            if self.renderer_attempts < RENDERER_ATTEMPTS:
                log.warn("Warning: unable to create a new renderer, will try again")
                log.warn(" %s", e)
                self.renderer_timer = self.timeout_add(RENDERER_RETRY_DELAY, self.recreate_renderer)
                return False
            log.error("Error: unable to create a new renderer")
            log.estr(e)
            log.error(" the server cannot continue without it")
            # pylint: disable=protected-access
            self.server._exit_code = ExitCode.FAILURE
            self.server.clean_quit()
            return False
        log.info("the wayland renderer has been replaced")
        return False

    def cleanup(self) -> None:
        if timer := self.renderer_timer:
            self.renderer_timer = 0
            self.source_remove(timer)
        if c := self.compositor:
            self.compositor = None
            c.cleanup()
