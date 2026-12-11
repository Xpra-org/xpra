# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import struct
from typing import Any
from collections.abc import Sequence, Callable
from ctypes import (
    get_last_error, WinError, FormatError,  # @UnresolvedImport
    sizeof, byref, cast, memset, memmove, create_string_buffer, c_char, c_void_p,
)
from ctypes.wintypes import HBITMAP

from xpra.os_util import gi_import
from xpra.platform.win32.common import (
    GetDC, ReleaseDC,
    WNDCLASSEX, GetLastError,
    WNDPROC, LPCWSTR, LPCSTR, DWORD,
    BITMAPINFOHEADER, PBITMAPV5HEADER, BITMAPINFO,
    DefWindowProcW,
    GetModuleHandleA, RegisterClassExW, UnregisterClassW,
    CreateWindowExW, DestroyWindow,
    OpenClipboard, EmptyClipboard, CloseClipboard, GetClipboardData,
    GlobalLock, GlobalUnlock, GlobalAlloc, GlobalFree, GlobalSize,
    WideCharToMultiByte,
    AddClipboardFormatListener, RemoveClipboardFormatListener,
    SetClipboardData, EnumClipboardFormats, GetClipboardFormatNameA, GetClipboardOwner,
    GetClipboardSequenceNumber,
    RegisterClipboardFormatA,
    GetWindowThreadProcessId, QueryFullProcessImageNameA, OpenProcess, CloseHandle,
    CreateDIBitmap, DeleteObject,
)
from xpra.platform.win32 import win32con
from xpra.clipboard.timeout import ClipboardTimeoutHelper
from xpra.clipboard.core import MAX_CLIPBOARD_PACKET_SIZE, PREFERRED_TARGETS
from xpra.clipboard.common import ClipboardCallback, ClipboardData
from xpra.clipboard.targets import (
    HTML_TARGETS,
    IMAGE_TARGETS,
    PLAIN_TEXT_TARGETS,
    TEXT_TARGETS,
    _filter_targets,
    is_utf8_target,
)
from xpra.clipboard.primary import PrimaryProxyMixin, PrimaryHelperMixin
from xpra.clipboard.proxy import ClipboardProxyCore, filter_data
from xpra.common import roundup, noop
from xpra.util.str_fn import csv, Ellipsizer, bytestostr
from xpra.util.env import envint, envbool
from xpra.platform.win32.constants import PROCESS_QUERY_INFORMATION
from xpra.log import Logger

log = Logger("clipboard", "win32")

GLib = gi_import("GLib")

CP_UTF8 = 65001
GMEM_MOVEABLE = 0x0002

WM_CLIPBOARDUPDATE = 0x031D

CLIPBOARD_EVENTS = {
    win32con.WM_CLEAR: "CLEAR",
    win32con.WM_CUT: "CUT",
    win32con.WM_COPY: "COPY",
    win32con.WM_PASTE: "PASTE",
    win32con.WM_ASKCBFORMATNAME: "ASKCBFORMATNAME",
    win32con.WM_CHANGECBCHAIN: "CHANGECBCHAIN",
    WM_CLIPBOARDUPDATE: "CLIPBOARDUPDATE",
    win32con.WM_DESTROYCLIPBOARD: "DESTROYCLIPBOARD",
    win32con.WM_DRAWCLIPBOARD: "DRAWCLIPBOARD",
    win32con.WM_HSCROLLCLIPBOARD: "HSCROLLCLIPBOARD",
    win32con.WM_PAINTCLIPBOARD: "PAINTCLIPBOARD",
    win32con.WM_RENDERALLFORMATS: "RENDERALLFORMATS",
    win32con.WM_RENDERFORMAT: "RENDERFORMAT",
    win32con.WM_SIZECLIPBOARD: "SIZECLIPBOARD",
    win32con.WM_VSCROLLCLIPBOARD: "WM_VSCROLLCLIPBOARD",
}

CLIPBOARD_FORMATS = {
    win32con.CF_BITMAP: "CF_BITMAP",
    win32con.CF_DIB: "CF_DIB",
    win32con.CF_DIBV5: "CF_DIBV5",
    win32con.CF_ENHMETAFILE: "CF_ENHMETAFILE",
    win32con.CF_METAFILEPICT: "CF_METAFILEPICT",
    win32con.CF_OEMTEXT: "CF_OEMTEXT",
    win32con.CF_TEXT: "CF_TEXT",
    win32con.CF_UNICODETEXT: "CF_UNICODETEXT",
}

BI_RGB = 0x0000
BI_RLE8 = 0x0001
BI_RLE4 = 0x0002
BI_BITFIELDS = 0x0003
BI_JPEG = 0x0004
BI_PNG = 0x0005
BI_CMYK = 0x000B
BI_CMYKRLE8 = 0x000C
BI_CMYKRLE4 = 0x000D
BI_FORMATS = {
    BI_RGB: "RGB",
    BI_RLE8: "RLE8",
    BI_RLE4: "RLE4",
    BI_BITFIELDS: "BITFIELDS",
    BI_JPEG: "JPEG",
    BI_PNG: "PNG",
    BI_CMYK: "CMYK",
    BI_CMYKRLE8: "CMYKRLE8",
    BI_CMYKRLE4: "CMYKRLE4",
}

LCS_CALIBRATED_RGB = 0x00000000
LCS_sRGB = 0x73524742
LCS_WINDOWS_COLOR_SPACE = 0x57696E20
PROFILE_LINKED = 3
PROFILE_EMBEDDED = 4
COLOR_PROFILES = {
    LCS_CALIBRATED_RGB: "CALIBRATED_RGB",
    LCS_sRGB: "sRGB",
    LCS_WINDOWS_COLOR_SPACE: "WINDOWS",
    PROFILE_LINKED: "PROFILE_LINKED",
    PROFILE_EMBEDDED: "PROFILE_EMBEDDED",
}

RETRY = envint("XPRA_CLIPBOARD_RETRY", 5)
DELAY = envint("XPRA_CLIPBOARD_INITIAL_DELAY", 10)
CONVERT_LINE_ENDINGS = envbool("XPRA_CONVERT_LINE_ENDINGS", True)
log("win32 clipboard: RETRY=%i, DELAY=%i, CONVERT_LINE_ENDINGS=%s",
    RETRY, DELAY, CONVERT_LINE_ENDINGS)

# how long we ignore owner change events for,
# whilst we are setting the clipboard contents ourselves:
BLOCK_DELAY = 2000


