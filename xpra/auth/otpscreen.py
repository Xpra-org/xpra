# This file is part of Xpra.
# Copyright (C) 2025 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import secrets
import string
from time import monotonic
from subprocess import PIPE, Popen
from collections.abc import Sequence, Callable

from xpra.util.system import stop_proc
from xpra.auth.common import get_auth_exec_env
from xpra.auth.sys_auth_base import SysAuthenticator, log
from xpra.net.common import pretty_socket
from xpra.platform.paths import get_nodock_command
from xpra.util.objects import typedict


def gen_secret(mode: str, count: int) -> str:
    if mode in ("digits", "numeric"):
        options = string.digits
    elif mode in ("alpha", "chars", "characters"):
        options = string.ascii_uppercase
    elif mode == "alphanumeric":
        options = string.ascii_uppercase + string.digits
    else:
        raise RuntimeError(f"unsupported mode {mode!r}")
    return "".join(secrets.choice(options) for _ in range(count))


def get_peer(connection) -> str:
    # only use the address of the socket:
    # the hostname and username sent by the client cannot be trusted
    remote = getattr(connection, "remote", None)
    if remote and isinstance(remote, (tuple, list)):
        # IPv6 addresses have 4 elements
        return pretty_socket(remote[:2])
    return str(connection or "")


class Authenticator(SysAuthenticator):

    __slots__ = ("count", "display", "gid", "mode", "otp_dialog", "peer", "secret", "timeout", "uid", "valid_until")

    def __init__(self, **kwargs):
        log("otpscreen.Authenticator(%s)", kwargs)
        self.mode = kwargs.pop("mode", "digits")
        self.count = int(kwargs.pop("count", 6))
        self.timeout = int(kwargs.pop("timeout", 120))
        self.display = kwargs.pop("display", "auto")
        self.peer = get_peer(kwargs.get("connection"))
        super().__init__(**kwargs)
        self.uid = -1
        self.gid = -1
        self.secret = ""
        self.valid_until = 0.0
        self.authenticate_check: Callable = self.authenticate_otp
        self.otp_dialog = None

    def get_uid(self) -> int:
        return self.uid

    def get_gid(self) -> int:
        return self.gid

    def requires_challenge(self) -> bool:
        return True

    def get_password(self) -> str:
        return self.secret

    def authenticate_otp(self, caps: typedict) -> bool:
        self.stop_otp_dialog()
        if monotonic() >= self.valid_until:
            log.warn(f"Warning: the {self!r} code has expired")
            return False
        return self.authenticate_hmac(caps)

    def get_challenge(self, digests: Sequence[str]) -> tuple[bytes, str]:
        if self.salt is not None:
            log.error("Error: authentication challenge already sent!")
            return b"", ""
        self.secret = gen_secret(self.mode, self.count)
        self.valid_until = monotonic() + self.timeout
        cmd = get_nodock_command() + ["otp", "-", str(self.timeout)]
        if self.peer:
            cmd.append(self.peer)
        env = get_auth_exec_env(self.display)
        log("otp dialog: Popen(%s, %s)", cmd, env)
        self.otp_dialog = Popen(cmd, stdin=PIPE, env=env, universal_newlines=True)
        # use stdin: other users can see the command line arguments
        try:
            with self.otp_dialog.stdin as stdin:
                stdin.write(f"{self.secret}\n")
        except OSError:
            log("failed to send the code to the otp dialog", exc_info=True)
        from xpra.util.child_reaper import get_child_reaper
        get_child_reaper().add_process(self.otp_dialog, "otp-dialog", cmd, ignore=True, forget=True)
        return super().do_get_challenge(digests)

    def cleanup(self):
        self.stop_otp_dialog()

    def stop_otp_dialog(self) -> None:
        log("stop_otp_dialog() otp_dialog=%s", self.otp_dialog)
        stop_proc(self.otp_dialog, "otp dialog")
        self.otp_dialog = None

    def __repr__(self):
        return "otpscreen"
