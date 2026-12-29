# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from xpra.wayland.server.wlroots cimport wl_display

cdef class Display:
    cdef wl_display *display
    # set whilst dispatching events or flushing the clients:
    cdef bint busy
