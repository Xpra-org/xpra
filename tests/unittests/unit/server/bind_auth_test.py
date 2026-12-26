#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
    Verify that the authentication modules configured for each type of listening socket are used,
    with the per-socket option: `--bind-XXXX=ADDRESS,auth=MODULE`,
    and with the option for all the sockets of the same type: `--XXXX-auth=MODULE`.

    The options are parsed from a command line, the sockets are real, and real clients connect to them:
    the connections go through the same code as in a server, up to the authentication of the `hello` packet.
"""

import os
import ssl
import shutil
import socket
import struct
import tempfile
import subprocess
import unittest
from random import randint
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

from xpra.os_util import POSIX
from xpra.net import compression, packet_encoding
from xpra.net.common import Packet
from xpra.net.socket_util import BIND_OPTION_TYPES, create_sockets, parse_bind_options, setup_local_sockets
from xpra.scripts.config import make_defaults_struct
from xpra.scripts.parsing import parse_command_line
from xpra.server.auth import AuthenticationManager
from xpra.server.network_util import get_protocol_type
from xpra.server.rdp.server import RDPServer
from xpra.server.rfb.server import RFBServer
from xpra.server.subsystem.network import NetworkServer
from xpra.util.objects import typedict

OPENSSL = shutil.which("openssl")
TIMEOUT = 5
VMADDR_CID_LOCAL = 1

# the kinds of client that each type of socket accepts,
# the first one is the native protocol of the socket, the others are upgrades:
CLIENTS: dict[str, tuple[str, ...]] = {
    "socket": ("xpra", "ssl", "ws", "wss", "ssh"),
    "tcp": ("xpra", "ssl", "ws", "wss", "ssh", "rfb", "rfb-ssl"),
    "ssl": ("ssl", "wss"),
    "ws": ("ws", "wss"),
    "wss": ("wss", ),
    "ssh": ("ssh", ),
    "quic": ("quic", "webtransport"),
    "rfb": ("rfb", ),
    # the server does not upgrade `vsock` connections:
    "vsock": ("xpra", ),
}
# `rdp` only implements the negotiation, there is no session to authenticate:
NO_SESSION = ("rdp", )

# the start of an xpra packet: just the header
XPRA_HEADER = struct.pack(b"!BBBBL", ord("P"), 0, 0, 0, 64)
WS_REQUEST = b"\r\n".join((
    b"GET / HTTP/1.1", b"Host: localhost", b"Upgrade: websocket", b"Connection: Upgrade",
    b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==", b"Sec-WebSocket-Version: 13", b"Sec-WebSocket-Protocol: binary",
    b"", b"",
))


def has_module(*names: str) -> bool:
    try:
        for name in names:
            __import__(name)
        return True
    except ImportError:
        return False


HAS_QUIC = has_module("aioquic", "xpra.net.quic.common")
HAS_PARAMIKO = has_module("paramiko")


def has_vsock_loopback() -> bool:
    if not hasattr(socket, "AF_VSOCK") or not has_module("xpra.net.vsock.vsock"):
        return False
    try:
        with socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM) as server, \
                socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM) as client:
            server.bind((VMADDR_CID_LOCAL, socket.VMADDR_PORT_ANY))
            server.listen(1)
            client.settimeout(1)
            client.connect((VMADDR_CID_LOCAL, server.getsockname()[1]))
            return True
    except OSError:
        return False


HAS_VSOCK = has_vsock_loopback()


def wait_for(condition, message: str):
    end = monotonic() + TIMEOUT
    while monotonic() < end:
        if value := condition():
            return value
        sleep(0.01)
    raise AssertionError(message)


def auth_option(value: str) -> str:
    return f"password(value={value})"


@unittest.skipUnless(OPENSSL, "openssl is required to generate a test certificate")
class BindAuthTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        packet_encoding.init_all()
        compression.init_all()
        cls.tmpdir = tempfile.mkdtemp(prefix="xpra-bind-auth-")
        cls.addClassCleanup(shutil.rmtree, cls.tmpdir, ignore_errors=True)
        cls.cert = os.path.join(cls.tmpdir, "cert.pem")
        cls.key = os.path.join(cls.tmpdir, "key.pem")
        subprocess.run([
            OPENSSL, "req", "-new", "-x509", "-days", "1", "-nodes",
            "-newkey", "rsa:2048", "-keyout", cls.key, "-out", cls.cert,
            "-subj", "/CN=localhost",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        cls.host_key = os.path.join(cls.tmpdir, "ssh_host_rsa_key")
        if HAS_PARAMIKO:
            import paramiko
            paramiko.RSAKey.generate(2048).write_private_key_file(cls.host_key)

    def make_network(self, bind_type: str, socket_auth: str, type_auth: str) -> NetworkServer:
        """ the server's connection layer, with a single listening socket """
        address = {
            "socket": os.path.join(self.tmpdir, "socket"),
            # there is no automatic port allocation with `bind-vsock`:
            "vsock": f"{VMADDR_CID_LOCAL}:{randint(20000, 60000)}",
        }.get(bind_type, "127.0.0.1:0")
        bind = f"{address},ssh-host-key={self.host_key}"
        if socket_auth:
            bind += f",auth={auth_option(socket_auth)}"
        # local sockets use `--bind` and `--auth`:
        suffix, prefix = ("", "") if bind_type == "socket" else (f"-{bind_type}", f"{bind_type}-")
        args = [f"--bind{suffix}={bind}", "--min-port=0", "--ssh-upgrade=yes", "--rfb-upgrade=5",
                f"--ssl-cert={self.cert}", f"--ssl-key={self.key}", "--ssl=auto", "--ssl-client-verify-mode=none"]
        if type_auth:
            args.append(f"--{prefix}auth={auth_option(type_auth)}")
        opts, _ = parse_command_line(args, make_defaults_struct())

        server = SimpleNamespace(_closing=False, session_name="test",
                                 process_packet=lambda *_args: None, cleanup_protocol=lambda _proto: None)
        network = NetworkServer(server)
        auth = AuthenticationManager(server)
        rfb = RFBServer(server)
        server.subsystems = {"network": network, "auth": auth, "rfb": rfb, "rdp": RDPServer(server)}
        for subsystem in (network, auth, rfb):
            subsystem.init(opts)
        # don't wait too long for a peer that expects the server to talk first:
        network._socket_timeout = 1
        if bind_type == "socket":
            network.sockets = setup_local_sockets(opts.bind, [self.tmpdir], "", ":0", True)
        else:
            network.sockets = create_sockets(parse_bind_options(opts))
        self.assertEqual([listener.socktype for listener in network.sockets], [bind_type])
        return network

    def connect(self, network: NetworkServer, client: str, password: str) -> None:
        """ connect a client of the given kind to the network's only socket """
        listener = network.sockets[0]
        if listener.socktype == "quic":
            network.add_listen_socket(listener)
            self.addCleanup(lambda: listener.close())
            self.connect_quic(listener.address, client)
            return
        if client == "rfb":
            # VNC clients wait for the server to talk first:
            network.get_subsystem("rfb")._rfb_upgrade = 0.1
        elif client == "rfb-ssl":
            network.get_subsystem("rfb")._rfb_upgrade = 1
        listener.socket.listen(1)
        family = listener.socket.family
        sock = socket.socket(family, socket.SOCK_STREAM)
        self.addCleanup(sock.close)
        sock.settimeout(TIMEOUT)
        sock.connect(listener.address)
        network._new_connection(listener)
        if client in ("ssl", "wss", "rfb-ssl"):
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            sock = context.wrap_socket(sock)
            self.addCleanup(sock.close)
        if client in ("xpra", "ssl"):
            sock.sendall(XPRA_HEADER)
        elif client in ("ws", "wss"):
            sock.sendall(WS_REQUEST)
            self.assertIn(b" 101 ", sock.recv(4096))
        elif client == "ssh":
            self.connect_ssh(sock, password)
        elif client in ("rfb", "rfb-ssl"):
            self.assertEqual(sock.recv(12), b"RFB 003.008\n")
        else:
            raise ValueError(f"unknown client type {client!r}")

    def connect_ssh(self, sock: socket.socket, password: str) -> None:
        import getpass
        import paramiko
        transport = paramiko.Transport(sock)
        self.addCleanup(transport.close)
        transport.start_client(timeout=TIMEOUT)
        username = getpass.getuser()
        # some commands do not use the `hello` packet, so ssh has to authenticate the client too:
        with self.assertRaises(paramiko.SSHException, msg="ssh client accepted without authentication"):
            transport.auth_none(username)
        with self.assertRaises(paramiko.SSHException, msg="ssh client accepted with the wrong password"):
            transport.auth_password(username, "not-" + password)
        transport.auth_password(username, password)
        channel = transport.open_session(timeout=TIMEOUT)
        channel.exec_command("xpra _proxy")

    def connect_quic(self, address: tuple[str, int], client: str) -> None:
        from xpra.net.quic.client import WebSocketClient, WebTransportClient, quic_connect
        client_class = WebTransportClient if client == "webtransport" else WebSocketClient
        host, port = address
        conn = quic_connect(host, port, "/", False, "", "", "", "", "", "none", "", client_class)
        self.addCleanup(conn.close)

    def check_types(self, proto, bind_type: str, client: str) -> None:
        # the type of the listener selects the authentication modules:
        self.assertEqual(proto._conn.socktype_wrapped, bind_type)
        # what the client is really using, which is shown in the log:
        self.assertEqual(get_protocol_type(proto), {"xpra": bind_type, "rfb-ssl": "rfb"}.get(client, client))

    def get_auth(self, bind_type: str, client: str, socket_auth: str, type_auth: str) -> list[str]:
        """ returns the passwords of the authentication modules used for this client """
        network = self.make_network(bind_type, socket_auth, type_auth)
        for listener in network.sockets:
            self.addCleanup(listener.cleanup)
        try:
            with patch.object(RFBServer, "_get_rfb_desktop_model", object):
                self.connect(network, client, socket_auth or type_auth)
                if client in ("rfb", "rfb-ssl"):
                    from xpra.server.rfb.protocol import RFBServerProtocol
                    proto = wait_for(lambda: next((p for p in tuple(network._potential_protocols)
                                                   if isinstance(p, RFBServerProtocol)), None), "no RFB protocol")
                    self.check_types(proto, bind_type, client)
                    # the RFB protocol runs the authentication itself:
                    return [proto._authenticator.value] if proto._authenticator else []
                proto = wait_for(lambda: next(iter(network._potential_protocols), None), "no protocol")
            self.check_types(proto, bind_type, client)
            # what the server does with a `hello` that has no password:
            caps = typedict({"digest": ("hmac+sha512", ), "salt-digest": ("hmac+sha512", )})
            auth = network.get_subsystem("auth")
            with patch.object(network.server, "call_hello_oked", create=True), patch("xpra.server.auth.GLib") as glib:
                challenge = auth.verify_auth(proto, Packet("hello", {}), caps)
            self.assertIsNotNone(challenge, "the client is accepted without a challenge")
            self.assertEqual(challenge[0], "challenge")
            glib.idle_add.assert_not_called()
            return [authenticator.value for authenticator in proto.authenticators]
        finally:
            for proto in tuple(network._potential_protocols):
                network.cancel_verify_connection_accepted(proto)
                proto.close()

    def check_bind_type(self, bind_type: str) -> None:
        for client in CLIENTS[bind_type]:
            if client == "ssh" and not HAS_PARAMIKO:
                continue
            for socket_auth, type_auth, expected in (
                ("socket-password", "", "socket-password"),
                ("", "type-password", "type-password"),
                # the per-socket option takes precedence:
                ("socket-password", "type-password", "socket-password"),
            ):
                with self.subTest(bind=bind_type, client=client, socket_auth=socket_auth, type_auth=type_auth):
                    self.assertEqual(self.get_auth(bind_type, client, socket_auth, type_auth), [expected])

    def test_all_bind_options_are_tested(self) -> None:
        # adding a new `bind` option requires adding it here:
        bind_options = {name for name in vars(make_defaults_struct()) if name.split("_")[0] == "bind"}
        tested = set(CLIENTS) | set(NO_SESSION)
        self.assertEqual(bind_options, {"bind"} | {f"bind_{socktype}" for socktype in tested - {"socket"}})
        self.assertEqual(set(BIND_OPTION_TYPES), tested - {"socket"})
        for socktype in tested:
            self.assertTrue(hasattr(self, f"test_{socktype}"), f"no test for {socktype!r}")

    @unittest.skipUnless(POSIX, "unix domain sockets")
    def test_socket(self) -> None:
        self.check_bind_type("socket")

    def test_tcp(self) -> None:
        self.check_bind_type("tcp")

    def test_ssl(self) -> None:
        self.check_bind_type("ssl")

    def test_ws(self) -> None:
        self.check_bind_type("ws")

    def test_wss(self) -> None:
        self.check_bind_type("wss")

    @unittest.skipUnless(HAS_PARAMIKO, "paramiko is not available")
    def test_ssh(self) -> None:
        self.check_bind_type("ssh")

    @unittest.skipUnless(HAS_QUIC, "aioquic is not available")
    def test_quic(self) -> None:
        self.check_bind_type("quic")

    def test_rfb(self) -> None:
        self.check_bind_type("rfb")

    @unittest.skipUnless(HAS_VSOCK, "vsock loopback is not available")
    def test_vsock(self) -> None:
        self.check_bind_type("vsock")

    def test_rdp(self) -> None:
        # there is no authentication, so there must not be a session either:
        network = self.make_network("rdp", "socket-password", "")
        listener = network.sockets[0]
        self.addCleanup(listener.cleanup)
        listener.socket.listen(1)
        with socket.create_connection(listener.socket.getsockname(), timeout=TIMEOUT) as sock:
            network._new_connection(listener)
            # a connection request with the standard RDP security:
            sock.sendall(bytes.fromhex("0300000b06e00000000000"))
            while sock.recv(4096):
                """ until the server closes the connection """
        self.assertEqual(network._potential_protocols, [])


def main():
    unittest.main()


if __name__ == "__main__":
    main()
