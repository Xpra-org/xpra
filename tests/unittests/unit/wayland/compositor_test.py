#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import ctypes
import importlib.util
import os
import socket
import struct
import tempfile
import unittest
from time import monotonic, sleep
from unittest.mock import Mock, patch

from xpra.util.objects import AdHocStruct
from unit.test_util import silence_error

COMPOSITOR = "xpra.wayland.server.compositor"
RENDER_NODE = "/dev/dri/renderD128"


def add_window(manager, wid: int, window) -> None:
    # pylint: disable=protected-access
    manager._id_to_window[wid] = window
    manager._window_to_id[window] = wid


def remove_window(manager, wid: int) -> None:
    # pylint: disable=protected-access
    del manager._window_to_id[manager._id_to_window.pop(wid)]


def string(value: str) -> bytes:
    data = value.encode() + b"\0"
    return struct.pack("=I", len(data)) + data + b"\0" * (-len(data) % 4)


class WireClient:
    """
    A minimal wayland client which writes the requests itself:
    the toolkits do not let us choose which requests are sent, or when.
    """
    # (interface, version) of the globals we bind:
    GLOBALS = {
        "wl_compositor": 4,
        "wl_subcompositor": 1,
        "wl_shm": 1,
        "wl_seat": 1,
        "xdg_wm_base": 1,
        "xdg_activation_v1": 1,
        "zxdg_decoration_manager_v1": 1,
        "zwlr_data_control_manager_v1": 1,
        "wp_viewporter": 1,
        "zwp_pointer_constraints_v1": 1,
        "zwp_linux_dmabuf_v1": 3,
    }

    def __init__(self, compositor, path: str):
        self.compositor = compositor
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(path)
        self.socket.setblocking(False)
        self.last_id = 1
        self.pending = b""
        self.events: list[tuple[int, int, bytes]] = []
        self.globals: dict[str, int] = {}
        registry = self.request(1, 1, "n")
        self.flush()
        names = {}
        for obj, _opcode, data in self.events:
            if obj == registry:
                name, size = struct.unpack_from("=II", data)
                names[data[8:8 + size - 1].decode()] = name
        for interface, version in self.GLOBALS.items():
            if interface in names:
                self.globals[interface] = self.request(registry, 0, "Isun", names[interface], interface, version)
        self.flush()

    def request(self, obj: int, opcode: int, signature="", *args) -> int:
        """ queue a request, returns the id of the object it creates - if any """
        values = list(args)
        body = b""
        new_id = 0
        for t in signature:
            if t == "n":
                self.last_id += 1
                new_id = self.last_id
                body += struct.pack("=I", new_id)
            elif t == "s":
                body += string(values.pop(0))
            else:
                body += struct.pack("=i" if t == "i" else "=I", values.pop(0))
        self.pending += struct.pack("=II", obj, (len(body) + 8) << 16 | opcode) + body
        return new_id

    def send(self, fds=()) -> None:
        """ write the requests to the socket, without letting the compositor process them """
        data, self.pending = self.pending, b""
        if data:
            socket.send_fds(self.socket, [data], fds)

    def flush(self, fds=()) -> None:
        """ send all the requests and wait for them to be processed """
        callback = self.request(1, 0, "n")
        self.send(fds)
        for _ in range(10):
            self.compositor.process_events()
            self.read()
            if any(event[0] == callback for event in self.events):
                return
        raise RuntimeError("the compositor has not processed our requests")

    def read(self) -> None:
        data = b""
        while True:
            try:
                chunk = self.socket.recv(65536)
            except BlockingIOError:
                break
            if not chunk:
                break
            data += chunk
        while data:
            obj, header = struct.unpack_from("=II", data)
            size = header >> 16
            self.events.append((obj, header & 0xffff, data[8:size]))
            data = data[size:]
        for obj, opcode, data in self.events:
            if obj == 1 and opcode == 0:
                raise RuntimeError(f"protocol error: {data!r}")

    def close(self) -> None:
        self.socket.close()

    def toplevel(self) -> AdHocStruct:
        t = AdHocStruct()
        t.surface = self.request(self.globals["wl_compositor"], 0, "n")
        t.xdg_surface = self.request(self.globals["xdg_wm_base"], 2, "nu", t.surface)
        t.toplevel = self.request(t.xdg_surface, 1, "n")
        return t

    def commit(self, surface: int) -> None:
        self.request(surface, 6)

    def buffer(self, width: int, height: int) -> int:
        size = width * height * 4
        fd = os.memfd_create("buffer")
        try:
            os.ftruncate(fd, size)
            pool = self.request(self.globals["wl_shm"], 0, "nu", size)
            self.flush([fd])
        finally:
            os.close(fd)
        return self.request(pool, 0, "niiiiu", 0, width, height, width * 4, 0)

    def ack_configure(self, xdg_surface: int) -> None:
        serials = [struct.unpack("=I", data)[0] for obj, _opcode, data in self.events if obj == xdg_surface]
        self.request(xdg_surface, 4, "u", serials[-1])

    def map(self, t: AdHocStruct, width=64, height=48) -> None:
        # the first commit has no buffer, it asks to be configured:
        self.commit(t.surface)
        self.flush()
        self.ack_configure(t.xdg_surface)
        self.request(t.surface, 1, "uii", self.buffer(width, height), 0, 0)
        self.request(t.surface, 2, "iiii", 0, 0, width, height)
        self.commit(t.surface)
        self.flush()

    def draw(self, surface: int, width: int, height: int) -> None:
        self.request(surface, 1, "uii", self.buffer(width, height), 0, 0)
        self.request(surface, 2, "iiii", 0, 0, width, height)
        self.commit(surface)

    def subsurface(self, parent: int, x: int, y: int, width: int, height: int) -> AdHocStruct:
        """ a subsurface with some contents, it is only shown once its parent is committed """
        sub = AdHocStruct()
        sub.surface = self.request(self.globals["wl_compositor"], 0, "n")
        sub.subsurface = self.request(self.globals["wl_subcompositor"], 1, "nuu", sub.surface, parent)
        self.request(sub.subsurface, 1, "ii", x, y)
        self.draw(sub.surface, width, height)
        return sub

    def popup(self, parent: AdHocStruct, width=30, height=20) -> AdHocStruct:
        wm_base = self.globals["xdg_wm_base"]
        positioner = self.request(wm_base, 1, "n")
        self.request(positioner, 1, "ii", width, height)
        self.request(positioner, 2, "iiii", 1, 1, 5, 5)
        p = AdHocStruct()
        p.surface = self.request(self.globals["wl_compositor"], 0, "n")
        p.xdg_surface = self.request(wm_base, 2, "nu", p.surface)
        p.popup = self.request(p.xdg_surface, 2, "nuu", parent.xdg_surface, positioner)
        return p

    def unmap(self, t: AdHocStruct) -> None:
        self.request(t.surface, 1, "uii", 0, 0, 0)
        self.commit(t.surface)
        self.flush()


