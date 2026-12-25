# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Any, Literal
from collections.abc import Sequence, Iterable

from xpra.net.common import Packet, FULL_INFO
from xpra.net.constants import SOCKET_TYPES, ConnectionMessage
from xpra.net.packet_type import CHALLENGE
from xpra.net.digest import get_salt, choose_digest
from xpra.net.protocol.socket_handler import SocketProtocol, cleanup_authenticators
from xpra.server.subsystem.stub import StubSubsystem
from xpra.auth.auth_helper import get_auth_module, AuthDef
from xpra.auth.option import AUTH_OPTION_KEYS
from xpra.util.objects import typedict
from xpra.util.env import envint
from xpra.util.str_fn import csv, hexstr
from xpra.os_util import gi_import
from xpra.log import Logger

log = Logger("auth")

GLib = gi_import("GLib")

CHALLENGE_TIMEOUT = envint("XPRA_CHALLENGE_TIMEOUT", 120)
# these modules use a single password for all the users:
ENCRYPTION_PASSWORD_MODULES = ("password", "file", "env")


def get_auth_modules(socket_type: str, auth_strs: Iterable[str]) -> Sequence[AuthDef]:
    modules = tuple(get_auth_module(auth_str) for auth_str in auth_strs)
    log(f"get_auth_modules({socket_type}, {csv(auth_strs)})={modules}")
    return modules


