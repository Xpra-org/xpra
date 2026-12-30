#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Any
from contextlib import contextmanager
from ctypes import (
    POINTER, Structure, Union, c_int, byref, cast, sizeof,
    WinDLL,  # @UnresolvedImport
)
from ctypes.wintypes import WORD, DWORD, ULONG, LONG, CHAR, HANDLE, BOOL, LPSTR, LPVOID, LARGE_INTEGER
from xpra.util.str_fn import print_nested_dict, ascii_lower
from xpra.util.cfunc import makefunc

PDWORD = POINTER(DWORD)

wtsapi32 = WinDLL("WtsApi32")

NOTIFY_FOR_THIS_SESSION = 0

WTS_CURRENT_SERVER_HANDLE = 0
WTS_CURRENT_SESSION = 0xFFFFFFFF

# no idea where we're supposed to get those from:
WM_WTSSESSION_CHANGE = 0x02b1
WM_DWMNCRENDERINGCHANGED = 0x031F
WM_DWMCOMPOSITIONCHANGED = 0x031E


class WTS_SESSION_INFOA(Structure):
    __slots__ = ()
    _fields_ = [
        ("SessionId", DWORD),
        ("pWinStationName", LPSTR),
        ("State", c_int),
    ]


class WTS_CLIENT_DISPLAY(Structure):
    __slots__ = ()
    _fields_ = [
        ("HorizontalResolution", DWORD),
        ("VerticalResolution", DWORD),
        ("ColorDepth", DWORD),
    ]


WINSTATIONNAME_LENGTH = 32
USERNAME_LENGTH = 20
DOMAIN_LENGTH = 17


class WTSINFOEX_LEVEL1_A(Structure):
    __slots__ = ()
    _fields_ = [
        ("SessionId", ULONG),
        ("SessionState", c_int),
        ("SessionFlags", LONG),
        ("WinStationName", CHAR * (WINSTATIONNAME_LENGTH + 1)),
        ("UserName", CHAR * (USERNAME_LENGTH + 1)),
        ("DomainName", CHAR * (DOMAIN_LENGTH + 1)),
        ("LogonTime", LARGE_INTEGER),
        ("ConnectTime", LARGE_INTEGER),
        ("DisconnectTime", LARGE_INTEGER),
        ("LastInputTime", LARGE_INTEGER),
        ("CurrentTime", LARGE_INTEGER),
        ("IncomingBytes", DWORD),
        ("OutgoingBytes", DWORD),
        ("IncomingFrames", DWORD),
        ("OutgoingFrames", DWORD),
        ("IncomingCompressedBytes", DWORD),
        ("OutgoingCompressedBytes", DWORD),
    ]


class WTSINFOEX_LEVEL_A(Union):
    __slots__ = ()
    _fields_ = [
        ("WTSInfoExLevel1", WTSINFOEX_LEVEL1_A),
    ]


class WTSINFOEXA(Structure):
    __slots__ = ()
    _fields_ = [
        ("Level", DWORD),
        ("Data", WTSINFOEX_LEVEL_A),
    ]


# `WTSINFOEX_LEVEL1.SessionFlags` values:
WTS_SESSIONSTATE_UNKNOWN = -1
WTS_SESSIONSTATE_LOCK = 0
WTS_SESSIONSTATE_UNLOCK = 1

