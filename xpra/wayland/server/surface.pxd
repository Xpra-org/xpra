# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.


from libc.stdint cimport uint32_t, int32_t
from xpra.wayland.server.wlroots cimport (
    wlr_xdg_surface,
    wlr_xdg_toplevel_decoration_v1,
    wlr_scene_tree,
    wl_listener,
    wlr_subsurface,
)
from xpra.wayland.server.wayland_surface cimport WaylandSurface
from xpra.wayland.server.pixman cimport pixman_region32_t


cdef tuple get_clipped_opaque_region(pixman_region32_t *region,
                                     int x, int y, int width, int height)


cdef class Surface(WaylandSurface):
    cdef wlr_xdg_surface *wlr_xdg_surface
    cdef wlr_scene_tree *scene_tree
    cdef int width
    cdef int height
    cdef str title
    cdef str app_id
    cdef wlr_xdg_toplevel_decoration_v1 *decoration
    # `wlr_surface`, `wid`, `_callbacks` are inherited from WaylandSurface.

    cdef void add_main_listeners(self)
    cdef void dispatch(self, wl_listener *listener, void *data) noexcept
    cdef void register_toplevel_handlers(self) noexcept
    cdef void set_decoration(self, wlr_xdg_toplevel_decoration_v1 *decoration) noexcept
    cdef void clear_decoration(self) noexcept
    cdef void apply_decoration_mode(self) noexcept
    cdef void map(self) noexcept
    cdef void unmap(self) noexcept
    cdef void toplevel_destroy(self) noexcept
    cdef void destroy(self) noexcept
    cdef void request_move(self, uint32_t serial) noexcept
    cdef void request_resize(self, uint32_t edges, uint32_t serial) noexcept
    cdef void request_maximize(self) noexcept
    cdef void request_fullscreen(self) noexcept
    cdef void request_minimize(self) noexcept
    cdef void request_show_window_menu(self, uint32_t serial, int32_t x, int32_t y) noexcept
    cdef void set_title(self) noexcept
    cdef void set_app_id(self) noexcept
    cdef void set_parent(self) noexcept
    cdef void commit(self) noexcept
    cdef void capture_surface_pixels(self) noexcept
    cdef void new_subsurface(self, wlr_subsurface *subsurface) noexcept
    cdef void unregister_toplevel_handlers(self) noexcept nogil
