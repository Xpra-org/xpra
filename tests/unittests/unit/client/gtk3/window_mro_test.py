#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
The gtk3 `ClientWindow` class is assembled from `GTKClientWindowBase` followed by the feature mixins,
so `GTKClientWindowBase` and all of its own base classes come first in the MRO:
a method they define hides the mixin's implementation of the same name.
ie: a `set_workspace` stub in `ClientWindowBase` meant that the workspace metadata was always ignored (#5207)
"""

import unittest

from unit.process_test_util import DisplayContext

# these methods are called on every base class explicitly by `ClientWindow`:
DELEGATED = (
    "init_window", "cleanup", "get_info",
    "get_window_event_mask", "init_widget_events", "set_icon",
    "get_map_client_properties", "get_configure_client_properties",
)


class WindowMROTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(DisplayContext())

    def test_mixin_methods_not_hidden(self) -> None:
        from xpra.client.gtk3.window.window import ClientWindow, WINDOW_BASES
        mro = ClientWindow.__mro__
        gtk_base = WINDOW_BASES[0]
        # `GTKClientWindowBase` and everything it inherits from:
        base_classes = set(gtk_base.__mro__) - {object}
        hidden = []
        for mixin in WINDOW_BASES[1:]:
            for name, value in mixin.__dict__.items():
                if name.startswith("__") or name in DELEGATED or not callable(value):
                    continue
                owner = next(c for c in mro if name in c.__dict__)
                if owner in base_classes:
                    hidden.append(f"{mixin.__name__}.{name} is hidden by {owner.__module__}.{owner.__name__}")
        assert not hidden, "mixin methods hidden by the base window class:\n" + "\n".join(hidden)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
