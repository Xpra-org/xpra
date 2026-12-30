# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# cython: language_level=3

from libc.stdint cimport uintptr_t

from xpra.log import Logger
from xpra.wayland.server.wayland_surface import surfaces
from xpra.wayland.server.wlroots cimport (
    wl_list, wl_list_empty,
    wl_listener,
    wlr_subsurface, wlr_subsurface_try_from_wlr_surface,
    wlr_surface, wlr_surface_for_each_surface,
    wlr_xdg_surface, wlr_xdg_surface_try_from_wlr_surface,
)
from xpra.wayland.server.wayland_surface cimport WaylandSurface, next_wid, get_damage_areas


log = Logger("wayland")


# Listener slots for Subsurface.
cdef enum SubsurfaceListener:
    L_COMMIT
    L_UNMAP
    L_DESTROY            # underlying wl_surface destroy
    L_SUB_DESTROY        # subsurface-role destroy (role unassigned but wl_surface may live on)
    L_NEW_SUBSURFACE
    N_LISTENERS


cdef class Subsurface(WaylandSurface):

    def __init__(self):
        super().__init__(N_LISTENERS)
        self.wid = next_wid()

    def get_parent(self):
        return self.parent

    cdef void attach(self, WaylandSurface parent, wlr_subsurface *subsurface):
        """Wire up listeners to the subsurface and its underlying wl_surface,
        and stash a back-pointer to the parent wrapper. The caller is
        responsible for ensuring `subsurface` is alive — typically called from
        the parent's wl_surface.events.new_subsurface handler."""
        if subsurface == NULL or subsurface.surface == NULL:
            return
        self.parent = parent
        self.wlr_subsurface = subsurface
        self.wlr_surface = subsurface.surface
        # The shared `surfaces` registry is keyed by wl_surface, so any code
        # path with a wl_surface pointer (e.g. nested subsurface lookups,
        # cursor tracking) can find this Subsurface uniformly.
        self.register()
        # Listen for the underlying wl_surface's commit, unmap and destroy, and the
        # subsurface-role destroy.
        self.add_listener(L_COMMIT, &subsurface.surface.events.commit)
        self.add_listener(L_UNMAP, &subsurface.surface.events.unmap)
        self.add_listener(L_DESTROY, &subsurface.surface.events.destroy)
        self.add_listener(L_SUB_DESTROY, &subsurface.events.destroy)
        self.add_listener(L_NEW_SUBSURFACE, &subsurface.surface.events.new_subsurface)

    cdef void dispatch(self, wl_listener *listener, void *data) noexcept:
        cdef int slot = self.slot_of(listener)
        if slot == L_COMMIT:
            self.commit()
        elif slot == L_UNMAP:
            self.unmap()
        elif slot == L_DESTROY or slot == L_SUB_DESTROY:
            self.destroy()
        elif slot == L_NEW_SUBSURFACE:
            add_subsurface(self, <wlr_subsurface*> data)
        else:
            log.error("Error: unknown subsurface listener slot %i", slot)

    cdef void unmap(self) noexcept:
        # hidden by the application, or because one of its parents is:
        # we need to capture it again if it is ever shown again
        self.positioned = False
        self.update_source_format(NULL)
        self._emit("subsurface-unmap", self.wid)

    cdef void commit(self) noexcept:
        # Subsurface committed a new buffer / damage. Pull the pixels (the
        # base class capture_pixels reads from self.wlr_surface.buffer.texture)
        # and emit, so consumers can repaint just this child.
        if self.wlr_surface == NULL:
            return
        if not self.wlr_surface.mapped:
            self.positioned = False
            self.update_source_format(NULL)
            return
        cdef bint positioned = self.positioned
        if not positioned or not (wl_list_empty(&self.wlr_surface.current.subsurfaces_below)
                                  and wl_list_empty(&self.wlr_surface.current.subsurfaces_above)):
            # the window may not be committed again
            update_subsurfaces(self)
        if not positioned:
            # already captured, or this will be done when the window is committed
            return
        if not get_damage_areas(&self.wlr_surface.buffer_damage):
            # The client committed without damaging anything, just to get another
            # frame callback. The previous buffer is still attached, so capturing
            # would re-encode an identical image as a full-surface update:
            # answer the callback instead, if we do not owe one for real damage.
            self._emit("subsurface-empty-commit", self.wid)
            return
        self.capture()

    cdef void capture(self):
        image = self.capture_pixels()
        if image is None:
            # there is nothing to send, but the application may be waiting for its frame callback:
            self._emit("subsurface-empty-commit", self.wid)
            return
        log("%s commit: %s", self, image)
        size = self.get_surface_size()
        source_size = self.get_buffer_source_size()
        self._emit("subsurface-image", self.wid, image,
                   size[0], size[1], source_size[0], source_size[1])

    cdef void destroy(self) noexcept:
        if self.wlr_surface == NULL:
            # idempotent: either the wl_surface destroy or subsurface-role
            # destroy already ran (both can fire for the same teardown).
            return
        log("%s DESTROYED", self)
        self._detach_all()
        self._emit("destroy", self.wid)
        self.unregister()
        self.update_source_format(NULL)
        # wlroots will free both the wl_surface and the wlr_subsurface struct
        # the moment we return; null both pointers so any later Python-side
        # access (capture_pixels, frame_done, etc.) is a safe no-op.
        self.wlr_surface = NULL
        self.wlr_subsurface = NULL
        self.parent = None


