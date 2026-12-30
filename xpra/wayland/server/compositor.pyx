# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# cython: language_level=3

import glob
import os

from collections.abc import Callable

from xpra.log import Logger
from xpra.server import features
from xpra.util.env import envbool
from xpra.util.str_fn import Ellipsizer
from xpra.util.parsing import TRUE_OPTIONS, FALSE_OPTIONS

from libc.stdint cimport uintptr_t
from libc.string cimport memset

from xpra.wayland.server.pointer import WaylandPointer
from xpra.wayland.server.keyboard import WaylandKeyboard
from xpra.wayland.server.surface cimport Surface
from xpra.wayland.server.popup cimport Popup
from xpra.wayland.server.display cimport Display
from xpra.wayland.server.output cimport Output
from xpra.wayland.server.events cimport ListenerObject
from xpra.wayland.server.wayland_surface import surfaces
from xpra.wayland.server.wayland_surface cimport get_window_size, set_capture_allocator


# Import definitions from .pxd file
from xpra.wayland.server.wlroots cimport (
    wl_display, wlr_xdg_shell,
    wl_display_create, wl_display_destroy_clients, wl_display_destroy, wl_display_run,
    wl_listener,
    wlr_xdg_surface, wlr_xdg_popup,
    WLR_XDG_SURFACE_ROLE_TOPLEVEL,
    wlr_backend, wlr_backend_start, wlr_backend_destroy,
    wlr_seat, wlr_cursor,
    wlr_seat_create, wlr_seat_set_capabilities, wlr_seat_destroy,
    WL_SEAT_CAPABILITY_POINTER, WL_SEAT_CAPABILITY_KEYBOARD, WL_SEAT_CAPABILITY_TOUCH,
    wlr_allocator, wlr_allocator_destroy, wlr_allocator_autocreate,
    wlr_compositor, wlr_compositor_create, wlr_compositor_set_renderer,
    wlr_subcompositor, wlr_subcompositor_create,
    wlr_viewporter, wlr_viewporter_create,
    wlr_xdg_toplevel,
    wlr_xdg_decoration_manager_v1, wlr_xdg_toplevel_decoration_v1, wlr_xdg_decoration_manager_v1_create,
    wlr_xdg_toplevel_decoration_v1_set_mode, WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE,
    wlr_cursor_create, wlr_cursor_destroy,
    wlr_xdg_shell_create,
    wlr_scene, wlr_scene_create, wlr_scene_node_destroy, wlr_scene_output_create,
    wlr_scene_xdg_surface_create,
    wl_display_add_socket_auto,
    wl_event_loop, wl_display_get_event_loop, wl_event_loop_get_fd, wl_event_loop_dispatch,
    wlr_renderer, wlr_renderer_autocreate, wlr_renderer_destroy, wlr_renderer_init_wl_display,
    wlr_renderer_get_drm_fd, wlr_gles2_renderer_create_with_drm_fd,
    wlr_headless_backend_create,
    wlr_output,
    wlr_output_layout_add, wlr_output_layout_create, wlr_output_layout_destroy, wlr_cursor_attach_output_layout,
    wlr_output_init_render, wlr_output_schedule_frame, wlr_output_layout,
    wlr_xdg_output_manager_v1, wlr_xdg_output_manager_v1_create,
    wlr_primary_selection_v1_device_manager, wlr_primary_selection_v1_device_manager_create,
    wlr_seat_request_set_selection_event, wlr_seat_set_selection,
    wlr_seat_request_set_primary_selection_event,
    wlr_seat_set_primary_selection,
    xpra_wlr_seat_request_set_selection_signal, xpra_wlr_seat_set_selection_signal,
    xpra_wlr_seat_request_set_primary_selection_signal, xpra_wlr_seat_set_primary_selection_signal,
    xpra_wlr_seat_selection_source, xpra_wlr_seat_primary_selection_source,
    wlr_headless_add_output,
    wlr_data_device_manager_create,
    wlr_data_control_manager_v1, wlr_data_control_manager_v1_create,
    wlr_xdg_activation_v1, wlr_xdg_activation_token_v1, wlr_xdg_activation_v1_request_activate_event,
    wlr_xdg_activation_v1_create, wlr_xdg_activation_token_v1_get_name,
    wlr_xdg_system_bell_v1, wlr_xdg_system_bell_v1_ring_event, wlr_xdg_system_bell_v1_create,
    wlr_color_manager_v1, wlr_color_manager_v1_create, wlr_color_manager_v1_options,
    wp_color_manager_v1_render_intent, wp_color_manager_v1_transfer_function, wp_color_manager_v1_primaries,
    WP_COLOR_MANAGER_V1_RENDER_INTENT_PERCEPTUAL,
    WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_SRGB, WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_GAMMA22,
    WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_EXT_LINEAR,
    WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_ST2084_PQ, WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_HLG,
    WLR_VERSION_MAJOR, WLR_VERSION_MINOR,
    WP_COLOR_MANAGER_V1_PRIMARIES_SRGB, WP_COLOR_MANAGER_V1_PRIMARIES_DISPLAY_P3,
    WP_COLOR_MANAGER_V1_PRIMARIES_DCI_P3, WP_COLOR_MANAGER_V1_PRIMARIES_BT2020,
    wlr_content_type_manager_v1, wlr_content_type_manager_v1_create,
    wlr_ext_output_image_capture_source_manager_v1, wlr_ext_output_image_capture_source_manager_v1_create,
    wlr_ext_image_copy_capture_manager_v1, wlr_ext_image_copy_capture_manager_v1_create,
    wlr_screencopy_manager_v1, wlr_screencopy_manager_v1_create,
)
from xpra.wayland.server.pointer_protocols cimport (
    wlr_relative_pointer_manager_v1, wlr_relative_pointer_manager_v1_create,
    wlr_pointer_constraints_v1, wlr_pointer_constraints_v1_create,
)


