#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

from xpra.util import redact_uri


class ConnectionURIRedactionTest(unittest.TestCase):

    def test_redact_uri(self):
        self.assertEqual(redact_uri("ssh://alice:secret@host/10?token=other"),
                         "ssh://alice:***@host/10?<redacted>")
        self.assertEqual(redact_uri("ssh://host/10"), "ssh://host/10")

    def test_socket_endpoint(self):
        from xpra.scripts.main import connect_to
        with tempfile.TemporaryDirectory() as tmpdir:
            sockpath = os.path.join(tmpdir, "socket")
            server = socket.socket(socket.AF_UNIX)
            self.addCleanup(server.close)
            server.bind(sockpath)
            server.listen(1)
            conn = connect_to({
                "type": "socket",
                "display_name": f"socket://alice:secret@{sockpath}",
                "socket_path": sockpath,
            })
            self.addCleanup(conn.close)
            self.assertEqual(conn.get_info()["endpoint"], f"socket://alice:***@{sockpath}")

    def test_ssh_failure_log(self):
        from xpra.net.ssh import exec_client
        conn = exec_client.connect_to({
            "display_name": "ssh://alice:secret@fixture/10",
            "full_ssh": [sys.executable, "-c", "raise SystemExit(255)"],
            "remote_xpra": ["xpra"],
            "proxy_command": ["_proxy"],
            "display_as_args": [],
            "host": "fixture",
            "env": os.environ.copy(),
        }, ssh_fail_cb=lambda _: None)
        self.addCleanup(conn.close)
        conn.process[0].wait(timeout=5)
        with patch.object(exec_client, "log") as log:
            self.assertRaises(exec_client.ConnectionClosedException, conn.read, 1)
        log.error.assert_any_call(" for server: ssh://alice:***@fixture/10")
        self.assertNotIn("secret", str(log.mock_calls))


if __name__ == "__main__":
    unittest.main()
