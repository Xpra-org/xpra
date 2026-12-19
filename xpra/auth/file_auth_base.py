# This file is part of Xpra.
# Copyright (C) 2013 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os.path
import stat
from collections.abc import Sequence

from xpra.net.digest import get_salt, choose_digest
from xpra.auth.sys_auth_base import SysAuthenticator
from xpra.util.env import envint
from xpra.util.io import load_binary_file_nofollow
from xpra.log import Logger

log = Logger("auth")
PasswordFileData = str | dict

MAX_PASSWORD_FILE_SIZE = max(1, envint("XPRA_MAX_PASSWORD_FILE_SIZE", 1024 * 1024))


class PasswordFileAuthenticator(SysAuthenticator):
    __slots__ = ("password_filedata", "password_filename", "password_filetime")

    def __init__(self, **kwargs):
        password_file = kwargs.pop("filename", "")
        log("PasswordFileAuthenticator password_file=%s", password_file)
        if not password_file:
            log.warn("Warning: %r authentication module is missing the 'filename' option", self)
            log.warn(" all authentication attempts will fail")
        elif not os.path.isabs(password_file):
            exec_cwd = kwargs.get("exec_cwd", os.getcwd())
            password_file = os.path.join(exec_cwd, password_file)
        log("PasswordFileAuthenticator filename=%s", password_file)
        super().__init__(**kwargs)
        self.password_filename = password_file
        self.password_filedata: PasswordFileData = ""
        self.password_filetime = 0.0

    def parse_filedata(self, data: str) -> PasswordFileData:  # pragma: no cover
        raise NotImplementedError()

    def stat_password_filetime(self) -> float:
        # Only reuse cached data for a regular file within the current size limit.
        try:
            st = os.lstat(self.password_filename)
        except OSError:
            return 0
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_PASSWORD_FILE_SIZE:
            return 0
        return st.st_mtime

    def load_password_file(self) -> PasswordFileData:
        if not self.password_filename:
            return ""
        ptime = self.stat_password_filetime()
        if ptime and self.password_filedata and ptime == self.password_filetime:
            return self.password_filedata
        self.password_filetime = 0
        self.password_filedata = ""
        try:
            raw = load_binary_file_nofollow(self.password_filename, MAX_PASSWORD_FILE_SIZE)
            # Preserve the universal newline handling of open(..., encoding="utf8").
            data = raw.decode("utf8").replace("\r\n", "\n").replace("\r", "\n")
            self.password_filedata = self.parse_filedata(data)
            self.password_filetime = ptime
        except Exception as e:
            log.error("Error reading password data from '%s':", self.password_filename, exc_info=True)
            log.estr(e)
        return self.password_filedata


class FileAuthenticatorBase(PasswordFileAuthenticator):
    __slots__ = ()

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.salt: bytes | bool | None = None
        self.digest: str = ""
        self.challenge_sent = False
        self.authenticate_check = self.authenticate_hmac

    def requires_challenge(self) -> bool:
        return True

    def get_challenge(self, digests: Sequence[str]) -> tuple[bytes, str]:
        if self.salt is not None:
            log.error("challenge already sent!")
            if self.salt is not False:
                self.salt = False
            return b"", ""
        self.salt = get_salt()
        self.digest = choose_digest(digests)
        self.challenge_sent = True
        return self.salt, self.digest

    def get_password(self) -> str:
        file_data = self.load_password_file()
        if not file_data:
            return ""
        return file_data