log = Logger("wayland")

IMAGE_CAPTURE = envbool("XPRA_WAYLAND_IMAGE_CAPTURE", True)


def get_gpu_mode() -> str:
    mode = os.environ.get("XPRA_WAYLAND_GPU", "auto").strip().lower()
    if mode == "auto":
        return "auto"
    if mode in TRUE_OPTIONS:
        return "yes"
    if mode in FALSE_OPTIONS:
        return "no"
    log.warn("Warning: invalid XPRA_WAYLAND_GPU=%r, using 'auto'", mode)
    return "auto"


def get_render_node() -> str:
    device = os.environ.get("XPRA_WAYLAND_DRM_DEVICE", "").strip()
    if not device:
        device = os.environ.get("WLR_RENDER_DRM_DEVICE", "").strip()
    if device:
        return device
    devices = sorted(glob.glob("/dev/dri/renderD*"))
    return devices[0] if devices else ""


# Listener slot indices for WaylandCompositor; N_LISTENERS sizes the listeners array.
cdef enum:
    L_NEW_TOPLEVEL_DECORATION
    L_NEW_TOPLEVEL
    L_NEW_POPUP
    L_NEW_OUTPUT
    L_REQUEST_SET_SELECTION
    L_SET_SELECTION
    L_REQUEST_SET_PRIMARY_SELECTION
    L_SET_PRIMARY_SELECTION
    L_REQUEST_ACTIVATE
    L_NEW_ACTIVATION_TOKEN
    L_RING_BELL
    L_RENDERER_LOST
    N_LISTENERS


