#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2024 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import base64
from io import BytesIO
import os
import time
import tempfile
import unittest
from unittest.mock import MagicMock, patch


def _make_handler(path="/", headers=None, web_root=None, script_paths=None,
                  password="", username=""):
    """Return an HTTPRequestHandler wired up with mocked I/O, bypassing __init__."""
    from xpra.net.http.handler import HTTPRequestHandler
    h = HTTPRequestHandler.__new__(HTTPRequestHandler)
    h.path = path
    h.headers = headers or {}
    h.web_root = web_root or "/usr/share/xpra/www"
    h.http_headers_dirs = []
    h.script_paths = script_paths or {}
    h.username = username
    h.password = password
    h.extra_headers = {}
    h.post_data = b""
    h.close_connection = False
    h.directory_listing = False
    h.request = MagicMock()
    h.connection = MagicMock()
    h.wfile = MagicMock()
    h.rfile = MagicMock()
    h.command = "GET"
    h.request_version = "HTTP/1.1"
    h._headers_buffer = []
    # mock BaseHTTPRequestHandler output methods to avoid socket I/O
    h.send_response = MagicMock()
    h.send_header = MagicMock()
    h.send_error = MagicMock()
    return h


def _make_digest_header(username="user", password="secret", path="/", method="GET",
                        realm=None, nonce=None, algorithm="SHA-256", qop="auth",
                        nc="00000001", cnonce="0123456789abcdef", response=None,
                        include_algorithm=True):
    from xpra.net.http import handler
    realm = realm or handler.AUTH_REALM
    nonce = nonce or handler.make_digest_nonce()
    if response is None:
        ha1 = handler.digest_hash(algorithm, f"{username}:{realm}:{password}")
        ha2 = handler.digest_hash(algorithm, f"{method}:{path}")
        response = handler.digest_hash(algorithm, f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")
    fields = [
        f'username="{username}"',
        f'realm="{realm}"',
        f'nonce="{nonce}"',
        f'uri="{path}"',
        f'response="{response}"',
        f'qop={qop}',
        f'nc={nc}',
        f'cnonce="{cnonce}"',
    ]
    if include_algorithm:
        fields.append(f"algorithm={algorithm}")
    return "Digest " + ", ".join(fields)


class TestRequestHost(unittest.TestCase):

    def test_request_dispatch(self):
        cases = (
            (b"GET /Status HTTP/1.1\r\nHost: DESKTOP.example:14500\r\n\r\n", 200),
            (b"GET /Status HTTP/1.1\r\nHost: other.example\r\n\r\n", 421),
            (b"HEAD /Status HTTP/1.1\r\nHost: other.example\r\n\r\n", 421),
            (b"POST /Status HTTP/1.1\r\nHost: other.example\r\nContent-Length: 4\r\n\r\ndata", 421),
            (b"GET /Status HTTP/1.1\r\n\r\n", 400),
            (b"GET /Status HTTP/1.1\r\nHost: desktop.example\r\nHost: desktop.example\r\n\r\n", 400),
            (b"GET /Status HTTP/1.1\r\nHost: desktop.example/dir\r\n\r\n", 400),
            (b"GET http://desktop.example/Status HTTP/1.1\r\nHost: other.example\r\n\r\n", 200),
            (b"GET http://other.example/Status HTTP/1.1\r\nHost: desktop.example\r\n\r\n", 421),
        )
        for request, status in cases:
            with self.subTest(request=request):
                script = MagicMock(return_value=(200, {}, b"ok"))
                handler = _make_handler(script_paths={"/Status": script})
                handler.http_hosts = frozenset({"desktop.example"})
                handler.rfile = BytesIO(request)
                handler.handle_one_request()
                if status == 200:
                    handler.send_response.assert_called_once_with(200)
                    script.assert_called_once_with("/Status", b"")
                    assert handler.headers["Host"].lower().startswith("desktop.example")
                else:
                    assert handler.send_error.call_args.args[0] == status
                    assert handler.close_connection
                    script.assert_not_called()
                    if request.startswith(b"POST"):
                        assert handler.rfile.read() == b"data"


class TestRequestLimits(unittest.TestCase):

    @staticmethod
    def make_socket(read):
        def recv_into(buf):
            data = read(len(buf))
            buf[:len(data)] = data
            return len(data)

        sock = MagicMock()
        sock.gettimeout.return_value = None
        sock.makefile.return_value = BytesIO()
        sock.recv_into.side_effect = recv_into
        return sock

    def test_post_body_uses_the_request_deadline(self):
        from xpra.net.http import handler

        headers = b"POST /Status HTTP/1.0\r\nHost: localhost\r\nContent-Length: 4\r\n\r\n"
        for completion_time in (4, 5):
            with self.subTest(completion_time=completion_time):
                # The headers and the first body byte arrive in separate reads.
                # Advance the clock after each successful read.
                now = 0
                chunks = iter(((headers, 2), (b"d", completion_time), (b"ata", completion_time)))

                def read(_size):
                    nonlocal now
                    data, now = next(chunks)
                    return data

                sock = self.make_socket(read)
                script = MagicMock(return_value=(200, {}, b"ok"))
                with patch.object(handler, "REQUEST_TIMEOUT", 5), patch.object(handler, "monotonic", lambda: now):
                    request = handler.HTTPRequestHandler(
                        sock, ("127.0.0.1", 0), http_headers_dirs=(), script_paths={"/Status": script},
                        password="", http_hosts=frozenset({"localhost"}),
                    )
                if completion_time < 5:
                    script.assert_called_once_with("/Status", b"data")
                    self.assertEqual(sock.recv_into.call_count, 3)
                    self.assertIsNone(sock.settimeout.call_args.args[0])
                else:
                    script.assert_not_called()
                    self.assertEqual(sock.recv_into.call_count, 2)
                    self.assertTrue(request.close_connection)
                    self.assertEqual(request.post_data, b"")
                    sock.sendall.assert_not_called()

    def test_websocket_upgrade_header_budget(self):
        from xpra.net.http import handler
        from xpra.net.websockets.handler import WebSocketRequestHandler

        request = (
            b"GET / HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
            b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            b"Sec-WebSocket-Protocol: binary\r\n\r\n"
        )
        for limit, status in ((len(request), b"101"), (len(request) - 1, b"431")):
            with self.subTest(limit=limit):
                sock = self.make_socket(BytesIO(request).read)
                upgraded = MagicMock()
                with patch.object(handler, "MAX_HEADER_SIZE", limit):
                    WebSocketRequestHandler(
                        sock, ("127.0.0.1", 0), upgraded, http_headers_dirs=(), origin="none",
                        password="", http_hosts=frozenset({"localhost"}),
                    )
                response = b"".join(call.args[0] for call in sock.sendall.call_args_list)
                self.assertEqual(response.split(b" ", 2)[1], status, response)
                if status == b"101":
                    upgraded.assert_called_once()
                else:
                    upgraded.assert_not_called()
                    sock.close.assert_called_once()


class TestLogError(unittest.TestCase):

    def test_404_logged_at_debug(self):
        h = _make_handler()
        # should not raise; we just verify the code path executes
        h.log_error("code %s message %s", 404, "not found")

    def test_timeout_logged_at_debug(self):
        h = _make_handler()
        h.log_error("%s", TimeoutError("read timeout"))

    def test_other_errors_logged_normally(self):
        h = _make_handler()
        h.log_error("server error %s %s", 500, "internal error")


class TestLogMessage(unittest.TestCase):

    def test_400_path_repr_ellipsized(self):
        h = _make_handler()
        # should not raise
        h.log_message('"%s" %s %s', "GET / HTTP/1.1", "400", "-")

    def test_other_message_unchanged(self):
        h = _make_handler()
        h.log_message('"%s" %s %s', "GET / HTTP/1.1", "200", "-")

    def test_request_controls_are_escaped(self):
        from xpra.net.http import handler

        h = _make_handler()
        with patch.object(handler, "log") as http_log:
            h.log_message('"%s" %s %s', "GET /\x1b[31m\r\n HTTP/1.1", "200", "-")
        fmt, message = http_log.call_args.args
        self.assertEqual(fmt, "%s")
        self.assertEqual(message, '"GET /\\x1b[31m\\x0d\\x0a HTTP/1.1" 200 -')

    def test_malformed_request_controls_are_escaped(self):
        from xpra.net.http import handler

        h = _make_handler()
        h.rfile = BytesIO(b"GET /\x1b[31m HTTP/1.1\r\n\r\n")  # missing Host header
        h.send_response = handler.HTTPRequestHandler.send_response.__get__(h)
        h.send_error = handler.HTTPRequestHandler.send_error.__get__(h)
        with patch.object(handler, "log") as http_log:
            h.handle_one_request()
        messages = [call.args[1] for call in http_log.call_args_list if call.args[0] == "%s"]
        self.assertTrue(any("\\x1b[31m" in message and "400" in message for message in messages), messages)
        self.assertFalse(any("\x1b" in message for message in messages), messages)


class TestBasicAuthenticationDefault(unittest.TestCase):

    @unittest.skipIf("XPRA_HTTP_AUTH_BASIC" in os.environ, "XPRA_HTTP_AUTH_BASIC is set")
    def test_basic_disabled_by_default(self):
        creds = base64.b64encode(b"user:secret").decode()
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": f"Basic {creds}"})
        h.do_AUTHHEAD = MagicMock()
        assert h.handle_authentication() is False
        h = _make_handler(password="secret")
        h.end_headers = MagicMock()
        h.do_AUTHHEAD()
        www_authenticate = [
            value for key, value in (call[0] for call in h.send_header.call_args_list)
            if key == "WWW-Authenticate"
        ]
        assert www_authenticate
        assert all(value.startswith("Digest ") for value in www_authenticate)


class TestHandleAuthentication(unittest.TestCase):

    def setUp(self):
        # most of these tests use basic authentication, which is disabled by default:
        from xpra.net.http import handler
        patcher = patch.object(handler, "AUTH_BASIC", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_password_returns_true(self):
        h = _make_handler(password="")
        assert h.handle_authentication() is True

    def test_missing_auth_header_returns_false(self):
        h = _make_handler(password="secret", headers={})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_non_basic_scheme_returns_false(self):
        h = _make_handler(password="secret", headers={"Authorization": "Bearer token"})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_valid_credentials_returns_true(self):
        creds = base64.b64encode(b"user:secret").decode()
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": f"Basic {creds}"})
        result = h.handle_authentication()
        assert result is True

    def test_basic_disabled_returns_false(self):
        from xpra.net.http import handler
        creds = base64.b64encode(b"user:secret").decode()
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": f"Basic {creds}"})
        h.do_AUTHHEAD = MagicMock()
        with patch.object(handler, "AUTH_BASIC", False):
            result = h.handle_authentication()
        assert result is False

    def test_wrong_password_returns_false(self):
        creds = base64.b64encode(b"user:wrong").decode()
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": f"Basic {creds}"})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_wrong_username_returns_false(self):
        creds = base64.b64encode(b"other:secret").decode()
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": f"Basic {creds}"})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_password_prefix_returns_false(self):
        creds = base64.b64encode(b"user:secre").decode()
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": f"Basic {creds}"})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_non_ascii_credentials(self):
        for sent, ok in (("pässwörd", True), ("passwörd", False), ("password", False)):
            creds = base64.b64encode(f"üser:{sent}".encode()).decode()
            h = _make_handler(password="pässwörd", username="üser",
                              headers={"Authorization": f"Basic {creds}"})
            h.do_AUTHHEAD = MagicMock()
            result = h.handle_authentication()
            assert result is ok, f"expected {ok} for {sent!r}"

    def test_no_username_check_any_user(self):
        creds = base64.b64encode(b"anyuser:secret").decode()
        h = _make_handler(password="secret", username="",
                          headers={"Authorization": f"Basic {creds}"})
        result = h.handle_authentication()
        assert result is True

    def test_invalid_base64_returns_false(self):
        h = _make_handler(password="secret",
                          headers={"Authorization": "Basic not-valid-base64!!!"})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_no_colon_in_credentials_returns_false(self):
        creds = base64.b64encode(b"nodivider").decode()
        h = _make_handler(password="secret",
                          headers={"Authorization": f"Basic {creds}"})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_valid_digest_sha256_credentials_returns_true(self):
        path = "/index.html?x=1"
        auth = _make_digest_header(path=path)
        h = _make_handler(path=path, password="secret", username="user",
                          headers={"Authorization": auth})
        result = h.handle_authentication()
        assert result is True

    def test_valid_digest_md5_credentials_returns_true(self):
        path = "/index.html"
        auth = _make_digest_header(path=path, algorithm="MD5")
        h = _make_handler(path=path, password="secret", username="user",
                          headers={"Authorization": auth})
        result = h.handle_authentication()
        assert result is True

    def test_valid_digest_default_md5_credentials_returns_true(self):
        path = "/index.html"
        auth = _make_digest_header(path=path, algorithm="MD5", include_algorithm=False)
        h = _make_handler(path=path, password="secret", username="user",
                          headers={"Authorization": auth})
        result = h.handle_authentication()
        assert result is True

    def test_digest_algorithm_not_offered_returns_false(self):
        from xpra.net.http import handler
        path = "/index.html"
        for auth in (
            _make_digest_header(path=path, algorithm="MD5"),
            _make_digest_header(path=path, algorithm="MD5", include_algorithm=False),
        ):
            h = _make_handler(path=path, password="secret", username="user",
                              headers={"Authorization": auth})
            h.do_AUTHHEAD = MagicMock()
            with patch.object(handler, "AUTH_DIGEST_ALGORITHMS", ("SHA-256", )):
                assert h.handle_authentication() is False

    def test_unknown_digest_algorithm_returns_false(self):
        auth = _make_digest_header(algorithm="MD5").replace("algorithm=MD5", "algorithm=SHA-512-256")
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": auth})
        h.do_AUTHHEAD = MagicMock()
        assert h.handle_authentication() is False

    def test_wrong_digest_password_returns_false(self):
        auth = _make_digest_header(password="wrong")
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": auth})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_digest_checks_both_credentials_before_rejecting(self):
        from xpra.net.http import handler
        now = handler.AUTH_DIGEST_NONCE_TTL * 1000 + 1
        for issued in (now, 1):
            for username, password in (("else", "secret"), ("user", "wrong")):
                with self.subTest(issued=issued, username=username):
                    nonce = handler.make_digest_nonce(issued)
                    auth = _make_digest_header(username=username, password=password, nonce=nonce)
                    h = _make_handler(password="secret", username="user", headers={"Authorization": auth})
                    with patch.object(handler, "nonce_time", return_value=now), \
                            patch.object(handler, "digest_hash", wraps=handler.digest_hash) as digest_hash:
                        assert h.verify_digest_authentication(auth) == (False, "invalid credentials", False)
                    assert digest_hash.call_count == 3

    def test_authentication_failures_return_a_generic_body(self):
        cases = (
            {},
            {"Authorization": "Digest username"},
            {"Authorization": "Basic invalid"},
            {"Authorization": _make_digest_header(password="wrong")},
        )
        for headers in cases:
            with self.subTest(headers=headers):
                h = _make_handler(password="secret", username="user", headers=headers)
                h.end_headers = MagicMock()
                assert h.handle_authentication() is False
                h.send_response.assert_called_once_with(401)
                h.wfile.write.assert_called_once_with(b"Authentication required\n")

    def test_wrong_digest_realm_returns_false(self):
        auth = _make_digest_header(realm="wrong")
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": auth})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_wrong_digest_nonce_returns_false(self):
        auth = _make_digest_header(nonce="unknown")
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": auth})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_non_ascii_digest_response_returns_false(self):
        # headers are decoded as latin1, and `compare_digest` rejects non-ascii strings:
        auth = _make_digest_header(response="\xe9" * 64)
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": auth})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_forged_digest_nonce_returns_false(self):
        from xpra.net.http import handler
        value = handler.make_digest_nonce().rsplit("-", 1)[0]
        for nonce in (value + "-" + "0" * 64, "0x" + handler.make_digest_nonce(), "\xe9-\xe9", "-", "x"):
            auth = _make_digest_header(nonce=nonce)
            h = _make_handler(password="secret", username="user",
                              headers={"Authorization": auth})
            h.do_AUTHHEAD = MagicMock()
            assert h.handle_authentication() is False
            h.do_AUTHHEAD.assert_called_once_with(stale=False)

    def test_wrong_digest_uri_returns_false(self):
        auth = _make_digest_header(path="/other")
        h = _make_handler(path="/", password="secret", username="user",
                          headers={"Authorization": auth})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_unsupported_digest_qop_returns_false(self):
        auth = _make_digest_header(qop="auth-int")
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": auth})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_malformed_digest_returns_false(self):
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": "Digest username"})
        h.do_AUTHHEAD = MagicMock()
        result = h.handle_authentication()
        assert result is False

    def test_expired_digest_nonce_returns_stale_challenge(self):
        from xpra.net.http import handler
        auth = _make_digest_header()
        h = _make_handler(password="secret", username="user",
                          headers={"Authorization": auth})
        h.do_AUTHHEAD = MagicMock()
        # validate as if the nonce had been issued longer ago than the TTL:
        epoch = handler.AUTH_DIGEST_NONCE_EPOCH - handler.AUTH_DIGEST_NONCE_TTL - 1
        with patch.object(handler, "AUTH_DIGEST_NONCE_EPOCH", epoch):
            result = h.handle_authentication()
        assert result is False
        h.do_AUTHHEAD.assert_called_once_with(stale=True)


def _digest_auth(nonce, nc="00000001", password="secret"):
    auth = _make_digest_header(nonce=nonce, nc=nc, password=password)
    h = _make_handler(password="secret", username="user", headers={"Authorization": auth})
    h.do_AUTHHEAD = MagicMock()
    return h.handle_authentication(), h


class TestDigestReplay(unittest.TestCase):

    def setUp(self):
        from xpra.net.http import handler
        self.patches = (
            patch.object(handler, "auth_digest_nonce_counts", {}),
            patch.object(handler, "auth_digest_nonce_floor", -1),
        )
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_replayed_header_returns_stale(self):
        from xpra.net.http import handler
        nonce = handler.make_digest_nonce()
        assert _digest_auth(nonce)[0] is True
        result, h = _digest_auth(nonce)
        assert result is False
        h.do_AUTHHEAD.assert_called_once_with(stale=True)

    def test_nonce_counts_out_of_order(self):
        from xpra.net.http import handler
        nonce = handler.make_digest_nonce()
        for nc in ("00000003", "00000001", "00000002"):
            assert _digest_auth(nonce, nc)[0] is True
        assert _digest_auth(nonce, "00000002")[0] is False
        assert _digest_auth(nonce, "00000004")[0] is True

    def test_nonce_count_outside_window(self):
        from xpra.net.http import handler
        nonce = handler.make_digest_nonce()
        assert _digest_auth(nonce, "%08x" % (handler.AUTH_DIGEST_NC_WINDOW + 1))[0] is True
        result, h = _digest_auth(nonce, "00000001")
        assert result is False
        h.do_AUTHHEAD.assert_called_once_with(stale=True)

    def test_nonce_count_format(self):
        from xpra.net.http import handler
        nonce = handler.make_digest_nonce()
        for nc in ("1", "000000001", "+0000001", "0x000001", " 0000001", "0000000g", "ffffffff" * 1000):
            result, h = _digest_auth(nonce, nc)
            assert result is False
            h.do_AUTHHEAD.assert_called_once_with(stale=False)
        assert not handler.auth_digest_nonce_counts

    def test_failed_authentication_records_nothing(self):
        from xpra.net.http import handler
        nonce = handler.make_digest_nonce()
        assert _digest_auth(nonce, password="wrong")[0] is False
        assert not handler.auth_digest_nonce_counts
        assert _digest_auth(nonce)[0] is True

    def test_full_cache_makes_older_nonces_stale(self):
        from xpra.net.http import handler
        with patch.object(handler, "AUTH_DIGEST_MAX_NONCES", 2):
            # read the clock only once, or we may end up with more than three nonces:
            now = handler.nonce_time()
            nonces = [handler.make_digest_nonce(issued) for issued in range(now - 2, now + 1)]
            for nonce in nonces:
                assert _digest_auth(nonce)[0] is True
            # the third nonce did not fit, so all three are now stale:
            assert len(handler.auth_digest_nonce_counts) == 0
            for nonce in nonces:
                result, h = _digest_auth(nonce, "00000002")
                assert result is False
                h.do_AUTHHEAD.assert_called_once_with(stale=True)
            time.sleep(0.01)
            assert _digest_auth(handler.make_digest_nonce())[0] is True

    def test_full_cache_drops_expired_nonces_first(self):
        from xpra.net.http import handler
        with patch.object(handler, "AUTH_DIGEST_MAX_NONCES", 2):
            old = handler.make_digest_nonce()
            assert _digest_auth(old)[0] is True
            epoch = handler.AUTH_DIGEST_NONCE_EPOCH - handler.AUTH_DIGEST_NONCE_TTL - 1
            with patch.object(handler, "AUTH_DIGEST_NONCE_EPOCH", epoch):
                for nonce in (handler.make_digest_nonce(), handler.make_digest_nonce(handler.nonce_time() - 1)):
                    assert _digest_auth(nonce)[0] is True
                assert old not in handler.auth_digest_nonce_counts
                assert handler.auth_digest_nonce_floor == -1


class TestDoAuthHead(unittest.TestCase):

    def test_sends_401(self):
        h = _make_handler(password="secret")
        # end_headers calls super().end_headers() which writes to wfile;
        # that's fine because wfile is a MagicMock
        h.end_headers = MagicMock()
        h.do_AUTHHEAD()
        h.send_response.assert_called_once_with(401)

    def test_sends_www_authenticate_when_password_set(self):
        h = _make_handler(password="mypwd")
        h.end_headers = MagicMock()
        h.do_AUTHHEAD()
        headers_sent = [call[0] for call in h.send_header.call_args_list]
        keys = [k for k, _ in headers_sent]
        assert "WWW-Authenticate" in keys

    def test_sends_digest_before_basic_when_password_set(self):
        from xpra.net.http import handler
        h = _make_handler(password="mypwd")
        h.end_headers = MagicMock()
        with patch.object(handler, "AUTH_BASIC", True):
            h.do_AUTHHEAD()
        www_authenticate = [
            value for key, value in (call[0] for call in h.send_header.call_args_list)
            if key == "WWW-Authenticate"
        ]
        assert len(www_authenticate) == 3
        for value, algorithm in zip(www_authenticate, ("SHA-256", "MD5")):
            assert value.startswith("Digest ")
            assert f"algorithm={algorithm}" in value
            assert 'qop="auth"' in value
        assert www_authenticate[2].startswith("Basic ")

    def test_digest_challenges_use_one_valid_nonce(self):
        from xpra.net.http import handler
        h = _make_handler(password="mypwd")
        h.end_headers = MagicMock()
        h.do_AUTHHEAD()
        nonces = set()
        for key, value in (call[0] for call in h.send_header.call_args_list):
            if key == "WWW-Authenticate" and value.startswith("Digest "):
                nonces.add(handler.parse_digest_authorization(value)["nonce"])
        assert len(nonces) == 1
        assert handler.validate_digest_nonce(nonces.pop()) == (True, False)

    def test_sends_configured_digest_algorithms(self):
        from xpra.net.http import handler
        for algorithms in ((), ("MD5", ), ("MD5", "SHA-256")):
            h = _make_handler(password="mypwd")
            h.end_headers = MagicMock()
            with patch.object(handler, "AUTH_BASIC", False):
                with patch.object(handler, "AUTH_DIGEST_ALGORITHMS", algorithms):
                    h.do_AUTHHEAD()
            www_authenticate = [
                value for key, value in (call[0] for call in h.send_header.call_args_list)
                if key == "WWW-Authenticate"
            ]
            assert len(www_authenticate) == len(algorithms)
            for value, algorithm in zip(www_authenticate, algorithms):
                assert f"algorithm={algorithm}" in value

    def test_sends_only_digest_when_basic_disabled(self):
        from xpra.net.http import handler
        h = _make_handler(password="mypwd")
        h.end_headers = MagicMock()
        with patch.object(handler, "AUTH_BASIC", False):
            h.do_AUTHHEAD()
        www_authenticate = [
            value for key, value in (call[0] for call in h.send_header.call_args_list)
            if key == "WWW-Authenticate"
        ]
        assert len(www_authenticate) == 2
        assert all(value.startswith("Digest ") for value in www_authenticate)

    def test_sends_stale_digest_challenge(self):
        h = _make_handler(password="mypwd")
        h.end_headers = MagicMock()
        h.do_AUTHHEAD(stale=True)
        www_authenticate = [
            value for key, value in (call[0] for call in h.send_header.call_args_list)
            if key == "WWW-Authenticate"
        ]
        assert "stale=true" in www_authenticate[0]

    def test_no_www_authenticate_without_password(self):
        h = _make_handler(password="")
        h.end_headers = MagicMock()
        h.do_AUTHHEAD()
        headers_sent = [call[0] for call in h.send_header.call_args_list]
        keys = [k for k, _ in headers_sent]
        assert "WWW-Authenticate" not in keys


class TestDigestAlgorithms(unittest.TestCase):

    def get_algorithms(self, value):
        from xpra.net.http import handler
        with patch.dict(os.environ, {"XPRA_HTTP_AUTH_DIGEST_ALGORITHMS": value}):
            return handler.get_digest_algorithms()

    def test_default(self):
        from xpra.net.http import handler
        with patch.dict(os.environ):
            os.environ.pop("XPRA_HTTP_AUTH_DIGEST_ALGORITHMS", None)
            assert handler.get_digest_algorithms() == ("SHA-256", "MD5")

    def test_order_and_case(self):
        assert self.get_algorithms("md5, sha-256") == ("MD5", "SHA-256")

    def test_unknown_and_duplicates_ignored(self):
        assert self.get_algorithms("SHA-512-256,MD5-sess,sha-256,SHA-256,,") == ("SHA-256", )

    def test_none_valid(self):
        assert self.get_algorithms("") == ()
        assert self.get_algorithms("SHA-1") == ()


class TestPost(unittest.TestCase):

    def test_oversized_content_length_integer(self):
        h = _make_handler(headers={"Content-Length": "9" * 5000})
        h.do_POST()
        h.send_error.assert_called_once_with(400, "Invalid Content-Length")


class TestSendHead(unittest.TestCase):

    def test_script_path_called(self):
        script = MagicMock(return_value=(200, {"X-Test": "yes"}, b"script body"))
        h = _make_handler(path="/info", script_paths={"/info": script})
        h.end_headers = MagicMock()
        body = h.send_head()
        assert script.called
        assert body == b"script body"
        h.send_response.assert_called_once_with(200)

    def test_script_exception_sends_500(self):
        script = MagicMock(side_effect=RuntimeError("boom"))
        h = _make_handler(path="/fail", script_paths={"/fail": script})
        h.end_headers = MagicMock()
        body = h.send_head()
        assert body == b""
        h.send_error.assert_called()
        code = h.send_error.call_args[0][0]
        assert code == 500

    def test_missing_path_sends_404(self):
        h = _make_handler(path="/no-such-file-xyz.html", web_root="/tmp")
        body = h.send_head()
        assert body == b""
        h.send_error.assert_called()
        code = h.send_error.call_args[0][0]
        assert code == 404

    def test_existing_file_returns_content(self):
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            f.write(b"page content")
            path = f.name
        try:
            web_root = os.path.dirname(path)
            fname = os.path.basename(path)
            h = _make_handler(path=f"/{fname}", web_root=web_root,
                              headers={"accept-encoding": ""})
            h.end_headers = MagicMock()
            body = h.send_head()
            assert body == b"page content"
        finally:
            os.unlink(path)

    def test_directory_redirect(self):
        with tempfile.TemporaryDirectory() as d:
            subdir = os.path.join(d, "mydir")
            os.makedirs(subdir)
            h = _make_handler(path="/mydir?x=1", web_root=d)
            h.end_headers = MagicMock()
            body = h.send_head()
            assert body == b""
            h.send_response.assert_called_with(301)
            # the URL path, not the filesystem path:
            h.send_header.assert_called_with("Location", "/mydir/?x=1")

    def test_directory_listing_forbidden(self):
        with tempfile.TemporaryDirectory() as d:
            subdir = os.path.join(d, "empty")
            os.makedirs(subdir)
            h = _make_handler(path="/empty/", web_root=d)
            h.directory_listing = False
            body = h.send_head()
            assert body == b""
            h.send_error.assert_called()
            assert h.send_error.call_args[0][0] == 403

    def test_directory_listing(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "listed"))
            h = _make_handler(path="/listed/?x=1", web_root=d)
            h.directory_listing = True
            h.end_headers = MagicMock()
            body = h.send_head()
            h.send_response.assert_called_with(200)
            assert b"<title>Directory listing for /listed/</title>" in body
            # the URL path, not the filesystem path:
            assert d.encode() not in body

    def test_directory_index_html_served(self):
        with tempfile.TemporaryDirectory() as d:
            subdir = os.path.join(d, "sub")
            os.makedirs(subdir)
            idx = os.path.join(subdir, "index.html")
            with open(idx, "wb") as f:
                f.write(b"<html>index</html>")
            h = _make_handler(path="/sub/", web_root=d,
                              headers={"accept-encoding": ""})
            h.end_headers = MagicMock()
            body = h.send_head()
            assert body == b"<html>index</html>"


class TestSendError(unittest.TestCase):

    def test_custom_error_page_served(self):
        with tempfile.TemporaryDirectory() as d:
            # write a custom 404.html
            custom = os.path.join(d, "404.html")
            with open(custom, "wb") as f:
                f.write(b"<h1>Custom 404</h1>")
            h = _make_handler(web_root=d)
            # restore real send_error
            from xpra.net.http.handler import HTTPRequestHandler
            h.send_error = HTTPRequestHandler.send_error.__get__(h)
            h.error_content_type = "text/html"
            h.end_headers = MagicMock()
            h.send_error(404, "Not Found")
            h.send_response.assert_called_with(404, "Not Found")
            written = h.wfile.write.call_args_list
            bodies = [call[0][0] for call in written]
            assert any(b"Custom 404" in b for b in bodies)

    def test_fallback_to_super_when_no_custom_page(self):
        h = _make_handler(web_root="/tmp")
        from xpra.net.http.handler import HTTPRequestHandler
        h.send_error = HTTPRequestHandler.send_error.__get__(h)
        h.error_content_type = "text/html"
        h.end_headers = MagicMock()
        # super().send_error may raise OSError since wfile is mocked;
        # the implementation catches it
        try:
            h.send_error(503, "Service Unavailable")
        except Exception:
            pass  # acceptable since wfile is mocked


class TestEndHeaders(unittest.TestCase):

    def test_echo_headers_injects_accept_language(self):
        h = _make_handler(path="/?echo-headers",
                          headers={"Accept-Language": "en-GB,en;q=0.8"})
        # call real end_headers; super().end_headers() writes \r\n to wfile
        from xpra.net.http.handler import HTTPRequestHandler
        # need _headers_buffer for BaseHTTPRequestHandler.end_headers
        h._headers_buffer = []
        HTTPRequestHandler.end_headers(h)
        assert "Echo-Accept-Language" in h.extra_headers

    def test_no_echo_without_query(self):
        h = _make_handler(path="/normal",
                          headers={"Accept-Language": "en-US"})
        h._headers_buffer = []
        from xpra.net.http.handler import HTTPRequestHandler
        HTTPRequestHandler.end_headers(h)
        assert "Echo-Accept-Language" not in h.extra_headers


class TestFindBackgroundPath(unittest.TestCase):

    def test_invalid_format_raises(self):
        from xpra.net.http.handler import find_background_path
        with self.assertRaises(ValueError):
            find_background_path("gif")

    def test_returns_string_for_png(self):
        from xpra.net.http.handler import find_background_path
        with patch("xpra.platform.paths.get_desktop_background_paths", return_value=[]):
            result = find_background_path("png")
        assert isinstance(result, str)

    def test_returns_string_for_jpg(self):
        from xpra.net.http.handler import find_background_path
        with patch("xpra.platform.paths.get_desktop_background_paths", return_value=[]):
            result = find_background_path("jpg")
        assert isinstance(result, str)

    def test_finds_matching_glob(self):
        from xpra.net.http.handler import find_background_path
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            bg_path = f.name
        try:
            with patch("xpra.platform.paths.get_desktop_background_paths", return_value=[bg_path]):
                result = find_background_path("png")
            assert result == bg_path
        finally:
            os.unlink(bg_path)

    def test_jxl_without_session_dir_returns_path(self):
        from xpra.net.http.handler import find_background_path
        from xpra.util.env import OSEnvContext
        with tempfile.NamedTemporaryFile(suffix=".jxl", delete=False) as f:
            jxl_path = f.name
        try:
            with OSEnvContext():
                os.environ.pop("XPRA_SESSION_DIR", None)
                with patch("xpra.platform.paths.get_desktop_background_paths", return_value=[jxl_path]):
                    result = find_background_path("png")
            # without a session dir we can't convert; result is the jxl path itself
            assert isinstance(result, str)
        finally:
            os.unlink(jxl_path)


class TestRequestFile(unittest.TestCase):

    @staticmethod
    def request_file(data: bytes, limit: int):
        import io
        from xpra.net.http.handler import RequestFile
        return RequestFile(io.BytesIO(data), limit)

    def test_within_limit(self):
        # the limit includes the empty line that ends the headers:
        f = self.request_file(b"GET / HTTP/1.1\r\nHost: a\r\n\r\nbody", 27)
        self.assertEqual(f.readline(65537), b"GET / HTTP/1.1\r\n")
        self.assertEqual(f.readline(65537), b"Host: a\r\n")
        self.assertEqual(f.readline(65537), b"\r\n")
        self.assertEqual(f.remaining, 0)
        # the body is not subject to the limit:
        self.assertEqual(f.read(4), b"body")

    def test_exceeds_limit(self):
        from xpra.net.http.handler import RequestTooLarge
        f = self.request_file(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n", 26)
        f.readline()
        f.readline()
        with self.assertRaises(RequestTooLarge):
            f.readline()

    def test_long_line(self):
        from xpra.net.http.handler import RequestTooLarge
        f = self.request_file(b"a" * 100 + b"\r\n", 10)
        with self.assertRaises(RequestTooLarge):
            f.readline(65537)
        # only one byte more than the limit was consumed:
        self.assertEqual(f.tell(), 11)

    def test_clear_limit(self):
        f = self.request_file(b"a" * 100 + b"\r\n", 10)
        f.clear_limit()
        self.assertEqual(len(f.readline()), 102)

    def test_eof(self):
        f = self.request_file(b"", 0)
        self.assertEqual(f.readline(), b"")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
