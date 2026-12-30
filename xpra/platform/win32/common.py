#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2017 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Any

from ctypes import (
    WinDLL, WINFUNCTYPE, WinError, GetLastError, get_last_error,  # @UnresolvedImport
    POINTER, Structure, Union,
    c_ulong, c_ushort, c_ubyte, c_int, c_void_p, c_size_t, c_ssize_t, c_char,
    byref, sizeof,
)
from ctypes.wintypes import (
    HWND, DWORD, WPARAM, LPARAM, HDC, HMONITOR, HMODULE,
    SHORT, ATOM, RECT, POINT, MAX_PATH, WCHAR, BYTE,
    HANDLE, LPSTR, LPCWSTR, UINT, INT, BOOL, WORD, HGDIOBJ, HRGN,
    LONG, LPVOID, HBITMAP, LPCSTR, LPWSTR, HWINSTA,
    HINSTANCE, HMENU, ULONG, HHOOK, LPMSG,
    LCID, HKL, ULARGE_INTEGER,
)

from xpra.util.cfunc import makefunc

# imported from this module but not used here:
assert GetLastError

LPCTSTR = LPCSTR
# pointer-sized, `c_long` is always 32-bit on MS Windows:
LRESULT = c_ssize_t
DEVMODE = c_void_p
PDWORD = POINTER(DWORD)
LPDWORD = POINTER(DWORD)
PBYTE = POINTER(BYTE)
HCURSOR = HANDLE
HICON = HANDLE
HBRUSH = HANDLE
LANGID = WORD


class CURSORINFO(Structure):
    __slots__ = ()
    _fields_ = [
        ("cbSize", DWORD),
        ("flags", DWORD),
        ("hCursor", HCURSOR),
        ("ptScreenPos", POINT),
    ]


class ICONINFO(Structure):
    __slots__ = ()
    _fields_ = [
        ("fIcon", BOOL),
        ("xHotspot", DWORD),
        ("yHotspot", DWORD),
        ("hbmMask", HBITMAP),
        ("hbmColor", HBITMAP),
    ]


PICONINFO = POINTER(ICONINFO)


# noinspection PyTypeChecker
class ICONINFOEXA(Structure):
    __slots__ = ()
    _fields_ = [
        ("cbSize", DWORD),
        ("fIcon", BOOL),
        ("xHotspot", DWORD),
        ("yHotspot", DWORD),
        ("hbmMask", HBITMAP),
        ("hbmColor", HBITMAP),
        ("wResID", WORD),
        ("sxModName", c_char * MAX_PATH),
        ("szResName", c_char * MAX_PATH),
    ]


PICONINFOEXA = POINTER(ICONINFOEXA)


# noinspection PyTypeChecker
class ICONINFOEXW(Structure):
    __slots__ = ()
    _fields_ = [
        ("cbSize", DWORD),
        ("fIcon", BOOL),
        ("xHotspot", DWORD),
        ("yHotspot", DWORD),
        ("hbmMask", HBITMAP),
        ("hbmColor", HBITMAP),
        ("wResID", WORD),
        ("sxModName", WCHAR * MAX_PATH),
        ("szResName", WCHAR * MAX_PATH),
    ]


PICONINFOEXW = POINTER(ICONINFOEXW)


class Bitmap(Structure):
    __slots__ = ()
    _fields_ = [
        ("bmType", LONG),
        ("bmWidth", LONG),
        ("bmHeight", LONG),
        ("bmWidthBytes", LONG),
        ("bmPlanes", WORD),
        ("bmBitsPixel", WORD),
        ("bmBits", LPVOID)
    ]


class CIEXYZ(Structure):
    __slots__ = ()
    _fields_ = [
        ('ciexyzX', DWORD),
        ('ciexyzY', DWORD),
        ('ciexyzZ', DWORD),
    ]


class CIEXYZTRIPLE(Structure):
    __slots__ = ()
    _fields_ = [
        ('ciexyzRed', CIEXYZ),
        ('ciexyzBlue', CIEXYZ),
        ('ciexyzGreen', CIEXYZ),
    ]


class BITMAPINFOHEADER(Structure):
    __slots__ = ()
    _fields_ = [
        ("biSize", DWORD),
        ("biWidth", LONG),
        ("biHeight", LONG),
        ("biPlanes", WORD),
        ("biBitCount", WORD),
        ("biCompression", DWORD),
        ("biSizeImage", DWORD),
        ("biXPelsPerMeter", LONG),
        ("biYPelsPerMeter", LONG),
        ("biClrUsed", DWORD),
        ("biClrImportant", DWORD),
    ]


PBITMAPINFOHEADER = POINTER(BITMAPINFOHEADER)


class BITMAPINFO(Structure):
    __slots__ = ()
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", DWORD),
    ]


PBITMAPINFO = POINTER(BITMAPINFO)


class BITMAPV5HEADER(Structure):
    __slots__ = ()
    _fields_ = [
        ('bV5Size', DWORD),
        ('bV5Width', LONG),
        ('bV5Height', LONG),
        ('bV5Planes', WORD),
        ('bV5BitCount', WORD),
        ('bV5Compression', DWORD),
        ('bV5SizeImage', DWORD),
        ('bV5XPelsPerMeter', LONG),
        ('bV5YPelsPerMeter', LONG),
        ('bV5ClrUsed', DWORD),
        ('bV5ClrImportant', DWORD),
        ('bV5RedMask', DWORD),
        ('bV5GreenMask', DWORD),
        ('bV5BlueMask', DWORD),
        ('bV5AlphaMask', DWORD),
        ('bV5CSType', DWORD),
        ('bV5Endpoints', CIEXYZTRIPLE),
        ('bV5GammaRed', DWORD),
        ('bV5GammaGreen', DWORD),
        ('bV5GammaBlue', DWORD),
        ('bV5Intent', DWORD),
        ('bV5ProfileData', DWORD),
        ('bV5ProfileSize', DWORD),
        ('bV5Reserved', DWORD),
    ]


PBITMAPV5HEADER = POINTER(BITMAPV5HEADER)


class MINMAXINFO(Structure):
    __slots__ = ()
    _fields_ = [
        ("ptReserved", POINT),
        ("ptMaxSize", POINT),
        ("ptMaxPosition", POINT),
        ("ptMinTrackSize", POINT),
        ("ptMaxTrackSize", POINT),
    ]