# can be used to blocklist problematic clipboard peers:
# ie: VBoxTray.exe


def get_clients(envvar, default="") -> Sequence[str]:
    return tuple(x for x in os.environ.get("XPRA_%s_CLIPBOARD_CLIENTS" % envvar, default).split(",") if x)


BLOCKLISTED_CLIPBOARD_CLIENTS = get_clients("BLOCKLISTED")
SYNCDELAY_CLIPBOARD_CLIENTS = get_clients("NOSYNC", "VBoxTray.exe")
NOSYNC_DELAY = envint("XPRA_CLIPBOARD_NOSYNC_DELAY", 500)
log("BLOCKLISTED_CLIPBOARD_CLIENTS=%s", BLOCKLISTED_CLIPBOARD_CLIENTS)
log("SYNCDELAY_CLIPBOARD_CLIENTS=%s", SYNCDELAY_CLIPBOARD_CLIENTS)
COMPRESSED_IMAGES = envbool("XPRA_CLIPBOARD_COMPRESSED_IMAGES", True)
# the image formats we accept from the peer, detected from the data itself:
IMAGE_FORMATS = tuple(x for x in os.environ.get("XPRA_CLIPBOARD_IMAGE_FORMATS", "png,jpeg,webp,xpm,bmp,ico,ppm").split(",") if x)

# TIFF remains supported by the shared clipboard conversion code, but it is
# deliberately excluded from native Windows advertisement and negotiation.
WIN32_IMAGE_TARGETS: Sequence[str] = tuple(
    target for target in IMAGE_TARGETS if target != "image/tiff"
)

CLIPBOARD_WINDOW_CLASS_NAME = "XpraWin32Clipboard"


def is_blocklisted(owner_info) -> bool:
    return any(owner_info.find(x) >= 0 for x in BLOCKLISTED_CLIPBOARD_CLIENTS)


def is_syncdelay(owner_info) -> bool:
    return any(owner_info.find(x) >= 0 for x in SYNCDELAY_CLIPBOARD_CLIENTS)


# initialize the window we will use
# for communicating with the OS clipboard API:

def get_owner_info(owner, our_window) -> str:
    if not owner:
        return "unknown"
    if owner == our_window:
        return "our window (hwnd=%#x)" % our_window
    pid = DWORD(0)
    GetWindowThreadProcessId(owner, byref(pid))
    if not pid:
        return "unknown (hwnd=%#x)" % owner
    # log("get_owner_info(%#x) pid=%s", owner, pid.value)
    proc_handle = OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
    if not proc_handle:
        return "pid %i (hwnd=%#x)" % (pid.value, owner)
    try:
        size = DWORD(256)
        process_name = create_string_buffer(size.value + 1)
        if not QueryFullProcessImageNameA(proc_handle, 0, process_name, byref(size)):
            return "pid %i" % pid.value
        return "'%s' with pid %s (hwnd=%#x)" % (bytestostr(process_name.value), pid.value, owner)
    finally:
        CloseHandle(proc_handle)


def with_clipboard_lock(window,
                        success_callback: Callable[[], bool],
                        failure_callback: Callable[[str], []],
                        retries=RETRY, delay=DELAY):
    log("with_clipboard_lock%s", (window, success_callback, failure_callback, retries, delay))
    r = OpenClipboard(window)
    if r:
        log("OpenClipboard(%#x)=%s", window, r)
        try:
            r = success_callback()
            log("%s()=%s", success_callback, r)
            if r:
                return
        finally:
            r = CloseClipboard()
            log("CloseClipboard()=%s", r)
    e = WinError(GetLastError())
    owner = GetClipboardOwner()
    log("OpenClipboard(%#x)=%s, current owner: %s", window, e, get_owner_info(owner, window))
    if retries <= 0:
        failure_callback("OpenClipboard: too many failed attempts, giving up")
        return
    # try again later:
    GLib.timeout_add(delay, with_clipboard_lock,
                     window, success_callback, failure_callback, retries - 1, delay + 5)


def format_name(fmt: int) -> str:
    name = CLIPBOARD_FORMATS.get(fmt)
    if name:
        return name
    ulen = 128
    buf = LPCSTR(b" " * ulen)
    r = GetClipboardFormatNameA(fmt, buf, ulen - 1)
    value = buf.value
    if r == 0 or not value:
        return str(fmt)
    return value[:r].decode("latin1")


def format_names(fmts) -> Sequence[str]:
    return tuple(format_name(x) for x in fmts)


# `EnumClipboardFormats` returns the formats in the order they were set,
# and applications paste the first one they can handle,
# so the most descriptive formats must be set first:
FORMAT_PRIORITY: dict[int, int] = {
    win32con.CF_DIBV5: 10,
    win32con.CF_DIB: 11,
    win32con.CF_BITMAP: 12,
    win32con.CF_UNICODETEXT: 20,
    win32con.CF_TEXT: 21,
    win32con.CF_OEMTEXT: 22,
}


def format_priority(fmt: int) -> int:
    if fmt >= 0xC000:
        # registered formats (ie: "HTML Format", "PNG") are the most descriptive:
        return 0
    return FORMAT_PRIORITY.get(fmt, 30)


def get_clipboard_formats() -> Sequence[int]:
    formats = []
    fmt = 0
    while True:
        fmt = EnumClipboardFormats(fmt)
        if fmt:
            formats.append(fmt)
        else:
            break
    log("get_clipboard formats()=%s", csv(format_name(x) for x in formats))
    return formats


def w_to_utf8(data):
    wstr = cast(data, LPCWSTR)
    ulen = WideCharToMultiByte(CP_UTF8, 0, wstr, -1, None, 0, None, None)
    if ulen > MAX_CLIPBOARD_PACKET_SIZE:
        raise ValueError("unicode data is too large: %i bytes" % ulen)
    buftype = c_char * ulen
    buf = buftype()
    length = WideCharToMultiByte(CP_UTF8, 0, wstr, -1, byref(buf), ulen, None, None)
    if length == 0:
        raise ValueError("failed to convert to UTF8: %s" % FormatError(get_last_error()))
    if buf.raw[length - 1:length] == b"\0":
        b = buf.raw[:length - 1]
    else:
        b = buf.raw[:length]
    log("got %i UTF8 bytes: %s", len(b), Ellipsizer(b))
    if CONVERT_LINE_ENDINGS:
        return b.decode("utf8").replace("\r\n", "\n").encode("utf8")
    return b


