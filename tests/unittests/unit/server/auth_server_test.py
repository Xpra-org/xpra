#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2024 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import socket
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock
from unittest.mock import patch

from xpra.auth.ratelimit import Authenticator as RateLimit
from xpra.net.common import Packet
from xpra.net.constants import ConnectionMessage
from xpra.net.crypto import EncryptionOptions
from xpra.net.secure_channel import SecureChannel
from xpra.server.auth import get_auth_modules
from xpra.util.objects import typedict
from unit.server.subsystem.servermixintest_util import FakeServerBase


def make_server():
    """Return an AuthenticationManager instance wired up with minimal server stubs."""
    from xpra.server.auth import AuthenticationManager

    class FakeServer(FakeServerBase):

        def call_hello_oked(self, proto, c):
            pass

        def disconnect_client(self, proto, msg):
            pass

        def schedule_verify_connection_accepted(self, proto, timeout):
            pass

        def cancel_verify_connection_accepted(self, proto):
            pass

        def handle_command_request(self, proto, *args):
            pass

    server = FakeServer()
    s = AuthenticationManager(server)
    server.subsystems["auth"] = s
    return s


class TestGetAuthModules(unittest.TestCase):

    def test_empty_list(self):
        result = get_auth_modules("tcp", [])
        assert result == ()

    def test_none_auth(self):
        result = get_auth_modules("tcp", ["none"])
        assert len(result) == 1
        name, _, cls, opts = result[0]
        assert "none" in name.lower()

    def test_allow_auth(self):
        result = get_auth_modules("tcp", ["allow"])
        assert len(result) == 1
        name, _, cls, opts = result[0]
        assert "allow" in name.lower()

    def test_reject_auth(self):
        result = get_auth_modules("tcp", ["reject"])
        assert len(result) == 1
        name, _, cls, opts = result[0]
        assert "reject" in name.lower()

    def test_multiple_auth_modules(self):
        result = get_auth_modules("tcp", ["none", "allow"])
        assert len(result) == 2

    def test_invalid_module_raises(self):
        with self.assertRaises(Exception):
            get_auth_modules("tcp", ["does-not-exist-xpra-test-module"])

    def test_authenticator_info_redacts_options(self):
        s = make_server()
        s.auth_classes["tcp"] = get_auth_modules("tcp", ["oauth(token=secret)"])
        for full_info in (0, 1, 2):
            with self.subTest(full_info=full_info), patch("xpra.server.auth.FULL_INFO", full_info):
                info = {}
                s.get_authenticator_info(info)
            name, options = info["tcp"]["authenticator"][0]
            assert name == "oauth"
            assert set(options) == {"token", "exec_cwd"}
            if full_info > 1:
                assert options["token"] == "secret"
            else:
                assert set(options.values()) == {"<redacted>"}
                assert "secret" not in repr(info)