class WINDOWPOS(Structure):
    __slots__ = ()
    _fields_ = [
        ("hwnd", HWND),
        ("hwndInsertAfter", HWND),
        ("x", c_int),
        ("y", c_int),
        ("cx", c_int),
        ("cy", c_int),
        ("flags", UINT),
    ]


class FLASHWINFO(Structure):
    __slots__ = ()
    _fields_ = [
        ("cbSize", UINT),
        ("hwnd", HWND),
        ("dwFlags", DWORD),
        ("uCount", UINT),
        ("dwTimeout", DWORD),
    ]


class WINDOWPLACEMENT(Structure):
    __slots__ = ()
    _fields_ = [
        ('flags', UINT),
        ('showCmd', UINT),
        ('ptMinPosition', POINT),
        ('ptMaxPosition', POINT),
        ('rcNormalPosition', RECT),
        ('rcDevice', RECT),
    ]


PWINDOWPLACEMENT = POINTER(WINDOWPLACEMENT)

CCHDEVICENAME = 32


class MONITORINFOEX(Structure):
    __slots__ = ()

    # noinspection PyTypeChecker
    _fields_ = [
        ('cbSize', DWORD),
        ('rcMonitor', RECT),
        ('rcWork', RECT),
        ('dwFlags', DWORD),
        ('szDevice', WCHAR * CCHDEVICENAME),
    ]


class SECURITY_ATTRIBUTES(Structure):
    __slots__ = ()
    _fields_ = [
        ("nLength", c_int),
        ("lpSecurityDescriptor", c_void_p),
        ("bInheritHandle", c_int),
    ]


LPSECURITY_ATTRIBUTES = POINTER(SECURITY_ATTRIBUTES)


class MEMORYSTATUSEX(Structure):
    __slots__ = ()
    _fields_ = [
        ("dwLength", DWORD),
        ("dwMemoryLoad", DWORD),
        ("ullTotalPhys", ULARGE_INTEGER),
        ("ullAvailPhys", ULARGE_INTEGER),
        ("ullTotalPageFile", ULARGE_INTEGER),
        ("ullAvailPageFile", ULARGE_INTEGER),
        ("ullTotalVirtual", ULARGE_INTEGER),
        ("ullAvailVirtual", ULARGE_INTEGER),
        ("ullAvailExtendedVirtual", ULARGE_INTEGER),
    ]


PMEMORYSTATUSEX = POINTER(MEMORYSTATUSEX)


def GetMonitorInfo(hmonitor) -> dict[str, Any]:
    info = MONITORINFOEX()
    info.szDevice = ""
    info.cbSize = sizeof(MONITORINFOEX)
    if not GetMonitorInfoW(hmonitor, byref(info)):
        raise WinError(get_last_error())
    monitor = info.rcMonitor.left, info.rcMonitor.top, info.rcMonitor.right, info.rcMonitor.bottom
    work = info.rcWork.left, info.rcWork.top, info.rcWork.right, info.rcWork.bottom
    return {
        "Work": work,
        "Monitor": monitor,
        "Flags": info.dwFlags,
        "Device": info.szDevice or "",
    }


kernel32 = WinDLL("kernel32", use_last_error=True)
LocalFree = makefunc(kernel32.LocalFree, [LPVOID], LPVOID)
FormatMessageW = makefunc(kernel32.FormatMessageW, [DWORD, LPVOID, DWORD, DWORD, LPVOID, DWORD, LPVOID], DWORD)
GetCurrentThreadId = makefunc(kernel32.GetCurrentThreadId, [], DWORD)
SetConsoleTitleA = makefunc(kernel32.SetConsoleTitleA, [LPCTSTR], INT)
GetModuleHandleA = makefunc(kernel32.GetModuleHandleA, [LPCSTR], HMODULE)
GetModuleHandleExA = makefunc(kernel32.GetModuleHandleExA, [DWORD, LPCSTR, POINTER(HMODULE)], BOOL)
ConsoleCtrlHandler = WINFUNCTYPE(BOOL, DWORD)
SetConsoleCtrlHandler = makefunc(kernel32.SetConsoleCtrlHandler, (ConsoleCtrlHandler, BOOL), BOOL)
GetComputerNameW = makefunc(kernel32.GetComputerNameW, [LPWSTR, LPDWORD], BOOL)
LCIDToLocaleName = makefunc(kernel32.LCIDToLocaleName, [DWORD, LPWSTR, INT, DWORD], INT)
GetCurrentProcess = makefunc(kernel32.GetCurrentProcess, [], HANDLE)
TerminateProcess = makefunc(kernel32.TerminateProcess, [HANDLE, UINT], BOOL)
HeapAlloc = makefunc(kernel32.HeapAlloc, [HANDLE, DWORD, c_size_t], LPVOID)
GetProcessHeap = makefunc(kernel32.GetProcessHeap, [], HANDLE)
CloseHandle = makefunc(kernel32.CloseHandle, [HANDLE], BOOL)
FILE_MAP_WRITE = 0x0002
FILE_MAP_READ = 0x0004
OpenFileMappingW = makefunc(kernel32.OpenFileMappingW, [DWORD, BOOL, LPCWSTR], HANDLE)
GetProductInfo = makefunc(kernel32.GetProductInfo, [DWORD, DWORD, DWORD, DWORD, PDWORD], BOOL)
GetPhysicallyInstalledSystemMemory = makefunc(kernel32.GetPhysicallyInstalledSystemMemory, [
    POINTER(ULARGE_INTEGER),
], BOOL)
GlobalMemoryStatusEx = makefunc(kernel32.GlobalMemoryStatusEx, [PMEMORYSTATUSEX], BOOL)
GetStdHandle = WINFUNCTYPE(HANDLE, DWORD)(("GetStdHandle", kernel32))
HGLOBAL = HANDLE
GlobalAlloc = makefunc(kernel32.GlobalAlloc, [UINT, c_size_t], HGLOBAL)
GlobalFree = makefunc(kernel32.GlobalFree, [HGLOBAL], HGLOBAL)
GlobalLock = makefunc(kernel32.GlobalLock, [HGLOBAL], LPVOID)
GlobalSize = makefunc(kernel32.GlobalSize, [HGLOBAL], c_size_t)
GlobalUnlock = makefunc(kernel32.GlobalUnlock, [HGLOBAL], BOOL)
WideCharToMultiByte = makefunc(kernel32.WideCharToMultiByte, [
    UINT, DWORD, LPCWSTR, c_int, c_void_p, c_int, LPCSTR, POINTER(BOOL),
], c_int)
MultiByteToWideChar = makefunc(kernel32.MultiByteToWideChar, [UINT, DWORD, LPCSTR, c_int, LPWSTR, c_int], c_int)
WTSGetActiveConsoleSessionId = makefunc(kernel32.WTSGetActiveConsoleSessionId, [], DWORD)
QueryFullProcessImageNameA = makefunc(kernel32.QueryFullProcessImageNameA, [HANDLE, DWORD, LPSTR, PDWORD], BOOL)
OpenProcess = makefunc(kernel32.OpenProcess, [DWORD, BOOL, DWORD], HANDLE)
GetThreadLocale = makefunc(kernel32.GetThreadLocale, [], LCID)
GetUserDefaultUILanguage = makefunc(kernel32.GetUserDefaultUILanguage, [], LANGID)
CreateEventA = makefunc(kernel32.CreateEventA, [LPSECURITY_ATTRIBUTES, BOOL, BOOL, LPCSTR], HANDLE)
CreateEventW = makefunc(kernel32.CreateEventW, [LPVOID, BOOL, BOOL, LPCWSTR], HANDLE)
SetEvent = makefunc(kernel32.SetEvent, [HANDLE], BOOL)

