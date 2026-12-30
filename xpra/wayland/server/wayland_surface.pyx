# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# cython: language_level=3

from math import ceil, floor

from xpra.log import Logger
from xpra.util.str_fn import Ellipsizer
from xpra.util.env import first_time
from xpra.codecs.image import ImageWrapper
from xpra.codecs.dmabuf.image import DMABufImageWrapper
from xpra.util.colourspace import SRGB
from xpra.common import CONTENT_TYPE_PICTURE, CONTENT_TYPE_VIDEO
from xpra.codecs.constants import MAX_IMAGE_DIMENSION
from xpra.constants import MAX_WINDOW_SIZE
from xpra.wayland.server.colourspace import get_colourspace as parse_colourspace

from libc.string cimport memset
from libc.stdint cimport uintptr_t, uint32_t, uint64_t
from posix.time cimport CLOCK_MONOTONIC, clock_gettime, timespec

from xpra.buffers.membuf cimport getbuf, MemBuf
from xpra.wayland.server.events cimport ListenerObject
from xpra.wayland.server.pixman cimport (
    pixman_region32_t, pixman_box32_t, pixman_region32_rectangles, pixman_region32_init, pixman_region32_fini,
)

from xpra.wayland.server.wlroots cimport (
    wlr_surface, wlr_buffer, wlr_texture, wlr_client_buffer, wlr_box, wlr_fbox,
    wlr_texture_read_pixels_options, wlr_texture_read_pixels, wlr_texture_preferred_read_format,
    wlr_texture_is_pixman, wlr_texture_from_buffer, wlr_texture_destroy,
    wlr_allocator, wlr_allocator_create_buffer, wlr_drm_format, wlr_buffer_drop,
    wlr_render_pass, wlr_renderer_begin_buffer_pass, wlr_render_pass_add_texture, wlr_render_pass_submit,
    wlr_render_texture_options, WLR_RENDER_BLEND_MODE_NONE, WLR_SCALE_FILTER_NEAREST,
    wlr_buffer_begin_data_ptr_access, wlr_buffer_end_data_ptr_access, WLR_BUFFER_DATA_PTR_ACCESS_READ,
    wlr_dmabuf_attributes, wlr_shm_attributes, wlr_buffer_get_dmabuf, wlr_buffer_get_shm,
    wl_client, wl_resource_get_client, wl_client_get_credentials,
    wl_output_transform, WL_OUTPUT_TRANSFORM_NORMAL,
    wlr_box_transform, wlr_fbox_transform, wlr_output_transform_invert, wlr_region_transform,
    wlr_surface_send_frame_done, wlr_surface_get_buffer_source_box,
    wlr_image_description_v1_data, wlr_surface_get_image_description_v1_data,
    wlr_content_type_manager_v1, wlr_surface_get_content_type_v1,
    WP_CONTENT_TYPE_V1_TYPE_NONE, WP_CONTENT_TYPE_V1_TYPE_PHOTO,
    WP_CONTENT_TYPE_V1_TYPE_VIDEO, WP_CONTENT_TYPE_V1_TYPE_GAME,
    DRM_FORMAT_ARGB8888, DRM_FORMAT_ABGR8888, DRM_FORMAT_XRGB8888, DRM_FORMAT_XBGR8888,
    DRM_FORMAT_INVALID, DRM_FORMAT_MOD_INVALID,
)


log = Logger("wayland")
cdef bint debug = log.is_debug_enabled()

# the clients refuse the updates which are bigger than `MAX_IMAGE_DIMENSION`:
MAX_SURFACE_SIZE: int = min(MAX_WINDOW_SIZE, MAX_IMAGE_DIMENSION)

WAYLAND_CONTENT_TYPES = {
    WP_CONTENT_TYPE_V1_TYPE_PHOTO: "photo",
    WP_CONTENT_TYPE_V1_TYPE_VIDEO: "video",
    WP_CONTENT_TYPE_V1_TYPE_GAME: "game",
}

# wp_content_type_v1's names are not Xpra content-type names.
WAYLAND_CONTENT_TYPE_TO_XPRA = {
    "photo": CONTENT_TYPE_PICTURE,
    "video": CONTENT_TYPE_VIDEO,
    "game": CONTENT_TYPE_VIDEO,
}

