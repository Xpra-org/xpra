# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.


from xpra.wayland.server.wlroots cimport wl_listener, wlr_subsurface, wlr_surface
from xpra.wayland.server.wayland_surface cimport WaylandSurface


cdef void add_subsurface(WaylandSurface parent, wlr_subsurface *subsurface)
cdef list collect_subsurfaces(wlr_surface *root)
cdef void capture_new_subsurfaces(list subsurfaces)
cdef void update_subsurfaces(WaylandSurface surface)


cdef class Subsurface(WaylandSurface):
    cdef wlr_subsurface *wlr_subsurface
    cdef WaylandSurface parent              # the wrapper that owns this subsurface
    cdef bint positioned                    # its position in the window has been reported

    cdef void attach(self, WaylandSurface parent, wlr_subsurface *subsurface)
    cdef void dispatch(self, wl_listener *listener, void *data) noexcept
    cdef void unmap(self) noexcept
    cdef void commit(self) noexcept
    cdef void capture(self)
    cdef void destroy(self) noexcept