cdef void add_subsurface(WaylandSurface parent, wlr_subsurface *subsurface):
    if parent is None or subsurface == NULL or subsurface.surface == NULL:
        return
    if <uintptr_t> subsurface.surface in surfaces:
        return
    log("new subsurface of %s: wlr_surface=%#x", parent, <uintptr_t> subsurface.surface)
    cdef Subsurface sub = Subsurface()
    sub.attach(parent, subsurface)
    cdef tuple size = sub.get_surface_size()
    cdef tuple source_size = sub.get_buffer_source_size()
    parent._emit("new-subsurface", parent.wid, sub, size[0], size[1], source_size[0], source_size[1])
    # it may have its own subsurfaces already, which were added before we started listening:
    add_subsurfaces(sub, &subsurface.surface.current.subsurfaces_below)
    add_subsurfaces(sub, &subsurface.surface.current.subsurfaces_above)


cdef void add_subsurfaces(WaylandSurface parent, wl_list *subsurfaces):
    cdef size_t offset = <size_t> &(<wlr_subsurface*> NULL).current.link
    cdef wl_list *link = subsurfaces.next
    while link != subsurfaces:
        add_subsurface(parent, <wlr_subsurface*> (<char*> link - offset))
        link = link.next


cdef struct collect_ctx:
    wlr_surface *root
    int x
    int y
    bint below
    void *result_list


cdef void collect_surface_callback(wlr_surface *surface, int sx, int sy, void *user_data) noexcept:
    cdef collect_ctx *ctx = <collect_ctx*> user_data
    if surface == ctx.root:
        # the other ones are placed above it
        ctx.below = False
        return
    cdef wlr_subsurface *subsurface
    if <uintptr_t> surface not in surfaces:
        # it was added before its parent became a toplevel or a popup
        subsurface = wlr_subsurface_try_from_wlr_surface(surface)
        if subsurface != NULL:
            add_subsurface(surfaces.get(<uintptr_t> subsurface.parent), subsurface)
    cdef WaylandSurface sub = surfaces.get(<uintptr_t> surface)
    if sub is None:
        return
    (<object> ctx.result_list).append((sub.wid, sx - ctx.x, sy - ctx.y) + sub.get_surface_size() + sub.get_buffer_source_size()
                                     + (bool(ctx.below), ))


cdef list collect_subsurfaces(wlr_surface *root):
    """
    Collect all the subsurfaces of the given toplevel or popup surface, at every level,
    in stacking order: bottom to top.

    Returns a list of `(wid, sx, sy, logical_w, logical_h, native_w, native_h, below)`
    tuples - `(sx, sy)` is the offset relative to the window geometry,
    which is where the images of the window start.
    `below` is set for the subsurfaces which are placed below the given surface.
    """
    result = []
    cdef collect_ctx ctx
    ctx.root = root
    ctx.x = 0
    ctx.y = 0
    ctx.below = True
    ctx.result_list = <void*> result
    cdef wlr_xdg_surface *xdg_surface = wlr_xdg_surface_try_from_wlr_surface(root)
    if xdg_surface != NULL:
        ctx.x = xdg_surface.geometry.x
        ctx.y = xdg_surface.geometry.y
    wlr_surface_for_each_surface(root, collect_surface_callback, <void*> &ctx)
    return result


cdef void capture_new_subsurfaces(list subsurfaces):
    """
    A subsurface can be drawn before we know about it, or where it goes,
    and the application may never draw it again.
    """
    if not subsurfaces:
        return
    cdef Subsurface sub
    wids = {info[0] for info in subsurfaces}
    for surface in tuple(surfaces.values()):
        if surface.wid in wids:
            sub = surface
            if not sub.positioned:
                sub.positioned = True
                sub.capture()


cdef void update_subsurfaces(WaylandSurface surface):
    """ Report the position of all the subsurfaces found in the same window """
    while isinstance(surface, Subsurface):
        surface = (<Subsurface> surface).parent
    if surface is None or surface.wlr_surface == NULL:
        return
    subsurfaces = collect_subsurfaces(surface.wlr_surface)
    if subsurfaces:
        surface._emit("update-subsurfaces", surface.wid, subsurfaces)
        capture_new_subsurfaces(subsurfaces)
