#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2016 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch

from xpra.os_util import POSIX, WIN32
from xpra.util.objects import typedict
from xpra.util.io import pollwait
from unit.server_test_util import ServerTestUtil, log


@unittest.skipUnless(POSIX, "uses POSIX socket directories")
class ProxySystemDirectoryTest(unittest.TestCase):

    def test_socket_must_be_inside_shared_directory(self):
        from xpra.server.proxy import server
        info = SimpleNamespace(st_mode=server.SOCKET_DIR_MODE)
        with (
            patch.object(server, "OSX", False),
            patch.object(server, "get_group_id", return_value=-1),
            patch.object(server.os.path, "exists", return_value=True),
            patch.object(server.os, "stat", return_value=info) as stat,
        ):
            for base in ("/run/xpra", "/var/run/xpra"):
                server.create_system_dir(f"{base}-other/socket")
                server.create_system_dir(base)
                stat.assert_not_called()
                server.create_system_dir(f"{base}/proxy/socket")
                stat.assert_called_with(base)
                stat.reset_mock()


class ProxyFixTest(unittest.TestCase):

    def test_displays_hide_secrets(self):
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.session_registry import Session

        server = ProxyServer.__new__(ProxyServer)
        server._start_sessions = False
        server.send_disconnect = Mock()
        proto = Mock(authenticators=(Mock(username="test"), ))
        session = Session(1000, 1000, ["tcp://host2/?keydata=secret&padding=1", "tcp://bob:secret@host1:10000/10", ":100"])

        server.proxy_session(proto, typedict({"connect": False}), {}, session)

        message = server.send_disconnect.call_args.args[-1]
        self.assertEqual(message, "please specify a display, more than one is available: "
                                  ":100, tcp://bob:***@host1:10000/10, tcp://host2/?..")

    def test_errors_hide_passwords(self):
        from xpra.server.proxy import server as proxy_server
        from xpra.server.session_registry import Session

        for uri, expected in (
            ("tcp://bob:hunter2@127.0.0.1:10000/10?quality=10", "tcp://bob:***@127.0.0.1:10000/10?.."),
            ("tcp://bob:hunter2@127.0.0.1:10000/?encryption=invalid", "tcp://bob:***@127.0.0.1:10000/?.."),
        ):
            with self.subTest(uri=uri):
                server = proxy_server.ProxyServer.__new__(proxy_server.ProxyServer)
                server._start_sessions = False
                server.subsystems = {"network": Mock()}
                server.send_disconnect = Mock()
                proto = Mock(authenticators=(Mock(username="test"), ))
                error = ""
                with patch.object(proxy_server, "connect_to", side_effect=OSError("refused")), \
                        patch.object(proxy_server, "log") as log:
                    try:
                        server.proxy_session(proto, typedict(), {}, Session(1000, 1000, [uri]))
                    except ValueError as e:
                        error = str(e)
                messages = error + str(log.error.mock_calls + log.warn.mock_calls)
                self.assertIn(expected, messages)
                self.assertNotIn("hunter2", messages)

    def test_register_request_requires_socket_option(self):
        from xpra.net.constants import ConnectionMessage
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.session_registry.live import Registry

        def registered(options: dict) -> bool:
            server = ProxyServer.__new__(ProxyServer)
            server.subsystems = {}
            server.send_disconnect = Mock()
            server._closing = False
            server.hello_request_handlers = {"register": server._handle_hello_request_register}
            server.session_registry = Registry()
            server._registered_protos = {}
            server.make_hello = Mock(return_value={})
            proto = Mock(authenticators=())
            proto._conn.options = options
            server.socket_verify_timer = {proto: 123}
            caps = typedict({"request": "register", "uuid": "0123456789abcdef", "session-name": "demo", "display": ":100"})
            with patch("xpra.server.core.GLib.source_remove") as source_remove:
                server.hello_oked(proto, caps, {})
            sessions = server.session_registry.list_sessions()
            if not sessions:
                server.send_disconnect.assert_called_once()
                self.assertEqual(server.send_disconnect.call_args.args[:2], (proto, ConnectionMessage.PERMISSION_ERROR))
                self.assertNotIn(proto, server._registered_protos)
                return False
            server.send_disconnect.assert_not_called()
            self.assertEqual([s.session_name for s in sessions], ["demo"])
            source_remove.assert_called_once_with(123)
            self.assertNotIn(proto, server.socket_verify_timer)
            proto.send_now.assert_called_once()
            return True

        self.assertFalse(registered({}))
        self.assertFalse(registered({"register": "off"}))
        self.assertFalse(registered({"auth": "allow"}))
        self.assertTrue(registered({"register": "on"}))
        self.assertTrue(registered({"register": "yes"}))

    def test_hello_oked_keeps_short_socket_timeout(self):
        # the parse thread only notices `steal_connection` when its `recv` times out,
        # a recv already in progress keeps the timeout it started with, so it must
        # never be raised while accepting the connection (#5143)
        import socket
        from xpra.net.bytestreams import SocketConnection, set_socket_timeout
        from xpra.server.core import ServerCore
        from xpra.server.proxy.server import ProxyServer
        sock, peer = socket.socketpair()
        try:
            sock.settimeout(0.1)
            conn = SocketConnection(sock, "local", "remote", "target", "tcp")
            server = ProxyServer.__new__(ProxyServer)
            server._socket_timeout = 0.1
            accepted_timeouts = []

            def accept_protocol(proto, _caps):
                accepted_timeouts.append(proto.socket_timeout)
                set_socket_timeout(proto._conn, proto.socket_timeout)

            server.accept_protocol = Mock(side_effect=accept_protocol)
            timeouts = []
            server.proxy_auth = Mock(side_effect=lambda proto, *_args: timeouts.append(proto._conn._socket.gettimeout()))
            proto = Mock(_conn=conn)
            with patch.object(ServerCore, "hello_oked", return_value=False):
                server.hello_oked(proto, typedict(), {})
            server.accept_protocol.assert_called_once()
            self.assertEqual(accepted_timeouts, [0.1])
            self.assertEqual(timeouts, [0.1])
        finally:
            sock.close()
            peer.close()

    @patch("xpra.server.proxy.server.POSIX", True)
    @patch("xpra.server.proxy.server.getuid", return_value=0)
    def test_root_proxy_uses_system_defaults(self, _getuid):
        from xpra.server.proxy import server
        from xpra.server.session_registry import Session
        proxy = server.ProxyServer.__new__(server.ProxyServer)
        proxy._start_sessions = True
        proxy.send_disconnect = Mock()
        session = Session(1000, 1000, [":100"])
        with (
            patch.object(server, "make_defaults_struct") as defaults,
            patch.object(server, "parse_display_name", side_effect=InterruptedError) as parse,
            patch.object(proxy, "start_new_session", side_effect=InterruptedError) as start,
            patch.object(server, "get_username_for_uid", return_value="user"),
            patch.object(server, "get_groups", return_value=()),
            patch.dict("os.environ", {"DISPLAY": ":14500"}),
        ):
            proxy.proxy_session(Mock(), typedict({"start-new-session": {"mode": "desktop"}}), {}, session)
            start.assert_called_once_with("user", None, 1000, 1000, {"mode": "desktop"}, [":100"])
            start.reset_mock()
            proxy.proxy_session(Mock(), typedict(), {}, Session(1000, 1000, []))
            start.assert_called_once_with("user", None, 1000, 1000, {}, [])
            self.assertEqual(proxy.send_disconnect.call_count, 2)
            defaults.assert_not_called()
            with self.assertRaises(InterruptedError):
                proxy.proxy_session(Mock(), typedict(), {}, session)
            defaults.assert_called_once_with()
            parse.assert_called_once_with(defaults.return_value, ":100")

    def test_proxy_session_display_selection(self):
        # the top level `display` attribute is only a display name with legacy clients,
        # newer clients (ie: the html5 client) use it for the display capabilities
        from xpra.server.proxy.server import ProxyServer
        from xpra.server.session_registry import Session

        def selected(caps: dict, displays=(":100", ), proxy_display="", selected_display="") -> str | tuple[str, ...]:
            server = ProxyServer.__new__(ProxyServer)
            server._start_sessions = False
            server.send_disconnect = Mock()
            found = []

            class Stop(Exception):
                pass

            def parse_display_name(_opts, display):
                found.append(display)
                raise Stop()
            session = Session(1000, 1000, list(displays), selected_display=selected_display)
            with patch.dict("os.environ", {"DISPLAY": proxy_display}), \
                    patch("xpra.server.proxy.server.parse_display_name", side_effect=parse_display_name):
                try:
                    server.proxy_session(Mock(), typedict(caps), {}, session)
                except Stop:
                    pass
            if not found:
                return server.send_disconnect.call_args[0][2:]
            return found[0]

        display_caps = {"refresh-rate": 59, "desktop_size": (1946, 1238)}
        # display capabilities: connect to the session found:
        self.assertEqual(selected({"display": display_caps}), ":100")
        # display name in the session namespace, with display capabilities:
        self.assertEqual(selected({"display": display_caps, "session": {"display": ":101"}},
                                  (":100", ":101")), ":101")
        # nothing specified:
        self.assertEqual(selected({}), ":100")
        self.assertEqual(selected({}, (":99", ":100", ":proxy-1"), proxy_display=":99"), ":100")
        # multiple displays require a choice, even when display capabilities are supplied:
        self.assertEqual(selected({"display": display_caps}, (":101", ":100")),
                         ("please specify a display, more than one is available: :100, :101", ))
        # the registry can resolve one session that is reachable over multiple transports:
        ssh_display = "ssh://192.0.2.1/100"
        tcp_display = "tcp://192.0.2.1/100"
        self.assertEqual(selected({}, (ssh_display, tcp_display), selected_display=ssh_display), tcp_display)
        # unknown display:
        self.assertEqual(selected({"session": {"display": ":200"}}), ("display ':200' not found", ))
        # explicit request for the proxy's own display:
        self.assertEqual(selected({"session": {"display": ":99"}}, proxy_display=":99"), ("invalid display: proxy display", ))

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

    def test_proxy_accepts_both_ping_echo_names(self):
        from xpra.net.common import Packet
        from xpra.server.proxy.instance_base import ProxyInstance

        for packet_type in ("ping-echo", "ping_echo"):
            with self.subTest(packet_type=packet_type):
                instance = ProxyInstance({}, 0, {}, "", "", b"", typedict())
                instance.client_ping_timer = instance.server_ping_timer = 1
                instance.queue_server_packet = Mock()
                instance.queue_client_packet = Mock()
                proto = Mock(receive_pending=False)
                reply = Packet(packet_type, 12000, 0, 0, 0, -1, instance.uuid)

                instance.process_client_packet(proto, reply)
                instance.process_server_packet(proto, reply)

                self.assertEqual(instance.client_last_ping_echo, 12.0)
                self.assertEqual(instance.server_last_ping_echo, 12.0)
                instance.queue_server_packet.assert_not_called()
                instance.queue_client_packet.assert_not_called()

    def test_filter_caps_on_parse_thread(self):
        # `filter_caps` runs on the parse threads, where seccomp makes these lookups fail:
        from xpra.server.proxy import instance_base
        instance = instance_base.ProxyInstance({}, 0, {}, "", "", b"", typedict())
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
            for options in ({}, {"mode": "desktop", "display": ":100"}):
                ProxyServer.start_new_session(Mock(), "user", None, 1000, 1000, options)
            defaults.assert_has_calls([call(), call()])
            self.assertEqual(defaults.call_count, 2)
            self.assertEqual(spawn.call_count, 2)
            for call_args in spawn.call_args_list:
                self.assertEqual(call_args.args[4:7], ("user", 1000, 1000))
                self.assertFalse(call_args.args[3].attach)
                self.assertFalse(call_args.args[3].start_via_proxy)
            with self.assertRaises(PermissionError):
                ProxyServer.start_new_session(Mock(), "root", None, 0, 1000, {})
            self.assertEqual(defaults.call_count, 2)

    @patch("xpra.server.proxy.server.getuid", return_value=1000)
    def test_start_override_control_characters(self, _getuid):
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


class ProxyServerTest(ServerTestUtil):

    def test_proxy_instance_process_control_handler_init(self):
        from xpra.server.proxy.instance_process import ProxyInstanceProcess
        client_conn = MagicMock()
        client_conn.socktype = "tcp"
        server_conn = MagicMock()
        server_conn.socktype = "tcp"

        instance = ProxyInstanceProcess(1000, 1000, {}, {}, "/tmp", 0,
                                        client_conn, {"type": "tcp"}, {},
                                        "", "", b"", server_conn, typedict({}), MagicMock())

        control_handler = instance.subsystems["control"]
        self.assertIs(control_handler, instance.control_handler)
        self.assertIs(control_handler.server, instance)
        self.assertIn("command", instance.hello_request_handlers)
        if POSIX:
            self.assertEqual(instance._start_method, "fork")

    def test_proxy_stop_control_command(self):
        from xpra.server.proxy.server import ProxyServer
        server = ProxyServer()
        control = server.subsystems.get("control")
        if not control:
            return
        control.enabled = True
        server.add_core_control_commands()
        self.assertIn("stop", control.commands)

    def test_proxy_start_stop(self):
        display = self.find_free_display()
        log(f"using free display={display}")
        cmd = ["proxy", display, "--no-daemon"]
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
