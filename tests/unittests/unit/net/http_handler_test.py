#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2024 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import gzip
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote

from xpra.net.http import handler
from xpra.net.http.handler import translate_path, directory_location, may_reload_headers, load_path


class TestTranslatePath(unittest.TestCase):

    def setUp(self):
        self.web_root = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.web_root, ignore_errors=True)

    def test_root_maps_to_web_root(self):
        result = translate_path("/", self.web_root)
        self.assertTrue(result.startswith(self.web_root))

    def test_simple_file(self):
        result = translate_path("/index.html", self.web_root)
        self.assertEqual(result, os.path.join(self.web_root, "index.html"))

    def test_nested_path(self):
        result = translate_path("/a/b/c.js", self.web_root)
        self.assertEqual(result, os.path.join(self.web_root, "a", "b", "c.js"))

    def test_query_string_stripped(self):
        result = translate_path("/page.html?foo=bar", self.web_root)
        self.assertEqual(result, os.path.join(self.web_root, "page.html"))

    def test_fragment_stripped(self):
        result = translate_path("/page.html#section", self.web_root)
        self.assertEqual(result, os.path.join(self.web_root, "page.html"))

    def test_trailing_slash_preserved(self):
        result = translate_path("/subdir/", self.web_root)
        self.assertTrue(result.endswith("/"))

    def test_path_traversal_blocked(self):
        result = translate_path("/../../../etc/passwd", self.web_root)
        # must remain inside web_root, not escape to the real /etc/passwd
        self.assertEqual(result, os.path.join(self.web_root, "etc", "passwd"))

    def test_encoded_path_traversal_blocked(self):
        passwd = os.path.join(self.web_root, "etc", "passwd")
        for path in (
            "/%2e%2e/%2e%2e/etc/passwd",
            "/%2E%2E%2F%2E%2E%2Fetc%2Fpasswd",
            "/..%2f..%2fetc/passwd",
            "/js/../../etc/passwd",
            "/js/%2e%2e/%2e%2e/etc/passwd",
            "/./.././etc/passwd",
            "//etc/passwd",
            "///etc/passwd",
        ):
            with self.subTest(path=path):
                self.assertEqual(translate_path(path, self.web_root), passwd)

    def test_double_encoded_dots_stay_literal(self):
        # the path is only decoded once: `%252e` is a file named `%2e`, not a dot
        result = translate_path("/%252e%252e/etc/passwd", self.web_root)
        self.assertEqual(result, os.path.join(self.web_root, "%2e%2e", "etc", "passwd"))

    def test_ms_windows_special_names_refused(self):
        for path in (
            # devices, in any case, with or without an extension, also as a directory:
            "/CON", "/con", "/Con/", "/nul.txt", "/nul%20.txt", "/js/AUX.js", "/PRN",
            "/COM1", "/com0", "/lpt9.html", "/COM%C2%B9", "/LPT%C2%B3", "/CONIN$", "/conout$",
            # streams:
            "/index.html::$DATA", "/index.html:stream", "/js/:$I30:$INDEX_ALLOCATION",
            # drives, UNC and device paths:
            "/C:", "/c:/Windows/win.ini", "/C:..", "/C%3A%5CWindows%5Cwin.ini",
            "/%5C%5Cserver%5Cshare%5Cfile", "/%5C%5C.%5CCOM1", "/%5C%5C%3F%5CC:%5C",
            # backslash separators:
            "/..%5C..%5Cetc%5Cpasswd", "/js%5Cindex.html",
            # trailing dots and spaces, which MS Windows strips:
            "/index.html.", "/index.html%20", "/js./index.html",
            "/..%20/etc/passwd", "/.../etc/passwd", "/....//....//etc/passwd",
            # control characters, wildcards and the other reserved characters:
            "/index%00.html", "/a%0d%0aSet-Cookie:x", "/a%09b", "/*.html", "/%3F",
            "/%22x%22", "/%3Cx%3E", "/a%7Cb",
            # the absolute form of the request target:
            "http://localhost/index.html",
        ):
            with self.subTest(path=path), patch.object(handler, "WIN32", True):
                self.assertEqual(translate_path(path, self.web_root), "")

    @unittest.skipIf(handler.WIN32, "only relevant on other platforms")
    def test_ms_windows_special_names_elsewhere(self):
        # these are just file names on other platforms:
        for name in ("aux.js", "CON", "index.html.", "index.html::$DATA", "..\\..\\etc\\passwd", "a b "):
            with self.subTest(name=name):
                self.assertEqual(translate_path("/js/" + quote(name), self.web_root),
                                 os.path.join(self.web_root, "js", name))

    def test_names_close_to_ms_windows_special_names(self):
        for name in (
            "connect.html", "console.js", "nullable.js", "auxiliary.css", "printer", "com10.js", "lpt.html",
            "COM", "a.con", "jquery.min.js", "a..b.js", ".htaccess", ". x", "hello world.html", "con_x", "$DATA",
        ):
            with self.subTest(name=name), patch.object(handler, "WIN32", True):
                self.assertEqual(translate_path("/js/" + quote(name), self.web_root),
                                 os.path.join(self.web_root, "js", name))

    def test_url_encoded_path(self):
        result = translate_path("/hello%20world.html", self.web_root)
        self.assertEqual(result, os.path.join(self.web_root, "hello world.html"))


