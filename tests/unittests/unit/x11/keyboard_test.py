#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011-2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from itertools import product
from unittest.mock import patch

from unit.server_test_util import ServerTestUtil, log
from xpra.os_util import OSEnvContext, OSX, POSIX


def windows_client_keymap(options=""):
    # Windows clients send keysyms without a native X11 keycode map.
    from xpra.x11.server_keyboard_config import KeyboardConfig
    config = KeyboardConfig()
    config.layout = "us"
    config.options = options
    config.query_struct = {}
    config.keycodes = ((97, "a", 38, 0, 0), )
    config.set_keymap()
    return config


class TestX11Keyboard(ServerTestUtil):

    @classmethod
    def setUpClass(cls):
        ServerTestUtil.setUpClass()
        display = cls.find_free_display()
        cls.xvfb = cls.start_Xvfb(display)
        env_context = OSEnvContext(DISPLAY=display, GDK_BACKEND="x11")
        env_context.__enter__()
        cls.addClassCleanup(env_context.__exit__)
        # ProcessTestUtil.setUp restores these before each test.
        cls.default_env.update(DISPLAY=display, GDK_BACKEND="x11")
        from xpra.x11.gtk3.gdk_display_util import verify_gdk_display
        cls.gdk_display = verify_gdk_display(display)
        from xpra.x11.gtk3.gdk_display_source import init_gdk_display_source  # @UnresolvedImport
        init_gdk_display_source()

    @classmethod
    def tearDownClass(cls):
        from xpra.x11.bindings.display_source import clear_display  # @UnresolvedImport
        from xpra.x11.gtk3.gdk_display_source import close_gdk_display_source  # @UnresolvedImport
        clear_display()
        close_gdk_display_source()
        cls.gdk_display.close()
        cls.gdk_display = None
        ServerTestUtil.tearDownClass()
        cls.xvfb.terminate()


    def test_unicode(self):
        from xpra.x11.bindings.keyboard import X11KeyboardBindings        #@UnresolvedImport
        keyboard_bindings = X11KeyboardBindings()
        for x in (
                "2030", "220F", "2039", "2211",
                "2248", "FB01", "F8FF", "203A", "FB02", "02C6",
                "02DA", "02DC", "2206", "2044", "25CA",
        ):
            # osx U+ form:
            uk = keyboard_bindings.parse_keysym("U+" + x)
            # unicode keysyms are offset by 0x1000000:
            hk = keyboard_bindings.parse_keysym("0x1" + x.zfill(6))
            log("keysym(U+%s)=%#x, keysym(0x1%s)=%#x", x, uk, x.zfill(6), hk)
            assert uk == hk == 0x1000000 + int(x, 16), "failed to get unicode keysym %s" % x
        # latin-1 characters use the legacy keysyms:
        assert keyboard_bindings.parse_keysym("U+00E9") == keyboard_bindings.parse_keysym("eacute") == 0xe9
        # control characters are not keysyms:
        for x in ("0005", "0010"):
            assert keyboard_bindings.parse_keysym("U+" + x) == 0, "U+%s should not be a keysym" % x

    def test_grok_modifier_map(self):
        from xpra.x11.gtk_x11.keys import grok_modifier_map
        from gi.repository.Gdk import Display  # @UnresolvedImport
        display = Display.get_default()
        grok_modifier_map(display, None)
        grok_modifier_map(display, {})

    def test_keypad_numlock_level(self):
        from xpra.x11.xkbhelper import do_set_keymap
        from xpra.x11.bindings.keyboard import X11KeyboardBindings
        keyboard = X11KeyboardBindings()
        try:
            config = windows_client_keymap()
            pairs = (
                ("KP_Insert", "KP_0"), ("KP_End", "KP_1"), ("KP_Down", "KP_2"),
                ("KP_Next", "KP_3"), ("KP_Left", "KP_4"), ("KP_Begin", "KP_5"),
                ("KP_Right", "KP_6"), ("KP_Home", "KP_7"), ("KP_Up", "KP_8"),
                ("KP_Prior", "KP_9"), ("KP_Delete", "KP_Decimal"),
            )
            numlock_modifier = next(mod for mod, names in config.keynames_for_mod.items() if "Num_Lock" in names)
            held_modifiers = ([], ["shift"], ["control"], ["mod1"], ["lock"])
            for pair in pairs:
                for level, keysym in enumerate(pair):
                    for held, numlock in product(held_modifiers, (False, True)):
                        with self.subTest(keysym=keysym, held=held, numlock=numlock):
                            modifiers = held + ([numlock_modifier] if numlock else [])
                            keycode, group = config.get_keycode(
                                0, keysym, True, modifiers, keyboard.parse_keysym(keysym), "", 0,
                            )
                            self.assertEqual(group, 0)
                            keysyms = config.keycode_mappings[keycode]
                            self.assertEqual(keysyms[level], keysym)
                            if len(set(filter(None, keysyms))) > 1:
                                self.assertEqual(numlock_modifier in modifiers, "shift" in held or bool(level))
                            self.assertEqual(set(modifiers) - {numlock_modifier}, set(held))
        finally:
            do_set_keymap("us", "", "", {})

    def test_keypad_shift_numlock_compatibility(self):
        # With numpad:pc, Shift+NumLock selects navigation. Keep that
        # behavior with physical Shift even when Shift Lock is enabled.
        from xpra.x11.xkbhelper import do_set_keymap
        from xpra.x11.bindings.keyboard import X11KeyboardBindings
        keyboard = X11KeyboardBindings()
        try:
            config = windows_client_keymap("numpad:pc")
            numlock_modifier = next(mod for mod, names in config.keynames_for_mod.items() if "Num_Lock" in names)
            keysyms = ("KP_Down", "KP_2", "KP_Begin", "KP_5", "KP_Up", "KP_8")
            held_modifiers = (["shift"], ["shift", "lock"])
            with patch("xpra.x11.server_keyboard_config.SHIFT_LOCK", True):
                for keysym, held, numlock in product(keysyms, held_modifiers, (False, True)):
                    with self.subTest(keysym=keysym, held=held, numlock=numlock):
                        modifiers = held + ([numlock_modifier] if numlock else [])
                        keycode, group = config.get_keycode(
                            0, keysym, True, modifiers, keyboard.parse_keysym(keysym), "", 0,
                        )
                        self.assertGreater(keycode, 0)
                        self.assertEqual(group, 0)
                        self.assertEqual(set(modifiers), set(held) | {numlock_modifier})
        finally:
            do_set_keymap("us", "", "", {})


def main():
    #can only work with an X11 server
    if POSIX and not OSX:
        unittest.main()

if __name__ == '__main__':
    main()