class TestMakeAuthenticators(unittest.TestCase):

    def _make_conn(self, socktype="tcp", auth=""):
        conn = MagicMock()
        conn.socktype = socktype
        conn.socktype_wrapped = socktype
        conn.options = {}
        if auth:
            conn.options["auth"] = auth
        return conn

    def test_none_auth(self):
        s = make_server()
        # pre-populate auth_classes as init_auth would
        s.auth_classes["tcp"] = get_auth_modules("tcp", ["none"])
        conn = self._make_conn("tcp")
        auths = s.make_authenticators("tcp", {}, conn)
        assert len(auths) == 1
        assert not auths[0].requires_challenge()

    def test_allow_auth(self):
        s = make_server()
        s.auth_classes["tcp"] = get_auth_modules("tcp", ["allow"])
        conn = self._make_conn("tcp")
        auths = s.make_authenticators("tcp", {}, conn)
        assert len(auths) == 1
        assert auths[0].requires_challenge()

    def test_empty_auth_list(self):
        s = make_server()
        s.auth_classes["tcp"] = ()
        conn = self._make_conn("tcp")
        auths = s.make_authenticators("tcp", {}, conn)
        assert auths == ()

    def test_per_socket_auth_override(self):
        # per-socket auth= in conn.options overrides the global class list
        s = make_server()
        s.auth_classes["tcp"] = get_auth_modules("tcp", ["reject"])
        conn = self._make_conn("tcp", auth="none")
        auths = s.make_authenticators("tcp", {}, conn)
        assert len(auths) == 1
        assert not auths[0].requires_challenge()

    def test_unknown_socktype_raises(self):
        s = make_server()
        conn = self._make_conn("unknown-type")
        with self.assertRaises(RuntimeError):
            s.make_authenticators("unknown-type", {}, conn)

    def test_constructor_failure_cleans_up_earlier_authenticator(self):
        manager = make_server()
        authenticator = MagicMock()
        manager.auth_classes["tcp"] = (
            ("first", None, MagicMock(return_value=authenticator), {}),
            ("second", None, MagicMock(side_effect=RuntimeError("test constructor failure")), {}),
        )
        with self.assertRaisesRegex(RuntimeError, "test constructor failure"):
            manager.make_authenticators("tcp", {}, self._make_conn())
        authenticator.cleanup.assert_called_once_with()

    def test_illegal_option_self_raises(self):
        s = make_server()
        conn = self._make_conn("tcp")
        conn.options = {"self": "injected"}
        s.auth_classes["tcp"] = get_auth_modules("tcp", ["none"])
        with self.assertRaises((ValueError, Exception)):
            s.make_authenticators("tcp", {}, conn)

    def test_unused_module_option_warns(self):
        s = make_server()
        conn = self._make_conn("tcp", auth="file(filename=password.txt,foo=bar)")
        with patch("xpra.auth.option.log") as log:
            s.make_authenticators("tcp", {}, conn)
        messages = " ".join(str(call) for call in log.warn.call_args_list)
        assert "unused" in messages
        assert "foo" in messages

    def test_valid_and_socket_options_do_not_warn(self):
        s = make_server()
        conn = self._make_conn("tcp", auth="file(filename=password.txt)")
        conn.options["nodelay"] = "yes"
        with patch("xpra.auth.option.log") as log:
            s.make_authenticators("tcp", {}, conn)
        log.warn.assert_not_called()


class TestSecureChannel(unittest.TestCase):

    def setUp(self):
        self.manager = make_server()
        RateLimit.reset()
        self.addCleanup(RateLimit.reset)

    def make_channel(self, key=b"", socktype="tcp", **options):
        conn = SimpleNamespace(socktype=socktype, socktype_wrapped=socktype, remote=("192.168.1.1", 1000), options=options)
        return self.manager.make_secure_channel(EncryptionOptions(key, 0), conn)

    @staticmethod
    def handshake(server, client) -> bool:
        a, b = socket.socketpair()
        with a, b, ThreadPoolExecutor() as executor:
            def run(channel, sock) -> bool:
                try:
                    channel.handshake(sock.sendall, lambda size: sock.recv(size, socket.MSG_WAITALL))
                    return True
                except (ValueError, OSError):
                    sock.shutdown(socket.SHUT_RDWR)
                    return False
            results = [executor.submit(run, server, a), executor.submit(run, client, b)]
            return all(result.result(10) for result in results)

    def test_key(self):
        key = os.urandom(32)
        # the key is used even if there is a password:
        channel = self.make_channel(key, auth="password(value=foo)")
        self.assertTrue(self.handshake(channel, SecureChannel(True, key)))
        channel = self.make_channel(key, auth="password(value=foo)")
        self.assertFalse(self.handshake(channel, SecureChannel(True, password=b"foo")))

    def test_password(self):
        with tempfile.NamedTemporaryFile() as f, patch.dict(os.environ, {"TEST_PASSWORD": "foo"}):
            f.write(b"foo")
            f.flush()
            for auth in (
                "password(value=foo)", f"file(filename={f.name})", "env(name=TEST_PASSWORD)",
                # the username is only verified later:
                "password(value=foo,username=bar,verify-username=yes)",
                ["allow", "password(value=foo)", "password(value=other)"],
            ):
                for password in (b"foo", b"bar"):
                    with self.subTest(auth=auth, password=password):
                        channel = self.make_channel(auth=auth)
                        self.assertEqual(self.handshake(channel, SecureChannel(True, password=password)), password == b"foo")

    def test_socket_type_authentication(self):
        self.manager.auth_classes["tcp"] = get_auth_modules("tcp", ["password(value=foo)"])
        self.assertTrue(self.handshake(self.make_channel(), SecureChannel(True, password=b"foo")))
        # upgraded connections still use the modules of the listener:
        self.manager.auth_classes["ssl"] = get_auth_modules("ssl", ["password(value=bar)"])
        for password in (b"foo", b"bar"):
            conn = SimpleNamespace(socktype="ssl", socktype_wrapped="tcp", remote=("192.168.1.1", 1000), options={})
            channel = self.manager.make_secure_channel(EncryptionOptions(b"", 0), conn)
            self.assertEqual(self.handshake(channel, SecureChannel(True, password=password)), password == b"foo")

    def test_no_password(self):
        self.manager.auth_classes["tcp"] = ()
        for options in ({}, {"auth": "allow"}, {"auth": "none"}, {"auth": "env(name=XPRA_TEST_UNSET_VARIABLE)"}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "no password"):
                self.make_channel(**options)

    def test_password_module(self):
        self.manager.auth_classes["tcp"] = ()
        for auth, found in (("", False), ("allow", False), ("password(value=foo)", True), (["allow", "file(filename=foo)"], True)):
            self.assertEqual(bool(self.manager.get_password_module("tcp", {"auth": auth})), found)

    def test_ratelimit(self):
        auth = ["ratelimit(max-failures=2)", "password(value=foo)"]
        for _ in range(2):
            self.assertFalse(self.handshake(self.make_channel(auth=auth), SecureChannel(True, password=b"bar")))
        for key in (b"", os.urandom(32)):
            with patch("xpra.auth.ratelimit.log"), self.assertRaisesRegex(ValueError, "too many"):
                self.make_channel(key, auth=auth)


