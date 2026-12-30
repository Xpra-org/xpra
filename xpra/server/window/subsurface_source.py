# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from time import monotonic
from collections.abc import Sequence

from xpra.server.window.video_compress import WindowVideoSource
from xpra.util.rectangle import rectangle


class SubsurfaceWindowSource(WindowVideoSource):
    """A WindowSource that encodes pixels for a wayland subsurface but emits
    draw packets targeting the parent toplevel window. The subsurface keeps
    its own wid for internal state (damage, batch delay, encoder pipeline)
    while outbound packets carry the parent's wid and parent-relative
    coordinates."""

    def __init__(self, *args, parent_wid: int, offset_x: int, offset_y: int,
                 logical_width: int = 0, logical_height: int = 0,
                 native_width: int = 0, native_height: int = 0):
        super().__init__(*args)
        self.parent_wid = parent_wid
        self.offset_x = offset_x
        self.offset_y = offset_y
        # the offset of the last packet made, the subsurface may have moved since:
        self.packet_offset = (offset_x, offset_y)
        self.logical_width = logical_width
        self.logical_height = logical_height
        self.native_width = native_width
        self.native_height = native_height

    def update_geometry(self, parent_wid: int, offset_x: int, offset_y: int,
                        logical_width: int = 0, logical_height: int = 0,
                        native_width: int = 0, native_height: int = 0) -> None:
        self.parent_wid = parent_wid
        self.offset_x = offset_x
        self.offset_y = offset_y
        if logical_width > 0 and logical_height > 0:
            self.logical_width = logical_width
            self.logical_height = logical_height
        if native_width > 0 and native_height > 0:
            self.native_width = native_width
            self.native_height = native_height

    def repaint(self) -> None:
        """ the window was painted over this subsurface: send the same pixels again """
        if self.suspended or self._damage_delayed:
            # not shown, or already about to be sent
            return
        w, h = self.window.get_dimensions()
        self.do_send_regions(monotonic(), (rectangle(0, 0, w, h), ), self.encoding, {})

    def split_update(self, x: int, y: int, w: int, h: int) -> Sequence[rectangle]:
        # `make_draw_packet` would stretch the first area to the size of the subsurface
        return ()

    def update_encoding_selection(self, encoding="", exclude=None, init=False) -> None:
        # `scroll` moves the pixels that the client is showing in the parent window,
        # which can also come from the window itself or from the other subsurfaces:
        super().update_encoding_selection(encoding, [*(exclude or ()), "scroll"], init)

    def _draw_packet_target(self, x: int, y: int) -> tuple[int, int, int]:
        ox, oy = self.packet_offset = (self.offset_x, self.offset_y)
        return self.parent_wid, x + ox, y + oy

    def _draw_packet_source(self, x: int, y: int) -> tuple[int, int]:
        ox, oy = self.packet_offset
        return x - ox, y - oy

    def make_draw_packet(self, x: int, y: int, outw: int, outh: int,
                         coding: str, data, outstride: int, client_options, options):
        logical_w = self.logical_width or self.window.get_dimensions()[0]
        logical_h = self.logical_height or self.window.get_dimensions()[1]
        if x == 0 and y == 0 and logical_w > 0 and logical_h > 0 and (outw, outh) != (logical_w, logical_h):
            if "scaled_size" not in client_options:
                client_options["scaled_size"] = (outw, outh)
            outw, outh = logical_w, logical_h
        return super().make_draw_packet(x, y, outw, outh, coding, data, outstride, client_options, options)
