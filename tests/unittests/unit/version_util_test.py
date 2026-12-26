#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import xpra
from xpra.os_util import POSIX
from xpra.net.common import FULL_INFO
from xpra.util.version import (
    version_compat_check, protocol_compat_check, min_version_check, remote_compat_check,
    get_host_info, get_version_info, get_platform_info,
)


class TestVersionUtilModule(unittest.TestCase):

    def test_version_compat_check_invalid(self):
        from xpra import __version__
        self.assertIsNone(version_compat_check(__version__))
        self.assertIsNotNone(version_compat_check("0.1"))

    def test_protocol_compat_check(self):
        from xpra import __version_info__
        from xpra.net.common import BACKWARDS_COMPATIBLE, MIN_PROTOCOL_VERSION
        # we are always compatible with ourselves:
        self.assertFalse(protocol_compat_check(__version_info__))
        # we must satisfy the minimum version we expose to our peers:
        self.assertFalse(protocol_compat_check(MIN_PROTOCOL_VERSION))
        # peers that don't expose a minimum `protocol-version` are older than v7,
        # so we always satisfy it:
        for missing in ("", ()):
            self.assertFalse(protocol_compat_check(missing))
        # a peer that only accepts v8 or later:
        self.assertTrue(protocol_compat_check((8, 0)))
        self.assertEqual(MIN_PROTOCOL_VERSION, (5, 1) if BACKWARDS_COMPATIBLE else (7, 0))
        # we must honour the minimum version required by the remote end,
        # which is never truncated:
        newer = __version_info__[:-1] + (__version_info__[-1] + 1, )
        self.assertTrue(protocol_compat_check(newer))
        self.assertTrue(protocol_compat_check(tuple(__version_info__) + (1, )))
        # invalid versions are rejected rather than causing errors:
        self.assertTrue(protocol_compat_check("%i.%ibeta" % __version_info__[:2]))

    def test_remote_compat_check(self):
        from xpra import __version__, __version_info__
        from xpra.net.common import MIN_PROTOCOL_VERSION
        # the version string is ignored when the `protocol-version` is accepted, ie: go-xpra:
        for version in ("0.3", "", "invalid"):
            self.assertFalse(remote_compat_check(version, MIN_PROTOCOL_VERSION))
            self.assertFalse(remote_compat_check(version, (5, 1)))
        # but the `protocol-version` must still be satisfied:
        newer = __version_info__[:-1] + (__version_info__[-1] + 1, )
        self.assertTrue(remote_compat_check(__version__, newer))
        self.assertTrue(remote_compat_check("0.3", newer))
        # peers that don't expose a `protocol-version` are validated using their version string:
        for missing in ("", ()):
            self.assertFalse(remote_compat_check(__version__, missing))
            self.assertTrue(remote_compat_check("0.3", missing))
            self.assertTrue(remote_compat_check("", missing))

    def test_min_version_check(self):
        for version in ("8.0", "8.0.1", "8.1", "9", "8"):
            self.assertFalse(min_version_check(version, (8, 0)), f"{version!r} should satisfy 8.0")
        for version in ("7.0", "7.9.9", "7", "", "invalid", "8.0beta"):
            self.assertTrue(min_version_check(version, (8, 0)), f"{version!r} should not satisfy 8.0")

    def test_get_host_info(self):
        attrs = []
        if POSIX and FULL_INFO:
            attrs += ["uid", "gid"]
        for x in attrs:
            self.assertTrue(x in get_host_info(), "%s not found in host info" % x)

    def test_get_version_info(self):
        for x in ("version", "revision"):
            self.assertTrue(x in get_version_info(), "%s not found in version info" % x)

    def test_build_library_versions(self):
        from xpra.util.version import get_build_info

        build_info = SimpleNamespace(build={"date": "2026-10-21"},
                                     libs={"libc": "2.42", "x264": "0.165.x", "gtk+-3.0": "3.24.51"})
        with patch.dict(sys.modules, {"xpra.build_info": build_info}), patch.object(xpra, "build_info", build_info, create=True):
            self.assertEqual(get_build_info(2)["lib"],
                             {"libc": (2, 42), "x264": (0, 165, "x"), "gtk+-3.0": (3, 24, 51)})
            self.assertNotIn("lib", get_build_info(1))

    def test_get_platform_info(self):
        for x in ("release", "name"):
            self.assertTrue(x in get_platform_info(), "%s not found in platform info" % x)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
