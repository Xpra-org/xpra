# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import socket
from typing import Any

from xpra.net.common import FULL_INFO
from xpra.platform.info import get_name, get_username
from xpra.os_util import get_machine_id, BITS
from xpra.scripts.connection import redact_key
from xpra.client.base.stub import StubClientSubsystem


class ClientInfo(StubClientSubsystem):
    """
    Adds extra information about the client
    """
    __slots__ = ()
    PREFIX = "clientinfo"

    def get_caps(self) -> dict[str, Any]:
        caps: dict[str, Any] = {}
        if FULL_INFO > 1:
            caps |= {
                "python.version": sys.version_info[:3],
                "python.bits": BITS,
                "user": get_username(),
                "name": get_name(),
                "argv": tuple(redact_key(arg) for arg in sys.argv),
            }
            try:
                caps["hostname"] = socket.gethostname()
            except OSError:
                pass
            vi = self.client.get_version_info()
            caps["build"] = vi
        if mid := get_machine_id():
            caps["machine_id"] = mid
        return caps

    def get_info(self) -> dict[str, Any]:
        return self.get_caps()
