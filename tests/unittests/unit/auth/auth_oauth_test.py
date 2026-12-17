#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from xpra.auth.oauth import Authenticator, OAuthRedirectHandler, get_bearer_token, get_header
from xpra.util.objects import typedict


def make_connection(headers: dict[str, str]):
    return SimpleNamespace(options={"http-headers": headers})


class FakeResponse:

    def __init__(self, data: dict | bytes):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc_val, _exc_tb):
        return False

    def read(self, size=-1):
        data = self.data if isinstance(self.data, bytes) else json.dumps(self.data).encode("utf-8")
        return data if size < 0 else data[:size]


class TestOAuthAuthenticator(unittest.TestCase):

    def test_get_header_case_insensitive(self):
        assert get_header({"authorization": "Bearer token"}, "Authorization") == "Bearer token"
        assert get_header({"Authorization": "Bearer token"}, "authorization") == "Bearer token"
        assert get_header({}, "Authorization") == ""

    def test_get_bearer_token(self):
        assert get_bearer_token("Bearer abc") == "abc"
        assert get_bearer_token("bearer abc") == "abc"
        assert get_bearer_token("Basic abc") == ""
        assert get_bearer_token("") == ""

    def test_static_token_from_websocket_header(self):
        a = Authenticator(connection=make_connection({"Authorization": "Bearer secret"}), token="secret")
        assert not a.requires_challenge()
        assert a.authenticate(typedict()) is True

    def test_static_token_from_capability(self):
        a = Authenticator(connection=make_connection({}), token="secret")
        assert a.authenticate(typedict({"oauth.token": "secret"})) is True

    def test_static_token_mismatch(self):
        a = Authenticator(connection=make_connection({"Authorization": "Bearer wrong"}), token="secret")
        assert a.authenticate(typedict()) is False

    def test_static_token_non_ascii(self):
        # `compare_digest` rejects non-ascii strings:
        a = Authenticator(connection=make_connection({"Authorization": "Bearer s\xe9cret"}), token="secret")
        assert a.authenticate(typedict()) is False
        a = Authenticator(connection=make_connection({}), token="secret")
        assert a.authenticate(typedict({"oauth.token": b"s\xe9cret"})) is False
        a = Authenticator(connection=make_connection({}), token="s\xe9cret")
        assert a.authenticate(typedict({"oauth.token": "s\xe9cret"})) is True

    def test_missing_configuration_fails(self):
        a = Authenticator(connection=make_connection({"Authorization": "Bearer secret"}))
        assert a.authenticate(typedict()) is False

    def test_missing_token_fails(self):
        a = Authenticator(connection=make_connection({}), token="secret")
        assert a.authenticate(typedict()) is False

    def test_introspection_active_token(self):
        a = Authenticator(connection=make_connection({"Authorization": "Bearer secret"}),
                          introspection_url="https://idp.example/introspect",
                          client_id="client", client_secret="secret",
                          scope="openid xpra", audience="xpra")

        def fake_urlopen(request, timeout=0):
            assert timeout > 0
            assert request.full_url == "https://idp.example/introspect"
            assert request.get_header("Authorization").startswith("Basic ")
            assert request.data == b"token=secret"
            return FakeResponse({
                "active": True,
                "scope": "openid profile xpra",
                "aud": ["xpra", "other"],
                "username": "alice",
            })

        with patch("xpra.auth.oauth.oauth_urlopen", fake_urlopen):
            assert a.authenticate(typedict()) is True
        assert a.username == "alice"

    def test_introspection_inactive_token(self):
        a = Authenticator(connection=make_connection({"Authorization": "Bearer secret"}),
                          introspection_url="https://idp.example/introspect", audience="xpra")
        with patch("xpra.auth.oauth.oauth_urlopen", lambda request, timeout=0: FakeResponse({"active": False})):
            assert a.authenticate(typedict()) is False

    def test_introspection_scope_mismatch(self):
        a = Authenticator(connection=make_connection({"Authorization": "Bearer secret"}),
                          introspection_url="https://idp.example/introspect", scope="xpra", audience="xpra")
        with patch("xpra.auth.oauth.oauth_urlopen",
                   lambda request, timeout=0: FakeResponse({"active": True, "scope": "openid"})):
            assert a.authenticate(typedict()) is False

    def test_introspection_audience_mismatch(self):
        a = Authenticator(connection=make_connection({"Authorization": "Bearer secret"}),
                          introspection_url="https://idp.example/introspect", audience="xpra")
        with patch("xpra.auth.oauth.oauth_urlopen",
                   lambda request, timeout=0: FakeResponse({"active": True, "aud": "other"})):
            assert a.authenticate(typedict()) is False
        for audience in (1, {"xpra": True}, ["other", 1]):
            with self.subTest(audience=audience):
                assert a.check_token_info({"active": True, "aud": audience, "username": "alice"}) is False

    def test_introspection_requires_audience(self):
        with self.assertRaisesRegex(ValueError, "audience is required"):
            Authenticator(connection=make_connection({}), introspection_url="https://idp.example/introspect")

    def test_introspection_token_type(self):
        a = Authenticator(connection=make_connection({}), introspection_url="https://idp.example/introspect", audience="xpra")
        base = {"active": True, "aud": "xpra", "username": "alice"}
        assert a.check_token_info(base) is True
        assert a.check_token_info(base | {"token_type": "bearer"}) is True
        assert a.check_token_info(base | {"token_type": "mac"}) is False
        assert a.check_token_info(base | {"token_type": 1}) is False

    def test_introspection_requires_username_claim(self):
        a = Authenticator(connection=make_connection({}), introspection_url="https://idp.example/introspect", audience="xpra")
        base = {"active": True, "aud": "xpra"}
        assert a.check_token_info(base) is False
        assert a.check_token_info(base | {"username": 1}) is False
        assert a.check_token_info(base | {"username": "alice"}) is True
        a = Authenticator(connection=make_connection({}), introspection_url="https://idp.example/introspect",
                          audience="xpra", username_claim="")
        assert a.check_token_info(base) is True

    def test_introspection_url_security(self):
        with self.assertRaisesRegex(ValueError, "absolute http or https"):
            Authenticator(connection=make_connection({}), introspection_url="file:///tmp/token", audience="xpra")
        with self.assertRaisesRegex(ValueError, "XPRA_OAUTH_ALLOW_HTTP"):
            Authenticator(connection=make_connection({}), introspection_url="http://idp.example/introspect", audience="xpra")
        with patch("xpra.auth.oauth.OAUTH_ALLOW_HTTP", True):
            Authenticator(connection=make_connection({}), introspection_url="http://idp.example/introspect", audience="xpra")

    def test_introspection_redirects(self):
        from urllib.request import Request
        request = Request("https://idp.example/introspect", data=b"token=secret")
        handler = OAuthRedirectHandler()
        assert handler.redirect_request(request, None, 302, "Found", {}, "https://idp.example/other") is not None
        assert handler.redirect_request(request, None, 302, "Found", {}, "https://idp.example:443/other") is not None
        assert handler.redirect_request(request, None, 302, "Found", {}, "https://other.example/collect") is None
        assert handler.redirect_request(request, None, 302, "Found", {}, "http://idp.example/collect") is None
        with patch("xpra.auth.oauth.OAUTH_ALLOW_UNSAFE_REDIRECTS", True):
            assert handler.redirect_request(request, None, 302, "Found", {}, "https://other.example/collect") is not None

    def test_introspection_response_limit(self):
        a = Authenticator(connection=make_connection({"Authorization": "Bearer secret"}),
                          introspection_url="https://idp.example/introspect", audience="xpra")
        with patch("xpra.auth.oauth.OAUTH_MAX_RESPONSE_SIZE", 8), \
                patch("xpra.auth.oauth.oauth_urlopen", lambda request, timeout=0: FakeResponse(b"0123456789")):
            assert a.authenticate(typedict()) is False


def main():
    unittest.main()


if __name__ == "__main__":
    main()
