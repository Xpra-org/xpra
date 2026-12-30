#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2017 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# @PydevCodeAnalysisIgnore

from ctypes import (
    WinDLL,  # @UnresolvedImport
    POINTER, Structure, Union, c_void_p, c_ubyte, addressof,
)
from ctypes.wintypes import DWORD, ULONG, HANDLE, BOOL, INT, BYTE, WORD, LPCSTR, LPSTR

from xpra.util.cfunc import makefunc
from xpra.platform.win32.constants import WAIT_ABANDONED, WAIT_OBJECT_0, WAIT_TIMEOUT, WAIT_FAILED
from xpra.platform.win32.common import LPSECURITY_ATTRIBUTES

PDWORD = POINTER(DWORD)
PULONG = POINTER(ULONG)
PHANDLE = POINTER(HANDLE)
LPDWORD = POINTER(DWORD)
PVOID = c_void_p
LPCVOID = c_void_p
LPVOID = c_void_p

WAIT_STR = {
    WAIT_ABANDONED: "ABANDONED",
    WAIT_OBJECT_0: "OBJECT_0",
    WAIT_TIMEOUT: "TIMEOUT",
    WAIT_FAILED: "FAILED",
}

INFINITE = 65535
INVALID_HANDLE_VALUE = HANDLE(-1).value

INVALID_HANDLE = HANDLE(INVALID_HANDLE_VALUE)


class _inner_struct(Structure):
    __slots__ = ()
    _fields_ = [
        ('Offset', DWORD),
        ('OffsetHigh', DWORD),
    ]


class _inner_union(Union):
    __slots__ = ()
    _fields_ = [
        ('anon_struct', _inner_struct),
        ('Pointer', c_void_p),
    ]


class OVERLAPPED(Structure):
    __slots__ = ()
    _fields_ = [
        ('Internal', POINTER(ULONG)),
        ('InternalHigh', POINTER(ULONG)),
        ('union', _inner_union),
        ('hEvent', HANDLE),
    ]


LPOVERLAPPED = POINTER(OVERLAPPED)

kernel32 = WinDLL("kernel32", use_last_error=True)
WaitForSingleObject = makefunc(kernel32.WaitForSingleObject, [HANDLE, DWORD], DWORD)
ReadFile = makefunc(kernel32.ReadFile, [HANDLE, LPVOID, DWORD, LPDWORD, LPOVERLAPPED], BOOL)
WriteFile = makefunc(kernel32.WriteFile, [HANDLE, LPCVOID, DWORD, LPDWORD, LPOVERLAPPED], BOOL)
CreateFileA = makefunc(kernel32.CreateFileA, [
    LPCSTR, DWORD, DWORD, LPSECURITY_ATTRIBUTES, DWORD, DWORD, HANDLE,
], HANDLE)
WaitNamedPipeA = makefunc(kernel32.WaitNamedPipeA, [LPCSTR, DWORD], BOOL)
SetNamedPipeHandleState = makefunc(kernel32.SetNamedPipeHandleState, [HANDLE, LPDWORD, LPDWORD, LPDWORD], INT)
GetOverlappedResult = makefunc(kernel32.GetOverlappedResult, [HANDLE, LPOVERLAPPED, LPDWORD, BOOL], BOOL)
CreateNamedPipeA = makefunc(kernel32.CreateNamedPipeA, [
    LPCSTR, DWORD, DWORD, DWORD, DWORD, DWORD, DWORD, LPSECURITY_ATTRIBUTES,
], HANDLE)
ConnectNamedPipe = makefunc(kernel32.ConnectNamedPipe, [HANDLE, LPOVERLAPPED], BOOL)
DisconnectNamedPipe = makefunc(kernel32.DisconnectNamedPipe, [HANDLE], BOOL)
FlushFileBuffers = makefunc(kernel32.FlushFileBuffers, [HANDLE], BOOL)
GetLastError = makefunc(kernel32.GetLastError, [], DWORD)
# peer identification.
# these must all be called whilst the pipe is still connected:
# once the peer has closed its end, they fail with `ERROR_PIPE_NOT_CONNECTED`
GetNamedPipeClientProcessId = makefunc(kernel32.GetNamedPipeClientProcessId, [HANDLE, PULONG], BOOL)
GetNamedPipeServerProcessId = makefunc(kernel32.GetNamedPipeServerProcessId, [HANDLE, PULONG], BOOL)
GetNamedPipeClientSessionId = makefunc(kernel32.GetNamedPipeClientSessionId, [HANDLE, PULONG], BOOL)
GetNamedPipeServerSessionId = makefunc(kernel32.GetNamedPipeServerSessionId, [HANDLE, PULONG], BOOL)
# unlike the calls above, this one only returns something for clients
# connecting over SMB / IPC$: it fails with `ERROR_PIPE_NOT_CONNECTED` for local clients
GetNamedPipeClientComputerNameA = makefunc(kernel32.GetNamedPipeClientComputerNameA, [HANDLE, LPSTR, ULONG], BOOL)

advapi32 = WinDLL("advapi32", use_last_error=True)
OpenProcessToken = makefunc(advapi32.OpenProcessToken, [HANDLE, DWORD, PHANDLE], BOOL)
GetTokenInformation = makefunc(advapi32.GetTokenInformation, [HANDLE, INT, LPVOID, DWORD, PDWORD], BOOL)


