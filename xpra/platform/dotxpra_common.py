# This file is part of Xpra.
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import re
import socket

# unix domain socket paths are limited to 107 bytes on Linux, 103 on MacOS and BSD,
# so leave enough room for the socket directory and the display name:
MAX_SOCKET_HOSTNAME = 48


def get_socket_hostname(hostname: str) -> str:
    """
    Convert a hostname into a string which is safe to use in a socket filename.

    Hostnames that are too long or contain unexpected characters are modified,
    and a digest of the full hostname is added: the socket directory may be shared
    between hosts (ie: `~/.xpra` on NFS), so the result must be different for each host.
    """
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", hostname)
    if safe == hostname and len(hostname) <= MAX_SOCKET_HOSTNAME:
        return hostname
    from hashlib import sha256
    digest = sha256(hostname.encode("utf-8", "surrogateescape")).hexdigest()[:8]
    return safe[:MAX_SOCKET_HOSTNAME - len(digest) - 1] + "-" + digest


SOCKET_HOSTNAME = get_socket_hostname(os.environ.get("XPRA_SOCKET_HOSTNAME", socket.gethostname()))
PREFIX = f"{SOCKET_HOSTNAME}-"
