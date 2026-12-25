#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from concurrent.futures import ThreadPoolExecutor

from xpra.os_util import POSIX, OSX
from xpra.util.io import pollwait
from xpra.exit_codes import ExitCode
from unit.test_util import get_free_tcp_port
from unit.server_test_util import ServerTestUtil, estr
from unit.server import server_sockets_test

TIMEOUT = 60


class EncryptionTest(ServerTestUtil):
    """ Uses real client and server processes """

    setUpClass = server_sockets_test.ServerSocketsTest.__dict__["setUpClass"]
    start_server = server_sockets_test.ServerSocketsTest.start_server
    wait_for_ports = server_sockets_test.ServerSocketsTest.wait_for_ports

    def info(self, uri: str, **env) -> tuple[int, str]:
        client_env = self.get_run_env()
        client_env |= {"XPRA_UNIT_TEST": "0", "XPRA_CONNECT_TIMEOUT": "20"}
        client_env |= env
        stdout = self._temp_file()
        with stdout:
            client = self.run_xpra(["info", uri, "--challenge-handlers=uri", "--challenge-handlers=env"], env=client_env, stdout=stdout)
            r = pollwait(client, TIMEOUT)
            if r is None:
                client.terminate()
            stdout.seek(0)
            return r, stdout.read().decode("utf8")

    def test_connections(self) -> None:
        key, other = os.urandom(32).hex(), os.urandom(32).hex()
        key_port, password_port, plain_port, keydata_port = (get_free_tcp_port() for _ in range(4))
        display = f":{self.find_free_display_no(self.displays())}"
        with self._temp_file(key.encode()) as keyfile, self._temp_file(b"foo") as password_file:
            server = self.start_server(
                display, "--printing=no", "--bind=none",
                f"--bind-tcp=127.0.0.1:{key_port},encryption=AES,keyfile={keyfile.name},auth=none",
                f"--bind-tcp=127.0.0.1:{password_port},encryption=AES,auth=file(filename={password_file.name})",
                f"--bind-tcp=127.0.0.1:{plain_port},auth=none",
                f"--bind-tcp=127.0.0.1:{keydata_port},keydata={key},auth=none",
            )
            try:
                self.wait_for_ports(server, (key_port, password_port, plain_port))
                with_key, with_password = f"127.0.0.1:{key_port}/", f"127.0.0.1:{password_port}/"
                plain = f"127.0.0.1:{plain_port}/"
                tests = []
                for mode in ("tcp", "ws"):
                    tests += [
                        (f"{mode}://{with_key}?encryption=AES&keyfile={keyfile.name}", {}, ExitCode.OK),
                        (f"{mode}://{with_key}?keydata={key}&padding=0", {}, ExitCode.OK),
                        (f"{mode}://user:foo@{with_password}?encryption=AES", {}, ExitCode.OK),
                        (f"{mode}://{with_key}?keydata={other}", {}, None),
                        (f"{mode}://user:bar@{with_password}?encryption=AES", {}, None),
                        # one end is not using encryption:
                        (f"{mode}://{with_key}", {}, None),
                        (f"{mode}://user:foo@{with_password}", {}, None),
                        (f"{mode}://{plain}?keydata={key}", {}, None),
                    ]
                tests += [
                    (f"tcp://{plain}", {}, ExitCode.OK),
                    (f"tcp://{with_key}?encryption=AES", {"XPRA_ENCRYPTION_KEY": key}, ExitCode.OK),
                    (f"tcp://{with_password}?encryption=AES", {"XPRA_PASSWORD": "foo"}, ExitCode.OK),
                    # invalid settings must not connect:
                    (f"tcp://{plain}?encryption=AES-CBC&keydata={key}", {}, ExitCode.ENCRYPTION),
                    (f"tcp://{plain}?encryption=AES&keyfile=/does/not/exist", {}, ExitCode.ENCRYPTION),
                    (f"tcp://{plain}?encryption=", {}, ExitCode.ENCRYPTION),
                ]
                with ThreadPoolExecutor(4) as executor:
                    results = [executor.submit(self.info, uri, **env) for uri, env, _ in tests]
                for (uri, env, expected), result in zip(tests, results):
                    r, stdout = result.result()
                    with self.subTest(uri=uri, env=env):
                        if expected is None:
                            self.assertNotIn(r, (None, 0), f"client returned {r}")
                        else:
                            self.assertEqual(r, expected, f"{estr(r)} instead of {estr(expected)}")
                        self.assertEqual("\npid=" in stdout, r == 0)
                        self.assertNotIn(key, stdout)
                self.assertIsNone(server.poll())
            finally:
                server.terminate()
                pollwait(server, 10)

    def test_startup_errors(self) -> None:
        display = f":{self.find_free_display_no(self.displays())}"
        port = get_free_tcp_port()

        def start(arg: str) -> int | None:
            env = self.get_run_env()
            env["XPRA_XDG"] = "0"
            server = self.run_xpra(["runner", display, "--no-daemon", "--bind=none", arg], env=env)
            r = pollwait(server, TIMEOUT)
            if r is None:
                server.terminate()
            return r

        key = os.urandom(32).hex()
        for arg in (
            f"--bind-tcp=127.0.0.1:{port},encryption=AES,auth=allow",
            f"--bind-tcp=127.0.0.1:{port},encryption=AES-CTR,keydata={key}",
            f"--bind-tcp=127.0.0.1:{port},encryption=AES,keydata=weak",
            f"--bind-ssh=127.0.0.1:{port},encryption=AES,keydata={key}",
        ):
            with self.subTest(arg=arg):
                self.assertEqual(start(arg), ExitCode.ENCRYPTION)


def main():
    if POSIX and not OSX:
        unittest.main()


if __name__ == "__main__":
    main()
