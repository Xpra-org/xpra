# This file is part of Xpra.
# Copyright (C) 2010 Nathaniel Smith <njs@pobox.com>
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
from collections.abc import Callable, Sequence

from xpra.platform.keyboard_base import KeyboardBase, log
from xpra.util.env import envbool
from xpra.util.str_fn import Ellipsizer

# from xpra.os_util import gi_import
# Gdk = gi_import("Gdk")
# Gdk.ModifierType.SHIFT_MASK: 1
# Gdk.ModifierType.LOCK_MASK: 2
# Gdk.ModifierType.SUPER_MASK: 67108864,
# Gdk.ModifierType.HYPER_MASK: 134217728,
# Gdk.ModifierType.META_MASK: 268435456,
# Gdk.ModifierType.CONTROL_MASK: 4,
# Gdk.ModifierType.MOD1_MASK: 8,
SHIFT_MASK = 1
LOCK_MASK = 2
SUPER_MASK = 67108864
HYPER_MASK = 134217728
META_MASK = 268435456
CONTROL_MASK = 4
MOD1_MASK = 8  # the "Option" key

NUM_LOCK_KEYCODE = 71  # HARDCODED!
# a key and the keys we want to translate it into when swapping keys
# (in a list with the best options first)
KEYS_TRANSLATION_OPTIONS: dict[str, list[str]] = {
    # try to swap with "Meta" first, fallback to "Alt":
    "Control_L": ["Meta_L", "Meta_R", "Alt_L", "Alt_R"],
    "Control_R": ["Meta_R", "Meta_L", "Alt_R", "Alt_L"],
    # "Meta" always swapped with "Control"
    "Meta_L": ["Control_L", "Control_R"],
    "Meta_R": ["Control_R", "Control_L"],
    # "Alt" to "Super" (or "Hyper") so we can distinguish it from "Meta":
    "Alt_L": ["Super_L", "Super_R", "Hyper_L", "Hyper_R"],
    "Alt_R": ["Super_R", "Super_L", "Hyper_R", "Hyper_L"],
}
# keys we always want to swap,
# irrespective of the swap-keys option:
ALWAYS_SWAP: list[str] = os.environ.get("XPRA_MACOS_KEYS_ALWAYS_SWAP", "Alt_L,Alt_R").split(",")
# turn this off if "Option" is only used for typing special characters:
OPTION_MODIFIER = envbool("XPRA_MACOS_OPTION_MODIFIER", True)

# data extracted from:
# https://support.apple.com/en-us/HT201794
# "How to identify keyboard localizations"
# maps Apple's names into standard X11 keyboard identifiers

APPLE_LAYOUTS: dict[str, str] = {
    "Arabic": "ar",
    "Belgian": "be",
    "Bulgarian": "bg",
    "Croatian": "cr",
    "Czech": "cz",
    "Danish": "dk",
    "Dutch": "nl",
    "British": "gb",
    "US": "us",
    "Finnish": "fi",
    "Swedish": "se",
    "French": "fr",
    "German": "de",
    "Greek": "gr",
    "Hungarian": "hu",
    # "Icelandic" : "is",
    "Israel": "il",
    "Italian": "it",
    "Japanese": "jp",
    "Korean": "ko",
    "Norwegian": "no",
    "Portugese": "po",
    "Romanian": "ro",
    "Russian": "ru",
    "Slovak": "sl",
    "Spanish": "es",
    # "Swiss"     : "ch",
    "Taiwanese": "tw",
    "Thai": "th",
    "Turkey": "tr",
}


def fake_key(keycode: int, press: bool) -> None:
    import Quartz.CoreGraphics as CG
    e = CG.CGEventCreateKeyboardEvent(None, keycode, press)
    log("fake_key(%s, %s)", keycode, press)
    # CGEventSetFlags(keyPress, modifierFlags)
    # modifierFlags: kCGEventFlagMaskShift, ...
    CG.CGEventPost(CG.kCGSessionEventTap, e)
    # this causes crashes, don't do it!
    # CG.CFRelease(e)


