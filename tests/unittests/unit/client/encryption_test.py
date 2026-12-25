#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from tempfile import NamedTemporaryFile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.client.base.ssl_upgrade import SSLUpgrade
from xpra.config import InitException, InitExit
from xpra.exit_codes import ExitCode
from xpra.net import connect
from xpra.net.common import Packet
from xpra.net.crypto import EncryptionOptions
from xpra.scripts import clients
from xpra.scripts.connection import redact_key
from xpra.scripts.parsing import parse_cmdline, parse_display_name
from unit.scripts.parse_display_name_test import _test_opts

KEY = os.urandom(32)


class ClientEncryptionTest(unittest.TestCase):

    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for var in ("XPRA_ENCRYPTION_KEY", "XPRA_PASSWORD"):
            os.environ.pop(var, None)

    def test_parse_display_name(self) -> None:
        with NamedTemporaryFile() as f:
            f.write(KEY.hex().encode())
            f.flush()
            for uri in (
                f"tcp://host:10000/?encryption=AES&keyfile={f.name}",
                f"ws://host:10000/?keydata={KEY.hex()}",
                f"wss://host:10000/?encryption=AES&encryption-keydata={KEY.hex()}",
                f"socket:///tmp/socket?encryption=AES&keyfile={f.name}",
            ):
                with self.subTest(uri=uri):
                    desc = parse_display_name(_test_opts(), uri)
                    self.assertEqual(desc["encryption"].key, KEY)
                    self.assertNotIn(KEY.hex(), str(desc))
        self.assertFalse(parse_display_name(_test_opts(), "tcp://host:10000/").get("encryption"))
        for uri in (
            "tcp://host:10000/?encryption=AES-CBC", "tcp://host:10000/?encryption=", "tcp://host:10000/?keydata=",
            "tcp://host:10000/?encryption=AES&keyfile=/does/not/exist",
            f"ssh://host/10?keydata={KEY.hex()}", f"quic://host:10000/?keydata={KEY.hex()}",
        ):
            with self.subTest(uri=uri), self.assertRaises(InitExit) as cm:
                parse_display_name(_test_opts(), uri)
            self.assertEqual(cm.exception.status, ExitCode.ENCRYPTION)

    def test_links(self) -> None:
        def get_desc(url: str, *args: str) -> dict:
            opts, args = parse_cmdline(["xpra", "attach", url, *args])
            return parse_display_name(_test_opts(), args[1])

        for scheme, mode in (("xpra+tcp", "tcp"), ("xpra", "tcp"), ("xpraws", "ws")):
            for path in ("", "/", "/10"):
                url = f"{scheme}://user:foo@host:10000{path}"
                desc = get_desc(f"{url}?keydata={KEY.hex()}&padding=16&quality=10")
                self.assertEqual((desc["type"], desc["host"], desc["port"]), (mode, "host", 10000))
                self.assertEqual(desc["encryption"], EncryptionOptions(KEY, 16))
                desc = get_desc(f"{url}?encryption=AES")
                self.assertEqual(desc["encryption"].key, b"")
                self.assertEqual(desc["password"], "foo")
                self.assertFalse(get_desc(url).get("encryption"))
                for query in ("encryption=", "encryption=AES-CTR", "keydata=weak", "encryption=no&keydata=" + KEY.hex()):
                    with self.subTest(query=query), self.assertRaises(InitExit):
                        get_desc(f"{url}?{query}")
                with self.assertRaises(InitException):
                    get_desc(f"{url}?encryption=AES", "--attach-urls=strict")

    def test_redact_key(self) -> None:
        for value, expected in (
            ("tcp://host/", "tcp://host/"),
            ("tcp://host/?keydata=abc&padding=1", "tcp://host/?keydata=***&padding=1"),
            ("tcp://host/?encryption-keydata=abc#frag", "tcp://host/?encryption-keydata=***#frag"),
            ("--bind-tcp=host:1,keydata=abc,auth=none", "--bind-tcp=host:1,keydata=***,auth=none"),
        ):
            self.assertEqual(redact_key(value), expected)

    def connect(self, **desc):
        conn = SimpleNamespace(secure_channel=None)
        with patch.object(connect, "do_connect_to", return_value=conn) as do_connect_to:
            try:
                self.assertIs(connect.connect_to({"type": "tcp"} | desc), conn)
            except InitExit:
                do_connect_to.assert_not_called()
                raise
        return conn.secure_channel

    def test_connect(self) -> None:
        self.assertIsNone(self.connect())
        for desc in (
            {"encryption": EncryptionOptions(KEY, 0)},
            {"encryption": "AES", "keydata": KEY.hex()},
            {"encryption": "AES", "password": "foo"},
        ):
            channel = self.connect(**desc)
            self.assertTrue(channel.initiator)
            self.assertFalse(channel.established)
        os.environ["XPRA_PASSWORD"] = "foo"
        self.assertIsNotNone(self.connect(encryption="AES"))

    def test_connect_errors(self) -> None:
        for desc, status in (
            ({"encryption": "AES"}, ExitCode.PASSWORD_REQUIRED),
            ({"encryption": "other", "password": "foo"}, ExitCode.ENCRYPTION),
            ({"encryption": "AES", "keydata": "weak", "password": "foo"}, ExitCode.ENCRYPTION),
            ({"encryption": "AES", "password": "foo", "type": "quic"}, ExitCode.ENCRYPTION),
        ):
            with self.subTest(desc=desc), self.assertRaises(InitExit) as cm:
                self.connect(**desc)
            self.assertEqual(cm.exception.status, status)

    def test_prompt(self) -> None:
        no_key = EncryptionOptions(b"", 0)
        challenge, dialogs = Mock(), Mock()
        challenge.do_process_challenge_prompt.return_value = "text"
        dialogs.do_process_challenge_prompt.return_value = "gui"

        def prompt(desc: dict, **subsystems) -> str:
            clients.prompt_encryption_password(SimpleNamespace(get_subsystem=subsystems.get), desc)
            return desc.get("password", "")

        self.assertEqual(prompt({"encryption": no_key}, challenge=challenge), "text")
        self.assertEqual(prompt({"encryption": no_key}, challenge=challenge, dialogs=dialogs), "gui")
        challenge.reset_mock()
        dialogs.reset_mock()
        # no need to ask:
        self.assertEqual(prompt({}, challenge=challenge, dialogs=dialogs), "")
        self.assertEqual(prompt({"encryption": EncryptionOptions(KEY, 0)}, challenge=challenge, dialogs=dialogs), "")
        self.assertEqual(prompt({"encryption": no_key, "password": "foo"}, challenge=challenge, dialogs=dialogs), "foo")
        with patch.dict(os.environ, {"XPRA_PASSWORD": "foo"}):
            self.assertEqual(prompt({"encryption": no_key}, challenge=challenge, dialogs=dialogs), "")
        challenge.do_process_challenge_prompt.assert_not_called()
        dialogs.do_process_challenge_prompt.assert_not_called()
        # cancelled, or no way of asking:
        dialogs.do_process_challenge_prompt.return_value = None
        for subsystems in ({"challenge": challenge, "dialogs": dialogs}, {}):
            with self.assertRaises(InitExit) as cm:
                prompt({"encryption": no_key}, **subsystems)
            self.assertEqual(cm.exception.status, ExitCode.PASSWORD_REQUIRED)

    def test_ssl_upgrade(self) -> None:
        client = Mock()
        upgrade = SSLUpgrade(client)
        client._protocol.secure_channel = None
        self.assertEqual(upgrade.get_caps(), {"ssl-upgrade": True})
        client._protocol.secure_channel = Mock()
        self.assertEqual(upgrade.get_caps(), {})
        upgrade._process_ssl_upgrade(Packet("ssl-upgrade", {}))
        client.warn_and_quit.assert_called_once()
        client._protocol.steal_connection.assert_not_called()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
