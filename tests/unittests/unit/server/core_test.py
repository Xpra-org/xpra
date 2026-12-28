#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import shlex
import unittest
import signal
import socket
import sys
import tempfile
from base64 import b64encode
from http.client import HTTPResponse
from pathlib import Path
from subprocess import run
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.auth.password import Authenticator as PasswordAuthenticator
from xpra.common import noop
from xpra.net import compression, packet_encoding
from xpra.net.bytestreams import SocketConnection
from xpra.net.compression import MAX_DECOMPRESSED_SIZE
from xpra.net.constants import MAX_PACKET_SIZE, ConnectionMessage
from xpra.net.protocol.socket_handler import INITIAL_DECOMPRESSED_SIZE, SocketProtocol
from xpra.net.common import Packet
from xpra.net.socket_util import SocketListener
from xpra.os_util import POSIX
from xpra.scripts.config import InitExit
from xpra.server import ServerExitMode, core
from xpra.server.auth import AuthenticationManager, get_auth_modules
from xpra.server.core import ServerCore
from xpra.server.subsystem.client_session import ClientSessionServer
from xpra.server.subsystem.stub import StubSubsystem
from xpra.util.objects import typedict
from unit.test_util import silence_error


SAMPLE_CERT = b"-----BEGIN CERTIFICATE-----\n" + b64encode(b"certificate") + b"\n-----END CERTIFICATE-----\n"