class CGFakeKeyboard:

    @staticmethod
    def press_key(keycode: int, press: bool) -> None:
        fake_key(keycode, press)

    @staticmethod
    def clear_keys_pressed(keycodes) -> None:
        log("clear_keys_pressed(%s) not implemented yet", keycodes)

    @staticmethod
    def set_repeat_rate(self, delay: int, interval: int) -> None:
        """
        This can't be done?
        The closest I can find is:
        `defaults write NSGlobalDomain KeyRepeat -int <rate_value>`
        `defaults write NSGlobalDomain InitialKeyRepeat -int <delay_value>`
        But this requires the user to logout and then log back in again!
        """

    @staticmethod
    def get_keycodes_down() -> Sequence[int]:
        return ()

    @staticmethod
    def get_layout_group() -> int:
        return 0


def get_keyboard_device():
    return CGFakeKeyboard()


class Keyboard(KeyboardBase):
    """
        Switch Meta and Control
    """

    def init_vars(self) -> None:
        super().init_vars()
        self.swap_keys = True
        self.super_modifier = ""
        self.hyper_modifier = ""
        self.num_lock_modifier = ""
        self.num_lock_state = True
        self.num_lock_keycode = NUM_LOCK_KEYCODE
        self.key_translations: dict[str, tuple[int, str]] = {}

    def __repr__(self):
        return "darwin.Keyboard"

    def get_all_x11_layouts(self) -> dict[str, str]:
        x11_layouts: dict[str, str] = {}
        for name, layout in APPLE_LAYOUTS.items():
            x11_layouts[layout] = name
        return x11_layouts

    def get_layout_spec(self) -> tuple[str, str, Sequence[str], str, Sequence[str], str]:
        model = ""
        layout = "us"
        layouts = ["us"]
        variant = ""
        variants = []
        options = ""
        try:
            from AppKit import NSTextInputContext, NSTextView
            text_input_context = NSTextInputContext.alloc()
            view = NSTextView.new()
            text_input_context.initWithClient_(view)
            current_keyboard = text_input_context.selectedKeyboardInputSource()
            code = APPLE_LAYOUTS.get(current_keyboard.split(".")[-1])
            log("get_layout_spec() current_keyboard=%s, code=%s", current_keyboard, code)
            all_keyboards = text_input_context.keyboardInputSources()
            log("get_layout_spec() other keyboards=%s", Ellipsizer(all_keyboards))
            if code:
                layout = code
            if all_keyboards:
                layouts = []
                for k in all_keyboards:
                    if code := APPLE_LAYOUTS.get(k.split(".")[-1]):
                        layouts.append(code)
                if not layouts:
                    layouts.append("us")
            else:
                if code and code not in layouts:
                    layouts.insert(0, code)
            log("get_layout_spec() view=%r, input_context=%s", view, text_input_context)
            log("get_layout_spec() layout=%s, layouts=%s", layout, layouts)
        except Exception as e:
            log("get_layout_spec()", exc_info=True)
            log.error("Error querying keyboard layout:")
            log.estr(e)
        return model, layout, layouts, variant, variants, options

    def get_keymap_modifiers(self) -> tuple[dict, list[str], list[str]]:
        """
            Override superclass so we can tell the server
            that 'control' will also be missing from non key events modifiers
        """
        return {}, [], ["lock", "control"]

    def set_modifier_mappings(self, mappings: dict[str, str]) -> None:
        super().set_modifier_mappings(mappings)
        self.super_modifier = self.modifier_keys.get("Super_L") or self.modifier_keys.get("Super_R") or ""
        self.hyper_modifier = self.modifier_keys.get("Hyper_L") or self.modifier_keys.get("Hyper_R") or ""
        self.num_lock_modifier = self.modifier_keys.get("Num_Lock") or ""
        log("set_modifier_mappings(%s) super=%s, hyper=%s, numlock=%s", mappings,
            self.super_modifier, self.hyper_modifier, self.num_lock_modifier)
        # find the keysyms and keycodes to use for each key we may translate:
        self.key_translations = {}
        for orig_keysym, keysyms in KEYS_TRANSLATION_OPTIONS.items():
            new_def = self.find_translation(keysyms)
            if new_def is not None:
                self.key_translations[orig_keysym] = new_def
        log("set_modifier_mappings(..) swap keys translations=%s", self.key_translations)

    def find_translation(self, keysyms):
        log("find_translation(%s)", keysyms)
        new_def = None
        # ie: keysyms : ["Meta_L", "Alt_L"]
        for keysym in keysyms:
            # ie: "Alt_L":
            keycodes_defs = self.modifier_keycodes.get(keysym)
            log("modifier_keycodes(%s)=%s", keysym, keycodes_defs)
            if not keycodes_defs:
                # keysym not found
                continue
            # ie: [(55, 'Alt_L'), (58, 'Alt_L'), 'Alt_L']
            for keycode_def in keycodes_defs:
                if isinstance(keycode_def, str):  # ie: 'Alt_L'
                    # no keycode found, but better than nothing:
                    new_def = 0, keycode_def  # ie: (0, 'Alt_L')
                    continue
                # an int alone is the keycode:
                if isinstance(keycode_def, int):
                    if keycode_def > 0:
                        # exact match, use it:
                        return keycode_def, keysym
                    new_def = 0, keysym
                    continue
                # below is for compatibility with older servers,
                # (we may be able to remove some of this code already)
                # look for a tuple of (keycode, keysym):
                if not isinstance(keycode_def, (list, tuple)):
                    continue
                if len(keycode_def) != 2:
                    continue
                if not (isinstance(keycode_def[0], int) and isinstance(keycode_def[1], str)):
                    continue
                if keycode_def[0] == 0:
                    new_def = keycode_def
                    continue
                # found a valid keycode, use this one:
                return keycode_def  # ie: (55, 'Alt_L')
        return new_def

    def get_modifier(self, name: str, default="") -> str:
        # use the modifier of the key that `process_key_event` will send:
        for keysym in (f"{name}_L", f"{name}_R"):
            if self.swap_keys or keysym in ALWAYS_SWAP:
                _, keysym = self.key_translations.get(keysym, (0, keysym))
            if modifier := self.modifier_keys.get(keysym):
                return modifier
        return default

    def mask_to_names(self, mask) -> list[str]:
        # the defaults are for servers that did not send their modifier definitions
        modmap = {
            SHIFT_MASK: "shift",
            LOCK_MASK: "lock",
            SUPER_MASK: self.super_modifier,
            HYPER_MASK: self.hyper_modifier,
            META_MASK: self.get_modifier("Meta", "control" if self.swap_keys else ""),
            CONTROL_MASK: self.get_modifier("Control", "control"),
            MOD1_MASK: self.get_modifier("Alt", "mod1") if OPTION_MODIFIER else "",
        }
        names = []
        for modmask, modname in modmap.items():
            if (mask & modmask) and modname and modname not in names:
                names.append(modname)
        # don't trust GTK with numlock:
        if self.num_lock_modifier:
            if self.num_lock_state and self.num_lock_modifier not in names:
                names.append(self.num_lock_modifier)
            elif not self.num_lock_state and self.num_lock_modifier in names:
                names.remove(self.num_lock_modifier)
        log("mask_to_names(%s)=%s swap_keys=%s, modmap=%s, num_lock_state=%s, num_lock_modifier=%s",
            mask, names, self.swap_keys, modmap, self.num_lock_state, self.num_lock_modifier)
        return names

    def process_key_event(self, send_key_action_cb: Callable, wid: int, key_event) -> None:
        if self.swap_keys or key_event.keyname in ALWAYS_SWAP:
            if trans := self.key_translations.get(key_event.keyname):
                log("swap keys: translating key '%s' to %s", key_event, trans)
                key_event.keycode, key_event.keyname = trans
        if key_event.keycode == self.num_lock_keycode:
            if not key_event.pressed:
                log("toggling numlock")
                self.num_lock_state = not self.num_lock_state
                try:
                    from xpra.platform.darwin.menu import getOSXMenuHelper
                except ImportError:
                    pass
                else:
                    getOSXMenuHelper().update_numlock(self.num_lock_state)
            # do not forward the "Escape" key that numlock usually comes up as
            return
        send_key_action_cb(wid, key_event)
