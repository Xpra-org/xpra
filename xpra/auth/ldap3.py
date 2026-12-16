#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
from collections.abc import Sequence

from xpra.os_util import POSIX, getuid
from xpra.util.env import envint
from xpra.util.io import stderr_print
from xpra.util.objects import typedict
from xpra.util.str_fn import obsc
from xpra.auth.sys_auth_base import SysAuthenticator, log
from xpra.log import is_debug_enabled

assert log  # tests will disable logging from here

LDAP_CACERTFILE = os.environ.get("XPRA_LDAP_CACERTFILE", "")
LDAP_TIMEOUT = envint("XPRA_LDAP_TIMEOUT", 10)
# a DN contains commas, which cannot be used in authentication module options:
LDAP3_USERNAME_FORMAT = os.environ.get("XPRA_LDAP3_USERNAME_FORMAT", "")


def is_nt_hash(password: str) -> bool:
    # ldap3's NTLM client uses a password with this shape as an "LM:NT" hash pair
    # instead of hashing it (`ldap3/utils/ntlm.py`): the same test, so nothing it would accept gets through
    parts = password.split(":")
    return len(parts) == 2 and len(parts[0]) == 32 and len(parts[1]) == 32


class Authenticator(SysAuthenticator):
    __slots__ = (
        "authentication", "cacert", "domain", "host", "port", "username_format",
    )
    # only the system-wide proxy server authenticates the user named by the client,
    # a server running as a user only authenticates that user:
    CLIENT_USERNAME = POSIX and getuid() == 0

    def __init__(self, **kwargs):
        # without TLS, simple binds send the password in cleartext,
        # and anyone on the path to the LDAP server can reply that any password is valid:
        if not bool(int(kwargs.pop("tls", "1"))):
            raise ValueError("ldap3 authentication requires TLS")
        self.host = kwargs.pop("host", "localhost")
        self.cacert = kwargs.pop("cacert", LDAP_CACERTFILE)
        self.port = int(kwargs.pop("port", 636))
        self.authentication = kwargs.pop("authentication", "NTLM").upper()
        # "SASL" is not supported: we don't have a `sasl_mechanism` to give ldap3, so it could never succeed
        if self.authentication not in ("SIMPLE", "NTLM"):
            raise ValueError(f"invalid ldap3 authentication mechanism {self.authentication!r}")
        # the client only supplies the username, we choose where it is looked up:
        self.domain = kwargs.pop("domain", "")
        self.username_format = kwargs.pop("username_format", LDAP3_USERNAME_FORMAT)
        if self.authentication == "NTLM" and not self.domain:
            raise ValueError("ldap3 NTLM authentication requires the 'domain' option")
        if self.authentication == "SIMPLE" and "%username" not in self.username_format:
            raise ValueError("ldap3 SIMPLE authentication requires a 'username_format' containing '%username',"
                             " ie: XPRA_LDAP3_USERNAME_FORMAT='uid=%username,ou=people,dc=example,dc=com'")
        super().__init__(**kwargs)
        log("ldap auth: host=%s, port=%i", self.host, self.port)

    # the uid and gid of the local account with the same username,
    # there is no password database to look it up in on MS Windows:
    def get_uid(self) -> int:
        return super().get_uid() if POSIX else -1

    def get_gid(self) -> int:
        return super().get_gid() if POSIX else -1

    def __repr__(self):
        return "ldap3"

    def get_challenge(self, digests: Sequence[str]) -> tuple[bytes, str]:
        self.req_xor(digests)
        return super().get_challenge(("xor", ))

    def get_bind_user(self) -> str:
        username = self.username
        if not username:
            return ""
        if self.authentication == "NTLM":
            # don't let the client choose another domain, or a principal name (`user@realm`):
            if "\\" in username or "@" in username:
                return ""
            return f"{self.domain}\\{username}"
        from ldap3.utils.dn import escape_rdn
        return self.username_format.replace("%username", escape_rdn(username))

    def check_password(self, password: str) -> bool:
        log("check_password(%s)", obsc(password))
        if POSIX and self.pw is None:
            log("no local account for %r", self.username)
            return False
        if self.authentication == "NTLM" and is_nt_hash(password):
            log("ldap3 NTLM password refused: it would be used as an NT hash")
            return False
        try:
            from ssl import CERT_REQUIRED
            from ldap3 import Server, Connection, Tls, ALL, SIMPLE, NTLM
        except ImportError as e:
            log("check_password(..)", exc_info=True)
            log.warn("Warning: cannot use ldap3 authentication:")
            log.warn(" %s", e)
            return False
        try:
            assert self.authentication in (SIMPLE, NTLM)
            user = self.get_bind_user()
            if not user:
                log("ldap3 username %r refused", self.username)
                return False
            # always verify the certificate and the host name, with the default TLS settings (`version=None`):
            tls = Tls(validate=CERT_REQUIRED, ca_certs_file=self.cacert)
            log("TLS=%s", tls)
            # don't let a slow or unresponsive LDAP server hold this authentication thread:
            # `connect_timeout` covers connecting, `receive_timeout` the TLS handshake and the responses
            server = Server(self.host, port=self.port, tls=tls, use_ssl=True, get_info=ALL,
                            connect_timeout=LDAP_TIMEOUT)
            log("ldap3 Server(%s)=%s", (self.host, self.port), server)
            conn = Connection(server, user=user, password=password,
                              authentication=self.authentication, receive_timeout=LDAP_TIMEOUT)
            log("ldap3 Connection(%s, %r, %s)=%s", server, user, self.authentication, conn)
            r = conn.bind()
            log("ldap3 %s.bind()=%s", conn, r)
            if not r:
                return False
            if is_debug_enabled("auth"):
                log("ldap3 server info:")
                for line in server.info.splitlines():
                    log(f" {line}")
            log("ldap3 who_am_i()=%s", conn.extend.standard.who_am_i())
            return True
        except Exception as e:
            log("ldap3 check_password(..)", exc_info=True)
            log.error("Error: ldap3 authentication failed:")
            log.estr(e)
            return False


def main(argv) -> int:
    # pylint: disable=import-outside-toplevel
    from xpra.log import consume_verbose_argv
    from xpra.net.digest import get_salt, get_digests, gendigest
    from xpra.platform import program_context
    with program_context("LDAP3-Password-Auth", "LDAP3-Password-Authentication"):
        consume_verbose_argv(argv, "auth")
        if len(argv) not in (3, 4, 5, 6):
            stderr_print("%s invalid arguments" % argv[0])
            stderr_print("usage: %s DOMAIN\\username password [host] [port] [tls]" % argv[0])
            return 1
        domain, _, username = argv[1].rpartition("\\")
        password = argv[2]
        kwargs = {"username": username, "domain": domain}
        if len(argv) >= 4:
            kwargs["host"] = argv[3]
        if len(argv) >= 5:
            kwargs["port"] = argv[4]
        if len(argv) >= 6:
            kwargs["tls"] = argv[5]
        a = Authenticator(**kwargs)
        server_salt, digest = a.get_challenge(("xor", ))
        salt_digest = a.choose_salt_digest(get_digests())
        client_salt = get_salt(len(server_salt))
        combined_salt = gendigest(salt_digest, client_salt, server_salt)
        assert digest == "xor"
        response = gendigest(digest, password, combined_salt)
        caps = typedict({
            "challenge_response": response,
            "challenge_client_salt": client_salt,
        })
        r = a.authenticate(caps)
        print("success: %s" % r)
        return int(not r)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
