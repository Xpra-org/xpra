#!/usr/bin/env python3

import json
import sys
import unittest
from types import ModuleType
from unittest.mock import patch


class FakeWebApplicationClient:
    request = {}

    def __init__(self, client_id):
        self.client_id = client_id

    def prepare_request_uri(self, uri, **kwargs):
        self.__class__.request = {"uri": uri, **kwargs}
        return uri + "?authorization-request"


class FakeKeycloakError(Exception):
    pass


class FakeKeycloakOpenID:
    token_calls = []
    user_info = {"preferred_username": "alice"}

    def __init__(self, **kwargs):
        self.options = kwargs

    def well_known(self):
        return {}

    def token(self, **kwargs):
        self.__class__.token_calls.append(kwargs)
        return {"access_token": "access-token"}

    def introspect(self, access_token):
        return {"active": True}

    def userinfo(self, access_token):
        return self.user_info


def fake_modules():
    oauthlib = ModuleType("oauthlib")
    oauth2 = ModuleType("oauthlib.oauth2")
    oauth2.WebApplicationClient = FakeWebApplicationClient
    oauthlib.oauth2 = oauth2
    keycloak = ModuleType("keycloak")
    keycloak.KeycloakOpenID = FakeKeycloakOpenID
    exceptions = ModuleType("keycloak.exceptions")
    exceptions.KeycloakError = FakeKeycloakError
    keycloak.exceptions = exceptions
    return {
        "oauthlib": oauthlib,
        "oauthlib.oauth2": oauth2,
        "keycloak": keycloak,
        "keycloak.exceptions": exceptions,
    }


class TestKeycloakAuthenticator(unittest.TestCase):

    def setUp(self):
        FakeKeycloakOpenID.token_calls = []
        FakeKeycloakOpenID.user_info = {"preferred_username": "alice"}
        FakeWebApplicationClient.request = {}

    def make_authenticator(self, **kwargs):
        from xpra.auth.keycloak import Authenticator
        kwargs["username"] = kwargs.get("username", "alice")
        return Authenticator(**kwargs)

    def test_state_and_pkce_bind_authorization_response(self):
        with patch.dict(sys.modules, fake_modules()):
            authenticator = self.make_authenticator()
            challenge, digest = authenticator.get_challenge(("keycloak",))
            self.assertTrue(challenge)
            self.assertEqual(digest, "keycloak")
            request = FakeWebApplicationClient.request
            self.assertEqual(request["state"], authenticator.state)
            self.assertEqual(request["code_challenge_method"], "S256")
            self.assertTrue(request["code_challenge"])

            self.assertFalse(authenticator.check(json.dumps({"code": "code"}).encode()))
            self.assertFalse(authenticator.check(json.dumps({"code": "code", "state": "wrong"}).encode()))
            self.assertEqual(FakeKeycloakOpenID.token_calls, [])

            state = authenticator.state
            self.assertTrue(authenticator.check(json.dumps({"code": "code", "state": state}).encode()))
            self.assertEqual(authenticator.state, "")
            self.assertEqual(FakeKeycloakOpenID.token_calls, [{
                "code": "code",
                "grant_type": "authorization_code",
                "redirect_uri": authenticator.redirect_uri,
                "code_verifier": authenticator.code_verifier,
            }])

    def authenticate(self, username="mallory", **kwargs):
        authenticator = self.make_authenticator(username=username, **kwargs)
        authenticator.get_challenge(("keycloak",))
        response = json.dumps({"code": "code", "state": authenticator.state}).encode()
        return authenticator, authenticator.check(response)

    def test_keycloak_username_replaces_requested_username_by_default(self):
        with patch.dict(sys.modules, fake_modules()):
            authenticator, result = self.authenticate()
        self.assertTrue(result)
        self.assertEqual(authenticator.username, "alice")

    def test_match_username(self):
        with patch.dict(sys.modules, fake_modules()):
            authenticator, result = self.authenticate(**{"match-username": "yes"})
            self.assertFalse(result)
            self.assertEqual(authenticator.username, "mallory")
            authenticator, result = self.authenticate(username="alice", **{"match-username": "yes"})
        self.assertTrue(result)
        self.assertEqual(authenticator.username, "alice")

    def test_invalid_keycloak_username(self):
        with patch.dict(sys.modules, fake_modules()):
            for username in (None, "", 42):
                with self.subTest(username=username):
                    FakeKeycloakOpenID.user_info = {"preferred_username": username}
                    authenticator, result = self.authenticate()
                    self.assertFalse(result)
                    self.assertEqual(authenticator.username, "mallory")

    def test_error_log_control_characters_are_filtered(self):
        with patch.dict(sys.modules, fake_modules()), patch("xpra.auth.keycloak.log") as log:
            authenticator = self.make_authenticator()
            authenticator.get_challenge(("keycloak",))
            response = json.dumps({
                "error": "bad\nerror\u202e",
                "error_description": "oops\r\n\x1b[31m",
            }).encode()
            self.assertFalse(authenticator.check(response))
        log.error.assert_any_call("%s: %s", "bad error", "oops  [31m")


if __name__ == "__main__":
    unittest.main()