user32 = WinDLL("user32", use_last_error=True)
UnregisterClassA = makefunc(user32.UnregisterClassA, [LPCSTR, HINSTANCE], BOOL)
UnregisterClassW = makefunc(user32.UnregisterClassW, [LPCWSTR, HINSTANCE], BOOL)
CreateWindowExA = makefunc(user32.CreateWindowExA, [
    DWORD, ATOM, LPCSTR, DWORD, c_int, c_int, c_int, c_int, HWND, HMENU, HINSTANCE, LPVOID,
], HWND)
CreateWindowExW = makefunc(user32.CreateWindowExW, [
    DWORD, ATOM, LPCWSTR, DWORD, c_int, c_int, c_int, c_int, HWND, HMENU, HINSTANCE, LPVOID,
], HWND)
DestroyWindow = makefunc(user32.DestroyWindow, [HWND], BOOL)
DefWindowProcA = makefunc(user32.DefWindowProcA, [HWND, UINT, WPARAM, LPARAM], LRESULT)
DefWindowProcW = makefunc(user32.DefWindowProcW, [HWND, UINT, WPARAM, LPARAM], LRESULT)
WNDPROC = WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)
CallWindowProcW = makefunc(user32.CallWindowProcW, [WNDPROC, HWND, UINT, WPARAM, LPARAM], LRESULT)
InvalidateRect = makefunc(user32.InvalidateRect, [HWND, POINTER(RECT), BOOL], BOOL)
MessageBoxA = makefunc(user32.MessageBoxA, [HWND, LPCTSTR, LPCTSTR, UINT], INT)
GetSystemMetrics = makefunc(user32.GetSystemMetrics, [INT], INT)
SetWindowLongA = makefunc(user32.SetWindowLongA, [HWND, INT, LONG], LONG)
SetWindowLongW = makefunc(user32.SetWindowLongW, [HWND, INT, WNDPROC], LONG)
GetWindowLongA = makefunc(user32.GetWindowLongA, [HWND, INT], LONG)
GetWindowLongW = makefunc(user32.GetWindowLongW, [HWND, INT], LONG)
# Pointer-sized variants required on 64-bit Windows to install a wndproc subclass.
# SetWindowLongW with GWL_WNDPROC silently fails on Win64 because the wndproc
# pointer is 64-bit but the function only stores 32-bit values.
LONG_PTR = c_ssize_t
try:
    SetWindowLongPtrW = makefunc(user32.SetWindowLongPtrW, [HWND, INT, WNDPROC], LONG_PTR)
    GetWindowLongPtrW = makefunc(user32.GetWindowLongPtrW, [HWND, INT], LONG_PTR)
except AttributeError:
    # 32-bit Windows fallback: SetWindowLongPtrW doesn't exist, use the 32-bit variants
    SetWindowLongPtrW = SetWindowLongW
    GetWindowLongPtrW = GetWindowLongW
# separate, independently-typed binding for setting arbitrary pointer-sized values
# (ie: GWLP_HWNDPARENT), do not reuse `SetWindowLongPtrW` above: its argtypes are
# fixed to WNDPROC for the GWL_WNDPROC subclassing use case in `window_hooks.py`
GWLP_HWNDPARENT = -8
try:
    SetWindowLongPtrValueW = WINFUNCTYPE(LONG_PTR, HWND, INT, LONG_PTR)(("SetWindowLongPtrW", user32))
    GetWindowLongPtrValueW = WINFUNCTYPE(LONG_PTR, HWND, INT)(("GetWindowLongPtrW", user32))
except AttributeError:
    # 32-bit Windows fallback: SetWindowLongPtrW doesn't exist, use the 32-bit variants
    SetWindowLongPtrValueW = WINFUNCTYPE(LONG, HWND, INT, LONG)(("SetWindowLongW", user32))
    GetWindowLongPtrValueW = WINFUNCTYPE(LONG, HWND, INT)(("GetWindowLongW", user32))