def parse_CF_HDROP(data: bytes) -> list[str]:
    # parse a Windows ``CF_HDROP`` clipboard payload into a list of file paths.
    # the data starts with a ``DROPFILES`` structure:
    #   DWORD pFiles;  // byte offset to the file list
    #   POINT pt;      // 2 x LONG  (8 bytes, unused here)
    #   BOOL  fNC;     //           (4 bytes, unused here)
    #   BOOL  fWide;   // file names are UTF-16 when true, otherwise ANSI
    if len(data) < 20:
        raise ValueError(f"CF_HDROP data too short: {len(data)} bytes")
    offset, fwide = struct.unpack_from("<I12xI", data)
    names = data[offset:]
    # the names are NUL-separated and the list is terminated by a double NUL:
    text = names.decode("utf-16-le" if fwide else "mbcs", "replace")
    return [name for name in text.split("\0") if name]


# the name of the registered Windows "HTML Format" clipboard format:
CF_HTML_NAME = b"HTML Format"


def parse_CF_HTML(data: bytes) -> bytes:
    # extract the HTML fragment from a Windows ``CF_HTML`` clipboard payload.
    # the payload starts with a textual header of ``Key:Value\r\n`` lines
    # which carries byte offsets into the (always UTF-8 encoded) payload:
    #   StartHTML / EndHTML          : the whole ``<html>..</html>`` document
    #   StartFragment / EndFragment  : the copied fragment within that document
    def get_offset(key: bytes) -> int:
        pos = data.find(key + b":")
        if pos < 0:
            return -1
        pos += len(key) + 1
        end = data.find(b"\n", pos)
        if end < 0:
            return -1
        try:
            return int(data[pos:end])
        except ValueError:
            return -1
    # prefer the fragment, fall back to the whole document:
    start = get_offset(b"StartFragment")
    end = get_offset(b"EndFragment")
    if start < 0 or end < 0:
        start = get_offset(b"StartHTML")
        end = get_offset(b"EndHTML")
    if start < 0 or end < start or end > len(data):
        raise ValueError("no valid HTML offsets found in CF_HTML data")
    return data[start:end]


def wrap_CF_HTML(html: bytes) -> bytes:
    # wrap an HTML fragment in the Windows ``CF_HTML`` clipboard format:
    # a textual header carrying byte offsets, then a minimal HTML document.
    header = ("Version:0.9\r\n"
              "StartHTML:%010i\r\n"
              "EndHTML:%010i\r\n"
              "StartFragment:%010i\r\n"
              "EndFragment:%010i\r\n")
    pre = b"<html><body><!--StartFragment-->"
    post = b"<!--EndFragment--></body></html>"
    # the offsets are fixed-width, so the header length does not depend on them:
    header_len = len(header % (0, 0, 0, 0))
    start_html = header_len
    start_fragment = start_html + len(pre)
    end_fragment = start_fragment + len(html)
    end_html = end_fragment + len(post)
    head = header % (start_html, end_html, start_fragment, end_fragment)
    return head.encode("latin1") + pre + html + post


def image_to_bitmap(img) -> HBITMAP:
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    rgba_data = img.tobytes("raw", "BGRA")
    w, h = img.size
    return rgba_to_bitmap(w, h, rgba_data)


def rgba_to_bitmap(w: int, h: int, rgba_data) -> HBITMAP:
    log("rgba_to_bitmap(%i, %i, %s) BGR buffer=%i bytes",
        w, h, Ellipsizer(rgba_data), len(rgba_data))
    header = BITMAPINFOHEADER()
    memset(byref(header), 0, sizeof(BITMAPINFOHEADER))
    header.biSize = sizeof(BITMAPINFOHEADER)
    header.biWidth = w
    header.biHeight = -h
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = BI_RGB
    header.biSizeImage = 0
    header.biXPelsPerMeter = 10
    header.biYPelsPerMeter = 10
    bitmapinfo = BITMAPINFO()
    bitmapinfo.bmiColors = 0
    memmove(byref(bitmapinfo.bmiHeader), byref(header), sizeof(BITMAPINFOHEADER))
    # noinspection PyTypeChecker
    buftype = c_char * len(rgba_data)
    # noinspection PyCallingNonCallable
    rgb_buf = buftype()
    rgb_buf.value = rgba_data
    pbuf = cast(byref(rgb_buf), c_void_p)
    hdc = GetDC(None)
    try:
        CBM_INIT = 4
        return CreateDIBitmap(hdc, byref(header), CBM_INIT, pbuf, byref(bitmapinfo), win32con.DIB_RGB_COLORS)
    finally:
        ReleaseDC(None, hdc)


def empty_clipboard() -> bool:
    r = EmptyClipboard()
    log("EmptyClipboard()=%s", r)
    return True


def get_global_data(data_handle) -> bytes:
    # copy the contents of a global memory handle,
    # returns an empty value if the handle cannot be locked
    size = GlobalSize(data_handle)
    data = GlobalLock(data_handle)
    if not data:
        log("failed to lock global memory handle %#x", data_handle)
        return b""
    try:
        # noinspection PyTypeChecker
        return bytes((c_char * size).from_address(data))
    finally:
        # `GlobalUnlock` takes the handle, not the pointer returned by `GlobalLock`:
        GlobalUnlock(data_handle)


def alloc_global(data) -> int:
    # copy `data` into the moveable global memory block that `SetClipboardData` requires,
    # the caller owns the handle returned until `SetClipboardData` has succeeded
    if not isinstance(data, bytes):
        data = bytes(data)
    size = len(data)
    # zero sized moveable blocks cannot be locked:
    handle = GlobalAlloc(GMEM_MOVEABLE, size or 1)
    if not handle:
        raise RuntimeError("failed to allocate %i bytes of global memory" % size)
    locked = GlobalLock(handle)
    if not locked:
        GlobalFree(handle)
        raise RuntimeError("failed to lock buffer %#x" % handle)
    try:
        memmove(locked, data, size)
    finally:
        # `GlobalUnlock` takes the handle, not the pointer returned by `GlobalLock`:
        GlobalUnlock(handle)
    return handle


def free_clipboard_handle(fmt: int, handle: int) -> None:
    # release a handle that `SetClipboardData` did not take ownership of:
    if not handle:
        return
    if fmt == win32con.CF_BITMAP:
        DeleteObject(handle)
    else:
        GlobalFree(handle)


