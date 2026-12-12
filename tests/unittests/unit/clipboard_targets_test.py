#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.clipboard.clipboard_core import must_discard


class TestClipboardTargets(unittest.TestCase):

    def test_must_discard_serialized(self):
        for target in (
            "application/x-java-serialized-object; class=java.lang.String",
            "application/x-java-jvm-local-objectref; class=javax.swing.JComponent",
            "application/x-java-remote-object",
            "JAVA_DATAFLAVOR:application/x-java-jvm-local-objectref; class=java.lang.Object",
            "WindowsForms10PersistentObject",
            "System.Drawing.Bitmap",
            "Embed Source",
            "Object Descriptor",
            "application/x-qabstractitemmodeldatalist",
            "application/x-python-pickle",
            "application/vnd.php.serialized",
            "application/x-ruby-marshal",
            "application/x-perl-storable",
        ):
            with self.subTest(target=target):
                self.assertTrue(must_discard(target))
        for target in ("text/plain", "text/html", "image/png", "text/uri-list", "Native Text"):
            with self.subTest(target=target):
                self.assertFalse(must_discard(target))


if __name__ == "__main__":
    unittest.main()
