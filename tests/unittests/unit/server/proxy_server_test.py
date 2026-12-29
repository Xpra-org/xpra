#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2016 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import threading
import unittest
from pathlib import Path
from stat import S_IFDIR, S_IFLNK, S_IMODE, S_ISVTX, ST_UID
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock, Mock, patch

from xpra.config import InitException
from xpra.os_util import POSIX, WIN32
from xpra.util.objects import typedict
from xpra.util.io import pollwait
from unit.server_test_util import ServerTestUtil, log


@unittest.skipUnless(POSIX, "uses POSIX socket directories")
class ProxySystemDirectoryTest(unittest.TestCase):

    @staticmethod
    def report_owner(stat_file, uid=0):
        def stat_with_owner(*args, **kwargs):
            fields = list(stat_file(*args, **kwargs))
            fields[ST_UID] = uid
            return os.stat_result(fields)
        return stat_with_owner

    def test_socket_must_be_inside_shared_directory(self):
        from xpra.server.proxy import server
        with (
            patch.object(server, "OSX", False),
            patch.object(server, "ensure_system_socket_dir") as ensure_dir,
        ):
            for base in ("/run/xpra", "/var/run/xpra"):
                server.prepare_directory_for_system_socket(f"{base}-other/socket")
                server.prepare_directory_for_system_socket(base)
                ensure_dir.assert_not_called()
                server.prepare_directory_for_system_socket(f"{base}/socket")
                ensure_dir.assert_called_once_with(base)
                ensure_dir.reset_mock()

    def test_final_symlink_stops_startup_before_local_bind(self):
        from xpra.config.defaults import make_defaults_struct
        from xpra.exit_codes import ExitCode
        from xpra.scripts import server as startup
        from xpra.server.proxy import server

        opts = make_defaults_struct()
        opts.backend = "x11"
        opts.daemon = opts.printing = False
        opts.dbus = "no"
        app = server.ProxyServer.__new__(server.ProxyServer)
        network = Mock()
        app.subsystems = {
            "process": Mock(uid=int(opts.uid), gid=int(opts.gid), pam=None, protected_env={}),
            "session-files": Mock(),
            "daemon": Mock(),
            "network": network,
        }
        xvfb = Mock(use_display=False)
        xvfb.setup_vfb.return_value = startup.VFBStartResult(None, 0, {}, ":100", (), 0)
        with TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "target"
            target.mkdir()
            target.chmod(0o700)
            link = Path(tmpdir) / "xpra"
            link.symlink_to(target, target_is_directory=True)
            opts.system_proxy_socket = str(link / "system")
            opts.bind = (opts.system_proxy_socket,)
            with (
                patch.dict(os.environ),
                patch.object(startup, "nox", return_value=""),
                patch.object(startup, "HARDENING", False),
                patch.object(startup, "make_server_app", return_value=app),
                patch.object(server.features, "set_server_features"),
                patch.object(server.ServerCore, "init"),
                patch.object(server.ProxyServer, "add_subsystem", return_value=xvfb),
                patch.object(server.ProxyServer, "init_subsystems"),
                patch.object(server.ProxyServer, "cleanup") as cleanup,
                patch("xpra.util.version.get_platform_info"),
                patch.object(server, "OSX", False),
                patch.object(server, "get_group_socket_dir", return_value=str(link)),
                patch.object(server, "get_group_id", return_value=-1),
                patch.object(os, "lstat", side_effect=self.report_owner(os.lstat)),
            ):
                result = startup.do_run_server("xpra", ["xpra", "proxy", ":100"], opts, [":100"], "proxy", make_defaults_struct())
            self.assertEqual(result, ExitCode.FAILURE)
            cleanup.assert_called_once_with()
            network.init_local_sockets.assert_not_called()
            self.assertTrue(link.is_symlink())
            self.assertEqual(S_IMODE(target.stat().st_mode), 0o700)

    def test_shared_directory_requires_root_owner_before_metadata_changes(self):
        from xpra.server.proxy import server
        with (
            TemporaryDirectory() as tmpdir,
            patch.object(os, "lstat", side_effect=self.report_owner(os.lstat)),
            patch.object(os, "fstat", side_effect=self.report_owner(os.fstat, 1000)),
            patch.object(server, "get_group_id", return_value=12345),
            patch.object(os, "fchown") as change_owner,
            patch.object(os, "fchmod") as change_mode,
        ):
            with self.assertRaisesRegex(InitException, "must be owned by root"):
                server.ensure_system_socket_dir(tmpdir)
            change_owner.assert_not_called()
            change_mode.assert_not_called()

    def test_var_run_alias_must_point_to_run(self):
        from xpra.server.proxy import server
        aliases = {"/var/run": SimpleNamespace(st_uid=0, st_mode=S_IFLNK | 0o777)}
        directory = SimpleNamespace(st_uid=0, st_gid=0, st_mode=S_IFDIR | 0o1775)
        with (
            patch.object(os, "lstat", side_effect=lambda path: aliases.get(path, directory)),
            patch.object(os, "readlink", return_value="../run") as readlink,
            patch.object(os, "open", return_value=42) as open_directory,
            patch.object(os, "fstat", return_value=directory),
            patch.object(os, "close"),
            patch.object(server, "get_group_id", return_value=-1),
            patch.object(server, "SOCKET_DIR_MODE", 0o775),
        ):
            server.ensure_system_socket_dir("/var/run/xpra")
            open_directory.assert_called_once()
            open_directory.reset_mock()
            readlink.return_value = "../tmp"
            with self.assertRaisesRegex(InitException, "must be a root-owned symlink to '/run'"):
                server.ensure_system_socket_dir("/var/run/xpra")
            open_directory.assert_not_called()

    def test_resolved_bind_checks_nested_directories_before_creating_them(self):
        from xpra.config.defaults import make_defaults_struct
        from xpra.platform.dotxpra import norm_makefilename
        from xpra.server.proxy import server
        from xpra.server.subsystem.network import NetworkServer

        app = server.ProxyServer.__new__(server.ProxyServer)
        network = NetworkServer.__new__(NetworkServer)
        network.server = app
        network.sockets = []
        app.subsystems = {"network": network}
        opts = make_defaults_struct()
        opts.system_proxy_socket = ""
        with TemporaryDirectory() as tmpdir:
            shared = Path(tmpdir) / "xpra"
            shared.mkdir()
            intermediate = shared / "nested"
            intermediate.mkdir()
            intermediate.chmod(0o777)
            missing = intermediate / "missing"
            opts.socket_dirs = (str(shared),)
            with (
                patch.object(server.ServerCore, "init"),
                patch("xpra.util.version.get_platform_info"),
                patch.object(server, "OSX", False),
                patch.object(server, "get_group_socket_dir", return_value=str(shared)),
                patch.object(server, "get_group_id", return_value=-1),
                patch.object(os, "geteuid", return_value=0),
                patch.object(os, "lstat", side_effect=self.report_owner(os.lstat)),
                patch.object(os, "fstat", side_effect=self.report_owner(os.fstat)),
                patch("xpra.net.socket_util.create_socket", return_value=(Mock(), Mock())) as create_socket,
            ):
                app.init(opts)
                for bind in (str(missing) + "/", str(intermediate / "socket")):
                    with self.subTest(bind=bind):
                        opts.bind = (bind,)
                        with self.assertRaisesRegex(InitException, "writable by group or others without the sticky bit"):
                            network.init_local_sockets(opts, ":100", False)
                create_socket.assert_not_called()
                self.assertFalse(missing.exists())
                intermediate.chmod(0o1777)
                opts.bind = (str(missing) + "/",)
                network.init_local_sockets(opts, ":100", False)
                create_socket.assert_called_once_with(str(missing / norm_makefilename(":100")), ANY)
            self.assertEqual(S_IMODE(missing.stat().st_mode), 0o700)

    def test_shared_directory_has_sticky_bit(self):
        from xpra.server.proxy import server
        for exists in (False, True):
            with self.subTest(exists=exists), TemporaryDirectory() as tmpdir:
                directory = Path(tmpdir) / "xpra"
                if exists:
                    directory.mkdir()
                    directory.chmod(0o775)
                with (
                    patch.object(server, "get_group_id", return_value=-1),
                    patch.object(server, "SOCKET_DIR_MODE", 0o775),
                    patch.object(os, "geteuid", return_value=0),
                    patch.object(os, "lstat", side_effect=self.report_owner(os.lstat)),
                    patch.object(os, "fstat", side_effect=self.report_owner(os.fstat)),
                ):
                    server.ensure_system_socket_dir(str(directory))
                self.assertEqual(S_IMODE(directory.stat().st_mode), 0o1775)

    def test_group_change_failure_preserves_restricted_permissions(self):
        """Keep group and other access disabled if chown fails; OpenBSD may omit mkdir's sticky bit."""
        from xpra.server.proxy import server
        for exists in (False, True):
            with self.subTest(exists=exists), TemporaryDirectory() as tmpdir:
                parent = Path(tmpdir)
                directory = parent / "xpra"
                if exists:
                    directory.mkdir()
                    directory.chmod(0o700)
                gid = parent.stat().st_gid + 1
                with (
                    patch.object(server, "get_group_id", return_value=gid),
                    patch.object(server, "SOCKET_DIR_MODE", 0o775),
                    patch.object(os, "geteuid", return_value=0),
                    patch.object(os, "lstat", side_effect=self.report_owner(os.lstat)),
                    patch.object(os, "fstat", side_effect=self.report_owner(os.fstat)),
                    patch.object(server.os, "fchown", side_effect=PermissionError("cannot set group")) as change_group,
                ):
                    with self.assertRaisesRegex(InitException, "failed to prepare the shared socket directory .*cannot set group"):
                        server.ensure_system_socket_dir(str(directory))
                change_group.assert_called_once_with(ANY, -1, gid)
                self.assertEqual(S_IMODE(directory.stat().st_mode) & ~S_ISVTX, 0o700)


