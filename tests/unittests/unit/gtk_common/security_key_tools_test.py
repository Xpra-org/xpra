#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib import import_module
from io import StringIO
from types import ModuleType
from unittest.mock import Mock, patch

PUBKEY = b"p" * 65
KEY_HANDLE = b"handle"
REGISTRATION = b"\5" + PUBKEY + bytes([len(KEY_HANDLE)]) + KEY_HANDLE + b"cert"


def fake_modules(data: bytes) -> dict[str, ModuleType]:
    """ stand-ins for the `pyu2f` and `fido2` libraries, with one device which returns `data` """
    modules = {name: ModuleType(name) for name in (
        "pyu2f", "pyu2f.u2f", "pyu2f.model", "fido2", "fido2.hid", "fido2.ctap1",
    )}
    device = Mock()
    device.Register.return_value.registration_data = data
    modules["pyu2f.u2f"].GetLocalU2FInterface = lambda: device
    modules["pyu2f.model"].RegisteredKey = object
    modules["fido2.hid"].CtapHidDevice = Mock()
    modules["fido2.hid"].CtapHidDevice.list_devices.return_value = [device]
    ctap1 = modules["fido2.ctap1"]
    ctap1.Ctap1 = Mock()
    ctap1.Ctap1.return_value.register.return_value = data
    ctap1.ApduError = type("ApduError", (Exception, ), {})
    ctap1.APDU = Mock()
    return modules


class SecurityKeyToolsTest(unittest.TestCase):

    def register(self, name: str, conf_dirs: list[str], data=REGISTRATION) -> tuple[int, str]:
        tool = import_module(f"xpra.gtk.dialogs.{name}_tool")
        out = StringIO()
        with (
            patch.dict(sys.modules, fake_modules(data)),
            patch.object(tool, "use_gui_prompt", return_value=False),
            patch.object(tool, "get_user_conf_dirs", return_value=conf_dirs),
            redirect_stdout(out),
        ):
            r = tool.main([name])
        return int(r), out.getvalue()

    def test_register(self) -> None:
        for name in ("u2f", "fido2"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                handle = f"{name}-keyhandle.hex"
                expected = {handle}
                # the public keys must be saved to a new file every time:
                for i, pubkey in enumerate((f"{name}-pub.hex", f"{name}-2-pub.hex", f"{name}-3-pub.hex")):
                    r, out = self.register(name, [d])
                    self.assertEqual(r, 0, out)
                    self.assertEqual(f"found {i} existing public keys" in out, i > 0, out)
                    expected.add(pubkey)
                    self.assertEqual(set(os.listdir(d)), expected)
                    with open(os.path.join(d, pubkey), encoding="latin1") as f:
                        self.assertEqual(f.read(), PUBKEY.hex())
                    # refuses to overwrite the key handle:
                    self.assertNotEqual(self.register(name, [d])[0], 0)
                    os.unlink(os.path.join(d, handle))

    def test_errors(self) -> None:
        for name in ("u2f", "fido2"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                for data, text in ((b"", "none"), (b"\4junk", b"\4junk".hex())):
                    r, out = self.register(name, [d], data)
                    self.assertNotEqual(r, 0)
                    self.assertIn(f"invalid registration data: {text}", out)
                    self.assertEqual(os.listdir(d), [])
                r, out = self.register(name, [])
                self.assertNotEqual(r, 0)
                self.assertIn("No user configuration directory", out)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
