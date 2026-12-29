# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# cython: language_level=3

from libc.stdint cimport uintptr_t


# Import definitions from .pxd file
from xpra.wayland.server.wlroots cimport wl_display_flush_clients

cdef class Display:

    def __cinit__(self):
        self.display = NULL

    def __repr__(self):
        return "Display(%#x)" % (<uintptr_t> self.display)

    def flush_clients(self) -> None:
        # libwayland destroys the clients it fails to write to, with all their resources.
        # This must not happen to the client whose request is being dispatched,
        # or to the ones a flush already in progress has yet to visit.
        # (the compositor always flushes the clients after dispatching events)
        if self.display == NULL or self.busy:
            return
        self.busy = True
        wl_display_flush_clients(self.display)
        self.busy = False


