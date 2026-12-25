#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
from collections.abc import Sequence

from xpra.os_util import POSIX, getuid
from xpra.util.io import stderr_print
from xpra.util.objects import typedict
from xpra.auth.sys_auth_base import SysAuthenticator, log
from xpra.auth.common import check_kerberos_principal
from xpra.net.digest import get_salt, get_digests, gendigest


class Authenticator(SysAuthenticator):
    __slots__ = ("service", )
    # only the system-wide proxy server authenticates the user named by the client,
    # a server running as a user only authenticates that user:
    CLIENT_USERNAME = POSIX and getuid() == 0

    def __init__(self, **kwargs):
        self.service = kwargs.pop("service", "")
        kwargs["prompt"] = kwargs.pop("prompt", "GSS token")
        super().__init__(**kwargs)
        log("gss auth: service=%r, username=%r", self.service, kwargs.get("username"))

    # the uid and gid of the local account with the same username,
    # there is no password database to look it up in on MS Windows:
    def get_uid(self) -> int:
        return super().get_uid() if POSIX else -1

    def get_gid(self) -> int:
        return super().get_gid() if POSIX else -1

    def __repr__(self):
        return "gss"

    def get_challenge(self, digests: Sequence[str]) -> tuple[bytes, str]:
        if self.is_challenge_already_sent():
            return b"", ""
        if "gss" not in digests:
            log.error("Error: client does not support gss authentication")
            return b"", ""
        self.salt = get_salt()
        self.challenge_sent = True
        return self.salt, f"gss:{self.service}"

    def check(self, token: bytes) -> bool:
        log("check(%s)", repr(token))
        if self.is_challenge_missing():
            return False
        if POSIX and self.pw is None:
            log("no local account for %r", self.username)
            return False
        try:
            # pylint: disable=import-outside-toplevel
            from gssapi import creds as gsscreds
            from gssapi import sec_contexts as gssctx
        except ImportError as e:
            log("check(..)", exc_info=True)
            log.warn("Warning: cannot use gss authentication:")
            log.warn(" %s", e)
            return False
        server_creds = gsscreds.Credentials(usage='accept')
        server_ctx = gssctx.SecurityContext(creds=server_creds)
        server_ctx.step(token)
        if not server_ctx.complete:
            return False
        principal = str(server_ctx.initiator_name)
        log("gss principal=%s", principal)
        return check_kerberos_principal(principal, self.username)


def main(argv) -> int:
    # pylint: disable=import-outside-toplevel
    from xpra.platform import program_context
    with program_context("GSS-Auth", "GSS-Authentication"):
        if len(argv) != 3:
            stderr_print("%s invalid arguments" % argv[0])
            stderr_print("usage: %s username token" % argv[0])
            return 1
        username = argv[1]
        token = argv[2]
        kwargs = {"username": username}
        a = Authenticator(**kwargs)
        server_salt, digest = a.get_challenge(("gss", ))
        salt_digest = a.choose_salt_digest(get_digests())
        assert digest.startswith("gss:"), "unexpected digest %r" % digest
        client_salt = get_salt(len(server_salt))
        combined_salt = gendigest(salt_digest, client_salt, server_salt)
        response = gendigest(digest, token, combined_salt)
        caps = typedict({
            "challenge_response": response,
            "challenge_client_salt": client_salt,
        })
        r = a.authenticate(caps)
        print("success: %s" % bool(r))
        return r


if __name__ == "__main__":
    sys.exit(main(sys.argv))
