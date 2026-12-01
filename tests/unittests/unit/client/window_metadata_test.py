#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# This file is released under the GNU GPL v2, or, at your option, any later version.

import unittest
from types import SimpleNamespace

from xpra.client.gui.fake_client import FakeWindowHost
from xpra.client.gui.window_base import ClientWindowBase
from xpra.util.objects import typedict


class WindowMetadataTest(unittest.TestCase):

    @staticmethod
    def make_window():
        window = object.__new__(ClientWindowBase)
        window.content_types = ()
        window._backing = SimpleNamespace(content_types=())
        window._metadata = typedict()
        return window

    def test_x11_property_denylist(self):
        window = self.make_window()
        props = []
        window.set_x11_property = lambda *args: props.append(args)
        for name in ("_MY_APP_PROPERTY", "_NET_WM_STATE", "_KDE_NET_WM_BLUR_BEHIND_REGION", "WM_COMMAND", "BAD\x1b"):
            window.set_metadata(typedict({"x11-property": (name, "latin1", 8, "value")}))
        self.assertEqual(props, [("_MY_APP_PROPERTY", "latin1", "value")])

    def test_content_types_update_window_and_backing(self):
        window = self.make_window()
        window.set_metadata(typedict({"content-types": ("browser", "video")}))
        self.assertEqual(window.content_types, ("browser", "video"))
        self.assertEqual(window._backing.content_types, ("browser", "video"))

    def test_content_types_take_precedence_over_legacy_value(self):
        window = self.make_window()
        window.set_metadata(typedict({
            "content-types": ("text",),
            "content-type": "browser+video",
        }))
        self.assertEqual(window.content_types, ("text",))

    def test_legacy_content_type_is_compatibility_only(self):
        window = self.make_window()
        window.set_metadata(typedict({"content-type": "browser+video"}))
        expected = ()
        self.assertEqual(window.content_types, expected)

    def test_legacy_metadata_is_normalized_or_ignored(self):
        window = self.make_window()
        window.is_readonly = lambda: False
        window._size = (100, 100)
        window.update_metadata(typedict({"content-type": "text"}))
        expected = {}
        self.assertEqual(window._metadata, expected)

    def test_readonly_fixes_the_size(self):
        for readonly in (False, True):
            with self.subTest(readonly=readonly):
                window = self.make_window()
                window.is_readonly = lambda ro=readonly: ro
                window._size = (100, 50)
                window.set_metadata = lambda _metadata: None
                window.update_metadata(typedict({}))
                self.assertEqual("size-constraints" in window._metadata, readonly)

    def test_fake_window_host_accepts_typedict_metadata(self):
        # `test_gl_client_window` passes a `typedict`, which a `dict` annotation rejects once compiled with Cython:
        metadata = typedict({"title": "test"})
        args = FakeWindowHost().make_window(lambda *args: args, 1, (0, 0, 10, 10), metadata)
        self.assertIn(metadata, args)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
