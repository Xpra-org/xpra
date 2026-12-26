#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.server import server_core
from xpra.util import typedict


class VerifyAuthTest(unittest.TestCase):

    def test_ssl_upgrade_sends_certificates_only(self):
        from base64 import b64encode
        certificate = (b"-----BEGIN CERTIFICATE-----\n"+b64encode(b"certificate")+
                       b"\n-----END CERTIFICATE-----\n")
        private_key = b"-----BEGIN PRIVATE KEY-----\nsecret\n-----END PRIVATE KEY-----\n"
        for contents, valid in ((private_key+certificate, True), (private_key, False)):
            with self.subTest(valid=valid), tempfile.NamedTemporaryFile() as f:
                f.write(contents)
                f.flush()
                server = server_core.ServerCore.__new__(server_core.ServerCore)
                server.setup_encryption = Mock(return_value={})
                server.get_ssl_socket_options = Mock(return_value={"cert": f.name})
                server.disconnect_client = Mock()
                conn = SimpleNamespace(socktype="tcp", socktype_wrapped="tcp", options={})
                proto = Mock(_conn=conn, authenticators=[Mock()])
                proto.is_closed.return_value = False
                caps = typedict({"packet-types": ("ssl-upgrade",)})
                with patch.object(server_core, "SSL_UPGRADE", True):
                    server.verify_auth(proto, ("hello", caps), caps)
                if valid:
                    sent = proto.send_now.call_args.args[0]
                    self.assertEqual(sent, ("ssl-upgrade", {"cert-data": certificate}))
                    server.disconnect_client.assert_not_called()
                else:
                    proto.send_now.assert_not_called()
                    server.disconnect_client.assert_called_once()

    def test_ssh_upgrade_preserves_listener_authentication_type(self):
        server = server_core.ServerCore.__new__(server_core.ServerCore)
        server.auth_classes = {"tcp": ("password",)}
        server.display_name = ":100"
        original = SimpleNamespace(socktype_wrapped="tcp")
        upgraded = SimpleNamespace(socktype_wrapped="ssh")
        with patch("xpra.server.ssh.make_ssh_server_connection", return_value=upgraded):
            self.assertIs(server.handle_ssh_connection(original, {}), upgraded)
        self.assertEqual(upgraded.socktype_wrapped, "tcp")

    def test_ssh_password_uses_authentication_caps(self):
        server = server_core.ServerCore.__new__(server_core.ServerCore)
        server.auth_classes = {"tcp": ("password",)}
        server.display_name = ":100"
        authenticator = Mock()
        authenticator.get_challenge.return_value = (b"abcd", "xor")
        authenticator.choose_salt_digest.return_value = "xor"
        authenticator.authenticate.return_value = True
        server.make_authenticators = Mock(return_value=(authenticator,))
        conn = SimpleNamespace(socktype_wrapped="tcp", options={})

        def ssh_connection(_conn, _options, **kwargs):
            self.assertTrue(kwargs["password_auth"]("test", "secret"))
            return SimpleNamespace(socktype_wrapped="ssh")

        with patch("xpra.server.ssh.make_ssh_server_connection", side_effect=ssh_connection), \
             patch.object(server_core, "getuid", return_value=0), \
             patch.object(server_core, "get_salt", return_value=b"wxyz"), \
             patch.object(server_core, "gendigest", side_effect=(b"combined", b"response")):
            server.handle_ssh_connection(conn, {})
        caps = authenticator.authenticate.call_args.args[0]
        self.assertIsInstance(caps, typedict)
        self.assertEqual(caps["challenge_client_salt"], b"wxyz")
        self.assertEqual(caps["challenge_response"], b"response")

    def test_ssh_listener_auth_is_not_treated_as_none(self):
        server = server_core.ServerCore.__new__(server_core.ServerCore)
        server.auth_classes = {"tcp": ()}
        server.display_name = ":100"
        conn = SimpleNamespace(socktype_wrapped="tcp")
        upgraded = SimpleNamespace(socktype_wrapped="ssh")
        with patch("xpra.server.ssh.make_ssh_server_connection", return_value=upgraded) as make_connection:
            server.handle_ssh_connection(conn, {"auth": "file:filename=users.txt"})
        self.assertFalse(make_connection.call_args.kwargs["none_auth"])

    def test_readonly_hello_control_commands(self):
        server = server_core.ServerCore.__new__(server_core.ServerCore)
        server.readonly = False
        server.process_control_command = Mock(return_value=(0, "allowed"))
        proto = Mock(_conn=SimpleNamespace(options={"readonly": "yes"}))
        server.handle_command_request(proto, "start", "xterm")
        self.assertEqual(proto.send_now.call_args.args[0][1]["command_response"][0], 127)
        server.process_control_command.assert_not_called()
        server.handle_command_request(proto, "help")
        server.process_control_command.assert_called_once_with("help")

    def verify(self, challenged, result=True, exception=None):
        authenticator = Mock(passed=False, challenge_sent=challenged)
        authenticator.requires_challenge.return_value = challenged
        authenticator.authenticate.return_value = result
        authenticator.authenticate.side_effect = exception
        proto = SimpleNamespace(
            _conn=SimpleNamespace(socktype_wrapped="socket", socktype="socket"),
            is_closed=lambda: False,
            authenticators=[authenticator],
        )
        server = server_core.ServerCore.__new__(server_core.ServerCore)
        server.setup_encryption = Mock(return_value={})
        server.auth_failed = Mock()
        server.auth_verified = Mock()
        caps = typedict()
        with patch.object(server_core, "authlog"):
            server.verify_auth(proto, ("hello", caps), caps)
        authenticator.authenticate.assert_called_once_with(caps)
        return server

    def test_authenticator_exception(self):
        for challenged in (False, True):
            with self.subTest(challenged=challenged):
                server = self.verify(challenged, exception=ValueError("test authentication error"))
                server.auth_failed.assert_called_once()
                server.auth_verified.assert_not_called()

    def test_authenticator_result(self):
        for challenged in (False, True):
            for result in (False, True):
                with self.subTest(challenged=challenged, result=result):
                    server = self.verify(challenged, result=result)
                    self.assertEqual(server.auth_failed.call_count, int(not result))
                    self.assertEqual(server.auth_verified.call_count, int(result))


if __name__ == '__main__':
    unittest.main()