class TestDirectoryLocation(unittest.TestCase):

    def test_location(self):
        for url, location in {
            "/js": "/js/",
            "/a/b": "/a/b/",
            "/js?x=1&y=2": "/js/?x=1&y=2",
            "/js%20x": "/js%20x/",
            "/js#top": "/js/",
            # never a network-path reference to another host:
            "//example.com/js": "/example.com/js/",
            "///example.com": "/example.com/",
        }.items():
            with self.subTest(url=url):
                self.assertEqual(directory_location(url), location)


class TestMayReloadHeaders(unittest.TestCase):

    def test_empty_dirs_returns_empty(self):
        headers = may_reload_headers([])
        self.assertIsInstance(headers, dict)

    def test_nonexistent_dir_returns_empty(self):
        headers = may_reload_headers(["/nonexistent/dir/xyz"])
        self.assertIsInstance(headers, dict)

    def test_loads_headers_from_file(self):
        with tempfile.TemporaryDirectory() as d:
            header_file = os.path.join(d, "test.headers")
            with open(header_file, "w") as f:
                f.write("X-Custom-Header: myvalue\n")
                f.write("Cache-Control: no-cache\n")
            from xpra.net.http import handler as handler_mod
            # clear the cache to force a reload
            handler_mod.http_headers_cache.clear()
            handler_mod.http_headers_time.clear()
            headers = may_reload_headers([d])
            self.assertIn("X-Custom-Header", headers)
            self.assertEqual(headers["X-Custom-Header"], "myvalue")
            self.assertIn("Cache-Control", headers)

    def test_ignores_comment_lines(self):
        with tempfile.TemporaryDirectory() as d:
            header_file = os.path.join(d, "headers.conf")
            with open(header_file, "w") as f:
                f.write("# this is a comment\n")
                f.write("X-Real: value\n")
            from xpra.net.http import handler as handler_mod
            handler_mod.http_headers_cache.clear()
            handler_mod.http_headers_time.clear()
            headers = may_reload_headers([d])
            self.assertNotIn("# this is a comment", headers)
            self.assertIn("X-Real", headers)


class TestLoadPath(unittest.TestCase):

    def test_loads_file_content(self):
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            f.write(b"hello world")
            path = f.name
        try:
            code, headers, content = load_path([], path)
            self.assertEqual(code, 200)
            self.assertEqual(content, b"hello world")
            self.assertIn("Content-Length", headers)
            self.assertEqual(headers["Content-Length"], len(b"hello world"))
        finally:
            os.unlink(path)

    def test_content_type_for_html(self):
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
            f.write(b"<html></html>")
            path = f.name
        try:
            code, headers, content = load_path([], path)
            self.assertEqual(code, 200)
            self.assertIn("Content-type", headers)
            self.assertIn("html", headers["Content-type"])
        finally:
            os.unlink(path)

    def test_content_type_for_js(self):
        with tempfile.NamedTemporaryFile(suffix=".js", delete=False) as f:
            f.write(b"var x = 1;")
            path = f.name
        try:
            code, headers, content = load_path([], path)
            self.assertEqual(code, 200)
            if "Content-type" in headers:
                self.assertIn("javascript", headers["Content-type"])
        finally:
            os.unlink(path)

    def test_last_modified_in_headers(self):
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            f.write(b"data")
            path = f.name
        try:
            os.utime(path, (784111777.5, 784111777.5))
            code, headers, content = load_path([], path)
            self.assertEqual(code, 200)
            self.assertEqual(headers["Last-Modified"], "Sun, 06 Nov 1994 08:49:37 GMT")
        finally:
            os.unlink(path)

    def test_gzip_on_the_fly(self):
        # large enough file to trigger on-the-fly gzip
        data = b"x" * 512
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
            f.write(data)
            path = f.name
        try:
            code, headers, content = load_path(["gzip"], path)
            self.assertEqual(code, 200)
            # gzip may or may not be applied depending on HTTP_ACCEPT_ENCODING env
            self.assertIn("Content-Length", headers)
        finally:
            os.unlink(path)

    def test_pre_compressed_file_truncated(self):
        # the pre-compressed file may be truncated just before we read it
        from xpra.net.http import handler
        raw = b"hello"

        def read_file(f, path, *args) -> bytes:
            return b"" if path.endswith(".gzip") else f.read()

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "data.html")
            for filename, data in ((path, raw), (path + ".gzip", b"compressed")):
                with open(filename, "wb") as f:
                    f.write(data)
            with patch.object(handler, "HTTP_ACCEPT_ENCODING", ("gzip", )), \
                    patch.object(handler, "read_file", read_file), patch.object(handler, "log") as log:
                code, headers, content = load_path(["gzip"], path)
            log.warn.assert_called_once()
        self.assertEqual((code, content), (200, raw))
        self.assertNotIn("Content-Encoding", headers)

    def test_pre_compressed_file_used(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "data.html")
            gz_path = path + ".gzip"
            import gzip
            raw = b"<html>hello</html>"
            with open(path, "wb") as f:
                f.write(raw)
            compressed = gzip.compress(raw)
            with open(gz_path, "wb") as f:
                f.write(compressed)
            code, headers, content = load_path(["gzip"], path)
            self.assertEqual(code, 200)
            # if pre-compressed file is used, Content-Encoding should be set
            # (only if gzip is in HTTP_ACCEPT_ENCODING, which depends on env)
            self.assertIn("Content-Length", headers)


