#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import ctypes
from weakref import WeakValueDictionary
from typing import Any
from collections.abc import Callable, Sequence

import objc
import Quartz
import Quartz.CoreGraphics as CG
from AppKit import NSScreen, NSBeep, NSApp, NSColor

from xpra.os_util import gi_import
from xpra.common import roundup
from xpra.util.env import envint, envbool
from xpra.util.cfunc import makefunc
from xpra.platform.darwin import get_OSXApplication, INFO_REQUEST
from xpra.log import Logger

log = Logger("osx", "events")
workspacelog = Logger("osx", "events", "workspace")
pointerlog = Logger("osx", "events", "pointer")

SLEEP_HANDLER = envbool("XPRA_OSX_SLEEP_HANDLER", True)
OSX_WHEEL_MULTIPLIER = envint("XPRA_OSX_WHEEL_MULTIPLIER", 100)
OSX_WHEEL_PRECISE_MULTIPLIER = envint("XPRA_OSX_WHEEL_PRECISE_MULTIPLIER", 1)
OSX_WHEEL_DIVISOR = envint("XPRA_OSX_WHEEL_DIVISOR", 10)
WHEEL = envbool("XPRA_WHEEL", True)
SUBPROCESS_NOTIFIER = envbool("XPRA_OSX_SUBPROCESS_NOTIFIER", False)

ALPHA = {
    CG.kCGImageAlphaNone: "AlphaNone",
    CG.kCGImageAlphaPremultipliedLast: "PremultipliedLast",
    CG.kCGImageAlphaPremultipliedFirst: "PremultipliedFirst",
    CG.kCGImageAlphaLast: "Last",
    CG.kCGImageAlphaFirst: "First",
    CG.kCGImageAlphaNoneSkipLast: "SkipLast",
    CG.kCGImageAlphaNoneSkipFirst: "SkipFirst",
}


# if there is an easier way of doing this, I couldn't find it:
def nodbltime() -> float:
    return -1


GetDblTime: Callable = nodbltime
try:
    Carbon_ctypes = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
    GetDblTime = makefunc(Carbon_ctypes.GetDblTime, [], ctypes.c_uint32)
except Exception:
    log("GetDblTime not found", exc_info=True)


dummy_window = None


def do_init() -> None:
    # use a dummy window so the menu bar doesn't spew out warnings:
    from xpra.platform.paths import get_icon
    from xpra.platform.gui import get_default_icon
    filename = get_default_icon()
    icon = get_icon(filename)
    log("do_init() icon=%s", icon)

    osxapp = get_OSXApplication()
    log("do_init() osxapp=%s", osxapp)
    if not osxapp:
        return  # not much else we can do here
    window = get_dummy_window(icon)

    from xpra.platform.darwin.menu import getOSXMenuHelper
    mh = getOSXMenuHelper(None)
    log("do_init() menu helper=%s", mh)

    # dock:
    if icon:
        osxapp.set_dock_icon_pixbuf(icon)
    menu = mh.build_dock_menu()
    osxapp.set_dock_menu(menu)

    from xpra.os_util import gi_import
    Gtk = gi_import("Gtk")
    import warnings
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*invalid cast from 'GtkMenuBar'")
        menu = mh.rebuild()
        # ensure that the menu bar has a top-level parent to avoid Gtk warnings:
        box = Gtk.Box()
        window.add(box)
        box.pack_start(menu, False, False, 0)
        box.show()
        osxapp.set_menu_bar(menu)


def get_dummy_window(icon):
    global dummy_window
    if not dummy_window:
        from xpra.os_util import gi_import
        Gtk = gi_import("Gtk")
        dummy_window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        dummy_window.set_skip_taskbar_hint(True)
        dummy_window.set_skip_pager_hint(True)
        dummy_window.move(-9999, -9999)
        dummy_window.set_default_size(1, 1)
        dummy_window.realize()
        if icon:
            dummy_window.set_icon(icon)
    return dummy_window


def do_ready() -> None:
    if osxapp := get_OSXApplication():
        log("%s()", osxapp.ready)
        osxapp.ready()


def get_backends() -> list[type]:
    if get_OSXApplication():
        from xpra.platform.darwin.tray import OSXTray
        return [OSXTray]
    return []


def system_bell(*_args) -> bool:
    NSBeep()
    return True


# macOS asks for attention on behalf of the whole application and not per window
# (see `NSApplication.requestUserAttention:`), so we have to keep track of which
# windows want it and only issue a single request for all of them:
attention_wids: set[int] = set()
attention_request_id: int = -1


