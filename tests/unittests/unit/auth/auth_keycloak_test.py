#!/usr/bin/env python3

import json
import sys
import unittest
from collections import OrderedDict
from time import time
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from xpra.net.common import Packet
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.os_util import POSIX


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
    init_options = {}
    token_calls = []
    request_timeouts = []
    provider_calls = []
    discovery = None
    token_info = {"active": True}
    token_response = {"access_token": "access-token"}
    signing_keys = {}
    user_info = {"preferred_username": "alice"}

    def __init__(self, **kwargs):
        self.options = kwargs
        self.__class__.init_options = kwargs
        self.connection = SimpleNamespace(timeout=kwargs.get("timeout"))

    def well_known(self):
        self.__class__.provider_calls.append("discovery")
        self.__class__.request_timeouts.append(self.connection.timeout)
        if self.discovery is not None:
            return self.discovery
        return {"issuer": f"{self.options['server_url']}realms/{self.options['realm_name']}"}

    def token(self, **kwargs):
        self.__class__.provider_calls.append("token")
        self.__class__.request_timeouts.append(self.connection.timeout)
        self.__class__.token_calls.append(kwargs)
        return self.token_response

    def introspect(self, access_token):
        self.__class__.provider_calls.append("introspect")
        self.__class__.request_timeouts.append(self.connection.timeout)
        return self.token_info

    def userinfo(self, access_token):
        self.__class__.provider_calls.append("userinfo")
        self.__class__.request_timeouts.append(self.connection.timeout)
        return self.user_info

    def certs(self):
        self.__class__.provider_calls.append("certs")
        self.__class__.request_timeouts.append(self.connection.timeout)
        return self.signing_keys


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
        from xpra.auth import keycloak
        cache = patch.multiple(keycloak, DISCOVERY_CACHE=OrderedDict(), SIGNING_KEYS_CACHE=OrderedDict())
        cache.start()
        self.addCleanup(cache.stop)
        FakeKeycloakOpenID.init_options = {}
        FakeKeycloakOpenID.token_calls = []
        FakeKeycloakOpenID.request_timeouts = []
        FakeKeycloakOpenID.provider_calls = []
        FakeKeycloakOpenID.user_info = {"preferred_username": "alice"}
        FakeKeycloakOpenID.discovery = None
        FakeKeycloakOpenID.token_info = {"active": True}
        FakeKeycloakOpenID.token_response = {"access_token": "access-token"}
        FakeKeycloakOpenID.signing_keys = {}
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
            self.assertFalse(authenticator.check(json.dumps({"code": "code", "state": ""}).encode()))
            self.assertFalse(authenticator.check(json.dumps({"code": "code", "state": state}).encode()))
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
        self.assertEqual(FakeKeycloakOpenID.provider_calls, ["discovery", "token", "introspect", "userinfo"])

    def test_userinfo_only_uses_the_freshly_exchanged_access_token(self):
        with patch.dict(sys.modules, fake_modules()), patch.object(FakeKeycloakOpenID, "userinfo",
                                                                   return_value={"preferred_username": "alice"}) as userinfo:
            authenticator, result = self.authenticate(**{"claims-source": "userinfo"})
        self.assertTrue(result)
        self.assertEqual(authenticator.username, "alice")
        userinfo.assert_called_once_with("access-token")
        self.assertEqual(FakeKeycloakOpenID.provider_calls, ["discovery", "token"])

    def test_userinfo_only_requires_identity_claims(self):
        FakeKeycloakOpenID.user_info = {}
        with patch.dict(sys.modules, fake_modules()):
            self.assertFalse(self.authenticate(**{"claims-source": "userinfo"})[1])
        self.assertEqual(FakeKeycloakOpenID.provider_calls, ["discovery", "token", "userinfo"])

    def test_introspection_only_reads_username_and_groups(self):
        FakeKeycloakOpenID.token_info = {
            "active": True, "preferred_username": "bob", "xpra": {"groups": ["users"]},
        }
        with patch.dict(sys.modules, fake_modules()):
            authenticator, result = self.authenticate(claim_field="xpra.groups", auth_groups="users", **{"claims-source": "introspection"})
        self.assertTrue(result)
        self.assertEqual(authenticator.username, "bob")
        self.assertEqual(FakeKeycloakOpenID.provider_calls, ["discovery", "token", "introspect"])

    def test_introspection_only_rejects_missing_or_invalid_claims(self):
        with patch.dict(sys.modules, fake_modules()):
            for claims in (
                {"active": 1, "preferred_username": "bob", "groups": ["users"]},
                {"active": False, "preferred_username": "bob", "groups": ["users"]},
                {"active": True, "groups": ["users"]},
                {"active": True, "preferred_username": "bob"},
                {"active": True, "preferred_username": "bob", "groups": {"users": False}},
                {"active": True, "preferred_username": "bob", "groups": ["other"]},
            ):
                with self.subTest(claims=claims):
                    FakeKeycloakOpenID.token_info = claims
                    self.assertFalse(self.authenticate(claim_field="groups", auth_groups="users", **{"claims-source": "introspection"})[1])
        self.assertNotIn("userinfo", FakeKeycloakOpenID.provider_calls)

    def make_id_token(self, authenticator, signing_key, overrides=None, algorithm="RS256"):
        from jwcrypto.jwt import JWT
        now = int(time())
        claims = {
            "iss": authenticator.issuer, "sub": "account-id", "aud": authenticator.client_id, "iat": now,
            "exp": now + 60, "nonce": authenticator.nonce, "preferred_username": "alice", "groups": ["users"],
        }
        claims.update(overrides or {})
        token = JWT(header={"alg": algorithm, "kid": signing_key["kid"]}, claims=claims)
        token.make_signed_token(signing_key)
        FakeKeycloakOpenID.token_response = {"id_token": token.serialize()}
        response = json.dumps({"code": "code", "state": authenticator.state}).encode()
        return authenticator.check(response)

    def id_token_authenticator(self, **kwargs):
        authenticator = self.make_authenticator(**{"claims-source": "id-token"}, **kwargs)
        authenticator.get_challenge(("keycloak",))
        return authenticator

    def jwk_module(self):
        try:
            from jwcrypto import jwk
        except ImportError:
            self.skipTest("jwcrypto is needed for signed ID token tests")
        return jwk

    def test_id_token_validates_and_reuses_cached_discovery_and_keys(self):
        key = self.jwk_module().JWK.generate(kty="RSA", size=2048, kid="signer")
        FakeKeycloakOpenID.signing_keys = {"keys": [key.export_public(as_dict=True)]}
        with patch.dict(sys.modules, fake_modules()):
            auth = self.id_token_authenticator(username="mallory", claim_field="groups", auth_groups="users")
            self.assertEqual(FakeWebApplicationClient.request["nonce"], auth.nonce)
            self.assertTrue(self.make_id_token(auth, key))
            self.assertEqual(auth.username, "alice")
            second = self.id_token_authenticator()
            self.assertNotEqual(second.nonce, auth.nonce)
            self.assertTrue(self.make_id_token(second, key, {"aud": [second.client_id]}))
        self.assertEqual(FakeKeycloakOpenID.provider_calls, ["discovery", "token", "certs", "token"])

    def test_id_token_requires_valid_signature_and_claims(self):
        jwk = self.jwk_module()
        key = jwk.JWK.generate(kty="RSA", size=2048, kid="signer")
        other_key = jwk.JWK.generate(kty="RSA", size=2048, kid="signer")
        FakeKeycloakOpenID.signing_keys = {"keys": [key.export_public(as_dict=True)]}
        bad_claims = (
            {"iss": "https://other.example/realms/xpra"}, {"sub": ""}, {"aud": "other-client"},
            {"aud": ["example_client", "other-client"]}, {"azp": "other-client"}, {"nonce": "other-nonce"},
            {"exp": 1}, {"exp": None}, {"exp": True}, {"iat": None},
            {"nbf": int(time()) + 600}, {"preferred_username": ""}, {"groups": []},
        )
        with patch.dict(sys.modules, fake_modules()):
            self.assertFalse(self.make_id_token(self.id_token_authenticator(), other_key))
            self.assertFalse(self.make_id_token(self.id_token_authenticator(), key, algorithm="RS512"))
            for claims in bad_claims:
                with self.subTest(claims=claims):
                    auth = self.id_token_authenticator(claim_field="groups", auth_groups="users")
                    self.assertFalse(self.make_id_token(auth, key, claims))

    def test_id_token_refetches_signing_keys_after_expiry(self):
        from xpra.auth import keycloak
        jwk = self.jwk_module()
        first = jwk.JWK.generate(kty="RSA", size=2048, kid="first")
        second = jwk.JWK.generate(kty="RSA", size=2048, kid="second")
        FakeKeycloakOpenID.signing_keys = {"keys": [first.export_public(as_dict=True)]}
        with patch.dict(sys.modules, fake_modules()), patch.object(keycloak, "monotonic", return_value=100) as clock:
            self.assertTrue(self.make_id_token(self.id_token_authenticator(), first))
            FakeKeycloakOpenID.signing_keys = {"keys": [second.export_public(as_dict=True)]}
            clock.return_value += keycloak.SIGNING_KEYS_TTL
            self.assertTrue(self.make_id_token(self.id_token_authenticator(), second))
            self.assertFalse(self.make_id_token(self.id_token_authenticator(), first))
        self.assertEqual(FakeKeycloakOpenID.provider_calls.count("certs"), 2)

    def test_id_token_with_real_sdk_and_mocked_http(self):
        try:
            import oauthlib.oauth2  # noqa: F401
            from keycloak.connection import ConnectionManager
        except ImportError:
            self.skipTest("oauthlib and python-keycloak are needed for the provider SDK test")
        key = self.jwk_module().JWK.generate(kty="RSA", size=2048, kid="signer")
        auth = self.make_authenticator(server_url="https://keycloak.example", realm_name="xpra", **{"claims-source": "id-token"})
        challenge, _digest = auth.get_challenge(("keycloak",))
        params = parse_qs(urlsplit(challenge.decode()).query)
        self.assertEqual(params["nonce"], [auth.nonce])
        self.assertEqual(params["state"], [auth.state])

        def response(data):
            return MagicMock(status_code=200, json=lambda: data)

        metadata = response({"issuer": auth.issuer})
        jwks = response({"keys": [key.export_public(as_dict=True)]})
        prefix = "realms/xpra/protocol/openid-connect"
        with patch.object(ConnectionManager, "raw_get", side_effect=(metadata, jwks)) as get, \
                patch.object(ConnectionManager, "raw_post", side_effect=lambda *a, **kw: response(FakeKeycloakOpenID.token_response)) as post:
            self.assertTrue(self.make_id_token(auth, key))
        self.assertEqual([call.args[0] for call in get.call_args_list], ["realms/xpra/.well-known/openid-configuration", f"{prefix}/certs"])
        self.assertEqual(post.call_args.args[0], f"{prefix}/token")
        self.assertEqual(post.call_args.kwargs["data"]["code_verifier"], auth.code_verifier)

    @unittest.skipUnless(POSIX, "requires the POSIX user database")
    def test_keycloak_username_replaces_cached_local_identity(self):
        users = {
            "mallory": SimpleNamespace(pw_uid=1001, pw_gid=1002),
            "alice": SimpleNamespace(pw_uid=2001, pw_gid=2002),
        }
        with patch.dict(sys.modules, fake_modules()), patch("pwd.getpwnam", side_effect=users.__getitem__):
            authenticator, result = self.authenticate()
            self.assertTrue(result)
            self.assertEqual(authenticator.get_uid(), 2001)
            self.assertEqual(authenticator.get_gid(), 2002)

            del users["alice"]
            authenticator, result = self.authenticate()
            self.assertTrue(result)
            with self.assertRaisesRegex(RuntimeError, "alice"):
                authenticator.get_uid()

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

    def test_provider_request_budget(self):
        clock = (100, 101, 102, 103, 104, 105)
        with patch.dict(sys.modules, fake_modules()), patch("xpra.auth.keycloak.monotonic", side_effect=clock):
            _authenticator, result = self.authenticate(timeout=10, **{"max-retries": 2})
        self.assertTrue(result)
        self.assertEqual(FakeKeycloakOpenID.init_options["timeout"], 10)
        self.assertEqual(FakeKeycloakOpenID.init_options["max_retries"], 2)
        self.assertEqual(FakeKeycloakOpenID.request_timeouts, [9, 8, 7, 6])

    def test_provider_request_deadline(self):
        with patch.dict(sys.modules, fake_modules()), patch("xpra.auth.keycloak.monotonic", side_effect=(100, 101, 111)):
            _authenticator, result = self.authenticate(timeout=10)
        self.assertFalse(result)
        self.assertEqual(FakeKeycloakOpenID.request_timeouts, [9])
        self.assertEqual(FakeKeycloakOpenID.token_calls, [])

    def test_discovery_issuer_is_checked_before_token_exchange(self):
        with patch.dict(sys.modules, fake_modules()):
            for discovery in ({}, {"issuer": "https://wrong.example/realms/xpra"}):
                with self.subTest(discovery=discovery):
                    FakeKeycloakOpenID.discovery = discovery
                    self.assertFalse(self.authenticate()[1])
                    self.assertEqual(FakeKeycloakOpenID.token_calls, [])
            issuer = "https://keycloak.example/realms/xpra"
            FakeKeycloakOpenID.discovery = {"issuer": issuer}
            self.assertTrue(self.authenticate(issuer=issuer)[1])

    def test_discovery_cache_expires(self):
        from xpra.auth import keycloak
        with patch.dict(sys.modules, fake_modules()), patch.object(keycloak, "monotonic", return_value=100) as clock:
            self.assertTrue(self.authenticate()[1])
            self.assertEqual(len(FakeKeycloakOpenID.request_timeouts), 4)
            self.assertTrue(self.authenticate()[1])
            self.assertEqual(len(FakeKeycloakOpenID.request_timeouts), 7)
            clock.return_value += keycloak.DISCOVERY_TTL
            self.assertTrue(self.authenticate()[1])
            self.assertEqual(len(FakeKeycloakOpenID.request_timeouts), 11)

    def test_provider_success_after_deadline_is_rejected(self):
        clock = (100, 101, 102, 103, 104, 111)
        with patch.dict(sys.modules, fake_modules()), patch("xpra.auth.keycloak.monotonic", side_effect=clock):
            authenticator, result = self.authenticate(timeout=10)
        self.assertFalse(result)
        self.assertEqual(authenticator.username, "mallory")
        self.assertEqual(FakeKeycloakOpenID.request_timeouts, [9, 8, 7, 6])

    def test_provider_concurrency_limit(self):
        semaphore = MagicMock()
        semaphore.acquire.return_value = False
        with patch.dict(sys.modules, fake_modules()), patch("xpra.auth.keycloak.KEYCLOAK_REQUEST_SEMAPHORE", semaphore):
            _authenticator, result = self.authenticate()
        self.assertFalse(result)
        semaphore.acquire.assert_called_once_with(blocking=False)
        semaphore.release.assert_not_called()

    def test_client_refuses_unencrypted_keycloak_challenge(self):
        from xpra.client.base.challenge import Challenge
        proto = SocketProtocol.__new__(SocketProtocol)
        proto.secure_channel = None
        proto._conn = SimpleNamespace(socktype="tcp", options={})
        client_challenge = MagicMock()
        client_challenge.client._protocol = proto
        packet = Packet("challenge", b"authorization-url", {}, "keycloak", "hmac+sha256", "keycloak")
        self.assertFalse(proto.is_sending_encrypted())
        self.assertFalse(Challenge.validate_challenge_packet(client_challenge, packet))
        client_challenge.auth_error.assert_called_once()
        client_challenge.get_subsystem.assert_not_called()

        proto._conn.socktype = "ssl"
        self.assertTrue(Challenge.validate_challenge_packet(client_challenge, packet))

        proto._conn.socktype = "tcp"
        proto.secure_channel = MagicMock()
        self.assertTrue(Challenge.validate_challenge_packet(client_challenge, packet))


if __name__ == "__main__":
    unittest.main()
