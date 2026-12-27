#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch

from unit.test_util import stubbable


class ICCTest(unittest.TestCase):

    def test_readonly_clients_are_not_used(self):
        from xpra.x11.subsystem import icc

        def source(name: str, readonly: bool) -> Mock:
            return Mock(icc={"data": name.encode()}, effective_readonly=lambda: readonly)

        viewer, writer = source("viewer", True), source("writer", False)
        server = stubbable(icc.ICCServer)(Mock())
        server.set_root_icc_profile = Mock()
        server.reset_icc_profile = Mock()
        with patch.object(icc, "SYNC_ICC", True):
            server.get_sources_by_type = lambda _type: [viewer]
            server.set_icc_profile()
            server.set_root_icc_profile.assert_not_called()
            server.reset_icc_profile.assert_called_once_with()
            server.get_sources_by_type = lambda _type: [viewer, writer]
            server.set_icc_profile()
            server.set_root_icc_profile.assert_called_once_with(b"writer")


def main():
    unittest.main()


if __name__ == '__main__':
    main()
