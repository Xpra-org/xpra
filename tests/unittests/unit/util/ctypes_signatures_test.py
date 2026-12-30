#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
`ctypes` does not complain about the functions which don't declare their arguments:
verify that every function we use is declared with `makefunc`.
This parses the source code, so that the platform specific modules are checked on every platform.
"""

import ast
import unittest
from pathlib import Path

XPRA_DIR = Path(__file__).resolve().parents[4] / "xpra"

LOADERS = ("CDLL", "WinDLL", "OleDLL", "PyDLL", "LoadLibrary")
LIBRARY_GROUPS = ("cdll", "windll", "oledll")
LIBRARY_ATTRIBUTES = ("_name", "_handle")
# `WIN` calls `makefunc` and also sets the error handler:
DECLARE = ("makefunc", "WIN")


def basename(node: ast.AST) -> str:
    """ ie: `user32` for `user32`, `self.user32` and `ctypes.windll.user32` """
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


class Module:

    def __init__(self, source: str):
        self.nodes = tuple(ast.walk(ast.parse(source)))
        self.calls = tuple(n for n in self.nodes if isinstance(n, ast.Call) and n.args and basename(n.func) in DECLARE)
        self.assigned = []
        for n in self.nodes:
            if isinstance(n, ast.Assign):
                self.assigned += [(basename(target), n.value) for target in n.targets]
            elif isinstance(n, (ast.AnnAssign, ast.NamedExpr)):
                self.assigned.append((basename(n.target), n.value))
        self.libraries = {basename(n.args[0].value) for n in self.calls if isinstance(n.args[0], ast.Attribute)} - {""}
        # the libraries can have more than one name, ie: `kernel32 = ctypes.windll.kernel32`
        for _ in range(3):
            self.libraries |= {name for name, value in self.assigned if name and self.is_library(value)}
        self.declared = set()
        for n in self.calls:
            func = n.args[0]
            if isinstance(func, ast.Attribute):
                self.declared.add(func.attr)
            elif isinstance(func, ast.Name):
                # ie: `fn = user32.GetDC` then `makefunc(fn, ..)`
                self.declared |= {
                    value.attr for name, value in self.assigned
                    if name == func.id and isinstance(value, ast.Attribute)
                }

    def is_library(self, node: ast.AST | None) -> bool:
        if isinstance(node, ast.Call):
            return basename(node.func) in LOADERS
        if isinstance(node, ast.Attribute) and basename(node.value) in LIBRARY_GROUPS:
            return node.attr != "LoadLibrary"
        return bool(node) and basename(node) in self.libraries

    def add_imports(self, modules: dict[str, "Module"]) -> None:
        """ use the declarations of the modules we import a library from """
        for n in self.nodes:
            if isinstance(n, ast.ImportFrom) and n.module in modules:
                module = modules[n.module]
                libraries = {alias.asname or alias.name for alias in n.names if alias.name in module.libraries}
                if libraries:
                    self.libraries |= libraries
                    self.declared |= module.declared

    def get_mistakes(self) -> list[tuple[int, str]]:
        mistakes = []
        for n in self.nodes:
            if not isinstance(n, ast.Attribute):
                continue
            if isinstance(n.ctx, ast.Store):
                if n.attr in ("argtypes", "restype"):
                    mistakes.append((n.lineno, f"{ast.unparse(n)} is set without using `makefunc`"))
            elif self.is_library(n.value) and n.attr not in LIBRARY_ATTRIBUTES and n.attr not in self.declared:
                mistakes.append((n.lineno, f"{ast.unparse(n)} is not declared"))
        for n in self.calls:
            if len(n.args) > 1 and isinstance(n.args[1], ast.Constant) and n.args[1].value is None:
                if basename(n.func) == "makefunc":
                    mistakes.append((n.lineno, f"{ast.unparse(n.args[0])} does not declare its arguments"))
        return sorted(mistakes)


def load_modules() -> dict[str, Module]:
    modules: dict[str, Module] = {}
    for path in sorted(XPRA_DIR.rglob("*.py")):
        source = path.read_text(encoding="utf8")
        if path.name == "cfunc.py" or not any(x in source for x in LOADERS + LIBRARY_GROUPS + DECLARE):
            continue
        name = ".".join(path.relative_to(XPRA_DIR.parent).with_suffix("").parts)
        modules[name.removesuffix(".__init__")] = Module(source)
    for module in modules.values():
        module.add_imports(modules)
    return modules


class CtypesSignaturesTest(unittest.TestCase):

    def test_all_declared(self):
        modules = load_modules()
        # make sure that we did find the functions:
        self.assertGreater(sum(len(module.declared) for module in modules.values()), 300)
        mistakes = [
            f"{name}:{lineno}: {mistake}"
            for name, module in modules.items() for lineno, mistake in module.get_mistakes()
        ]
        self.assertEqual(mistakes, [], "\n" + "\n".join(mistakes))

    def test_mistakes(self):
        lib = 'user32 = WinDLL("user32")\n'
        for source in (
            lib + "GetDC = user32.GetDC",
            lib + "GetDC = user32.GetDC\nGetDC.argtyps = [HWND]",
            lib + "GetDC = user32.GetDC\nGetDC.argtypes = [HWND]",
            lib + "GetDC = makefunc(user32.GetDC, None, HDC)",
            lib + "user32.GetDC(0)",
            lib + "copy = user32\ncopy.GetDC(0)",
            "ctypes.windll.user32.GetDC(0)",
            'fn = WinDLL("user32").GetDC',
        ):
            with self.subTest(source=source):
                self.assertTrue(Module(source).get_mistakes())

    def test_declared(self):
        lib = 'user32 = WinDLL("user32")\n'
        for source in (
            lib + "GetDC = makefunc(user32.GetDC, [HWND], HDC)",
            lib + "GetDC = makefunc(user32.GetDC, [HWND], HDC)\nuser32.GetDC(0)",
            lib + "fn = user32.GetDC\nmakefunc(fn, [HWND], HDC)",
            lib + "WIN(user32.GetDC, HDC, HWND)",
            lib + 'GetDC = WINFUNCTYPE(HDC, HWND)(("GetDC", user32))',
            lib + "log(user32._name)",
        ):
            with self.subTest(source=source):
                self.assertEqual(Module(source).get_mistakes(), [])

    def test_imported_library(self):
        common = Module('user32 = WinDLL("user32")\nGetDC = makefunc(user32.GetDC, [HWND], HDC)')
        for function, count in {"GetDC": 0, "ReleaseDC": 1}.items():
            with self.subTest(function=function):
                module = Module(f"from common import user32\nuser32.{function}(0)")
                module.add_imports({"common": common})
                self.assertEqual(len(module.get_mistakes()), count)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