class ProxyControlTest(unittest.TestCase):

    def test_warn_dangerous_proxy_start_overrides(self):
        from xpra.server.proxy import server

        with patch.object(server, "PROXY_START_OVERRIDABLE_OPTIONS", ["title", "source-start", "sessions-dir"]), \
                patch.object(server, "log") as logger:
            server.warn_dangerous_proxy_start_overrides()
        messages = [str(call.args[0]) % call.args[1:] for call in logger.warn.call_args_list]
        self.assertIn("WARNING: dangerous proxy start options are enabled for clients!", messages)
        self.assertIn(" XPRA_PROXY_START_OVERRIDABLE_OPTIONS includes: sessions-dir, source-start", messages)

        with patch.object(server, "PROXY_START_OVERRIDABLE_OPTIONS", ["title"]), patch.object(server, "log") as logger:
            server.warn_dangerous_proxy_start_overrides()
            logger.warn.assert_not_called()

    def test_proxy_stop_control_command(self):
        from xpra.server.core import ServerCore
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.subsystem.control import ControlHandler
        for enabled in (True, False, None):
            with self.subTest(control=enabled):
                server = ProxyServer.__new__(ProxyServer)
                server.hello_request_handlers = {}
                server.subsystems = {}
                server.session_registry_name = "auth"
                if enabled is not None:
                    control = ControlHandler(server)
                    server.subsystems["control"] = control
                    control.init(SimpleNamespace(control=enabled))
                    control.setup()
                registry = object()
                with patch.object(ServerCore, "setup") as setup, \
                     patch("xpra.server.proxy.server.load_session_registry", return_value=registry) as load_registry:
                    server.setup()
                setup.assert_called_once_with()
                load_registry.assert_called_once_with("auth", uuid="")
                self.assertIs(server.session_registry, registry)
                if enabled is None:
                    continue
                self.assertEqual("stop" in control.commands, enabled)
                if enabled:
                    self.assertIn("readonly", control.commands)
                    self.assertIn("client-readonly", control.commands)
                    instance = Mock(pid=123)
                    server.instances = {instance: (True, ":100", None)}
                    server.stop_proxy = Mock()
                    self.assertEqual(control.commands["stop"].run(":100"), "stopped proxy instance for display :100")
                    server.stop_proxy.assert_called_once_with(instance)

    def test_stop_request_client_shutdown(self):
        from xpra.server.proxy import server as proxy_server
        from xpra.server.proxy.server import ProxyServer

        def stop_allowed(client_shutdown, can_stop: bool, socktype="socket", authenticators=(), options=None) -> bool:
            server = ProxyServer.__new__(ProxyServer)
            server.client_shutdown = client_shutdown
            server._requests = set()
            server.subsystems = {"network": Mock()}
            server.make_hello = Mock(return_value={})
            server.timeout_add = Mock()
            proto = Mock(authenticators=authenticators)
            proto._conn.options = options or {}
            with patch.object(proxy_server, "CAN_STOP_PROXY", can_stop), \
                 patch.object(proxy_server, "get_socktype", return_value=socktype):
                server.handle_stop_request(proto)
            allowed = proto in server._requests
            # a refused request is disconnected, an accepted one gets a hello back:
            self.assertEqual(server.network.send_disconnect.called, not allowed)
            self.assertEqual(proto.send_now.called, allowed)
            return allowed

        # "auto" uses the default policy:
        self.assertTrue(stop_allowed(None, True))
        self.assertFalse(stop_allowed(None, False))
        self.assertTrue(stop_allowed(None, False, socktype="named-pipe"))
        self.assertFalse(stop_allowed(None, False, socktype="socket"))
        self.assertTrue(stop_allowed(None, False, socktype="socket", authenticators=(Mock(), )))
        # the option overrides the default policy:
        for can_stop in (False, True):
            for socktype in ("named-pipe", "socket"):
                self.assertTrue(stop_allowed(True, can_stop, socktype=socktype))
                self.assertFalse(stop_allowed(False, can_stop, socktype=socktype, authenticators=(Mock(), )))
        # the socket option still has the last word:
        self.assertFalse(stop_allowed(True, True, options={"stop": "no"}))
        self.assertTrue(stop_allowed(False, False, options={"stop": "yes"}))
        # remote connections are always refused:
        for socktype in ("tcp", "ssl", "ws", "wss", "ssh", "quic", "vsock"):
            for client_shutdown in (None, True, False):
                with self.subTest(socktype=socktype, client_shutdown=client_shutdown):
                    self.assertFalse(stop_allowed(client_shutdown, True, socktype=socktype,
                                                  authenticators=(Mock(), ), options={"stop": "yes"}))

    def test_register_request_requires_socket_option(self):
        from xpra.net.constants import ConnectionMessage
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.session_registry.live import Registry

        def registered(options: dict) -> bool:
            server = ProxyServer.__new__(ProxyServer)
            network = Mock()
            server.subsystems = {"network": network}
            server.session_registry = Registry()
            server._registered_protos = {}
            server.make_hello = Mock(return_value={})
            proto = Mock(authenticators=())
            proto._conn.options = options
            caps = typedict({"uuid": "0123456789abcdef", "session-name": "demo", "display": ":100"})
            self.assertTrue(server._handle_hello_request_register(proto, caps))
            sessions = server.session_registry.list_sessions()
            if not sessions:
                network.send_disconnect.assert_called_once()
                self.assertEqual(network.send_disconnect.call_args.args[:2], (proto, ConnectionMessage.PERMISSION_ERROR))
                self.assertNotIn(proto, server._registered_protos)
                return False
            network.send_disconnect.assert_not_called()
            self.assertEqual([s.session_name for s in sessions], ["demo"])
            # the login timeout must not end the registration:
            network.cancel_verify_connection_accepted.assert_called_once_with(proto)
            return True

        self.assertFalse(registered({}))
        self.assertFalse(registered({"register": "off"}))
        self.assertFalse(registered({"auth": "allow"}))
        self.assertTrue(registered({"register": "on"}))
        self.assertTrue(registered({"register": "yes"}))

    def test_hello_oked_keeps_short_socket_timeout(self):
        # the parse thread only notices `steal_connection` when its `recv` times out,
        # and a `recv` already in progress keeps the timeout it started with,
        # so the timeout must never be raised while accepting the connection (#5143)
        import socket
        from xpra.net import packet_encoding, compression
        from xpra.net.bytestreams import SocketConnection
        from xpra.net.protocol.socket_handler import SocketProtocol
        from xpra.server.core import ServerCore
        from xpra.server.network_util import init_connection_state
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.subsystem.network import NetworkServer
        sock, peer = socket.socketpair()
        try:
            sock.settimeout(0.1)
            conn = SocketConnection(sock, "local", "remote", "target", "tcp")
            timeouts = []
            set_timeout = conn.set_timeout

            def record_timeout(timeout) -> None:
                timeouts.append(timeout)
                set_timeout(timeout)
            conn.set_timeout = record_timeout
            packet_encoding.init_all()
            compression.init_all()
            proto = SocketProtocol(conn, Mock())
            init_connection_state(proto)
            # the real `accept_protocol`, without the timers and subsystems:
            network = NetworkServer.__new__(NetworkServer)
            network._potential_protocols = [proto]
            network._socket_timeout = 0.1
            network.socket_verify_timer = {}
            server = ProxyServer.__new__(ProxyServer)
            server.subsystems = {"network": network}
            server.proxy_auth = Mock(side_effect=lambda proto, *_args: timeouts.append(proto._conn._socket.gettimeout()))
            with patch.object(ServerCore, "hello_oked", return_value=False):
                server.hello_oked(proto, typedict())
            server.proxy_auth.assert_called_once()
            self.assertTrue(timeouts)
            self.assertTrue(all(timeout == 0.1 for timeout in timeouts), f"socket timeout was changed: {timeouts}")
        finally:
            sock.close()
            peer.close()

    def test_proxy_session_display_selection(self):
        from xpra.net.constants import ConnectionMessage
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.session_registry import Session

        def selected(caps: dict, displays=(":100", ), proxy_display="", selected_display="") -> str | tuple[str, ...]:
            server = ProxyServer.__new__(ProxyServer)
            server._start_sessions = False
            network = Mock()
            server.subsystems = {"network": network}
            proto = Mock(authenticators=(Mock(username="test"), ))
            session = Session(1000, 1000, list(displays), selected_display=selected_display)
            with patch.dict("os.environ", {"DISPLAY": proxy_display}):
                server.proxy_session(proto, typedict({**caps, "connect": False}), session)
            if network.send_disconnect.called:
                proto.send_now.assert_not_called()
                network.send_disconnect.assert_called_once()
                args = network.send_disconnect.call_args.args
                self.assertEqual(args[:2], (proto, ConnectionMessage.SESSION_NOT_FOUND))
                return args[2:]
            proto.send_now.assert_called_once()
            return proto.send_now.call_args.args[0][1]["display"]

        display_caps = {"refresh-rate": 59, "desktop_size": (1946, 1238)}
        self.assertEqual(selected({}), ":100")
        self.assertEqual(selected({"display": display_caps}), ":100")
        self.assertEqual(selected({}, (":99", ":100", ":proxy-1"), proxy_display=":99"), ":100")
        self.assertEqual(selected({"display": display_caps}, (":101", ":100")),
                         ("please specify a display, more than one is available: :100, :101", ))
        self.assertEqual(selected({"display": display_caps, "session": {"display": ":101"}}, (":100", ":101")), ":101")
        self.assertEqual(selected({"session": {"display": ":200"}}), ("display ':200' not found", ))
        self.assertEqual(selected({"session": {"display": ":99"}}, proxy_display=":99"), ("invalid display: proxy display", ))

        # A single session resolved by the registry can have multiple transports.
        ssh_display = "ssh://192.0.2.1/100"
        tcp_display = "tcp://192.0.2.1/100"
        self.assertEqual(selected({}, (ssh_display, tcp_display), selected_display=ssh_display), tcp_display)

    def test_displays_hide_secrets(self):
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.session_registry import Session
        server = ProxyServer.__new__(ProxyServer)
        server._start_sessions = False
        network = Mock()
        server.subsystems = {"network": network}
        proto = Mock(authenticators=(Mock(username="test"), ))
        session = Session(1000, 1000, ["tcp://host2/?keydata=secret&padding=1", "tcp://bob:secret@host1:10000/10", ":100"])
        server.proxy_session(proto, typedict({"connect": False}), session)
        message = network.send_disconnect.call_args.args[-1]
        self.assertEqual(message, "please specify a display, more than one is available: "
                                  ":100, tcp://bob:***@host1:10000/10, tcp://host2/?..")

    def test_errors_hide_passwords(self):
        from xpra.server.proxy import server as proxy_server
        for uri, expected in (
            ("tcp://bob:hunter2@127.0.0.1:10000/10?quality=10", "tcp://bob:***@127.0.0.1:10000/10?.."),
            ("tcp://bob:hunter2@127.0.0.1:10000/?encryption=invalid", "tcp://bob:***@127.0.0.1:10000/?.."),
        ):
            with self.subTest(uri=uri):
                server = proxy_server.ProxyServer.__new__(proxy_server.ProxyServer)
                server._start_sessions = False
                server.subsystems = {"network": Mock()}
                proto = Mock(authenticators=(Mock(username="test"), ))
                error = ""
                with patch.object(proxy_server, "connect_to", side_effect=OSError("refused")), \
                        patch.object(proxy_server, "log") as log:
                    try:
                        server.proxy_session(proto, typedict(), proxy_server.Session(1000, 1000, [uri]))
                    except ValueError as e:
                        error = str(e)
                messages = error + str(log.error.mock_calls + log.warn.mock_calls)
                self.assertIn(expected, messages)
                self.assertNotIn("hunter2", messages)

    def test_encryption_uses_threaded_instances(self):
        from xpra.server.proxy import server as proxy_server
        for client_channel, server_channel in ((None, None), (Mock(), None), (None, Mock()), (Mock(), Mock())):
            with self.subTest(client_channel=client_channel, server_channel=server_channel):
                server = proxy_server.ProxyServer.__new__(proxy_server.ProxyServer)
                server._start_sessions = False
                server.pings = 0
                server.instances = {}
                server.subsystems = {"network": Mock()}
                proto = Mock(authenticators=(Mock(username="test"), ), secure_channel=client_channel)
                uri = "tcp://127.0.0.1:10000/?keydata=" + os.urandom(32).hex()
                session = proxy_server.Session(1000, 1000, [uri])
                conn = SimpleNamespace(secure_channel=server_channel)
                with patch.object(proxy_server, "connect_to", return_value=conn) as connect_to, \
                        patch.object(proxy_server, "start_thread") as start_thread, \
                        patch.object(proxy_server, "PROXY_INSTANCE_THREADED", False), \
                        patch("xpra.server.proxy.instance_thread.ProxyInstanceThread") as instance_thread:
                    server.proxy_session(proto, typedict(), session)
                    for call in start_thread.call_args_list:
                        if call.args[0].__name__ == "do_start_proxy":
                            call.args[0]()
                self.assertTrue(connect_to.call_args.args[0]["encryption"].key)
                if client_channel or server_channel:
                    instance_thread.assert_called_once()
                    self.assertEqual([display for _, display, _ in server.instances.values()], ["tcp://127.0.0.1:10000/?keydata=***"])
                else:
                    instance_thread.assert_not_called()

    def test_new_session_starts_off_main_thread(self):
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.session_registry import Session

        server = ProxyServer.__new__(ProxyServer)
        server._start_sessions = True
        server.subsystems = {"network": Mock()}
        callbacks = []
        callback_ready = threading.Event()

        def idle_add(fn, *args):
            callbacks.append((fn, args))
            callback_ready.set()

        server.idle_add = Mock(side_effect=idle_add)
        proto = Mock(authenticators=(Mock(username="test"), ))
        proto.is_closed.return_value = False
        session = Session(1000, 1000, [])
        caps = typedict({"start-new-session": {"mode": "seamless"}, "connect": False})
        release = threading.Event()
        entered = threading.Event()

        def start_new_session(*_args):
            entered.set()
            self.assertTrue(release.wait(5))
            return Mock(pid=1234), "/tmp/socket", ":100"

        server.start_new_session = Mock(side_effect=start_new_session)
        try:
            server.proxy_session(proto, caps, session)
            self.assertTrue(entered.wait(5))
            proto.send_now.assert_not_called()
            release.set()
            server.start_new_session.assert_called_once()
            self.assertTrue(callback_ready.wait(5))
            self.assertEqual(len(callbacks), 1)
            fn, args = callbacks.pop()
            fn(*args)
            proto.send_now.assert_called_once()
            self.assertEqual(proto.send_now.call_args.args[0][1]["display"], ":100")
            server.start_new_session.assert_called_once()
        finally:
            release.set()

    def test_new_session_start_failure_disconnects_on_main_thread(self):
        from xpra.net.constants import ConnectionMessage
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.session_registry import Session

        server = ProxyServer.__new__(ProxyServer)
        server._start_sessions = True
        network = Mock()
        server.subsystems = {"network": network}
        callback_ready = threading.Event()
        callbacks = []

        def idle_add(fn, *args):
            callbacks.append((fn, args))
            callback_ready.set()

        server.idle_add = Mock(side_effect=idle_add)
        server.start_new_session = Mock(side_effect=ValueError("startup failed"))
        proto = Mock(authenticators=(Mock(username="test"), ))
        proto.is_closed.return_value = False
        caps = typedict({"start-new-session": {"mode": "seamless"}})
        server.proxy_session(proto, caps, Session(1000, 1000, []))
        self.assertTrue(callback_ready.wait(5))
        network.send_disconnect.assert_not_called()
        fn, args = callbacks.pop()
        fn(*args)
        network.send_disconnect.assert_called_once_with(proto, ConnectionMessage.SESSION_NOT_FOUND,
                                                        "failed to start a new session")

    @unittest.skipUnless(POSIX, "unix domain sockets are only used on posix")
    def test_control_socket_directories(self):
        # the user may not be allowed to use the first socket directory,
        # ie: '/run/xpra' when the user is not a member of the 'xpra' group
        import os
        import tempfile
        from xpra.common import noop
        from xpra.server.proxy.instance_process import ProxyInstanceProcess
        if os.getuid() == 0:
            self.skipTest("root can write to read-only directories")

        def make_instance(*socket_dirs: str):
            instance = ProxyInstanceProcess.__new__(ProxyInstanceProcess)
            instance.uid = os.getuid()
            instance.gid = os.getgid()
            instance.socket_dirs = socket_dirs
            instance.control_socket = None
            instance.control_socket_path = ""
            instance.control_socket_cleanup = noop
            return instance

        with tempfile.TemporaryDirectory(prefix="ctl") as tmpdir:
            readonly = os.path.join(tmpdir, "ro")
            writable = os.path.join(tmpdir, "rw")
            os.mkdir(readonly, 0o500)
            os.mkdir(writable, 0o700)
            try:
                instance = make_instance(readonly, writable)
                self.assertTrue(instance.create_control_socket())
                try:
                    self.assertEqual(os.path.dirname(instance.control_socket_path), writable)
                    self.assertTrue(os.path.exists(instance.control_socket_path))
                finally:
                    instance.stop_control_socket()
                self.assertFalse(os.listdir(writable))
                # no usable directory: carry on without a control socket
                instance = make_instance(readonly)
                self.assertFalse(instance.create_control_socket())
                self.assertIsNone(instance.control_socket)
                self.assertFalse(make_instance().create_control_socket())
            finally:
                os.chmod(readonly, 0o700)

    def test_filter_caps_on_parse_thread(self):
        # `filter_caps` runs on the parse threads, where seccomp makes these lookups fail:
        from xpra.server.proxy import instance_base
        instance = instance_base.ProxyInstance({}, 0, {}, typedict())
        blocked = PermissionError(1, "Operation not permitted")
        with patch.object(instance_base, "get_machine_id", side_effect=blocked), \
                patch.object(instance_base.socket, "gethostname", side_effect=blocked), \
                patch.object(instance_base, "get_network_caps", return_value={}), \
                patch.object(instance_base, "get_digest_caps", return_value={}):
            caps = instance.filter_caps(typedict({"aliases": {}, "foo": "bar"}), ("aliases", ))
        self.assertEqual(caps["foo"], "bar")
        self.assertNotIn("aliases", caps)
        self.assertEqual(caps["proxy"]["session-type"], "proxy")
        self.assertEqual(caps["proxy"], instance.proxy_info)
        self.assertIsNot(caps["proxy"], instance.proxy_info)

    def test_server_hello_lifts_the_initial_limits(self):
        # the proxy doesn't call `parse_remote_caps` for the connection to the server:
        from xpra.net.common import Packet
        from xpra.net.constants import MAX_PACKET_SIZE
        from xpra.server.proxy.instance_base import ProxyInstance

        instance = ProxyInstance({}, 0, {}, typedict())
        instance.schedule_server_ping = Mock()
        instance.queue_client_packet = Mock()
        proto = instance.server_protocol = Mock(receive_pending=False)
        instance.process_server_packet(proto, Packet("hello", {"max_desktop_size": (8192, 4096)}))
        proto.lift_initial_limits.assert_called_once_with()
        self.assertGreater(proto.max_packet_size, MAX_PACKET_SIZE)
        instance.queue_client_packet.assert_called_once()

    def test_ping_echo_uuid(self):
        from xpra.net.common import Packet
        from xpra.server.proxy.instance_base import ProxyInstance

        instance = ProxyInstance({}, 0, {}, typedict())
        instance.client_ping_timer = instance.server_ping_timer = 1
        instance.queue_server_packet = Mock()
        instance.queue_client_packet = Mock()
        proto = SimpleNamespace(receive_pending=False)
        for uuid in (instance.uuid, instance.uuid.encode("ascii")):
            with self.subTest(uuid=uuid):
                packet = Packet("ping-echo", 1234, 0, 0, 0, 0, uuid)
                instance.process_client_packet(proto, packet)
                instance.process_server_packet(proto, packet)
                self.assertEqual(instance.client_last_ping_echo, 1.234)
                self.assertEqual(instance.server_last_ping_echo, 1.234)
        instance.queue_client_packet.assert_not_called()
        instance.queue_server_packet.assert_not_called()

    @patch("xpra.server.proxy.server.POSIX", True)
    @patch("xpra.server.proxy.server.getuid", return_value=0)
    def test_root_starts_session_with_proxy_defaults(self, _getuid):
        from xpra.server.proxy.server import ProxyServer
        proc = Mock(pid=1234)
        with (
            patch("xpra.server.proxy.server.make_defaults_struct", return_value=Mock(attach=True, start_via_proxy=True)) as defaults,
            patch("xpra.server.proxy.server.start_server_subprocess", return_value=(proc, "/tmp/socket", ":100")) as spawn,
            patch("xpra.server.proxy.server.get_child_reaper"),
        ):
            ProxyServer.start_new_session(Mock(), "user", None, 1000, 1000, {"mode": "desktop", "display": ":100"})
            defaults.assert_called_once_with()
            self.assertEqual(spawn.call_args.args[4:7], ("user", 1000, 1000))
            self.assertFalse(spawn.call_args.args[3].attach)
            self.assertFalse(spawn.call_args.args[3].start_via_proxy)
            with self.assertRaises(PermissionError):
                ProxyServer.start_new_session(Mock(), "root", None, 0, 1000, {})
            defaults.assert_called_once_with()
            spawn.assert_called_once()

    def test_start_override_control_characters(self):
        from xpra.server.proxy.server import ProxyServer
        options = {
            "mode": "seamless",
            "title": "safe title",
            "session-name": "bad\nsource=/tmp/x",
            "start": ["xterm", "bad\rcommand"],
            "env": ["FOO=bar\x7f"],
        }
        proc = Mock(pid=1234)
        with patch("xpra.server.proxy.server.start_server_subprocess",
                   return_value=(proc, "/tmp/socket", ":100")) as start_server_subprocess, \
                patch("xpra.server.proxy.server.get_child_reaper"):
            ProxyServer.start_new_session(Mock(), "user", None, 1000, 1000, options)
        opts = start_server_subprocess.call_args.args[3]
        self.assertEqual(opts.title, "safe title")
        for name in ("session_name", "start", "env"):
            value = getattr(opts, name)
            values = value if isinstance(value, list) else [value]
            self.assertFalse(any("\n" in x or "\r" in x or "\x7f" in x for x in values if isinstance(x, str)), name)

    def test_rejected_start_override_logs_escaped_values(self):
        from xpra.server.proxy import server

        options = {"mode": "seamless", "bad\nkey": "bad\rvalue", "dpi": "bad\nvalue", "unknown": "café\u202e"}
        with patch.object(server, "start_server_subprocess", return_value=(Mock(pid=1234), "/tmp/socket", ":100")), \
                patch.object(server, "get_child_reaper"), patch.object(server, "log") as logger:
            server.ProxyServer.start_new_session(Mock(), "user", None, 1000, 1000, options)
        messages = [str(call.args[0]) % call.args[1:] for call in logger.warn.call_args_list]
        self.assertIn(" 'bad\\nkey'='bad\\rvalue'", messages)
        self.assertIn("Warning: ignoring invalid value 'bad\\nvalue' for 'dpi' (<class 'int'>)", messages)
        self.assertIn(" 'unknown'='café\\u202e'", messages)
        self.assertFalse(any("\n" in message or "\r" in message for message in messages))


