#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.os_util import (
    POSIX,
    getuid, getgid, get_shell_for_uid, get_username_for_uid, get_home_for_uid,
    get_hex_uuid, get_int_uuid, get_user_uuid, valid_uuid, MAX_UUID_LENGTH,
)
from xpra.util.env import OSEnvContext
from xpra.util.thread import is_main_thread
from xpra.util.io import livefds
from xpra.util import system
from xpra.util.system import (
    is_Ubuntu, is_Debian, is_unity,
    is_gnome, is_kde, is_WSL,
    is_Arch,
)
from xpra.util.str_fn import strtobytes, bytestostr, hexstr, memoryview_to_bytes


class TestOSUtil(unittest.TestCase):

    def test_is_systemd_pid1(self):
        from unittest.mock import patch

        with patch.object(system, "POSIX", False), patch.object(system.os.path, "isdir") as isdir:
            self.assertFalse(system.is_systemd_pid1())
            isdir.assert_not_called()

        with patch.object(system, "POSIX", True), \
             patch.object(system.os.path, "isdir", return_value=True) as isdir, \
             patch.object(system, "load_binary_file") as load_binary_file:
            self.assertTrue(system.is_systemd_pid1())
            isdir.assert_called_once_with("/run/systemd/system")
            load_binary_file.assert_not_called()

        for cmdline, expected in ((b"/sbin/init\0", False), (b"/lib/systemd/systemd\0", True)):
            with self.subTest(cmdline=cmdline), patch.object(system, "POSIX", True), \
                 patch.object(system.os.path, "isdir", return_value=False), \
                 patch.object(system, "load_binary_file", return_value=cmdline):
                self.assertEqual(system.is_systemd_pid1(), expected)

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
        is_Arch()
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
        from unittest.mock import patch
        from xpra import os_util
        # `systemd-id128 show --app-specific=4f639b2d39e4474ca0439c8176e8f0f0 0123456789abcdef0123456789abcdef`:
        for mid, expected in {
            "0123456789abcdef0123456789abcdef": "313a71de4ee24beba8b5549f58dc47e5",
            "": "",
        }.items():
            with patch.object(os_util, "load_machine_id", return_value=mid):
                assert os_util.get_machine_id() == expected
        # non-hex values (ie: `uuid.getnode()` on MS Windows) also give a different id:
        with patch.object(os_util, "load_machine_id", return_value="123"):
            mid = os_util.get_machine_id()
            assert len(mid) == 32 and "123" not in mid
        if raw := os_util.load_machine_id():
            assert raw not in os_util.get_machine_id()

    def test_valid_uuid(self):
        # what our own clients and the html5 / rust clients may send:
        for uuid in (get_hex_uuid(), get_user_uuid(), "a"*64, "a"*232, "0", "my-laptop", "my_laptop", "v1.2"):
            assert valid_uuid(uuid), f"{uuid!r} should be valid"
        for uuid in (
            "",                             # no uuid at all
            "a"*(MAX_UUID_LENGTH+1),        # too long
            "agent", "agent.default",       # reserved for the ssh agent control symlinks
            ".", "..", "...",               # `get_ssh_agent_path` rejects these,
            ".hidden",                      # and any other dotfile,
            "foo..bar",                     # and anything that could traverse
            "../../etc/passwd",
            "foo/bar", "foo\\bar",          # path separators
            "~root", "foo:bar", "foo bar",
            "foo\nbar", "foo\0bar",
        ):
            assert not valid_uuid(uuid), f"{uuid!r} should be rejected"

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
