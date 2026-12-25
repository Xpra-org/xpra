# This file is part of Xpra.
# Copyright (C) 2016 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2022 Nathalie Casati <nat@yuka.ch>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""Keycloak authorization-code authentication.

The ``issuer`` option (or ``XPRA_KEYCLOAK_ISSUER``) pins the advertised
realm issuer when it differs from the realm URL built from ``server_url``.
The ``claims-source`` option (or ``XPRA_KEYCLOAK_CLAIMS_SOURCE``) defaults to
``introspection+userinfo``. Set it to ``userinfo`` to rely on UserInfo accepting
the freshly exchanged access token and skip the separate token activity check.
Set it to ``introspection`` to get all claims from the active-token response.
For that mode, expose ``preferred_username`` and any required groups in the
realm's token introspection mappers.
Set it to ``id-token`` to verify the RS256-signed ID token locally using the
realm's cached public keys. Expose ``preferred_username`` and any required
groups in the ID token. This mode skips live token activity checks.
"""

import os
import sys
import json
import hmac
import secrets
from base64 import urlsafe_b64encode
from collections import OrderedDict
from collections.abc import Callable, Sequence
from hashlib import sha256
from math import inf
from threading import BoundedSemaphore, Lock
from time import monotonic, time
from urllib.parse import urlsplit

from xpra.auth.sys_auth_base import SysAuthenticator, log
from xpra.util.env import envbool, envint
from xpra.util.parsing import TRUE_OPTIONS
from xpra.util.str_fn import single_line

KEYCLOAK_SERVER_URL = os.environ.get("XPRA_KEYCLOAK_SERVER_URL", "https://localhost:8080/auth/")
KEYCLOAK_REALM_NAME = os.environ.get("XPRA_KEYCLOAK_REALM_NAME", "example_realm")
KEYCLOAK_CLIENT_ID = os.environ.get("XPRA_KEYCLOAK_CLIENT_ID", "example_client")
KEYCLOAK_CLIENT_SECRET_KEY = os.environ.get("XPRA_KEYCLOAK_CLIENT_SECRET_KEY", "secret")
KEYCLOAK_REDIRECT_URI = os.environ.get("XPRA_KEYCLOAK_REDIRECT_URI", "http://localhost/login/")
KEYCLOAK_CLAIM_FIELD = os.environ.get("XPRA_KEYCLOAK_CLAIM_FIELD", "")  # field containing groups claim
KEYCLOAK_AUTH_GROUPS = os.environ.get("XPRA_KEYCLOAK_AUTH_GROUPS", "")  # authorized groups
KEYCLOAK_AUTH_CONDITION = os.environ.get("XPRA_KEYCLOAK_AUTH_CONDITION", "and")  # authentication condition
KEYCLOAK_SCOPE = os.environ.get("XPRA_KEYCLOAK_SCOPE", "openid")
KEYCLOAK_GRANT_TYPE = os.environ.get("XPRA_KEYCLOAK_GRANT_TYPE", "authorization_code")
KEYCLOAK_MATCH_USERNAME = envbool("XPRA_KEYCLOAK_MATCH_USERNAME", False)
KEYCLOAK_CLAIMS_SOURCE = os.environ.get("XPRA_KEYCLOAK_CLAIMS_SOURCE", "introspection+userinfo")
KEYCLOAK_TIMEOUT = max(1, envint("XPRA_KEYCLOAK_TIMEOUT", 10))
KEYCLOAK_MAX_RETRIES = max(0, envint("XPRA_KEYCLOAK_MAX_RETRIES", 0))
KEYCLOAK_MAX_CONCURRENT_REQUESTS = max(1, envint("XPRA_KEYCLOAK_MAX_CONCURRENT_REQUESTS", 10))
KEYCLOAK_REQUEST_SEMAPHORE = BoundedSemaphore(KEYCLOAK_MAX_CONCURRENT_REQUESTS)
DISCOVERY_TTL = 300
DISCOVERY_CACHE: OrderedDict[tuple[str, str, str], tuple[float, str]] = OrderedDict()
DISCOVERY_LOCK = Lock()
SIGNING_KEYS_TTL = 300
SIGNING_KEYS_CACHE: OrderedDict = OrderedDict()
SIGNING_KEYS_LOCK = Lock()


def discover_issuer(provider, cache_key: tuple[str, str, str], started: float, time_remaining: Callable[[], float]) -> str:
    with DISCOVERY_LOCK:
        cached = DISCOVERY_CACHE.get(cache_key)
        if cached and started < cached[0]:
            DISCOVERY_CACHE.move_to_end(cache_key)
            return cached[1]

    provider.connection.timeout = time_remaining()
    metadata = provider.well_known()
    issuer = metadata.get("issuer") if isinstance(metadata, dict) else None
    if issuer != cache_key[2]:
        raise ValueError("provider discovery issuer does not match the configured realm issuer")

    with DISCOVERY_LOCK:
        DISCOVERY_CACHE[cache_key] = started + DISCOVERY_TTL, issuer
        DISCOVERY_CACHE.move_to_end(cache_key)
        if len(DISCOVERY_CACHE) > 64:
            DISCOVERY_CACHE.popitem(last=False)
    return issuer


def get_signing_keys(provider, cache_key: tuple[str, str, str], started: float, time_remaining: Callable[[], float]):
    from jwcrypto.common import JWException  # pylint: disable=import-outside-toplevel
    from jwcrypto.jwk import JWKSet  # pylint: disable=import-outside-toplevel
    with SIGNING_KEYS_LOCK:
        cached = SIGNING_KEYS_CACHE.get(cache_key)
        if cached and started < cached[0]:
            SIGNING_KEYS_CACHE.move_to_end(cache_key)
            return cached[1]

    provider.connection.timeout = time_remaining()
    response = provider.certs()
    if not isinstance(response, dict) or not isinstance(response.get("keys"), list) or not response["keys"]:
        raise ValueError("missing Keycloak signing keys")
    try:
        keys = JWKSet.from_json(json.dumps(response))
    except (JWException, TypeError, ValueError) as e:
        raise ValueError("invalid Keycloak signing keys") from e
    with SIGNING_KEYS_LOCK:
        SIGNING_KEYS_CACHE[cache_key] = started + SIGNING_KEYS_TTL, keys
        SIGNING_KEYS_CACHE.move_to_end(cache_key)
        if len(SIGNING_KEYS_CACHE) > 64:
            SIGNING_KEYS_CACHE.popitem(last=False)
    return keys


class Authenticator(SysAuthenticator):

    __slots__ = (
        "auth_condition", "auth_groups", "claim_field", "claims_source", "client_id", "client_secret_key", "code_verifier", "grant_type",
        "issuer", "match_username", "max_retries", "nonce", "realm_name", "redirect_uri", "scope", "server_url", "state", "timeout",
    )

    def __init__(self, **kwargs):
        self.server_url = kwargs.pop("server_url", KEYCLOAK_SERVER_URL).rstrip("/") + "/"
        self.realm_name = kwargs.pop("realm_name", KEYCLOAK_REALM_NAME)
        realm_url = f"{self.server_url}realms/{self.realm_name}"
        self.issuer = kwargs.pop("issuer", os.environ.get("XPRA_KEYCLOAK_ISSUER", realm_url))
        if not self.issuer:
            raise ValueError("keycloak issuer cannot be empty")
        self.client_id = kwargs.pop("client_id", KEYCLOAK_CLIENT_ID)
        self.client_secret_key = kwargs.pop("client_secret_key", KEYCLOAK_CLIENT_SECRET_KEY)
        self.redirect_uri = kwargs.pop("redirect_uri", KEYCLOAK_REDIRECT_URI)
        self.claim_field = kwargs.pop("claim_field", KEYCLOAK_CLAIM_FIELD)
        self.claims_source = kwargs.pop("claims-source", KEYCLOAK_CLAIMS_SOURCE)
        if self.claims_source not in ("introspection+userinfo", "userinfo", "introspection", "id-token"):
            raise ValueError(f"invalid keycloak claims-source {self.claims_source!r}")
        self.auth_groups = set(kwargs.pop("auth_groups", KEYCLOAK_AUTH_GROUPS).split())
        self.auth_condition = kwargs.pop("auth_condition", KEYCLOAK_AUTH_CONDITION)
        self.scope = kwargs.pop("scope", KEYCLOAK_SCOPE)
        self.grant_type = kwargs.pop("grant_type", KEYCLOAK_GRANT_TYPE)
        self.match_username = str(kwargs.pop("match-username", KEYCLOAK_MATCH_USERNAME)).lower() in TRUE_OPTIONS
        self.timeout = max(1, int(kwargs.pop("timeout", KEYCLOAK_TIMEOUT)))
        self.max_retries = max(0, int(kwargs.pop("max-retries", KEYCLOAK_MAX_RETRIES)))
        self.nonce = ""
        if self.claims_source == "id-token":
            if urlsplit(self.server_url).scheme != "https" or urlsplit(self.issuer).scheme != "https":
                raise ValueError("keycloak id-token mode requires an HTTPS provider and issuer")
            if "openid" not in self.scope.split():
                raise ValueError("keycloak id-token mode requires the openid scope")
            self.nonce = secrets.token_urlsafe(32)

        # use keycloak as default prompt
        kwargs["prompt"] = kwargs.pop("prompt", "keycloak")

        if self.grant_type != "authorization_code":
            raise ValueError(f"grant type {self.grant_type!r} is not supported, only \"authorization_code\"")

        super().__init__(**kwargs)
        log("keycloak auth: server_url=%s, client_id=%s, realm_name=%s, redirect_uri=%s, scope=%s, grant_type=%s",
            self.server_url, self.client_id, self.realm_name, self.redirect_uri, self.scope, self.grant_type)

        try:
            # noinspection PyPackageRequirements
            from oauthlib.oauth2 import WebApplicationClient
            # Get authorization code
            client = WebApplicationClient(self.client_id)
            self.state = secrets.token_urlsafe(32)
            self.code_verifier = secrets.token_urlsafe(64)
            code_challenge = urlsafe_b64encode(sha256(self.code_verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
            authorization_url = realm_url + "/protocol/openid-connect/auth"
            client_uri = client.prepare_request_uri(authorization_url,
                                                    redirect_uri=self.redirect_uri,
                                                    scope=[self.scope],
                                                    state=self.state,
                                                    code_challenge=code_challenge,
                                                    code_challenge_method="S256",
                                                    **({"nonce": self.nonce} if self.nonce else {}),
                                                    )
            self.salt = client_uri.encode("utf8")
        except ImportError as e:  # pragma: no cover
            log("check(..)", exc_info=True)
            log.warn("Warning: cannot use keycloak authentication:")
            log.warn(" %s", e)
            # unsure how to fail the auth at this point so we raise the exception
            raise

    def __repr__(self):
        return "keycloak"

    def get_challenge(self, digests: Sequence[str]) -> tuple[bytes, str]:
        if self.is_challenge_already_sent():
            return b"", ""
        if "keycloak" not in digests:
            log.error("Error: client does not support keycloak authentication")
            return b"", ""
        self.challenge_sent = True
        return self.salt, "keycloak"

    def check(self, response_json: bytes) -> bool:
        log(f"check({response_json!r})")
        if self.is_challenge_missing():
            return False
        if not response_json:
            log.error("Error: keycloak authentication failed")
            log.error(" invalid response received from authorization endpoint")
            return False

        try:
            response = json.loads(response_json)
        except (json.JSONDecodeError, TypeError):
            log.error("Error: keycloak authentication failed")
            log.error(" invalid response received from authorization endpoint")
            log("failed to parse json: %r", response_json, exc_info=True)
            return False
        log(f"json.loads({response_json!r})={response!r}")

        if not isinstance(response, dict):
            log.error("Error: keycloak authentication failed")
            log.error(" invalid response received from authorization endpoint")
            log("response is of type %r but dict type is required", type(response))
            log("failed to load response %r", response)
            return False

        log("check(%r)", response)
        auth_code = response.get("code")
        error = response.get("error")

        if error:
            log.error("Error: keycloak authentication failed")
            log.error("%s: %s", single_line(str(error)), single_line(str(response.get("error_description"))))
            return False

        state = response.get("state")
        if not self.state or not isinstance(state, str) or not state.isascii() or not hmac.compare_digest(state, self.state):
            log.error("Error: keycloak authentication failed")
            log.error(" authorization response state does not match")
            return False

        if not isinstance(auth_code, str) or not auth_code:
            log.error("Error: keycloak authentication failed")
            log.error(" invalid response received from authorization endpoint")
            return False
        # A state value belongs to one authorization attempt and must not be replayed.
        self.state = ""

        if not KEYCLOAK_REQUEST_SEMAPHORE.acquire(blocking=False):
            log.error("Error: keycloak authentication failed as the provider request limit has been reached")
            return False
        try:
            return self.check_provider(auth_code)
        finally:
            KEYCLOAK_REQUEST_SEMAPHORE.release()

    def check_provider(self, auth_code: str) -> bool:
        try:
            # pylint: disable=import-outside-toplevel
            from keycloak import KeycloakOpenID
            from keycloak.exceptions import KeycloakError
        except ImportError as e:
            log("check(..)", exc_info=True)
            log.warn("Warning: cannot use keycloak authentication:")
            log.warn(" %s", e)
            return False

        started = monotonic()
        deadline = started + self.timeout
        try:
            # Configure client
            keycloak_openid = KeycloakOpenID(server_url=self.server_url,
                                             client_id=self.client_id,
                                             realm_name=self.realm_name,
                                             client_secret_key=self.client_secret_key,
                                             timeout=self.timeout,
                                             max_retries=self.max_retries)

            def time_remaining() -> float:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"keycloak provider exchange exceeded {self.timeout} seconds")
                return remaining

            cache_key = self.server_url, self.realm_name, self.issuer
            issuer = discover_issuer(keycloak_openid, cache_key, started, time_remaining)

            # Give each synchronous HTTP call only the time left in this exchange.
            keycloak_openid.connection.timeout = time_remaining()
            token = keycloak_openid.token(code=auth_code,
                                          grant_type=self.grant_type,
                                          redirect_uri=self.redirect_uri,
                                          code_verifier=self.code_verifier)

            if self.claims_source == "id-token":
                raw_token = token.get("id_token")
                if not isinstance(raw_token, str) or raw_token.count(".") != 2:
                    raise ValueError("missing or invalid Keycloak ID token")
                keys = get_signing_keys(keycloak_openid, cache_key, started, time_remaining)
                user_info = self.verify_id_token(raw_token, issuer, keys)
            else:
                user_info = self.get_access_token_claims(keycloak_openid, token.get("access_token"), time_remaining)

            # A socket timeout does not guarantee a wall-clock limit.
            time_remaining()

            keycloak_username = user_info.get("preferred_username")
            if not isinstance(keycloak_username, str) or not keycloak_username:
                log.error("Error: keycloak authentication failed as preferred_username is missing or invalid")
                return False
            if self.match_username and keycloak_username != self.username:
                log.error("Error: keycloak authentication failed as username does not match")
                return False
            log("claim_field: %r", self.claim_field)
            log("auth_groups: %r", self.auth_groups)

            # if claim_field is defined, check that the auth_groups match the groups_claim condition
            if self.claim_field:
                if not self.auth_groups:
                    log.error("Error: keycloak authentication failed as auth_groups is invalid")
                    return False

                claim = user_info
                for field in self.claim_field.split("."):
                    claim = claim.get(field) if isinstance(claim, dict) else None
                if not isinstance(claim, list) or not all(isinstance(group, str) for group in claim):
                    log.error("Error: keycloak authentication failed as the groups claim is missing or invalid")
                    return False
                groups_claim = set(claim)
                log("groups_claim: %r", groups_claim)

                if self.auth_condition == "or":
                    if not self.auth_groups.intersection(groups_claim):
                        log.error("Error: keycloak authentication failed as groups claim is not satisfied")
                        return False
                elif self.auth_condition == "and":
                    if not self.auth_groups.issubset(groups_claim):
                        log.error("Error: keycloak authentication failed as groups claim is not satisfied")
                        return False
                else:
                    log.error("Error: keycloak authentication failed as auth_condition is invalid")
                    return False

            if self.username != keycloak_username:
                self.username = keycloak_username
                self.load_user_record()
            log("keycloak authentication succeeded")
            return True
        except KeycloakError as e:
            log.error("Error: keycloak authentication failed")
            log.error(" error code %s: %s", e.response_code, e.error_message)
            return False
        except (TimeoutError, ValueError, ImportError) as e:
            log.error("Error: keycloak authentication failed")
            log.error(" %s", single_line(str(e)))
            return False

    def get_access_token_claims(self, provider, access_token, time_remaining: Callable[[], float]) -> dict:
        if not isinstance(access_token, str) or not access_token:
            raise ValueError("missing Keycloak access token")
        if self.claims_source != "userinfo":
            provider.connection.timeout = time_remaining()
            token_info = provider.introspect(access_token)
            if not isinstance(token_info, dict) or token_info.get("active") is not True:
                raise ValueError("Keycloak token activity was not confirmed")
            if self.claims_source == "introspection":
                return token_info
        provider.connection.timeout = time_remaining()
        user_info = provider.userinfo(access_token)
        if not isinstance(user_info, dict):
            raise ValueError("invalid Keycloak UserInfo response")
        return user_info

    def verify_id_token(self, raw_token: str, issuer: str, keys) -> dict:
        from jwcrypto.common import JWException  # pylint: disable=import-outside-toplevel
        from jwcrypto.jwt import JWT  # pylint: disable=import-outside-toplevel
        check_claims = {"iss": issuer, "aud": self.client_id, "sub": None, "nonce": self.nonce}
        try:
            token = JWT(jwt=raw_token, algs=["RS256"], expected_type="JWS", check_claims=check_claims)
            token.validate(keys)
            claims = json.loads(token.claims)
        except (JWException, TypeError, ValueError) as e:
            raise ValueError("Keycloak ID token verification failed") from e

        # Accept only the audience configured for this client.
        if claims["aud"] not in (self.client_id, [self.client_id]) or claims.get("azp", self.client_id) != self.client_id:
            raise ValueError("invalid Keycloak ID token audience or authorized party")
        if not claims["sub"]:
            raise ValueError("missing Keycloak ID token subject")

        now = time()
        expiry, issued_at, not_before = claims.get("exp"), claims.get("iat"), claims.get("nbf", 0)
        if (any(type(value) not in (int, float) or not -inf < value < inf for value in (expiry, issued_at, not_before))
                or not issued_at <= now < expiry or not not_before <= now):
            raise ValueError("invalid Keycloak ID token timestamps")
        return claims


def main(args) -> int:  # pragma: no cover
    if len(args) != 2:
        print("invalid number of arguments")
        print("usage:")
        print(f"{args[0]} response_json")
        return 1
    response_json = args[1]

    a = Authenticator()
    a.get_challenge(("keycloak", ))

    if not a.check(response_json):
        print("failed")
        return -1
    print("success")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv))