class ProxyServerTest(ServerTestUtil):

    def test_proxy_instance_process_control_handler_init(self):
        from xpra.server.proxy.instance_process import ProxyInstanceProcess
        client_conn = MagicMock()
        client_conn.socktype = "tcp"
        server_conn = MagicMock()
        server_conn.socktype = "tcp"

        instance = ProxyInstanceProcess(1000, 1000, {}, {}, "/tmp", 0,
                                        client_conn, {"type": "tcp"}, {},
                                        server_conn, typedict({}), MagicMock())

        control_handler = instance.subsystems["control"]
        self.assertIs(control_handler, instance.control_handler)
        self.assertIs(control_handler.server, instance)
        self.assertIn("command", instance.hello_request_handlers)
        if POSIX:
            self.assertEqual(instance._start_method, "fork")

    def test_proxy_start_stop(self):
        display = self.find_free_display()
        log(f"using free display={display}")
        cmd = ["proxy", display, "--no-daemon", "--system-proxy-socket="]
        cmdstr = " ".join(f"'{c}'" for c in cmd)
        proxy = self.run_xpra(cmd)
        r = pollwait(proxy, 5)
        if r is not None:
            self.show_proc_pipes(proxy)
        assert r is None, f"proxy failed to start with cmd={cmdstr}, exit code={r}"
        displays = self.dotxpra.displays()
        assert display in displays, f"proxy display {display!r} not found in {displays}"
        self.check_stop_server(proxy, "stop", display)

    def stop_server(self, server_proc, subcommand, *connect_args):
        if WIN32:
            super().stop_server(server_proc, subcommand, *connect_args)
            return
        log("stop_server%s", (server_proc, subcommand, connect_args))
        if server_proc.poll() is not None:
            return
        server_proc.terminate()
        assert pollwait(server_proc) is not None, f"server process {server_proc} failed to exit"


def main():
    unittest.main()


if __name__ == '__main__':
    main()
