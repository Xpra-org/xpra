#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2017 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.


from ctypes.wintypes import HANDLE, DWORD
from ctypes import (
    FormatError, WinError, get_last_error,  # @UnresolvedImport
    byref, sizeof, create_string_buffer, cast, c_char, c_void_p, pointer, POINTER,
)
from threading import Thread
from collections.abc import Callable

from xpra.common import noop
from xpra.log import Logger, consume_verbose_argv
from xpra.exit_codes import ExitCode, ExitValue
from xpra.util.env import envbool
from xpra.util.str_fn import strtobytes
from xpra.platform.win32.common import (
    CloseHandle, ERROR_IO_PENDING, FormatMessageSystem,
    GetCurrentProcess,
    SECURITY_ATTRIBUTES, CreateEventA,
)
from xpra.platform.win32.namedpipes.common import (
    OVERLAPPED, INFINITE, WAIT_STR, INVALID_HANDLE, INVALID_HANDLE_VALUE,
    SECURITY_DESCRIPTOR, TOKEN_USER, TOKEN_PRIMARY_GROUP,
    CreateNamedPipeA, ConnectNamedPipe,
    WaitForSingleObject, GetLastError,
    SetSecurityDescriptorDacl,
    InitializeSecurityDescriptor,
    OpenProcessToken, GetTokenInformation,
    SetSecurityDescriptorOwner, SetSecurityDescriptorGroup,
    InitializeAcl, GetLengthSid,
    AddAccessAllowedAce, CreateWellKnownSid,
    SID, ACL, ACCESS_ALLOWED_ACE,
)
from xpra.platform.win32.constants import (
    FILE_FLAG_OVERLAPPED, PIPE_ACCESS_DUPLEX, PIPE_READMODE_BYTE,
    PIPE_UNLIMITED_INSTANCES, PIPE_WAIT, PIPE_TYPE_BYTE, NMPWAIT_USE_DEFAULT_WAIT,
    WAIT_TIMEOUT,
    ACL_REVISION,
    SECURITY_DESCRIPTOR_REVISION,
)

log = Logger("network", "named-pipe", "win32")

UNRESTRICTED = envbool("XPRA_NAMED_PIPE_UNRESTRICTED", False)
# allow remote (SMB / IPC$) clients by default?
# this only takes effect when the bind option `remote=yes` is not specified explicitly
DEFAULT_REMOTE = envbool("XPRA_NAMED_PIPE_REMOTE", False)

ERROR_INSUFFICIENT_BUFFER = 122

PIPE_ACCEPT_REMOTE_CLIENTS = 0
PIPE_REJECT_REMOTE_CLIENTS = 8
ERROR_PIPE_CONNECTED = 535

TIMEOUT = 6000
BUFSIZE = 65536

ERROR_ALLOTTED_SPACE_EXCEEDED = 1344
ERROR_INVALID_ACL = 1336
ERROR_INVALID_SID = 1337
ERROR_REVISION_MISMATCH = 1306
ACL_ERRORS = {
    ERROR_ALLOTTED_SPACE_EXCEEDED: "ERROR_ALLOTTED_SPACE_EXCEEDED",
    ERROR_INVALID_ACL: "ERROR_INVALID_ACL",
    ERROR_INVALID_SID: "ERROR_INVALID_SID",
    ERROR_REVISION_MISMATCH: "ERROR_REVISION_MISMATCH",
}

TokenUser = 0x1
TokenPrimaryGroup = 0x5

WinWorldSid = 1
WinLocalSid = 2
WinAnonymousSid = 13
WinAuthenticatedUserSid = 17
WinLocalSystemSid = 22
WinBuiltinAdministratorsSid = 26

# access rights (winnt.h):
FILE_READ_DATA = 0x0001
FILE_WRITE_DATA = 0x0002
FILE_CREATE_PIPE_INSTANCE = 0x0004
FILE_READ_EA = 0x0008
FILE_WRITE_EA = 0x0010
FILE_READ_ATTRIBUTES = 0x0080
FILE_WRITE_ATTRIBUTES = 0x0100
READ_CONTROL = 0x00020000
SYNCHRONIZE = 0x00100000
FILE_ALL_ACCESS = 0x1f01ff