# the DRM formats which do not have an alpha channel:
OPAQUE_FORMATS = frozenset(int.from_bytes(fourcc.encode("latin1"), "little") for fourcc in (
    "XR24", "XB24", "RX24", "BX24", "RG24", "BG24", "RG16", "BG16",
    "XR30", "XB30", "RX30", "BX30", "XR48", "XB48", "XR4H", "XB4H",
    "NV12", "NV21", "NV16", "NV61", "NV24", "NV42", "P010", "P012", "P016", "P030",
    "YU12", "YV12", "YU16", "YV16", "YU24", "YV24", "YUYV", "YVYU", "UYVY", "VYUY", "XYUV", "XV30",
))


cdef list get_damage_areas(pixman_region32_t *damage):
    """The rectangles a commit has damaged, in surface-local coordinates."""
    cdef int n_rects = 0
    cdef pixman_box32_t *rects = pixman_region32_rectangles(damage, &n_rects)

    rectangles = []
    cdef int i
    for i in range(n_rects):
        x = rects[i].x1
        y = rects[i].y1
        w = rects[i].x2 - rects[i].x1
        h = rects[i].y2 - rects[i].y1
        rectangles.append((x, y, w, h))
    return rectangles


cdef tuple get_clipped_region(pixman_region32_t *region,
                              int x, int y, int width, int height):
    """Translate a surface-local pixman region into a clipped window region."""
    if width <= 0 or height <= 0:
        return ()
    cdef int n_rects = 0
    cdef pixman_box32_t *rects = pixman_region32_rectangles(region, &n_rects)
    cdef int x2 = x + width
    cdef int y2 = y + height
    cdef int rx1, ry1, rx2, ry2
    rectangles = []
    cdef int i
    for i in range(n_rects):
        rx1 = rects[i].x1
        ry1 = rects[i].y1
        rx2 = rects[i].x2
        ry2 = rects[i].y2
        if rx1 < x:
            rx1 = x
        if ry1 < y:
            ry1 = y
        if rx2 > x2:
            rx2 = x2
        if ry2 > y2:
            ry2 = y2
        if rx2 > rx1 and ry2 > ry1:
            rectangles.append((rx1 - x, ry1 - y, rx2 - rx1, ry2 - ry1))
    return tuple(rectangles)


def get_capture_pixel_format(read_format: int, source_format: int | None = None) -> str | None:
    """Return Xpra's layout name for a wlroots texture readback format.

    Some client buffers have no meaningful alpha, ie: XRGB, or YUV.  Preserve wlroots'
    chosen byte order, but express that fact by using the corresponding X
    layout.  This only relabels the four-byte pixels; it does not copy them.
    """
    pixel_format = {
        DRM_FORMAT_ABGR8888: "RGBA",
        DRM_FORMAT_XBGR8888: "RGBX",
        DRM_FORMAT_ARGB8888: "BGRA",
        DRM_FORMAT_XRGB8888: "BGRX",
    }.get(read_format)
    if source_format in OPAQUE_FORMATS:
        return {"RGBA": "RGBX", "BGRA": "BGRX"}.get(pixel_format, pixel_format)
    return pixel_format


# Single registry across every WaylandSurface subclass — keyed by the wl_surface
# pointer (the only field common to xdg_surfaces and subsurfaces). Holds a
# strong reference so wlroots-side listener pointers stay valid until the
# matching destroy path explicitly removes the entry.
surfaces: dict[int, WaylandSurface] = {}


cdef unsigned long _wid_counter = 0

cdef unsigned long next_wid() noexcept:
    global _wid_counter
    _wid_counter += 1
    return _wid_counter


cdef tuple get_window_size(wlr_box *geom):
    """ applications can request any size, ie: using `wp_viewport` """
    return min(geom.width, MAX_SURFACE_SIZE), min(geom.height, MAX_SURFACE_SIZE)


# belongs to the compositor:
cdef wlr_allocator *capture_allocator = NULL

cdef void set_capture_allocator(wlr_allocator *allocator) noexcept:
    global capture_allocator
    capture_allocator = allocator