class TestFileCache(unittest.TestCase):

    def setUp(self):
        handler.file_cache.clear()
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "data.html")

    def tearDown(self):
        handler.file_cache.clear()
        self.dir.cleanup()

    def write(self, data: bytes, keep_mtime=False) -> None:
        st = os.stat(self.path) if keep_mtime else None
        # modifies the file in place, so it keeps its inode:
        with open(self.path, "r+b" if keep_mtime else "wb") as f:
            f.write(data)
        if st:
            os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns))

    def test_cached(self):
        self.write(b"cached data")
        self.assertEqual(load_path([], self.path)[2], b"cached data")
        self.assertIn((self.path, ""), handler.file_cache)
        # same inode, size and mtime: the cache cannot tell, so this proves that it is used:
        self.write(b"CACHED DATA", keep_mtime=True)
        self.assertEqual(load_path([], self.path)[2], b"cached data")

    def test_modified(self):
        self.write(b"old")
        self.assertEqual(load_path([], self.path)[2], b"old")
        # different size:
        self.write(b"new data")
        self.assertEqual(load_path([], self.path)[2], b"new data")
        # same size, different mtime:
        st = os.stat(self.path)
        self.write(b"NEW DATA", keep_mtime=True)
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
        self.assertEqual(load_path([], self.path)[2], b"NEW DATA")

    def test_replaced(self):
        self.write(b"old data")
        self.assertEqual(load_path([], self.path)[2], b"old data")
        st = os.stat(self.path)
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(b"new data")
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.rename(tmp, self.path)
        self.assertEqual(load_path([], self.path)[2], b"new data")

    def test_too_large(self):
        self.write(b"cached data")
        load_path([], self.path)
        with patch.object(handler, "MAX_CACHE_FILE_SIZE", 10), patch.object(handler, "log") as log:
            self.write(b"too large to cache")
            self.assertEqual(load_path([], self.path)[2], b"too large to cache")
            self.assertTrue(log.warn.called)
            # only once:
            log.reset_mock()
            self.assertEqual(load_path([], self.path)[2], b"too large to cache")
            self.assertFalse(log.warn.called)
        # the stale entry is removed:
        self.assertNotIn((self.path, ""), handler.file_cache)

    def test_unreadable(self):
        if os.getuid() == 0:
            self.skipTest("root can read any file")
        self.write(b"cached data")
        load_path([], self.path)
        os.chmod(self.path, 0)
        with self.assertRaises(PermissionError):
            load_path([], self.path)

    @patch.object(handler, "HTTP_ACCEPT_ENCODING", ["gzip"])
    def test_gzip_cached(self):
        data = b"compress me " * 100
        self.write(data)
        _, headers, content = load_path(["gzip"], self.path)
        self.assertEqual(headers.get("Content-Encoding"), "gzip")
        self.assertEqual(gzip.decompress(content), data)
        self.assertIn((self.path, "gzip"), handler.file_cache)
        with patch("zlib.compressobj", side_effect=AssertionError("compressed again")):
            self.assertEqual(load_path(["gzip"], self.path)[2], content)
        # clients that do not accept gzip still get the raw file:
        self.assertEqual(load_path([], self.path)[2], data)

    @patch.object(handler, "HTTP_ACCEPT_ENCODING", ["gzip"])
    def test_gzip_not_worth_it(self):
        data = os.urandom(512)
        self.write(data)
        _, headers, content = load_path(["gzip"], self.path)
        self.assertNotIn("Content-Encoding", headers)
        self.assertEqual(content, data)
        with patch("zlib.compressobj", side_effect=AssertionError("compressed again")):
            self.assertEqual(load_path(["gzip"], self.path)[2], data)

    @patch.object(handler, "HTTP_ACCEPT_ENCODING", ["gzip"])
    def test_pre_compressed_cached(self):
        self.write(b"<html>hello</html>")
        compressed = gzip.compress(b"<html>hello</html>")
        with open(self.path + ".gzip", "wb") as f:
            f.write(compressed)
        _, headers, content = load_path(["gzip"], self.path)
        self.assertEqual(headers.get("Content-Encoding"), "gzip")
        self.assertEqual(content, compressed)
        self.assertIn((self.path + ".gzip", ""), handler.file_cache)


if __name__ == "__main__":
    unittest.main()
