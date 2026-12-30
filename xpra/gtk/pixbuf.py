# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os.path
from collections.abc import Sequence

from xpra.common import SizedBuffer
from xpra.codecs.image_type import get_image_type
from xpra.codecs.constants import MAX_IMAGE_PIXELS
from xpra.os_util import gi_import
from xpra.util.str_fn import csv, hexstr
from xpra.util.cfunc import makefunc
from xpra.log import Logger

GdkPixbuf = gi_import("GdkPixbuf")

log = Logger("gtk", "util")

# the only GdkPixbuf loader modules we allow, all the others are disabled process-wide,
# (this also applies to the icons loaded by GTK itself, so `png` and `svg` should always be included):
PIXBUF_FORMATS: Sequence[str] = tuple(x.strip() for x in os.environ.get("XPRA_PIXBUF_FORMATS", "png,jpeg,svg").split(",") if x.strip())


def get_library(basename: str, *names: str):
    # GLib and GdkPixbuf are already loaded, so this finds the libraries they are using without touching the filesystem:
    from ctypes import CDLL
    for name in names:
        try:
            return CDLL(name)
        except OSError:
            continue
    # other platforms use different library names, ie: OpenBSD uses `libglib-2.0.so.<major>.<minor>`,
    # so we have to look it up:
    from ctypes.util import find_library
    name = find_library(basename)
    if name:
        try:
            return CDLL(name)
        except OSError:
            pass
    return None


def restrict_formats(formats: Sequence[str] = PIXBUF_FORMATS) -> list[str]:
    """
    Disables every GdkPixbuf loader module not listed in `formats`.
    PyGObject hands us copies of the `GdkPixbufFormat` structures,
    so `set_disabled` has to be called on the library's own instances via ctypes.
    Returns the list of formats that were disabled.
    """
    from ctypes import Structure, POINTER, c_void_p, c_int, string_at
    lib = get_library("gdk_pixbuf-2.0", "libgdk_pixbuf-2.0.so.0", "libgdk_pixbuf-2.0-0.dll", "libgdk_pixbuf-2.0.0.dylib")
    glib = get_library("glib-2.0", "libglib-2.0.so.0", "libglib-2.0-0.dll", "libglib-2.0.0.dylib")
    if not lib or not glib:
        log.warn("Warning: unable to restrict the GdkPixbuf loaders to %s", csv(formats))
        return []

    class GSList(Structure):
        __slots__ = ()

    GSList._fields_ = [("data", c_void_p), ("next", POINTER(GSList))]
    makefunc(lib.gdk_pixbuf_get_formats, [], POINTER(GSList))
    makefunc(lib.gdk_pixbuf_format_get_name, [c_void_p], c_void_p)
    makefunc(lib.gdk_pixbuf_format_set_disabled, [c_void_p, c_int], None)
    makefunc(glib.g_free, [c_void_p], None)
    makefunc(glib.g_slist_free, [POINTER(GSList)], None)
    disabled = []
    head = node = lib.gdk_pixbuf_get_formats()
    while node:
        fmt = node.contents.data
        name_ptr = lib.gdk_pixbuf_format_get_name(fmt)
        name = string_at(name_ptr).decode() if name_ptr else ""
        glib.g_free(name_ptr)
        if name not in formats:
            lib.gdk_pixbuf_format_set_disabled(fmt, 1)
            disabled.append(name)
        node = node.contents.next
    glib.g_slist_free(head)
    log("restrict_formats(%s) disabled: %s", formats, csv(disabled))
    return disabled


restrict_formats()


def fit_size(loader: GdkPixbuf.PixbufLoader, width: int, height: int, max_pixels: int) -> None:
    """ the "size-prepared" signal handler that scales images down to fit in `max_pixels` """
    if width * height <= max_pixels:
        return
    scale = (max_pixels / (width * height)) ** 0.5
    w = max(1, min(int(width * scale), max_pixels))
    h = max(1, min(int(height * scale), max_pixels // w))
    loader.set_size(w, h)


def load_pixbuf(data: SizedBuffer, types: Sequence[str] = PIXBUF_FORMATS,
                max_pixels: int = MAX_IMAGE_PIXELS) -> GdkPixbuf.Pixbuf:
    """
    Validates the image header before handing the data to the GdkPixbuf loader module for that type,
    so the loader never gets to sniff the data and pick a different module.
    Images larger than `max_pixels` are rejected, or scaled down for `svg`,
    `0` disables this check, for trusted local files only.
    """
    itype = get_image_type(data) or "unknown"
    if itype not in types or itype not in PIXBUF_FORMATS:
        raise ValueError(f"invalid data: {itype}, not recognized as {csv(t for t in types if t in PIXBUF_FORMATS)}, header: " + hexstr(data[:64]))
    if max_pixels and itype != "svg":
        # the loader cannot be stopped from the "size-prepared" signal,
        # and it decodes the whole image even if we ask for a smaller size there,
        # so check the size in the header before the loader sees any data:
        from xpra.codecs.pillow.decoder import open_only  # pylint: disable=import-outside-toplevel
        open_only(data, (itype, ), max_pixels).close()
    loader = GdkPixbuf.PixbufLoader.new_with_type(itype)
    if max_pixels and itype == "svg":
        # vector images are rendered at the size we choose from this signal:
        loader.connect("size-prepared", fit_size, max_pixels)
    try:
        loader.write(data)
    finally:
        loader.close()
    return loader.get_pixbuf()


def get_icon_from_file(filename) -> GdkPixbuf.Pixbuf | None:
    if not filename:
        log("get_icon_from_file(%s)=None", filename)
        return None
    try:
        if not os.path.exists(filename):
            log.warn("Warning: cannot load icon, '%s' does not exist", filename)
            return None
        with open(filename, mode="rb") as f:
            data = f.read()
        # local files are trusted:
        return load_pixbuf(data, max_pixels=0)
    except Exception as e:
        log("get_icon_from_file(%s)", filename, exc_info=True)
        log.error("Error: failed to load '%s'", filename)
        log.estr(e)
        return None


def get_icon_pixbuf(icon_name: str) -> GdkPixbuf.Pixbuf | None:
    if not icon_name:
        log("get_icon_pixbuf(%s)=None", icon_name)
        return None
    with log.trap_error("Error loading icon pixbuf %s", icon_name):
        icon_filename = icon_name
        if not os.path.isabs(icon_name):
            from xpra.platform.paths import get_icon_filename
            icon_filename = get_icon_filename(icon_name)
        log("get_pixbuf(%s) icon_filename=%r", icon_name, icon_filename)
        if icon_filename:
            return GdkPixbuf.Pixbuf.new_from_file(filename=icon_filename)
    return None


def get_pixbuf_from_data(rgb_data, has_alpha: bool, w: int, h: int, rowstride: int) -> GdkPixbuf.Pixbuf:
    GLib = gi_import("GLib")
    data = GLib.Bytes(rgb_data)
    return GdkPixbuf.Pixbuf.new_from_bytes(data, GdkPixbuf.Colorspace.RGB,
                                           has_alpha, 8, w, h, rowstride)


def pixbuf_save_to_memory(pixbuf, fmt="png") -> bytes:
    buf = []

    def save_to_memory(data, *_args, **_kwargs):
        buf.append(data)
        return True

    pixbuf.save_to_callbackv(save_to_memory, None, fmt, [], [])
    return b"".join(buf)