# the targets which expose the same clipboard format:
# we advertise all of them, but we only ever send the data for one of each group,
# otherwise the same text would be sent 5 times,
# and the image would be encoded both as `PNG` and as `JPEG`:
TARGET_GROUPS: dict[str, str] = {
    **dict.fromkeys(PLAIN_TEXT_TARGETS, "text"),
    **dict.fromkeys(HTML_TARGETS, "html"),
    "text/uri-list": "uris",
    **dict.fromkeys(WIN32_IMAGE_TARGETS, "image"),
}


def dedup_targets(targets: Sequence[str]) -> Sequence[str]:
    # keep the first target of each group, preserving the order given:
    chosen: list[str] = []
    groups: set[str] = set()
    for target in targets:
        group = TARGET_GROUPS.get(target, target)
        if group in groups:
            continue
        groups.add(group)
        chosen.append(target)
    return tuple(chosen)


class Win32ClipboardProxy(ClipboardProxyCore):
    def __init__(self, window, selection, send_clipboard_request_handler, send_clipboard_token_handler):
        self.window = window
        self.send_clipboard_request_handler = send_clipboard_request_handler
        self.send_clipboard_token_handler = send_clipboard_token_handler
        # the targets and the data the peer sent us with the last token:
        self.targets: Sequence[str] = ()
        self.target_data: ClipboardData = {}
        # the memory handles queued by `queue_clipboard_formats`,
        # which `commit_clipboard_formats` will set on the clipboard:
        self.pending_formats: dict[int, int] = {}
        # whether the next batch replaces the clipboard contents or adds to them:
        self.pending_replace = False
        self.commit_timer = 0
        super().__init__(selection)

    def cleanup(self) -> None:
        self.cancel_commit()
        self.free_pending_formats()
        super().cleanup()

    def with_clipboard_lock(self,
                            success_callback: Callable[[], bool],
                            failure_callback: Callable[[str], []],
                            retries=RETRY, delay=DELAY):
        with_clipboard_lock(self.window, success_callback, failure_callback, retries=retries, delay=delay)

    def clear(self):
        self.cancel_commit()
        self.free_pending_formats()
        self.with_clipboard_lock(empty_clipboard, clear_error)

    def get_targets_for_formats(self, formats: Sequence[int]) -> list[str]:
        fnames = format_names(formats)
        targets: list[str] = []
        if win32con.CF_UNICODETEXT in formats:
            targets += ["text/plain;charset=utf-8", "UTF8_STRING", "CF_UNICODETEXT"]
        if win32con.CF_TEXT in formats or win32con.CF_OEMTEXT in formats:
            targets += ["TEXT", "STRING", "text/plain"]
        # Applications may publish compressed image formats directly.
        for target in WIN32_IMAGE_TARGETS:
            if target.split("/", 1)[1].upper() in fnames:
                targets.append(target)
        # A DIB can be converted to any of our preferred image formats.
        if "CF_DIBV5" in fnames:
            targets += [target for target in WIN32_IMAGE_TARGETS if target not in targets]
        if win32con.CF_HDROP in formats:
            targets.append("text/uri-list")
        if CF_HTML_NAME.decode("latin1") in fnames:
            targets.append("text/html")
        return targets

    def choose_send_targets(self, targets: Sequence[str]) -> Sequence[str]:
        # the targets we send the data for with the token:
        # the ones the peer prefers, minus the duplicates
        return dedup_targets(self.get_eager_targets(targets))

    def do_emit_token(self) -> bool:
        if not self._greedy_client:
            # send just the token
            self.send_clipboard_token_handler(self, {"targets": (), "data": {}})
            return True

        # greedy clients want data with the token,
        # so we have to get the clipboard lock

        def send_token(targets: Sequence[str], target_data: ClipboardData) -> None:
            log("do_emit_token() sending %s with the data for %s",
                csv(targets), csv(target_data.keys()))
            self.send_clipboard_token_handler(self, {
                "targets": tuple(targets),
                "data": target_data,
            })

        def collect(formats: Sequence[int], sequence: int) -> None:
            # (the clipboard lock has been released by the time we get here)
            targets = self.get_targets_for_formats(formats)
            send_targets = self.choose_send_targets(targets)
            log("do_emit_token() formats=%s, targets=%s, collecting %s",
                csv(format_names(formats)), csv(targets), csv(send_targets))
            if not send_targets:
                send_token(targets, {})
                return

            def got_target_data(target_data: ClipboardData) -> None:
                if GetClipboardSequenceNumber() != sequence:
                    # the clipboard changed whilst we were collecting the data:
                    # the contents we have are a mix of two different owners,
                    # and the owner change will emit a new token for the new ones
                    log("not sending the token: the clipboard contents have changed")
                    return
                send_token(targets, target_data)

            self.collect_contents(send_targets, got_target_data)

        def got_clipboard_lock() -> bool:
            # collect the data with the lock released:
            # `get_contents` has to open the clipboard again for each target
            GLib.idle_add(collect, get_clipboard_formats(), GetClipboardSequenceNumber())
            return True

        def errback(errmsg="") -> None:
            # nothing we can do!
            log("not sending the token since we failed to get the clipboard lock: %s", errmsg)

        self.with_clipboard_lock(got_clipboard_lock, errback)
        return True

    def get_contents(self, target: str, callback: ClipboardCallback) -> None:
        log("get_contents%s", (target, callback))

        def got_contents(*args) -> None:
            # every getter below calls back whilst the clipboard is still open,
            # and our caller may want to open it again straight away
            # (`collect_contents` collects the next target from this callback),
            # so the result is always handed back from the main loop:
            GLib.idle_add(callback, *args)

        if target == "TARGETS":
            def got_clipboard_lock() -> bool:
                formats = get_clipboard_formats()
                targets = self.get_targets_for_formats(formats)
                log("targets(%s)=%s", csv(format_names(formats)), csv(targets))
                got_contents("ATOM", 32, targets)
                return True

            def lockerror(_message) -> None:
                # assume text:
                got_contents("ATOM", 32, ["TEXT", "STRING", "text/plain", "text/plain;charset=utf-8", "UTF8_STRING"])

            self.with_clipboard_lock(got_clipboard_lock, lockerror)
            return

        def nodata(*args) -> None:
            log("nodata%s", args)
            got_contents(target, 0, None)

        if target in WIN32_IMAGE_TARGETS:
            def got_image(img_data, trusted=False):
                log("got_image(%i bytes)", len(img_data))
                img_data = filter_data(dtype=target, dformat=8, data=img_data, trusted=trusted)
                got_contents(target, 8, img_data)

            img_format = target.split("/")[-1].upper()  # ie: "PNG" or "JPEG"
            self.get_clipboard_image(img_format, got_image, nodata)
            return
        if target == "text/uri-list":
            def got_uris(paths) -> None:
                log("got_uris(%s)", paths)
                from urllib.request import pathname2url
                # RFC 2483 text/uri-list: CRLF separated file:// URIs:
                uri_list = "\r\n".join("file:" + pathname2url(path) for path in paths)
                data = filter_data(dtype=target, dformat=8, data=uri_list.encode("utf-8"))
                got_contents(target, 8, data)

            self.get_clipboard_uris(got_uris, nodata)
            return
        if target in HTML_TARGETS:
            def got_html(html_data) -> None:
                log("got_html(%i bytes)", len(html_data))
                html_data = filter_data(dtype=target, dformat=8, data=html_data)
                got_contents(target, 8, html_data)

            self.get_clipboard_html(got_html, nodata)
            return
        if target not in PLAIN_TEXT_TARGETS:
            # we don't know how to handle this target,
            # return an empty response:
            nodata()
            return

        def got_text(text) -> None:
            log("got_text(%s)", Ellipsizer(text))
            got_contents(target, 8, text)

        def errback(error_text="") -> None:
            log("errback(%s)", error_text)
            if error_text:
                log.warn("Warning: failed to get clipboard data as text")
                log.warn(" %s", error_text)
            got_contents(target, 0, None)

        utf8 = is_utf8_target(target)
        self.get_clipboard_text(utf8, got_text, errback)

    def get_clipboard_image(self, img_format, got_image, errback):
        def got_clipboard_lock() -> bool:
            if COMPRESSED_IMAGES:
                fmt_name = LPCSTR(img_format.upper().encode("latin1") + b"\0")  # ie: "PNG"
                fmt = RegisterClipboardFormatA(fmt_name)
                if fmt:
                    data_handle = GetClipboardData(fmt)
                    log("GetClipboardData(%s)=%#x", img_format.upper(), data_handle or 0)
                    if data_handle:
                        cdata = get_global_data(data_handle)
                        if cdata:
                            got_image(cdata, False)
                            return True

            data_handle = GetClipboardData(win32con.CF_DIBV5)
            log("CF_DIBV5=%s", data_handle)
            data = GlobalLock(data_handle)
            if not data:
                log("failed to lock data handle %#x (may try again)", data_handle)
                return False
            try:
                header = cast(data, PBITMAPV5HEADER).contents
                offset = header.bV5Size + header.bV5ClrUsed * 4
                w, h = header.bV5Width, abs(header.bV5Height)
                bits = header.bV5BitCount
                log("offset=%s, width=%i, height=%i, compression=%s",
                    offset, w, h, BI_FORMATS.get(header.bV5Compression, header.bV5Compression))
                log("planes=%i, bitcount=%i", header.bV5Planes, bits)
                log("colorspace=%s", COLOR_PROFILES.get(header.bV5CSType, header.bV5CSType))
                # if header.bV5Compression in (BI_JPEG, BI_PNG):
                #    pass
                has_alpha = True
                masks = (header.bV5RedMask, header.bV5GreenMask, header.bV5BlueMask)
                if header.bV5Compression == BI_BITFIELDS and bits == 32 and masks == (0xff0000, 0xff00, 0xff):
                    # plain BGRA / BGRX pixels, as found in the clipboard history
                    # only BITMAPV3INFOHEADER (56 bytes) and later headers have an alpha mask field:
                    has_alpha = header.bV5Size >= 56 and header.bV5AlphaMask == 0xff000000
                    # a plain BITMAPINFOHEADER is followed by the three masks, before the pixels:
                    if header.bV5Size == 40:
                        offset += 12
                elif header.bV5Compression != BI_RGB:
                    errback("cannot handle %r compression yet" % BI_FORMATS.get(header.bV5Compression, "unknown"))
                    return True
                if bits == 24:
                    save_format = "RGB"
                    rgb_format = "BGR"
                    stride = roundup(w * 3, 4)
                elif bits == 32:
                    save_format = "RGBA" if has_alpha else "RGB"
                    rgb_format = "BGRA" if has_alpha else "BGRX"
                    stride = w * 4
                else:
                    errback("cannot handle image data with %i bits per pixel yet" % bits)
                    return True
                img_size = stride * h
                # noinspection PyTypeChecker
                rgb_data = (c_char * img_size).from_address(data + offset)
                from PIL import Image, ImageOps
                img = Image.frombytes(save_format, (w, h), rgb_data, "raw", rgb_format, stride, 1)
                if header.bV5Height > 0:
                    img = ImageOps.flip(img)
                from xpra.codecs.image import to_bytesbuffer
                got_image(to_bytesbuffer(img, img_format.lower()), True)
                return True
            finally:
                # `GlobalUnlock` takes the handle, not the pointer returned by `GlobalLock`:
                GlobalUnlock(data_handle)

        self.with_clipboard_lock(got_clipboard_lock, errback)

    def get_clipboard_uris(self, callback: Callable[[list[str]], None], errback: Callable[[str], None]):
        def get_uris() -> bool:
            if win32con.CF_HDROP not in get_clipboard_formats():
                errback("no CF_HDROP format available")
                return True
            data_handle = GetClipboardData(win32con.CF_HDROP)
            log("GetClipboardData(CF_HDROP)=%#x", data_handle or 0)
            if not data_handle:
                log("no CF_HDROP data handle (may try again)")
                return False
            hdrop = get_global_data(data_handle)
            if not hdrop:
                log("failed to read CF_HDROP handle %#x (may try again)", data_handle)
                return False
            try:
                paths = parse_CF_HDROP(hdrop)
            except ValueError as e:
                log("parse_CF_HDROP(%s)", Ellipsizer(hdrop), exc_info=True)
                errback(str(e))
                return True
            callback(paths)
            return True

        self.with_clipboard_lock(get_uris, errback)

    def get_clipboard_html(self, callback: Callable[[bytes], None], errback: Callable[[str], None]):
        def get_html() -> bool:
            fmt = RegisterClipboardFormatA(LPCSTR(CF_HTML_NAME + b"\0"))
            if not fmt or fmt not in get_clipboard_formats():
                errback("no HTML clipboard format available")
                return True
            data_handle = GetClipboardData(fmt)
            log("GetClipboardData(HTML Format)=%#x", data_handle or 0)
            if not data_handle:
                log("no HTML Format data handle (may try again)")
                return False
            cf_html = get_global_data(data_handle)
            if not cf_html:
                log("failed to read HTML Format handle %#x (may try again)", data_handle)
                return False
            try:
                html = parse_CF_HTML(cf_html)
            except ValueError as e:
                log("parse_CF_HTML(%s)", Ellipsizer(cf_html), exc_info=True)
                errback(str(e))
                return True
            callback(html)
            return True

        self.with_clipboard_lock(get_html, errback)

    def got_token(self, targets, target_data=None, claim=True, _synchronous_client=False) -> None:
        # the remote end now owns the clipboard
        self.cancel_emit_token()
        if not self._enabled:
            return
        self._got_token_events += 1
        log("got token, selection=%s, targets=%s, target data=%s, claim=%s, can-receive=%s",
            self._selection, targets, Ellipsizer(target_data), claim, self._can_receive)
        if self._can_receive:
            self.targets = _filter_targets(targets or ())
            self.target_data = target_data or {}
            # everything we set from now on belongs to this token:
            # the first batch replaces the contents we had set for the previous one,
            # any target that arrives later is added to it
            self.replace_clipboard_contents()
            if targets:
                self.got_contents("TARGETS", "ATOM", 32, targets)
            if target_data:
                for target, td_def in target_data.items():
                    dtype, dformat, data = td_def
                    dtype = bytestostr(dtype)
                    self.got_contents(target, dtype, dformat, data)
            # since we claim to be greedy
            # the peer should have sent us the target and target_data,
            # if not then request it:
            if not targets:
                self.send_clipboard_request_handler(self, self._selection, "TARGETS")
        if not claim:
            log("token packet without claim, not setting the token flag")
            return
        self._have_token = True
        if self._can_receive:
            self.claim()

    def got_contents(self, target: str, dtype="", dformat=0, data=b""):
        # if this is the special target 'TARGETS', cache the result:
        if target == "TARGETS" and dtype == "ATOM" and dformat == 32:
            self.targets = _filter_targets(data)
            # TODO: tell system what targets we have
            log("got_contents: tell OS we have %s", csv(self.targets))
            image_formats = tuple(x for x in WIN32_IMAGE_TARGETS if x in self.targets)
            # only request the image data if we don't have it yet:
            if image_formats and not any(x in self.target_data for x in image_formats):
                # request it:
                self.send_clipboard_request_handler(self, self._selection, image_formats[0])
        elif dformat == 8 and dtype in HTML_TARGETS:
            log("we got HTML data: %s", Ellipsizer(data))
            self.set_clipboard_html(data)
        elif dformat == 8 and dtype in TEXT_TARGETS:
            log("we got a byte string: %s", Ellipsizer(data))
            if is_utf8_target(dtype):
                text = data.decode("utf8")
            else:
                text = bytestostr(data)
            self.set_clipboard_text(text)
        elif dformat == 8 and dtype.startswith("image/"):
            img_format = dtype.split("/")[-1]  # ie: 'png'
            self.set_clipboard_image(img_format, data)
        else:
            log("no handling: target=%s, dtype=%s, dformat=%s, data=%s",
                target, dtype, dformat, Ellipsizer(data))

    ############################################################################
    # setting the clipboard contents:
    # `SetClipboardData` can only ever add a format to the clipboard,
    # and the only way to remove one is `EmptyClipboard`, which removes them all.
    # So the formats are queued and set in a single batch,
    # and the clipboard is only emptied when we are claiming new contents.
    ############################################################################

    def replace_clipboard_contents(self) -> None:
        # the next batch of formats is new clipboard contents:
        # the clipboard must be emptied before they are set
        self.pending_replace = True

    def free_pending_formats(self) -> None:
        formats, self.pending_formats = self.pending_formats, {}
        self.pending_replace = False
        for fmt, handle in formats.items():
            free_clipboard_handle(fmt, handle)

    def queue_clipboard_formats(self, formats: dict[int, int]) -> None:
        # takes ownership of the memory handles given
        if not formats:
            return
        for fmt, handle in formats.items():
            # a newer handle for the same format supersedes the one already queued:
            if previous := self.pending_formats.get(fmt):
                free_clipboard_handle(fmt, previous)
            self.pending_formats[fmt] = handle
        log("queue_clipboard_formats(%s) pending=%s, replace=%s",
            csv(format_names(formats)), csv(format_names(self.pending_formats)), self.pending_replace)
        # we're going to alter the clipboard ourselves,
        # ignore owner change events until we're done,
        # this may take a while so ensure we do unblock eventually:
        self.cancel_unblock()
        self._block_owner_change = GLib.timeout_add(BLOCK_DELAY, self.remove_block)
        if not self.commit_timer:
            # collect every format queued before the next main loop iteration:
            self.commit_timer = GLib.idle_add(self.commit_clipboard_formats)

    def cancel_commit(self) -> None:
        if ct := self.commit_timer:
            self.commit_timer = 0
            GLib.source_remove(ct)

    def unblock_owner_change(self) -> None:
        if self._block_owner_change:
            # re-schedule it to run from the main loop,
            # once the clipboard events we caused have been processed:
            self.cancel_unblock()
            self._block_owner_change = GLib.idle_add(self.remove_block)

    def commit_clipboard_formats(self) -> bool:
        self.commit_timer = 0
        formats, self.pending_formats = self.pending_formats, {}
        replace, self.pending_replace = self.pending_replace, False
        if not formats:
            self.unblock_owner_change()
            return False
        log("commit_clipboard_formats() formats=%s, replace=%s", csv(format_names(formats)), replace)

        def set_clipboard_data() -> bool:
            # `SetClipboardData` requires us to own the clipboard,
            # which `EmptyClipboard` gives us - at the cost of removing every format:
            if replace or (GetClipboardOwner() or 0) != (self.window or 0):
                if not EmptyClipboard():
                    log("EmptyClipboard()=0 (%s)", WinError(GetLastError()))
                    # we still own every handle, so we can try again:
                    return False
                log("EmptyClipboard() done")
            # the most descriptive formats must be set first:
            for fmt in sorted(formats, key=format_priority):
                handle = formats[fmt]
                if SetClipboardData(fmt, handle):
                    log("SetClipboardData(%s, %#x) done", format_name(fmt), handle)
                    continue
                e = WinError(GetLastError())
                log("SetClipboardData(%s, %#x)=0 (%s)", format_name(fmt), handle, e)
                log.warn("Warning: failed to set the clipboard %r data", format_name(fmt))
                log.warn(" %s", e)
                # the system did not take ownership of this handle:
                free_clipboard_handle(fmt, handle)
            self.unblock_owner_change()
            # we may have emptied the clipboard: trying again would not help
            return True

        def set_clipboard_error(error_text="") -> None:
            log("set_clipboard_error(%s)", error_text)
            if error_text:
                log.warn("Warning: failed to set the clipboard data")
                log.warn(" %s", error_text)
            for fmt, handle in formats.items():
                free_clipboard_handle(fmt, handle)
            self.unblock_owner_change()

        self.with_clipboard_lock(set_clipboard_data, set_clipboard_error)
        return False

    def set_clipboard_image(self, img_format: str, img_data) -> None:
        from xpra.codecs.pillow.decoder import open_only
        try:
            img = open_only(img_data, IMAGE_FORMATS)
        except Exception as e:
            log("open_only(%s, %s)", Ellipsizer(img_data), IMAGE_FORMATS, exc_info=True)
            log.warn("Warning: rejecting %r clipboard image data", img_format)
            log.warn(" %s", e)
            return
        # use the format we actually detected, not the one the peer claims:
        img_format = (img.format or img_format).lower()
        image_formats: dict[int, int] = {}
        if COMPRESSED_IMAGES:
            # first save it as binary compressed data:
            fmt_name = LPCSTR(img_format.upper().encode("latin1") + b"\0")  # ie: "PNG"
            fmt = RegisterClipboardFormatA(fmt_name)
            if fmt:
                try:
                    image_formats[fmt] = alloc_global(img_data)
                except RuntimeError as e:
                    log("alloc_global(%s)", Ellipsizer(img_data), exc_info=True)
                    log.error("Error: cannot copy %i bytes of %r data", len(img_data), img_format)
                    log.estr(e)
        try:
            if bitmap := image_to_bitmap(img):
                image_formats[win32con.CF_BITMAP] = bitmap
        except Exception as e:
            log("image_to_bitmap(%s)", img, exc_info=True)
            log.error("Error: cannot convert %r data to a bitmap", img_format)
            log.estr(e)
            # don't leak the handles we allocated above:
            for fmt, handle in image_formats.items():
                free_clipboard_handle(fmt, handle)
            return
        self.queue_clipboard_formats(image_formats)

    def set_clipboard_html(self, html_data) -> None:
        if isinstance(html_data, str):
            html_data = html_data.encode("utf8")
        cf_html = wrap_CF_HTML(html_data)
        fmt = RegisterClipboardFormatA(LPCSTR(CF_HTML_NAME + b"\0"))
        if not fmt:
            set_err("failed to register the 'HTML Format' clipboard format")
            return
        try:
            buf = alloc_global(cf_html)
        except RuntimeError as e:
            set_err(str(e))
            return
        log("GlobalAlloc buf=%#x for %i bytes of HTML Format data", buf, len(cf_html))
        self.queue_clipboard_formats({fmt: buf})

    def get_clipboard_text(self, utf8, callback: Callable[[str | bytes], []], errback: Callable[[str], []]):
        def get_text() -> bool:
            formats = get_clipboard_formats()
            matching = []
            for u in (utf8, not utf8):
                if u:
                    fmts = [win32con.CF_UNICODETEXT]
                else:
                    fmts = [win32con.CF_TEXT, win32con.CF_OEMTEXT]
                matching += [fmt for fmt in formats if fmt in fmts]
            log("supported formats: %s (prefer utf8: %s)", csv(format_names(matching)), utf8)
            if not matching:
                message = "no supported formats, only: %s" % csv(format_names(formats))
                log(message)
                errback(message)
                return True
            data_handle = None
            fmt = None
            for fmt in matching:
                data_handle = GetClipboardData(fmt)
                log("GetClipboardData(%s)=%#x", format_name(fmt), data_handle or 0)
                if data_handle:
                    break
            if not data_handle:
                log("no valid data handle using %s (may try again)", csv(format_names(matching)))
                return False
            data = GlobalLock(data_handle)
            if not data:
                log("failed to lock data handle %#x (may try again)", data_handle)
                return False
            log("got data handle lock %#x for format '%s'", data, format_name(fmt))
            try:
                if fmt == win32con.CF_UNICODETEXT:
                    try:
                        v = w_to_utf8(data)
                    except Exception as e:
                        log("w_to_utf8(..)", exc_info=True)
                        errback(str(e))
                        return True
                    callback(v)
                    return True
                # CF_TEXT or CF_OEMTEXT:
                astr = cast(data, LPCSTR)
                s = astr.value.decode("latin1")
                if CONVERT_LINE_ENDINGS:
                    s = s.replace("\r\n", "\n")
                b = s.encode("latin1")
                ulen = len(b)
                if ulen > MAX_CLIPBOARD_PACKET_SIZE:
                    errback("text data is too large: %i characters" % ulen)
                    return True
                log("got %i bytes of TEXT data: %s", len(b), Ellipsizer(b))
                callback(b)
                return True
            finally:
                # `GlobalUnlock` takes the handle, not the pointer returned by `GlobalLock`:
                GlobalUnlock(data_handle)

        self.with_clipboard_lock(get_text, errback)

    def set_clipboard_text(self, text: str) -> None:
        if CONVERT_LINE_ENDINGS:
            text = text.replace("\n", "\r\n")
        # `CF_UNICODETEXT` data is UTF-16 and must be NUL terminated:
        try:
            buf = alloc_global(text.encode("utf-16-le") + b"\0\0")
        except (RuntimeError, UnicodeEncodeError) as e:
            set_err(str(e))
            return
        log("GlobalAlloc buf=%#x for %i characters", buf, len(text))
        self.queue_clipboard_formats({win32con.CF_UNICODETEXT: buf})

    def __repr__(self):
        return "Win32ClipboardProxy"


