#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from xpra.net.http.http_handler import HTTPRequestHandler, directory_location
from xpra.net.quic.http import HttpRequestHandler


class HTTPDirectoryRedirectTest(unittest.TestCase):

    def test_location(self):
        cases = {
            "/js": "/js/",
            "/js?x=1&y=2": "/js/?x=1&y=2",
            "/js%20x": "/js%20x/",
            "/js#top": "/js/",
            "//example.com/js": "/example.com/js/",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(directory_location(url), expected)

    def test_http_redirect(self):
        with tempfile.TemporaryDirectory() as root:
            os.mkdir(os.path.join(root, "subdir"))
            handler = HTTPRequestHandler.__new__(HTTPRequestHandler)
            handler.path = "/subdir?x=1"
            handler.web_root = root
            handler.script_paths = {}
            handler.send_response = MagicMock()
            handler.send_header = MagicMock()
            handler.end_headers = MagicMock()
            self.assertIsNone(handler.send_head())
            handler.send_response.assert_called_once_with(301)
            handler.send_header.assert_called_once_with("Location", "/subdir/?x=1")

    def test_quic_redirect(self):
        with tempfile.TemporaryDirectory() as root:
            os.mkdir(os.path.join(root, "subdir"))
            handler = HttpRequestHandler.__new__(HttpRequestHandler)
            handler.xpra_server = SimpleNamespace(_www_dir=root, _http_headers_dirs=[])
            handler.send_http3_response = MagicMock()
            handler.handle_get_request("/subdir")
            args, _ = handler.send_http3_response.call_args
            self.assertEqual(args[0], 301)
            self.assertEqual(args[1]["Location"], "/subdir/")


if __name__ == "__main__":
    unittest.main()