class TestVerifyAuth(unittest.TestCase):

    def test_setup_error_shows_the_listener_type(self):
        manager = make_server()
        # ie: a websocket client connected to a tcp socket uses `tcp-auth`
        conn = SimpleNamespace(socktype="wss", socktype_wrapped="tcp", options={})
        proto = MagicMock(_conn=conn, socket_type="wss", authenticators=(), authentication_failed=False)
        proto.is_closed.return_value = False
        with patch.object(type(manager), "make_authenticators", side_effect=RuntimeError("test")) as make, \
                patch.object(type(manager), "auth_failed") as auth_failed, \
                patch("xpra.server.auth.log") as log:
            self.assertFalse(manager.init_authenticators(proto, typedict()))
        make.assert_called_once_with("tcp", {}, conn)
        auth_failed.assert_called_once_with(proto, "test")
        self.assertIn("for tcp connection", log.error.call_args.args[0])

    def test_keycloak_requires_encryption(self):
        manager = make_server()
        conn = MagicMock(socktype_wrapped="tcp")
        proto = MagicMock(_conn=conn, authentication_failed=False)
        proto.is_closed.return_value = False
        proto.is_transport_encrypted.return_value = False
        authenticator = MagicMock(passed=False, challenge_sent=False, prompt="keycloak")
        authenticator.requires_challenge.return_value = True
        authenticator.get_challenge.return_value = (b"https://keycloak.example/authorize", "keycloak")
        authenticator.choose_salt_digest.return_value = "hmac+sha256"
        with patch("xpra.server.auth.GLib.timeout_add") as timeout_add:
            result = manager.verify_authenticator(
                proto, typedict(), 0, authenticator, ("keycloak",), ("hmac+sha256",))
        self.assertIsNone(result)
        proto.is_transport_encrypted.assert_called_once_with()
        timeout_add.assert_called_once_with(1000, manager.network.disconnect_client, proto, ConnectionMessage.AUTHENTICATION_FAILED)

        proto.is_transport_encrypted.return_value = True
        with patch("xpra.server.auth.GLib.timeout_add") as timeout_add:
            result = manager.verify_authenticator(
                proto, typedict(), 0, authenticator, ("keycloak",), ("hmac+sha256",))
        self.assertIsInstance(result, Packet)
        timeout_add.assert_not_called()

    def test_disconnect_during_authentication_stops_before_next_challenge(self):
        manager = make_server()
        proto = MagicMock()
        proto.is_closed.return_value = False
        authenticator = MagicMock(passed=False, challenge_sent=True)
        following = MagicMock(passed=False)
        proto.authenticators = (authenticator, following)

        def authenticate(_caps):
            proto.is_closed.return_value = True
            return True

        authenticator.authenticate.side_effect = authenticate
        caps = typedict()
        with patch("xpra.server.auth.GLib.idle_add") as idle_add:
            manager.verify_auth(proto, Packet("hello", caps), caps)
        authenticator.authenticate.assert_called_once_with(caps)
        authenticator.get_next_challenge.assert_not_called()
        following.requires_challenge.assert_not_called()
        idle_add.assert_not_called()

    def test_authenticate_exception_stops_verification(self):
        for requires_challenge in (False, True):
            with self.subTest(requires_challenge=requires_challenge):
                s = make_server()
                auth = MagicMock()
                auth.passed = False
                auth.requires_challenge.return_value = requires_challenge
                auth.challenge_sent = requires_challenge
                auth.authenticate.side_effect = RuntimeError("test authentication error")
                following = MagicMock(passed=False)
                proto = MagicMock(authentication_failed=False)
                proto.is_closed.return_value = False
                proto.authenticators = (auth, following)
                caps = typedict()
                with patch("xpra.server.auth.GLib.timeout_add") as timeout_add, \
                        patch("xpra.server.auth.GLib.idle_add") as idle_add:
                    s.verify_auth(proto, Packet("hello", caps), caps)
                timeout_add.assert_called_once_with(1000, s.network.disconnect_client, proto, ConnectionMessage.AUTHENTICATION_FAILED)
                auth.authenticate.assert_called_once_with(caps)
                auth.auth_failed.assert_called_once_with()
                following.auth_failed.assert_called_once_with()
                auth.auth_succeeded.assert_not_called()
                following.authenticate.assert_not_called()
                auth.get_next_challenge.assert_not_called()
                proto.clean_authenticators.assert_not_called()
                idle_add.assert_not_called()
                self.assertFalse(auth.passed)