class Win32PrimaryProxy(PrimaryProxyMixin, Win32ClipboardProxy):
    """
    The `PRIMARY` selection does not exist on MS Windows,
    see `PrimaryProxyMixin`
    """

    def __init__(self, window, selection, send_clipboard_request_handler, send_clipboard_token_handler,
                 set_clipboard_text: Callable[[str], None]):
        self.init_primary(set_clipboard_text)
        super().__init__(window, selection, send_clipboard_request_handler, send_clipboard_token_handler)

    def __repr__(self):
        return "Win32PrimaryProxy"


class Win32Clipboard(PrimaryHelperMixin, ClipboardTimeoutHelper):
    """
        Use Native win32 API to access the clipboard
    """

    def __init__(self, send_packet_cb, progress_cb=noop, **kwargs):
        self.init_window()
        super().__init__(send_packet_cb, progress_cb, **kwargs)
        # the OS requests the data as soon as we claim the clipboard,
        # so we must ask the peer to send it with the token.
        # `PRIMARY` is excluded: it is only ever saved to the `CLIPBOARD` selection,
        # and it changes far too often to request its contents every time:
        self.local_greedy = tuple(x for x in self.local_selections if x != "PRIMARY")
        if "XPRA_CLIPBOARD_PREFERRED_TARGETS" not in os.environ:
            self.local_preferred_targets = tuple(dict.fromkeys(PREFERRED_TARGETS + WIN32_IMAGE_TARGETS))

    def init_window(self) -> None:
        log("Win32Clipboard.init_window() creating clipboard window class and instance")
        self.wndclass = WNDCLASSEX()
        self.wndclass.cbSize = sizeof(WNDCLASSEX)
        self.wndclass.lpfnWndProc = WNDPROC(self.wnd_proc)
        self.wndclass.style = win32con.CS_GLOBALCLASS
        self.wndclass.hInstance = GetModuleHandleA(0)
        self.wndclass.lpszClassName = CLIPBOARD_WINDOW_CLASS_NAME
        self.wndclass_handle = RegisterClassExW(byref(self.wndclass))
        log("RegisterClassExA(%s)=%#x", self.wndclass.lpszClassName, self.wndclass_handle)
        if self.wndclass_handle == 0:
            raise WinError()
        style = win32con.WS_CAPTION  # win32con.WS_OVERLAPPED
        self.window = CreateWindowExW(0, self.wndclass_handle, "Clipboard", style,
                                      0, 0, win32con.CW_USEDEFAULT, win32con.CW_USEDEFAULT,
                                      win32con.HWND_MESSAGE, 0, self.wndclass.hInstance, None)
        log("clipboard window=%#x", self.window)
        if not self.window:
            raise WinError()
        if not AddClipboardFormatListener(self.window):
            log.warn("Warning: failed to setup clipboard format listener")
            log.warn(" %s", get_last_error())

    def wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        r = DefWindowProcW(hwnd, msg, wparam, lparam)
        if msg not in CLIPBOARD_EVENTS:
            return r
        owner = GetClipboardOwner()
        log("clipboard event: %s, current owner: %s",
            CLIPBOARD_EVENTS.get(msg), get_owner_info(owner, self.window))
        if msg == WM_CLIPBOARDUPDATE and owner != self.window:
            owner = GetClipboardOwner()
            owner_info = get_owner_info(owner, self.window)
            if is_blocklisted(owner_info):
                # ie: don't try to sync from VirtualBox
                log("CLIPBOARDUPDATE coming from '%s' ignored", owner_info)
                return r
            min_delay = NOSYNC_DELAY if is_syncdelay(owner_info) else 0
            log("CLIPBOARDUPDATE coming from '%s', min_delay=%i", owner_info, min_delay)
            # a local clipboard change takes precedence
            # over any remote `PRIMARY` contents we were about to fetch:
            self.cancel_primary_request()
            for proxy in self._clipboard_proxies.values():
                if proxy._can_send and not proxy._block_owner_change:
                    proxy._clipboard_origin = ""
                    proxy.schedule_emit_token(min_delay)
        return r

    def cleanup(self) -> None:
        super().cleanup()
        self.cleanup_window()

    def cleanup_window(self) -> None:
        if w := self.window:
            self.window = None
            RemoveClipboardFormatListener(w)
            DestroyWindow(w)
        if self.wndclass_handle:
            self.wndclass = None
            self.wndclass_handle = 0
            UnregisterClassW(CLIPBOARD_WINDOW_CLASS_NAME, GetModuleHandleA(0))

    def make_proxy(self, selection: str) -> Win32ClipboardProxy:
        if selection == "PRIMARY":
            proxy = Win32PrimaryProxy(self.window, selection,
                                      self._send_clipboard_request_handler, self._send_clipboard_token_handler,
                                      self.set_local_clipboard_text)
            self.primary_proxy = proxy
        else:
            proxy = Win32ClipboardProxy(self.window, selection,
                                        self._send_clipboard_request_handler, self._send_clipboard_token_handler)
        proxy.set_want_targets(self.proxy_want_targets(selection))
        proxy.set_direction(self.can_send, self.can_receive)
        return proxy

    def set_local_clipboard_text(self, text: str) -> None:
        # this is used to save the remote `PRIMARY` selection to the local `CLIPBOARD`:
        # we go through the `CLIPBOARD` proxy so that it blocks its own owner change events
        # and we don't end up claiming the `CLIPBOARD` selection with this data
        proxy = self._clipboard_proxies.get("CLIPBOARD")
        if not proxy:
            log.warn("Warning: no 'CLIPBOARD' proxy to save the 'PRIMARY' selection to")
            return
        # this text is unrelated to whatever the `CLIPBOARD` selection was holding:
        proxy.replace_clipboard_contents()
        proxy.set_clipboard_text(text)

    ############################################################################
    # just pass ATOM targets through
    # (we use them internally as strings)
    ############################################################################
    def _munge_wire_selection_to_raw(self, encoding, dtype, dformat, data) -> bytes | str:
        if encoding == "atoms":
            return _filter_targets(data)
        return super()._munge_wire_selection_to_raw(encoding, dtype, dformat, data)

    def _munge_raw_selection_to_wire(self, target, dtype, dformat, data) -> tuple[Any, Any]:
        if dtype == "ATOM":
            assert isinstance(data, (tuple, list))
            return "atoms", _filter_targets(data)
        return super()._munge_raw_selection_to_wire(target, dtype, dformat, data)


def set_err(msg: str) -> None:
    log.warn("Warning: cannot set clipboard value")
    log.warn(" %s", msg)


def clear_error(error_text="") -> None:
    log.warn("Warning: failed to clear the clipboard")
    if error_text:
        log.warn(" %s", error_text)
