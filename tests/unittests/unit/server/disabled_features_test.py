#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
"Disabled really means unreachable": for every server option that turns a feature off,
verify that the packet handlers and the `hello` requests are gone,
and that a client cannot turn the feature back on.
"""

import os.path
import subprocess
import sys
import unittest
from functools import partial
from glob import glob
from types import SimpleNamespace
from unittest.mock import Mock, patch

import xpra
from xpra.config.defaults import make_defaults_struct
from xpra.exit_codes import ExitCode
from xpra.net.common import Packet
from xpra.net.control.common import ControlCode, ControlError
from xpra.net.dispatch import get_packet_handler_specs
from xpra.server import factory, features
from xpra.server.base import ServerBase
from xpra.server.core import ServerCore, get_instance_subsystem_classes
from xpra.server.features import set_server_features
from xpra.server.source.factory import get_needed_based_classes
from xpra.server.subsystem.bell import BellServer
from xpra.server.subsystem.command import ChildCommandServer
from xpra.server.subsystem.notification import NotificationForwarder
from xpra.util.objects import typedict

from unit.server.subsystem.servermixintest_util import FakeServerBase

# everything that can be turned off is turned on:
ENABLED = {
    "backend": "none", "shell": True, "file_transfer": "yes", "printing": "yes", "open_files": "yes", "open_url": "yes",
    "clipboard": "yes", "webcam": "yes", "remote_logging": "both", "control": True, "commands": True,
    "start_new_commands": True, "speaker": "on", "microphone": "on", "notifications": True, "bell": True,
    "cursors": True, "windows": True, "readonly": False, "pings": 5, "gsettings_sync": "yes",
    "bandwidth_limit": "auto", "bandwidth_detection": True, "audio": True, "gstreamer": True, "dbus": "yes",
    "http": False, "mdns": False, "ssh": "no", "pulseaudio": False, "landlock": "no", "mmap": "yes",
}

# options -> the packet types (a trailing `*` matches a whole namespace) and `hello` requests which must be gone:
DISABLED: dict[str, tuple[dict, tuple[str, ...], tuple[str, ...]]] = {
    "audio": ({"audio": False}, ("audio-*", ), ()),
    "gstreamer": ({"gstreamer": False}, ("audio-*", ), ()),
    "speaker + microphone": ({"speaker": "no", "microphone": "no"}, ("audio-*", ), ()),
    "bandwidth": ({"bandwidth_limit": "no", "bandwidth_detection": False}, ("bandwidth-*", ), ()),
    "bell": ({"bell": False}, ("bell-*", ), ()),
    "clipboard": ({"clipboard": "no"}, ("clipboard-*", ), ()),
    "commands": ({"commands": False}, ("command-*", ), ("run", "exec")),
    "start-new-commands": ({"start_new_commands": False}, ("command-start", ), ()),
    "control": ({"control": False}, ("control-*", ), ("command", )),
    "cursors": ({"cursors": False}, ("cursor-*", ), ()),
    "file-transfer": ({"file_transfer": "no"}, ("file-request", ), ()),
    "file-transfer + printing": ({"file_transfer": "no", "printing": "no"}, ("file-*", "printer-*"), ("print", )),
    "printing": ({"printing": "no"}, ("printer-*", ), ("print", )),
    "gsettings-sync": ({"gsettings_sync": "no"}, ("gsettings-*", ), ()),
    "notifications": ({"notifications": False}, ("notification-*", ), ()),
    "pings": ({"pings": 0}, ("ping", "ping-*"), ()),
    "readonly": ({"readonly": True}, ("keyboard-*", "pointer-*", "printer-*"), ("print", )),
    "readonly + windows": ({"readonly": True, "windows": False}, ("display-*", ), ("screenshot", "windowshot", "icon")),
    "remote-logging": ({"remote_logging": "no"}, ("logging-*", ), ()),
    "remote-logging=send": ({"remote_logging": "send"}, ("logging-event", ), ()),
    "remote-logging=receive": ({"remote_logging": "receive"}, ("logging-control", ), ()),
    "shell": ({"shell": False}, ("shell-*", ), ()),
    "webcam": ({"webcam": "no"}, ("webcam-*", ), ()),
    "windows": ({"windows": False}, ("window-*", ), ()),
}

# the packets and requests that no option removes, those have to do their own checks:
ALWAYS_PACKETS = {
    "encoding-config", "encoding-options", "encoding-set",
    "info-request", "setting-change", "sharing-lock", "sharing-toggle", "shutdown-server", "suspend",
}
ALWAYS_REQUESTS = {"detach", "exit", "id", "info", "stop", "version"}

# connection classes, and the options which must prevent a client from getting one:
CONNECTIONS = {
    "AudioConnection": "audio", "AVSyncConnection": "audio", "BandwidthConnection": "bandwidth",
    "ClipboardConnection": "clipboard", "ControlConnection": "control", "CursorsConnection": "cursors",
    "FileConnection": "file-transfer + printing", "PrinterConnection": "printing",
    "GSettingsConnection": "gsettings-sync", "MenuConnection": "commands",
    "NotificationConnection": "notifications", "PingConnection": "pings",
    "KeyboardConnection": "readonly", "PointerConnection": "readonly", "DisplayConnection": "readonly + windows",
    "ShellConnection": "shell", "WebcamConnection": "webcam", "WindowsConnection": "windows",
}

# a client which claims to support everything:
CLAIMS = {
    "audio": {"async": True, "send": True, "receive": True}, "av-sync": True, "bandwidth": True, "clipboard": {"enabled": True},
    "control_commands": ("name", ), "cursor": {"encodings": ("png", )}, "file": {"enabled": True}, "printer": {"printing": True},
    "gsettings": True, "menu": True, "notification": {"enabled": True}, "ping": True, "keyboard": {"enabled": True},
    "pointer": {"enabled": True}, "display": {"desktop_size": (1, 1)}, "shell": True, "webcam": True,
    "windows": True, "window": {"enabled": True}, "wants": ("display", ), "share": True, "lock": True, "user": "test",
}


class FakeServer(FakeServerBase):
    """ the backend selectors of `ServerBase`, without an actual backend """
    readonly = False
    _closing = False
    session_type = "test"
    unix_socket_paths = ()

    def __init__(self):
        super().__init__()
        self.hello_request_handlers = {}
        self._default_packet_handlers = {}
        self._server_sources = {}
        self.setting_changed = Mock()

    def get_server_source(self, proto):
        return self._server_sources.get(proto)

    @staticmethod
    def get_bell_subsystem_class():
        return BellServer


for selector in ("display", "window", "keyboard", "pointer", "cursor", "clipboard"):
    name = f"get_{selector}_subsystem_class"
    setattr(FakeServer, name, getattr(ServerBase, name))


def make_opts(**overrides):
    opts = make_defaults_struct()
    for k, v in (ENABLED | overrides).items():
        setattr(opts, k, v)
    return opts


def matches(name: str, pattern: str) -> bool:
    return name.startswith(pattern[:-1]) if pattern.endswith("*") else name == pattern


class DisabledFeaturesTest(unittest.TestCase):

    def setUp(self):
        # `set_server_features` updates the module: restore it afterwards
        # don't let missing optional dependencies hide a handler:
        for p in (
            patch("importlib.util.find_spec", return_value=True),
            patch.dict(vars(features)),
            patch.dict("os.environ", {"XPRA_ENFORCE_FEATURES": "0"}),
            patch.object(factory, "POSIX", False),
        ):
            p.start()
            self.addCleanup(p.stop)

    def make_server(self, **overrides) -> FakeServer:
        opts = make_opts(**overrides)
        set_server_features(opts, "seamless")
        server = FakeServer()
        server.readonly = opts.readonly
        for cls in get_instance_subsystem_classes() + factory.get_server_subsystems(server):
            instance = cls(server)
            if cls.PREFIX != "network":
                server.subsystems[cls.PREFIX] = instance
            # `init` is only needed by the handlers which depend on the options:
            if cls.PREFIX in ("shutdown", "sharing", "control", "cursor") or any(spec.enabled for _, spec in get_packet_handler_specs(cls)):
                instance.init(opts)
            if cls.PREFIX in ("command", "sharing"):
                # some `hello` requests are only registered by `setup`:
                with patch("xpra.server.subsystem.command.start_thread"):
                    instance.setup()
            if cls.PREFIX != "network":
                instance.init_packet_handlers()
        return server

    @staticmethod
    def get_packet_types(server) -> set[str]:
        types = set(server._default_packet_handlers)
        for prefix, subsystem in server.subsystems.items():
            if prefix != "network":
                types.update(subsystem.get_packet_types())
        return types

    def test_handlers_are_gone(self):
        server = self.make_server()
        all_packets = self.get_packet_types(server)
        all_requests = set(server.hello_request_handlers)
        removed_packets, removed_requests = set(), set()
        for name, (overrides, packets, requests) in DISABLED.items():
            with self.subTest(option=name):
                for pattern in packets:
                    self.assertTrue(any(matches(x, pattern) for x in all_packets), f"{pattern!r} is never registered")
                self.assertLessEqual(set(requests), all_requests)
                server = self.make_server(**overrides)
                remaining = self.get_packet_types(server)
                self.assertEqual({x for x in remaining if any(matches(x, p) for p in packets)}, set())
                self.assertEqual(set(requests) & set(server.hello_request_handlers), set())
                removed_packets |= all_packets - remaining
                removed_requests |= all_requests - set(server.hello_request_handlers)
        # any new packet or request must be classified:
        self.assertEqual(all_packets - removed_packets, ALWAYS_PACKETS)
        self.assertEqual(all_requests - removed_requests, ALWAYS_REQUESTS)

    def test_hello_cannot_enable(self):
        def get_connections(**overrides) -> set[str]:
            set_server_features(make_opts(**overrides), "seamless")
            return {cls.__name__ for cls in get_needed_based_classes(typedict(CLAIMS))}

        connections = get_connections()
        self.assertEqual(set(CONNECTIONS) - connections, set())
        for connection, option in CONNECTIONS.items():
            with self.subTest(option=option, connection=connection):
                self.assertNotIn(connection, get_connections(**DISABLED[option][0]))

    def test_client_shutdown(self):
        server = self.make_server(client_shutdown=False)
        server.clean_quit = Mock()
        shutdown = server.subsystems["shutdown"]
        with patch.object(shutdown, "timeout_add") as timeout_add:
            for request in ("stop", "exit"):
                self.assertFalse(server.hello_request_handlers[request](object(), typedict()))
            for args in ((), (True, "reason")):
                shutdown._process_server(object(), Packet("shutdown-server", *args))
        timeout_add.assert_not_called()

    def test_blocked_modules_exist(self):
        # a misspelt or renamed module is silently never blocked:
        from xpra.client.base import features as client_features

        def exists(mod: str) -> bool:
            path = os.path.join(os.path.dirname(xpra.__file__), *mod.split(".")[1:])
            return os.path.isdir(path) or bool(glob(path + ".*"))

        for module in (features, client_features):
            name = "enforce_server_features" if module is features else "enforce_client_features"
            with patch("xpra.util.pysystem.enforce_features") as enforce, patch("xpra.util.pysystem.may_block_numpy"), \
                    patch("xpra.scripts.common.no_gi_gtk_modules"):
                getattr(module, name)()
            for feature, modules in enforce.call_args.args[1].items():
                for mod in modules.split(","):
                    if mod.startswith("xpra."):
                        with self.subTest(feature=feature, module=mod):
                            if feature == "wayland" and not exists("xpra.wayland.server"):
                                self.skipTest("the wayland server backend is not built")
                            self.assertTrue(exists(mod), f"{mod!r} does not exist")

    def test_control_disabled_imports(self):
        # `xpra.net.control` is shared, blocking it breaks the proxy server and other subsystems' `setup`:
        for mode, module in {"proxy": "xpra.server.proxy.server", "seamless": "xpra.net.control.common"}.items():
            with self.subTest(mode=mode):
                script = "\n".join((
                    "from xpra.config.defaults import make_defaults_struct",
                    "from xpra.server.features import set_server_features",
                    "opts = make_defaults_struct()",
                    "opts.control = False",
                    f"set_server_features(opts, {mode!r})",
                    f"import {module}",
                ))
                env = dict(os.environ) | {"XPRA_ENFORCE_FEATURES": "1"}
                proc = subprocess.run((sys.executable, "-c", script), env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_http_disabled_imports(self):
        # the network subsystem is always used, but `xpra.net.http` is blocked when `http` is disabled:
        script = "\n".join((
            "from xpra.config.defaults import make_defaults_struct",
            "from xpra.server.features import set_server_features",
            "opts = make_defaults_struct()",
            "opts.http = False",
            "set_server_features(opts, 'seamless')",
            "from xpra.server.subsystem.network import NetworkServer",
            "NetworkServer().init(opts)",
        ))
        env = dict(os.environ) | {"XPRA_ENFORCE_FEATURES": "1"}
        proc = subprocess.run((sys.executable, "-c", script), env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_toggle_feature(self):
        server = self.make_server()
        control = server.subsystems["control"]
        proto = object()
        # packets already in flight when the feature is turned off must not be errors,
        # as those get the client disconnected (see `XPRA_PACKET_ERROR_POLICY`):
        for feature, prefix, packet in (
            ("bell", "bell", Packet("bell-set", True)),
            ("clipboard", "clipboard", Packet("clipboard-status", True)),
            ("cursors", "cursor", Packet("cursor-set", True)),
            ("notifications", "notification", Packet("notification-status", True)),
            ("webcam", "webcam", Packet("webcam-start", 0, 640, 480)),
        ):
            with self.subTest(feature=feature):
                subsystem = server.subsystems[prefix]
                attribute = subsystem.toggle_features[feature]
                self.assertTrue(getattr(subsystem, attribute))
                control.control_command_toggle_feature(feature, False)
                self.assertFalse(getattr(subsystem, attribute))
                server.setting_changed.assert_called_with(feature, False)
                with patch.object(FakeServer, "get_server_source") as get_source:
                    subsystem.get_packet_handler(packet.get_type().split("-", 1)[1])[0](proto, packet)
                get_source.assert_not_called()

    def test_notify_new_user(self):
        server = self.make_server()
        source = object()
        with patch.object(NotificationForwarder, "notify_new_user") as notify:
            ServerCore.notify_new_user(server, source)
        notify.assert_called_once_with(source)

    ######################################################################
    # disabled options must be honoured by every code path

    def test_start_new_commands_hello_requests(self):
        server = self.make_server(start_new_commands=False)
        for request in ("run", "exec"):
            with self.subTest(request=request):
                # the subsystems use `__slots__`, so patch the class:
                with patch.object(ChildCommandServer, "start_command", return_value=None) as start_command:
                    proto = Mock()
                    self.assertTrue(server.hello_request_handlers[request](proto, typedict({"run": ("true", )})))
                start_command.assert_not_called()
                response = proto.send_now.call_args.args[0][1]["run_response"]
                self.assertEqual(response["code"], ExitCode.UNSUPPORTED)

    def test_toggle_feature_one_way(self):
        for feature, prefix in {"start-new-commands": "command", "client-shutdown": "shutdown"}.items():
            for enabled in (True, False):
                with self.subTest(feature=feature, enabled=enabled):
                    attr = feature.replace("-", "_")
                    server = self.make_server(**{attr: enabled})
                    control = server.subsystems["control"]
                    control.add_default_control_commands()

                    def toggle(state: str) -> int:
                        proto = Mock(_conn=Mock(options={}))
                        return control.process_control_command(proto, "toggle-feature", feature, state)[0]
                    self.assertEqual(toggle("no"), ControlCode.OK)
                    self.assertFalse(getattr(server.subsystems[prefix], attr))
                    self.assertEqual(toggle("yes"), ControlCode.FAILED)
                    self.assertFalse(getattr(server.subsystems[prefix], attr))

    def test_open_data_response(self):
        from xpra.net.file_transfer import FileTransferHandler, OPEN
        for dtype, url, method in (("file", "/tmp/uploaded", "_open_file"), ("url", "https://example.com", "_open_url")):
            for enabled in ("yes", "auto", "no"):
                with self.subTest(dtype=dtype, enabled=enabled):
                    handler = FileTransferHandler()
                    handler.init_attributes("yes", "1G", "no", enabled, enabled, "true")
                    # this is what the client claims in its `hello`:
                    handler.parse_file_transfer_caps(typedict({
                        "file": {
                            "enabled": True, "ask": True, "ask-timeout": 10, "size-limit": 1024,
                            "open": True, "open-url": True, "open-url-ask": True,
                        },
                    }))
                    handler.send = Mock()
                    with patch("xpra.net.file_transfer.GLib") as glib, patch.object(handler, method) as do_open:
                        glib.idle_add.side_effect = lambda fn, *args: fn(*args)
                        if dtype == "file":
                            handler.send_file(url, "", b"data", 4, openit=True, send_id="request")
                        else:
                            handler.send_open_url(url)
                        send_id = tuple(handler.pending_send_data)[0]
                        handler._process_data_response(Packet("file-data-response", send_id, OPEN))
                    self.assertEqual(do_open.called, enabled != "no")

    def test_detach_lock(self):
        # `lock` comes from the client's `hello`, it only counts if the server's option is `auto`:
        for server_lock, client_lock, detached in (
            (False, True, True), (False, False, True),
            (None, True, False), (None, False, True),
            (True, True, False), (True, False, False),
        ):
            with self.subTest(server_lock=server_lock, client_lock=client_lock):
                server = self.make_server(lock=server_lock)
                server.disconnect_client = Mock()
                other = object()
                server._server_sources[other] = SimpleNamespace(lock=client_lock)
                server.subsystems["sharing"]._handle_hello_request_detach(object(), typedict())
                disconnected = [call.args[0] for call in server.disconnect_client.call_args_list]
                self.assertEqual(other in disconnected, detached)

    def test_start_env(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                server = self.make_server(start_new_commands=enabled)
                command = server.subsystems["command"]
                command.start_env = {"EXISTING": "1"}
                server.get_child_env = command.get_child_env
                self.assertEqual(command.control_command_start_env("get", "EXISTING"), "EXISTING=1")
                for args in (("set", "LD_PRELOAD", "/tmp/evil.so"), ("unset", "EXISTING")):
                    if enabled:
                        command.control_command_start_env(*args)
                    else:
                        self.assertRaises(ControlError, command.control_command_start_env, *args)
                self.assertEqual(command.start_env, {"LD_PRELOAD": "/tmp/evil.so"} if enabled else {"EXISTING": "1"})

    def test_readonly_hello_requests(self):
        def allowed(request: str, socktype: str, readonly: bool, conn_readonly: str, *command) -> bool:
            server.readonly = readonly
            options = {"readonly": conn_readonly} if conn_readonly else {}
            proto = Mock(_conn=SimpleNamespace(socktype=socktype, options=options), disconnecting=False)
            proto.is_closed.return_value = False
            called = []
            if request != "command":
                server.hello_request_handlers[request] = lambda *_args: called.append(request) or True
            server.handle_hello_request(request, proto, typedict({"command_request": command}))
            if request == "command":
                return proto.send_now.call_args.args[0][1]["command_response"][0] == ControlCode.OK
            return bool(called)

        server = self.make_server()
        server.subsystems["network"] = server.network = Mock()
        server.subsystems["control"].add_default_control_commands()
        for name in ("handle_hello_request", "do_handle_hello_request", "is_request_denied_by_readonly", "is_readonly"):
            setattr(server, name, partial(getattr(ServerCore, name), server))
        for socktype in ("socket", "named-pipe", "tcp", "ssl", "ssh", "ws", "vsock"):
            local = socktype in ("socket", "named-pipe")
            for readonly, conn_readonly in ((False, ""), (False, "no"), (True, ""), (False, "yes"), (True, "no")):
                writable = not readonly and conn_readonly != "yes"
                args = (socktype, readonly, conn_readonly)
                for request, expected in {
                    "stop": writable or local, "exit": writable or local,
                    "run": writable, "exec": writable, "detach": writable, "print": writable,
                    "info": True, "version": True, "id": True,
                }.items():
                    with self.subTest(request=request, args=args):
                        self.assertEqual(allowed(request, *args), expected)
                for command, expected in {
                    ("hello", ): True, ("help", ): True, ("toggle-feature", "bell", "no"): writable,
                }.items():
                    with self.subTest(command=command, args=args):
                        self.assertEqual(allowed("command", *args, *command), expected)


if __name__ == "__main__":
    unittest.main()