# the creator needs full access, in particular `FILE_CREATE_PIPE_INSTANCE`:
# `do_run` creates a new instance of the pipe for each connection,
# and those calls are access checked against the DACL of the first instance
CREATOR_ACCESS = FILE_ALL_ACCESS
# clients only need to read from and write to the pipe.
# `FILE_CREATE_PIPE_INSTANCE` is deliberately excluded: with it, any principal
# allowed here could create its own instance of the pipe
# and have real clients connect to it instead of to us.
# `DELETE`, `WRITE_DAC` and `WRITE_OWNER` are excluded for the same reason
CLIENT_ACCESS = (
    READ_CONTROL | SYNCHRONIZE |
    FILE_READ_DATA | FILE_WRITE_DATA |
    FILE_READ_EA | FILE_WRITE_EA |
    FILE_READ_ATTRIBUTES | FILE_WRITE_ATTRIBUTES
)


def last_error(function: str) -> OSError:
    code = get_last_error()
    return WinError(code, f"{function} failed: {FormatError(code).strip()}")


class NamedPipeListener(Thread):
    def __init__(self, pipe_name: str, new_connection_cb: Callable = noop, remote: bool = DEFAULT_REMOTE):
        log("NamedPipeListener(%s, %s, remote=%s)", pipe_name, new_connection_cb, remote)
        self.pipe_name = pipe_name
        # the handle of the connection currently being accepted,
        # retrieved by the `new_connection_cb` callback (like `socket.accept` for regular sockets):
        self.pending_handle: HANDLE = INVALID_HANDLE
        self.new_connection_cb = new_connection_cb or self.new_connection
        self.remote = remote
        self.exit_loop = False
        super().__init__(name="NamedPipeListener-%s" % pipe_name)
        self.daemon = True
        self.security_attributes: SECURITY_ATTRIBUTES | None = None
        self.security_descriptor: SECURITY_DESCRIPTOR | None = None
        self._acl_buffer = None
        self._acl_sids: list = []
        self.token_process = HANDLE()
        cur_proc = GetCurrentProcess()
        log("GetCurrentProcess()=%#x", cur_proc)
        TOKEN_QUERY = 0x8
        if not OpenProcessToken(HANDLE(cur_proc), TOKEN_QUERY, byref(self.token_process)):
            raise last_error("OpenProcessToken")
        log("process=%s", self.token_process.value)

    def __repr__(self):
        return "NamedPipeListener(%r)" % self.pipe_name

    def stop(self) -> None:
        log("%s.stop()", self)
        self.exit_loop = True

    def run(self) -> ExitValue:
        log("%s.run()", self)
        try:
            self.do_run()
        except Exception:
            log.error("Error: named pipe '%s'", self.pipe_name, exc_info=True)
            return ExitCode.FAILURE
        if tp := self.token_process:
            self.token_process = INVALID_HANDLE
            CloseHandle(tp)
        self.security_attributes = None
        self.security_descriptor = None
        self._acl_buffer = None
        self._acl_sids = []
        return ExitCode.OK

    @staticmethod
    def _is_invalid(handle) -> bool:
        # In Python 3.12+ ctypes instances no longer compare equal to plain Python ints,
        # so comparing against INVALID_HANDLE (c_void_p) is broken when handle is an int
        # returned by a ctypes function.  Check both the ctypes sentinel and its int value.
        return handle in (None, INVALID_HANDLE, INVALID_HANDLE_VALUE)

    def do_run(self) -> None:
        pipe_handle = INVALID_HANDLE
        while not self.exit_loop:
            if self._is_invalid(pipe_handle):
                try:
                    pipe_handle = self.CreatePipeHandle()
                except Exception as e:
                    log("CreatePipeHandle()", exc_info=True)
                    log.error("Error: failed to create named pipe")
                    log.error(" at path '%s'", self.pipe_name)
                    log.estr(e)
                    return
                log("CreatePipeHandle()=%s", pipe_handle)
                if self._is_invalid(pipe_handle):
                    log.error("Error: invalid handle for named pipe '%s'", self.pipe_name)
                    err: int = GetLastError()
                    log.error(" '%s' (%i)", FormatMessageSystem(err).rstrip("\n\r."), err)
                    return
            event = CreateEventA(None, True, False, None)
            overlapped = OVERLAPPED()
            overlapped.hEvent = event
            overlapped.Internal = None
            overlapped.InternalHigh = None
            overlapped.union.Pointer = None
            r = ConnectNamedPipe(pipe_handle, overlapped)
            log("ConnectNamedPipe()=%s", r)
            if self.exit_loop:
                break
            if r == 0:
                err = GetLastError()
                log("GetLastError()=%s (%i)", FormatMessageSystem(err).rstrip("\n\r"), err)
                if err == ERROR_PIPE_CONNECTED:
                    "non-zero, but OK!"
                elif err == ERROR_IO_PENDING:
                    while not self.exit_loop:
                        r = WaitForSingleObject(event, INFINITE)
                        log("WaitForSingleObject(..)=%s", WAIT_STR.get(r, r))
                        if r == WAIT_TIMEOUT:
                            continue
                        if r == 0:
                            break
                        log.error("Error: cannot connect to named pipe '%s'", self.pipe_name)
                        log.error(" %s", WAIT_STR.get(r, r))
                        CloseHandle(pipe_handle)
                        pipe_handle = INVALID_HANDLE
                        break
                else:
                    log.error("Error: cannot connect to named pipe '%s'", self.pipe_name)
                    log.error(" error %s", err)
                    CloseHandle(pipe_handle)
                    pipe_handle = INVALID_HANDLE
                if self.exit_loop:
                    break
            # from now on, the pipe_handle will be managed elsewhere:
            if not self._is_invalid(pipe_handle):
                self.pending_handle = pipe_handle
                self.new_connection_cb()
                pipe_handle = INVALID_HANDLE
        self.close_handle(pipe_handle)

    def close_handle(self, pipe_handle: HANDLE) -> None:
        log("CloseHandle(%s)", pipe_handle)
        if self._is_invalid(pipe_handle):
            return
        try:
            CloseHandle(pipe_handle)
        except Exception:
            log("CloseHandle(%s)", pipe_handle, exc_info=True)

    def new_connection(self) -> None:
        # default handler (when no callback is supplied): just close the pending handle
        log("new_connection() closing pending handle %s", self.pending_handle)
        self.close_handle(self.pending_handle)

    def CreatePipeHandle(self) -> HANDLE:
        sa = self.CreatePipeSecurityAttributes()
        # the DACL controls *who* may connect, this controls *from where*:
        # without `PIPE_REJECT_REMOTE_CLIENTS`, a client reaching us over SMB / IPC$
        # as the same user would match the creator ACE and be let in
        remote_clients = PIPE_ACCEPT_REMOTE_CLIENTS if self.remote else PIPE_REJECT_REMOTE_CLIENTS
        log("CreateNamedPipeA using %s (UNRESTRICTED=%s, remote=%s)", sa, UNRESTRICTED, self.remote)
        return CreateNamedPipeA(strtobytes(self.pipe_name), PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED,
                                PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | remote_clients,
                                PIPE_UNLIMITED_INSTANCES, BUFSIZE, BUFSIZE, NMPWAIT_USE_DEFAULT_WAIT,
                                byref(sa))

    def GetToken(self, token_type, token_struct):
        assert self.token_process
        data_size = DWORD()
        if not GetTokenInformation(self.token_process, token_type, 0, 0, byref(data_size)):
            if GetLastError() != ERROR_INSUFFICIENT_BUFFER:
                raise last_error("GetTokenInformation")
        log("GetTokenInformation data size %#x", data_size.value)
        # noinspection PyTypeChecker
        buftype = c_char * (data_size.value + 1)
        token_data = buftype()
        if not GetTokenInformation(self.token_process, token_type, byref(token_data), data_size.value,
                                   byref(data_size)):
            raise last_error("GetTokenInformation")
        token = cast(token_data, POINTER(token_struct)).contents
        return token

    def CreatePipeSecurityAttributes(self) -> SECURITY_ATTRIBUTES:
        # never pass a NULL `lpSecurityDescriptor`: the default DACL that `CreateNamedPipe`
        # would then apply also grants `FILE_GENERIC_READ` to 'Everyone' and to anonymous
        # logons, which lets any local user connect and read whatever we send.
        # so always build the DACL explicitly: full access for the accounts that can take
        # it anyway, and read / write access for whoever we want to let connect
        allow: list[tuple[int, int]] = [
            (WinLocalSystemSid, CREATOR_ACCESS),
            (WinBuiltinAdministratorsSid, CREATOR_ACCESS),
        ]
        if UNRESTRICTED:
            # grant 'Everyone' (World): every local user, and every remote user the SMB
            # server lets through - including anonymous logons if the
            # 'let Everyone permissions apply to anonymous users' policy is enabled
            allow.append((WinWorldSid, CLIENT_ACCESS))
        elif self.remote:
            # grant 'Authenticated Users' so SMB / IPC$ clients can connect remotely.
            # remote callers are authenticated by the SMB server (Kerberos/NTLM) before
            # they reach the pipe, and then again by xpra's own authentication modules.
            allow.append((WinAuthenticatedUserSid, CLIENT_ACCESS))
        # (otherwise, only the creator, LocalSystem and the administrators can connect,
        # and `CreatePipeHandle` also rejects clients coming in over the network)

        user = self.GetToken(TokenUser, TOKEN_USER)
        log("user SID=%s, attributes=%#x", user.SID.contents, user.ATTRIBUTES)
        group = self.GetToken(TokenPrimaryGroup, TOKEN_PRIMARY_GROUP)
        log("group SID=%s", group.PrimaryGroup.contents)

        SD = SECURITY_DESCRIPTOR()
        self.security_descriptor = SD
        log("SECURITY_DESCRIPTOR=%s", SD)
        if not InitializeSecurityDescriptor(byref(SD), SECURITY_DESCRIPTOR_REVISION):
            raise last_error("InitializeSecurityDescriptor")
        log("InitializeSecurityDescriptor: %s", SD)
        if not SetSecurityDescriptorOwner(byref(SD), user.SID, False):
            raise last_error("SetSecurityDescriptorOwner")
        log("SetSecurityDescriptorOwner: %s", SD)
        if not SetSecurityDescriptorGroup(byref(SD), group.PrimaryGroup, False):
            raise last_error("SetSecurityDescriptorGroup")
        log("SetSecurityDescriptorGroup: %s", SD)
        self._apply_allow_dacl(SD, user, allow)
        SA = SECURITY_ATTRIBUTES()
        SA.nLength = sizeof(SECURITY_ATTRIBUTES)
        SA.lpSecurityDescriptor = cast(pointer(SD), c_void_p)
        SA.bInheritHandle = False
        log("CreatePipeSecurityAttributes()=%s", SA)
        self.security_attributes = SA
        return SA

    def _apply_allow_dacl(self, SD: SECURITY_DESCRIPTOR, user, allow: list) -> None:
        """build a DACL granting `CREATOR_ACCESS` to the creator,
        plus the given access mask to each `(well-known SID type, access mask)` pair,
        and attach it to the security descriptor *SD*."""
        SECURITY_MAX_SID_SIZE = 68
        assert sizeof(SID) >= SECURITY_MAX_SID_SIZE
        aces: list[tuple] = [(user.SID, CREATOR_ACCESS)]
        total_sid_len = GetLengthSid(user.SID)
        # build the well-known SIDs we want to allow:
        allow_sids = []
        for sid_type, access in allow:
            sid = SID()
            sid_size = DWORD(sizeof(SID))
            if not CreateWellKnownSid(sid_type, None, byref(sid), byref(sid_size)):
                raise last_error(f"CreateWellKnownSid({sid_type})")
            assert sid_size.value <= SECURITY_MAX_SID_SIZE
            log("CreateWellKnownSid(%s)=%s, size=%s", sid_type, sid, sid_size.value)
            allow_sids.append(sid)
            aces.append((byref(sid), access))
            total_sid_len += GetLengthSid(byref(sid))

        acl_size = sizeof(ACL)
        acl_size += len(aces) * (sizeof(ACCESS_ALLOWED_ACE) - sizeof(DWORD))
        acl_size += total_sid_len
        acl_data = create_string_buffer(acl_size)
        acl = cast(acl_data, POINTER(ACL)).contents
        log("acl_size=%s, acl_data=%s, acl=%s", acl_size, acl_data, acl)
        if not InitializeAcl(byref(acl), acl_size, ACL_REVISION):
            raise last_error("InitializeAcl")
        log("InitializeAcl(..) acl=%s", acl)

        for add_sid, rights in aces:
            if AddAccessAllowedAce(byref(acl), ACL_REVISION, rights, add_sid) == 0:
                error = last_error("AddAccessAllowedAce")
                log("AddAccessAllowedAce(%s, %#x)=%s", add_sid, rights, ACL_ERRORS.get(error.winerror, error))
                raise error
        if not SetSecurityDescriptorDacl(byref(SD), True, byref(acl), False):
            raise last_error("SetSecurityDescriptorDacl")
        # keep the ACL buffer and SIDs alive until the pipe handle is created:
        self._acl_buffer = acl_data
        self._acl_sids = allow_sids


def main() -> None:
    import sys
    consume_verbose_argv(sys.argv, "win32")
    pipe_name = "Xpra\\Test"
    if len(sys.argv) > 1:
        pipe_name = sys.argv[1]
    listener = NamedPipeListener("\\\\.\\pipe\\%s" % pipe_name)
    listener.run()


if __name__ == "__main__":
    main()