PWTS_SESSION_INFOA = POINTER(WTS_SESSION_INFOA)
PPWTS_SESSION_INFOA = POINTER(PWTS_SESSION_INFOA)
WTSActive = 0
WTSConnected = 1
WTSConnectQuery = 2
WTSShadow = 3
WTSDisconnected = 4
WTSIdle = 5
WTSlisten = 6
WTSReset = 7
WTSDown = 8
WTSInit = 9
CONNECT_STATE: dict[int, str] = {
    WTSActive: "Active",
    WTSConnected: "Connected",
    WTSConnectQuery: "ConnectQuery",
    WTSShadow: "Shadow",
    WTSDisconnected: "Disconnected",
    WTSIdle: "Idle",
    WTSlisten: "listen",
    WTSReset: "Reset",
    WTSDown: "Down",
    WTSInit: "Init",
}
WTSInitialProgram = 0
WTSApplicationName = 1
WTSWorkingDirectory = 2
WTSOEMId = 3
WTSSessionId = 4
WTSUserName = 5
WTSWinStationName = 6
WTSDomainName = 7
WTSConnectState = 8
WTSClientBuildNumber = 9
WTSClientName = 10
WTSClientDirectory = 11
WTSClientProductId = 12
WTSClientHardwareId = 13
WTSClientAddress = 14
WTSClientDisplay = 15
WTSClientProtocolType = 16
WTSIdleTime = 17
WTSLogonTime = 18
WTSIncomingBytes = 19
WTSOutgoingBytes = 20
WTSIncomingFrames = 21
WTSOutgoingFrames = 22
WTSClientInfo = 23
WTSSessionInfo = 24
WTSSessionInfoEx = 25
WTSConfigInfo = 26
WTSValidationInfo = 27
WTSSessionAddressV4 = 28
WTSIsRemoteSession = 29
WTS_INFO_CLASS: dict[int, str] = {
    WTSInitialProgram: "InitialProgram",
    WTSApplicationName: "ApplicationName",
    WTSWorkingDirectory: "WorkingDirectory",
    WTSOEMId: "OEMId",
    WTSSessionId: "SessionId",
    WTSUserName: "UserName",
    WTSWinStationName: "WinStationName",
    WTSDomainName: "DomainName",
    WTSConnectState: "ConnectState",
    WTSClientBuildNumber: "ClientBuildNumber",
    WTSClientName: "ClientName",
    WTSClientDirectory: "ClientDirectory",
    WTSClientProductId: "ClientProductId",
    WTSClientHardwareId: "ClientHardwareId",
    WTSClientAddress: "ClientAddress",
    WTSClientDisplay: "ClientDisplay",
    WTSClientProtocolType: "ClientProtocolType",
    WTSIdleTime: "IdleTime",
    WTSLogonTime: "LogonTime",
    WTSIncomingBytes: "IncomingBytes",
    WTSOutgoingBytes: "OutgoingBytes",
    WTSIncomingFrames: "IncomingFrames",
    WTSOutgoingFrames: "OutgoingFrames",
    WTSClientInfo: "ClientInfo",
    WTSSessionInfo: "SessionInfo",
    WTSSessionInfoEx: "SessionInfoEx",
    WTSConfigInfo: "ConfigInfo",
    WTSValidationInfo: "ValidationInfo",
    WTSSessionAddressV4: "SessionAddressV4",
    WTSIsRemoteSession: "IsRemoteSession",
}
WTSRegisterSessionNotification = makefunc(wtsapi32.WTSRegisterSessionNotification, [HANDLE, DWORD], BOOL)
WTSUnRegisterSessionNotification = makefunc(wtsapi32.WTSUnRegisterSessionNotification, [HANDLE], BOOL)
WTSOpenServerA = makefunc(wtsapi32.WTSOpenServerA, [LPSTR], HANDLE)
WTSCloseServer = makefunc(wtsapi32.WTSCloseServer, [HANDLE], BOOL)
WTSQuerySessionInformationA = makefunc(wtsapi32.WTSQuerySessionInformationA, [
    HANDLE, DWORD, c_int, POINTER(LPSTR), POINTER(DWORD),
], BOOL)
WTSFreeMemory = makefunc(wtsapi32.WTSFreeMemory, [LPVOID], None)
WTSEnumerateSessionsA = makefunc(wtsapi32.WTSEnumerateSessionsA, [
    HANDLE, DWORD, DWORD, PPWTS_SESSION_INFOA, PDWORD,
], BOOL)
WTSEnumerateProcessesExA = makefunc(wtsapi32.WTSEnumerateProcessesExA, [
    HANDLE, PDWORD, DWORD, POINTER(LPSTR), PDWORD,
], BOOL)

WTSDisconnectSession = makefunc(wtsapi32.WTSDisconnectSession, [HANDLE, DWORD, BOOL], BOOL)
WTSLogoffSession = makefunc(wtsapi32.WTSLogoffSession, [HANDLE, DWORD, BOOL], BOOL)
WTSSendMessageA = makefunc(wtsapi32.WTSSendMessageA, [
    HANDLE, DWORD, LPSTR, DWORD, LPSTR, DWORD, DWORD, DWORD, POINTER(DWORD), BOOL,
], BOOL)
WTSShutdownSystem = makefunc(wtsapi32.WTSShutdownSystem, [HANDLE, DWORD], BOOL)
WTSTerminateProcess = makefunc(wtsapi32.WTSTerminateProcess, [HANDLE, DWORD, DWORD], BOOL)


# WTSVirtualChannelOpen
# WTSWaitSystemEvent