cdef wlr_texture *render_texture(wlr_texture *texture, wlr_box *box):
    """
    Draw this area of the texture into a new RGB texture, which must be destroyed by the caller.
    Some textures can be drawn but not read, ie: the YUV formats used by video players
    """
    if capture_allocator == NULL:
        return NULL
    # let the driver choose the layout:
    cdef uint64_t modifier = DRM_FORMAT_MOD_INVALID
    cdef wlr_drm_format format
    format.format = DRM_FORMAT_ABGR8888
    format.len = format.capacity = 1
    format.modifiers = &modifier
    cdef wlr_buffer *buffer = wlr_allocator_create_buffer(capture_allocator, box.width, box.height, &format)
    if buffer == NULL:
        return NULL
    cdef wlr_texture *rendered = NULL
    cdef wlr_render_texture_options options
    cdef wlr_render_pass *render_pass = wlr_renderer_begin_buffer_pass(texture.renderer, buffer, NULL)
    if render_pass != NULL:
        memset(&options, 0, sizeof(wlr_render_texture_options))
        options.texture = texture
        options.src_box.x = box.x
        options.src_box.y = box.y
        options.src_box.width = options.dst_box.width = box.width
        options.src_box.height = options.dst_box.height = box.height
        options.filter_mode = WLR_SCALE_FILTER_NEAREST
        options.blend_mode = WLR_RENDER_BLEND_MODE_NONE
        wlr_render_pass_add_texture(render_pass, &options)
        if wlr_render_pass_submit(render_pass):
            rendered = wlr_texture_from_buffer(texture.renderer, buffer)
    # the texture keeps the buffer alive:
    wlr_buffer_drop(buffer)
    return rendered


cdef bint read_texture_pixels(wlr_texture *texture, wlr_buffer *source,
                              wlr_texture_read_pixels_options *options) noexcept:
    """
    Same as `wlr_texture_read_pixels`, but safe to use with the pixman renderer.

    Its textures point to the memory of the application, and wlroots does not protect this read:
    * the pointer is no longer valid once the application has resized its `wl_shm_pool`,
      so we need a new texture (this does not copy the pixels)
    * the application can truncate the file, which would kill us with a `SIGBUS`:
      wlroots handles this signal, but only whilst we are accessing the buffer
    """
    cdef bint success
    if not wlr_texture_is_pixman(texture):
        with nogil:
            success = wlr_texture_read_pixels(texture, options)
        return success
    if source == NULL:
        return False
    cdef void *data = NULL
    cdef uint32_t data_format = 0
    cdef size_t data_stride = 0
    cdef wlr_texture *current = wlr_texture_from_buffer(texture.renderer, source)
    if current == NULL:
        return False
    success = wlr_buffer_begin_data_ptr_access(source, WLR_BUFFER_DATA_PTR_ACCESS_READ,
                                               &data, &data_format, &data_stride)
    if success:
        with nogil:
            success = wlr_texture_read_pixels(current, options)
        wlr_buffer_end_data_ptr_access(source)
    wlr_texture_destroy(current)
    return success


cdef MemBuf transform_pixels(const uint32_t *pixels, int width, int height, wl_output_transform transform):
    """ applications can rotate and flip their buffers: this puts the pixels the right way up """
    # find where the first pixel goes, and in which direction the next column and the next row are:
    cdef wlr_box src, first, column, row
    src.x = src.y = 0
    src.width = src.height = 1
    wlr_box_transform(&first, &src, transform, width, height)
    src.x = 1
    wlr_box_transform(&column, &src, transform, width, height)
    src.x = 0
    src.y = 1
    wlr_box_transform(&row, &src, transform, width, height)
    # the width and height are swapped if the columns become rows:
    cdef Py_ssize_t stride = width if column.y == first.y else height
    cdef Py_ssize_t next_column = (column.y - first.y) * stride + column.x - first.x
    cdef Py_ssize_t next_row = (row.y - first.y) * stride + row.x - first.x
    cdef MemBuf buf = getbuf(<size_t> width * height * 4, 0)
    cdef uint32_t *out = (<uint32_t *> buf.get_mem()) + first.y * stride + first.x
    cdef Py_ssize_t x, y
    with nogil:
        for y in range(height):
            for x in range(width):
                out[y * next_row + x * next_column] = pixels[y * width + x]
    return buf