# Python interface
cdef class WaylandCompositor(ListenerObject):
    # ---- C-level pointers (formerly the `server` struct, now folded in) ----
    # Accessed in C callbacks via `<WaylandCompositor>owner_of(listener)`.
    cdef wl_display *display_ptr
    cdef wlr_backend *backend
    cdef wlr_renderer *renderer
    cdef wlr_allocator *allocator
    cdef wlr_compositor *wlr_compositor
    cdef wlr_subcompositor *subcompositor
    cdef wlr_viewporter *viewporter
    cdef wlr_xdg_shell *xdg_shell
    cdef wlr_scene *scene
    cdef wlr_seat *seat
    cdef wlr_xdg_decoration_manager_v1 *decoration_manager
    cdef wlr_cursor *cursor
    cdef wlr_output_layout *output_layout
    cdef wlr_xdg_output_manager_v1 *xdg_output_manager
    cdef wlr_primary_selection_v1_device_manager *primary_selection_manager
    cdef wlr_data_control_manager_v1 *data_control_manager
    cdef wlr_color_manager_v1 *color_manager
    cdef wlr_content_type_manager_v1 *content_type_manager
    cdef wlr_ext_output_image_capture_source_manager_v1 *output_capture_source_manager
    cdef wlr_ext_image_copy_capture_manager_v1 *image_copy_capture_manager
    cdef wlr_screencopy_manager_v1 *screencopy_manager
    cdef wlr_relative_pointer_manager_v1 *relative_pointer_manager
    cdef wlr_pointer_constraints_v1 *pointer_constraints
    cdef wlr_xdg_activation_v1 *activation_manager
    cdef wlr_xdg_system_bell_v1 *system_bell
    cdef char *seat_name
    cdef Display display
    cdef str socket_name
    cdef str drm_device
    cdef wl_event_loop *event_loop
    cdef dict event_listeners
    cdef list outputs

    def __cinit__(self):
        # All cdef pointer fields are zero-initialised by Cython's tp_alloc.
        self.socket_name = ""
        self.drm_device = ""
        self.event_listeners = {}
        self.outputs = []

    def __init__(self):
        super().__init__(N_LISTENERS)

    # Routes each compositor-level listener slot to its handler method.
    cdef void dispatch(self, wl_listener *listener, void *data) noexcept:
        cdef int slot = self.slot_of(listener)
        if slot == L_NEW_TOPLEVEL_DECORATION:
            self.new_toplevel_decoration(<wlr_xdg_toplevel_decoration_v1*> data)
        elif slot == L_NEW_TOPLEVEL:
            self.new_toplevel(<wlr_xdg_toplevel*> data)
        elif slot == L_NEW_POPUP:
            self.new_popup(<wlr_xdg_popup*> data)
        elif slot == L_NEW_OUTPUT:
            # Called by wlroots from within wl_event_loop_dispatch, which is invoked
            # from Python-side WaylandCompositor.process_events() — so the GIL is held.
            self.new_output(<wlr_output*> data)
        elif slot == L_REQUEST_SET_SELECTION:
            self.request_set_selection(<wlr_seat_request_set_selection_event*> data)
        elif slot == L_SET_SELECTION:
            self.set_selection()
        elif slot == L_REQUEST_SET_PRIMARY_SELECTION:
            self.request_set_primary_selection(<wlr_seat_request_set_primary_selection_event*> data)
        elif slot == L_SET_PRIMARY_SELECTION:
            self.set_primary_selection()
        elif slot == L_REQUEST_ACTIVATE:
            self.request_activate(<wlr_xdg_activation_v1_request_activate_event*> data)
        elif slot == L_NEW_ACTIVATION_TOKEN:
            self.new_activation_token(<wlr_xdg_activation_token_v1*> data)
        elif slot == L_RING_BELL:
            self.ring_bell(<wlr_xdg_system_bell_v1_ring_event*> data)
        elif slot == L_RENDERER_LOST:
            # wlroots is using the renderer, so it cannot be replaced from here:
            self.emit("renderer-lost")
        else:
            log.error("Error: unexpected compositor event slot %i", slot)

    def initialize(self) -> str:
        # one-shot: add the display socket and start the backend.
        # Callers that need the socket name (and the rest of the subsystems
        # connected via `connect("new-output", ...)` etc.) *before* the
        # backend is started should call `add_socket()` and `start_backend()`
        # separately - otherwise `new-output` fires during start_backend()
        # with no Python listener attached and the event is lost.
        self.add_socket()
        self.start_backend()
        return self.socket_name

    def add_socket(self) -> str:
        log("starting headless wayland compositor")

        self.display_ptr = wl_display_create()
        if not self.display_ptr:
            raise RuntimeError("Failed to create display")

        self.display = Display()
        self.display.display = self.display_ptr

        self.event_loop = wl_display_get_event_loop(self.display_ptr)
        self.backend = wlr_headless_backend_create(self.event_loop)
        if not self.backend:
            raise RuntimeError("Failed to create headless backend")

        wlr_headless_add_output(self.backend, 1920, 1080)

        self.renderer = self.create_renderer()

        if not wlr_renderer_init_wl_display(self.renderer, self.display_ptr):
            raise RuntimeError("Failed to initialize wayland renderer display")
        self.add_listener(L_RENDERER_LOST, &self.renderer.events.lost)

        self.allocator = wlr_allocator_autocreate(self.backend, self.renderer)
        if not self.allocator:
            raise RuntimeError("Failed to create allocator")
        set_capture_allocator(self.allocator)

        self.wlr_compositor = wlr_compositor_create(self.display_ptr, 5, self.renderer)
        self.subcompositor = wlr_subcompositor_create(self.display_ptr)
        if not self.subcompositor:
            raise RuntimeError("Failed to create subcompositor")
        self.viewporter = wlr_viewporter_create(self.display_ptr)
        if not self.viewporter:
            raise RuntimeError("Failed to create viewporter")
        wlr_data_device_manager_create(self.display_ptr)

        self.xdg_shell = wlr_xdg_shell_create(self.display_ptr, 3)
        self.add_listener(L_NEW_TOPLEVEL, &self.xdg_shell.events.new_toplevel)
        self.add_listener(L_NEW_POPUP, &self.xdg_shell.events.new_popup)

        self.scene = wlr_scene_create()

        # Create output layout for multi-monitor support
        self.output_layout = wlr_output_layout_create(self.display_ptr)
        if not self.output_layout:
            raise RuntimeError("Failed to create output layout")
        self.xdg_output_manager = wlr_xdg_output_manager_v1_create(self.display_ptr, self.output_layout)
        if not self.xdg_output_manager:
            raise RuntimeError("Failed to create xdg-output manager")

        self.decoration_manager = wlr_xdg_decoration_manager_v1_create(self.display_ptr)
        if not self.decoration_manager:
            log.warn("Warning: unable to create the decoration manager")
        else:
            self.add_listener(L_NEW_TOPLEVEL_DECORATION, &self.decoration_manager.events.new_toplevel_decoration)

        self.activation_manager = wlr_xdg_activation_v1_create(self.display_ptr)
        if not self.activation_manager:
            log.warn("Warning: unable to create the xdg-activation manager")
        else:
            self.add_listener(L_REQUEST_ACTIVATE, &self.activation_manager.events.request_activate)
            self.add_listener(L_NEW_ACTIVATION_TOKEN, &self.activation_manager.events.new_token)

        self.create_system_bell()

        self.create_color_manager()
        self.create_content_type_manager()
        self.create_image_capture_managers()

        self.relative_pointer_manager = wlr_relative_pointer_manager_v1_create(self.display_ptr)
        if not self.relative_pointer_manager:
            log.warn("Warning: unable to create the relative pointer manager")
        self.pointer_constraints = wlr_pointer_constraints_v1_create(self.display_ptr)
        if not self.pointer_constraints:
            log.warn("Warning: unable to create the pointer constraints manager")

        # Create cursor
        self.cursor = wlr_cursor_create()
        if not self.cursor:
            raise RuntimeError("Failed to create cursor")
        wlr_cursor_attach_output_layout(self.cursor, self.output_layout)

        # Create seat for input handling
        self.seat_name = b"seat0"
        self.seat = wlr_seat_create(self.display_ptr, self.seat_name)
        cdef int caps = WL_SEAT_CAPABILITY_POINTER | WL_SEAT_CAPABILITY_KEYBOARD | WL_SEAT_CAPABILITY_TOUCH
        wlr_seat_set_capabilities(self.seat, caps)

        # The core data-device selection remains a compositor service when
        # clipboard forwarding is disabled.  Only Xpra's forwarding helpers
        # and the optional primary-selection protocol are feature-gated.
        self.add_listener(L_REQUEST_SET_SELECTION, xpra_wlr_seat_request_set_selection_signal(self.seat))
        self.add_listener(L_SET_SELECTION, xpra_wlr_seat_set_selection_signal(self.seat))

        if features.clipboard:
            self.data_control_manager = wlr_data_control_manager_v1_create(self.display_ptr)
            if not self.data_control_manager:
                raise RuntimeError("Failed to create data control manager")
            self.primary_selection_manager = wlr_primary_selection_v1_device_manager_create(self.display_ptr)
            if not self.primary_selection_manager:
                raise RuntimeError("Failed to create primary selection manager")
            self.add_listener(L_REQUEST_SET_PRIMARY_SELECTION, xpra_wlr_seat_request_set_primary_selection_signal(self.seat))
            self.add_listener(L_SET_PRIMARY_SELECTION, xpra_wlr_seat_set_primary_selection_signal(self.seat))

        self.add_listener(L_NEW_OUTPUT, &self.backend.events.new_output)

        bname = wl_display_add_socket_auto(self.display_ptr)
        if not bname:
            raise RuntimeError("Failed to add socket")
        self.socket_name = bname.decode("utf8")
        log("wayland display socket added: %s", self.socket_name)
        return self.socket_name

    cdef void create_system_bell(self):
        # `xdg_system_bell_v1`: lets clients ask the compositor to ring the bell.
        # we don't make any noise ourselves, we just forward the event to the
        # xpra clients - so this global is only worth advertising when bell
        # forwarding is enabled:
        if not features.bell:
            return
        self.system_bell = wlr_xdg_system_bell_v1_create(self.display_ptr, 1)
        if not self.system_bell:
            log.warn("Warning: unable to create the xdg-system-bell manager")
            return
        self.add_listener(L_RING_BELL, &self.system_bell.events.ring)

    cdef void create_color_manager(self):
        # `wp_color_manager_v1`: lets clients tag their surfaces with a colourspace.
        # we never composite those surfaces ourselves (the xpra client does),
        # so we only have to be able to *describe* what a surface is tagged with.
        # `parametric` is the only feature we enable: it is what lets a client
        # build an image description at all, and on its own it restricts them to
        # `set_tf_named` and `set_primaries_named`.
        # every other feature stays disabled, so clients cannot ask for custom
        # primaries, transfer powers or an ICC profile - which keeps every tag we
        # ever have to read to the named values advertised below,
        # and those are exactly the ones `xpra.wayland.server.colourspace` maps
        # to the H.273 code points we send to the xpra client as window metadata.
        # wlroots 0.20 implements version 2 of the protocol, which deprecates the ambiguous `srgb`
        # transfer function: it aborts if we advertise it, and uses `compound_power_2_4` instead.
        cdef bint v2 = WLR_VERSION_MAJOR > 0 or WLR_VERSION_MINOR >= 20
        cdef wlr_color_manager_v1_options options
        cdef wp_color_manager_v1_render_intent[1] render_intents = [
            WP_COLOR_MANAGER_V1_RENDER_INTENT_PERCEPTUAL,
        ]
        cdef wp_color_manager_v1_transfer_function[5] transfer_functions = [
            WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_SRGB,
            WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_GAMMA22,
            WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_EXT_LINEAR,
            WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_ST2084_PQ,
            WP_COLOR_MANAGER_V1_TRANSFER_FUNCTION_HLG,
        ]
        cdef wp_color_manager_v1_primaries[4] primaries = [
            WP_COLOR_MANAGER_V1_PRIMARIES_SRGB,
            WP_COLOR_MANAGER_V1_PRIMARIES_DISPLAY_P3,
            WP_COLOR_MANAGER_V1_PRIMARIES_DCI_P3,
            WP_COLOR_MANAGER_V1_PRIMARIES_BT2020,
        ]
        if v2:
            # `compound_power_2_4`, as a wire value since older wayland-protocols headers do not define it:
            transfer_functions[0] = <wp_color_manager_v1_transfer_function> 14
        memset(&options, 0, sizeof(wlr_color_manager_v1_options))
        options.features.parametric = True
        options.render_intents = render_intents
        options.render_intents_len = 1
        options.transfer_functions = transfer_functions
        options.transfer_functions_len = 5
        options.primaries = primaries
        options.primaries_len = 4
        self.color_manager = wlr_color_manager_v1_create(self.display_ptr, 2 if v2 else 1, &options)
        if not self.color_manager:
            log.warn("Warning: unable to create the colour management manager")
            log.warn(" all surfaces will be assumed to be sRGB")

    cdef void create_content_type_manager(self):
        # `wp_content_type_v1`: clients may tag the kind of content they show.
        self.content_type_manager = wlr_content_type_manager_v1_create(self.display_ptr, 1)
        if not self.content_type_manager:
            log.warn("Warning: unable to create the content type manager")

    cdef void create_image_capture_managers(self):
        # `ext_image_copy_capture_manager_v1` + `ext_output_image_capture_source_manager_v1`:
        # let clients running in the session capture the outputs (eg: `grim`, `xdg-desktop-portal-wlr`)
        # the frames are copied when our headless outputs commit, which wlroots requests on demand.
        # `zwlr_screencopy_manager_v1` is the deprecated predecessor, still the only one some tools use (eg: `wf-recorder`)
        if not IMAGE_CAPTURE:
            return
        self.screencopy_manager = wlr_screencopy_manager_v1_create(self.display_ptr)
        if not self.screencopy_manager:
            log.warn("Warning: unable to create the screencopy manager")
        self.image_copy_capture_manager = wlr_ext_image_copy_capture_manager_v1_create(self.display_ptr, 1)
        if not self.image_copy_capture_manager:
            log.warn("Warning: unable to create the image copy capture manager")
            return
        self.output_capture_source_manager = wlr_ext_output_image_capture_source_manager_v1_create(self.display_ptr, 1)
        if not self.output_capture_source_manager:
            log.warn("Warning: unable to create the output image capture source manager")

    cdef wlr_renderer *create_renderer(self) except NULL:
        cdef wlr_renderer *renderer = NULL
        cdef int drm_fd = -1
        cdef int renderer_drm_fd = -1
        mode = get_gpu_mode()
        if mode != "no":
            device = get_render_node()
            if not device:
                message = "no DRM render node found for wayland GPU renderer"
                if mode == "yes":
                    raise RuntimeError(message)
                log.warn("Warning: %s", message)
            else:
                try:
                    drm_fd = os.open(device, os.O_RDWR | os.O_CLOEXEC)
                    log("opened DRM render node %r: fd=%i", device, drm_fd)
                    renderer = wlr_gles2_renderer_create_with_drm_fd(drm_fd)
                except OSError as e:
                    message = "failed to open DRM render node %r: %s" % (device, e)
                    if mode == "yes":
                        raise RuntimeError(message) from e
                    log.warn("Warning: %s", message)
                finally:
                    if drm_fd >= 0:
                        os.close(drm_fd)
                        drm_fd = -1

                if renderer != NULL:
                    self.drm_device = device
                    renderer_drm_fd = wlr_renderer_get_drm_fd(renderer)
                    log.info("wayland GPU renderer enabled using %s, renderer DRM fd=%i",
                             device, renderer_drm_fd)
                    return renderer

                message = "failed to create GLES2 renderer for DRM render node %r" % device
                if mode == "yes":
                    raise RuntimeError(message)
                log.warn("Warning: %s", message)

        renderer = wlr_renderer_autocreate(self.backend)
        if renderer == NULL:
            raise RuntimeError("Failed to create renderer")
        renderer_drm_fd = wlr_renderer_get_drm_fd(renderer)
        if renderer_drm_fd >= 0:
            log.info("wayland renderer has DRM fd=%i", renderer_drm_fd)
        else:
            log("wayland renderer has no DRM fd")
        return renderer

    def recreate_renderer(self) -> None:
        """
        Replace the renderer, ie: after a GPU reset.
        Raises an exception if that fails, in which case the current one is still in place.
        This must not be called from an event handler: wlroots may be using the renderer.
        """
        if self.display_ptr == NULL:
            raise RuntimeError("the compositor has been closed")
        cdef wlr_renderer *renderer = self.create_renderer()
        if wlr_renderer_get_drm_fd(self.renderer) >= 0 and wlr_renderer_get_drm_fd(renderer) < 0:
            # the applications already use GPU buffers, which this one cannot read
            wlr_renderer_destroy(renderer)
            raise RuntimeError("the new renderer does not use the GPU")
        cdef wlr_allocator *allocator = wlr_allocator_autocreate(self.backend, renderer)
        if allocator == NULL:
            wlr_renderer_destroy(renderer)
            raise RuntimeError("failed to create allocator")
        if not self.init_outputs(allocator, renderer):
            self.init_outputs(self.allocator, self.renderer)
            wlr_allocator_destroy(allocator)
            wlr_renderer_destroy(renderer)
            raise RuntimeError("failed to initialize the outputs")
        wlr_compositor_set_renderer(self.wlr_compositor, renderer)
        set_capture_allocator(allocator)
        self._detach_slot(L_RENDERER_LOST)
        # this also destroys the textures:
        # the surfaces are empty until the applications update them
        wlr_allocator_destroy(self.allocator)
        wlr_renderer_destroy(self.renderer)
        self.allocator = allocator
        self.renderer = renderer
        self.add_listener(L_RENDERER_LOST, &renderer.events.lost)
        cdef Output output
        for output in self.outputs:
            if output.wlr_output != NULL:
                wlr_output_schedule_frame(output.wlr_output)

    cdef bint init_outputs(self, wlr_allocator *allocator, wlr_renderer *renderer):
        cdef Output output
        for output in self.outputs:
            if output.wlr_output != NULL and not wlr_output_init_render(output.wlr_output, allocator, renderer):
                return False
        return True

    def start_backend(self) -> None:
        if not wlr_backend_start(self.backend):
            raise RuntimeError("Failed to start backend")
        log.info("compositor running on WAYLAND_DISPLAY=%s", self.socket_name)

    def get_event_loop_fd(self) -> int:
        if self.event_loop == NULL:
            raise RuntimeError("the compositor has been closed")
        return wl_event_loop_get_fd(self.event_loop)

    def connect(self, event_name: str, handler: Callable) -> None:
        self.event_listeners.setdefault(event_name, []).append(handler)

    cdef void new_toplevel_decoration(self, wlr_xdg_toplevel_decoration_v1 *decoration) noexcept nogil:
        if decoration == NULL or decoration.toplevel == NULL or decoration.toplevel.base == NULL:
            return
        cdef wlr_xdg_toplevel *toplevel = decoration.toplevel
        cdef bint ssd = decoration.requested_mode == WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE
        with gil:
            surface = surfaces.get(<uintptr_t> toplevel.base.surface)
            if surface is not None:
                (<Surface> surface).set_decoration(decoration)
            elif toplevel.base.initialized:
                wlr_xdg_toplevel_decoration_v1_set_mode(decoration, WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE)
            else:
                log.warn("Warning: cannot apply decoration mode before xdg surface is initialized")
            self.emit("ssd", <uintptr_t> toplevel, bool(ssd))

    cdef void request_set_selection(self, wlr_seat_request_set_selection_event *event) noexcept:
        if event == NULL:
            return
        wlr_seat_set_selection(self.seat, event.source, event.serial)

    cdef void set_selection(self) noexcept:
        if self.seat == NULL:
            self.emit("selection", 0)
            return
        self.emit("selection", <uintptr_t> xpra_wlr_seat_selection_source(self.seat))

    cdef void request_set_primary_selection(self, wlr_seat_request_set_primary_selection_event *event) noexcept:
        if event == NULL:
            return
        wlr_seat_set_primary_selection(self.seat, event.source, event.serial)

    cdef void set_primary_selection(self) noexcept:
        if self.seat == NULL:
            self.emit("primary-selection", 0)
            return
        self.emit("primary-selection", <uintptr_t> xpra_wlr_seat_primary_selection_source(self.seat))

    cdef void request_activate(self, wlr_xdg_activation_v1_request_activate_event *event) noexcept:
        log("request_activate(%#x)", <uintptr_t> event)
        if event == NULL or event.surface == NULL:
            return
        cdef uintptr_t surface_ptr = <uintptr_t> event.surface
        cdef const char *name = NULL
        if event.token != NULL:
            name = wlr_xdg_activation_token_v1_get_name(event.token)
        token = name.decode("utf8") if name != NULL else ""
        self.emit("activate-request", surface_ptr, token)

    cdef void ring_bell(self, wlr_xdg_system_bell_v1_ring_event *event) noexcept:
        # `event.surface` may be NULL: the client rang the bell without
        # pointing at one of its surfaces, we forward that as surface 0.
        cdef uintptr_t surface_ptr = 0
        if event != NULL and event.surface != NULL:
            surface_ptr = <uintptr_t> event.surface
        log("ring_bell(%#x)", surface_ptr)
        self.emit("bell", surface_ptr)

    cdef void new_activation_token(self, wlr_xdg_activation_token_v1 *token) noexcept:
        cdef const char *name = NULL
        if token != NULL:
            name = wlr_xdg_activation_token_v1_get_name(token)
        token_name = name.decode("utf8") if name != NULL else ""
        log("new_activation_token(%#x)=%s", <uintptr_t> token, token_name)

    def get_seat_ptr(self) -> int:
        return <uintptr_t> self.seat

    def get_selection_source_ptr(self) -> int:
        if self.seat == NULL:
            return 0
        return <uintptr_t> xpra_wlr_seat_selection_source(self.seat)

    def get_primary_selection_source_ptr(self) -> int:
        if self.seat == NULL:
            return 0
        return <uintptr_t> xpra_wlr_seat_primary_selection_source(self.seat)

    cdef void new_toplevel(self, wlr_xdg_toplevel *toplevel) noexcept:
        cdef wlr_xdg_surface *xdg_surf = NULL
        if toplevel == NULL:
            return
        xdg_surf = toplevel.base
        if xdg_surf == NULL:
            return
        log("New XDG surface CREATED (role: %d, initialized: %d)", xdg_surf.role, xdg_surf.initialized)
        if xdg_surf.role != WLR_XDG_SURFACE_ROLE_TOPLEVEL:
            return

        cdef Surface surface = Surface()
        surface.content_type_manager = self.content_type_manager
        surface.wlr_xdg_surface = xdg_surf
        surface.width = 0
        surface.height = 0

        surface.scene_tree = wlr_scene_xdg_surface_create(&self.scene.tree, xdg_surf)
        surface.add_main_listeners()

        surface.register_toplevel_handlers()
        # Do not configure from the new_toplevel signal. wlroots can emit it
        # before the xdg_surface is initialized, and schedule_configure asserts
        # in that state. Surface.commit() sends the initial configure once the
        # surface is initialized and still unconfigured.

        title = toplevel.title.decode("utf8") if (toplevel and toplevel.title) else ""
        app_id = toplevel.app_id.decode("utf8") if (toplevel and toplevel.app_id) else ""
        size = get_window_size(&xdg_surf.geometry)
        log("new surface: wlr_xdg_surface=%#x, size=%s", <uintptr_t> xdg_surf, size)
        log(" configured=%s, initialized=%s, initial_commit=%i", bool(xdg_surf.configured), bool(xdg_surf.initialized), bool(xdg_surf.initial_commit))
        # Pass the Surface instance so consumers can connect per-surface signals.
        self.emit("new-surface", surface, title, app_id, size)

    cdef void new_popup(self, wlr_xdg_popup *popup) noexcept:
        if popup == NULL or popup.base == NULL or popup.base.surface == NULL:
            return
        parent = surfaces.get(<uintptr_t> popup.parent)
        if parent is None:
            log.warn("Warning: cannot create popup without tracked parent surface %#x",
                     <uintptr_t> popup.parent)
            return
        cdef Popup popup_surface = Popup()
        popup_surface.content_type_manager = self.content_type_manager
        popup_surface.attach(parent, popup)
        size = get_window_size(&popup.base.geometry)
        position = popup_surface.get_position()
        log("new popup: popup=%#x, parent=%s, position=%s, size=%s",
            <uintptr_t> popup, parent, position, size)
        # As with toplevels, wait until the popup's first commit before sending
        # configure; new_popup may arrive before the xdg_surface is initialized.
        self.emit("new-popup", parent.wid, popup_surface, position, size)

    cdef void new_output(self, wlr_output *wlr_out) noexcept:
        if not wlr_output_init_render(wlr_out, self.allocator, self.renderer):
            log.warn("Warning: failed to initialize the renderer of a new output")

        cdef Output out = Output()
        out.wlr_output = wlr_out
        out.output_layout = self.output_layout
        out.add_main_listeners()
        out.initialize()

        out.scene_output = wlr_scene_output_create(self.scene, wlr_out)
        if not wlr_output_layout_add(self.output_layout, wlr_out, 0, 0):
            log.warn("Warning: failed to add output %s to layout", out)

        self.outputs.append(out)
        self.emit("new-output", out)

    def emit(self, event_name: str, *args) -> None:
        callbacks = self.event_listeners.get(event_name, ())
        log("emit%s callbacks=%s", Ellipsizer(tuple([event_name] + list(args))), callbacks)
        for callback in callbacks:
            try:
                callback(*args)
            except Exception:
                log.error("Error on %r event handler %s", event_name, callback, exc_info=True)

    def get_display(self) -> Display:
        return self.display

    cdef void dispatch_pending(self):
        if self.event_loop == NULL or self.display.busy:
            return
        self.display.busy = True
        try:
            wl_event_loop_dispatch(self.event_loop, 0)
        finally:
            self.display.busy = False

    def process_events(self) -> None:
        self.dispatch_pending()
        self.flush_clients()

    cdef void flush_clients(self):
        if self.display is not None:
            self.display.flush_clients()

    def flush(self) -> None:
        self.dispatch_pending()
        self.flush_clients()

    def run(self) -> None:
        """Run the compositor event loop"""
        log.info("Entering main event loop...")
        wl_display_run(self.display_ptr)

    def __dealloc__(self):
        self.cleanup()

    def cleanup(self) -> None:
        """Clean up compositor resources"""
        if not self.display_ptr:
            return
        # the window models and the clipboard hold on to this object,
        # so it must stop using the display before we destroy it:
        self.display.display = NULL
        self.event_loop = NULL
        wl_display_destroy_clients(self.display_ptr)

        self._detach_all()

        if self.scene:
            wlr_scene_node_destroy(&self.scene.tree.node)
            self.scene = NULL
        if self.cursor:
            wlr_cursor_destroy(self.cursor)
            self.cursor = NULL
        if self.output_layout:
            wlr_output_layout_destroy(self.output_layout)
            self.output_layout = NULL
        if self.seat:
            wlr_seat_destroy(self.seat)
            self.seat = NULL
        if self.allocator:
            set_capture_allocator(NULL)
            wlr_allocator_destroy(self.allocator)
            self.allocator = NULL
        if self.renderer:
            wlr_renderer_destroy(self.renderer)
            self.renderer = NULL
        if self.backend:
            wlr_backend_destroy(self.backend)
            self.backend = NULL
        wl_display_destroy(self.display_ptr)
        self.display_ptr = NULL

    def get_pointer_device(self):
        return WaylandPointer(<uintptr_t> self.seat, <uintptr_t> self.cursor,
                              <uintptr_t> self.relative_pointer_manager,
                              <uintptr_t> self.pointer_constraints)

    def get_keyboard_device(self):
        return WaylandKeyboard(<uintptr_t> self.seat)