@unittest.skipUnless(importlib.util.find_spec(COMPOSITOR), "the wayland compositor is not built")
class CompositorTestCase(unittest.TestCase):
    ENV = {
        "XPRA_WAYLAND_GPU": "no",
        "WLR_RENDERER": "pixman",
    }

    def setUp(self):
        # pylint: disable=import-outside-toplevel
        self.runtime_dir = tempfile.TemporaryDirectory(prefix="xpra-wayland-")
        self.addCleanup(self.runtime_dir.cleanup)
        env = patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.runtime_dir.name} | self.ENV)
        env.start()
        self.addCleanup(env.stop)
        from xpra.wayland.server.compositor import WaylandCompositor
        self.compositor = WaylandCompositor()
        self.addCleanup(self.compositor.cleanup)
        self.outputs = []
        self.compositor.connect("new-output", self.outputs.append)
        self.path = os.path.join(self.runtime_dir.name, self.compositor.initialize())
        self.surfaces = []
        self.manager = None
        self.compositor.connect("new-surface", lambda surface, *_args: self.surfaces.append(surface))

    def client(self) -> WireClient:
        client = WireClient(self.compositor, self.path)
        self.addCleanup(client.close)
        return client

    def record(self, surface, event: str) -> list[tuple]:
        events = []
        surface.connect(event, lambda *args: events.append(args))
        return events


