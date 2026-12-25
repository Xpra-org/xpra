#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import MagicMock, patch

from xpra.net import upnp


class UPnPTest(unittest.TestCase):

    def test_delete_service(self) -> None:
        action = MagicMock()
        action.name = "DeletePortMapping"
        for actions, errors in (((action, ), 0), ((), 2)):
            service = MagicMock()
            service.get_actions.return_value = actions
            with patch.object(upnp, "log") as log:
                upnp.delete_service(service, "TCP", "tcp", 10000, "1.2.3.4", 10001, "")
            self.assertEqual(log.error.call_count, errors)
        action.assert_called_once_with(NewRemoteHost="", NewExternalPort=10001, NewProtocol="TCP")


def main():
    unittest.main()


if __name__ == '__main__':
    main()
