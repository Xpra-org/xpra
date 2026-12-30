#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
`ctypes` structures accept any attribute, so a misspelled field is silently ignored:
verify that they all use `__slots__`, which makes it an error.
This parses the source code, so that the platform specific modules are checked on every platform.
"""

import ast
import re
import unittest
from ctypes import Structure, c_int
from pathlib import Path

XPRA_DIR = Path(__file__).resolve().parents[4] / "xpra"

BASES = (
    "Structure", "BigEndianStructure", "LittleEndianStructure",
    "Union", "BigEndianUnion", "LittleEndianUnion",
)


def basename(node: ast.AST) -> str:
    """ ie: `Structure` for `Structure` and `ctypes.Structure` """
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def has_slots(node: ast.ClassDef) -> bool:
    return any(
        isinstance(n, ast.Assign) and any(basename(target) == "__slots__" for target in n.targets)
        for n in node.body
    )


def find_structures(sources: dict[str, str]) -> dict[str, bool]:
    """ returns the location of all the structures, and if they use `__slots__` """
    classes: dict[str, ast.ClassDef] = {}
    # the subclasses of the structures are also structures:
    names = set(BASES)
    count = 0
    while len(names) > count:
        count = len(names)
        # parsing is slow, so skip the files which don't have any:
        subclass = re.compile(r"^\s*class \w+\([^)]*\b(%s)\b" % "|".join(names), re.MULTILINE)
        for name, source in sources.items():
            if subclass.search(source):
                for n in ast.walk(ast.parse(source)):
                    if isinstance(n, ast.ClassDef) and any(basename(base) in names for base in n.bases):
                        classes[f"{name}:{n.lineno}: {n.name}"] = n
                        names.add(n.name)
    return {location: has_slots(n) for location, n in classes.items()}


class CtypesStructuresTest(unittest.TestCase):

    def test_all_use_slots(self):
        sources = {}
        for path in sorted(XPRA_DIR.rglob("*.py")):
            sources[str(path.relative_to(XPRA_DIR.parent))] = path.read_text(encoding="utf8")
        structures = find_structures(sources)
        # make sure that we did find the structures:
        self.assertGreater(len(structures), 100)
        missing = [location for location, slots in structures.items() if not slots]
        self.assertEqual(missing, [], "these structures need `__slots__ = ()`:\n" + "\n".join(missing))

    def test_find_structures(self):
        for source, expected in {
            "class A(Structure):\n    _fields_ = ()": [False],
            "class A(ctypes.Union):\n    pass": [False],
            "class A(Structure):\n    __slots__ = ()": [True],
            "def f():\n    class A(Structure):\n        pass": [False],
            "class A(Structure):\n    __slots__ = ()\nclass B(A):\n    pass": [True, False],
            "class B(A):\n    pass\nclass A(Structure):\n    __slots__ = ()": [True, False],
            "class A(\n    Structure,\n):\n    pass": [False],
            "class A(LargeStructure):\n    pass": [],
        }.items():
            with self.subTest(source=source):
                self.assertEqual(list(find_structures({"test": source}).values()), expected)

    def test_misspelled_field(self):
        class Point(Structure):
            __slots__ = ()
            _fields_ = [("x", c_int)]

        class Point3D(Point):
            __slots__ = ()
            _fields_ = [("z", c_int)]

        class NoSlots(Point):
            _fields_ = [("z", c_int)]

        for structure in (Point, Point3D):
            with self.subTest(structure=structure):
                point = structure(x=1)
                point.x = 2
                self.assertEqual(point.x, 2)
                with self.assertRaises(AttributeError):
                    point.X = 3
                with self.assertRaises(AttributeError):
                    structure(X=3)
        # this is why every subclass needs it:
        NoSlots().X = 3


def main():
    unittest.main()


if __name__ == '__main__':
    main()
