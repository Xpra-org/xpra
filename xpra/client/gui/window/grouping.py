# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# toolkit agnostic window grouping helpers, shared by the client backends

import os
from collections.abc import Iterable

from xpra.util.str_fn import csv

WINDOW_GROUPING = os.environ.get("XPRA_WINDOW_GROUPING", "group-leader-xid,class-instance,pid,command").split(",")


def get_group_ref(metadata: dict) -> str:
    # ie: refs="group-leader-xid" or "pid.class-instance"
    for ref_str in WINDOW_GROUPING:
        refs = ref_str.split(".")
        # ie: ["pid", "class-instance"]
        if not all(ref in metadata for ref in refs):
            continue
        group_refs = []
        for ref in refs:
            value = metadata[ref]
            if isinstance(value, Iterable) and not isinstance(value, (str, bytes)):
                value = csv(value)
            group_refs.append(f"{ref}:{value}")
        # ie: "pid:10,class-instance:foo, Foo"
        return ",".join(group_refs)
    return ""
