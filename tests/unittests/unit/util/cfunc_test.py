#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from ctypes import ArgumentError, CFUNCTYPE, c_char_p, c_int, c_long

from xpra.util.cfunc import makefunc


def new_function():
    return CFUNCTYPE(c_int, c_int)(abs)


class CFuncTest(unittest.TestCase):

    def test_signature(self):
        func = new_function()
        self.assertIs(makefunc(func, [c_long], c_long), func)
        self.assertEqual(tuple(func.argtypes), (c_long, ))
        self.assertIs(func.restype, c_long)
        self.assertEqual(func(-1), 1)
        with self.assertRaises(ArgumentError):
            func("1")

    def test_mistakes(self):
        func = new_function()
        for args in (
            ([c_int], ),            # no `restype`
            (c_int, [c_int]),       # wrong order
            (c_char_p, c_int),      # not a list
            (None, c_int),          # not declared
            (["c_int"], c_int),     # not a type
        ):
            with self.subTest(args=args), self.assertRaises(TypeError):
                makefunc(func, *args)
        with self.assertRaises(TypeError):
            makefunc(func, argtyps=[c_int], restype=c_int)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
