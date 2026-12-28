#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from unittest.mock import patch

from unit.server_test_util import ServerTestUtil, log
from xpra.os_util import OSX, POSIX, OPENBSD
from xpra.util.env import OSEnvContext


def windows_client_keymap(layout: str):
    # like an MS Windows client: no X11 keycodes and no modifier meanings,
    # so the modifier map is built from the defaults - see #5125
    from xpra.x11.server.keyboard_config import KeyboardConfig
    config = KeyboardConfig()
    config.layout = layout
    config.query_struct = {}
    config.keycodes = ((97, "a", 38, 0, 0), )
    config.set_keymap()
    return config


class TestX11Keyboard(ServerTestUtil):

    env_context = None
    gdk_display = None

    @classmethod
    def setUpClass(cls):
        ServerTestUtil.setUpClass()
        # the environment is restored in `tearDownClass`, so that the tests
        # running after this class are not left with a `DISPLAY`
        # pointing at the Xvfb we will have killed:
        cls.env_context = OSEnvContext(GDK_BACKEND="x11")
        cls.env_context.__enter__()
        display = cls.find_free_display()
        cls.xvfb = cls.start_Xvfb(display)
        os.environ["DISPLAY"] = display
        # `ProcessTestUtil.setUp` restores `default_env` before each test,
        # without these the X11 bindings would probe the caller's display instead, see #5089:
        cls.default_env["DISPLAY"] = display
        cls.default_env["GDK_BACKEND"] = "x11"
        from xpra.x11.bindings.display_source import init_display_source  #@UnresolvedImport
        cls.display_ptr = init_display_source()
        from xpra.gtk.util import open_gdk_display
        cls.gdk_display = open_gdk_display(display)

    @classmethod
    def tearDownClass(cls):
        # both connections must be closed before the Xvfb is killed below,
        # or the stale connection will terminate this process
        # with an X11 IO error the next time a display is used:
        if cls.gdk_display:
            cls.gdk_display.close()
            cls.gdk_display = None
        from xpra.x11.bindings.display_source import close_display_source  #@UnresolvedImport
        close_display_source(cls.display_ptr)
        ServerTestUtil.tearDownClass()
        cls.xvfb.terminate()
        if cls.env_context:
            cls.env_context.__exit__()
            cls.env_context = None

    def test_unicode(self):
        from xpra.x11.bindings.keyboard import X11KeyboardBindings  #@UnresolvedImport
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
        from xpra.x11.xkbhelper import grok_modifier_map
        grok_modifier_map({"foo": 8})
        grok_modifier_map({})

    def test_parse(self):
        # the keyboard attributes are nested in a `keymap` dictionary in the hello packet,
        # but the `keyboard-config` packet contains them at the top level
        from xpra.util.objects import typedict
        from xpra.x11.server.keyboard_config import KeyboardConfig
        attributes = {
            "layout": "de",
            "keycodes": ((113, "q", 81, 0, 0), (64, "at", 81, 1, 0)),
            "mod_meanings": {"Alt_L": "mod1"},
            "mod_pointermissing": ("lock", ),
            "sync": False,
            "backend": "ibus",
            "backend_name": "xkb:de::ger",
        }
        # the `keyboard-config` packet is parsed with `parse`:
        config = KeyboardConfig()
        config.parse(typedict(dict(attributes, force=True)))
        for attr, value in attributes.items():
            parsed = getattr(config, "backend_engine" if attr == "backend_name" else attr)
            assert parsed == value, f"{attr!r} parsed as {parsed!r} from the `keyboard-config` packet"
        # the hello packet nests them, and is parsed with `parse_options` and `parse_layout`:
        config = KeyboardConfig()
        props = typedict({"keymap": dict(attributes)})
        config.parse_options(props)
        config.parse_layout(props)
        for attr in ("layout", "keycodes", "mod_meanings", "mod_pointermissing", "sync"):
            parsed = getattr(config, attr)
            assert parsed == attributes[attr], f"{attr!r} parsed as {parsed!r} from the hello packet"
        # clients older than v4.4 sent them at the top level with a `xkbmap_` prefix:
        config = KeyboardConfig()
        config.parse_options(typedict({f"xkbmap_{k}": v for k, v in attributes.items()}))
        for attr in ("keycodes", "mod_meanings", "mod_pointermissing"):
            parsed = getattr(config, attr)
            assert parsed == attributes[attr], f"{attr!r} parsed as {parsed!r} from a legacy hello packet"

    def test_keymap_limits(self):
        from xpra.util.objects import typedict
        from xpra.x11.server import keyboard_config
        limits = keyboard_config.MAX_KEYMAP_ITEMS
        keycode = (97, "a", 38, 0, 0)
        for attr, valid, invalid in (
                ("keycodes", (keycode, ) * limits["keycodes"], (keycode, ) * (limits["keycodes"] + 1)),
                ("x11_keycodes", {i: ("a", ) * 32 for i in range(256)}, {i: ("a", ) for i in range(257)}),
                ("x11_keycodes", {38: ("a", "A") * 128}, {38: ("a", ) * (keyboard_config.MAX_X11_KEYSYMS + 1)}),
                ("mod_meanings", {f"key{i}": "mod1" for i in range(256)}, {f"key{i}": "mod1" for i in range(257)}),
                ("mod_managed", ("num", ), ("num", ) * 65),
        ):
            for value, expected in ((valid, valid), (invalid, type(invalid)())):
                with self.subTest(attr=attr, size=len(value)), patch.object(keyboard_config, "log"):
                    config = keyboard_config.KeyboardConfig()
                    config.parse(typedict({attr: value}))
                    self.assertEqual(getattr(config, attr), expected)
        # only the modifiers that exist:
        config = keyboard_config.KeyboardConfig()
        config.parse(typedict({"mod_meanings": {"Alt_L": "mod1", "Alt_R": "foo", "Shift_L": "shift"}}))
        self.assertEqual(config.mod_meanings, {"Alt_L": "mod1", "Shift_L": "shift"})

    def test_unknown_modifiers(self):
        from xpra.x11.error import xsync
        from xpra.x11.server import keyboard_config
        config = keyboard_config.KeyboardConfig()
        config.enabled = True
        config.set_default_keymap()
        unknown = [f"unknown{i}" for i in range(10000)]
        with patch.object(keyboard_config, "log") as log:
            config.make_keymask_match(unknown + ["shift"])
            with xsync:
                self.assertEqual(config.get_current_mask(), ["shift"])
            config.make_keymask_match(unknown)
            with xsync:
                self.assertEqual(config.get_current_mask(), [])
            self.assertLess(len(log.mock_calls), 100)
            log.error.assert_not_called()
            log.warn.assert_not_called()

    def test_altgr_keysyms(self):
        # see #4963: the keys only reachable via `AltGr` on a German keyboard
        # used to be resolved using the keymap the server had before the client connected
        from xpra.x11.xkbhelper import get_keycode_mappings, do_set_keymap
        from xpra.x11.server.keyboard_config import KeyboardConfig
        # the layout the server starts with, before any client has connected:
        do_set_keymap("us", "", "", {})
        config = KeyboardConfig()
        config.query_struct = {}
        config.layout = "de"
        # a subset of what a non-X11 client with a German layout sends,
        # as (keyval, keyname, keycode, group, level) - `AltGr` shows up as group 1:
        config.keycodes = (
            (113, "q", 81, 0, 0), (81, "Q", 81, 0, 1), (64, "at", 81, 1, 0),
            (50, "2", 50, 0, 0), (34, "quotedbl", 50, 0, 1),
            (60, "less", 226, 0, 0), (62, "greater", 226, 0, 1), (124, "bar", 226, 1, 0),
            (55, "7", 55, 0, 0), (47, "slash", 55, 0, 1), (123, "braceleft", 55, 1, 0),
            (0xffe1, "Shift_L", 16, 0, 0), (0xffe3, "Control_L", 17, 0, 0),
            (0xffe9, "Alt_L", 18, 0, 0), (0xffea, "Alt_R", 165, 0, 0),
        )
        config.set_keymap()
        mappings = get_keycode_mappings()
        if mappings.get(24, ())[2:3] != ["at"]:
            raise unittest.SkipTest("no German keymap available")

        def keysym_produced(keysym: str, client_keycode: int, group: int) -> str:
            modifiers = []
            config.pressed_translation = {}
            keycode, group = config.get_keycode(client_keycode, keysym, True, modifiers, 0, "", group)
            keysyms = mappings.get(keycode, ())
            level = int("shift" in modifiers) + 4 * group
            for mod in modifiers:
                if set(config.keynames_for_mod.get(mod, ())) & {"ISO_Level3_Shift", "Mode_switch"}:
                    level += 2
            log("%r=%s, modifiers=%s, keysyms=%s, level=%i", keysym, keycode, modifiers, keysyms, level)
            return keysyms[level] if len(keysyms) > level else ""

        for keysym, client_keycode, group in (
            # `AltGr` combinations:
            ("at", 81, 1), ("bar", 226, 1), ("braceleft", 55, 1),
            # and the plain and shifted keys:
            ("q", 81, 0), ("Q", 81, 0), ("2", 50, 0), ("quotedbl", 50, 0), ("less", 226, 0),
        ):
            produced = keysym_produced(keysym, client_keycode, group)
            assert produced == keysym, f"expected {keysym!r} but the server would produce {produced!r}"

    def test_second_group_keysyms(self):
        # see #4511: the keysyms of a keycode list its groups one after the other, each one as wide as its key type,
        # so with two groups a letter has `c C Cyrillic_es Cyrillic_ES` where `de` has `q Q at Greek_OMEGA`,
        # and the keysyms of the second group were sent as `AltGr` combinations of the first group
        from xpra.x11.xkbhelper import do_set_keymap, get_keyval_mappings, canonical_keysym
        from xpra.x11.server.keyboard_config import KeyboardConfig
        from xpra.x11.bindings.keyboard import X11KeyboardBindings
        X11Keyboard = X11KeyboardBindings()

        def check_modifiers(config: KeyboardConfig, layout: str, keysym: str, modifiers: list[str]) -> None:
            # every modifier we ask for must have a key in the server's modifier map,
            # or the server will not be able to press it:
            modifier_mappings = X11Keyboard.get_modifier_mappings()
            for mod in modifiers:
                assert modifier_mappings.get(mod), \
                    f"{layout}: {keysym!r} needs {mod!r}, but it has no keys in {modifier_mappings}"

        try:
            for layout, keysyms in (
                ("us,ru", (("c", 0), ("C", 0), ("Cyrillic_es", 1), ("Cyrillic_ES", 1), ("period", 1), ("comma", 1),
                           # the client may not tell us which group it is using:
                           ("Cyrillic_yu", 0))),
                ("ru,us", (("Cyrillic_es", 0), ("c", 1), ("C", 1), ("at", 1))),
                ("us,ua", (("Cyrillic_sha", 1), ("Cyrillic_SHCHA", 1), ("Ukrainian_i", 1))),
                # `AltGr` in the second group, and `U1E9E` which is also found on a `Caps_Lock` level:
                ("us,de", (("at", 1), ("braceleft", 1), ("questiondown", 1), ("U1E9E", 1))),
            ):
                config = windows_client_keymap(layout)
                keyval_mappings = get_keyval_mappings()
                for keysym, group in keysyms:
                    with self.subTest(layout=layout, keysym=keysym, group=group):
                        keyval = X11Keyboard.parse_keysym(keysym)
                        if keyval not in keyval_mappings:
                            self.skipTest(f"no {keysym!r} in the {layout!r} keymap")
                        modifiers: list[str] = []
                        config.pressed_translation = {}
                        keycode, rgroup = config.get_keycode(0, keysym, True, modifiers, keyval, "", group)
                        mode = any(set(config.keynames_for_mod.get(mod, ())) & {"ISO_Level3_Shift", "Mode_switch"}
                                   for mod in modifiers)
                        level = int("shift" in modifiers) + 2 * int(mode)
                        log("%s: %r in group %i: keycode=%i, group=%i, modifiers=%s, level=%i",
                            layout, keysym, group, keycode, rgroup, modifiers, level)
                        entries = keyval_mappings[keyval].get(rgroup, ())
                        assert (keycode, level) in entries, \
                            f"{layout}: {keysym!r} sent as keycode {keycode} in group {rgroup} with {modifiers}, " \
                            f"but only {keyval_mappings[keyval]} produce it"
                        check_modifiers(config, layout, keysym, modifiers)

                # keys which only have one keysym must keep the modifiers held and the client's group,
                # ie: `Shift+Left` selects text, and `Page_Up` does not switch layout:
                for keysym, group, held in (
                    ("Left", 0, ["shift"]), ("Left", 1, ["shift", "control"]),
                    ("Page_Up", 1, ["shift"]), ("Control_L", 1, ["shift", "control"]),
                ):
                    with self.subTest(layout=layout, keysym=keysym, group=group, held=held):
                        modifiers = list(held)
                        config.pressed_translation = {}
                        keyval = X11Keyboard.parse_keysym(keysym)
                        keycode, rgroup = config.get_keycode(0, keysym, True, modifiers, keyval, "", group)
                        assert canonical_keysym(keysym) in config.keycode_mappings.get(keycode, ()), \
                            f"{layout}: {keysym!r} sent as keycode {keycode}"
                        assert sorted(modifiers) == sorted(held), f"{layout}: {held} changed to {modifiers} for {keysym!r}"
                        assert rgroup == group, f"{layout}: {keysym!r} switched from group {group} to {rgroup}"

            # the keypad keys only have one group, so they must be found as with a single group layout,
            # ie: `Shift+NumLock` + `KP_Decimal` must not become `KP_Delete`:
            held = ["shift", "mod2"]
            found = {}
            for layout in ("us", "us,ru"):
                config = windows_client_keymap(layout)
                modifiers = list(held)
                config.pressed_translation = {}
                keyval = X11Keyboard.parse_keysym("KP_Decimal")
                found[layout] = config.get_keycode(0, "KP_Decimal", True, modifiers, keyval, "", 0), sorted(modifiers)
            assert found["us,ru"] == found["us"], f"keypad lookup differs with two groups: {found}"
        finally:
            do_set_keymap("us", "", "", {})

    def test_keypad_numlock_level(self):
        # Non-X11 clients send the resolved keysym. NumLock must select that
        # keysym's level for unshifted keys. Keep the existing Shift policy.
        from xpra.x11.xkbhelper import do_set_keymap
        from xpra.x11.bindings.keyboard import X11KeyboardBindings
        X11Keyboard = X11KeyboardBindings()
        try:
            config = windows_client_keymap("us")
            pairs = (
                ("KP_Insert", "KP_0"), ("KP_End", "KP_1"), ("KP_Down", "KP_2"),
                ("KP_Next", "KP_3"), ("KP_Left", "KP_4"), ("KP_Begin", "KP_5"),
                ("KP_Right", "KP_6"), ("KP_Home", "KP_7"), ("KP_Up", "KP_8"),
                ("KP_Prior", "KP_9"), ("KP_Delete", "KP_Decimal"),
            )
            numlock_modifier = next(mod for mod, names in config.keynames_for_mod.items() if "Num_Lock" in names)
            for pair in pairs:
                for level, keysym in enumerate(pair):
                    for held in ([], ["shift"], ["control"], ["mod1"], ["lock"]):
                        for numlock in (False, True):
                            modifiers = held + ([numlock_modifier] if numlock else [])
                            with self.subTest(keysym=keysym, held=held, numlock=numlock):
                                config.pressed_translation = {}
                                keycode, group = config.get_keycode(0, keysym, True, modifiers,
                                                                    X11Keyboard.parse_keysym(keysym), "", 0)
                                assert group == 0
                                assert config.keycode_mappings[keycode][level] == keysym
                                keysyms = set(filter(None, config.keycode_mappings[keycode]))
                                if len(keysyms) > 1:
                                    expected_numlock = bool(level) if "shift" not in held else True
                                    assert (numlock_modifier in modifiers) == expected_numlock, \
                                        f"{keysym!r} resolved with {modifiers}, selecting the wrong keypad level"
                                assert set(modifiers) - {numlock_modifier} == set(held), \
                                    f"{keysym!r} changed unrelated modifiers: {held} -> {modifiers}"
        finally:
            do_set_keymap("us", "", "", {})

    def test_keypad_shift_numlock_compatibility(self):
        # With numpad:pc, Shift+NumLock selects navigation. Keep the existing
        # Shift policy: clearing NumLock here would turn navigation into digits.
        from xpra.x11.xkbhelper import do_set_keymap
        from xpra.x11.bindings.keyboard import X11KeyboardBindings
        X11Keyboard = X11KeyboardBindings()
        try:
            config = windows_client_keymap("us")
            config.options = "numpad:pc"
            config.set_keymap()
            numlock_modifier = next(mod for mod, names in config.keynames_for_mod.items() if "Num_Lock" in names)
            for keysym in ("KP_Down", "KP_2", "KP_Begin", "KP_5", "KP_Up", "KP_8"):
                for held in (["shift"], ["shift", numlock_modifier], ["shift", "lock"], ["shift", "lock", numlock_modifier]):
                    with self.subTest(keysym=keysym, held=held), patch("xpra.x11.server.keyboard_config.SHIFT_LOCK", True):
                        modifiers = list(held)
                        config.pressed_translation = {}
                        keycode, group = config.get_keycode(0, keysym, True, modifiers,
                                                            X11Keyboard.parse_keysym(keysym), "", 0)
                        assert keycode > 0 and group == 0
                        assert set(modifiers) == set(held) | {numlock_modifier}, modifiers
        finally:
            do_set_keymap("us", "", "", {})

    def test_modifier_map_shared_keycode(self):
        # see #5125: with `us,de` and `us,ua`, keycode 108 is `Alt_R` in one group and `ISO_Level3_Shift` in the other,
        # adding it to both `mod1` and `mod5` made X11 reject the whole modifier map, leaving `mod5` empty
        from xpra.x11.xkbhelper import do_set_keymap
        from xpra.x11.bindings.keyboard import X11KeyboardBindings
        X11Keyboard = X11KeyboardBindings()
        try:
            for layout in ("us,de", "us,ua", "de,us", "us,ru"):
                with self.subTest(layout=layout):
                    windows_client_keymap(layout)
                    modifier_mappings = X11Keyboard.get_modifier_mappings()
                    log("%s: modifier mappings=%s", layout, modifier_mappings)
                    for mod in ("shift", "control", "mod1", "mod5"):
                        assert modifier_mappings.get(mod), f"{layout}: no keys for {mod!r} in {modifier_mappings}"
                    keycodes = [keycode for mappings in modifier_mappings.values() for keycode, _ in mappings]
                    assert len(keycodes) == len(set(keycodes)), \
                        f"{layout}: some keycodes are used by more than one modifier: {modifier_mappings}"
        finally:
            do_set_keymap("us", "", "", {})

    def test_keyval_group(self):
        # the last resort keyval lookup should honour the group the client sent,
        # and set the modifiers needed to reach the level the keysym is at
        from xpra.x11.xkbhelper import do_set_keymap, get_keyval_mappings
        from xpra.x11.server.keyboard_config import KeyboardConfig
        # two groups: `AltGr` and friends aside, group 1 is reached by switching layout
        do_set_keymap("us,de", "", "", {})
        keyval_mappings = get_keyval_mappings()
        assert 0 not in keyval_mappings, "NoSymbol must not be exposed as a usable keyval"
        # we need keysyms which live on a different keycode in each group,
        # otherwise we cannot tell which group was used:
        candidates = tuple(
            (keyval, groups) for keyval, groups in keyval_mappings.items()
            if len(groups) > 1 and len(set(entries[0][0] for entries in groups.values())) > 1
        )
        if not candidates:
            raise unittest.SkipTest("no keysym found on more than one group")
        config = KeyboardConfig()
        config.keyval_mappings = keyval_mappings
        # so that `mod5` can be toggled to reach the `AltGr` levels:
        config.compute_modifiers()
        # a keyname the server knows nothing about, so that every keyname lookup fails
        # and we always end up in the keyval fallback:
        keyname = "xpra_unmatched_keyname"
        levels_used = set()

        def press(keyval: int, group: int) -> tuple[int, int, int]:
            # returns the (keycode, group, level) the server would actually use
            modifiers: list[str] = []
            config.pressed_translation = {}
            keycode, rgroup = config.get_keycode(0, keyname, True, modifiers, keyval, "", group)
            mode = any(set(config.keynames_for_mod.get(mod, ())) & {"ISO_Level3_Shift", "Mode_switch"}
                       for mod in modifiers)
            level = int("shift" in modifiers) + 2 * int(mode)
            log("keyval %#x group %i: keycode=%i, group=%i, modifiers=%s, level=%i",
                keyval, group, keycode, rgroup, modifiers, level)
            levels_used.add(level)
            return keycode, rgroup, level

        for keyval, groups in candidates:
            for group, entries in groups.items():
                keycode, rgroup, level = press(keyval, group)
                assert rgroup == group, \
                    f"group {group} was not preserved for keyval {keyval:#x}, got {rgroup}"
                assert (keycode, level) in entries, \
                    f"keyval {keyval:#x} in group {group}: keycode {keycode} at level {level} " \
                    f"does not produce it, only {entries} do"
        # clients can send a group which does not exist on the server:
        # we should then fall back to the lowest group which has this keysym,
        # deterministically - and not to whichever one happens to come last
        missing_group = max(max(groups) for groups in keyval_mappings.values()) + 1
        for keyval, groups in candidates:
            lowest = min(groups)
            keycode, rgroup, level = press(keyval, missing_group)
            assert rgroup == lowest, \
                f"expected group {lowest} for keyval {keyval:#x} not in group {missing_group}, got {rgroup}"
            assert (keycode, level) in groups[lowest], \
                f"keyval {keyval:#x} in group {lowest}: keycode {keycode} at level {level} " \
                f"does not produce it, only {groups[lowest]} do"
        # the shifted and `AltGr` levels must have been exercised above,
        # or we would not be testing much:
        assert levels_used.issuperset({0, 1, 2}), f"only levels {levels_used} were tested"

    def test_keysym_aliases(self):
        # keysyms have more than one name and the layers do not agree on which one to use:
        # GDK says `Page_Up` and `AudioMute` where X11 says `Prior` and `XF86AudioMute`
        from gi.repository import Gdk  # @UnresolvedImport pylint: disable=import-outside-toplevel
        from xpra.x11.xkbhelper import (
            do_set_keymap, get_keycode_mappings, set_keycode_translation, canonical_keysym,
        )
        from xpra.x11.bindings.keyboard import X11KeyboardBindings
        from xpra.x11.server.keyboard_config import KeyboardConfig
        do_set_keymap("us", "", "", {})
        for keyname, expected in (
            ("Page_Up", "Prior"), ("Page_Down", "Next"), ("KP_Page_Up", "KP_Prior"),
            ("AudioMute", "XF86AudioMute"), ("0x1008ff12", "XF86AudioMute"), ("U+0041", "A"),
            # already the name the X11 server uses, or not a keysym name at all:
            ("Prior", "Prior"), ("a", "a"), ("", ""), ("\u2192", "\u2192"), ("xpra_unknown_keyname", "xpra_unknown_keyname"),
        ):
            canonical = canonical_keysym(keyname)
            assert canonical == expected, f"canonical_keysym({keyname!r})={canonical!r}, expected {expected!r}"

        # a GTK client which has no `x11_keycodes` to send (ie: running on wayland)
        # uses the GDK name for every keysym, both in its keymap and in its key events:
        X11Keyboard = X11KeyboardBindings()
        mappings = get_keycode_mappings()
        keycode_for_keyname: dict[str, int] = {}
        for keycode, keynames in mappings.items():
            for keyname in keynames:
                if keyname:
                    keycode_for_keyname.setdefault(keyname, keycode)
        client_keynames = {}
        for keyname in keycode_for_keyname:
            keyval = X11Keyboard.parse_keysym(keyname)
            client_keynames[keyname] = Gdk.keyval_name(keyval) or keyname
        aliased = tuple(keyname for keyname, cname in client_keynames.items() if keyname != cname)
        log("GDK names %i of the %i server keysyms differently: %s", len(aliased), len(client_keynames), aliased)
        assert aliased, "GDK agrees with X11 on the name of every keysym?"

        # none of its keymap entries should be dropped:
        client_keycodes = tuple(
            (X11Keyboard.parse_keysym(keyname), cname, keycode_for_keyname[keyname], 0, 0)
            for keyname, cname in client_keynames.items()
        )
        trans = set_keycode_translation({}, client_keycodes)
        missing = tuple(cname for cname in client_keynames.values() if not trans.get(cname))
        assert not missing, f"the client keymap entries for {missing} were dropped"

        # and its key events should resolve to the same keycode as the X11 name,
        # with no keyval for the last resort lookup to use:
        config = KeyboardConfig()
        config.update_keycode_mappings()

        def keycode_for(keyname: str) -> int:
            config.pressed_translation = {}
            return config.get_keycode(0, keyname, True, [], 0, "", 0)[0]

        for keyname, cname in client_keynames.items():
            keycode = keycode_for(cname)
            expected = keycode_for(keyname)
            assert keycode == expected, \
                f"the client name {cname!r} resolved to keycode {keycode}, " \
                f"but the server name {keyname!r} resolves to {expected}"

    def test_aliased_dead_key(self):
        # see #5057: a Windows French keyboard sends `AltGr+2` as `dead_perispomeni`,
        # which is another name for `dead_tilde`
        from xpra.x11.xkbhelper import get_keycode_mappings
        from xpra.x11.server.keyboard_config import KeyboardConfig

        def keysym_produced(config, keysym: str, client_keycode: int, modifiers: list[str]) -> str:
            config.pressed_translation = {}
            keycode, group = config.get_keycode(client_keycode, keysym, True, modifiers, 0xfe53, "", 0)
            keysyms = get_keycode_mappings().get(keycode, ())
            level = int("shift" in modifiers) + 4 * group
            for mod in modifiers:
                if set(config.keynames_for_mod.get(mod, ())) & {"ISO_Level3_Shift", "Mode_switch"}:
                    level += 2
            log("%r=%s, modifiers=%s, keysyms=%s, level=%i", keysym, keycode, modifiers, keysyms, level)
            return keysyms[level] if len(keysyms) > level else ""

        # `fr(oss)` has `dead_tilde` on the `AltGr` level of a key,
        # the plain `fr` layout does not have it at all:
        for variant in ("oss", ""):
            config = KeyboardConfig()
            config.query_struct = {}
            config.layout = "fr"
            config.variant = variant
            # the client's level for the dead key does not match the server's,
            # so the translation table only has a level-less entry for `dead_perispomeni`:
            config.keycodes = (
                (0xe9, "eacute", 49, 0, 0), (0xfe53, "dead_perispomeni", 50, 0, 0),
                (0xff55, "Page_Up", 33, 0, 0),
                (0xffe1, "Shift_L", 16, 0, 0), (0xffe3, "Control_L", 17, 0, 0),
                (0xffe9, "Alt_L", 18, 0, 0), (0xffea, "Alt_R", 165, 0, 0),
            )
            config.set_keymap()
            if not any("eacute" in keysyms for keysyms in get_keycode_mappings().values()):
                raise unittest.SkipTest("no French keymap available")
            produced = keysym_produced(config, "dead_perispomeni", 50, [])
            assert produced == "dead_tilde", f"fr({variant}): expected 'dead_tilde' but the server would produce {produced!r}"
            # the alias must not lose the modifiers of single level keys:
            modifiers = ["shift"]
            config.pressed_translation = {}
            config.get_keycode(33, "Page_Up", True, modifiers, 0xff55, "", 0)
            assert modifiers == ["shift"], f"fr({variant}): 'shift' was not preserved for 'Page_Up': {modifiers}"

    def test_keypad_duplicate_keysym(self):
        # see #5057: `fr(oss)` has `period` on the `Shift` level of both `<AB08>` and `<KPDL>`,
        # `Shift+;` must not be sent as `Shift+KP_Delete`
        from xpra.x11.xkbhelper import do_set_keymap, get_keycode_mappings
        from xpra.x11.server.keyboard_config import KeyboardConfig
        do_set_keymap("fr", "oss", "", {})
        mappings = get_keycode_mappings()
        main = [keycode for keycode, keysyms in mappings.items()
                if len(keysyms) > 1 and keysyms[1] == "period" and not keysyms[0].startswith("KP_")]
        keypad = [keycode for keycode, keysyms in mappings.items()
                  if len(keysyms) > 1 and keysyms[1] == "period" and keysyms[0].startswith("KP_")]
        if not main or not keypad:
            raise unittest.SkipTest("no French oss keymap available")
        config = KeyboardConfig()
        config.keycode_translation = {}
        config.map_all_keynames()
        keycode = config.keycode_translation.get(("period", 1))
        assert keycode in main, f"('period', 1) mapped to {keycode}, expected one of {main} and not the keypad {keypad}"
        assert config.keycode_translation.get("KP_Delete") in keypad

    @unittest.skipIf(OPENBSD, "Xvfb cannot set the exact keymap")
    def test_keymap_full(self):
        # a macOS client has many more keysyms missing from the server keymap than there are free keycodes,
        # and some keysyms we cannot use at all: control characters and undefined values
        from xpra.x11.xkbhelper import get_keycode_mappings, get_free_keycodes, canonical_keysym, SPARE_KEYCODES
        from xpra.x11.server.keyboard_config import KeyboardConfig
        missing = (
            "trademark", "EuroSign", "sterling", "cent", "infinity", "notequal", "ordfeminine", "periodcentered",
            "paragraph", "doubledagger", "endash", "emdash", "degree", "masculine", "oslash", "Oslash",
            "leftsinglequotemark", "rightsinglequotemark", "leftdoublequotemark", "rightdoublequotemark",
            "Greek_pi", "notsign", "Ograve", "Ocircumflex", "ae", "AE", "ellipsis", "Uacute", "guillemotleft",
            "guillemotright", "lessthanequal", "greaterthanequal", "macron", "division", "questiondown", "mu",
            "U+2044", "U+2039", "U+203A", "U+FB01", "U+FB02", "U+220F", "U+2206", "U+F8FF",
        )
        unusable = ("U+0010", "U+0005", "0x1", "0x9dbf910")
        config = KeyboardConfig()
        config.query_struct = {}
        config.layout = "us"
        config.keycodes = tuple((0, keysym, 100 + i, 0, 2) for i, keysym in enumerate(missing + unusable)) + (
            (0xffe1, "Shift_L", 56, 0, 0), (0xffe3, "Control_L", 59, 0, 0), (0xffe9, "Alt_L", 58, 0, 0),
        )
        config.set_keymap()
        mappings = get_keycode_mappings()
        if not any("a" in keysyms for keysyms in mappings.values()):
            raise unittest.SkipTest("no US keymap available")
        mapped = set(keysym for keysyms in mappings.values() for keysym in keysyms)
        for keysym in unusable:
            assert keysym not in mapped, f"unusable keysym {keysym!r} was added to the keymap"
        assert len(get_free_keycodes()) == SPARE_KEYCODES, f"expected {SPARE_KEYCODES} spare keycodes, got {get_free_keycodes()}"
        overflow = [keysym for keysym in missing if canonical_keysym(keysym) not in mapped]
        assert len(overflow) > SPARE_KEYCODES, f"not enough keysyms to fill the keymap: {overflow}"

        def press(keysym: str) -> int:
            config.pressed_translation = {}
            keycode = config.get_keycode(100 + missing.index(keysym), keysym, True, [], 0, "", 0)[0]
            assert keycode >= 0, f"no keycode for {keysym!r}"
            keysyms = get_keycode_mappings().get(keycode, ())
            assert canonical_keysym(keysym) in keysyms, f"{keysym!r} sent using keycode {keycode} which has {keysyms}"
            return keycode

        # hold the first one down while the others re-use the spare keycodes:
        held = press(overflow[0])
        config.keys_pressed[held] = overflow[0]
        for keysym in overflow[1:]:
            assert press(keysym) != held, f"{keysym!r} re-used the keycode of the key still pressed"
        # the keysyms we have replaced can be mapped again:
        del config.keys_pressed[held]
        for keysym in overflow:
            press(keysym)

    def test_native_keycode_keysym_mismatch(self):
        # A native client keymap can become stale, or omit the key event's keysym.
        # Do not send its numeric keycode if it produces a different server keysym.
        from xpra.x11.xkbhelper import do_set_keymap, get_keycode_mappings
        from xpra.x11.server.keyboard_config import KeyboardConfig
        do_set_keymap("us", "", "", {})
        mappings = get_keycode_mappings()
        keyname = "Prior"
        server_keycode = next((keycode for keycode, keysyms in mappings.items() if keyname in keysyms), 0)
        if not server_keycode:
            raise unittest.SkipTest(f"no {keyname!r} keycode in the server keymap")
        client_keycode = next(
            keycode for keycode, keysyms in mappings.items()
            if keycode != server_keycode and keyname not in keysyms
        )
        config = KeyboardConfig()
        config.x11_keycodes = {client_keycode: (keyname, )}
        config.keycode_mappings = mappings
        # This is the usual non-keycode-specific mapping, retained even if
        # the matching (client_keycode, keyname) entry is missing.
        config.keycode_translation = {keyname: server_keycode}
        keycode, group = config.get_keycode(client_keycode, keyname, True, [], 0, "", 0)
        assert keycode == server_keycode
        assert group == 0

    def test_keys_changed(self):
        # the lookup tables are derived from the server's keymap,
        # so they have to be re-derived when something inside the session changes it
        # (ie: `setxkbmap`, `xmodmap`, or an ibus engine switching layout)
        from xpra.x11.xkbhelper import get_keycode_mappings, do_set_keymap
        from xpra.x11.server.keyboard_config import KeyboardConfig
        do_set_keymap("us", "", "", {})
        config = KeyboardConfig()
        config.query_struct = {}
        config.layout = "us"
        # a non-X11 client (ie: HTML5) sends `keycodes` but no `x11_keycodes`,
        # so its keys are resolved against the server's keymap:
        config.keycodes = (
            (113, "q", 81, 0, 0), (81, "Q", 81, 0, 1),
            (0xffe1, "Shift_L", 16, 0, 0), (0xffe3, "Control_L", 17, 0, 0),
        )
        config.set_keymap()

        def get_keycode(keysym: str) -> int:
            config.pressed_translation = {}
            # `keyval` is left at zero to avoid the keyval fallback,
            # and the key is released so that missing keysyms are not allocated a keycode:
            return config.get_keycode(0, keysym, False, [], 0, "", 0)[0]

        assert get_keycode("adiaeresis") < 0, "'adiaeresis' should not be reachable with a 'us' layout"
        # something else changes the keymap from within the session:
        do_set_keymap("de", "", "", {})
        mappings = get_keycode_mappings()
        if not any("adiaeresis" in keysyms for keysyms in mappings.values()):
            raise unittest.SkipTest("no German keymap available")
        # until it is told about it, the config still describes the keymap we started with:
        assert config.keycode_mappings != mappings, "the keycode mappings should still be stale"
        assert get_keycode("adiaeresis") < 0, "'adiaeresis' should not be resolved from a stale keymap"
        config.keys_changed()
        assert config.keycode_mappings == mappings, "the keycode mappings were not refreshed"
        keycode = get_keycode("adiaeresis")
        assert "adiaeresis" in mappings.get(keycode, ()), \
            f"'adiaeresis' was resolved to keycode {keycode}: {mappings.get(keycode)}"

    def test_modifier_client_keycodes(self):
        # the modifier definitions we send to the clients must use the client's own keycodes:
        from xpra.x11.xkbhelper import do_set_keymap, get_keycode_mappings
        from xpra.x11.bindings.keyboard import X11KeyboardBindings  #@UnresolvedImport
        from xpra.x11.server.keyboard_config import KeyboardConfig
        # ie: macos keycodes
        client_keys = {
            "Shift_L": ("shift", 56), "Control_L": ("control", 59), "Control_R": ("control", 62),
            "Alt_L": ("mod1", 58), "Alt_R": ("mod1", 61), "Meta_L": ("mod1", 55), "Meta_R": ("mod1", 54),
        }
        do_set_keymap("us", "", "", {})
        config = KeyboardConfig()
        config.query_struct = {}
        config.layout = "us"
        config.keycodes = tuple((0, keysym, keycode, 0, 0) for keysym, (_, keycode) in client_keys.items())
        config.set_keymap()
        definitions = config.modifier_client_keycodes
        for keysym, (modifier, keycode) in client_keys.items():
            self.assertIn((keycode, keysym), definitions[modifier])
        # the client does not have this key:
        self.assertIn((0, "Super_L"), definitions["mod3"])
        for modifier, keydefs in definitions.items():
            for keycode, keysym in keydefs:
                self.assertIn(keycode, (0, client_keys.get(keysym, ("", 0))[1]), f"{keysym} for {modifier}")
        # older versions of xkeyboard-config have `Meta_L` and `Meta_R` on the `Alt` keys:

        def set_shared_keymap(*args) -> None:
            do_set_keymap(*args)
            for alt, meta in (("Alt_L", "Meta_L"), ("Alt_R", "Meta_R")):
                server_keycode = next(k for k, keysyms in get_keycode_mappings().items() if keysyms[0] == alt)
                X11KeyboardBindings().set_xmodmap([("keycode", server_keycode, [alt, meta])])

        with patch("xpra.x11.server.keyboard_config.do_set_keymap", set_shared_keymap):
            config.set_keymap()
        for keysym, (modifier, keycode) in client_keys.items():
            self.assertIn((keycode, keysym), config.modifier_client_keycodes[modifier])
        # native X11 clients can use the same keycodes as the server, or different ones:
        for control_keycode in (37, 97):
            config = KeyboardConfig()
            config.query_struct = {"rules": "evdev", "model": "pc105", "layout": "us"}
            config.layout = "us"
            config.x11_keycodes = {control_keycode: ("Control_L", ), 64: ("Alt_L", )}
            config.keycodes = ((0xffe3, "Control_L", control_keycode, 0, 0), (0xffe9, "Alt_L", 64, 0, 0))
            config.set_keymap()
            self.assertIn((control_keycode, "Control_L"), config.modifier_client_keycodes["control"])
            self.assertIn((64, "Alt_L"), config.modifier_client_keycodes["mod1"])

    def test_keys_changed_after_set_keymap(self):
        # setting a keymap ourselves also fires the `keys-changed` signal:
        # the x11 keyboard subsystem suppresses it whilst the new keymap is applied,
        # then calls `_keys_changed()` itself when the suppression timer expires.
        # So `keys_changed()` always runs just after `set_keymap()`,
        # and it must not undo anything `set_keymap()` had just set up.
        from copy import deepcopy
        from xpra.x11.xkbhelper import do_set_keymap
        from xpra.x11.server.keyboard_config import KeyboardConfig
        # (`modifier_map` is left out: `set_keymap()` never computes it,
        # `compute_modifier_map()` is what refreshes it from the parsed `mod_meanings`)
        attrs = (
            "keycode_translation", "keycode_mappings", "keyval_mappings", "keynames_for_mod",
            "keycodes_for_modifier_keynames", "modifier_client_keycodes", "mod_nuisance",
        )
        keycodes = (
            (113, "q", 81, 0, 0), (81, "Q", 81, 0, 1),
            (50, "2", 50, 0, 0), (34, "quotedbl", 50, 0, 1),
            (0xffe1, "Shift_L", 16, 0, 0), (0xffe3, "Control_L", 17, 0, 0),
            (0xffe9, "Alt_L", 18, 0, 0), (0xffea, "Alt_R", 165, 0, 0),
        )
        # with and without a native client keymap, since they build the translation differently:
        for x11_keycodes in ({}, {81: ("q", "Q"), 50: ("2", "quotedbl"), 16: ("Shift_L", )}):
            do_set_keymap("us", "", "", {})
            config = KeyboardConfig()
            config.query_struct = {}
            config.layout = "us"
            config.x11_keycodes = x11_keycodes
            config.keycodes = keycodes
            config.set_keymap()
            expected = {attr: deepcopy(getattr(config, attr)) for attr in attrs}
            config.keys_changed()
            for attr, value in expected.items():
                assert getattr(config, attr) == value, \
                    f"keys_changed() modified {attr!r} set up by set_keymap(), x11_keycodes={bool(x11_keycodes)}"
            # and it must settle: calling it again changes nothing at all
            expected = {attr: deepcopy(getattr(config, attr)) for attr in attrs + ("modifier_map", )}
            config.keys_changed()
            for attr, value in expected.items():
                assert getattr(config, attr) == value, f"keys_changed() is not idempotent for {attr!r}"


def main():
    # can only work with an X11 server
    if POSIX and not OSX:
        unittest.main()


if __name__ == '__main__':
    main()