def set_window_attention(wid: int, attention: bool) -> None:
    global attention_request_id
    if attention:
        attention_wids.add(wid)
    else:
        attention_wids.discard(wid)
    macapp = get_OSXApplication()
    log("set_window_attention(%#x, %s) wids=%s, request=%i, macapp=%s",
        wid, attention, attention_wids, attention_request_id, macapp)
    if not macapp:
        return
    if attention_wids and attention_request_id < 0:
        attention_request_id = macapp.attention_request(INFO_REQUEST)
    elif not attention_wids and attention_request_id >= 0:
        macapp.cancel_attention_request(attention_request_id)
        attention_request_id = -1


def _sizetotuple(s) -> tuple[int, int]:
    return int(s.width), int(s.height)


def _recttotuple(r) -> tuple[int, int, int, int]:
    return int(r.origin.x), int(r.origin.y), int(r.size.width), int(r.size.height)


def get_double_click_time() -> int:
    try:
        # what are ticks? just an Apple retarded way of measuring elapsed time.
        # They must have considered gigaparsecs divided by teapot too, which is just as useful.
        # (but still call it "Time" you see)
        MS_PER_TICK = 1000.0 / 60
        v = GetDblTime()
        if v > 0:
            return int(v * MS_PER_TICK)
    except Exception:
        pass
    return -1


def get_window_min_size() -> tuple[int, int]:
    # roughly enough to see the window buttons:
    return 120, 1


# def get_window_max_size():
#    return 2**15-1, 2**15-1


def get_window_frame_sizes() -> dict[str, Any]:
    # use a hard-coded window position and size:
    return get_window_frame_size(20, 20, 100, 100)


