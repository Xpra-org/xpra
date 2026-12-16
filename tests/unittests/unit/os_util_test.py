#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011-2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from xpra import os_util

from xpra.os_util import (
    strtobytes, bytestostr, memoryview_to_bytes, hexstr,
    OSEnvContext,
    POSIX,
    is_main_thread,
    getuid, getgid, get_shell_for_uid, get_username_for_uid, get_home_for_uid,
    get_hex_uuid, get_int_uuid, get_user_uuid,
    is_Ubuntu, is_Debian, is_Raspbian, is_Fedora, is_Arch, is_CentOS, is_RedHat, is_WSL,
    is_unity, is_gnome, is_kde,
    livefds,
    )


@unittest.skipUnless(hasattr(os, "statvfs"), "statvfs is required")
class TestIsWritable(unittest.TestCase):

    def test_read_only_filesystem(self):
        file_stat = SimpleNamespace(st_uid=1000, st_gid=100, st_mode=stat.S_IWUSR | stat.S_IWGRP)
        with patch.object(os_util, "getuid", return_value=1000):
            with patch.object(os_util, "os", wraps=os) as filesystem:
                filesystem.W_OK = os.W_OK
                filesystem.ST_RDONLY = os.ST_RDONLY
                filesystem.access.return_value = True
                filesystem.stat.return_value = file_stat
                filesystem.statvfs.return_value = SimpleNamespace(f_flag=os.ST_RDONLY)
                for uid, gid in ((0, 0), (1000, 100), (2000, 100)):
                    with self.subTest(uid=uid, gid=gid):
                        self.assertFalse(os_util.is_writable("/read-only", uid, gid))

    def test_writable_filesystem(self):
        with tempfile.TemporaryDirectory() as path:
            os.chmod(path, 0o770)
            uid, gid = os.getuid(), os.getgid()
            self.assertTrue(os_util.is_writable(path, uid, gid))
            self.assertTrue(os_util.is_writable(path, 0, 0))
            self.assertTrue(os_util.is_writable(path, uid + 1, gid))
            self.assertFalse(os_util.is_writable(path, uid + 1, gid + 1))
            os.chmod(path, 0o550)
            self.assertFalse(os_util.is_writable(path, uid + 1, gid))

    def test_statvfs_failure(self):
        with tempfile.TemporaryDirectory() as path:
            with patch.object(os_util.os, "statvfs", side_effect=OSError("statvfs failed")):
                self.assertTrue(os_util.is_writable(path, os.getuid(), os.getgid()))
                self.assertFalse(os_util.is_writable(path, os.getuid() + 1, os.getgid() + 1))

    def test_statvfs_unavailable(self):
        with tempfile.TemporaryDirectory() as path:
            with patch.object(os_util, "os", wraps=os) as platform_os:
                del platform_os.statvfs
                platform_os.W_OK = os.W_OK
                self.assertTrue(os_util.is_writable(path, os.getuid(), os.getgid()))
                self.assertFalse(os_util.is_writable(path, os.getuid() + 1, os.getgid() + 1))


class TestOSUtil(unittest.TestCase):

    def check(self, str_value):
        b = strtobytes(str_value)
        assert b
        s = bytestostr(b)
        assert s
        assert s==str_value
        if not memoryview:
            return
        mv = memoryview(b)
        mvb = memoryview_to_bytes(mv)
        mvs = bytestostr(mvb)
        assert mvs==str_value

    def test_livefds(self):
        assert len(livefds())>=2

    def test_distribution_variant(self):
        is_Ubuntu()
        is_Debian()
        is_Raspbian()
        is_Fedora()
        is_Arch()
        is_CentOS()
        is_RedHat()
        is_WSL()

    def test_de(self):
        is_unity()
        is_gnome()
        is_kde()

    def test_uuid(self):
        assert len(get_hex_uuid())==32
        assert isinstance(get_int_uuid(), int)
        assert get_int_uuid()!=0
        assert get_user_uuid()!=0

    def test_machine_id(self):
        # Known vector from systemd-id128 show --app-specific.
        for mid, expected in {
            "0123456789abcdef0123456789abcdef": "313a71de4ee24beba8b5549f58dc47e5",
            "": "",
        }.items():
            with patch.object(os_util, "load_machine_id", return_value=mid):
                self.assertEqual(os_util.get_machine_id(), expected)
        # Decimal machine IDs on Windows can have an odd number of digits.
        with patch.object(os_util, "load_machine_id", return_value="123"):
            mid = os_util.get_machine_id()
            self.assertEqual(len(mid), 32)
            self.assertNotIn("123", mid)

    def test_posix_wrappers(self):
        if not POSIX:
            return
        assert isinstance(getuid(), int)
        assert isinstance(getgid(), int)
        def isstr(v):
            assert v
            assert isinstance(v, str)
        isstr(get_shell_for_uid(getuid()))
        isstr(get_username_for_uid(getuid()))
        isstr(get_home_for_uid(getuid()))
        assert not get_shell_for_uid(999999999)


    def test_memoryview_to_bytes(self):
        assert memoryview_to_bytes(b"bar")==b"bar"
        assert memoryview_to_bytes(memoryview(b"foo"))==b"foo"
        assert memoryview_to_bytes(bytearray(b"foo"))==b"foo"
        assert memoryview_to_bytes(u"foo")==b"foo"
        # ie: the pixels of `GDICapture` images, NUL bytes included:
        from ctypes import c_char
        buf = (c_char * 4)()
        buf.raw = b"a\0\0b"
        assert memoryview_to_bytes(buf)==b"a\0\0b"

    def test_hexstr(self):
        assert hexstr("01")=="3031"

    def test_bytes(self):
        assert strtobytes(b"hello")==b"hello"

    def test_strs(self):
        assert bytestostr(u"foo")==u"foo"
        for l in (1, 16, 255):
            zeroes  = chr(0)*l
            ones    = chr(1)*l
            ff      = chr(255)*l
            fe      = chr(254)*l
            self.check(zeroes)
            self.check(ones)
            self.check(ff)
            self.check(fe)

    def test_env_context(self):
        import os
        env = os.environ.copy()
        with OSEnvContext():
            os.environ["foo"] = "bar"
        assert os.environ.get("foo")!="bar"
        assert os.environ==env

    def test_is_main_thread(self):
        assert is_main_thread()
        result = []
        def notmainthread():
            result.append(is_main_thread())
        from threading import Thread
        t = Thread(target=notmainthread)
        t.start()
        t.join()
        assert len(result)==1
        assert result[0] is False


def main():
    unittest.main()

if __name__ == '__main__':
    main()