cdef class WaylandSurface(ListenerObject):

    def __cinit__(self):
        self._callbacks = {}
        self._source_format = 0
        self._has_source_format = False
        self.captured = ()

    def __repr__(self):
        return "%s(%i)" % (type(self).__name__, self.wid)

    # ---- subclasses populate self.wlr_surface, then call register() ----

    cdef void register(self):
        if self.wlr_surface == NULL:
            return
        surfaces[<uintptr_t> self.wlr_surface] = self

    cdef void unregister(self):
        if self.wlr_surface == NULL:
            return
        surfaces.pop(<uintptr_t> self.wlr_surface, None)

    # ---- public per-instance signals ----

    def connect(self, event: str, callback) -> None:
        self._callbacks.setdefault(event, []).append(callback)

    def disconnect(self, event: str, callback) -> None:
        cbs = self._callbacks.get(event)
        if not cbs or callback not in cbs:
            return
        cbs.remove(callback)
        if not cbs:
            self._callbacks.pop(event, None)

    def _emit(self, str event, *args):
        self._emit_args(event, args)

    cdef _emit_args(self, str event, tuple args):
        cdef list cbs = self._callbacks.get(event)
        if not cbs:
            return
        if debug:
            log("%s._emit(%s, %s) callbacks=%s", self, event, Ellipsizer(args), cbs)
        for cb in cbs:
            # the callers must always run to completion,
            # ie: `destroy` has to clear the pointers to the memory wlroots is about to free
            try:
                cb(*args)
            except Exception:
                log.error("Error on %r event handler %s", event, cb, exc_info=True)

    # ---- common wl_surface plumbing ----

    @property
    def wl_surface_ptr(self) -> int:
        """Raw wl_surface pointer; 0 once the surface has been destroyed."""
        return <uintptr_t> self.wlr_surface

    @property
    def source_format(self) -> int | None:
        """Latest committed source DRM FourCC, or None when it is unavailable.

        This describes the client buffer before wlroots uploads or converts it;
        it is deliberately independent from the texture readback format.
        """
        if not self._has_source_format:
            return None
        return self._source_format

    def get_client_pid(self) -> int:
        """Return the Wayland peer process PID, or zero when unavailable.

        This is the kernel credential of the client connected to the Wayland
        socket.  It identifies the Wayland peer, which may be a toolkit broker
        rather than the process that created an individual toplevel.
        """
        cdef wl_client *client = NULL
        cdef int pid = 0
        if self.wlr_surface == NULL or self.wlr_surface.resource == NULL:
            return 0
        client = wl_resource_get_client(self.wlr_surface.resource)
        if client != NULL:
            wl_client_get_credentials(client, &pid, NULL, NULL)
        return max(0, pid)

    def get_content_types(self) -> tuple[str, ...]:
        """Return the committed ``wp_content_type_v1`` value, if one was set.

        Map the protocol's coarse content categories onto Xpra's content hints.
        """
        cdef int content_type = WP_CONTENT_TYPE_V1_TYPE_NONE
        if self.content_type_manager != NULL and self.wlr_surface != NULL:
            content_type = wlr_surface_get_content_type_v1(self.content_type_manager, self.wlr_surface)
        wayland_content_type = WAYLAND_CONTENT_TYPES.get(content_type)
        content_type_name = WAYLAND_CONTENT_TYPE_TO_XPRA.get(wayland_content_type)
        return (content_type_name,) if content_type_name else ()

    cdef void update_source_format(self, wlr_buffer *source) noexcept:
        """Record the raw client-buffer format without forcing a download or map."""
        cdef wlr_dmabuf_attributes dmabuf
        cdef wlr_shm_attributes shm
        cdef uint32_t format = 0
        cdef bint has_format = False
        cdef const char *source_type = NULL
        if source != NULL:
            if wlr_buffer_get_dmabuf(source, &dmabuf):
                format = dmabuf.format
                has_format = True
                source_type = "dmabuf"
            elif wlr_buffer_get_shm(source, &shm):
                format = shm.format
                has_format = True
                source_type = "shm"
        if has_format:
            if not self._has_source_format or self._source_format != format:
                log("%s source buffer format=%#x (%s)", self, format, source_type)
            self._source_format = format
            self._has_source_format = True
        elif self._has_source_format:
            log("%s source buffer format unavailable", self)
            self._source_format = 0
            self._has_source_format = False

    def frame_done(self) -> None:
        """Tell the wayland client we finished rendering this frame.
        No-op once the underlying wl_surface has been destroyed."""
        if self.wlr_surface == NULL:
            return
        cdef timespec now
        clock_gettime(CLOCK_MONOTONIC, &now)
        wlr_surface_send_frame_done(self.wlr_surface, &now)

    def get_colourspace(self) -> dict:
        """The colourspace this surface's pixels are in, as a `Colourspace` dictionary.

        Surfaces tagged through `wp_color_management_surface_v1` say what they render;
        everything else (and every surface once the manager is unavailable)
        is sRGB, which is both the protocol default and ours.
        """
        cdef const wlr_image_description_v1_data *data = NULL
        if self.wlr_surface != NULL:
            data = wlr_surface_get_image_description_v1_data(self.wlr_surface)
        if data == NULL:
            return SRGB.to_dict()
        return parse_colourspace(data.primaries_named, data.tf_named).to_dict()

    cdef tuple get_surface_size(self):
        if self.wlr_surface == NULL:
            return 0, 0
        return (min(self.wlr_surface.current.width, MAX_SURFACE_SIZE),
                min(self.wlr_surface.current.height, MAX_SURFACE_SIZE))

    def get_size(self) -> tuple[int, int]:
        return self.get_surface_size()

    cdef tuple get_buffer_source_geometry(self):
        return self.get_buffer_source_geometry_for_surface_rect(0, 0, 0, 0)

    cdef tuple get_buffer_source_geometry_for_surface_rect(self, int surface_x, int surface_y,
                                                           int surface_width, int surface_height):
        """Map a surface-local rectangle to the native buffer source rectangle.

        `wp_viewport.set_destination` changes surface-local dimensions while
        keeping the attached buffer at its native size; wlroots exposes that
        native source box here.
        The rectangle returned is found in the contents of the buffer the right way up,
        see `download_texture_pixels`.
        """
        if self.wlr_surface == NULL:
            return 0, 0, 0, 0
        cdef wlr_fbox source_box
        wlr_surface_get_buffer_source_box(self.wlr_surface, &source_box)
        wlr_fbox_transform(&source_box, &source_box, self.wlr_surface.current.transform,
                           self.wlr_surface.current.buffer_width, self.wlr_surface.current.buffer_height)
        cdef double x1 = source_box.x
        cdef double y1 = source_box.y
        cdef double x2 = source_box.x + source_box.width
        cdef double y2 = source_box.y + source_box.height
        cdef int total_width = self.wlr_surface.current.width
        cdef int total_height = self.wlr_surface.current.height
        if surface_width > 0 and surface_height > 0 and total_width > 0 and total_height > 0:
            x1 = source_box.x + (source_box.width * surface_x / total_width)
            y1 = source_box.y + (source_box.height * surface_y / total_height)
            x2 = source_box.x + (source_box.width * (surface_x + surface_width) / total_width)
            y2 = source_box.y + (source_box.height * (surface_y + surface_height) / total_height)
            x1 = max(source_box.x, x1)
            y1 = max(source_box.y, y1)
            x2 = min(source_box.x + source_box.width, x2)
            y2 = min(source_box.y + source_box.height, y2)
        cdef int x = <int> floor(x1)
        cdef int y = <int> floor(y1)
        cdef int width = <int> ceil(x2) - x
        cdef int height = <int> ceil(y2) - y
        return x, y, max(0, width), max(0, height)

    def get_buffer_source_size(self) -> tuple[int, int]:
        return self.get_buffer_source_geometry()[2:4]

    def is_scaled(self) -> bool:
        """ True if the size of the pixels we capture differs from the size of the surface """
        return self.get_buffer_source_size() != self.get_surface_size()

    cdef tuple get_buffer_damage(self, int x, int y, int width, int height):
        """ the damage found in this area of the buffer, once it is the right way up """
        cdef pixman_region32_t damage
        pixman_region32_init(&damage)
        wlr_region_transform(&damage, &self.wlr_surface.buffer_damage, self.wlr_surface.current.transform,
                             self.wlr_surface.current.buffer_width, self.wlr_surface.current.buffer_height)
        try:
            return get_clipped_region(&damage, x, y, width, height)
        finally:
            pixman_region32_fini(&damage)

    cdef tuple capture_window(self, wlr_box *geom):
        """
        Capture the area which is shown by a toplevel or a popup: its geometry, without the shadows.
        Returns the new image, the area of the window it covers and the areas which have changed, if any.
        """
        size = get_window_size(geom)
        # the geometry can be larger than the surface: it can include the subsurfaces
        wx = max(0, -geom.x)
        wy = max(0, -geom.y)
        ww = min(size[0], self.wlr_surface.current.width - geom.x) - wx
        wh = min(size[1], self.wlr_surface.current.height - geom.y) - wy
        if ww <= 0 or wh <= 0:
            # nothing to capture, ie: when only showing subsurfaces
            self.captured = ()
            return None, (), ()
        window_area = (wx, wy, ww, wh)
        x, y, w, h = self.get_buffer_source_geometry_for_surface_rect(geom.x + wx, geom.y + wy, ww, wh)
        # wlroots does not damage the surface when only its geometry or its transform changes:
        captured = (x, y, w, h) + window_area + size + (self.wlr_surface.current.transform, )
        if captured == self.captured:
            rects = self.get_buffer_damage(x, y, w, h)
            if (w, h) == (ww, wh):
                rects = tuple((rx + wx, ry + wy, rw, rh) for rx, ry, rw, rh in rects)
            elif rects:
                # the damage uses the scale of the buffer
                rects = (window_area, )
        else:
            rects = ((0, 0) + size, )
        if not rects:
            return None, (), ()
        self.captured = ()
        image = self.capture_pixels(x, y, w, h) if w > 0 and h > 0 else None
        if image is None:
            return None, (), ()
        image.set_target_x(wx)
        image.set_target_y(wy)
        self.captured = captured
        return image, window_area, rects

    def capture_pixels(self, int x=-1, int y=-1, int width=0, int height=0):
        """Copy the current buffer's pixels out as an ImageWrapper.
        Returns None if the surface is destroyed or has no committed buffer."""
        if self.wlr_surface == NULL:
            self.update_source_format(NULL)
            return None
        cdef wlr_client_buffer *client_buffer = self.wlr_surface.buffer
        if not client_buffer:
            self.update_source_format(NULL)
            return None
        cdef wlr_buffer *source = client_buffer.source
        self.update_source_format(source)

        source_geometry = None
        if x < 0 or y < 0 or width <= 0 or height <= 0:
            source_geometry = self.get_buffer_source_geometry()
            if x < 0:
                x = source_geometry[0]
            if y < 0:
                y = source_geometry[1]
            if width <= 0:
                width = source_geometry[2]
            if height <= 0:
                height = source_geometry[3]
        if width <= 0 or height <= 0:
            return None

        cdef wlr_dmabuf_attributes dmabuf
        if source != NULL and wlr_buffer_get_dmabuf(source, &dmabuf):
            if self.wlr_surface.current.transform != WL_OUTPUT_TRANSFORM_NORMAL or \
                    x != 0 or y != 0 or width != dmabuf.width or height != dmabuf.height:
                return self.download_texture_pixels(x, y, width, height)
            if debug:
                log("%s.capture_pixels: dmabuf %dx%d format=%#x modifier=%#x planes=%i",
                    self, dmabuf.width, dmabuf.height, dmabuf.format, dmabuf.modifier, dmabuf.n_planes)
            fds = tuple(dmabuf.fd[i] for i in range(dmabuf.n_planes))
            strides = tuple(dmabuf.stride[i] for i in range(dmabuf.n_planes))
            offsets = tuple(dmabuf.offset[i] for i in range(dmabuf.n_planes))
            image = DMABufImageWrapper(0, 0, dmabuf.width, dmabuf.height,
                                       dmabuf.format, dmabuf.modifier,
                                       fds, strides, offsets,
                                       lambda: self.download_texture_pixels(x, y, width, height))
            try:
                image.may_download()
            except RuntimeError as e:
                # the caller still has to deal with the commit
                log("%s.capture_pixels: %s", self, e)
                return None
            return image

        return self.download_texture_pixels(x, y, width, height)

    def download_texture_pixels(self, int x=-1, int y=-1, int width=0, int height=0):
        """
        Copy the current texture's pixels out as a CPU ImageWrapper, the right way up:
        the area requested uses the same orientation as the surface.
        """
        if self.wlr_surface == NULL:
            return None
        cdef wlr_client_buffer *client_buffer = self.wlr_surface.buffer
        if not client_buffer:
            return None
        cdef wlr_texture *texture = client_buffer.texture
        if not texture:
            return None

        if x < 0 or y < 0 or width <= 0 or height <= 0:
            source_geometry = self.get_buffer_source_geometry()
            if x < 0:
                x = source_geometry[0]
            if y < 0:
                y = source_geometry[1]
            if width <= 0:
                width = source_geometry[2]
            if height <= 0:
                height = source_geometry[3]
        if width <= 0 or height <= 0:
            return None
        cdef wl_output_transform transform = self.wlr_surface.current.transform
        cdef wlr_box box
        box.x = box.y = 0
        box.width = texture.width
        box.height = texture.height
        wlr_box_transform(&box, &box, transform, texture.width, texture.height)
        cdef int texture_width = box.width
        cdef int texture_height = box.height
        if x < 0 or y < 0 or x >= texture_width or y >= texture_height:
            return None
        width = min(width, texture_width - x)
        height = min(height, texture_height - y)

        # find the same area in the texture:
        box.x = x
        box.y = y
        box.width = width
        box.height = height
        wlr_box_transform(&box, &box, wlr_output_transform_invert(transform), texture_width, texture_height)

        cdef uint32_t read_width = box.width
        cdef uint32_t read_height = box.height
        cdef uint32_t stride = read_width * 4
        cdef uint32_t texture_size = stride * read_height
        cdef MemBuf texture_buffer = getbuf(texture_size, 0)
        if debug:
            log("%s.capture_pixels: %i,%i %dx%d (%d bytes)", self, box.x, box.y, read_width, read_height, texture_size)

        cdef wlr_buffer *source = client_buffer.source
        cdef wlr_texture *rendered = NULL
        cdef uint32_t read_format = wlr_texture_preferred_read_format(texture)
        if read_format == DRM_FORMAT_INVALID:
            # cannot be read
            rendered = render_texture(texture, &box)
            if rendered == NULL:
                log.error("Error: failed to render the texture of %s", self)
                return None
            texture = rendered
            source = NULL
            box.x = box.y = 0
            read_format = wlr_texture_preferred_read_format(texture)
        cdef str pixel_format = get_capture_pixel_format(
            read_format, self._source_format if self._has_source_format else None,
        )
        if pixel_format is None:
            if first_time("read-format-%#x" % read_format):
                log.warn("Warning: unsupported preferred pixel read format %#x, using ABGR8888", read_format)
            read_format = DRM_FORMAT_ABGR8888
            pixel_format = get_capture_pixel_format(read_format)

        cdef wlr_texture_read_pixels_options opts
        opts.data = <void*> texture_buffer.get_mem()
        opts.format = read_format
        opts.stride = stride
        opts.dst_x = 0
        opts.dst_y = 0
        # src_box is const in the C signature, but we can't init the struct
        # with the values we want; patch it through an int* alias.
        memset(<void *> &opts.src_box, 0, sizeof(wlr_box))
        cdef int *iptr
        iptr = <int*> &opts.src_box.x
        iptr[0] = box.x
        iptr = <int*> &opts.src_box.y
        iptr[0] = box.y
        iptr = <int*> &opts.src_box.width
        iptr[0] = read_width
        iptr = <int*> &opts.src_box.height
        iptr[0] = read_height

        cdef bint success = read_texture_pixels(texture, source, &opts)
        if rendered != NULL:
            wlr_texture_destroy(rendered)
        if not success:
            log.error("Error: failed to read texture pixels for %s", self)
            return None

        if transform != WL_OUTPUT_TRANSFORM_NORMAL:
            texture_buffer = transform_pixels(<const uint32_t *> texture_buffer.get_mem(),
                                              read_width, read_height, transform)
        pixels = memoryview(texture_buffer)
        return ImageWrapper(0, 0, width, height, (pixels,), pixel_format, 32, width * 4)
