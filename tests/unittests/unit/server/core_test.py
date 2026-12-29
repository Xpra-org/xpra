#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
import signal
import sys
import tempfile
from base64 import b64encode
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from threading import Event, current_thread, main_thread
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from xpra.net import compression, packet_encoding
from xpra.net.common import Packet
from xpra.net.constants import ConnectionMessage
from xpra.net.protocol.socket_handler import SocketProtocol
from xpra.net.socket_util import SocketListener
from xpra.os_util import OSX, POSIX, get_hex_uuid
from xpra.server import ServerExitMode
from xpra.server.auth import CHALLENGE_TIMEOUT, AuthenticationManager, get_auth_modules
from xpra.server.base import ServerBase
from xpra.server.core import ServerCore, QUIT_DELAY
from xpra.server.network_util import init_connection_state
from xpra.server.subsystem.id import IDServer
from xpra.server.subsystem.network import NetworkServer
from xpra.util.objects import typedict


class TestServerCore(unittest.TestCase):

    def ssl_upgrade(self, certificate_data: bytes, secure_channel=None):
        with tempfile.NamedTemporaryFile() as certificate_file:
            certificate_file.write(certificate_data)
            certificate_file.flush()
            server = ServerCore.__new__(ServerCore)
            server._closing = False
            network = NetworkServer(server)
            network.ssl_upgrade = True
            network._ssl_attributes = {"cert": certificate_file.name}
            server.subsystems = {"network": network}
            server.compression_level = 0
            proto = Mock()
            proto._conn = SimpleNamespace(socktype="tcp", options={})
            proto.secure_channel = secure_channel
            proto.enable_encoder_from_caps.return_value = True
            proto.is_closed.return_value = False
            proto.send_now.return_value = True
            init_connection_state(proto)
            network._potential_protocols.append(proto)
            packet = Packet("hello", {"protocol-version": (7, 0), "ssl-upgrade": True})
            with patch("xpra.server.core.GLib.idle_add", side_effect=lambda callback: callback()), \
                    patch.object(NetworkServer, "disconnect_client") as disconnect_client:
                ServerCore._process_hello(server, proto, packet)
        return proto, disconnect_client

    def test_ssl_upgrade_sends_certificates_only(self):
        certificate = (
            b"-----BEGIN CERTIFICATE-----\n" + b64encode(b"certificate") + b"\n-----END CERTIFICATE-----\n"
        )
        private_key = b"-----BEGIN PRIVATE KEY-----\nprivate\n-----END PRIVATE KEY-----\n"
        proto, disconnect_client = self.ssl_upgrade(private_key + certificate + b"unrelated\n")
        proto.send_now.assert_called_once()
        self.assertTrue(proto.ssl_upgrade_pending)
        cert_data = proto.send_now.call_args.args[0].get_dict(1)["cert-data"]
        self.assertEqual(cert_data.count(b"-----BEGIN CERTIFICATE-----"), 1)
        self.assertNotIn(b"PRIVATE KEY", cert_data)
        self.assertNotIn(b"unrelated", cert_data)
        disconnect_client.assert_not_called()

    def test_ssl_upgrade_not_offered_with_encryption(self):
        # the new connection would not be using the encrypted channel
        with patch.object(ServerCore, "verify_auth"):
            proto, disconnect_client = self.ssl_upgrade(b"", secure_channel=Mock())
        proto.send_now.assert_not_called()
        self.assertFalse(proto.ssl_upgrade_pending)
        disconnect_client.assert_not_called()

    def test_ssl_upgrade_rejects_invalid_certificate_file(self):
        proto, disconnect_client = self.ssl_upgrade(b"-----BEGIN PRIVATE KEY-----\nprivate\n-----END PRIVATE KEY-----\n")
        proto.send_now.assert_not_called()
        self.assertFalse(proto.ssl_upgrade_pending)
        disconnect_client.assert_called_once_with(proto, ConnectionMessage.SERVER_ERROR, "invalid SSL certificate")

    def test_ssl_upgrade_obeys_server_and_listener_settings(self):
        for enabled, options in ((False, {}), (True, {"ssl-upgrade": "no"})):
            with self.subTest(enabled=enabled, options=options):
                server, network, proto = self.make_hello_server()
                network.ssl_upgrade = enabled
                network.get_ssl_socket_options = Mock()
                proto._conn.options = options
                packet = Packet("hello", {"protocol-version": (7, 0), "ssl-upgrade": True})
                with patch("xpra.server.core.GLib.idle_add"):
                    server._process_hello(proto, packet)
                self.assertTrue(proto.authentication_pending)
                self.assertFalse(proto.ssl_upgrade_pending)
                network.get_ssl_socket_options.assert_not_called()

    def test_queued_ssl_upgrade_skipped_for_closed_connection(self):
        for closed in (True, False):
            with self.subTest(closed=closed):
                server, network, proto = self.make_hello_server()
                network.ssl_upgrade = True
                network.get_ssl_socket_options = Mock(return_value={"cert": "server.pem"})
                proto.is_closed.return_value = False
                packet = Packet("hello", {"protocol-version": (7, 0), "ssl-upgrade": True})
                with patch("xpra.server.core.GLib.idle_add") as idle_add, \
                        patch("xpra.net.tls.file.load_certificates") as load_certificates:
                    ServerCore._process_hello(server, proto, packet)
                    idle_add.assert_called_once()
                    proto.is_closed.return_value = closed
                    proto.hello_request_served = not closed
                    send_ssl_upgrade, = idle_add.call_args.args
                    self.assertFalse(send_ssl_upgrade())
                load_certificates.assert_not_called()
                proto.send_now.assert_not_called()
                network.disconnect_client.assert_not_called()

    def test_ssl_upgrade_hello_flood_queues_one_offer(self):
        server, network, proto = self.make_hello_server()
        network.ssl_upgrade = True
        network.get_ssl_socket_options = Mock(return_value={"cert": "server.pem"})
        network.send_ssl_upgrade_offer = Mock()
        proto.is_closed.return_value = False
        packet = Packet("hello", {"protocol-version": (7, 0), "ssl-upgrade": True})
        with patch("xpra.server.core.GLib.idle_add") as idle_add, \
                patch("xpra.net.tls.file.load_certificates", return_value=b"certificate") as load_certificates:
            for _ in range(10):
                ServerCore._process_hello(server, proto, packet)
            idle_add.assert_called_once()
            network.get_ssl_socket_options.assert_called_once()
            self.assertTrue(proto.ssl_upgrade_scheduled)
            self.assertFalse(proto.ssl_upgrade_pending)
            send_ssl_upgrade, = idle_add.call_args.args
            self.assertFalse(send_ssl_upgrade())
            load_certificates.assert_called_once_with("server.pem")
            network.send_ssl_upgrade_offer.assert_called_once_with(proto, b"certificate")
            for _ in range(10):
                ServerCore._process_hello(server, proto, packet)
            idle_add.assert_called_once()
            load_certificates.assert_called_once()

    def make_hello_server(self):
        # a minimal ServerCore set up to reach the authentication / request
        # branches of `_process_hello` with a mock protocol:
        network = SimpleNamespace(ssl_upgrade=False, disconnect_client=Mock(), send_disconnect=Mock(), finish_hello_probe=Mock())
        server = ServerCore.__new__(ServerCore)
        server.subsystems = {"network": network}
        server.compression_level = 0
        proto = Mock(socket_type="tcp")
        proto._conn = SimpleNamespace(socktype="tcp", socktype_wrapped="tcp", options={})
        proto.secure_channel = None
        proto.enable_encoder_from_caps.return_value = True
        init_connection_state(proto)
        return server, network, proto

    def test_hello_flood_spawns_one_authentication_at_a_time(self):
        # a flood of `hello` packets must not spawn an unbounded number of
        # `verify_auth` threads: once one authentication is pending, further
        # hellos are dropped until it completes (see hello-flood-DoS-client.py):
        server, _network, proto = self.make_hello_server()
        packet = Packet("hello", {"protocol-version": (7, 0)})
        with patch("xpra.server.core.GLib.idle_add") as idle_add:
            ServerCore._process_hello(server, proto, packet)
            self.assertTrue(proto.authentication_pending)
            idle_add.assert_called_once()
            # the flood (authentication still pending) must be ignored:
            ServerCore._process_hello(server, proto, packet)
            ServerCore._process_hello(server, proto, packet)
            idle_add.assert_called_once()
        # once authentication finishes, the flag is cleared so the next
        # (legitimate) challenge-response hello is processed again:
        proto.authentication_pending = False
        with patch("xpra.server.core.GLib.idle_add") as idle_add:
            ServerCore._process_hello(server, proto, packet)
            idle_add.assert_called_once()

    def test_queued_authentication_skipped_for_closed_connection(self):
        server, _network, proto = self.make_hello_server()
        proto.is_closed.return_value = False
        packet = Packet("hello", {"protocol-version": (7, 0)})
        with patch("xpra.server.core.GLib.idle_add") as idle_add, patch("xpra.server.core.start_thread") as start_thread:
            ServerCore._process_hello(server, proto, packet)
            idle_add.assert_called_once()
            self.assertTrue(proto.authentication_pending)
            proto.is_closed.return_value = True
            authenticate, = idle_add.call_args.args
            self.assertFalse(authenticate())
            start_thread.assert_not_called()
            self.assertFalse(proto.authentication_pending)

    def test_authentication_completion_arms_timer_only_for_live_connection(self):
        challenge = Packet("challenge", b"salt", {}, "hmac", "hmac", "password")
        for closed in (False, True):
            with self.subTest(closed=closed):
                server, _network, proto = self.make_hello_server()
                network = NetworkServer(server)
                network._potential_protocols.append(proto)
                server.subsystems.update(network=network, auth=AuthenticationManager(server))
                proto.authentication_pending = True
                proto.is_closed.return_value = False

                def send(packet):
                    self.assertIs(packet, challenge)
                    self.assertFalse(proto.authentication_pending)
                    self.assertEqual(network.socket_verify_timer[proto], 42)

                proto.send_now.side_effect = send
                with patch.object(AuthenticationManager, "verify_auth", return_value=challenge), \
                        patch("xpra.server.core.GLib.idle_add") as idle_add, \
                        patch("xpra.server.subsystem.network.GLib.timeout_add", return_value=42) as timeout_add:
                    server.verify_auth(proto, Packet("hello", {}), typedict())
                    self.assertTrue(proto.authentication_pending)
                    proto.send_now.assert_not_called()
                    timeout_add.assert_not_called()
                    if closed:
                        proto.is_closed.return_value = True
                        network._process_connection_lost(proto, Packet("connection-lost"))
                    finish, *args = idle_add.call_args.args
                    finish(*args)
                self.assertFalse(proto.authentication_pending)
                if closed:
                    proto.send_now.assert_not_called()
                    timeout_add.assert_not_called()
                    self.assertNotIn(proto, network.socket_verify_timer)
                else:
                    proto.send_now.assert_called_once_with(challenge)
                    timeout_add.assert_called_once_with(CHALLENGE_TIMEOUT * 1000, network.verify_connection_accepted, proto)

    def test_authentication_failures_use_the_same_delayed_disconnect(self):
        for failure in ("username", "constructor", "challenge", "next challenge", "rejection"):
            with self.subTest(failure=failure):
                server, _, proto = self.make_hello_server()
                manager = AuthenticationManager(server)
                network = NetworkServer(server)
                network._potential_protocols.append(proto)
                network.socket_verify_timer[proto] = 42
                server.subsystems.update(network=network, auth=manager)
                proto.authentication_pending = True
                proto.is_closed.return_value = False
                caps = typedict({"username": "guest", "protocol-version": (7, 0)})
                packet = Packet("hello", caps)

                error = RuntimeError("internal authentication detail")
                authenticator = Mock(passed=False, challenge_sent=failure in ("next challenge", "rejection"))
                authenticator.requires_challenge.return_value = True
                authenticator.get_challenge.side_effect = error
                authenticator.get_next_challenge.side_effect = error
                authenticator.authenticate.return_value = failure != "rejection"
                constructor = Mock(return_value=authenticator)
                if failure == "constructor":
                    constructor.side_effect = error
                if failure == "username":
                    manager.auth_classes["tcp"] = get_auth_modules("tcp", ["none(username=expected,verify-username=yes)"])
                else:
                    manager.auth_classes["tcp"] = (("test", None, constructor, {}),)

                with patch("xpra.server.core.GLib.idle_add") as idle_add, \
                        patch("xpra.server.auth.GLib.timeout_add") as timeout_add, \
                        patch("xpra.server.subsystem.network.GLib.source_remove") as source_remove:
                    server.verify_auth(proto, packet, caps)
                    idle_add.assert_called_once_with(server.authentication_done, proto, None)
                    server.authentication_done(proto, None)
                    server._process_hello(proto, packet)
                    network._process_ssl_upgrade(proto, Packet("ssl-upgrade", {}))
                    network.verify_connection_accepted(proto)
                    idle_add.assert_called_once()
                    proto.steal_connection.assert_not_called()
                    proto.send_disconnect.assert_not_called()
                    source_remove.assert_called_once_with(42)
                    timeout_add.assert_called_once_with(1000, network.disconnect_client, proto, ConnectionMessage.AUTHENTICATION_FAILED)
                    _, disconnect, *args = timeout_add.call_args.args
                    disconnect(*args)
                    proto.send_disconnect.assert_called_once_with((ConnectionMessage.AUTHENTICATION_FAILED,))

    def test_disconnect_defers_cleanup_until_authentication_returns(self):
        packet_encoding.init_encoders("none")
        compression.init_compressors("none")
        for phase in ("constructor", "challenge"):
            with self.subTest(phase=phase):
                server = ServerCore.__new__(ServerCore)
                manager = AuthenticationManager(server)
                server.subsystems = {"auth": manager, "network": NetworkServer(server)}
                callbacks = deque()

                def idle_add(callback, *args):
                    callbacks.append((callback, args))

                def drain_callbacks():
                    while callbacks:
                        callback, args = callbacks.popleft()
                        callback(*args)

                conn = Mock(socktype="tcp", socktype_wrapped="tcp", options={})
                proto = SocketProtocol(conn, Mock(), scheduler=SimpleNamespace(idle_add=idle_add, timeout_add=Mock()))
                init_connection_state(proto)
                proto.authentication_pending = True
                authenticator = Mock(passed=False, challenge_sent=False)
                authenticator.requires_challenge.return_value = True
                started, proceed = Event(), Event()
                cleanup_threads = []
                authenticator.cleanup.side_effect = lambda: cleanup_threads.append(current_thread())

                def wait_for_close():
                    started.set()
                    if not proceed.wait(5):
                        raise TimeoutError("test did not close the connection")

                def make_authenticator(**_options):
                    if phase == "constructor":
                        wait_for_close()
                    return authenticator

                def get_challenge(_digests):
                    wait_for_close()
                    return b"salt", "hmac"

                authenticator.get_challenge.side_effect = get_challenge
                manager.auth_classes["tcp"] = (("test", None, make_authenticator, {}),)
                with patch("xpra.server.core.GLib.idle_add", side_effect=idle_add), ThreadPoolExecutor() as executor:
                    work = executor.submit(server.verify_auth, proto, Packet("hello", {}), typedict())
                    try:
                        self.assertTrue(started.wait(5))
                        proto.close()
                        drain_callbacks()
                        conn.close.assert_called_once_with()
                        authenticator.cleanup.assert_not_called()
                    finally:
                        proceed.set()
                    work.result(timeout=5)
                    drain_callbacks()
                authenticator.cleanup.assert_called_once_with()
                self.assertEqual(cleanup_threads, [main_thread()])
                self.assertEqual(proto.authenticators, ())

    def test_hello_probe_is_terminal(self):
        server, _, proto = self.make_hello_server()
        network = NetworkServer(server)
        server.subsystems["network"] = network
        server.hello_request_handlers = {"connect_test": server._handle_hello_request_connect_test}
        token = get_hex_uuid()
        packet = Packet("hello", {"request": "connect_test", "connect_test_request": token})
        with patch("xpra.server.core.GLib.idle_add") as idle_add, patch("xpra.server.core.GLib.timeout_add") as timeout_add:
            ServerCore._process_hello(server, proto, packet)
            self.assertTrue(proto.hello_request_served)
            ServerCore._process_hello(server, proto, packet)
            ServerCore._process_hello(server, proto, Packet("hello", {"protocol-version": (7, 0)}))
            ServerCore._process_hello(server, proto, Packet("hello", {"protocol-version": (7, 0), "ssl-upgrade": True}))
            network._process_ssl_upgrade(proto, Packet("ssl-upgrade", {}))
            idle_add.assert_called_once()
            callback, protocol, reply = idle_add.call_args.args
            self.assertEqual(callback, network.finish_hello_probe)
            self.assertIs(protocol, proto)
            self.assertEqual(reply.get_dict(1), {"connect_test_response": token})
            timeout_add.assert_not_called()
        self.assertFalse(proto.authentication_pending)
        proto.enable_encoder_from_caps.assert_called_once()
        proto.steal_connection.assert_not_called()

    def test_probe_eligible_when_authentication_is_between_rounds(self):
        server, _network, proto = self.make_hello_server()
        server.do_handle_hello_request = Mock(return_value=True)
        packet = Packet("hello", {"request": "version"})
        proto.authentication_pending = True
        ServerCore._process_hello(server, proto, packet)
        server.do_handle_hello_request.assert_not_called()
        self.assertFalse(proto.hello_request_served)

        proto.authentication_pending = False
        proto.authenticators = (Mock(challenge_sent=True),)
        ServerCore._process_hello(server, proto, packet)
        server.do_handle_hello_request.assert_called_once()
        self.assertTrue(proto.hello_request_served)

    def test_unauthenticated_request_obeys_socket_options(self):
        for request in ("connect_test", "id"):
            with self.subTest(request=request):
                server, network, proto = self.make_hello_server()
                proto._conn.options[request] = "no"
                server.do_handle_hello_request = Mock(return_value=True)
                packet = Packet("hello", {"protocol-version": (7, 0), "request": request})
                with patch("xpra.server.core.GLib.timeout_add") as timeout_add:
                    ServerCore._process_hello(server, proto, packet)
                server.do_handle_hello_request.assert_not_called()
                proto.send_now.assert_not_called()
                network.send_disconnect.assert_called_once_with(
                    proto, ConnectionMessage.PERMISSION_ERROR, f"{request!r} requests are not enabled for this connection",
                )
                timeout_add.assert_not_called()

    def test_id_request_only_exposes_pid_on_local_connections(self):
        packet = Packet("hello", {"request": "id"})
        socktypes = ("socket", "named-pipe", "tcp", "ssl", "ws", "wss", "ssh", "vsock", "quic")
        for socktype, display in product(socktypes, ("", ":42")):
            with self.subTest(socktype=socktype, display=display), patch.dict("os.environ", {"DISPLAY": display}):
                server, _network, proto = self.make_hello_server()
                server.hello_request_handlers = {}
                server.session_type = "seamless"
                server.session_name = "test-session"
                id_subsystem = IDServer(server)
                id_subsystem.uuid = "test-uuid"
                proto._conn.socktype = socktype
                with patch("xpra.server.core.GLib.idle_add") as idle_add, \
                        patch("xpra.server.subsystem.id.get_machine_id", return_value="derived-machine-id"), \
                        patch("xpra.server.subsystem.id.os.getpid", return_value=1234):
                    ServerCore._process_hello(server, proto, packet)
                idle_add.assert_called_once()
                info = idle_add.call_args.args[2].get_dict(1)
                self.assertEqual(info["uuid"], "test-uuid")
                self.assertEqual(info["session-name"], "test-session")
                self.assertEqual(info["machine-id"], "derived-machine-id")
                fields = {"session-type", "session-name", "uuid", "platform", "machine-id", "version"}
                if display:
                    fields.add("display")
                    self.assertEqual(info["display"], display)
                if socktype in ("socket", "named-pipe"):
                    fields.add("pid")
                    self.assertEqual(info["pid"], 1234)
                self.assertEqual(set(info), fields)

    def test_connect_test_only_echoes_hex_tokens(self):
        server = ServerCore.__new__(ServerCore)
        proto = Mock()
        proto.hello_request_served = False
        token = get_hex_uuid()
        self.assertTrue(server._handle_hello_request_connect_test(proto, typedict({"connect_test_request": token})))
        proto.send_now.assert_called_once()
        self.assertEqual(proto.send_now.call_args.args[0].get_dict(1), {"connect_test_response": token})

        proto.reset_mock()
        for value in (None, token[:-1], token + "\n", "A" + token[1:], token.encode("ascii"), int("1" * 32)):
            with self.subTest(value=value):
                caps = typedict({"connect_test_request": value})
                self.assertFalse(server._handle_hello_request_connect_test(proto, caps))
                proto.send_now.assert_not_called()

    def test_unauthenticated_request_override_warns_when_defined(self):
        from xpra.server import core
        with patch("xpra.server.core.log") as log:
            core.warn_unauthenticated_hello_requests()
            log.warn.assert_not_called()
        with patch("xpra.server.core.UNAUTHENTICATED_HELLO_REQUESTS", ("version", "info")), \
                patch("xpra.server.core.log") as log:
            core.warn_unauthenticated_hello_requests()
            log.warn.assert_called()
            self.assertIn("XPRA_UNAUTHENTICATED_HELLO_REQUESTS", log.warn.call_args_list[0].args[0])

    def test_unauthenticated_request_override_warns_when_used(self):
        for request, warned in {"info": True, "connect_test": False}.items():
            server, _network, proto = self.make_hello_server()
            server.do_handle_hello_request = Mock(return_value=True)
            packet = Packet("hello", {"protocol-version": (7, 0), "request": request})
            with patch("xpra.server.core.UNAUTHENTICATED_HELLO_REQUESTS", ("connect_test", "info")), \
                    patch("xpra.server.core.GLib.timeout_add"), \
                    patch("xpra.server.core.log") as log:
                ServerCore._process_hello(server, proto, packet)
                # the request is still served, the warning does not change that:
                server.do_handle_hello_request.assert_called_once()
                self.assertEqual(log.warn.called, warned, request)

    def test_hello_oked_lifts_the_initial_restrictions(self):
        server = ServerCore.__new__(ServerCore)
        server.hello_oked = Mock()
        proto = SimpleNamespace(lift_initial_limits=Mock(), is_closed=lambda: False, disconnecting=False)
        ServerCore.call_hello_oked(server, proto, {})
        server.hello_oked.assert_called_once_with(proto, {})
        proto.lift_initial_limits.assert_called_once_with()

    def test_hello_oked_skipped_for_closed_connection(self):
        # `call_hello_oked` is scheduled with `idle_add` by the authentication thread,
        # the client may have disconnected in the meantime: the connection has been cleaned up already,
        # so it must not be accepted (the client source would never be removed):
        server = ServerCore.__new__(ServerCore)
        server.hello_oked = Mock()
        proto = SimpleNamespace(lift_initial_limits=Mock(), is_closed=lambda: True)
        ServerCore.call_hello_oked(server, proto, {})
        server.hello_oked.assert_not_called()
        proto.lift_initial_limits.assert_not_called()

    @unittest.skipUnless(POSIX and not OSX, "X11 server classes require a POSIX X11 build")
    def test_display_mode_hello(self):
        from xpra.server.shadow.shadow_server_base import ShadowServerBase
        from xpra.x11.desktop.desktop_server import XpraDesktopServer
        from xpra.x11.desktop.monitor_server import XpraMonitorServer
        from xpra.x11.server.seamless import SeamlessServer

        cases = (
            (ShadowServerBase, "shadow", ("shadow",)),
            (XpraDesktopServer, "desktop", ("desktop",)),
            (XpraMonitorServer, "monitor", ("desktop", "monitor")),
            (SeamlessServer, "seamless", ()),
        )
        with self.subTest(server="WaylandSeamlessServer"):
            try:
                from xpra.wayland.server.seamless import WaylandSeamlessServer
            except ImportError as e:
                self.skipTest(f"Wayland server is not available: {e}")
            cases += ((WaylandSeamlessServer, "seamless", ()),)
        for cls, mode, legacy_flags in cases:
            for wants in ((), ("features",)):
                with self.subTest(server=cls.__name__, wants=wants):
                    server = cls.__new__(cls)
                    server.subsystems = {}
                    server.start_time = 0
                    server.session_type = f"descriptive {mode} server type"
                    server.session_name = ""
                    if cls is XpraMonitorServer:
                        server.get_monitor_config = Mock(return_value={})
                    caps = server.make_hello(SimpleNamespace(wants=wants))
                    self.assertEqual(caps["mode"], mode)
                    self.assertEqual(caps["server.mode"], server.session_type)
                    if wants:
                        for flag in legacy_flags:
                            self.assertTrue(caps[flag])

    def test_ui_info_filtering_and_merge(self):
        proto = object()
        kwargs = {"subsystems": ("first", "second"), "client_uuids": ("one",)}
        for cls in (ServerCore, ServerBase):
            with self.subTest(server=cls.__name__):
                server = cls.__new__(cls)
                first = Mock(return_value={"display": {"size": (640, 480)}})
                second = Mock(return_value={"display": {"dpi": 96}})
                excluded = Mock()
                server.subsystems = {
                    "first": SimpleNamespace(get_ui_info=first),
                    "second": SimpleNamespace(get_ui_info=second),
                    "excluded": SimpleNamespace(get_ui_info=excluded),
                }
                with patch.dict("os.environ", {"XPRA_DICTMERGE_WARNINGS": "0"}):
                    info = server.get_ui_info(proto, **kwargs)
                self.assertEqual(info, {"display": {"size": (640, 480), "dpi": 96}})
                first.assert_called_once_with(proto, **kwargs)
                second.assert_called_once_with(proto, **kwargs)
                excluded.assert_not_called()

    def test_ui_info_failures_do_not_stop_collection(self):
        proto = object()
        for cls in (ServerCore, ServerBase):
            with self.subTest(server=cls.__name__):
                server = cls.__new__(cls)
                following = Mock(return_value={"dpi": 96})
                server.subsystems = {
                    "first": SimpleNamespace(get_ui_info=Mock(return_value={"size": (640, 480)})),
                    "conflict": SimpleNamespace(get_ui_info=Mock(return_value={"size": (800, 600)})),
                    "broken": SimpleNamespace(get_ui_info=Mock(side_effect=ValueError("failed"))),
                    "missing": SimpleNamespace(),
                    "non-callable": SimpleNamespace(get_ui_info=1),
                    "following": SimpleNamespace(get_ui_info=following),
                }
                with patch("xpra.server.core.log") as log:
                    info = server.get_ui_info(proto)
                self.assertEqual(info, {"size": (640, 480), "dpi": 96})
                following.assert_called_once_with(proto)
                self.assertEqual(log.warn.call_count, 2)

    def test_base_lifecycle_events_and_cleanup_order(self):
        server = ServerBase.__new__(ServerBase)
        calls = Mock()
        network = Mock(spec=("cleanup", "late_cleanup", "cancel_touch_timer", "cleanup_all_protocols", "cleanup_sockets"))
        calls.attach_mock(network, "network")
        server.subsystems = {"network": network}
        server.emit = calls.emit
        server.server_event = calls.server_event
        server.server_is_ready()
        with patch("xpra.server.core.stop_asyncio_loop") as stop_asyncio_loop, \
             patch("xpra.util.child_reaper.reaper_cleanup") as reaper_cleanup:
            server.cleanup()
            server.late_cleanup(stop=False)
        self.assertEqual(calls.mock_calls, [
            call.emit("running"), call.server_event("ready"), call.server_event("exit"), call.network.cleanup(),
            call.network.cancel_touch_timer(), call.network.cleanup_all_protocols(),
            call.network.cleanup_sockets(), call.network.late_cleanup(False), call.network.cleanup_all_protocols(force=True),
        ])
        self.assertEqual(network._potential_protocols, [])
        stop_asyncio_loop.assert_called_once_with()
        reaper_cleanup.assert_called_once_with()

    def test_cleanup_waits_for_disconnect_packets(self):
        for server_class in (ServerCore, ServerBase):
            with self.subTest(server_class=server_class.__name__):
                server = server_class.__new__(server_class)
                calls = Mock()
                network = Mock(spec=("cleanup", "cancel_touch_timer", "cleanup_all_protocols", "cleanup_sockets"))
                calls.attach_mock(network, "network")
                server.subsystems = {"network": network}
                server.server_event = Mock()
                # the write threads run while the main thread sleeps:
                with patch("xpra.server.core.sleep", calls.sleep), patch("xpra.server.core.stop_asyncio_loop"):
                    server.cleanup()
                self.assertEqual(calls.mock_calls[-3:], [
                    call.network.cleanup_all_protocols(), call.sleep(0.1), call.network.cleanup_sockets(),
                ])

    def test_client_lifecycle_hooks_without_subsystems(self):
        server = ServerCore.__new__(ServerCore)
        server.subsystems = {}
        source = object()
        self.assertEqual(server.parse_hello(source, {}), "")
        self.assertIsNone(server.add_new_client(source, {}))
        self.assertIsNone(server.send_initial_data(source))

    def test_handle_invalid_packet_from_detached_protocol(self):
        server = SimpleNamespace(
            _closing=False,
            network=SimpleNamespace(_potential_protocols=[]),
            get_server_source=Mock(return_value=None),
        )
        proto = Mock()
        proto.is_closed.return_value = False
        packet = Packet("logging-event")

        with patch("xpra.server.core.netlog") as netlog:
            ServerCore.handle_invalid_packet(server, proto, packet)

        netlog.assert_called_once_with(
            "packet from detached protocol %s: %s", proto, packet,
        )
        netlog.error.assert_not_called()
        proto.close.assert_not_called()

    def test_signal_quit_does_not_log(self):
        # logging from the signal handler fails if the signal has interrupted a log write, and aborts the handler:
        server = ServerCore.__new__(ServerCore)
        server._closing = False
        server._exit_mode = ServerExitMode.UNSET
        server.session_type = "test"
        server.install_signal_handlers = Mock()
        with patch("xpra.server.core.GLib.idle_add") as idle_add, patch("xpra.server.core.log") as log:
            server.signal_quit(signal.SIGTERM)
        self.assertEqual(log.mock_calls, [])
        # anything else would run before the server has finished quitting:
        idle_add.assert_called_once_with(server.clean_quit)
        with patch("xpra.server.glib_server.GLibServer.run", return_value=0):
            self.assertEqual(server.run(), 128 + signal.SIGTERM)

    def test_clean_quit_lets_the_main_loop_run(self):
        # the protocols need the main loop to queue their disconnect packets:
        server = ServerCore.__new__(ServerCore)
        server._closing = False
        server._exit_mode = ServerExitMode.UNSET
        server.session_type = "test"
        server.cleanup = Mock()
        server.quit_worker = Mock()
        with patch("xpra.server.core.GLib.timeout_add") as timeout_add:
            server.clean_quit(ServerExitMode.EXIT)
            timeout_add.assert_called_with(QUIT_DELAY, server.quit_worker)
            timeout_add.reset_mock()
            # ie: the last child exits while we wait
            server.clean_quit()
            timeout_add.assert_not_called()
        server.cleanup.assert_called_once_with()
        server.quit_worker.assert_not_called()
        self.assertEqual(server._exit_mode, ServerExitMode.EXIT)

    def test_init_starts_background_worker_first(self):
        server = ServerCore.__new__(ServerCore)
        with patch("xpra.server.core.get_worker") as get_worker:
            # Missing options stop init immediately after the worker is started.
            with self.assertRaises(AttributeError):
                server.init(SimpleNamespace())
        get_worker.assert_called_once_with()

    def test_handle_ssh_connection_uses_display_name_api(self):
        display = SimpleNamespace(get_display_name=lambda: ":42")
        network = NetworkServer(SimpleNamespace(subsystems={"display": display}))
        conn = SimpleNamespace(socktype_wrapped="tcp")
        ssh_conn = SimpleNamespace(socktype="ssh", socktype_wrapped="ssh")
        with patch("xpra.server.ssh.make_ssh_server_connection", return_value=ssh_conn) as make_ssh:
            result = network.handle_ssh_connection(conn, {})

        assert result is ssh_conn
        assert ssh_conn.socktype == "ssh"
        assert ssh_conn.socktype_wrapped == "tcp"
        make_ssh.assert_called_once()
        assert make_ssh.call_args.kwargs["display_name"] == ":42"
        auth = AuthenticationManager()
        proto = Mock(_conn=ssh_conn, authenticators=())
        proto.is_closed.return_value = False
        with patch.object(AuthenticationManager, "make_authenticators", return_value=()) as make_authenticators:
            self.assertTrue(auth.init_authenticators(proto, typedict()))
        make_authenticators.assert_called_once_with("tcp", {}, ssh_conn)

    def test_start_listen_sockets_shows_vsock_endpoint(self):
        mdns = SimpleNamespace(extra_info={})
        network = NetworkServer(SimpleNamespace(subsystems={"mdns": mdns}))
        network.sockets = [
            SocketListener("vsock", object(), (0xffffffff, 10000), {}, lambda: None, lambda: None),
        ]
        vsock_mod = SimpleNamespace(
            CID_ANY=0xffffffff,
            CID_TYPES={0xffffffff: "ANY"},
            get_local_cid=lambda: 7,
        )

        with patch.dict(sys.modules, {"xpra.net.vsock.vsock": vsock_mod}):
            with patch("xpra.server.subsystem.network.GLib.idle_add") as idle_add:
                log = SimpleNamespace(info=Mock())
                with patch("xpra.server.subsystem.network.log", log):
                    network.start_listen_sockets()

        idle_add.assert_called_once_with(network.add_listen_socket, network.sockets[0])
        log.info.assert_any_call("listening on %s at %s:%s%s", "vsock", 7, 10000, "")
        log.info.assert_any_call("  %s://%s:%s", "vsock", 7, 10000)
        self.assertEqual(mdns.extra_info["vsock"], "7:10000")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