SetWindowPos = makefunc(user32.SetWindowPos, [HWND, HWND, INT, INT, INT, INT, UINT], BOOL)
AdjustWindowRectEx = makefunc(user32.AdjustWindowRectEx, [POINTER(RECT), DWORD, BOOL, DWORD], BOOL)
GetMenu = makefunc(user32.GetMenu, [HWND], HMENU)
ClipCursor = makefunc(user32.ClipCursor, [POINTER(RECT)], BOOL)
GetCursorPos = makefunc(user32.GetCursorPos, [POINTER(POINT)], BOOL)
SetCursorPos = makefunc(user32.SetCursorPos, [INT, INT], BOOL)
LoadCursor = makefunc(user32.LoadCursorA, [HINSTANCE, INT], HCURSOR)
GetPhysicalCursorPos = makefunc(user32.GetPhysicalCursorPos, [POINTER(POINT)], BOOL)
SetPhysicalCursorPos = makefunc(user32.SetPhysicalCursorPos, [INT, INT], BOOL)
SetCursor = makefunc(user32.SetCursor, [HCURSOR], HCURSOR)
GetCursor = makefunc(user32.GetCursor, [], HCURSOR)
DestroyCursor = makefunc(user32.DestroyCursor, [HCURSOR], BOOL)
WindowFromPoint = makefunc(user32.WindowFromPoint, [POINT], HWND)
IsWindow = makefunc(user32.IsWindow, [HWND], BOOL)
GetCursorInfo = makefunc(user32.GetCursorInfo, [POINTER(CURSORINFO)], BOOL)
LogicalToPhysicalPoint = makefunc(user32.LogicalToPhysicalPoint, [HWND, POINTER(POINT)], BOOL)
SendMessageA = makefunc(user32.SendMessageA, [HWND, UINT, WPARAM, LPARAM], LRESULT)
SendMessageW = makefunc(user32.SendMessageW, [HWND, UINT, WPARAM, LPARAM], LRESULT)
PostMessageA = makefunc(user32.PostMessageA, [HWND, UINT, WPARAM, LPARAM], BOOL)
PostMessageW = makefunc(user32.PostMessageW, [HWND, UINT, WPARAM, LPARAM], BOOL)
ReleaseCapture = makefunc(user32.ReleaseCapture, [], BOOL)
SetCapture = makefunc(user32.SetCapture, [HWND], HWND)
GetCapture = makefunc(user32.GetCapture, [], HWND)
FindWindowA = makefunc(user32.FindWindowA, [LPCSTR, LPCSTR], HWND)
GetWindowRect = makefunc(user32.GetWindowRect, [HWND, POINTER(RECT)], BOOL)
GetClientRect = makefunc(user32.GetClientRect, [HWND, POINTER(RECT)], BOOL)
SetTimer = makefunc(user32.SetTimer, [HWND, c_size_t, UINT, c_void_p], c_size_t)
KillTimer = makefunc(user32.KillTimer, [HWND, c_size_t], BOOL)
GetDoubleClickTime = makefunc(user32.GetDoubleClickTime, [], UINT)
_EnumDisplayMonitors = user32.EnumDisplayMonitors
MonitorFromWindow = makefunc(user32.MonitorFromWindow, [HWND, DWORD], HMONITOR)
GetMonitorInfoW = makefunc(user32.GetMonitorInfoW, [HMONITOR, POINTER(MONITORINFOEX)], BOOL)
UnhookWindowsHookEx = makefunc(user32.UnhookWindowsHookEx, [HHOOK], BOOL)
CallNextHookEx = makefunc(user32.CallNextHookEx, [HHOOK, INT, WPARAM, LPARAM], LRESULT)
SetWindowsHookExA = makefunc(user32.SetWindowsHookExA, [INT, HANDLE, HINSTANCE, DWORD], HHOOK)
HWINEVENTHOOK = HANDLE
# (hWinEventHook, event, hwnd, idObject, idChild, idEventThread, dwmsEventTime):
WINEVENTPROC = WINFUNCTYPE(None, HWINEVENTHOOK, DWORD, HWND, LONG, LONG, DWORD, DWORD)
SetWinEventHook = makefunc(user32.SetWinEventHook, [
    DWORD, DWORD, HMODULE, WINEVENTPROC, DWORD, DWORD, DWORD,
], HWINEVENTHOOK)
UnhookWinEvent = makefunc(user32.UnhookWinEvent, [HWINEVENTHOOK], BOOL)
GetMessageA = makefunc(user32.GetMessageA, [LPMSG, HWND, UINT, UINT], BOOL)
PeekMessageW = makefunc(user32.PeekMessageW, [LPMSG, HWND, UINT, UINT, UINT], BOOL)
GetMessageTime = makefunc(user32.GetMessageTime, [], LONG)
TranslateMessage = makefunc(user32.TranslateMessage, [LPMSG], BOOL)
DispatchMessageA = makefunc(user32.DispatchMessageA, [LPMSG], LRESULT)
DispatchMessageW = makefunc(user32.DispatchMessageW, [LPMSG], LRESULT)
MapVirtualKeyW = makefunc(user32.MapVirtualKeyW, [UINT, UINT], UINT)
GetKeyboardState = makefunc(user32.GetKeyboardState, [PBYTE], BOOL)
SetKeyboardState = makefunc(user32.SetKeyboardState, [PBYTE], BOOL)
GetAsyncKeyState = makefunc(user32.GetAsyncKeyState, [INT], SHORT)
VkKeyScanW = makefunc(user32.VkKeyScanW, [WCHAR], SHORT)
VkKeyScanExW = makefunc(user32.VkKeyScanExW, [WCHAR, HKL], SHORT)
MapVirtualKeyExW = makefunc(user32.MapVirtualKeyExW, [UINT, UINT, HKL], UINT)
ToUnicodeEx = makefunc(user32.ToUnicodeEx, [UINT, UINT, PBYTE, LPWSTR, c_int, UINT, HKL], c_int)

ULONG_PTR = c_size_t
keybd_event = makefunc(user32.keybd_event, [BYTE, BYTE, DWORD, ULONG_PTR], None)