class CompositorTest(CompositorTestCase):

    def test_recreate_renderer(self):
        # ie: after a GPU reset
        client = self.client()
        shown, updated = client.toplevel(), client.toplevel()
        for t in (shown, updated):
            client.map(t, 100, 80)
        images = [self.record(surface, "surface-image") for surface in self.surfaces]
        self.assertEqual(len(images), 2)
        for failure in (True, False):
            with self.subTest(failure=failure):
                if failure:
                    with patch.dict(os.environ, {"XPRA_WAYLAND_GPU": "yes", "XPRA_WAYLAND_DRM_DEVICE": "/invalid"}):
                        with self.assertRaises(RuntimeError):
                            self.compositor.recreate_renderer()
                else:
                    self.compositor.recreate_renderer()
                for events in images:
                    events.clear()
                # there is nothing new to show, and the pixels of this one are gone:
                client.commit(shown.surface)
                client.draw(updated.surface, 100, 80)
                client.flush()
                self.assertEqual([len(events) for events in images], [0, 1])
        self.assertEqual(self.outputs[0].resize(800, 600), (800, 600))
        self.compositor.process_events()
        self.compositor.cleanup()
        self.assertRaises(RuntimeError, self.compositor.recreate_renderer)

    def test_decoration_destroyed_before_the_first_commit(self):
        # we can only set the decoration mode once the surface has been committed,
        # by then, the application may have destroyed the decoration object
        client = self.client()
        t = client.toplevel()
        decoration = client.request(client.globals["zxdg_decoration_manager_v1"], 1, "nu", t.toplevel)
        client.flush()
        client.request(decoration, 0)
        client.commit(t.surface)
        client.flush()
        # the surface must still be configured:
        self.assertIn(t.xdg_surface, [event[0] for event in client.events])
        self.assertNotIn(decoration, [event[0] for event in client.events])

    def test_flush_does_not_destroy_the_client_being_dispatched(self):
        # flushing a connection which is broken destroys the client,
        # which is not safe whilst processing one of its requests
        client = self.client()

        def new_surface(_surface, *_args) -> None:
            # the application exits:
            client.close()
            self.compositor.get_display().flush_clients()
            self.compositor.flush()

        self.compositor.connect("new-surface", new_surface)
        # there must be some events to flush:
        client.request(1, 0, "n")
        client.toplevel()
        client.toplevel()
        client.send()
        self.compositor.process_events()
        self.assertEqual(len(self.surfaces), 2)
        # the client must still be destroyed:
        self.compositor.process_events()
        self.assertEqual([surface.wl_surface_ptr for surface in self.surfaces], [0, 0])

    def test_use_after_cleanup(self):
        display = self.compositor.get_display()
        output = self.outputs[0]
        self.assertEqual(output.get_info().get("width"), 1920)
        self.assertIn("1920", output.get_description())
        self.assertGreaterEqual(self.compositor.get_event_loop_fd(), 0)
        self.compositor.cleanup()
        with self.assertRaises(RuntimeError):
            self.compositor.get_event_loop_fd()
        self.assertEqual(output.get_info(), {})
        self.assertNotIn("1920", output.get_description())
        with self.assertRaises(RuntimeError):
            output.resize(1024, 768)
        display.flush_clients()
        self.compositor.flush()

    def test_clipboard_pipe_is_only_closed_once(self):
        # pylint: disable=import-outside-toplevel
        from xpra.wayland.server.clipboard import WaylandClipboard
        helper = WaylandClipboard(lambda *_packet: None, compositor=self.compositor)
        self.addCleanup(helper.cleanup)
        client = self.client()
        manager = client.globals["zwlr_data_control_manager_v1"]
        source = client.request(manager, 0, "n")
        client.request(source, 0, "s", "text/plain")
        device = client.request(manager, 1, "nu", client.globals["wl_seat"])
        client.request(device, 0, "u", source)
        client.flush()
        proxy = helper._clipboard_proxies["CLIPBOARD"]
        self.assertEqual(proxy.targets, ("text/plain", ))
        pipe = os.pipe()
        closed = []
        with patch.object(os, "pipe", return_value=pipe), patch.object(os, "close", side_effect=closed.append):
            proxy.get_contents("text/plain", lambda *_args: None)
        # sending the request closes our end of the pipe:
        with self.assertRaises(OSError):
            os.fstat(pipe[1])
        # so by now this file descriptor may belong to another thread, and we must not close it:
        self.assertEqual(closed, [])

    def test_new_subsurface_after_remapping(self):
        client = self.client()
        t = client.toplevel()
        client.flush()
        subsurfaces = self.record(self.surfaces[0], "new-subsurface")

        def add_subsurface() -> None:
            surface = client.request(client.globals["wl_compositor"], 0, "n")
            client.request(client.globals["wl_subcompositor"], 1, "nuu", surface, t.surface)
            # this takes effect when the parent is committed:
            client.commit(t.surface)
            client.flush()

        client.map(t)
        add_subsurface()
        self.assertEqual(len(subsurfaces), 1)
        client.unmap(t)
        client.map(t)
        add_subsurface()
        self.assertEqual(len(subsurfaces), 2)

    def track_subsurfaces(self) -> dict[int, tuple]:
        """
        Use the real window subsystem to find out what is shown, and where:
        returns the parent window, offset and size of the last image of each subsurface
        """
        # pylint: disable=import-outside-toplevel
        from xpra.wayland.server.subsystem.window import WaylandWindowServer
        shown: dict[int, tuple] = {}

        def make_subsurface_source(wid, parent_wid, x, y, _facade, width, height, *_native):
            def update_geometry(*args) -> None:
                shown[wid] = args[:5]
            update_geometry(parent_wid, x, y, width, height)
            source.subsurface_sources[wid] = Mock(update_geometry=update_geometry)
            return source.subsurface_sources[wid]

        def cleanup_subsurface_source(wid: int) -> None:
            source.subsurface_sources.pop(wid, None)
            shown.pop(wid, None)

        source = Mock(
            subsurface_sources={},
            make_subsurface_source=make_subsurface_source,
            cleanup_subsurface_source=cleanup_subsurface_source,
        )

        server = AdHocStruct()
        server.compositor = self.compositor
        manager = self.manager = WaylandWindowServer(server)
        patcher = patch.multiple(
            WaylandWindowServer, window_sources=lambda _self: (source, ),
            _do_send_new_window_packet=lambda *_args: None, do_add_new_window_common=add_window, _remove_wid=remove_window,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        manager.connect_compositor(self.compositor)
        return shown

    def test_subsurface_drawn_once(self):
        # the application may never draw it again, ie: a logo or a title bar
        shown = self.track_subsurfaces()
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        sub = client.subsurface(t.surface, 5, 6, 16, 8)
        client.flush()
        self.assertEqual(shown, {})
        client.commit(t.surface)
        client.flush()
        self.assertEqual(list(shown.values()), [(self.surfaces[0].wid, 5, 6, 16, 8)])
        client.request(sub.subsurface, 0)
        client.flush()
        self.assertEqual(shown, {})

    def test_nested_subsurfaces(self):
        shown = self.track_subsurfaces()
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        wid = self.surfaces[0].wid
        parent = client.subsurface(t.surface, 5, 6, 16, 8)
        child = client.subsurface(parent.surface, 1, 2, 4, 3)
        client.commit(parent.surface)
        client.commit(t.surface)
        client.flush()
        # the position is relative to the window:
        self.assertEqual(sorted(shown.values()), [(wid, 5, 6, 16, 8), (wid, 6, 8, 4, 3)])
        # from now on, `parent` does not wait for the window to be committed:
        client.request(parent.subsurface, 5)
        client.request(child.subsurface, 1, "ii", 3, 3)
        client.draw(child.surface, 5, 5)
        client.subsurface(parent.surface, 7, 7, 2, 2)
        client.commit(parent.surface)
        client.flush()
        self.assertEqual(sorted(shown.values()), [(wid, 5, 6, 16, 8), (wid, 8, 9, 5, 5), (wid, 12, 13, 2, 2)])
        client.close()
        self.compositor.process_events()
        self.assertEqual(shown, {})

    def test_hidden_subsurfaces(self):
        shown = self.track_subsurfaces()
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        parent = client.subsurface(t.surface, 5, 6, 16, 8)
        child = client.subsurface(parent.surface, 1, 2, 4, 3)
        client.commit(parent.surface)
        client.commit(t.surface)
        client.flush()
        both = dict(shown)
        self.assertEqual(len(both), 2)

        def hide(surface: int) -> None:
            client.request(surface, 1, "uii", 0, 0, 0)
            client.commit(surface)

        def commit() -> dict:
            client.commit(t.surface)
            client.flush()
            return shown
        # this also hides the child, which must be captured again even if it is not drawn again:
        hide(parent.surface)
        self.assertEqual(commit(), {})
        client.draw(parent.surface, 16, 8)
        self.assertEqual(commit(), both)
        hide(child.surface)
        client.commit(parent.surface)
        self.assertEqual([info[1:] for info in commit().values()], [(5, 6, 16, 8)])

    def test_nested_subsurface_without_contents(self):
        # the application creates all its surfaces first, and only draws them later:
        shown = self.track_subsurfaces()
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)

        def empty_subsurface(parent: int, x: int, y: int) -> int:
            surface = client.request(client.globals["wl_compositor"], 0, "n")
            subsurface = client.request(client.globals["wl_subcompositor"], 1, "nuu", surface, parent)
            client.request(subsurface, 1, "ii", x, y)
            client.request(subsurface, 5)
            return surface

        parent = empty_subsurface(t.surface, 5, 6)
        child = empty_subsurface(parent, 1, 2)
        client.commit(parent)
        client.commit(t.surface)
        client.flush()
        self.assertEqual(shown, {})
        client.draw(parent, 16, 8)
        client.flush()
        # this one is drawn on its own, none of its parents are committed again:
        client.draw(child, 4, 3)
        client.flush()
        wid = self.surfaces[0].wid
        self.assertEqual(sorted(shown.values()), [(wid, 5, 6, 16, 8), (wid, 6, 8, 4, 3)])

    def test_popup_subsurface(self):
        shown = self.track_subsurfaces()
        popups = []
        self.compositor.connect("new-popup", lambda _parent_wid, popup, *_args: popups.append(popup))
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        p = client.popup(t)
        client.flush()
        client.map(p, 30, 20)
        client.subsurface(p.surface, 5, 6, 16, 8)
        client.commit(p.surface)
        client.flush()
        self.assertEqual(list(shown.values()), [(popups[0].wid, 5, 6, 16, 8)])

    def test_popup_damage(self):
        popups = []
        self.compositor.connect("new-popup", lambda _parent_wid, popup, *_args: popups.append(popup))
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        p = client.popup(t)
        client.flush()
        commits = self.record(popups[0], "commit")
        images = self.record(popups[0], "surface-image")

        def commit() -> tuple:
            """ returns the size, the damage and the size of the new image - if there is one """
            commits.clear()
            images.clear()
            client.commit(p.surface)
            client.flush()
            size, rects = commits[-1][-2:]
            return size, rects, tuple((image.get_width(), image.get_height()) for _wid, image, _area in images)

        def damage(*rect) -> None:
            client.request(p.surface, 2, "iiii", *rect)

        def geometry(*rect) -> None:
            client.request(p.xdg_surface, 3, "iiii", *rect)
        client.map(p, 30, 20)
        full = ((0, 0, 30, 20), )
        self.assertEqual(commits[-1][-2:], ((30, 20), full))
        # nothing to capture or to send:
        self.assertEqual(commit(), ((30, 20), (), ()))
        damage(5, 6, 7, 8)
        self.assertEqual(commit(), ((30, 20), ((5, 6, 7, 8), ), ((30, 20), )))
        # hide the shadows, this does not damage the surface:
        geometry(2, 3, 20, 10)
        self.assertEqual(commit(), ((20, 10), ((0, 0, 20, 10), ), ((20, 10), )))
        self.assertEqual(commit(), ((20, 10), (), ()))
        # same size, but showing something else:
        geometry(4, 3, 20, 10)
        self.assertEqual(commit(), ((20, 10), ((0, 0, 20, 10), ), ((20, 10), )))
        damage(0, 0, 30, 5)
        self.assertEqual(commit(), ((20, 10), ((0, 0, 20, 2), ), ((20, 10), )))
        # only the shadows:
        damage(0, 0, 30, 3)
        self.assertEqual(commit(), ((20, 10), (), ()))
        # a new buffer without any damage, but with a different size:
        geometry(0, 0, 40, 40)
        client.request(p.surface, 1, "uii", client.buffer(40, 40), 0, 0)
        self.assertEqual(commit(), ((40, 40), ((0, 0, 40, 40), ), ((40, 40), )))
        # it is shown again in full after being hidden:
        client.unmap(p)
        client.map(p, 40, 40)
        self.assertEqual(commits[-1][-2:], ((40, 40), ((0, 0, 40, 40), )))

    def test_popup_frame_callbacks(self):
        # pylint: disable=import-outside-toplevel
        from xpra.wayland.server.models import frame
        from xpra.os_util import gi_import
        context = gi_import("GLib").MainContext.default()
        timeout = patch.object(frame, "FRAME_TIMEOUT", 20)
        timeout.start()
        self.addCleanup(timeout.stop)
        self.track_subsurfaces()
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        p = client.popup(t)
        client.flush()
        client.map(p, 30, 20)

        def answered(commit) -> bool:
            callback = client.request(p.surface, 3, "n")
            commit()
            client.flush()
            deadline = monotonic() + 5
            while monotonic() < deadline:
                context.iteration(False)
                client.read()
                if any(event[0] == callback for event in client.events):
                    return True
                sleep(0.001)
            return False

        # there are no clients to send the pixels to:
        self.assertTrue(answered(lambda: client.draw(p.surface, 30, 20)))
        self.assertTrue(answered(lambda: client.commit(p.surface)))
        # there are no pixels to capture if everything it shows is in a subsurface:
        client.subsurface(p.surface, 40, 0, 30, 20)
        client.request(p.xdg_surface, 3, "iiii", 40, 0, 30, 20)
        self.assertTrue(answered(lambda: client.draw(p.surface, 30, 20)))

    def test_shm_pool_changes(self):
        # the pixels are read from the memory of the application,
        # which can move it or truncate it at any time
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        images = self.record(self.surfaces[0], "surface-image")
        size = 64 * 48 * 4
        fd = os.memfd_create("buffer")
        self.addCleanup(os.close, fd)
        os.write(fd, b"\x55" * size * 64)
        pool = client.request(client.globals["wl_shm"], 0, "nu", size)
        client.flush([fd])
        buffer = client.request(pool, 0, "niiiiu", 0, 64, 48, 64 * 4, 0)

        def capture() -> set[int]:
            images.clear()
            client.request(t.surface, 1, "uii", buffer, 0, 0)
            client.request(t.surface, 2, "iiii", 0, 0, 64, 48)
            client.commit(t.surface)
            client.flush()
            return set(bytes(images[-1][1].get_pixels()))
        self.assertEqual(capture(), {0x55})
        client.request(pool, 2, "i", size * 64)
        client.flush()
        images.clear()
        # the same buffer, without attaching it again:
        client.request(t.surface, 2, "iiii", 0, 0, 64, 48)
        client.commit(t.surface)
        client.flush()
        self.assertEqual(set(bytes(images[-1][1].get_pixels())), {0x55})
        self.assertEqual(capture(), {0x55})
        os.ftruncate(fd, 0)
        # wlroots replaces the missing memory with zeroes:
        self.assertEqual(capture(), {0})

    def test_subsurface_position_is_relative_to_the_window(self):
        # the window geometry excludes the shadows, and so does the image we send
        shown = self.track_subsurfaces()
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.request(t.xdg_surface, 3, "iiii", 10, 12, 40, 30)
        client.map(t)
        client.subsurface(t.surface, 15, 18, 16, 8)
        client.commit(t.surface)
        client.flush()
        self.assertEqual(list(shown.values()), [(self.surfaces[0].wid, 5, 6, 16, 8)])

    def test_scaled_surface(self):
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        surface = self.surfaces[0]
        self.assertFalse(surface.is_scaled())
        viewport = client.request(client.globals["wp_viewporter"], 1, "nu", t.surface)
        client.request(viewport, 2, "ii", 128, 96)
        client.commit(t.surface)
        client.flush()
        self.assertTrue(surface.is_scaled())
        client.request(viewport, 0)
        client.commit(t.surface)
        client.flush()
        self.assertFalse(surface.is_scaled())
        client.close()
        self.compositor.process_events()
        self.assertFalse(surface.is_scaled())

    def test_window_size_limit(self):
        # `wp_viewport` can request any size
        # pylint: disable=import-outside-toplevel
        from xpra.wayland.server.wayland_surface import MAX_SURFACE_SIZE
        huge = 2**31 - 1
        popups = []
        self.compositor.connect("new-popup", lambda _parent_wid, popup, *_args: popups.append(popup))
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        p = client.popup(t)
        client.flush()
        client.map(p, 30, 20)
        surface = self.surfaces[0]
        window_commits = self.record(surface, "commit")
        popup_commits = self.record(popups[0], "commit")
        sub = client.subsurface(t.surface, 5, 6, 16, 8)
        client.request(sub.subsurface, 5)
        for s in (sub.surface, p.surface, t.surface):
            viewport = client.request(client.globals["wp_viewporter"], 1, "nu", s)
            client.request(viewport, 2, "ii", huge, 100)
            client.commit(s)
        client.flush()
        size = (MAX_SURFACE_SIZE, 100)
        self.assertEqual(popup_commits[-1][3:5], (size, ((0, 0) + size, )))
        # the window includes the subsurface, which is 6 pixels lower:
        window_size = (MAX_SURFACE_SIZE, 106)
        self.assertEqual(window_commits[-1][2:4], (window_size, ((0, 0) + window_size, )))
        self.assertEqual([info[3:] for info in window_commits[-1][4]], [size + (16, 8, False)])
        self.assertEqual(surface.get_size(), size)

    def test_pointer_leaves_destroyed_windows(self):
        # the application can keep the surface, or a new one may use the same address
        self.track_subsurfaces()
        manager = self.manager
        pointer = self.compositor.get_pointer_device()
        self.addCleanup(pointer.cleanup)
        manager.server.subsystems = {"pointer": Mock(pointer_device=pointer)}
        client = self.client()
        wl_pointer = client.request(client.globals["wl_seat"], 0, "n")
        t = client.toplevel()
        client.flush()
        client.map(t)
        surface = self.surfaces[0]

        def lock() -> list:
            constraint = client.request(client.globals["zwp_pointer_constraints_v1"], 1, "nuuuu",
                                        t.surface, wl_pointer, 0, 1)
            client.commit(t.surface)
            client.flush()
            events = [opcode for obj, opcode, _data in client.events if obj == constraint]
            client.request(constraint, 0)
            client.flush()
            return events
        self.assertTrue(pointer.enter_surface(surface.xdg_surface_ptr, 5, 5))
        manager.pointer_focus = surface.wid
        self.assertEqual(lock(), [0])
        client.request(t.toplevel, 0)
        client.request(t.xdg_surface, 0)
        client.flush()
        self.assertEqual(manager.pointer_focus, 0)
        self.assertEqual([opcode for obj, opcode, _data in client.events if obj == wl_pointer][:2], [0, 1])
        self.assertEqual(lock(), [])

    def pointer_client(self) -> tuple:
        """ a client with a pointer, and a function which returns the names of its new pointer events """
        pointer = self.compositor.get_pointer_device()
        self.addCleanup(pointer.cleanup)
        client = self.client()
        wl_pointer = client.request(client.globals["wl_seat"], 0, "n")
        client.flush()

        def events() -> list[tuple]:
            client.flush()
            found = []
            for obj, opcode, data in client.events:
                if obj != wl_pointer:
                    continue
                if opcode == 0:
                    _serial, surface, x, y = struct.unpack("=IIii", data)
                    found.append(("enter", surface, x / 256, y / 256))
                elif opcode == 1:
                    found.append(("leave", struct.unpack("=II", data)[1]))
                elif opcode == 2:
                    _time, x, y = struct.unpack("=Iii", data)
                    found.append(("motion", x / 256, y / 256))
                elif opcode == 3:
                    found.append(("button", struct.unpack("=IIII", data)[3]))
            client.events.clear()
            return found
        return pointer, client, wl_pointer, events

    def test_pointer_enters_subsurfaces(self):
        # the window starts above its surface, with a title bar which has a button
        pointer, client, _wl_pointer, events = self.pointer_client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        title = client.subsurface(t.surface, 0, -10, 64, 10)
        close = client.subsurface(title.surface, 50, 2, 8, 6)
        client.commit(title.surface)
        client.draw(t.surface, 64, 48)
        client.flush()
        client.events.clear()
        window = self.surfaces[0].xdg_surface_ptr
        self.assertTrue(pointer.enter_surface(window, 5, 15))
        self.assertEqual(events(), [("enter", t.surface, 5, 5)])
        pointer.move_pointer(6, 4, {})
        self.assertEqual(events(), [("leave", t.surface), ("enter", title.surface, 6, 4)])
        pointer.move_pointer(7, 4, {})
        self.assertEqual(events(), [("motion", 7, 4)])
        pointer.move_pointer(52, 5, {})
        self.assertEqual(events(), [("leave", title.surface), ("enter", close.surface, 2, 3)])
        # the events are sent to the same surface until all the buttons are released:
        pointer.click(1, True, {})
        pointer.move_pointer(40, 30, {})
        pointer.click(3, True, {})
        pointer.click(1, False, {})
        pointer.move_pointer(-5, 31, {})
        pointer.click(3, False, {})
        self.assertEqual(events(), [("button", 1), ("motion", -10, 28), ("button", 1), ("button", 0),
                                    ("motion", -55, 29), ("button", 0)])
        pointer.move_pointer(40, 30, {})
        self.assertEqual(events(), [("leave", close.surface), ("enter", t.surface, 40, 20)])
        # directly into a subsurface:
        pointer.leave_surface()
        self.assertTrue(pointer.enter_surface(window, 52, 5))
        self.assertEqual(events(), [("leave", t.surface), ("enter", close.surface, 2, 3)])
        # the button is destroyed or hidden whilst it is pressed:
        pointer.click(1, True, {})
        client.request(close.subsurface, 0)
        client.request(close.surface, 0)
        client.flush()
        pointer.move_pointer(52, 6, {})
        self.assertEqual(events()[-1], ("enter", title.surface, 52, 6))
        client.request(title.surface, 1, "uii", 0, 0, 0)
        client.commit(title.surface)
        client.commit(t.surface)
        client.flush()
        pointer.move_pointer(52, 7, {})
        # (leaving the surface has already released the button)
        pointer.click(1, False, {})
        self.assertEqual(events(), [("leave", title.surface), ("enter", t.surface, 52, 7)])

    def test_pointer_input_region(self):
        # most subsurfaces do not want any input, ie: video players
        pointer, client, _wl_pointer, events = self.pointer_client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        sub = client.subsurface(t.surface, 0, 0, 64, 48)
        region = client.request(client.globals["wl_compositor"], 1, "n")
        client.request(region, 1, "iiii", 0, 0, 10, 10)
        client.request(sub.surface, 5, "u", region)
        client.commit(sub.surface)
        client.commit(t.surface)
        client.flush()
        client.events.clear()
        self.assertTrue(pointer.enter_surface(self.surfaces[0].xdg_surface_ptr, 20, 20))
        pointer.move_pointer(5, 5, {})
        pointer.move_pointer(20, 21, {})
        self.assertEqual(events(), [
            ("enter", t.surface, 20, 20), ("leave", t.surface),
            ("enter", sub.surface, 5, 5), ("leave", sub.surface),
            ("enter", t.surface, 20, 21),
        ])
        # nothing accepts any input, we send it to the window:
        client.request(region, 2, "iiii", 0, 0, 10, 10)
        for surface in (sub.surface, t.surface):
            client.request(surface, 5, "u", region)
            client.commit(surface)
        client.flush()
        pointer.move_pointer(5, 6, {})
        self.assertEqual(events(), [("motion", 5, 6)])

    def test_pointer_follows_the_window_geometry(self):
        pointer, client, _wl_pointer, events = self.pointer_client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        client.events.clear()
        self.assertTrue(pointer.enter_surface(self.surfaces[0].xdg_surface_ptr, 5, 5))
        # ie: the shadows are removed or added
        client.request(t.xdg_surface, 3, "iiii", 10, 8, 40, 30)
        client.commit(t.surface)
        client.flush()
        pointer.move_pointer(6, 6, {})
        self.assertEqual(events(), [("enter", t.surface, 5, 5), ("motion", 16, 14)])

    def test_pointer_constraints_with_subsurfaces(self):
        pointer, client, wl_pointer, events = self.pointer_client()
        constraints = client.globals["zwp_pointer_constraints_v1"]
        t = client.toplevel()
        client.flush()
        client.map(t)
        title = client.subsurface(t.surface, 0, -10, 64, 10)
        client.draw(t.surface, 64, 48)
        client.flush()
        client.events.clear()

        def constrain(opcode: int, surface: int) -> int:
            return client.request(constraints, opcode, "nuuuu", surface, wl_pointer, 0, 2)

        def constraint_events(constraint: int) -> list[int]:
            client.flush()
            return [opcode for obj, opcode, _data in client.events if obj == constraint]
        self.assertTrue(pointer.enter_surface(self.surfaces[0].xdg_surface_ptr, 5, 5))
        # the pointer is not over the main surface:
        confined = constrain(2, t.surface)
        self.assertEqual(constraint_events(confined), [])
        pointer.move_pointer(5, 15, {})
        self.assertEqual(constraint_events(confined), [0])
        self.assertEqual(events(), [("enter", title.surface, 5, 5), ("leave", title.surface), ("enter", t.surface, 5, 5)])
        # and now it cannot leave it:
        pointer.move_pointer(70, 2, {})
        self.assertEqual(events(), [("motion", 63, 0)])
        self.assertEqual(pointer.get_position(), (63, 10))
        pointer.move_pointer(10, 100, {})
        self.assertEqual(events(), [("motion", 10, 47)])
        client.request(confined, 0)
        # lock it to the subsurface:
        locked = constrain(1, title.surface)
        client.flush()
        self.assertEqual(constraint_events(locked), [])
        pointer.move_pointer(5, 6, {})
        self.assertEqual(constraint_events(locked), [0])
        self.assertEqual(events(), [("leave", t.surface), ("enter", title.surface, 5, 6)])
        pointer.move_pointer(5, 30, {})
        self.assertEqual(events(), [])
        pointer.leave_surface()
        self.assertEqual(constraint_events(locked), [1])
        # a new surface can use the same address as the subsurface which had the pointer:
        client.request(locked, 0)
        self.assertTrue(pointer.enter_surface(self.surfaces[0].xdg_surface_ptr, 5, 5))
        client.request(title.subsurface, 0)
        client.request(title.surface, 0)
        client.flush()
        title = client.subsurface(t.surface, 0, -10, 64, 10)
        locked = constrain(1, title.surface)
        client.commit(t.surface)
        self.assertEqual(constraint_events(locked), [])

    def test_pointer_is_not_sent_to_destroyed_windows(self):
        # even if the window subsystem does not tell us
        pointer, client, _wl_pointer, events = self.pointer_client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        client.events.clear()
        self.assertTrue(pointer.enter_surface(self.surfaces[0].xdg_surface_ptr, 5, 5))
        client.request(t.toplevel, 0)
        client.request(t.xdg_surface, 0)
        client.flush()
        pointer.move_pointer(6, 6, {})
        self.assertEqual(events(), [("enter", t.surface, 5, 5), ("leave", t.surface)])

    def test_buffer_transform(self):
        # from the protocol: 1 to 3 are rotated counter-clockwise by 90, 180 or 270 degrees,
        # 4 to 7 are flipped around a vertical axis first - this has already been done to the buffer
        def apply(rows: list, transform: int) -> list:
            if transform >= 4:
                rows = [row[::-1] for row in rows]
            for _ in range(transform % 4):
                rows = [list(row) for row in zip(*rows)][::-1]
            return rows

        def crop(rows: list, x: int, y: int, w: int, h: int) -> list:
            return [row[x:x + w] for row in rows[y:y + h]]
        picture = [[0xff000000 | y << 8 | x for x in range(12)] for y in range(7)]
        client = self.client()
        images = []

        def attach(surface: int, rows: list, damage: tuple[int, int, int, int]) -> None:
            fd = os.memfd_create("buffer")
            try:
                os.write(fd, b"".join(struct.pack("=%iI" % len(row), *row) for row in rows))
                pool = client.request(client.globals["wl_shm"], 0, "nu", len(rows) * len(rows[0]) * 4)
                client.flush([fd])
            finally:
                os.close(fd)
            stride = len(rows[0]) * 4
            client.request(surface, 1, "uii", client.request(pool, 0, "niiiiu", 0, len(rows[0]), len(rows), stride, 0), 0, 0)
            client.request(surface, 2, "iiii", *damage)
            client.commit(surface)
            client.flush()

        def get_rows() -> list:
            image = images.pop()
            stride = image.get_rowstride()
            data = bytes(image.get_plane(0))
            self.assertEqual(len(data), stride * image.get_height())
            return [list(struct.unpack_from("=%iI" % image.get_width(), data, y * stride)) for y in range(image.get_height())]

        for transform in range(8):
            with self.subTest(transform=transform):
                t = client.toplevel()
                client.commit(t.surface)
                client.flush()
                client.ack_configure(t.xdg_surface)
                surface = self.surfaces[-1]
                surface.connect("surface-image", lambda _wid, image, _area: images.append(image))
                commits = self.record(surface, "commit")
                client.request(t.surface, 7, "i", transform)
                attach(t.surface, apply(picture, transform), (0, 0, 12, 7))
                self.assertEqual(surface.get_size(), (12, 7))
                self.assertFalse(surface.is_scaled())
                self.assertEqual(get_rows(), picture)
                # the damage uses the same orientation as the surface:
                attach(t.surface, apply(picture, transform), (3, 1, 5, 2))
                self.assertEqual(commits[-1][2:4], ((12, 7), ((3, 1, 5, 2), )))
                self.assertEqual(get_rows(), picture)
                # with a window which is smaller than its surface:
                client.request(t.xdg_surface, 3, "iiii", 2, 1, 9, 4)
                attach(t.surface, apply(picture, transform), (3, 1, 5, 2))
                self.assertEqual(get_rows(), crop(picture, 2, 1, 9, 4))
                attach(t.surface, apply(picture, transform), (3, 2, 5, 1))
                self.assertEqual(commits[-1][2:4], ((9, 4), ((1, 1, 5, 1), )))
                self.assertEqual(get_rows(), crop(picture, 2, 1, 9, 4))
                # and only showing part of the buffer:
                viewport = client.request(client.globals["wp_viewporter"], 1, "nu", t.surface)
                client.request(viewport, 1, "iiii", 1 * 256, 2 * 256, 11 * 256, 5 * 256)
                attach(t.surface, apply(picture, transform), (0, 0, 11, 5))
                self.assertFalse(surface.is_scaled())
                self.assertEqual(get_rows(), crop(picture, 3, 3, 9, 4))
                # subsurfaces:
                sub_images = []
                surface.connect("new-subsurface", lambda _wid, sub, *_args: sub.connect(
                    "subsurface-image", lambda _wid, image, *args: sub_images.append((image, args))))
                sub = client.subsurface(t.surface, 0, 0, 1, 1)
                client.request(sub.subsurface, 5)
                client.commit(t.surface)
                client.flush()
                client.request(sub.surface, 7, "i", transform)
                attach(sub.surface, apply(picture, transform), (0, 0, 12, 7))
                image, sizes = sub_images[-1]
                self.assertEqual(sizes, (12, 7, 12, 7))
                images.append(image)
                self.assertEqual(get_rows(), picture)
                # the pixels must be captured again when only the transform changes:
                client.request(viewport, 0)
                client.request(t.xdg_surface, 3, "iiii", 0, 0, 12, 7)
                attach(t.surface, apply(picture, transform), (0, 0, 12, 7))
                images.clear()
                client.request(t.surface, 7, "i", (transform + 2) % 4 + transform // 4 * 4)
                client.commit(t.surface)
                client.flush()
                self.assertEqual(commits[-1][2:4], ((12, 7), ((0, 0, 12, 7), )))
                self.assertEqual(get_rows(), [row[::-1] for row in picture[::-1]])

    def test_subsurface_stacking(self):
        client = self.client()
        t = client.toplevel()
        client.flush()
        commits = self.record(self.surfaces[0], "commit")
        client.map(t)
        a, b, c = (client.subsurface(t.surface, x, 0, 8, 8) for x in range(3))
        nested = client.subsurface(b.surface, 10, 0, 8, 8)
        client.commit(b.surface)

        def stack() -> list[tuple]:
            client.commit(t.surface)
            client.flush()
            return [(info[1], info[7]) for info in commits[-1][4]]
        self.assertEqual(stack(), [(0, False), (1, False), (11, False), (2, False)])
        client.request(b.subsurface, 3, "u", t.surface)
        self.assertEqual(stack(), [(1, True), (11, True), (0, False), (2, False)])
        client.request(nested.subsurface, 3, "u", b.surface)
        client.commit(b.surface)
        client.request(a.subsurface, 3, "u", b.surface)
        self.assertEqual(stack(), [(0, True), (11, True), (1, True), (2, False)])
        for sub in (a, b, c):
            client.request(sub.subsurface, 2, "u", t.surface)
        self.assertEqual(stack(), [(2, False), (11, False), (1, False), (0, False)])

    def test_pointer_after_cleanup(self):
        pointer = self.compositor.get_pointer_device()
        pointer.cleanup()
        self.assertEqual(pointer.get_position(), (0, 0))
        self.assertFalse(pointer.enter_surface(0, 1, 1))
        pointer.move_pointer(1, 1, {})
        pointer.click(1, True, {})
        pointer.click(4, True, {})
        pointer.wheel_motion(4, 1)
        pointer.leave_surface()

    def test_output_size_limit(self):
        # the output has a buffer, so its size has to be limited, ie: 4GB for 32767x32767
        output = self.outputs[0]
        self.assertEqual(output.resize(7680, 4320), (7680, 4320))
        for size in ((32767, 32767), (8193, 8192), (2**31 - 1, 2**31 - 1)):
            with self.assertRaises(ValueError):
                output.resize(*size)
        self.assertEqual(output.get_info().get("width"), 7680)

    def test_parent(self):
        client = self.client()
        parent = client.toplevel()
        child = client.toplevel()
        client.flush()
        client.map(parent)
        parents = self.record(self.surfaces[1], "set-parent")
        client.request(child.toplevel, 1, "u", parent.toplevel)
        client.flush()
        self.assertEqual(parents, [(self.surfaces[1].wid, self.surfaces[0].wid)])

    def test_close(self):
        popups = []
        self.compositor.connect("new-popup", lambda _parent_wid, popup, *_args: popups.append(popup))
        client = self.client()
        t = client.toplevel()
        client.map(t)
        client.commit(client.popup(t).surface)
        client.flush()

        def close(surface) -> int:
            client.events = []
            surface.close()
            client.flush()
            return len([event for event in client.events if event[:2] == (t.toplevel, 1)])

        self.assertEqual(close(self.surfaces[0]), 1)
        # the popups are controlled by the application:
        self.assertEqual(close(popups[0]), 0)
        client.close()
        self.compositor.process_events()
        self.surfaces[0].close()

    def test_configure_uninitialized_surface(self):
        # the clients can resize or focus a window at any time,
        # including when the application has not committed it yet, or once it is hidden:
        # wlroots aborts if we try to configure those
        client = self.client()
        t = client.toplevel()
        client.flush()
        surface = self.surfaces[0]

        def configure() -> int:
            client.events = []
            surface.resize(300, 200)
            surface.focus(True)
            surface.focus(False)
            client.flush()
            return len([event for event in client.events if event[0] == t.toplevel])

        self.assertEqual(configure(), 0)
        client.map(t)
        self.assertGreater(configure(), 0)
        client.unmap(t)
        self.assertEqual(configure(), 0)
        client.map(t)
        self.assertGreater(configure(), 0)

    def test_destroy_callback_error(self):
        # an error in a callback must not prevent us from forgetting the surface,
        # which is about to be freed
        # pylint: disable=import-outside-toplevel
        from xpra.wayland.server import wayland_surface
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        surface = self.surfaces[0]

        def fail(*_args) -> None:
            raise RuntimeError("test error")

        surface.connect("destroy", fail)
        destroyed = self.record(surface, "destroy")
        with silence_error(wayland_surface):
            client.close()
            self.compositor.process_events()
        self.assertEqual(surface.wl_surface_ptr, 0)
        self.assertEqual(surface.xdg_surface_ptr, 0)
        self.assertNotIn(surface, wayland_surface.surfaces.values())
        # the other callbacks must still be called:
        self.assertEqual(destroyed, [(surface.wid, )])
        surface.frame_done()

    def test_reuse_xdg_surface(self):
        # an application can destroy its toplevel and create another one from the same `xdg_surface`,
        # the first window must go away
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t)
        first = self.surfaces[0]
        destroyed = self.record(first, "destroy")
        client.request(t.toplevel, 0)
        client.flush()
        self.assertEqual(destroyed, [(first.wid, )])
        self.assertEqual(first.xdg_surface_ptr, 0)
        t.toplevel = client.request(t.xdg_surface, 1, "n")
        client.request(t.surface, 1, "uii", 0, 0, 0)
        client.flush()
        second = self.surfaces[1]
        commits = [self.record(surface, "commit") for surface in (first, second)]
        client.events = []
        client.map(t)
        self.assertEqual(commits[0], [])
        self.assertTrue(commits[1][-1][1])
        client.request(t.toplevel, 0)
        client.request(t.xdg_surface, 0)
        client.flush()
        self.assertEqual(second.xdg_surface_ptr, 0)

    def test_damage_is_relative_to_the_window(self):
        # with client side decorations, the window starts inside the buffer, after the shadows
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t, 64, 48)
        surface = self.surfaces[0]
        commits = self.record(surface, "commit")
        images = self.record(surface, "surface-image")
        client.request(t.xdg_surface, 3, "iiii", 10, 12, 40, 30)

        def damage(*rect) -> list:
            client.request(t.surface, 1, "uii", client.buffer(64, 48), 0, 0)
            client.request(t.surface, 2, "iiii", *rect)
            client.commit(t.surface)
            client.flush()
            return list(commits[-1][3])

        # the geometry has changed:
        self.assertEqual(damage(20, 20, 5, 6), [(0, 0, 40, 30)])
        self.assertEqual(damage(20, 20, 5, 6), [(10, 8, 5, 6)])
        self.assertEqual(commits[-1][2], (40, 30))
        self.assertEqual((images[-1][1].get_width(), images[-1][1].get_height()), (40, 30))
        # clipped to the window:
        self.assertEqual(damage(0, 0, 64, 48), [(0, 0, 40, 30)])
        # just the shadows:
        self.assertEqual(damage(0, 0, 64, 5), [])

    def test_window_geometry_changes(self):
        # wlroots does not damage the surface when only the geometry changes
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t, 64, 48)
        surface = self.surfaces[0]
        commits = self.record(surface, "commit")
        images = self.record(surface, "surface-image")

        def geometry(*rect) -> tuple:
            images.clear()
            client.request(t.xdg_surface, 3, "iiii", *rect)
            client.commit(t.surface)
            client.flush()
            return commits[-1][2], tuple(commits[-1][3]), len(images)
        self.assertEqual(geometry(0, 0, 64, 48), ((64, 48), (), 0))
        self.assertEqual(geometry(10, 12, 40, 30), ((40, 30), ((0, 0, 40, 30), ), 1))
        # same size, but showing something else:
        self.assertEqual(geometry(2, 3, 40, 30), ((40, 30), ((0, 0, 40, 30), ), 1))
        self.assertEqual(geometry(2, 3, 40, 30), ((40, 30), (), 0))
        # the pixels are sent again when the window is shown again:
        client.unmap(t)
        images.clear()
        client.map(t, 64, 48)
        self.assertEqual((commits[-1][2], len(images)), ((40, 30), 1))
        self.assertEqual(tuple(commits[-1][3]), ((0, 0, 40, 30), ))

    def test_window_geometry_includes_subsurfaces(self):
        # without a geometry, the window includes all its subsurfaces, so it can be larger than its surface
        client = self.client()
        t = client.toplevel()
        client.flush()
        client.map(t, 64, 48)
        surface = self.surfaces[0]
        commits = self.record(surface, "commit")
        images = self.record(surface, "surface-image")
        # a title bar, and something on the right hand side:
        for x, y, w, h in ((0, -10, 64, 10), (60, 20, 24, 16)):
            client.subsurface(t.surface, x, y, w, h)
        client.draw(t.surface, 64, 48)
        client.flush()
        self.assertEqual(commits[-1][2], (84, 58))
        self.assertEqual(tuple(commits[-1][3]), ((0, 0, 84, 58), ))
        _wid, image, area = images[-1]
        self.assertEqual(area, (0, 10, 64, 48))
        self.assertEqual((image.get_target_x(), image.get_target_y(), image.get_width(), image.get_height()), area)
        # the damage uses the coordinates of the window:
        client.request(t.surface, 1, "uii", client.buffer(64, 48), 0, 0)
        client.request(t.surface, 2, "iiii", 5, 6, 7, 8)
        client.commit(t.surface)
        client.flush()
        self.assertEqual(tuple(commits[-1][3]), ((5, 16, 7, 8), ))

    def test_clipboard_after_cleanup(self):
        # the clipboard's own sources are freed with the compositor
        # pylint: disable=import-outside-toplevel
        from xpra.wayland.server.clipboard import WaylandClipboard
        helper = WaylandClipboard(lambda *_packet: None, compositor=self.compositor,
                                  **{"can-send": True, "can-receive": True})
        self.addCleanup(helper.cleanup)
        helper.enable_selections(("CLIPBOARD", "PRIMARY"))
        proxies = tuple(helper._clipboard_proxies.values())
        for proxy in proxies:
            proxy.got_token(("text/plain", ), {"text/plain": ("text/plain", 8, b"data")})
            self.assertNotEqual(proxy.local_source_ptr, 0)
        self.compositor.cleanup()
        for proxy in proxies:
            self.assertEqual(proxy.selection_api.source_targets(proxy.local_source_ptr), ())
            rfd, wfd = os.pipe()
            self.addCleanup(os.close, rfd)
            proxy.selection_api.send_source(proxy.local_source_ptr, "text/html", wfd)
            with self.assertRaises(OSError):
                os.fstat(wfd)


