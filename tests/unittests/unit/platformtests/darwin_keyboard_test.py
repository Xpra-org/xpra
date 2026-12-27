#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
Tests for the modifiers sent by the macOS client:
they must match the key that is sent for `Control`, `Command` and `Option`,
or the server will release this key when it receives the next event.
These tests are skipped on non-macOS platforms.
"""

import sys
import unittest
from unittest.mock import patch

from xpra.keyboard.common import KeyEvent

OSX = sys.platform == "darwin"

SHIFT_MASK = 1
CONTROL_MASK = 4
MOD1_MASK = 8
META_MASK = 268435456

# the mask that Gdk reports for each key: "Option" is `Alt`, "Command" is `Meta`
KEY_MASK = {
    "Control_L": CONTROL_MASK,
    "Control_R": CONTROL_MASK,
    "Alt_L": MOD1_MASK,
    "Alt_R": MOD1_MASK,
    "Meta_L": META_MASK,
    "Meta_R": META_MASK,
}

# the definitions from an X11 server, see `compute_client_modifier_keycodes`:
MODIFIERS = {
    "shift": [(50, "Shift_L"), (62, "Shift_R")],
    "lock": [(66, "Caps_Lock")],
    "control": [(37, "Control_L"), (105, "Control_R")],
    "mod1": [(64, "Alt_L"), (108, "Alt_R"), (204, "Alt_L"), (205, "Meta_L"), (248, "Meta_R")],
    "mod2": [(77, "Num_Lock")],
    "mod3": [(133, "Super_L"), (134, "Super_R"), (206, "Super_L")],
    "mod4": [(207, "Hyper_L"), (230, "Hyper_R")],
    "mod5": [(92, "ISO_Level3_Shift"), (222, "Mode_switch")],
}


def without(*names: str) -> dict[str, list]:
    return {
        modifier: [keydef for keydef in keydefs if keydef[1].split("_")[0] not in names]
        for modifier, keydefs in MODIFIERS.items()
    }


@unittest.skipUnless(OSX, "the macOS keyboard is only available on macOS")
class DarwinKeyboardTest(unittest.TestCase):

    def make_keyboard(self, swap_keys=True, modifiers=None):
        from xpra.platform.darwin.keyboard import Keyboard
        keyboard = Keyboard()
        keyboard.swap_keys = swap_keys
        # so that the "Num_Lock" modifier is not added to every mask:
        keyboard.num_lock_state = False
        if modifiers:
            keyboard.set_modifier_mappings(modifiers)
        return keyboard

    def send_key(self, keyboard, keyname: str, mask=0, **kwargs) -> KeyEvent:
        key_event = KeyEvent()
        key_event.keyname = keyname
        key_event.pressed = True
        key_event.modifiers = keyboard.mask_to_names(mask)
        for k, v in kwargs.items():
            setattr(key_event, k, v)
        sent = []
        keyboard.process_key_event(lambda _wid, event: sent.append(event), 1, key_event)
        self.assertEqual(len(sent), 1)
        return sent[0]

    def check(self, keyboard, control: str, command: str, option: str) -> None:
        self.assertEqual(keyboard.mask_to_names(CONTROL_MASK), [control])
        self.assertEqual(keyboard.mask_to_names(META_MASK), [command] if command else [])
        self.assertEqual(keyboard.mask_to_names(MOD1_MASK), [option])
        self.assertEqual(keyboard.mask_to_names(SHIFT_MASK | MOD1_MASK), ["shift", option])

    def test_no_definitions(self):
        # the server only sends its definitions if the keymap is in the hello packet,
        # without them the keys are not translated:
        for swap_keys, command in ((True, "control"), (False, "")):
            with self.subTest(swap_keys=swap_keys):
                keyboard = self.make_keyboard(swap_keys)
                self.check(keyboard, "control", command, "mod1")
                for keyname in KEY_MASK:
                    self.assertEqual(self.send_key(keyboard, keyname).keyname, keyname)

    def test_swap_keys(self):
        for missing, control, option in (
            ((), "mod1", "mod3"),
            (("Meta", ), "mod1", "mod3"),
            (("Super", ), "mod1", "mod4"),
            (("Super", "Hyper"), "mod1", "mod1"),
            (("Meta", "Super", "Hyper"), "mod1", "mod1"),
            (("Meta", "Alt"), "control", "mod3"),
        ):
            with self.subTest(missing=missing):
                self.check(self.make_keyboard(True, without(*missing)), control, "control", option)

    def test_no_swap_keys(self):
        for missing, option in (
            ((), "mod3"),
            (("Super", ), "mod4"),
            (("Super", "Hyper"), "mod1"),
        ):
            with self.subTest(missing=missing):
                self.check(self.make_keyboard(False, without(*missing)), "control", "mod1", option)
        # without "Meta", there is no modifier for "Command":
        self.check(self.make_keyboard(False, without("Meta")), "control", "", "mod3")

    def test_modifier_matches_key(self):
        # `Meta` can also have its own modifier:
        separate = without("Meta", "Hyper") | {"mod4": [(205, "Meta_L"), (248, "Meta_R")]}
        for modifiers in (
            MODIFIERS, separate,
            without("Meta"), without("Super"), without("Super", "Hyper"), without("Meta", "Super", "Hyper"),
        ):
            key_modifiers = {keysym: modifier for modifier, keydefs in modifiers.items() for _, keysym in keydefs}
            for swap_keys in (True, False):
                for always_swap in (["Alt_L", "Alt_R"], [], ["Meta_L", "Meta_R"]):
                    with patch("xpra.platform.darwin.keyboard.ALWAYS_SWAP", always_swap):
                        keyboard = self.make_keyboard(swap_keys, modifiers)
                        for keyname, mask in KEY_MASK.items():
                            sent = self.send_key(keyboard, keyname).keyname
                            expected = [key_modifiers[sent]] if sent in key_modifiers else []
                            with self.subTest(modifiers=modifiers, swap_keys=swap_keys, always_swap=always_swap,
                                              keyname=keyname, sent=sent):
                                self.assertEqual(keyboard.mask_to_names(mask), expected)

    def test_option_letter(self):
        for modifiers, sent, modifier in (
            (None, "Alt_L", "mod1"),
            (MODIFIERS, "Super_L", "mod3"),
            (without("Super", "Hyper"), "Alt_L", "mod1"),
        ):
            for swap_keys in (True, False):
                with self.subTest(modifiers=modifiers, swap_keys=swap_keys):
                    keyboard = self.make_keyboard(swap_keys, modifiers)
                    self.assertEqual(self.send_key(keyboard, "Alt_L", keycode=58).keyname, sent)
                    # macOS composes `∑`, which is sent using the name of the key:
                    event = self.send_key(keyboard, "w", MOD1_MASK, keyval=0x1002211, string="∑", keycode=13, group=1)
                    self.assertEqual((event.keyname, event.keycode, event.string), ("w", 13, "∑"))
                    self.assertEqual(event.modifiers, [modifier])

    def test_option_modifier_disabled(self):
        with patch("xpra.platform.darwin.keyboard.OPTION_MODIFIER", False):
            for modifiers in (None, MODIFIERS):
                keyboard = self.make_keyboard(True, modifiers)
                self.assertEqual(keyboard.mask_to_names(MOD1_MASK), [])
                self.assertEqual(keyboard.mask_to_names(MOD1_MASK | META_MASK), ["control"])

    def test_no_duplicates(self):
        self.assertEqual(self.make_keyboard(True).mask_to_names(CONTROL_MASK | META_MASK), ["control"])
        keyboard = self.make_keyboard(True, without("Super", "Hyper"))
        self.assertEqual(keyboard.mask_to_names(CONTROL_MASK | MOD1_MASK), ["mod1"])

    def test_new_definitions(self):
        keyboard = self.make_keyboard(True, MODIFIERS)
        self.assertEqual(self.send_key(keyboard, "Alt_L").keyname, "Super_L")
        keyboard.set_modifier_mappings(without("Super", "Hyper"))
        self.assertEqual(self.send_key(keyboard, "Alt_L").keyname, "Alt_L")
        self.assertEqual(keyboard.mask_to_names(MOD1_MASK), ["mod1"])

    def test_numlock(self):
        keyboard = self.make_keyboard(True, MODIFIERS)
        for state, expected in ((True, ["mod3", "mod2"]), (False, ["mod3"])):
            keyboard.num_lock_state = state
            self.assertEqual(keyboard.mask_to_names(MOD1_MASK), expected)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
