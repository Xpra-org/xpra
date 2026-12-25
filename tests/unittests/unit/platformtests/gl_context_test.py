#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import patch

from xpra.platform.gl_context import NOGLContext


class NOGLContextTest(unittest.TestCase):

    def test_import_error(self):
        # the reason must not be lost, `xpra opengl` shows it to the user:
        with patch("xpra.platform.import_module", side_effect=ImportError("cannot import name 'test'")):
            with self.assertRaisesRegex(ImportError, "cannot import name 'test'"):
                NOGLContext()

    def test_no_import_error(self):
        with patch("xpra.platform.import_module"):
            with self.assertRaisesRegex(NotImplementedError, "no OpenGL context"):
                NOGLContext()


def main():
    unittest.main()


if __name__ == '__main__':
    main()