def get_window_frame_size(x: int, y: int, w: int, h: int) -> dict[str, Any]:
    try:
        cr = Quartz.NSMakeRect(x, y, w, h)
        mask = Quartz.NSTitledWindowMask | Quartz.NSClosableWindowMask | Quartz.NSMiniaturizableWindowMask | Quartz.NSResizableWindowMask
        wr = Quartz.NSWindow.pyobjc_classMethods.frameRectForContentRect_styleMask_(cr, mask)
        dx = int(wr[0][0] - cr[0][0])
        dy = int(wr[0][1] - cr[0][1])
        dw = int(wr[1][0] - cr[1][0])
        dh = int(wr[1][1] - cr[1][1])
        # note: we assume that the title bar is at the top
        # dx, dy and dw are usually 0
        # dh is usually 22 on my 10.5.x system
        return {
            "offset": (dx + dw // 2, dy + dh),
            "frame": (dx + dw // 2, dx + dw // 2, dy + dh, dy),
        }
    except Exception:
        log("failed to query frame size using Quartz, using hardcoded value", exc_info=True)
        return {  # left, right, top, bottom:
            "offset": (0, 22),
            "frame": (0, 0, 22, 0),
        }


def get_workarea() -> tuple[int, int, int, int] | None:
    w = get_workareas()
    if w and len(w) == 1:
        return w[0]
    return None


# per monitor workareas (assuming a single screen)
def get_workareas() -> Sequence[tuple[int, int, int, int]]:
    workareas = []
    screens = NSScreen.screens()
    for screen in screens:
        log("get_workareas() testing screen %s", screen)
        frame = screen.frame()
        visibleFrame = screen.visibleFrame()
        log(" frame=%s, visibleFrame=%s", frame, visibleFrame)
        log(" backingScaleFactor=%s", screen.backingScaleFactor())
        x = int(visibleFrame.origin.x - frame.origin.x)
        y = int((frame.size.height - visibleFrame.size.height) - (visibleFrame.origin.y - frame.origin.y))
        w = int(visibleFrame.size.width)
        h = int(visibleFrame.size.height)
        workareas.append((x, y, w, h))
    log("get_workareas()=%s", workareas)
    return workareas


def get_display_size() -> tuple[int, int]:
    Gdk = gi_import("Gdk")
    screen = Gdk.Screen.get_default()
    if not screen:
        raise RuntimeError("unable to access the screen via Gdk")
    return screen.get_width(), screen.get_height()


def get_vrefresh() -> int:
    vrefresh = []
    try:
        err, active_displays, no = CG.CGGetActiveDisplayList(99, None, None)
        log("get_vrefresh() %i active displays: %s (err=%i)", no, active_displays, err)
        if err == 0 and no > 0:
            for adid in active_displays:
                mode = CG.CGDisplayCopyDisplayMode(adid)
                v = int(CG.CGDisplayModeGetRefreshRate(mode))
                log("get_vrefresh() refresh-rate(%#x)=%i", adid, v)
                if v > 0:
                    vrefresh.append(v)
    except Exception:
        log("failed to query vrefresh for active displays: %s", exc_info=True)
    log("get_vrefresh() found %s", vrefresh)
    if len(vrefresh) > 0:
        return min(vrefresh)
    return -1


def get_display_icc_info() -> dict[Any, dict]:
    info = {}
    try:
        err, active_displays, no = CG.CGGetActiveDisplayList(99, None, None)
        if err == 0 and no > 0:
            for i, adid in enumerate(active_displays):
                info[i] = get_colorspace_info(CG.CGDisplayCopyColorSpace(adid))
    except Exception as e:
        log("failed to query colorspace for active displays: %s", e)
    return info


def get_icc_info() -> dict:
    # maybe we shouldn't return anything if there's more than one display?
    info = {}
    try:
        did = CG.CGMainDisplayID()
        info = get_colorspace_info(CG.CGDisplayCopyColorSpace(did))
    except Exception as e:
        log("failed to query colorspace for main display: %s", e)
    return info


def get_colorspace_info(cs) -> dict[str, Any]:
    MODELS: dict[Any, str] = {
        CG.kCGColorSpaceModelUnknown: "unknown",
        CG.kCGColorSpaceModelMonochrome: "monochrome",
        CG.kCGColorSpaceModelRGB: "RGB",
        CG.kCGColorSpaceModelCMYK: "CMYK",
        CG.kCGColorSpaceModelLab: "lab",
        CG.kCGColorSpaceModelDeviceN: "DeviceN",
        CG.kCGColorSpaceModelIndexed: "indexed",
        CG.kCGColorSpaceModelPattern: "pattern",
    }

    # base = CGColorSpaceGetBaseColorSpace(cs)
    # color_table = CGColorSpaceGetColorTable(cs)

    def tomodelstr(v) -> str:
        return MODELS.get(v, "unknown")

    defs = (
        ("name", "CGColorSpaceCopyName", str),
        ("icc-profile", "CGColorSpaceCopyICCProfile", bytes),
        ("icc-data", "CGColorSpaceCopyICCData", bytes),
        ("components", "CGColorSpaceGetNumberOfComponents", int),
        ("supports-output", "CGColorSpaceSupportsOutput", bool),
        ("model", "CGColorSpaceGetModel", tomodelstr),
        ("wide-gamut", "CGColorSpaceIsWideGamutRGB", bool),
        ("color-table-count", "CGColorSpaceGetColorTableCount", int),
    )
    return _call_CG_conv(defs, cs)


def get_display_mode_info(mode) -> dict[str, Any]:
    defs = (
        ("width", "CGDisplayModeGetWidth", int),
        ("height", "CGDisplayModeGetHeight", int),
        ("pixel-encoding", "CGDisplayModeCopyPixelEncoding", str),
        ("vrefresh", "CGDisplayModeGetRefreshRate", int),
        ("io-flags", "CGDisplayModeGetIOFlags", int),
        ("id", "CGDisplayModeGetIODisplayModeID", int),
        ("usable-for-desktop", "CGDisplayModeIsUsableForDesktopGUI", bool),
    )
    return _call_CG_conv(defs, mode)


def get_display_modes_info(modes) -> dict[int, Any]:
    return {i: get_display_mode_info(mode) for i, mode in enumerate(modes)}


def _call_CG_conv(defs: Sequence[tuple[str, str, Callable]], argument) -> dict[str, Any]:
    # utility for calling functions on CG with an argument,
    # then convert the return value using another function
    # missing functions are ignored, and None values are skipped
    info = {}
    for prop_name, fn_name, conv in defs:
        if fn := getattr(CG, fn_name, None):
            try:
                # noinspection calling-non-callable
                v = fn(argument)
            except Exception as e:
                log("function %s failed: %s", fn_name, e)
                del e
                continue
            if v is not None:
                info[prop_name] = conv(v)
            else:
                log("%s is not set", prop_name)
        else:
            log("function %s does not exist", fn_name)
    return info


def get_display_info(did) -> dict[str, Any]:
    defs = (
        ("height", "CGDisplayPixelsHigh", int),
        ("width", "CGDisplayPixelsWide", int),
        ("bounds", "CGDisplayBounds", _recttotuple),
        ("active", "CGDisplayIsActive", bool),
        ("asleep", "CGDisplayIsAsleep", bool),
        ("online", "CGDisplayIsOnline", bool),
        ("main", "CGDisplayIsMain", bool),
        ("builtin", "CGDisplayIsBuiltin", bool),
        ("in-mirror-set", "CGDisplayIsInMirrorSet", bool),
        ("always-in-mirror-set", "CGDisplayIsAlwaysInMirrorSet", bool),
        ("in-hw-mirror-set", "CGDisplayIsInHWMirrorSet", bool),
        ("mirrors-display", "CGDisplayMirrorsDisplay", int),
        ("stereo", "CGDisplayIsStereo", bool),
        ("primary", "CGDisplayPrimaryDisplay", bool),
        ("unit-number", "CGDisplayUnitNumber", int),
        ("vendor", "CGDisplayVendorNumber", int),
        ("model", "CGDisplayModelNumber", int),
        ("serial", "CGDisplaySerialNumber", int),
        ("service-port", "CGDisplayIOServicePort", int),
        ("size", "CGDisplayScreenSize", _sizetotuple),
        ("rotation", "CGDisplayRotation", int),
        ("colorspace", "CGDisplayCopyColorSpace", get_colorspace_info),
        ("opengl-acceleration", "CGDisplayUsesOpenGLAcceleration", bool),
        ("mode", "CGDisplayCopyDisplayMode", get_display_mode_info),
    )
    info = _call_CG_conv(defs, did)
    try:
        modes = CG.CGDisplayCopyAllDisplayModes(did, None)
        info["modes"] = get_display_modes_info(modes)
    except Exception as e:
        log("failed to query display modes: %s", e)
    return info


def get_displays_info() -> dict[str, Any]:
    did = CG.CGMainDisplayID()
    info: dict[str, Any] = {
        "main": get_display_info(did),
    }
    err, active_displays, no = CG.CGGetActiveDisplayList(99, None, None)
    if err == 0 and no > 0:
        for i, adid in enumerate(active_displays):
            info.setdefault("active", {})[i] = get_display_info(adid)
    err, online_displays, no = CG.CGGetOnlineDisplayList(99, None, None)
    if err == 0 and no > 0:
        for i, odid in enumerate(online_displays):
            info.setdefault("online", {})[i] = get_display_info(odid)
    return info


def get_nsscreen_for_display(adid):
    # NSScreen exposes the CGDirectDisplayID via deviceDescription()["NSScreenNumber"]:
    try:
        for screen in NSScreen.screens():
            desc = screen.deviceDescription()
            if desc and int(desc["NSScreenNumber"]) == int(adid):
                return screen
    except Exception:
        log("failed to match NSScreen for display %#x", adid, exc_info=True)
    return None


def get_display_name(adid) -> str:
    """
    The name macOS shows for this display in the `Displays` settings panel,
    ie: "Built-in Retina Display" or "DELL U2720Q".
    (GTK's quartz backend names none of its monitors, unlike the X11 and wayland ones)
    """
    screen = get_nsscreen_for_display(adid)
    if screen is None:
        return ""
    # `localizedName` was only added in macos 10.15:
    if not screen.respondsToSelector_("localizedName"):
        return ""
    try:
        return str(screen.localizedName() or "")
    except Exception:
        log("failed to query the name of display %#x", adid, exc_info=True)
        return ""


def get_display_names() -> list[str]:
    """
    The name of each active display, in `CGGetActiveDisplayList` order,
    which is also the order GTK's quartz backend uses for its monitors
    (see `gdk_quartz_display_init`), so these can be indexed by monitor number.
    """
    try:
        err, active_displays, no = CG.CGGetActiveDisplayList(99, None, None)
    except Exception:
        log("CGGetActiveDisplayList failed", exc_info=True)
        return []
    if err or not no:
        return []
    return [get_display_name(adid) for adid in active_displays]


def add_monitor_colour_info(minfo: dict[str, Any], adid) -> None:
    # free-form colourspace name from the display's colour space.
    # (this belongs under `colorspace`: `colourspace` is the structured
    # `xpra.util.colourspace.Colourspace` descriptor, which is a dictionary)
    try:
        cs = CG.CGDisplayCopyColorSpace(adid)
    except Exception:
        cs = None
        log("CGDisplayCopyColorSpace(%#x) failed", adid, exc_info=True)
    if cs:
        if name := get_colorspace_info(cs).get("name"):
            minfo["colorspace"] = name
    # colour depth and HDR (EDR) capability from the matching NSScreen:
    screen = get_nsscreen_for_display(adid)
    if screen is not None:
        try:
            from AppKit import NSBitsPerPixelFromDepth
            depth = int(NSBitsPerPixelFromDepth(screen.depth()))
            if depth > 0:
                minfo["depth"] = depth
        except Exception:
            log("failed to query colour depth for display %#x", adid, exc_info=True)
        try:
            # > 1.0 means the display can show extended dynamic range (HDR) content:
            edr = screen.maximumPotentialExtendedDynamicRangeColorComponentValue()
            minfo["hdr"] = bool(edr and edr > 1.0)
        except Exception:
            log("failed to query EDR/HDR capability for display %#x", adid, exc_info=True)


def get_monitors_info(xscale: float = 1.0, yscale: float = 1.0) -> dict[int, Any]:
    # start from the gtk / GdkMonitor based info (geometry, refresh-rate, ...)
    # and enrich each monitor with colour information from CoreGraphics / AppKit.
    # (the full per-display ICC profile is sent separately, see `get_display_icc_info`)
    from xpra.gtk.info import get_monitors_info as gtk_get_monitors_info
    monitors_info = gtk_get_monitors_info(xscale, yscale)
    try:
        err, active_displays, no = CG.CGGetActiveDisplayList(99, None, None)
    except Exception:
        log("CGGetActiveDisplayList failed", exc_info=True)
        return monitors_info
    if err or not no:
        return monitors_info
    # match by active-display index, as `get_display_icc_info` does:
    for i, adid in enumerate(active_displays):
        minfo = monitors_info.get(i)
        if minfo is None:
            continue
        if name := get_display_name(adid):
            minfo["name"] = name
        add_monitor_colour_info(minfo, adid)
    return monitors_info


def get_info() -> dict[str, Any]:
    from xpra.platform.gui import get_info_base
    i = get_info_base()
    with log.trap_error("Error: OSX get_display_info failed"):
        i["displays"] = get_displays_info()
    return i


# keep track of the window object for each view
VIEW_TO_WINDOW: WeakValueDictionary[int, Any] = WeakValueDictionary()


def get_nsview(window) -> int:
    try:
        from xpra.platform.darwin.gdk3_bindings import get_nsview_ptr
    except ImportError:
        return 0
    try:
        return get_nsview_ptr(window.get_window())
    except Exception:
        return 0


def add_window_hooks(window) -> None:
    if WHEEL:
        if nsview := get_nsview(window):
            VIEW_TO_WINDOW[nsview] = window


def remove_window_hooks(window) -> None:
    nsview = get_nsview(window)
    if WHEEL and nsview:
        VIEW_TO_WINDOW.pop(nsview, None)
    OPAQUE_VIEWS.discard(nsview)


# the `NSView` pointers of the alpha windows which are fully covered by their opaque region:
OPAQUE_VIEWS: set[int] = set()


def set_window_opaque(window, opaque: bool) -> None:
    """
    gdk-quartz makes the `NSWindow` of an RGBA visual non-opaque with a clear background,
    and since macOS 27 that also makes its native title bar transparent (#5120).
    So we make the `NSWindow` opaque again when the window declares itself fully opaque,
    and restore the transparency if it no longer does.
    """
    nsview = get_nsview(window)
    if not nsview or opaque == (nsview in OPAQUE_VIEWS):
        return
    nsview_obj = objc.objc_object(c_void_p=ctypes.c_void_p(nsview))
    nswindow = nsview_obj.window()
    log("set_window_opaque(%s, %s) nswindow=%s", window, opaque, nswindow)
    if not nswindow:
        return
    if opaque:
        OPAQUE_VIEWS.add(nsview)
        nswindow.setBackgroundColor_(NSColor.windowBackgroundColor())
        nswindow.setOpaque_(True)
    else:
        OPAQUE_VIEWS.discard(nsview)
        nswindow.setBackgroundColor_(NSColor.clearColor())
        nswindow.setOpaque_(False)


def get_CG_imagewrapper(rect=None):
    from xpra.codecs.image import ImageWrapper
    if rect is None:
        x = 0
        y = 0
        region = CG.CGRectInfinite
    else:
        x, y, w, h = rect
        region = CG.CGRectMake(x, y, roundup(w, 2), roundup(h, 2))
    image = CG.CGWindowListCreateImage(region,
                                       CG.kCGWindowListOptionOnScreenOnly,
                                       CG.kCGNullWindowID,
                                       CG.kCGWindowImageNominalResolution)  # CG.kCGWindowImageDefault)
    if image is None:
        log.error("Error: failed to capture the screen")
        log.error(" area: %s", rect or "all")
        return None
    width = CG.CGImageGetWidth(image)
    height = CG.CGImageGetHeight(image)
    bpc = CG.CGImageGetBitsPerComponent(image)
    bpp = CG.CGImageGetBitsPerPixel(image)
    rowstride = CG.CGImageGetBytesPerRow(image)
    alpha = CG.CGImageGetAlphaInfo(image)
    alpha_str = ALPHA.get(alpha, alpha)
    log("get_CG_imagewrapper(..) image size: %sx%s, bpc=%s, bpp=%s, rowstride=%s, alpha=%s", width, height, bpc, bpp,
        rowstride, alpha_str)
    prov = CG.CGImageGetDataProvider(image)
    argb = CG.CGDataProviderCopyData(prov)
    return ImageWrapper(x, y, width, height, (argb,), "BGRX", 24, rowstride)


def take_screenshot() -> tuple[int, int, str, int, bytes] | None:
    log("grabbing screenshot")
    image = get_CG_imagewrapper()
    if not image:
        return None
    from xpra.codecs.image import to_pil_encoding
    data = to_pil_encoding(image, "png")
    return image.get_width(), image.get_height(), "png", image.get_rowstride(), data


def force_focus() -> None:
    enable_focus_workaround()


__osx_open_signal = False
# We have to wait for the main loop to be running
# to get the NSApplicationOpenFile signal,
# or the GURLHandler.
OPEN_SIGNAL_WAIT = envint("XPRA_OSX_OPEN_SIGNAL_WAIT", 500)


def wait_for_open_handlers(show_cb: Callable[[], None],
                           open_file_cb: Callable[[str], None],
                           open_url_cb: Callable[[str], None],
                           delay: int = OPEN_SIGNAL_WAIT) -> None:
    GLib = gi_import("GLib")

    def open_url(url: str) -> None:
        global __osx_open_signal
        if __osx_open_signal:
            log.warn("Warning: open signal already handled, ignoring url %r", url)
            return
        __osx_open_signal = True
        log("open_url(%s) will call %s", url, open_url_cb)
        GLib.idle_add(open_url_cb, url)

    def open_file(filename: str) -> None:
        global __osx_open_signal
        if __osx_open_signal:
            log.warn("Warning: open signal already handled, ignoring file %r", filename)
            return
        __osx_open_signal = True
        log("open_file(%s) will call %s", filename, open_file_cb)
        GLib.idle_add(open_file_cb, filename)

    from xpra.platform.darwin.events import get_app_delegate
    get_app_delegate().set_url_handler(open_url)
    get_app_delegate().set_file_handler(open_file)

    def may_show() -> None:
        global __osx_open_signal
        log("may_show() osx open signal=%s", __osx_open_signal)
        if not __osx_open_signal:
            __osx_open_signal = True
            force_focus()
            show_cb()

    log("waiting for open handlers or timeout in %ims", delay)
    GLib.timeout_add(delay, may_show)


def enable_focus_workaround() -> None:
    # this activates the application once, there is nothing to turn off afterwards:
    NSApp.activateIgnoringOtherApps_(True)


def activate_window(window) -> None:
    """
    `Gtk.Window.present()` orders the window front and makes it key,
    but it does not activate the application,
    so the window stays behind the windows of the active application.
    (since macOS 14, activation is cooperative and the system may refuse it)
    """
    NSApp.activateIgnoringOtherApps_(True)
    from xpra.platform.darwin.window_stacking import get_nswindow
    if nswindow := get_nswindow(window):
        nswindow.makeKeyAndOrderFront_(None)


def can_access_display() -> bool:
    # see: https://stackoverflow.com/a/11511419/428751
    d = Quartz.CGSessionCopyCurrentDictionary()
    if not d:
        return False
    kCGSSessionOnConsoleKey = d.get("kCGSSessionOnConsoleKey", 0)
    log("kCGSSessionOnConsoleKey=%s", kCGSSessionOnConsoleKey)
    if kCGSSessionOnConsoleKey == 0:
        # GUI session doesn't own the console, or the console's screens are asleep
        return False
    CGSSessionScreenIsLocked = d.get("CGSSessionScreenIsLocked", 0)
    log("CGSSessionScreenIsLocked=%s", CGSSessionScreenIsLocked)
    if CGSSessionScreenIsLocked:
        # screen is locked
        return False
    return True