class VideoMemory:
    """ a buffer which any GPU can use: linear, one byte per pixel """

    def __init__(self, width: int, height: int):
        self.fd = os.open(RENDER_NODE, os.O_RDWR | os.O_CLOEXEC)
        self.gbm = gbm = ctypes.CDLL("libgbm.so.1")
        self.size = width, height
        pointer, u32 = ctypes.c_void_p, ctypes.c_uint32
        for function, restype, argtypes in (
            (gbm.gbm_create_device, pointer, [ctypes.c_int]),
            (gbm.gbm_bo_create, pointer, [pointer, u32, u32, u32, u32]),
            (gbm.gbm_bo_get_stride, u32, [pointer]),
            (gbm.gbm_bo_get_fd, ctypes.c_int, [pointer]),
            (gbm.gbm_bo_map, pointer, [pointer, u32, u32, u32, u32, u32,
                                       ctypes.POINTER(u32), ctypes.POINTER(pointer)]),
            (gbm.gbm_bo_unmap, None, [pointer, pointer]),
            (gbm.gbm_bo_destroy, None, [pointer]),
            (gbm.gbm_device_destroy, None, [pointer]),
        ):
            function.restype = restype
            function.argtypes = argtypes
        self.device = gbm.gbm_create_device(self.fd)
        self.bo = gbm.gbm_bo_create(self.device, width, height, int.from_bytes(b"R8  ", "little"), 1 << 4)
        self.stride = gbm.gbm_bo_get_stride(self.bo)

    def write(self, rows: list[bytes]) -> None:
        stride, handle = ctypes.c_uint32(), ctypes.c_void_p()
        data = self.gbm.gbm_bo_map(self.bo, 0, 0, *self.size, 2, ctypes.byref(stride), ctypes.byref(handle))
        for i, row in enumerate(rows):
            ctypes.memmove(data + i * stride.value, row, len(row))
        self.gbm.gbm_bo_unmap(self.bo, handle)

    def close(self) -> None:
        self.gbm.gbm_bo_destroy(self.bo)
        self.gbm.gbm_device_destroy(self.device)
        os.close(self.fd)