class Recorder:
    """an authentication module that implements the optional outcome callbacks"""

    def __init__(self):
        self.events: list[str] = []

    def auth_failed(self) -> None:
        self.events.append("auth_failed")

    def auth_succeeded(self) -> None:
        self.events.append("auth_succeeded")


class TestNotifyAuthenticators(unittest.TestCase):

    def _make_proto(self, *authenticators):
        proto = MagicMock(authentication_failed=False)
        proto.is_closed.return_value = False
        proto.authenticators = authenticators
        return proto

    def test_auth_failed_notifies(self):
        s = make_server()
        r = Recorder()
        s.auth_failed(self._make_proto(r), "authentication failed")
        assert r.events == ["auth_failed"]

    def test_auth_failed_notifies_after_close_without_scheduling_disconnect(self):
        manager = make_server()
        recorder = Recorder()
        proto = self._make_proto(recorder)
        proto.is_closed.return_value = True
        with patch("xpra.server.auth.GLib.timeout_add") as timeout_add:
            manager.auth_failed(proto, "authentication failed")
        self.assertEqual(recorder.events, ["auth_failed"])
        timeout_add.assert_not_called()

    def test_auth_succeeded_notifies(self):
        s = make_server()
        r = Recorder()
        s.notify_authenticators(self._make_proto(r), "auth_succeeded")
        assert r.events == ["auth_succeeded"]

    def test_modules_without_callbacks_are_skipped(self):
        # most authentication modules don't implement the callbacks:
        s = make_server()
        r = Recorder()
        s.auth_failed(self._make_proto(object(), r), "authentication failed")
        assert r.events == ["auth_failed"]

    def test_no_authenticators(self):
        # `auth_failed` is also called before the authenticators are instantiated
        s = make_server()
        s.auth_failed(self._make_proto(), "authentication failed")

    def test_callback_errors_are_trapped(self):
        s = make_server()
        r = Recorder()

        class Exploder:
            def auth_failed(self) -> None:
                raise RuntimeError("test error")

        s.auth_failed(self._make_proto(Exploder(), r), "authentication failed")
        assert r.events == ["auth_failed"]


def _make_fake_opts(**extra):
    """Minimal opts object with all socket-type auth attributes set to ['none']."""
    class FakeOpts:
        # used for 'socket' and 'named-pipe'
        auth = ["none"]
        password_file = []
        socket_dirs = []
        # one attribute per non-skipped, non-local socket type
        tcp_auth = ["none"]
        ws_auth = ["none"]
        wss_auth = ["none"]
        ssl_auth = ["none"]
        ssh_auth = ["none"]
        rfb_auth = ["none"]
        vsock_auth = ["none"]
        quic_auth = ["none"]

    for k, v in extra.items():
        setattr(FakeOpts, k, v)
    return FakeOpts()


class TestInitAuth(unittest.TestCase):

    def test_init_auth_populates_classes(self):
        s = make_server()
        s.init_auth(_make_fake_opts())
        assert "tcp" in s.auth_classes
        assert "ssl" in s.auth_classes
        # socket / named-pipe map to the generic auth
        assert "socket" in s.auth_classes

    def test_init_sets_password_file(self):
        s = make_server()
        opts = _make_fake_opts(password_file=["/tmp/test-pass.txt"])
        s.init(opts)
        assert s.password_file == ["/tmp/test-pass.txt"]


def main():
    unittest.main()


if __name__ == '__main__':
    main()
