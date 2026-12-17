#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import socket
from collections.abc import Sequence

from xpra.util.objects import typedict
from xpra.util.str_fn import obsc, strtobytes
from xpra.util.env import envint
from xpra.util.io import stderr_print
from xpra.os_util import POSIX, getuid
from xpra.auth.sys_auth_base import SysAuthenticator, log
from xpra.log import is_debug_enabled, consume_verbose_argv

LDAP_REFERRALS = envint("XPRA_LDAP_REFERRALS", 0)
LDAP_PROTOCOL_VERSION = envint("XPRA_LDAP_PROTOCOL_VERSION", 3)
LDAP_TRACE_LEVEL = envint("XPRA_LDAP_TRACE_LEVEL")
LDAP_TIMEOUT = envint("XPRA_LDAP_TIMEOUT", 10)
LDAP_CACERTFILE = os.environ.get("XPRA_LDAP_CACERTFILE", "")
LDAP_ENCODING = os.environ.get("XPRA_LDAP_ENCODING", "utf-8")
LDAP_USERNAME_FORMAT = os.environ.get("XPRA_LDAP_USERNAME_FORMAT", "cn=%username, o=%domain")


class Authenticator(SysAuthenticator):
    __slots__ = ("cacert", "encoding", "host", "port", "username_format")
    # only the system-wide proxy server authenticates the user named by the client,
    # a server running as a user only authenticates that user:
    CLIENT_USERNAME = POSIX and getuid() == 0

    def __init__(self, **kwargs):
        # without TLS, the password is sent in cleartext,
        # and anyone on the path to the LDAP server can reply that any password is valid:
        if not bool(int(kwargs.pop("tls", "1"))):
            raise ValueError("ldap authentication requires TLS")
        self.host = kwargs.pop("host", "localhost")
        self.cacert = kwargs.pop("cacert", LDAP_CACERTFILE)
        self.encoding = kwargs.pop("encoding", LDAP_ENCODING)
        self.port = int(kwargs.pop("port", 636))
        self.username_format = kwargs.pop("username_format", LDAP_USERNAME_FORMAT)
        # self.username_format = kwargs.pop("username_format", "%username@%domain")
        super().__init__(**kwargs)
        log("ldap auth: host=%s, port=%i, username_format=%s, cacert=%s, encoding=%s",
            self.host, self.port, self.username_format, self.cacert, self.encoding)

    # the uid and gid of the local account with the same username,
    # there is no password database to look it up in on MS Windows:
    def get_uid(self) -> int:
        return super().get_uid() if POSIX else -1

    def get_gid(self) -> int:
        return super().get_gid() if POSIX else -1

    def __repr__(self):
        return "ldap"

    def get_challenge(self, digests: Sequence[str]) -> tuple[bytes, str]:
        if "xor" not in digests:
            log.error("Error: ldap authentication requires the 'xor' digest")
            return b"", ""
        return super().get_challenge(("xor", ))

    def check_password(self, password: str) -> bool:
        log("check_password(%s)", obsc(password))
        if POSIX and self.pw is None:
            log("no local account for %r", self.username)
            return False
        if not self.username or not password:
            # a simple bind with an empty password is an unauthenticated bind (RFC 4513 section 5.1.2),
            # which some LDAP servers report as a success:
            log("empty username or password")
            return False

        def emsg(e):
            try:
                log.warn(" LDAP Error: %s", e.message["desc"])
                if "info" in e.message:
                    log.warn("  %s", e.message["info"])
            except Exception:
                # python3: no way to get to the message dict?
                log.warn(" %s", e)

        try:
            from ldap import (  # pylint: disable=import-outside-toplevel
                initialize, get_option, LDAPError,
                INVALID_CREDENTIALS, SERVER_DOWN,
                OPT_REFERRALS, OPT_NETWORK_TIMEOUT, OPT_DESC,
                OPT_X_TLS_CACERTFILE, OPT_X_TLS_CACERTDIR, OPT_X_TLS_REQUIRE_CERT, OPT_X_TLS_DEMAND, OPT_X_TLS_NEWCTX,
            )
            from ldap.dn import escape_dn_chars
        except ImportError as e:
            log("check(..)", exc_info=True)
            log.warn("Warning: cannot use ldap authentication:")
            log.warn(" %s", e)
            return False
        try:
            server = "ldaps://%s:%i" % (self.host, self.port)
            conn = initialize(server, trace_level=LDAP_TRACE_LEVEL or is_debug_enabled("auth"))
            conn.protocol_version = LDAP_PROTOCOL_VERSION
            conn.set_option(OPT_REFERRALS, LDAP_REFERRALS)
            # don't let a slow or unresponsive LDAP server hold this authentication thread,
            # this covers connecting and the TLS handshake:
            conn.set_option(OPT_NETWORK_TIMEOUT, LDAP_TIMEOUT)
            # always verify the certificate and the host name, whatever `ldap.conf` says:
            conn.set_option(OPT_X_TLS_REQUIRE_CERT, OPT_X_TLS_DEMAND)
            if self.cacert:
                conn.set_option(OPT_X_TLS_CACERTFILE, self.cacert)
            else:
                # connections don't inherit the certificate authorities from `ldap.conf`:
                for option in (OPT_X_TLS_CACERTFILE, OPT_X_TLS_CACERTDIR):
                    if value := get_option(option):
                        conn.set_option(option, value)
            # libldap ignores the TLS options of a connection until it creates a new TLS context for it:
            conn.set_option(OPT_X_TLS_NEWCTX, 0)
            log("ldap.open(%s)=%s", server, conn)
            try:
                domain = socket.getfqdn().split(".", 1)[1]
            except Exception:
                domain = "localdomain"
            username = escape_dn_chars(self.username)
            user = self.username_format.replace("%domain", domain).replace("%username", username)
            log("user=%s", user)
            try:
                pvalue = password.encode(self.encoding)
                log(f"ldap encoded password as {self.encoding}")
            except Exception:
                pvalue = strtobytes(password)
            msgid = conn.simple_bind(user, pvalue)
            # libldap's timeout does not interrupt its blocking reads, and once the TLS 1.3 session tickets
            # have made the socket readable, these wait for the response: make them non-blocking
            sock = socket.socket(fileno=conn.get_option(OPT_DESC))
            sock.setblocking(False)
            sock.detach()
            conn.result3(msgid, all=1, timeout=LDAP_TIMEOUT)
            log("simple_bind(%s, %s) done", user, obsc(password))
            return True
        except INVALID_CREDENTIALS:
            log("check(..)", exc_info=True)
        except SERVER_DOWN as e:
            log("check(..)", exc_info=True)
            log.warn("Warning: LDAP server at %s:%i is unreachable", self.host, self.port)
            emsg(e)
        except LDAPError as e:
            log("check(..)", exc_info=True)
            log.warn("Error: ldap authentication failed:")
            emsg(e)
        return False