class TestServerCore(unittest.TestCase):

    @unittest.skipUnless(POSIX, "xdg-open requires POSIX")
    def test_xdg_open_uses_the_server_command(self):
        opts = SimpleNamespace(uid=os.getuid(), gid=os.getgid(), bind=(), socket_dirs=(), mmap_group="",
                               socket_permissions="600", forward_xdg_open=True)
        listener = SimpleNamespace(socktype="socket", address="/run/test-socket")
        for argv0, expected in (
                ("./bin/xpra", "/start dir/./bin/xpra"),
                ("/opt/xpra/bin/xpra", "/opt/xpra/bin/xpra"),
        ):
            with self.subTest(argv0=argv0), \
                    patch.dict(os.environ, {"PATH": "/bin"}), \
                    patch.object(sys, "argv", [argv0]), \
                    patch.object(core, "get_xpra_command", return_value=["python3", argv0]), \
                    patch.object(core, "setup_local_sockets", return_value=[listener]), \
                    patch.object(core, "find_libexec_command", return_value="/opt/libexec/xdg-open"):
                ServerCore().init_local_sockets(opts, ":100", False, "/start dir")
                self.assertEqual(shlex.split(os.environ["XPRA_SERVER_COMMAND"]), ["python3", expected])
                self.assertEqual(os.environ["PATH"], "/opt/libexec" + os.pathsep + "/bin")

    @unittest.skipUnless(POSIX, "xdg-open requires POSIX")
    def test_xdg_open_command(self):
        xdg_open = Path(__file__).resolve().parents[4] / "fs/libexec/xpra/xdg-open"
        with tempfile.TemporaryDirectory(prefix="xdg open") as tmpdir:
            xpra = Path(tmpdir) / "xpra"
            # the output is only forwarded if the command fails:
            xpra.write_text("#!/bin/sh\necho \"$0\" \"$@\"\nexit 1\n")
            xpra.chmod(0o755)
            env = {k: v for k, v in os.environ.items() if k not in ("XPRA_XDG_OPEN", "XPRA_SERVER_COMMAND")}
            env["XPRA_SERVER_SOCKET"] = str(xpra)
            for extra, prefix in (
                    ({"XPRA_SERVER_COMMAND": shlex.join(["/bin/sh", str(xpra), "--test"])}, f"{xpra} --test"),
                    ({"PATH": tmpdir + os.pathsep + env.get("PATH", "")}, str(xpra)),
            ):
                with self.subTest(extra=extra):
                    proc = run([sys.executable, str(xdg_open), "http://localhost/"], env=env | extra,
                               capture_output=True, text=True, timeout=30)
                    self.assertEqual(proc.stdout, f"{prefix} control socket://{xpra} open-url http://localhost/ *\n")

    def test_fatal_subsystem_errors_propagate(self):
        for merge in (False, True):
            with self.subTest(merge=merge):
                server = ServerCore.__new__(ServerCore)
                error = InitExit(1, "startup failed")
                following = Mock()
                server.subsystems = {
                    "failing": SimpleNamespace(setup=Mock(side_effect=error), get_info=Mock(side_effect=error)),
                    "following": SimpleNamespace(setup=following, get_info=following),
                }
                with self.assertRaises(InitExit) as raised:
                    if merge:
                        server._dispatch_merge("get_info")
                    else:
                        server._dispatch_fire("setup")
                self.assertIs(raised.exception, error)
                following.assert_not_called()

    def test_other_subsystem_errors_warn_and_continue(self):
        for merge in (False, True):
            with self.subTest(merge=merge):
                server = ServerCore.__new__(ServerCore)
                following = Mock(return_value={"ready": True})
                server.subsystems = {
                    "failing": SimpleNamespace(setup=Mock(side_effect=ValueError), get_info=Mock(side_effect=ValueError)),
                    "following": SimpleNamespace(setup=following, get_info=following),
                }
                with patch("xpra.server.core.log") as log:
                    if merge:
                        self.assertEqual(server._dispatch_merge("get_info"), {"ready": True})
                    else:
                        server._dispatch_fire("setup")
                following.assert_called_once_with()
                log.warn.assert_called_once()

    def test_handle_invalid_packet_from_detached_protocol(self):
        server = SimpleNamespace(
            _closing=False,
            _potential_protocols=[],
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

    def test_queued_write_checks_readonly_after_cleanup(self):
        for readonly in (True, False):
            for disconnect in (True, False):
                with self.subTest(readonly=readonly, disconnect=disconnect):
                    server = ServerCore()
                    queue = []
                    server.idle_add = queue.append
                    server.cleanup_source = Mock()
                    client_session = server.add_subsystem(ClientSessionServer)
                    subsystem = StubSubsystem(server)
                    proto = Mock(_conn=None, disconnecting=False)
                    proto.is_closed.return_value = False
                    client_session.sources[proto] = Mock(**{"effective_readonly.return_value": readonly})
                    apply_update = Mock()

                    def update(protocol, _packet):
                        if not subsystem.is_readonly(protocol):
                            apply_update()

                    server.add_packet_handler("test-update", update, main_thread=True)
                    server.process_packet(proto, Packet("test-update"))
                    self.assertEqual(len(queue), 1)
                    if disconnect:
                        with patch("xpra.server.core.netlog"):
                            server.disconnect_protocol(proto, ConnectionMessage.CLIENT_REQUEST)
                        self.assertIsNone(server.get_server_source(proto))
                        self.assertFalse(proto.is_closed())
                    apply_update.assert_not_called()
                    queue.pop()()
                    self.assertEqual(apply_update.called, not readonly and not disconnect)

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
        idle_add.assert_any_call(server.clean_quit)

    def test_init_starts_background_worker_first(self):
        server = ServerCore.__new__(ServerCore)
        with patch("xpra.server.core.get_worker") as get_worker:
            # Missing options stop init immediately after the worker is started.
            with self.assertRaises(AttributeError):
                server.init(SimpleNamespace())
        get_worker.assert_called_once_with()

    def test_ssh_upgrade_preserves_listener_authentication(self):
        server = ServerCore.__new__(ServerCore)
        display = SimpleNamespace(get_display_name=lambda: ":42")
        auth = AuthenticationManager(server)
        server.subsystems = {"display": display, "auth": auth}
        server.ssh_upgrade = True
        address = ("127.0.0.1", 10000)
        conn = SimpleNamespace(socktype="tcp", socktype_wrapped="tcp", remote=address)
        ssh_conn = SimpleNamespace(socktype="ssh", socktype_wrapped="ssh")
        with patch("xpra.server.ssh.make_ssh_server_connection", return_value=ssh_conn) as make_ssh:
            proceed, result, peek_data = server.may_wrap_socket(conn, "tcp", address, {}, b"SSH-2.0-test\r\n")

        self.assertTrue(proceed)
        self.assertIs(result, ssh_conn)
        self.assertEqual(peek_data, b"")
        self.assertEqual(ssh_conn.socktype, "ssh")
        self.assertEqual(ssh_conn.socktype_wrapped, "tcp")
        make_ssh.assert_called_once()
        self.assertEqual(make_ssh.call_args.kwargs["display_name"], ":42")
        proto = Mock(_conn=ssh_conn, authenticators=())
        proto.is_closed.return_value = False
        with patch.object(AuthenticationManager, "make_authenticators", return_value=()) as make_authenticators:
            self.assertTrue(auth.init_authenticators(proto, typedict()))
        make_authenticators.assert_called_once_with("tcp", {}, ssh_conn)

    def test_ssh_password_authentication(self):
        server = ServerCore.__new__(ServerCore)
        conn = SimpleNamespace(socktype_wrapped="tcp")
        cyxor = SimpleNamespace(xor_str=lambda a, b: bytes(x ^ y for x, y in zip(a, b)))
        authenticator = Mock(side_effect=lambda *_args: [PasswordAuthenticator(
            username="user", value="secret", **{"verify-username": False},
        )])
        server.subsystems = {
            "auth": SimpleNamespace(auth_classes={"tcp": ("password",)}, make_authenticators=authenticator),
        }
        with patch.dict(sys.modules, {"xpra.buffers.cyxor": cyxor}), \
                patch("xpra.server.ssh.make_ssh_server_connection") as make_ssh, \
                patch("xpra.server.core.POSIX", True), patch("xpra.server.core.getuid", return_value=0):
            server.handle_ssh_connection(conn, {})
            password_auth = make_ssh.call_args.kwargs["password_auth"]
            self.assertTrue(password_auth("user", "secret"))
            self.assertFalse(password_auth("user", "incorrect"))
        self.assertEqual(authenticator.call_count, 2)

    def test_ssh_socket_authentication(self):
        cyxor = SimpleNamespace(xor_str=lambda a, b: bytes(x ^ y for x, y in zip(a, b)))
        for socktype in ("tcp", "socket", "ssh"):
            for socket_password, type_password, expected_password in (
                ("socket-secret", "", "socket-secret"),
                ("", "type-secret", "type-secret"),
                ("socket-secret", "type-secret", "socket-secret"),
                ("", "", ""),
            ):
                with self.subTest(socktype=socktype, socket_password=socket_password, type_password=type_password):
                    server = ServerCore.__new__(ServerCore)
                    auth = AuthenticationManager(server)
                    auth.auth_classes[socktype] = get_auth_modules(
                        socktype, [f"password(value={type_password})"] if type_password else [],
                    )
                    server.subsystems = {"auth": auth}
                    socket_options = {"auth": f"password(value={socket_password})"} if socket_password else {}
                    conn = SimpleNamespace(socktype=socktype, socktype_wrapped=socktype, options=socket_options)
                    with patch.dict(sys.modules, {"xpra.buffers.cyxor": cyxor}), \
                            patch("xpra.server.ssh.make_ssh_server_connection") as make_ssh, \
                            patch("xpra.server.core.POSIX", True), patch("xpra.server.core.getuid", return_value=0):
                        server.handle_ssh_connection(conn, socket_options)
                        self.assertEqual(make_ssh.call_args.kwargs["none_auth"], not expected_password)
                        password_auth = make_ssh.call_args.kwargs["password_auth"]
                        if expected_password:
                            self.assertFalse(password_auth("user", "wrong-password"))
                            self.assertTrue(password_auth("user", expected_password))

    def test_start_listen_sockets_shows_vsock_endpoint(self):
        server = ServerCore.__new__(ServerCore)
        server.sockets = [
            SocketListener("vsock", object(), (0xffffffff, 10000), {}, lambda: None, lambda: None),
        ]
        server.unix_socket_paths = []
        mdns = SimpleNamespace(extra_info={})
        server.subsystems = {"mdns": mdns}
        vsock_mod = SimpleNamespace(
            CID_ANY=0xffffffff,
            CID_TYPES={0xffffffff: "ANY"},
            get_local_cid=lambda: 7,
        )

        with patch.dict(sys.modules, {"xpra.net.vsock.vsock": vsock_mod}):
            with patch("xpra.server.core.GLib.idle_add") as idle_add:
                log = SimpleNamespace(info=Mock())
                with patch("xpra.server.core.log", log):
                    server.start_listen_sockets()

        idle_add.assert_called_once_with(server.add_listen_socket, server.sockets[0])
        log.info.assert_any_call("listening on %s at %s:%s", "vsock", 7, 10000)
        log.info.assert_any_call("  %s://%s:%s", "vsock", 7, 10000)
        self.assertEqual(mdns.extra_info["vsock"], "7:10000")

    def test_unauthenticated_request_obeys_socket_options(self):
        packet = Packet("hello", {"protocol-version": (7, 0), "request": "connect_test"})
        for enabled in ("no", "yes"):
            with self.subTest(enabled=enabled):
                server = ServerCore.__new__(ServerCore)
                server.compression_level = 0
                server.send_disconnect = Mock()
                server.do_handle_hello_request = Mock(return_value=True)
                proto = Mock(_conn=SimpleNamespace(options={"connect_test": enabled}))
                proto.enable_encoder_from_caps.return_value = True
                server._process_hello(proto, packet)
                if enabled == "no":
                    server.do_handle_hello_request.assert_not_called()
                    server.send_disconnect.assert_called_once_with(
                        proto, ConnectionMessage.PERMISSION_ERROR, "'connect_test' requests are not enabled for this connection",
                    )
                else:
                    server.do_handle_hello_request.assert_called_once()
                    server.send_disconnect.assert_not_called()

    def test_queued_authentication_skipped_for_closed_connection(self):
        server = ServerCore.__new__(ServerCore)
        server.compression_level = 0
        server.ssl_upgrade = False
        proto = Mock(_conn=None)
        proto.enable_encoder_from_caps.return_value = True
        proto.is_closed.return_value = False
        packet = Packet("hello", {"protocol-version": (7, 0)})
        with patch("xpra.server.core.GLib.idle_add") as idle_add, patch("xpra.server.core.start_thread") as start_thread:
            server._process_hello(proto, packet)
            idle_add.assert_called_once()
            proto.is_closed.return_value = True
            authenticate, = idle_add.call_args.args
            self.assertFalse(authenticate())
            start_thread.assert_not_called()

    def test_ssl_socket_options(self):
        server = ServerCore.__new__(ServerCore)
        server._ssl_attributes = {"cert": "/a.pem", "client-verify-mode": "none"}
        options = {"ssl-cert": "/b.pem", "ssl-key-password": "x", "auth": "none", "ssl-mode": "tcp", "ssl-upgrade": "no"}
        self.assertEqual(server.get_ssl_socket_options(options), {
            "cert": "/b.pem",
            "client_verify_mode": "none",
            "key_password": "x",
        })
        self.assertEqual(server._ssl_attributes["cert"], "/a.pem")
        self.assertEqual(server.get_ssl_socket_options({"ssl-client-verify-mod": "required"})["client_verify_mod"], "required")

    def check_ssl_upgrade(self, caps, expected, *, socktype="tcp", options=None, enabled=True, cert="cert.pem"):
        server = ServerCore.__new__(ServerCore)
        server.compression_level = 0
        server.ssl_upgrade = enabled
        server._ssl_attributes = {"cert": cert}
        conn = SimpleNamespace(socktype=socktype, options=options or {}, disable_peek=Mock())
        proto = Mock(_conn=conn)
        proto.enable_encoder_from_caps.return_value = True
        proto.is_closed.return_value = False
        capabilities = {"version": "7.0", "protocol-version": (7, 0)}
        capabilities.update(caps)
        hello = Packet("hello", capabilities)
        with (
            patch("xpra.server.core.GLib.idle_add") as idle_add,
            patch("xpra.net.tls.file.load_certificates", return_value=SAMPLE_CERT) as load_cert,
            patch("xpra.server.core.start_thread") as start_thread,
        ):
            server._process_hello(proto, hello)
            idle_add.assert_called_once()
            proto.send_now.assert_not_called()
            load_cert.assert_not_called()
            start_thread.assert_not_called()
            callback = idle_add.call_args.args[0]
            self.assertFalse(callback())
            if expected:
                load_cert.assert_called_once_with(cert)
                proto.send_now.assert_called_once()
                self.assertEqual(tuple(proto.send_now.call_args.args[0]), ("ssl-upgrade", {"cert-data": SAMPLE_CERT}))
                start_thread.assert_not_called()
                conn.disable_peek.assert_not_called()
            else:
                load_cert.assert_not_called()
                proto.send_now.assert_not_called()
                start_thread.assert_called_once_with(
                    server.verify_auth, "authenticate connection", daemon=True, args=(proto, hello, capabilities),
                )
                conn.disable_peek.assert_called_once_with()
        proto.close.assert_not_called()

    def ssl_upgrade_with_certificate_file(self, certificate_data: bytes):
        with tempfile.NamedTemporaryFile() as certificate_file:
            certificate_file.write(certificate_data)
            certificate_file.flush()
            server = ServerCore.__new__(ServerCore)
            server.compression_level = 0
            server.ssl_upgrade = True
            server._ssl_attributes = {"cert": certificate_file.name}
            server.disconnect_client = Mock()
            proto = Mock(_conn=SimpleNamespace(socktype="tcp", options={}))
            proto.enable_encoder_from_caps.return_value = True
            packet = Packet("hello", {"version": "7.0", "protocol-version": (7, 0), "ssl-upgrade": True})
            with patch("xpra.server.core.GLib.idle_add", side_effect=lambda callback: callback()):
                server._process_hello(proto, packet)
        return proto, server.disconnect_client

    def test_ssl_upgrade_sends_certificates_only(self):
        private_key = b"-----BEGIN PRIVATE KEY-----\nprivate\n-----END PRIVATE KEY-----\n"
        proto, disconnect_client = self.ssl_upgrade_with_certificate_file(private_key + SAMPLE_CERT + b"unrelated\n")
        proto.send_now.assert_called_once()
        cert_data = proto.send_now.call_args.args[0].get_dict(1)["cert-data"]
        self.assertEqual(cert_data, SAMPLE_CERT)
        disconnect_client.assert_not_called()

    def test_ssl_upgrade_rejects_invalid_certificate_file(self):
        private_key = b"-----BEGIN PRIVATE KEY-----\nprivate\n-----END PRIVATE KEY-----\n"
        proto, disconnect_client = self.ssl_upgrade_with_certificate_file(private_key)
        proto.send_now.assert_not_called()
        disconnect_client.assert_called_once_with(proto, ConnectionMessage.SERVER_ERROR, "invalid SSL certificate")

    def test_ssl_upgrade_capabilities(self):
        cases = (
            ({"ssl-upgrade": True}, True),
            ({"ssl-upgrade": True, "packet-types": ()}, True),
            ({"packet-types": ("ssl-upgrade",)}, None),
            ({"packet-types": ("hello",)}, False),
            ({}, False),
            ({"ssl-upgrade": False}, False),
            ({"ssl-upgrade": False, "packet-types": ("ssl-upgrade",)}, False),
            ({"ssl-upgrade": True, "packet-types": ("ssl-upgrade",)}, True),
        )
        for compatible in (False, True):
            for caps, expected in cases:
                with self.subTest(compatible=compatible, caps=caps):
                    with patch("xpra.server.core.BACKWARDS_COMPATIBLE", compatible):
                        self.check_ssl_upgrade(caps, compatible if expected is None else expected)

    def test_ssl_upgrade_restrictions(self):
        for compatible in (False, True):
            for caps in ({"ssl-upgrade": True}, {"packet-types": ("ssl-upgrade",)}):
                for kwargs in (
                    {"enabled": False},
                    {"socktype": "ssl"},
                    {"socktype": "ws"},
                    {"options": {"ssl-upgrade": "no"}},
                    {"cert": ""},
                ):
                    with self.subTest(compatible=compatible, caps=caps, kwargs=kwargs):
                        with patch("xpra.server.core.BACKWARDS_COMPATIBLE", compatible):
                            self.check_ssl_upgrade(caps, False, **kwargs)
                with self.subTest(compatible=compatible, caps=caps, encryption=True):
                    with patch("xpra.server.core.BACKWARDS_COMPATIBLE", compatible):
                        self.check_ssl_upgrade(dict(caps, encryption={"cipher": "AES"}), False)

    def test_new_protocols_are_restricted_until_the_hello_is_accepted(self):
        class FakeProtocol:
            def __init__(self, conn, process_packet_cb):
                self.conn = conn
                self.process_packet_cb = process_packet_cb
                self.large_packets = []
                self.max_decompressed_size = 256 * 1024 * 1024
                self.max_packet_size = 16 * 1024 * 1024
                self.allow_raw_chunks = True

        server = SimpleNamespace(
            process_packet=noop,
            do_make_protocol=lambda _socktype, conn, _options, protocol_class, _pre_read: protocol_class(conn),
        )
        proto = ServerCore.make_protocol(server, "tcp", "conn", {}, protocol_class=FakeProtocol)
        self.assertIsInstance(proto, FakeProtocol)
        self.assertEqual(proto.max_decompressed_size, INITIAL_DECOMPRESSED_SIZE)
        self.assertEqual(proto.max_packet_size, INITIAL_DECOMPRESSED_SIZE)
        self.assertFalse(proto.allow_raw_chunks)

    def test_connections_being_handled_count_towards_the_limit(self):
        from xpra.server import core as network
        server = ServerCore()
        server._max_connections = 3
        listener = SimpleNamespace(socktype="tcp")
        handling = []
        closed = []
        # ie: ssh connections that don't authenticate:
        release = Event()

        def handle(_self, _listener, conn) -> None:
            handling.append(conn)
            release.wait(10)

        def wait_for(condition) -> None:
            until = monotonic() + 5
            while not condition() and monotonic() < until:
                sleep(0.01)

        with patch.object(network, "accept_connection", side_effect=lambda *_args: Mock()), \
                patch.object(network, "force_close_connection", side_effect=closed.append), \
                patch.object(ServerCore, "do_handle_new_connection", handle), \
                silence_error(network, "netlog"):
            for _ in range(5):
                server._new_connection(listener)
            wait_for(lambda: len(handling) == 3)
            self.assertEqual(len(handling), 3)
            self.assertEqual(len(closed), 2)
            release.set()
            wait_for(lambda: server._connecting == 0)
            self.assertEqual(server._connecting, 0)
            # there is room for new connections again:
            server._new_connection(listener)
            wait_for(lambda: len(handling) == 4)
            self.assertEqual(len(handling), 4)
            self.assertEqual(len(closed), 2)

    def test_http_headers_are_not_shared(self):
        # the headers of a websocket client must only be used to authenticate that client
        from xpra.net.socket_util import accept_connection
        make_protocol = Mock()
        for options in ({}, {"auth": "http-header(property=X-User,value=bob)"}):
            with self.subTest(options=options), \
                    patch.object(ServerCore, "make_protocol", make_protocol), \
                    patch.object(ServerCore, "get_http_scripts", return_value={}):
                make_protocol.reset_mock()
                server = ServerCore()
                server._socket_timeout = 5
                sock = socket.create_server(("127.0.0.1", 0))
                self.addCleanup(sock.close)
                listener = SocketListener("ws", sock, sock.getsockname(), dict(options), lambda: None, sock.close)

                def connect(headers: dict):
                    client = socket.create_connection(listener.address, timeout=5)
                    self.addCleanup(client.close)
                    conn = accept_connection(listener, 5)
                    self.assertIsNotNone(conn)
                    self.addCleanup(conn.close)

                    def handler(_sock, _frominfo, new_websocket_client, *_args, **_kwargs) -> None:
                        new_websocket_client(SimpleNamespace(headers=headers))

                    def start_http_socket(_self, socktype, conn, socket_options, is_ssl=False, _peek_data=b"") -> None:
                        protocol = SimpleNamespace(WebSocketProtocol=Mock())
                        with patch("xpra.net.websockets.handler.WebSocketRequestHandler", side_effect=handler), \
                                patch.dict(sys.modules, {"xpra.net.websockets.protocol": protocol}):
                            server.start_http(socktype, conn, socket_options, is_ssl, "ws", b"", conn.remote)

                    client.sendall(b"GET / HTTP/1.1\r\n\r\n")
                    with patch.object(ServerCore, "start_http_socket", start_http_socket):
                        server.do_handle_new_connection(listener, conn)
                    return conn

                bob = connect({"X-User": "bob"})
                other = connect({})
                self.assertEqual(make_protocol.call_count, 2)
                self.assertEqual(bob.options, options | {"http-headers": {"X-User": "bob"}})
                self.assertEqual(other.options, options | {"http-headers": {}})
                self.assertIs(make_protocol.call_args_list[0].args[2], bob.options)
                self.assertIs(make_protocol.call_args_list[1].args[2], other.options)
                self.assertEqual(listener.options, options)

    def test_http_handoff_releases_slot_on_thread_failure(self):
        packet_encoding.init_encoders("none")
        compression.init_compressors("none")
        server = ServerCore()
        server._max_connections = 1
        rfb = server.subsystems["rfb"] = Mock()
        conn = Mock(spec=SocketConnection)
        conn.socktype = conn.socktype_wrapped = "tcp"
        proto = SocketProtocol(conn, Mock())
        server._potential_protocols.append(proto)
        server.socket_verify_timer[proto] = 123
        self.assertTrue(server.too_many_connections("tcp"))

        with patch.object(core.GLib, "idle_add") as idle_add, patch.object(core.GLib, "source_remove") as source_remove:
            server.invalid_header(proto, b"GET / HT")

        self.assertTrue(proto.is_closed())
        self.assertNotIn(proto, server._potential_protocols)
        self.assertNotIn(proto, server.socket_verify_timer)
        source_remove.assert_called_once_with(123)
        rfb.cancel_upgrade_to_rfb_timer.assert_called_once_with(proto)
        self.assertTrue(server.too_many_connections("tcp"))

        idle_add.assert_called_once()
        callback, *args = idle_add.call_args.args
        with patch.object(core, "start_thread", side_effect=RuntimeError("no threads")):
            with self.assertRaisesRegex(RuntimeError, "no threads"):
                callback(*args)
        conn.close.assert_called_once()
        self.assertFalse(server.too_many_connections("tcp"))

    def test_late_http_requests(self):
        packet_encoding.init_encoders("none")
        compression.init_compressors("none")
        context = core.GLib.MainContext.default()

        def wait_for(condition) -> None:
            until = monotonic() + 5
            while not condition() and monotonic() < until:
                context.iteration(False)
                sleep(0.001)
            self.assertTrue(condition())

        headers = b"HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
        request = b"/index.html " + headers
        cases = (
            ("fragmented GET", "GET", b"GET /index.html ", headers, {}, 200),
            ("HEAD", "HEAD", b"", b"HEAD " + request, {}, 200),
            ("upgrade disabled", "GET", b"", b"GET " + request, {"ws": "no"}, 400),
            ("incomplete", "GET", b"GET /index.html ", b"", {}, 400),
            ("oversized", "GET", b"GET /" + b"a" * core.PEEK_SIZE, b"", {}, 400),
        )
        with tempfile.TemporaryDirectory() as www_dir:
            body = b"late HTTP request"
            Path(www_dir, "index.html").write_bytes(body)
            for name, method, prefix, rest, options, status in cases:
                with self.subTest(name=name):
                    server = ServerCore()
                    server._www_dir = www_dir
                    client, sock = socket.socketpair()
                    with client, sock:
                        client.settimeout(5)
                        address = ("127.0.0.1", 12345)
                        conn = SocketConnection(sock, address, address, "test", "tcp", socket_options=options)
                        listener = SocketListener("tcp", sock, address, options, noop, noop)
                        # Send nothing until the initial probe times out and the Xpra parser is queued.
                        with patch.object(core, "PEEK_TIMEOUT_MS", 20):
                            server.do_handle_new_connection(listener, conn)
                        proto, = server._potential_protocols
                        peeked = Event()
                        peek = conn.peek

                        def record_peek(size: int) -> bytes:
                            data = peek(size)
                            peeked.set()
                            return data

                        def handoff_finished() -> bool:
                            with server._connecting_lock:
                                return proto not in server._potential_protocols and not server._connecting

                        with patch.object(conn, "peek", side_effect=record_peek):
                            if prefix:
                                client.sendall(prefix)
                                wait_for(peeked.is_set)
                            if rest:
                                client.sendall(rest)
                            wait_for(handoff_finished)
                        with HTTPResponse(client, method=method) as response:
                            response.begin()
                            self.assertEqual(response.status, status)
                            if status == 200:
                                self.assertEqual(response.read(), body if method == "GET" else b"")
                        self.assertTrue(proto.is_closed())
                        self.assertNotIn(proto, server.socket_verify_timer)

    def test_late_http_failure_cleanup(self):
        for failure in ("scheduling", "shutdown", "threads", "peek", "handler"):
            with self.subTest(failure=failure):
                server = ServerCore()
                conn = Mock(spec=SocketConnection)
                conn.socktype = conn.socktype_wrapped = "tcp"
                conn.remote = ("127.0.0.1", 12345)
                conn.options = {}
                proto = Mock(_conn=conn)
                proto.wait_for_io_threads_exit.return_value = failure != "threads"
                proto.steal_connection.return_value = conn
                server._potential_protocols.append(proto)
                with patch.object(core.GLib, "idle_add", side_effect=RuntimeError("no main loop") if failure == "scheduling" else None):
                    if failure == "scheduling":
                        with self.assertRaisesRegex(RuntimeError, "no main loop"):
                            server.invalid_header(proto, b"GET / HT")
                    else:
                        server.invalid_header(proto, b"GET / HT")
                if failure != "scheduling":
                    server._closing = failure == "shutdown"
                    conn.peek.side_effect = OSError("read failed")
                    with patch.object(server, "may_wrap_socket", side_effect=ValueError("handler failed")):
                        header = b"GET / HTTP/1.1\r\n" if failure == "handler" else b"GET / HT"
                        server.handle_late_http(proto, conn, header)
                conn.close.assert_called_once()
                self.assertEqual(server._connecting, 0)
                self.assertNotIn(proto, server._potential_protocols)

    def test_local_connections_limit(self):
        from xpra.server import core as network
        server = ServerCore()
        server._max_connections = 3
        tcp = SimpleNamespace(socktype="tcp")
        local = SimpleNamespace(socktype="socket")
        handling = []
        closed = []
        release = Event()

        def handle(_self, listener, _conn) -> None:
            handling.append(listener.socktype)
            release.wait(10)

        def wait_for(condition) -> None:
            until = monotonic() + 5
            while not condition() and monotonic() < until:
                sleep(0.01)

        with patch.object(network, "accept_connection", side_effect=lambda *_args: Mock()), \
                patch.object(network, "force_close_connection", side_effect=closed.append), \
                patch.object(network, "MAX_CONCURRENT_LOCAL_CONNECTIONS", 2), \
                patch.object(ServerCore, "do_handle_new_connection", handle), \
                silence_error(network, "netlog"):
            try:
                for _ in range(4):
                    server._new_connection(tcp)
                wait_for(lambda: len(handling) == 3)
                self.assertEqual(handling, ["tcp"] * 3)
                self.assertEqual(len(closed), 1)
                # network connections do not lock out local ones:
                for _ in range(3):
                    server._new_connection(local)
                wait_for(lambda: len(handling) == 5)
                self.assertEqual(handling, ["tcp"] * 3 + ["socket"] * 2)
                # but local connections have a limit too:
                self.assertEqual(len(closed), 2)
            finally:
                release.set()
                wait_for(lambda: server._connecting == 0)
            self.assertEqual(server._connecting, 0)

    def test_hello_oked_lifts_the_initial_restrictions(self):
        server = ServerCore.__new__(ServerCore)
        server.hello_oked = Mock()
        proto = SimpleNamespace(is_closed=lambda: False, max_decompressed_size=1024, max_packet_size=1024, allow_raw_chunks=False)
        ServerCore.call_hello_oked(server, proto, {}, {})
        server.hello_oked.assert_called_once_with(proto, {}, {})
        self.assertEqual(proto.max_decompressed_size, MAX_DECOMPRESSED_SIZE)
        self.assertEqual(proto.max_packet_size, MAX_PACKET_SIZE)
        self.assertTrue(proto.allow_raw_chunks)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