@contextmanager
def session_information(session: int, info_class: int):
    """
    yields the buffer and its size, which is zero if the query failed,
    the buffer is freed on exit
    """
    buf = LPSTR()
    size = DWORD()
    if not WTSQuerySessionInformationA(WTS_CURRENT_SERVER_HANDLE, session, info_class, byref(buf), byref(size)):
        yield buf, 0
        return
    try:
        yield buf, size.value
    finally:
        WTSFreeMemory(buf)


def get_session_lock_state(session: int = WTS_CURRENT_SESSION) -> int:
    """
    returns one of the `WTS_SESSIONSTATE_*` values above,
    `WTS_SESSIONSTATE_UNKNOWN` if we cannot tell.
    (the meaning of `LOCK` and `UNLOCK` is reversed on Windows 7 and Server 2008 R2,
    which we don't support)
    """
    with session_information(session, WTSSessionInfoEx) as (buf, size):
        if size < sizeof(WTSINFOEXA):
            return WTS_SESSIONSTATE_UNKNOWN
        infoex = cast(buf, POINTER(WTSINFOEXA)).contents
        if infoex.Level != 1:
            return WTS_SESSIONSTATE_UNKNOWN
        flags = infoex.Data.WTSInfoExLevel1.SessionFlags
        if flags not in (WTS_SESSIONSTATE_LOCK, WTS_SESSIONSTATE_UNLOCK):
            return WTS_SESSIONSTATE_UNKNOWN
        return flags


def get_session_info(session) -> dict[str, Any]:
    info: dict[str, Any] = {
        "StationName": session.pWinStationName.decode("latin1"),
        "State": CONNECT_STATE.get(session.State, str(session.State)),
    }
    csid = session.SessionId
    for q in (WTSInitialProgram, WTSApplicationName, WTSWorkingDirectory,
              WTSUserName, WTSDomainName,
              WTSClientName, WTSClientDirectory,
              ):
        with session_information(csid, q) as (buf, _):
            if buf.value:
                try:
                    info[WTS_INFO_CLASS.get(q, str(q))] = buf.value.decode("latin1")
                except UnicodeDecodeError:
                    pass
    with session_information(csid, WTSClientDisplay) as (buf, size):
        if size >= sizeof(WTS_CLIENT_DISPLAY):
            pdisplay = cast(buf, POINTER(WTS_CLIENT_DISPLAY))
            display = pdisplay[0]
            if display.HorizontalResolution > 0 and display.VerticalResolution > 0 and display.ColorDepth > 0:
                info["Display"] = {
                    "Width": display.HorizontalResolution,
                    "Height": display.VerticalResolution,
                    "Depth": display.ColorDepth,
                }
    # with session_information(csid, WTSConnectState) as (buf, size):
    #    if size == 4:
    #        state = cast(buf, POINTER(DWORD)).contents.value
    #        info["ConnectState"] = CONNECT_STATE.get(state, state)
    with session_information(csid, WTSClientProtocolType) as (buf, size):
        if size == 2:
            ptype = cast(buf, POINTER(WORD)).contents.value
            info["Type"] = {0: "console", 1: "legacy", 2: "RDP"}.get(ptype, ptype)
    return info


def get_sessions() -> dict[int, dict[str, Any]]:
    cur = LPSTR(WTS_CURRENT_SERVER_HANDLE)
    h = WTSOpenServerA(cur)
    if not h:
        return {}
    session_info = PWTS_SESSION_INFOA()
    count = DWORD()
    sessions: dict[int, dict[str, Any]] = {}
    if WTSEnumerateSessionsA(h, 0, 1, byref(session_info), byref(count)):
        for i in range(count.value):
            session = session_info[i]
            sessions[int(session.SessionId)] = get_session_info(session)
        WTSFreeMemory(session_info)
    WTSCloseServer(h)
    return sessions


def find_session(username: str, with_display=True) -> dict:
    if username:
        for sid, info in get_sessions().items():
            if with_display and not info.get("Display"):
                continue
            if ascii_lower(info.get("UserName", "")) == ascii_lower(username):
                info["SessionID"] = sid
                return info
    return {}


def main() -> None:
    import sys
    from xpra.platform.win32.common import WTSGetActiveConsoleSessionId
    csid = WTSGetActiveConsoleSessionId()
    print("WTSGetActiveConsoleSessionId()=%s" % csid)
    print_nested_dict(get_sessions())
    if len(sys.argv) > 1:
        for x in sys.argv[1:]:
            print("find_session(%s)=%s" % (x, find_session(x)))


if __name__ == '__main__':
    main()