def has_gpu() -> bool:
    try:
        ctypes.CDLL("libgbm.so.1")
    except OSError:
        return False
    return os.access(RENDER_NODE, os.R_OK | os.W_OK)


@unittest.skipUnless(has_gpu(), "no GPU")
class GPUCompositorTest(CompositorTestCase):
    ENV = {
        "XPRA_WAYLAND_GPU": "yes",
        "XPRA_WAYLAND_DRM_DEVICE": RENDER_NODE,
        "WLR_RENDERER": "gles2",
    }

    def nv12_buffer(self, client: WireClient, width: int, height: int) -> int:
        """ dark on the left, bright on the right """
        memory = VideoMemory(width, height * 3 // 2)
        self.addCleanup(memory.close)
        luma = b"\x10" * (width // 2) + b"\xeb" * (width // 2)
        memory.write([luma] * height + [b"\x80" * width] * (height // 2))
        params = client.request(client.globals["zwp_linux_dmabuf_v1"], 1, "n")
        fds = []
        for plane, offset in enumerate((0, memory.stride * height)):
            fds.append(memory.gbm.gbm_bo_get_fd(memory.bo))
            client.request(params, 1, "uuuuu", plane, offset, memory.stride, 0, 0)
        buffer = client.request(params, 3, "niiuu", width, height, int.from_bytes(b"NV12", "little"), 0)
        client.flush(fds)
        for fd in fds:
            os.close(fd)
        return buffer

    def test_video_buffers(self):
        # wlroots can draw these buffers, but it cannot read them
        client = self.client()
        t = client.toplevel()
        client.map(t, 160, 120)
        images = self.record(self.surfaces[0], "surface-image")
        commits = self.record(self.surfaces[0], "commit")
        client.request(t.surface, 1, "uii", self.nv12_buffer(client, 160, 120), 0, 0)
        client.request(t.surface, 2, "iiii", 0, 0, 160, 120)
        client.commit(t.surface)
        client.flush()
        self.assertEqual(len(images), 1)
        image = images[0][1]
        self.assertEqual((image.get_width(), image.get_height(), image.get_pixel_format()), (160, 120, "RGBX"))
        pixels = bytes(image.get_plane(0))
        for x, value in ((10, 0), (150, 255)):
            offset = 60 * image.get_rowstride() + x * 4
            for channel in pixels[offset:offset + 3]:
                self.assertAlmostEqual(channel, value, delta=3)
        # the pixels are lost, but this must not prevent us from handling the commit:
        self.compositor.recreate_renderer()
        for events in (images, commits):
            events.clear()
        client.request(t.surface, 2, "iiii", 0, 0, 160, 120)
        client.request(t.xdg_surface, 3, "iiii", 0, 0, 100, 100)
        client.commit(t.surface)
        client.flush()
        self.assertEqual((len(images), len(commits)), (0, 1))


def main():
    unittest.main()


if __name__ == '__main__':
    main()
