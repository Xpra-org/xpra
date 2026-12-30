# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.


from xpra.wayland.server.events cimport ListenerObject
from xpra.wayland.server.wlroots cimport (
    wlr_surface, wlr_buffer, wlr_box, wlr_allocator, wlr_content_type_manager_v1,
)
from xpra.wayland.server.pixman cimport pixman_region32_t
from libc.stdint cimport uint32_t


cdef unsigned long next_wid() noexcept

cdef list get_damage_areas(pixman_region32_t *damage)

cdef tuple get_clipped_region(pixman_region32_t *region,
                              int x, int y, int width, int height)


cdef tuple get_window_size(wlr_box *geom)

cdef void set_capture_allocator(wlr_allocator *allocator) noexcept


cdef class WaylandSurface(ListenerObject):
    """Base class for any wlroots surface-bearing role wrapper.

    Owns the parts of the lifecycle that don't depend on what specific role
    (xdg_toplevel, xdg_popup, subsurface, ...) wraps the underlying wlr_surface:
    pixel capture, frame_done, instance signals (connect/_emit), wid alloc,
    and a single shared registry keyed by the wl_surface pointer.

    Subclasses populate `self.wlr_surface` once the role-specific struct is
    known, then call `register()` to add themselves to the registry. They MUST
    null `self.wlr_surface` in their destroy path before any reference outside
    the registry can outlive wlroots' free of the underlying struct.
    """
    cdef wlr_surface *wlr_surface         # the actual wl_surface (NULL once destroyed)
    cdef readonly unsigned long wid       # xpra-assigned numeric id, lives forever
    cdef dict _callbacks                  # {event_name: [callable, ...]}
    cdef uint32_t _source_format          # latest source DRM FourCC, when available
    cdef bint _has_source_format
    cdef tuple captured                   # the area shown by the last image from `capture_window`
    cdef wlr_content_type_manager_v1 *content_type_manager

    cdef void register(self)              # add self to module-level `surfaces`
    cdef void unregister(self)            # remove from `surfaces`; safe to call twice
    cdef tuple get_surface_size(self)
    cdef tuple get_buffer_source_geometry(self)
    cdef tuple get_buffer_source_geometry_for_surface_rect(self, int surface_x, int surface_y,
                                                           int surface_width, int surface_height)
    cdef void update_source_format(self, wlr_buffer *source) noexcept
    cdef tuple get_buffer_damage(self, int x, int y, int width, int height)
    cdef tuple capture_window(self, wlr_box *geom)

    cdef _emit_args(self, str event, tuple args)