def main(argv) -> int:
    # pylint: disable=import-outside-toplevel
    from xpra.net.digest import get_salt, get_digests, gendigest
    from xpra.platform import program_context
    with program_context("LDAP-Password-Auth", "LDAP-Password-Authentication"):
        consume_verbose_argv(argv, "auth")
        if len(argv) not in (3, 4, 5, 6, 7):
            stderr_print("%s invalid arguments" % argv[0])
            stderr_print("usage: %s username password [host] [port] [tls] [username_format]" % argv[0])
            return 1
        username = argv[1]
        password = argv[2]
        kwargs = {"username": username}
        if len(argv) >= 4:
            kwargs["host"] = argv[3]
        if len(argv) >= 5:
            kwargs["port"] = argv[4]
        if len(argv) >= 6:
            kwargs["tls"] = argv[5]
        if len(argv) >= 7:
            kwargs["username_format"] = argv[6]
        a = Authenticator(**kwargs)
        server_salt, digest = a.get_challenge(("xor", ))
        salt_digest = a.choose_salt_digest(get_digests())
        assert digest == "xor"
        client_salt = get_salt(len(server_salt))
        combined_salt = gendigest(salt_digest, client_salt, server_salt)
        assert digest == "xor"
        response = gendigest(digest, password, combined_salt)
        caps = typedict({
            "challenge_response": response,
            "challenge_client_salt": client_salt,
        })
        r = a.authenticate(caps)
        print("success: %s" % bool(r))
        return int(not r)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