class MOUSEINPUT(Structure):
    __slots__ = ()
    _fields_ = [
        ("dx", LONG),
        ("dy", LONG),
        ("mouseData", DWORD),
        ("dwFlags", DWORD),
        ("time", DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(Structure):
    __slots__ = ()
    _fields_ = [
        ("wVk", WORD),
        ("wScan", WORD),
        ("dwFlags", DWORD),
        ("time", DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(Structure):
    __slots__ = ()
    _fields_ = [
        ("uMsg", DWORD),
        ("wParamL", WORD),
        ("wParamH", WORD),
    ]


class _INPUT_UNION(Union):
    __slots__ = ()
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(Structure):
    __slots__ = ()
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", DWORD),
        ("u", _INPUT_UNION),
    ]


SendInput = makefunc(user32.SendInput, [UINT, POINTER(INPUT), INT], UINT)
GetKeyState = makefunc(user32.GetKeyState, [INT], SHORT)
GetKeyboardLayout = makefunc(user32.GetKeyboardLayout, [DWORD], HKL)
# noinspection PyTypeChecker
GetKeyboardLayoutList = makefunc(user32.GetKeyboardLayoutList, [c_int, POINTER(HANDLE * 32)], int)
GetKeyboardLayoutName = makefunc(user32.GetKeyboardLayoutNameA, [LPSTR], BOOL)
ActivateKeyboardLayout = makefunc(user32.ActivateKeyboardLayout, [HKL, UINT], HKL)
SystemParametersInfoA = makefunc(user32.SystemParametersInfoA, [UINT, UINT, LPVOID, UINT], BOOL)
EnumWindowsProc = WINFUNCTYPE(BOOL, HWND, LPARAM)
EnumWindows = makefunc(user32.EnumWindows, [EnumWindowsProc, LPARAM], BOOL)
IsWindowVisible = makefunc(user32.IsWindowVisible, [HWND], BOOL)
GetWindowThreadProcessId = makefunc(user32.GetWindowThreadProcessId, [HWND, LPDWORD], DWORD)
GetDesktopWindow = makefunc(user32.GetDesktopWindow, [], HWND)
GetWindowDC = makefunc(user32.GetWindowDC, [HWND], HDC)
mouse_event = makefunc(user32.mouse_event, [DWORD, DWORD, DWORD, DWORD, ULONG_PTR], None)
ToUnicode = makefunc(user32.ToUnicode, [UINT, UINT, PBYTE, LPWSTR, c_int, UINT], c_int)
MessageBeep = makefunc(user32.MessageBeep, [UINT], BOOL)
ScreenToClient = makefunc(user32.ScreenToClient, [HWND, POINTER(POINT)], BOOL)
ClientToScreen = makefunc(user32.ClientToScreen, [HWND, POINTER(POINT)], BOOL)
SetWindowTextA = makefunc(user32.SetWindowTextA, [HWND, LPCTSTR], BOOL)
SetWindowTextW = makefunc(user32.SetWindowTextW, [HWND, LPCWSTR], BOOL)
GetWindowPlacement = makefunc(user32.GetWindowPlacement, [HWND, PWINDOWPLACEMENT], BOOL)

# the name can also be an int, so this can't be `LPCSTR`:
LoadIconA = makefunc(user32.LoadIconA, [HINSTANCE, LPVOID], HICON)
RegisterWindowMessageA = makefunc(user32.RegisterWindowMessageA, [LPCSTR], UINT)
ShowWindow = makefunc(user32.ShowWindow, [HWND, INT], BOOL)
UpdateWindow = makefunc(user32.UpdateWindow, [HWND], BOOL)
DestroyIcon = makefunc(user32.DestroyIcon, [HICON], BOOL)
LoadImageW = makefunc(user32.LoadImageW, [HINSTANCE, LPCWSTR, UINT, INT, INT, UINT], HANDLE)
CreateIconIndirect = makefunc(user32.CreateIconIndirect, [PICONINFO], HICON)
GetDC = makefunc(user32.GetDC, [HWND], HDC)
ReleaseDC = makefunc(user32.ReleaseDC, [HWND, HDC], c_int)
DrawIcon = makefunc(user32.DrawIcon, [HDC, INT, INT, HICON], BOOL)
DrawIconEx = makefunc(user32.DrawIconEx, [HDC, INT, INT, HICON, INT, INT, UINT, HBRUSH, UINT], BOOL)
GetIconInfo = makefunc(user32.GetIconInfo, [HICON, PICONINFO], BOOL)
GetIconInfoExA = makefunc(user32.GetIconInfoExA, [HICON, PICONINFOEXA], BOOL)
GetIconInfoExW = makefunc(user32.GetIconInfoExW, [HICON, PICONINFOEXW], BOOL)
CopyIcon = makefunc(user32.CopyIcon, [HICON], HICON)
PostQuitMessage = makefunc(user32.PostQuitMessage, [INT], None)
ACCESS_MASK = DWORD
OpenWindowStationW = makefunc(user32.OpenWindowStationW, [LPWSTR, BOOL, ACCESS_MASK], HWINSTA)
OpenWindowStationA = makefunc(user32.OpenWindowStationA, [LPCSTR, BOOL, ACCESS_MASK], HWINSTA)
GetProcessWindowStation = makefunc(user32.GetProcessWindowStation, [], HWINSTA)
SetProcessWindowStation = makefunc(user32.SetProcessWindowStation, [HWINSTA], BOOL)
CreateWindowStationA = makefunc(user32.CreateWindowStationA, [
    LPCSTR, DWORD, ACCESS_MASK, LPSECURITY_ATTRIBUTES,
], HWINSTA)
CloseWindowStation = makefunc(user32.CloseWindowStation, [HWINSTA], BOOL)
WINSTAENUMPROCA = WINFUNCTYPE(BOOL, LPSTR, LPARAM)
EnumWindowStationsA = makefunc(user32.EnumWindowStationsA, [WINSTAENUMPROCA, LPARAM], BOOL)
HDESK = HANDLE
DEVMODEA = c_void_p
CreateDesktopA = makefunc(user32.CreateDesktopA, [
    LPCSTR, LPCSTR, DEVMODEA, DWORD, ACCESS_MASK, LPSECURITY_ATTRIBUTES,
], HDESK)
CreateDesktopExA = makefunc(user32.CreateDesktopExA, [
    LPCSTR, LPCSTR, DEVMODEA, DWORD, ACCESS_MASK, LPSECURITY_ATTRIBUTES, ULONG, LPVOID,
], HDESK)
OpenDesktopW = makefunc(user32.OpenDesktopW, [LPWSTR, DWORD, BOOL, ACCESS_MASK], HDESK)
CloseDesktop = makefunc(user32.CloseDesktop, [HDESK], BOOL)
OpenInputDesktop = makefunc(user32.OpenInputDesktop, [DWORD, BOOL, ACCESS_MASK], HDESK)
DESKTOPENUMPROCA = WINFUNCTYPE(BOOL, LPCSTR, LPARAM)
EnumDesktopsA = makefunc(user32.EnumDesktopsA, [HWINSTA, DESKTOPENUMPROCA, LPARAM], BOOL)
GetThreadDesktop = makefunc(user32.GetThreadDesktop, [DWORD], HDESK)
GetUserObjectInformationA = makefunc(user32.GetUserObjectInformationA, [HANDLE, INT, LPVOID, DWORD, LPDWORD], BOOL)
SetForegroundWindow = makefunc(user32.SetForegroundWindow, [HWND], BOOL)
GetForegroundWindow = makefunc(user32.GetForegroundWindow, [], HWND)
FlashWindowEx = makefunc(user32.FlashWindowEx, [POINTER(FLASHWINFO)], BOOL)
SetWindowRgn = makefunc(user32.SetWindowRgn, [HWND, HGDIOBJ, BOOL], c_int)
TrackPopupMenu = makefunc(user32.TrackPopupMenu, [HMENU, UINT, c_int, c_int, c_int, HWND, POINTER(RECT)], BOOL)
CreatePopupMenu = makefunc(user32.CreatePopupMenu, [], HMENU)
DestroyMenu = makefunc(user32.DestroyMenu, [HMENU], BOOL)
AppendMenuW = makefunc(user32.AppendMenuW, [HMENU, UINT, UINT, LPCWSTR], BOOL)
GetSystemMenu = makefunc(user32.GetSystemMenu, [HWND, BOOL], HMENU)
CheckMenuItem = makefunc(user32.CheckMenuItem, [HMENU, UINT, UINT], DWORD)

# clipboard functions:


class COPYDATASTRUCT(Structure):
    __slots__ = ()
    _fields_ = [
        ("dwData", POINTER(ULONG)),
        ("cbData", DWORD),
        ("lpData", LPVOID),
    ]


OpenClipboard = makefunc(user32.OpenClipboard, [HWND], BOOL)
CloseClipboard = makefunc(user32.CloseClipboard, [], BOOL)
EmptyClipboard = makefunc(user32.EmptyClipboard, [], BOOL)
SetClipboardData = makefunc(user32.SetClipboardData, [UINT, HANDLE], HANDLE)
RegisterClipboardFormatA = makefunc(user32.RegisterClipboardFormatA, [LPCSTR], UINT)
GetClipboardData = makefunc(user32.GetClipboardData, [UINT], HANDLE)
GetClipboardSequenceNumber = makefunc(user32.GetClipboardSequenceNumber, [], DWORD)
GetClipboardOwner = makefunc(user32.GetClipboardOwner, [], HWND)
GetOpenClipboardWindow = makefunc(user32.GetOpenClipboardWindow, [], HWND)
AddClipboardFormatListener = makefunc(user32.AddClipboardFormatListener, [HWND], BOOL)
RemoveClipboardFormatListener = makefunc(user32.RemoveClipboardFormatListener, [HWND], BOOL)
GetUpdatedClipboardFormats = makefunc(user32.GetUpdatedClipboardFormats, [POINTER(UINT), UINT, POINTER(UINT)], BOOL)
IsClipboardFormatAvailable = makefunc(user32.IsClipboardFormatAvailable, [UINT], BOOL)
SetClipboardViewer = makefunc(user32.SetClipboardViewer, [HWND], HWND)
GetClipboardFormatNameA = makefunc(user32.GetClipboardFormatNameA, [UINT, LPCSTR, c_int], c_int)
GetClipboardFormatNameW = makefunc(user32.GetClipboardFormatNameW, [UINT, LPWSTR, c_int], c_int)
EnumClipboardFormats = makefunc(user32.EnumClipboardFormats, [UINT], UINT)
CountClipboardFormats = makefunc(user32.CountClipboardFormats, [], c_int)
GetWindowTextA = makefunc(user32.GetWindowTextA, [HWND, LPSTR, c_int], c_int)
GetWindowTextW = makefunc(user32.GetWindowTextW, [HWND, LPWSTR, c_int], c_int)
GetWindowTextLengthA = makefunc(user32.GetWindowTextLengthA, [HWND], c_int)
GetWindowTextLengthW = makefunc(user32.GetWindowTextLengthW, [HWND], c_int)


class PROCESS_INFORMATION(Structure):
    __slots__ = ()
    _fields_ = (
        ('_hProcess', HANDLE),
        ('_hThread', HANDLE),
        ('dwProcessId', DWORD),
        ('dwThreadId', DWORD),
    )


PPROCESS_INFORMATION = POINTER(PROCESS_INFORMATION)


class STARTUPINFOA(Structure):
    __slots__ = ()
    _fields_ = (
        ('cb', DWORD),
        ('lpReserved', LPWSTR),
        ('lpDesktop', LPWSTR),
        ('lpTitle', LPWSTR),
        ('dwX', DWORD),
        ('dwY', DWORD),
        ('dwXSize', DWORD),
        ('dwYSize', DWORD),
        ('dwXCountChars', DWORD),
        ('dwYCountChars', DWORD),
        ('dwFillAttribute', DWORD),
        ('dwFlags', DWORD),
        ('wShowWindow', WORD),
        ('cbReserved2', WORD),
        ('lpReserved2', c_void_p),
        ('hStdInput', HANDLE),
        ('hStdOutput', HANDLE),
        ('hStdError', HANDLE),
    )


PSTARTUPINFOA = POINTER(STARTUPINFOA)
advapi32 = WinDLL("advapi32")
CreateProcessAsUserA = makefunc(advapi32.CreateProcessAsUserA, [
    HANDLE, LPCSTR, LPSTR, LPSECURITY_ATTRIBUTES, LPSECURITY_ATTRIBUTES, BOOL, DWORD, LPVOID, LPCSTR, LPCSTR,
    PSTARTUPINFOA, PPROCESS_INFORMATION,
], BOOL)
LogonUser = makefunc(advapi32.LogonUserW, [LPCWSTR, LPCWSTR, LPCWSTR, DWORD, DWORD, POINTER(HANDLE)], BOOL)
GetUserNameA = makefunc(advapi32.GetUserNameA, [LPSTR, LPDWORD], BOOL)

gdi32 = WinDLL("gdi32", use_last_error=True)
CreateCompatibleDC = makefunc(gdi32.CreateCompatibleDC, [HDC], HDC)
CreateCompatibleBitmap = makefunc(gdi32.CreateCompatibleBitmap, [HDC, c_int, c_int], HBITMAP)
CreateBitmap = makefunc(gdi32.CreateBitmap, [INT, INT, UINT, UINT, POINTER(c_void_p)], HBITMAP)
GetBitmapBits = makefunc(gdi32.GetBitmapBits, [HGDIOBJ, LONG, LPVOID], LONG)
SelectObject = makefunc(gdi32.SelectObject, [HDC, HGDIOBJ], HGDIOBJ)
BitBlt = makefunc(gdi32.BitBlt, [HDC, c_int, c_int, c_int, c_int, HDC, c_int, c_int, DWORD], BOOL)
StretchBlt = makefunc(gdi32.StretchBlt, [HDC, c_int, c_int, c_int, c_int, HDC, c_int, c_int, c_int, c_int, DWORD], BOOL)
SetStretchBltMode = makefunc(gdi32.SetStretchBltMode, [HDC, c_int], c_int)
GetDeviceCaps = makefunc(gdi32.GetDeviceCaps, [HDC, c_int], c_int)
GetSystemPaletteEntries = makefunc(gdi32.GetSystemPaletteEntries, [HDC, UINT, UINT, LPVOID], UINT)
CreateDIBSection = makefunc(gdi32.CreateDIBSection, [
    HANDLE, POINTER(BITMAPV5HEADER), UINT, POINTER(c_void_p), HANDLE, DWORD,
], HBITMAP)
CreateDIBitmap = makefunc(gdi32.CreateDIBitmap, [HDC, PBITMAPINFOHEADER, DWORD, c_void_p, PBITMAPINFO, UINT], HBITMAP)
DeleteObject = makefunc(gdi32.DeleteObject, [HGDIOBJ], BOOL)
CreateRectRgn = makefunc(gdi32.CreateRectRgn, [c_int, c_int, c_int, c_int], HGDIOBJ)
CombineRgn = makefunc(gdi32.CombineRgn, [HGDIOBJ, HGDIOBJ, HGDIOBJ, c_int], c_int)
RGN_OR = 2
DeleteDC = makefunc(gdi32.DeleteDC, [HDC], BOOL)
CreateDCA = makefunc(gdi32.CreateDCA, [LPCSTR, LPCSTR, LPCSTR, DEVMODE], HDC)
ChoosePixelFormat = makefunc(gdi32.ChoosePixelFormat, [HDC, c_void_p], c_int)
GetPixelFormat = makefunc(gdi32.GetPixelFormat, [HDC], c_int)
SetPixelFormat = makefunc(gdi32.SetPixelFormat, [HDC, c_int, c_void_p], BOOL)
DescribePixelFormat = makefunc(gdi32.DescribePixelFormat, [HDC, c_int, UINT, c_void_p], c_int)
SwapBuffers = makefunc(gdi32.SwapBuffers, [HDC], BOOL)
BeginPaint = makefunc(user32.BeginPaint, [HWND, c_void_p], HDC)
EndPaint = makefunc(user32.EndPaint, [HWND, c_void_p], HDC)
GetObjectA = makefunc(gdi32.GetObjectA, [HGDIOBJ, INT, LPVOID], INT)
SetDIBits = makefunc(gdi32.SetDIBits, [HDC, HBITMAP, UINT, UINT, c_void_p, POINTER(BITMAPV5HEADER), UINT], c_int)

# wrap EnumDisplayMonitors to hide the callback function:
MonitorEnumProc = WINFUNCTYPE(BOOL, HMONITOR, HDC, POINTER(RECT), LPARAM)
makefunc(_EnumDisplayMonitors, [HDC, POINTER(RECT), MonitorEnumProc, LPARAM], BOOL)


def EnumDisplayMonitors() -> list:
    results = []

    def _callback(monitor, _dc, _rect, _data):
        results.append(monitor)
        return 1

    callback = MonitorEnumProc(_callback)
    _EnumDisplayMonitors(0, None, callback, 0)
    return results


def GetIntSystemParametersInfo(key) -> int | None:
    rv = INT()
    r = SystemParametersInfoA(key, 0, byref(rv), 0)
    if r == 0:
        return None
    return rv.value


class WNDCLASSEX(Structure):
    __slots__ = ()
    _fields_ = [
        ("cbSize", UINT),
        ("style", UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", INT),
        ("cbWndExtra", INT),
        ("hInstance", HANDLE),
        ("hIcon", HANDLE),
        ("hCursor", HANDLE),
        ("hbrBackground", HANDLE),
        ("lpszMenuName", LPCWSTR),
        ("lpszClassName", LPCWSTR),
        ("hIconSm", HANDLE),
    ]


RegisterClassExA = makefunc(user32.RegisterClassExA, [POINTER(WNDCLASSEX)], ATOM)
RegisterClassExW = makefunc(user32.RegisterClassExW, [POINTER(WNDCLASSEX)], ATOM)


# GUID = c_ubyte * 16


class GUID(Structure):
    __slots__ = ()

    # noinspection PyTypeChecker
    _fields_ = [
        ('Data1', c_ulong),
        ('Data2', c_ushort),
        ('Data3', c_ushort),
        ('Data4', c_ubyte * 8),
    ]

    def __str__(self):
        return "{%08x-%04x-%04x-%s-%s}" % (
            self.Data1,
            self.Data2,
            self.Data3,
            ''.join(["%02x" % d for d in self.Data4[:2]]),
            ''.join(["%02x" % d for d in self.Data4[2:]]),
        )


IID = GUID
REFIID = POINTER(IID)

ERROR_PIPE_NOT_CONNECTED = 233
ERROR_MORE_DATA = 234
ERROR_BROKEN_PIPE = 109
ERROR_NO_DATA = 232
ERROR_HANDLE_EOF = 38
ERROR_IO_INCOMPLETE = 996
ERROR_IO_PENDING = 997
ERROR_CANCELLED = 1223
ERROR_ACCESS_DENIED = 5
ERROR_INVALID_HANDLE = 6
ERROR_OPERATION_ABORTED = 995
ERROR_INVALID_PARAMETER = 87
ERROR_SUCCESS = 0
ERROR_COUNTER_TIMEOUT = 1121
ERROR_PIPE_BUSY = 231

IO_ERROR_STR = {
    ERROR_PIPE_NOT_CONNECTED: "PIPE_NOT_CONNECTED",
    ERROR_MORE_DATA: "MORE_DATA",
    ERROR_BROKEN_PIPE: "BROKEN_PIPE",
    ERROR_NO_DATA: "NO_DATA",
    ERROR_HANDLE_EOF: "HANDLE_EOF",
    ERROR_IO_INCOMPLETE: "IO_INCOMPLETE",
    ERROR_IO_PENDING: "IO_PENDING",
    ERROR_CANCELLED: "CANCELLED",
    ERROR_ACCESS_DENIED: "ACCESS_DENIED",
    ERROR_INVALID_HANDLE: "INVALID_HANDLE",
    ERROR_OPERATION_ABORTED: "OPERATION_ABORTED",
    ERROR_INVALID_PARAMETER: "INVALID_PARAMETER",
    ERROR_SUCCESS: "SUCCESS",
    ERROR_COUNTER_TIMEOUT: "COUNTER_TIMEOUT",
    ERROR_PIPE_BUSY: "PIPE_BUSY",
}

# https://gist.github.com/EBNull/6135237
LANG_NEUTRAL = 0x00
SUBLANG_NEUTRAL = 0x00
SUBLANG_DEFAULT = 0x01

LANG_ENGLISH = 0x09
SUBLANG_ENGLISH_US = 0x01


def MAKELANGID(primary, sublang) -> int:
    return (primary & 0x3FF) | (sublang & 0x3F) << 10


LCID_ENGLISH = MAKELANGID(LANG_ENGLISH, SUBLANG_ENGLISH_US)
LCID_DEFAULT = MAKELANGID(LANG_NEUTRAL, SUBLANG_DEFAULT)
LCID_NEUTRAL = MAKELANGID(LANG_NEUTRAL, SUBLANG_NEUTRAL)


def FormatMessageSystem(message_id, langid: int = LCID_ENGLISH) -> str:
    from xpra.platform.win32.constants import (
        FORMAT_MESSAGE_ALLOCATE_BUFFER, FORMAT_MESSAGE_FROM_SYSTEM, FORMAT_MESSAGE_IGNORE_INSERTS,
    )
    sys_flag = FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS
    bufptr = LPWSTR()
    chars = FormatMessageW(sys_flag, None, message_id, langid, byref(bufptr), 0, None)
    if not chars:
        chars = FormatMessageW(sys_flag, None, message_id, LCID_NEUTRAL, byref(bufptr), 0, None)
        if not chars:
            return str(message_id)
    if not bufptr.value:
        return str(message_id)
    val = bufptr.value[:chars]
    LocalFree(bufptr)
    return str(val)


PFD_TYPE_RGBA = 0
PFD_TYPE_COLORINDEX = 1
PFD_MAIN_PLANE = 0
PFD_OVERLAY_PLANE = 1
PFD_UNDERLAY_PLANE = -1
PFD_DOUBLEBUFFER = 0x00000001
PFD_STEREO = 0x00000002
PFD_DRAW_TO_WINDOW = 0x00000004
PFD_DRAW_TO_BITMAP = 0x00000008
PFD_SUPPORT_GDI = 0x00000010
PFD_SUPPORT_OPENGL = 0x00000020
PFD_GENERIC_FORMAT = 0x00000040
PFD_NEED_PALETTE = 0x00000080
PFD_NEED_SYSTEM_PALETTE = 0x00000100
PFD_SWAP_EXCHANGE = 0x00000200
PFD_SWAP_COPY = 0x00000400
PFD_SWAP_LAYER_BUFFERS = 0x00000800
PFD_GENERIC_ACCELERATED = 0x00001000
PFD_SUPPORT_COMPOSITION = 0x00008000
PFD_DEPTH_DONTCARE = 0x20000000
PFD_DOUBLEBUFFER_DONTCARE = 0x40000000
PFD_STEREO_DONTCARE = 0x80000000


class CREATESTRUCT(Structure):
    __slots__ = ()
    _fields_ = [
        ('lpCreateParams', c_void_p),
        ('hInstance', HANDLE),
        ('hMenu', HANDLE),
        ('hwndParent', HWND),
        ('cy', c_int),
        ('cx', c_int),
        ('y', c_int),
        ('x', c_int),
        ('style', c_int),
        ('lpszName', LPCSTR),
        ('lpszClass', LPCSTR),
        ('dwExStyle', c_int)
    ]


class PIXELFORMATDESCRIPTOR(Structure):
    __slots__ = ()
    _fields_ = [
        ('nSize', c_ushort),
        ('nVersion', c_ushort),
        ('dwFlags', c_ulong),
        ('iPixelType', c_ubyte),
        ('cColorBits', c_ubyte),
        ('cRedBits', c_ubyte),
        ('cRedShift', c_ubyte),
        ('cGreenBits', c_ubyte),
        ('cGreenShift', c_ubyte),
        ('cBlueBits', c_ubyte),
        ('cBlueShift', c_ubyte),
        ('cAlphaBits', c_ubyte),
        ('cAlphaShift', c_ubyte),
        ('cAccumBits', c_ubyte),
        ('cAccumRedBits', c_ubyte),
        ('cAccumGreenBits', c_ubyte),
        ('cAccumBlueBits', c_ubyte),
        ('cAccumAlphaBits', c_ubyte),
        ('cDepthBits', c_ubyte),
        ('cStencilBits', c_ubyte),
        ('cAuxBuffers', c_ubyte),
        ('iLayerType', c_ubyte),
        ('bReserved', c_ubyte),
        ('dwLayerMask', c_ulong),
        ('dwVisibleMask', c_ulong),
        ('dwDamageMask', c_ulong),
    ]


class PAINTSTRUCT(Structure):
    __slots__ = ()

    # noinspection PyTypeChecker
    _fields_ = [
        ('hdc', HDC),
        ('fErase', BOOL),
        ('rcPaint', RECT),
        ('fRestore', BOOL),
        ('fIncUpdate', BOOL),
        ('rgbReserved', c_char * 32),
    ]


comctl32 = WinDLL("comctl32", use_last_error=True)

# LRESULT CALLBACK SubclassProc(HWND, UINT, WPARAM, LPARAM, UINT_PTR, DWORD_PTR)
# https://learn.microsoft.com/en-us/windows/win32/api/commctrl/nc-commctrl-subclassproc
SUBCLASSPROC = WINFUNCTYPE(
    LRESULT,       # return
    HWND,          # hWnd
    UINT,          # uMsg
    WPARAM,        # wParam
    LPARAM,        # lParam
    c_size_t,      # uIdSubclass (UINT_PTR)
    c_size_t,      # dwRefData (DWORD_PTR)
)
SetWindowSubclass = makefunc(comctl32.SetWindowSubclass, [HWND, SUBCLASSPROC, c_size_t, c_size_t], BOOL)
RemoveWindowSubclass = makefunc(comctl32.RemoveWindowSubclass, [HWND, SUBCLASSPROC, c_size_t], BOOL)
DefSubclassProc = makefunc(comctl32.DefSubclassProc, [HWND, UINT, WPARAM, LPARAM], LRESULT)


dwmapi = WinDLL("dwmapi", use_last_error=True)

# https://learn.microsoft.com/en-us/windows/win32/api/dwmapi/ns-dwmapi-dwm_blurbehind
DWM_BB_ENABLE = 0x01
DWM_BB_BLURREGION = 0x02
DWM_BB_TRANSITIONONMAXIMIZED = 0x04


class DWM_BLURBEHIND(Structure):
    __slots__ = ()

    # noinspection PyTypeChecker
    _fields_ = [
        ("dwFlags", DWORD),
        ("fEnable", BOOL),
        ("hRgnBlur", HRGN),
        ("fTransitionOnMaximized", BOOL),
    ]


# the real return type is `HRESULT`, but `ctypes.HRESULT` turns a failure
# into an `OSError`, and every caller here wants to log and carry on:
DwmEnableBlurBehindWindow = makefunc(dwmapi.DwmEnableBlurBehindWindow, [HWND, POINTER(DWM_BLURBEHIND)], LONG)