class SID_IDENTIFIER_AUTHORITY(Structure):
    __slots__ = ()

    # noinspection PyTypeChecker
    _fields_ = [
        ('Value', BYTE * 6),
    ]

    def __repr__(self):
        return "<SID_IDENTIFIER_AUTHORITY: %s" % (":".join(str(v) for v in self.Value))


PSID_IDENTIFIER_AUTHORITY = POINTER(SID_IDENTIFIER_AUTHORITY)


class SID(Structure):
    __slots__ = ()

    # noinspection PyTypeChecker
    _fields_ = [
        ('Revision', BYTE),
        ('SubAuthorityCount', BYTE),
        ('IdentifierAuthority', SID_IDENTIFIER_AUTHORITY),
        ('SubAuthority', DWORD * 16),
    ]

    def __repr__(self):
        subs = []
        for i in range(self.SubAuthorityCount):
            subs.append(self.SubAuthority[i])
        return "<SID: Revision:%i, SubAuthorityCount:%i, IdentifierAuthority:%s, SubAuthority:%s>" % (
            self.Revision, self.SubAuthorityCount, self.IdentifierAuthority, subs,
        )


PSID = POINTER(SID)


class ACL(Structure):
    __slots__ = ()
    _fields_ = [
        ('AclRevision', BYTE),
        ('Sbz1', BYTE),
        ('AclSize', WORD),
        ('AceCount', WORD),
        ('Sbz2', WORD),
    ]


PACL = POINTER(ACL)


class SECURITY_DESCRIPTOR(Structure):
    __slots__ = ()
    SECURITY_DESCRIPTOR_CONTROL = WORD
    _fields_ = [
        ('Revision', c_ubyte),
        ('Sbz1', c_ubyte),
        ('Control', SECURITY_DESCRIPTOR_CONTROL),
        ('Owner', PSID),
        ('Group', PSID),
        ('Sacl', PACL),
        ('Dacl', PACL),
    ]

    def __repr__(self):
        def c(v):
            return v.contents if v else 0

        return "<SECURITY_DESCRIPTOR at %#x: Revision:%i, Sbz1:%i, Control:%s, Owner:%s, Group:%s, Sacl=%s, Dacl=%s>" % (
            addressof(self), self.Revision, self.Sbz1, self.Control, c(self.Owner), c(self.Group), c(self.Sacl),
            c(self.Dacl))


PSECURITY_DESCRIPTOR = POINTER(SECURITY_DESCRIPTOR)

InitializeSecurityDescriptor = makefunc(advapi32.InitializeSecurityDescriptor, [PSECURITY_DESCRIPTOR, DWORD], BOOL)
# these take a pointer: `ctypes` crashes if given a `byref` when the structure itself is declared
SetSecurityDescriptorOwner = makefunc(advapi32.SetSecurityDescriptorOwner, [PSECURITY_DESCRIPTOR, PSID, BOOL], BOOL)
SetSecurityDescriptorGroup = makefunc(advapi32.SetSecurityDescriptorGroup, [PSECURITY_DESCRIPTOR, PSID, BOOL], BOOL)
SetSecurityDescriptorDacl = makefunc(advapi32.SetSecurityDescriptorDacl, [PSECURITY_DESCRIPTOR, BOOL, PACL, BOOL], BOOL)
SetSecurityDescriptorSacl = makefunc(advapi32.SetSecurityDescriptorSacl, [PSECURITY_DESCRIPTOR, BOOL, PACL, BOOL], BOOL)

AllocateAndInitializeSid = makefunc(advapi32.AllocateAndInitializeSid, [
    PSID_IDENTIFIER_AUTHORITY, BYTE, DWORD, DWORD, DWORD, DWORD, DWORD, DWORD, DWORD, DWORD, PSID,
], BOOL)
FreeSid = makefunc(advapi32.FreeSid, [PSID], PVOID)
InitializeAcl = makefunc(advapi32.InitializeAcl, [PACL, DWORD, DWORD], BOOL)
GetLengthSid = makefunc(advapi32.GetLengthSid, [PSID], DWORD)
CreateWellKnownSid = makefunc(advapi32.CreateWellKnownSid, [WORD, PSID, PSID, PDWORD], BOOL)


class ACE_HEADER(Structure):
    __slots__ = ()
    _fields_ = [
        ('AceType', BYTE),
        ('AceFlags', BYTE),
        ('SidStart', WORD),
    ]


class ACCESS_ALLOWED_ACE(Structure):
    __slots__ = ()
    _fields_ = [
        ('Header', ACE_HEADER),
        ('Mask', DWORD),
        ('SidStart', DWORD),
    ]


AddAccessAllowedAce = makefunc(advapi32.AddAccessAllowedAce, [PACL, DWORD, DWORD, PSID], BOOL)


class TOKEN_USER(Structure):
    __slots__ = ()
    _fields_ = [
        ('SID', PSID),
        ('ATTRIBUTES', DWORD),
    ]


class TOKEN_PRIMARY_GROUP(Structure):
    __slots__ = ()
    _fields_ = [
        ('PrimaryGroup', PSID),
    ]
