#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import base64
import importlib.util
import os
import tempfile
import unittest
from unittest.mock import patch

from xpra.net.common import Packet
from xpra.util.objects import typedict
from unit.auth.auth_loopback_util import make_challenge_client


class FakeSocket:
    def get_channel_binding(self, name):
        if name == "tls-unique":
            return b"tls-binding"
        return None


class FakeConnection:
    _socket = FakeSocket()


class FakeProtocol:
    _conn = FakeConnection()


def stored_record(mechanism: str, password: str) -> str:
    from scramp import ScramMechanism
    salt, stored_key, server_key, iterations = ScramMechanism(mechanism).make_auth_info(password)

    def b64(v: bytes) -> str:
        return base64.b64encode(v).decode("ascii")

    return f"SCRAM${mechanism}${iterations}${b64(salt)}${b64(stored_key)}${b64(server_key)}"


@unittest.skipUnless(importlib.util.find_spec("scramp"), "scramp is not installed")
class ScramAuthTest(unittest.TestCase):

    def temp_password_file(self, data: str):
        f = tempfile.NamedTemporaryFile(mode="w", prefix="scram-auth-", delete=False)
        f.write(data)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def make_authenticator(self, data: str, **kwargs):
        from xpra.auth.scram import Authenticator
        kwargs.setdefault("username", "foo")
        kwargs.setdefault("connection", FakeConnection())
        return Authenticator(filename=self.temp_password_file(data), **kwargs)

    def make_handler(self, password: str, **kwargs):
        from xpra.challenge.scram import Handler
        kwargs.setdefault("display-desc", {"username": "foo"})
        return Handler(password=password, **kwargs)

    def make_responder(self, handler):
        replies, errors = [], []
        client = make_challenge_client(handler, handler.get_username(), replies, errors)

        def respond(challenge: bytes, digest: str, prompt: str = "password") -> typedict:
            client.do_process_challenge(Packet("challenge", challenge, {}, digest, "hmac+sha256", prompt))
            self.assertFalse(errors)
            self.assertEqual(len(replies), 1)
            response, client_salt = replies.pop()
            self.assertEqual(client_salt, b"")
            return typedict({"challenge_response": response})

        return respond

    def scram_roundtrip(self, password: str, data: str, **kwargs):
        auth = self.make_authenticator(data, **kwargs)
        handler_kwargs = {}
        if kwargs.get("connection"):
            handler_kwargs["protocol"] = FakeProtocol()
        handler = self.make_handler(password, **handler_kwargs)
        respond = self.make_responder(handler)
        salt, digest = auth.get_challenge(handler.get_digests())
        assert digest.endswith(":client-first")

        assert auth.authenticate(respond(salt, digest))
        challenge, digest, prompt = auth.get_next_challenge()
        assert digest.endswith(":server-first")

        assert auth.authenticate(respond(challenge, digest, prompt))
        challenge, digest, prompt = auth.get_next_challenge()
        assert digest.endswith(":server-final")

        ack = respond(challenge, digest, prompt)
        assert ack.bytesget("challenge_response") == b"OK"
        assert auth.authenticate(ack)
        assert auth.passed
        assert handler.is_done()
        return auth, handler

    def test_plaintext_password_roundtrip(self):
        self.scram_roundtrip("secret", "secret")

    def test_stored_key_roundtrip(self):
        self.scram_roundtrip("secret", stored_record("SCRAM-SHA-256", "secret"), mechanisms="SCRAM-SHA-256")

    def test_multifile_roundtrip(self):
        data = "\n".join((
            "# comment",
            "bar|wrong",
            f"foo|{stored_record('SCRAM-SHA-256', 'secret')}|1000|1000|:100",
        ))
        auth, _handler = self.scram_roundtrip("secret", data, mechanisms="SCRAM-SHA-256")
        assert auth.get_sessions()[2] == [":100"]

    def test_duplicate_username_is_rejected(self):
        auth = self.make_authenticator("foo|one|1000|1000|:10\nfoo|two|1001|1001|:11\n")
        self.assertEqual(auth.get_auth_info()[:4], ("one", 1000, 1000, [":10"]))

    def test_wrong_password_fails(self):
        auth = self.make_authenticator("secret", mechanisms="SCRAM-SHA-256")
        handler = self.make_handler("wrong", mechanisms="SCRAM-SHA-256")
        respond = self.make_responder(handler)
        salt, digest = auth.get_challenge(handler.get_digests())
        assert auth.authenticate(respond(salt, digest))
        challenge, digest, prompt = auth.get_next_challenge()
        assert not auth.authenticate(respond(challenge, digest, prompt))

    def test_missing_user_reaches_proof_verification_but_cannot_authenticate(self):
        from xpra.auth.scram import Authenticator
        from xpra.auth.sys_auth_base import DUMMY_PASSWORD

        filename = self.temp_password_file("another-user|secret")
        server_first = []
        for password in ("wrong", DUMMY_PASSWORD):
            with self.subTest(matches_synthetic_password=password == DUMMY_PASSWORD):
                auth = Authenticator(filename=filename, username="foo", mechanisms="SCRAM-SHA-256")
                handler = self.make_handler(password, mechanisms="SCRAM-SHA-256")
                respond = self.make_responder(handler)
                salt, digest = auth.get_challenge(handler.get_digests())
                self.assertTrue(auth.authenticate(respond(salt, digest)))
                challenge, digest, prompt = auth.get_next_challenge()
                self.assertEqual(digest, "SCRAM-SHA-256:server-first")
                server_first.append(challenge.split(b",", 1)[1])
                with patch.object(auth.scram_server, "set_client_final", wraps=auth.scram_server.set_client_final) as verify:
                    self.assertFalse(auth.authenticate(respond(challenge, digest, prompt)))
                verify.assert_called_once()
                self.assertFalse(auth.passed)
                self.assertIsNone(auth.sessions)
                self.assertEqual(auth.get_next_challenge(), (b"", "", ""))
        self.assertEqual(server_first[0], server_first[1])

    def test_sha1_disabled_by_default(self):
        from xpra.challenge.scram import Handler
        handler = Handler(password="secret", mechanisms="SCRAM-SHA-1")
        assert handler.get_digests() == ()
        handler = Handler(password="secret", mechanisms="SCRAM-SHA-1", **{"legacy-sha1": "yes"})
        assert "SCRAM-SHA-1" in handler.get_digests()

    def test_plus_requires_channel_binding(self):
        from xpra.challenge.scram import Handler
        handler = Handler(password="secret", mechanisms="SCRAM-SHA-256")
        assert "SCRAM-SHA-256-PLUS" not in handler.get_digests()
        handler = Handler(password="secret", mechanisms="SCRAM-SHA-256", protocol=FakeProtocol())
        assert "SCRAM-SHA-256-PLUS" in handler.get_digests()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