class AuthenticationManager(StubSubsystem):
    """
        Manages authentication for ServerCore.
        This subsystem calls server-owned connection methods for disconnects,
        challenge timeouts, and successful hello processing.
    """
    __slots__ = ("auth_classes", "password_file", "socket_dirs")
    PREFIX = "auth"

    def __init__(self, server=None):
        StubSubsystem.__init__(self, server)
        log("AuthenticationManager.__init__()")
        self.auth_classes: dict[str, Sequence[AuthDef]] = {}
        self.password_file: Iterable[str] = ()
        self.socket_dirs: Sequence[str] = ()

    def init(self, opts) -> None:
        log("ServerCore.init(%s)", opts)
        self.password_file = opts.password_file
        self.socket_dirs = opts.socket_dirs
        self.init_auth(opts)

    def init_auth(self, opts) -> None:
        for x in SOCKET_TYPES:
            if x in ("hyperv", "wt", "wsl"):
                # client-only socket types: no server bind, no auth option
                continue
            if x in ("socket", "named-pipe"):
                # use local-auth for these:
                opts_value = opts.auth
            else:
                opts_value = getattr(opts, f"{x}_auth")
            self.auth_classes[x] = get_auth_modules(x, opts_value)
        log(f"init_auth(..) auth={self.auth_classes}")

    def get_auth_classes(self, socktype: str, sock_options: dict[str, Any]) -> Sequence[AuthDef]:
        if sock_auth := sock_options.get("auth", ""):
            # per socket authentication option:
            # ie: --bind-tcp=0.0.0.0:10000,auth=hosts,auth=file(filename=pass.txt)
            # -> sock_auth = ["hosts", "file(filename=pass.txt)"]
            # ie: --bind-tcp=0.0.0.0:10000,auth=exec(command=/bin/echo,foo=bar)
            # -> sock_auth = "exec(command=/bin/echo,foo=bar)"
            if not isinstance(sock_auth, (list, tuple)):
                sock_auth = [sock_auth]
            return get_auth_modules(socktype, sock_auth)
        # use authentication configuration defined for all sockets of this type:
        if socktype not in self.auth_classes:
            raise RuntimeError(f"invalid socket type {socktype!r}")
        return self.auth_classes[socktype]

    def make_authenticator(self, auth_def: AuthDef, remote: dict[str, Any], conn, **overrides):
        auth_name, _, aclass, options = auth_def
        # Keep module options separate from socket options so the
        # authenticator can warn about module options it did not use.
        auth_option_keys = tuple(k for k in options if k != "exec_cwd")
        opts = dict(options)
        opts["remote"] = remote
        opts.update(conn.options)
        opts["connection"] = conn
        opts[AUTH_OPTION_KEYS] = auth_option_keys
        opts.update(overrides)

        def parse_socket_dirs(v) -> Sequence[str]:
            if isinstance(v, (tuple, list)):
                return v
            return str(v).split(",")

        opts["socket-dirs"] = parse_socket_dirs(opts.get("socket-dirs", self.socket_dirs))
        try:
            for o in ("self",):
                if o in opts:
                    raise ValueError(f"illegal authentication module options {o!r}")
            log(f"{auth_name} : {aclass}({opts})")
            return aclass(**opts)
        except Exception:
            log(f"{aclass}({opts})", exc_info=True)
            raise

    def make_authenticators(self, socktype: str, remote: dict[str, Any], conn) -> Sequence[Any]:
        log("make_authenticators%s socket options=%s", (socktype, remote, conn), conn.options)
        authenticators = []
        if auth_classes := self.get_auth_classes(socktype, conn.options):
            log(f"creating authenticators {csv(auth_classes)} for {socktype}")
            for i, auth_def in enumerate(auth_classes):
                try:
                    authenticator = self.make_authenticator(auth_def, remote, conn)
                except Exception:
                    cleanup_authenticators(authenticators)
                    raise
                log(f"authenticator {i}={authenticator}")
                authenticators.append(authenticator)
        return tuple(authenticators)

    def get_password_module(self, socktype: str, sock_options: dict[str, Any]) -> AuthDef | None:
        """ The module which provides the password used for encryption when there is no key """
        for auth_def in self.get_auth_classes(socktype, sock_options):
            if auth_def[0] in ENCRYPTION_PASSWORD_MODULES:
                return auth_def
        return None

    def make_secure_channel(self, encryption, conn):
        """
        This runs before the client sends its `hello`,
        which will still have to be authenticated using all the modules.
        The client must be using the same key or password for the encryption handshake to succeed.
        """
        from xpra.net.secure_channel import SecureChannel
        socktype = conn.socktype_wrapped
        limiters = [self.make_authenticator(auth_def, {}, conn)
                    for auth_def in self.get_auth_classes(socktype, conn.options) if auth_def[0] == "ratelimit"]
        if any(limiter.is_blocked() for limiter in limiters):
            raise ValueError("too many authentication failures")
        password = ""
        if not encryption.key:
            if auth_def := self.get_password_module(socktype, conn.options):
                # the username is not known yet:
                authenticator = self.make_authenticator(auth_def, {}, conn, **{"verify-username": "no"})
                password = authenticator.get_password()
            if not password:
                raise ValueError("no password found for encryption")

        def auth_failed() -> None:
            for limiter in limiters:
                limiter.auth_failed()

        channel = SecureChannel(False, encryption.key, password.encode("utf8"), encryption.padding)
        channel.auth_failed = auth_failed
        return channel

    def send_challenge(self, proto: SocketProtocol, challenge: Packet) -> None:
        # Runs on the GLib thread, which also handles CONNECTION_LOST.
        network = self.network
        if not network.is_timedout(proto):
            return
        network.cancel_verify_connection_accepted(proto)
        network.schedule_verify_connection_accepted(proto, CHALLENGE_TIMEOUT)
        proto.send_now(challenge)

    def notify_authenticators(self, proto: SocketProtocol, event: str) -> None:
        # optional hook: an authentication module only ever sees its own result,
        # this tells the whole chain how the connection ended up
        # (ie: `ratelimit` counts the failures for each client IP)
        for authenticator in proto.authenticators or ():
            with log.trap_error("Error in %r %r callback", authenticator, event):
                callback = getattr(authenticator, event, None)
                if callable(callback):
                    # noinspection calling-non-callable
                    callback()

    def auth_failed(self, proto: SocketProtocol, detail: str = "", authenticator=None) -> None:
        if proto.authentication_failed:
            return
        proto.authentication_failed = True
        network = self.network
        # A login timeout must not replace the delayed authentication failure.
        network.cancel_verify_connection_accepted(proto)
        log.warn("Warning: authentication failed")
        if authenticator:
            log.warn(" %r: %s", authenticator, detail or ConnectionMessage.AUTHENTICATION_FAILED)
        elif detail:
            log.warn(" %s", detail)
        self.notify_authenticators(proto, "auth_failed")
        if not proto.is_closed():
            GLib.timeout_add(1000, network.disconnect_client, proto, ConnectionMessage.AUTHENTICATION_FAILED)

    def init_authenticators(self, proto: SocketProtocol, c: typedict) -> bool:
        # returns True if the connection is ready for authentication,
        # False if verify_auth should stop (connection closed or authenticator setup failed)
        remote = {}
        for key in ("hostname", "uuid", "session-id", "username", "name"):
            if v := c.strget(key):
                remote[key] = v
        conn = proto._conn
        if not conn or proto.is_closed():
            log(f"connection {proto} is already closed")
            return False
        if not proto.authenticators:
            socktype = conn.socktype_wrapped
            try:
                proto.authenticators = self.make_authenticators(socktype, remote, conn)
            except ValueError as e:
                log(f"instantiating authenticator for {socktype}", exc_info=True)
                self.auth_failed(proto, str(e))
                return False
            except Exception as e:
                log(f"instantiating authenticator for {socktype}", exc_info=True)
                log.error(f"Error instantiating authenticators for {proto.socket_type} connection:")
                log.estr(e)
                self.auth_failed(proto, str(e))
                return False
        return not proto.is_closed()

    def verify_auth(self, proto: SocketProtocol, packet, c: typedict) -> Packet | None:
        if not self.init_authenticators(proto, c):
            return None
        digest_modes = c.strtupleget("digest", ("hmac",))
        salt_digest_modes = c.strtupleget("salt-digest", ("xor",))
        auth_caps: dict[str, Any] = {}
        # skip the authentication module we have "passed" already:
        remaining_authenticators = tuple(x for x in proto.authenticators if not x.passed)
        log("processing authentication with %s, remaining=%s, digest_modes=%s, salt_digest_modes=%s",
            proto.authenticators, remaining_authenticators, digest_modes, salt_digest_modes)
        # verify each remaining authenticator:
        for index, authenticator in enumerate(proto.authenticators):
            if proto.is_closed():
                return None
            if authenticator not in remaining_authenticators:
                log(f"authenticator[{index}]={authenticator} (already passed)")
                continue
            result = self.verify_authenticator(proto, c, index, authenticator, auth_caps, digest_modes, salt_digest_modes)
            if result is not False:
                return result
        if proto.is_closed():
            return None
        client_expects_challenge = c.strget("challenge")
        if client_expects_challenge:
            log.warn("Warning: client expects an authentication challenge,")
            log.warn(" sending a fake one")
            return self.get_fake_challenge(proto, auth_caps, digest_modes, salt_digest_modes)
        log(f"all {len(proto.authenticators)} authentication modules passed")
        capabilities = packet.get_dict(1)
        c = typedict(capabilities)
        self.notify_authenticators(proto, "auth_succeeded")
        proto.clean_authenticators()
        # continue processing hello packet in UI thread:
        GLib.idle_add(self.server.call_hello_oked, proto, c, auth_caps)
        return None

    def get_fake_challenge(self, proto: SocketProtocol, auth_caps: dict,
                           digest_modes, salt_digest_modes) -> Packet | None:
        # fake challenge so the client will send the real hello:
        salt: bytes = get_salt()
        try:
            digest: str = choose_digest(digest_modes)
            salt_digest: str = choose_digest(salt_digest_modes)
        except ValueError as e:
            self.auth_failed(proto, str(e))
            return None
        return Packet(CHALLENGE, salt, auth_caps, digest, salt_digest, "password")

    def verify_authenticator(self, proto: SocketProtocol, c: typedict, index: int, authenticator,
                             auth_caps: dict, digest_modes, salt_digest_modes) -> Packet | Literal[False] | None:
        # Return a challenge or None to end the round, or False to try the next module.
        conn = proto._conn
        if not conn or proto.is_closed():
            return None

        def fail(detail: str = "") -> None:
            self.auth_failed(proto, detail, authenticator)

        def authenticate() -> bool:
            try:
                return authenticator.authenticate(c)
            except Exception as e:
                log(f"{authenticator!r}.authenticate(..)", exc_info=True)
                log.error(f"Error: {authenticator!r} authentication module failed")
                log.estr(e)
                return False

        req = authenticator.requires_challenge()
        if proto.is_closed():
            return None
        csent = authenticator.challenge_sent
        log(f"authenticator[{index}]={authenticator}, requires-challenge={req}, challenge-sent={csent}")
        if not req:
            # this authentication module does not need a challenge
            # (ie: "peercred", "exec" or "none")
            if not authenticate():
                return fail()
            authenticator.passed = True
            log(f"authentication passed for {authenticator} (no challenge needed)")
            return False
        if not csent:
            # we'll re-schedule this when we call send_challenge()
            # as the authentication module is free to take its time
            self.network.cancel_verify_connection_accepted(proto)
            # note: we may have received a challenge_response from a previous auth module's challenge
            try:
                salt, digest = authenticator.get_challenge(digest_modes)
            except (AttributeError, ValueError, NameError) as e:
                log.warn("Warning: unable to generate an authentication challenge")
                log.warn(" %s", e)
                return fail("authentication challenge processing error")
            if proto.is_closed():
                return None
            if not (salt or digest):
                if authenticator.requires_challenge():
                    return fail("invalid state, unexpected challenge response")
                log.warn(f"Warning: authentication module {authenticator!r} does not require any credentials")
                log.warn(f" but the client {proto} supplied them")
                # fake challenge so the client will send the real hello:
                return self.get_fake_challenge(proto, auth_caps, digest_modes, salt_digest_modes)
            actual_digest = digest.split(":", 1)[0]
            log(f"get_challenge({digest_modes})={hexstr(salt)}, {digest}")
            countinfo = ""
            if len(proto.authenticators) > 1:
                countinfo += f" ({index + 1} of {len(proto.authenticators)})"
            log.info(f"Authentication required by {authenticator!r} authenticator module{countinfo}")
            log.info(
                f" sending challenge using {actual_digest!r} digest over {conn.socktype_wrapped} connection")
            if actual_digest not in digest_modes:
                return fail(f"cannot proceed without {actual_digest!r} digest support")
            if actual_digest == "keycloak" and not proto.is_transport_encrypted():
                return fail("keycloak authentication requires a secure transport")
            try:
                salt_digest: str = authenticator.choose_salt_digest(salt_digest_modes)
            except ValueError as e:
                return fail(str(e))
            log(f"{authenticator}.choose_salt_digest({salt_digest_modes})={salt_digest!r}")
            if salt_digest in ("xor", "des"):
                return fail(f"insecure salt digest {salt_digest!r} rejected")
            log(f"{authenticator!r} sending challenge {authenticator.prompt!r}")
            return Packet(CHALLENGE, salt, auth_caps, digest, salt_digest, authenticator.prompt)
        if not authenticate():
            return fail()
        if proto.is_closed():
            return None
        next_challenge = authenticator.get_next_challenge()
        if proto.is_closed():
            return None
        if next_challenge:
            salt, digest, prompt = next_challenge
            if salt and digest:
                actual_digest = digest.split(":", 1)[0]
                if actual_digest not in digest_modes:
                    return fail(f"cannot proceed without {actual_digest!r} digest support")
                try:
                    salt_digest = authenticator.choose_salt_digest(salt_digest_modes)
                except ValueError as e:
                    return fail(str(e))
                if salt_digest in ("xor", "des"):
                    return fail(f"insecure salt digest {salt_digest!r} rejected")
                return Packet(CHALLENGE, salt, auth_caps, digest, salt_digest, prompt)
        return False

    def get_authenticator_info(self, si: dict) -> None:
        for socktype, auth_classes in self.auth_classes.items():
            if auth_classes:
                authenticators = si.setdefault(socktype, {}).setdefault("authenticator", {})
                for i, auth_class in enumerate(auth_classes):
                    options = dict(auth_class[3])
                    if FULL_INFO <= 1:
                        options = dict.fromkeys(options, "<redacted>")
                    authenticators[i] = auth_class[0], options
