# This file is part of Xpra.
# Copyright (C) 2011 Serviware (Arthur Huillet, <ahuillet@serviware.com>)
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import hashlib
from collections.abc import Sequence
from typing import Any

from xpra.util.objects import typedict
from xpra.util.str_fn import csv, Ellipsizer
from xpra.keyboard.common import keymap_str
from xpra.util.env import envbool
from xpra.x11.error import xsync, xlog
from xpra.keyboard.mask import (
    DEFAULT_MODIFIER_NUISANCE, DEFAULT_MODIFIER_MEANINGS, DEFAULT_MODIFIER_NUISANCE_KEYNAMES, mask_to_names,
)
from xpra.server.keyboard_config_base import KeyboardConfigBase
from xpra.x11.xkbhelper import (
    do_set_keymap, set_all_keycodes, set_keycode_translation,
    get_modifiers_from_meanings, get_modifiers_from_keycodes,
    clear_modifiers, set_modifiers, map_missing_modifiers, map_missing_keysyms,
    clean_keyboard_state, get_keycode_mappings, get_keyval_mappings, canonical_keysym,
    get_free_keycodes, is_usable_keysym,
    DEBUG_KEYSYMS, grok_modifier_map,
)
from xpra.x11.bindings.keyboard import X11KeyboardBindings
from xpra.x11.bindings.test import XTestBindings
from xpra.log import Logger

log = Logger("keyboard")
verboselog = Logger("keyboard", "verbose")

XTest = XTestBindings()
X11Keyboard = X11KeyboardBindings()

MAP_MISSING_MODIFIERS: bool = envbool("XPRA_MAP_MISSING_MODIFIERS", True)
SHIFT_LOCK: bool = envbool("XPRA_SHIFT_LOCK", False)
VERIFY_MODIFIERS: bool = envbool("XPRA_VERIFY_MODIFIERS", True)

# `Mode_switch` is included because `grp:caps_switch` binds SetGroup(+1) to it.
# A key that has only `Mode_switch` is AltGr; `is_group_switch_keysyms` leaves that on the level path.
GROUP_SWITCH_KEYSYMS = frozenset((
    "ISO_Next_Group", "ISO_Prev_Group", "ISO_First_Group", "ISO_Last_Group",
    "ISO_Group_Shift", "ISO_Group_Latch", "ISO_Group_Lock",
    "Mode_switch",
))


def is_group_switch_keysyms(names: Sequence[str]) -> bool:
    """
    True when these server keysyms perform an XKB group action.
    `grp:caps_switch` keeps `Caps_Lock` on Caps and uses `Mode_switch` for SetGroup(+1).
    `Mode_switch` without `Caps_Lock` is AltGr, not a group switch.
    """
    keysyms = names or ()
    matched = GROUP_SWITCH_KEYSYMS.intersection(keysyms)
    # Mode_switch alone is AltGr. It switches groups only when Caps_Lock shares the key.
    bare_mode_switch = matched <= {"Mode_switch"} and "Caps_Lock" not in keysyms
    return bool(matched) and not bare_mode_switch

ALL_X11_MODIFIERS: dict[str, int] = {
    "shift": 0,
    "lock": 1,
    "control": 2,
    "mod1": 3,
    "mod2": 4,
    "mod3": 5,
    "mod4": 6,
    "mod5": 7,
}


def kmlog(keyname: str, msg: str, *args) -> None:
    """ logs at info level is we are debugging this keyname """
    if keyname in DEBUG_KEYSYMS:
        lfn = log.info
    else:
        lfn = log
    lfn(msg, *args)


def get_levels(mode: bool, shift: bool, group: bool) -> list[int]:
    levels: list[int] = []

    # try both boolean options, current one first:
    def pair(bval: bool) -> tuple[int, int]:
        return int(bval), int(not bval)

    # try to preserve the mode (harder to toggle):
    for m in pair(mode):
        # try to preserve shift state:
        for s in pair(shift):
            # group is comparatively easier to toggle (one function call):
            for g in pair(group):
                level = int(g) * 4 + int(m) * 2 + int(s) * 1
                levels.append(level)
    return levels


class KeyboardConfig(KeyboardConfigBase):
    def __init__(self):
        super().__init__()
        self.raw: bool = False
        self.query_struct = None
        self.modifier_map: dict[str, int] = {}
        self.mod_meanings = {}
        self.mod_managed: list[str] = []
        self.mod_pointermissing: list[str] = []
        self.mod_nuisance: set[str] = set(DEFAULT_MODIFIER_NUISANCE)
        self.keycodes = ()
        self.x11_keycodes = {}
        self.layout = ""
        self.variant = ""
        self.options = ""
        self.layout_groups = False

        # this is shared between clients!
        self.keys_pressed = {}
        # these are derived by calling set_keymap:
        self.keynames_for_mod: dict[str, list[str]] = {}
        self.keycode_translation = {}
        self.keycodes_for_modifier_keynames: dict[str, list[int]] = {}
        self.modifier_client_keycodes: dict[str, list] = {}
        self.keycode_mappings: dict[int, list[str]] = {}
        self.keyval_mappings = {}
        self.groups = 1
        # keycodes mapped by `allocate_keycode`, least recently used first:
        self.dynamic_keycodes: dict[int, str] = {}

        self.backend = ""
        self.backend_engine = ""

        with xlog:
            self.map_all_keynames()
        self.compute_modifiers(True)
        self.compute_modifier_map()

    def __repr__(self):
        return "KeyboardConfig(%s / %s / %s)" % (self.layout, self.variant, self.options)

    def get_info(self) -> dict[str, Any]:
        info = super().get_info()
        # keycodes:
        if self.keycode_translation:
            ksinfo = info.setdefault("keysym", {})
            kssinf = info.setdefault("keysyms", {})
            kcinfo = info.setdefault("keycode", {})
            for kc, keycode in self.keycode_translation.items():
                if isinstance(kc, tuple):
                    a, b = kc
                    if isinstance(a, int):
                        client_keycode, keysym = a, b
                        ksinfo.setdefault(keysym, {})[client_keycode] = keycode
                        kcinfo.setdefault(client_keycode, {})[keysym] = keycode
                    elif isinstance(b, int):
                        keysym, index = a, b
                        kssinf.setdefault(keycode, []).append((index, keysym))
                else:
                    kcinfo[kc] = keycode
        if self.keycodes:
            i = 0
            kminfo = info.setdefault("keymap", {})
            for keyval, name, keycode, group, level in self.keycodes:
                kminfo[i] = (keyval, name, keycode, group, level)
                i += 1
        # modifiers:
        modinfo: dict[str, dict[str, Any]] = {}
        if self.modifier_client_keycodes:
            for mod, keys in self.modifier_client_keycodes.items():
                modinfo.setdefault(mod, {})["client_keys"] = keys
        if self.keynames_for_mod:
            for mod, keys in self.keynames_for_mod.items():
                modinfo.setdefault(mod, {})["keys"] = tuple(keys)
        if self.keycodes_for_modifier_keynames:
            for mod, keys in self.keycodes_for_modifier_keynames.items():
                modinfo.setdefault(mod, {})["keycodes"] = tuple(keys)
        if self.mod_meanings:
            for mod, mod_name in self.mod_meanings.items():
                modinfo[mod] = mod_name
        info["x11_keycode"] = self.x11_keycodes
        for x in ("layout", "variant", "options", "mod_managed", "mod_pointermissing", "raw", "layout_groups"):
            if v := getattr(self, x):
                info[x] = v
        modsinfo = {
            "nuisance": tuple(self.mod_nuisance or []),
        }
        info.update({
            "modifier": modinfo,
            "modifiers": modsinfo,
            "keys-pressed": self.keys_pressed,
        })
        # this would need to always run in the UI thread:
        # info["state"] = {
        #    "modifiers" : self.get_current_mask(),
        #    }
        log("keyboard info: %s", Ellipsizer(info))
        verboselog("full keyboard info: %s", info)
        return info

    def apply(self, translate_only=False) -> None:
        self.apply_backend()
        self.set_keymap(translate_only)

    def apply_backend(self) -> None:
        if self.backend == "ibus" and self.backend_engine:
            from xpra.keyboard.ibus import set_engine, get_engine_layout_spec
            if set_engine(self.backend_engine):
                ibuslog = Logger("ibus")
                ibuslog(f"ibus set engine to {self.backend_engine!r}")
                layout, variant, options = get_engine_layout_spec()
                ibuslog(f"ibus layout: {layout} {variant=}, {options=}")

    def parse(self, props: typedict) -> int:
        # only used for the `keyboard-config` packet, which sends the attributes at the top level,
        # whereas the hello packet nests them all in a `keymap` dictionary:
        if "keymap" not in props:
            props = typedict({"keymap": dict(props)})
        return self.parse_layout(props) + self.parse_options(props) + self.parse_backend(props)

    def parse_layout(self, props: typedict) -> int:
        """ used by both process_hello and process_keymap """
        keymap_dict = typedict(props.dictget("keymap")) or props
        layout = keymap_str(keymap_dict, "layout", "us")
        variant = keymap_str(keymap_dict, "variant")
        options = keymap_str(keymap_dict, "options")
        mods = int(layout != self.layout) + int(variant != self.variant) + int(options != self.options)
        log("parse_layout(..)=%i layout: %r vs %r, variant: %r vs %r, options: %r vs %r",
            mods, self.layout, layout, self.variant, variant, self.options, options)
        self.layout = layout
        self.variant = variant
        self.options = options
        return mods

    def parse_options(self, props: typedict) -> int:
        """ used by both process_hello and process_keymap
            to set the keyboard attributes """
        super().parse_options(props)
        modded = {}
        # clients version 4.4 and later use a 'keymap' substructure:
        keymap_dict = typedict(props.dictget("keymap"))

        def parse_option(name, parse_fn, old_parse_fn, *parse_args):
            cv = getattr(self, name)
            if keymap_dict:
                nv = parse_fn(name, *parse_args)
            else:
                nv = old_parse_fn("xkbmap_%s" % name, *parse_args)
            if cv != nv:
                setattr(self, name, nv)
                modded[name] = nv

        # lists:
        parse_option("keycodes", keymap_dict.tupleget, props.tupleget)
        # dicts:
        for x in ("mod_meanings", "x11_keycodes", "query_struct"):
            parse_option(x, keymap_dict.dictget, props.dictget, {})
        # lists of strings:
        for x in ("mod_managed", "mod_pointermissing"):
            parse_option(x, keymap_dict.strtupleget, props.strtupleget)
        parse_option("raw", keymap_dict.boolget, props.boolget)
        parse_option("layout_groups", keymap_dict.boolget, props.boolget, True)
        log("parse_options(..) modified %s", Ellipsizer(modded))
        return len(modded)

    def parse_backend(self, props: typedict) -> int:
        keymap_dict = typedict(props.dictget("keymap")) or props
        backend = keymap_dict.strget("backend")
        # the client calls it `backend_name`:
        backend_engine = keymap_dict.strget("backend_name")
        mods = int(backend != self.backend) + int(backend_engine != self.backend_engine)
        self.backend = backend
        self.backend_engine = backend_engine
        return mods

    def get_hash(self) -> str:
        """
            This hash will be different whenever the keyboard configuration changes.
        """
        m = hashlib.sha256()

        def hashadd(name: str, v) -> None:
            log("hashadd(%s, %r)", name, v)
            m.update(("/%s" % str(v)).encode("utf8"))

        hashadd("base", super().get_hash())
        for name, value in {
            "raw": self.raw,
            "mod-meanings": self.mod_meanings,
            "mod-pointermissing": self.mod_pointermissing,
            "keycodes": self.keycodes,
            "x11-keycodes": self.x11_keycodes,
        }.items():
            hashadd(name, value)
        if self.query_struct:
            # flatten the dict in a predicatable order:
            for k in sorted(self.query_struct.keys()):
                hashadd(k, self.query_struct.get(k))
        return "%s/%s/%s/%s" % (self.layout, self.variant, self.options, m.hexdigest())

    def compute_modifiers(self, initial=False) -> None:
        log("compute_modifiers() raw=%s", self.raw)
        if self.raw:
            with xsync:
                mod_mappings = X11Keyboard.get_modifier_mappings()
            self.mod_meanings = {}
            self.keycodes_for_modifier_keynames = {}
            for mod, mod_defs in mod_mappings.items():
                for mod_def in mod_defs:
                    for v in mod_def:
                        if isinstance(v, int):
                            l = self.keycodes_for_modifier_keynames.setdefault(mod, [])
                        else:
                            self.mod_meanings[v] = mod
                            l = self.keynames_for_mod.setdefault(mod, [])
                        if v not in l:
                            l.append(v)
        else:
            verboselog("compute_modifiers() mod_meanings=%s, keycodes=%s",
                       Ellipsizer(self.mod_meanings), Ellipsizer(self.keycodes))
            verboselog("compute_modifiers() mod_meanings=%s", self.mod_meanings)
            verboselog("compute_modifiers() keycodes=%s", self.keycodes)
            if self.mod_meanings:
                # Unix-like OS provides modifier meanings:
                self.keynames_for_mod = get_modifiers_from_meanings(self.mod_meanings)
            elif self.keycodes:
                # non-Unix-like OS provides just keycodes for now:
                self.keynames_for_mod = get_modifiers_from_keycodes(self.keycodes, MAP_MISSING_MODIFIERS)
                if MAP_MISSING_MODIFIERS:
                    with xlog:
                        map_missing_modifiers(self.keynames_for_mod)
            else:
                if not initial:
                    log.info("client did not supply any modifier definitions, using defaults")
                self.keynames_for_mod = get_modifiers_from_meanings(DEFAULT_MODIFIER_MEANINGS)
                if MAP_MISSING_MODIFIERS:
                    with xlog:
                        map_missing_modifiers(self.keynames_for_mod)
        log("compute_modifiers() keynames_for_mod=%s", self.keynames_for_mod)
        log("compute_modifiers() keycodes_for_modifier_keynames=%s", self.keycodes_for_modifier_keynames)
        log("compute_modifiers() mod_meanings=%s", self.mod_meanings)

    def compute_modifier_keynames(self) -> None:
        self.keycodes_for_modifier_keynames = {}
        self.mod_nuisance = set(DEFAULT_MODIFIER_NUISANCE)
        if self.keynames_for_mod:
            with xsync:
                keysym_mappings = X11Keyboard.get_keysym_mappings()
            for modifier, keynames in self.keynames_for_mod.items():
                for keyname in keynames:
                    if keyname in DEFAULT_MODIFIER_NUISANCE_KEYNAMES:
                        self.mod_nuisance.add(modifier)
                    keyval = X11Keyboard.parse_keysym(keyname)
                    log("keyval(%s)=%s", keyname, keyval)
                    if keyval == 0:
                        log.error("Error: no keyval found for keyname %r (modifier %r)", keyname, modifier)
                        continue
                    keycodes = keysym_mappings.get(keyval, ())
                    for keycode in keycodes:
                        l = self.keycodes_for_modifier_keynames.setdefault(keyname, [])
                        if keycode not in l:
                            l.append(keycode)
        log("compute_modifier_keynames: keycodes_for_modifier_keynames=%s",
            self.keycodes_for_modifier_keynames)

    def compute_client_modifier_keycodes(self) -> None:
        """ The keycodes for all modifiers (those are *client* keycodes!) """
        with log.trap_error("Error computing client modifier keycodes"):
            server_mappings = X11Keyboard.get_modifier_mappings()
            log("compute_client_modifier_keycodes() server mappings=%s", server_mappings)
            # update the mappings to use the keycodes the client knows about:
            reverse_trans = {}
            for k, v in self.keycode_translation.items():
                reverse_trans[v] = k
            self.modifier_client_keycodes = {}
            self.mod_nuisance = set(DEFAULT_MODIFIER_NUISANCE)
            for modifier, keys in server_mappings.items():
                # ie: modifier=mod3, keys=[(115, 'Super_L'), (116, 'Super_R'), (127, 'Super_L')]
                client_keydefs = []
                for keycode, keysym in keys:
                    # ie: keycode=115, keysym=Super_L
                    client_def = reverse_trans.get(keycode, (0, keysym))
                    # ie: client_def = (99, Super_L)
                    # ie: client_def = Super_L
                    # ie: client_def = (0, Super_L)
                    if isinstance(client_def, (list, tuple)):
                        # ie:
                        # keycode, keysym:
                        #  client_def = (99, Super_L)
                        # or keysym, level:
                        #  client_def = (Super_L, 1)
                        client_keydefs.append(client_def)
                    elif client_def == keysym:
                        # ie: client_def = Super_L
                        client_keydefs.append((keycode, keysym))
                    # record nuisacnde modifiers:
                    if keysym in DEFAULT_MODIFIER_NUISANCE_KEYNAMES:
                        self.mod_nuisance.add(modifier)
                self.modifier_client_keycodes[modifier] = client_keydefs
            log("compute_client_modifier_keycodes() mappings=%s", self.modifier_client_keycodes)
            log("compute_client_modifier_keycodes() mod nuisance=%s", self.mod_nuisance)

    def compute_modifier_map(self) -> None:
        with xlog:
            self.modifier_map = grok_modifier_map(self.mod_meanings)
        log("modifier_map(%s)=%s", self.mod_meanings, self.modifier_map)

    def is_modifier(self, keycode: int) -> bool:
        for mod, keys in self.keycodes_for_modifier_keynames.items():
            if keycode in keys:
                log("is_modifier(%s) found modifier: %s", keycode, mod)
                return True
        log("is_modifier(%s) not found", keycode)
        return False

    def set_keymap(self, translate_only=False) -> None:
        if not self.enabled:
            return
        log("set_keymap(%s) layout=%r, variant=%r, options=%r, query-struct=%r",
            translate_only, self.layout, self.variant, self.options, self.query_struct, backtrace=True)
        if translate_only or not self.keycodes:
            self.keycode_translation = set_keycode_translation(self.x11_keycodes, self.keycodes)
            self.map_all_keynames()
            self.add_loose_matches()
            self.compute_modifiers()
            self.compute_modifier_keynames()
            self.compute_client_modifier_keycodes()
            self.update_keycode_mappings()
            self.update_keyval_mappings()
            return

        with xlog:
            clean_keyboard_state()
            do_set_keymap(self.layout, self.variant, self.options, self.query_struct)
        self.dynamic_keycodes = {}
        log("set_keymap: query_struct=%r", self.query_struct)
        with xlog:
            # first clear all existing modifiers:
            clean_keyboard_state()

            if not self.raw:
                clear_modifiers()
                clean_keyboard_state()

                # now set all the keycodes:
                # first compute the modifier maps as this may have an influence
                # on the keycode mappings (at least for the from_keycodes case):
                self.compute_modifiers()
                # key translation:
                if self.x11_keycodes and self.query_struct:
                    # native full mapping of all keycodes:
                    self.keycode_translation = set_all_keycodes(self.x11_keycodes, self.keycodes,
                                                                False, self.keynames_for_mod)
                elif self.keycodes:
                    # if the client does not provide a full native keymap with all the keycodes,
                    # try to preserve the initial server keycodes and translate the client keycodes instead:
                    # (used by non X11 clients like osx,win32 or HTML5)
                    # (do not merge with the previous translation table:
                    # `do_set_keymap` has just replaced the keymap it was built from)
                    map_missing_keysyms(self.keycodes)
                    self.keycode_translation = set_keycode_translation(self.x11_keycodes, self.keycodes)
                else:
                    self.keycode_translation = {}
                self.map_all_keynames()

                # now set the new modifier mappings:
                clean_keyboard_state()
                log("going to set modifiers, mod_meanings=%s, len(keycodes)=%s, keynames_for_mod=%s",
                    self.mod_meanings, len(self.keycodes or []), self.keynames_for_mod)
                if self.keynames_for_mod:
                    set_modifiers(self.keynames_for_mod)
                log("keynames_for_mod=%s", self.keynames_for_mod)
                self.compute_modifier_keynames()
            else:
                self.keycode_translation = {}
                log("keyboard raw mode, keycode translation left empty")
                self.compute_modifiers()

            self.compute_client_modifier_keycodes()
            log("keyname_for_mod=%s", self.keynames_for_mod)
            clean_keyboard_state()
            self.update_keycode_mappings()
            self.update_keyval_mappings()
            self.add_loose_matches()

    def add_loose_matches(self) -> None:
        # add lowercase versions of all keynames
        for key, keycode in tuple(self.keycode_translation.items()):
            if isinstance(key, str) and not key.islower():
                low = key.lower()
                if not self.keycode_translation.get(low):
                    self.keycode_translation[low] = keycode

    def set_default_keymap(self) -> None:
        """
        assign a default keymap based on the current X11 server keymap
        sets up the translation tables,
        so we can look up keys without setting a client keymap.
        """
        if not self.enabled:
            return
        with xsync:
            clean_keyboard_state()
            self.keycode_translation = {}
            self.map_all_keynames()
            log("set_default_keymap: keycode_translation=%s", self.keycode_translation)
            # modifiers:
            self.keynames_for_mod = {}
            # ie: {'control': [(37, 'Control_L'), (105, 'Control_R')], ...}
            mod_mappings = X11Keyboard.get_modifier_mappings()
            log("set_default_keymap: using modifier mappings=%s", mod_mappings)
            for modifier, mappings in mod_mappings.items():
                keynames = []
                for m in mappings:  # ie: (37, 'Control_L'), (105, 'Control_R')
                    if len(m) == 2:
                        keynames.append(m[1])  # ie: 'Control_L'
                self.keynames_for_mod[modifier] = keynames
            self.compute_modifier_keynames()
            self.compute_client_modifier_keycodes()
            log("set_default_keymap: keynames_for_mod=%s", self.keynames_for_mod)
            log("set_default_keymap: keycodes_for_modifier_keynames=%s", self.keycodes_for_modifier_keynames)
            log("set_default_keymap: modifier_map=%s", self.modifier_map)
            self.update_keycode_mappings()
            self.update_keyval_mappings()

    def map_all_keynames(self) -> None:
        log("map_all_keynames()")
        keycode_to_keynames = get_keycode_mappings()
        default_for_keyname: dict[str, tuple[str | int, int, bool]] = {}

        def is_keypad(keynames) -> bool:
            # the keypad keysyms are the `0xff80` to `0xffbd` range, and their names all start with `KP_`:
            return bool(keynames) and str(keynames[0]).startswith("KP_")

        # process the keypad keys first, so that the main keys override them
        # when a keysym is found at the same level on both:
        # ie: `fr(oss)` has `period` on the `Shift` level of `KP_Delete`, as well as on the main keyboard
        # (`sorted` is stable, so the other keycodes remain in keycode order)
        for keycode, keynames in sorted(keycode_to_keynames.items(), key=lambda item: not is_keypad(item[1])):
            keypad = is_keypad(keynames)
            for i, keyname in enumerate(keynames):
                self.keycode_translation[(keyname, i)] = keycode
                if keyname in DEBUG_KEYSYMS:
                    log.info("set_default_keymap: %s=%s", (keyname, i), keycode)
                kd = default_for_keyname.get(keyname)
                # prefer keycodes that have the lowest level+mode, then the main keyboard:
                if kd is None or (i, keypad) < (kd[1], kd[2]):
                    default_for_keyname[keyname] = (keycode, i, keypad)
        for keyname, kd in default_for_keyname.items():
            keycode = kd[0]
            if not self.keycode_translation.get(keyname):
                self.keycode_translation[keyname] = keycode
            if keyname in DEBUG_KEYSYMS:
                log.info("set_default_keymap: %s=%s", keyname, keycode)

    def update_keycode_mappings(self) -> None:
        self.keycode_mappings = get_keycode_mappings()

    def update_keyval_mappings(self) -> None:
        self.keyval_mappings = get_keyval_mappings()
        self.groups = len({group for group_mapping in self.keyval_mappings.values() for group in group_mapping}) or 1

    def keys_changed(self) -> None:
        """
        The X11 keymap has changed underneath us:
        `setxkbmap` or `xmodmap` was run inside the session, an ibus engine switched layout, etc.
        Every lookup table we derived from the keymap is now stale, so re-derive them.
        This must not modify the keymap itself - we are reacting to someone else's change.
        """
        if not self.enabled:
            return
        with xlog:
            self.update_keycode_mappings()
            self.update_keyval_mappings()
            # keysyms may have moved to a different keycode, or appeared:
            self.map_all_keynames()
            self.add_loose_matches()
            self.compute_modifier_map()
            self.compute_modifier_keynames()
        log("keys_changed() %i keycodes, %i keycode translation entries",
            len(self.keycode_mappings), len(self.keycode_translation))

    def do_get_keycode(self, client_keycode: int, keyname: str, pressed: bool, modifiers: list[str], keyval: int,
                       keystr: str, group: int) -> tuple[int, int]:
        if not self.enabled:
            kmlog(keyname, "ignoring keycode since keyboard is turned off")
            return -1, group
        if keyname == "0xffffff":
            return -1, group
        if self.raw:
            return client_keycode, group
        log("do_get_keycode has x11: %s, client_keycode=%s", bool(self.x11_keycodes), client_keycode)
        # the client may know this keysym by another name - ie: `Page_Up` for `Prior`,
        # or `dead_perispomeni` for `dead_tilde`, but the levels are recorded using the server's name:
        canonical = canonical_keysym(keyname)
        if keyname == "Caps_Lock":
            # `grp:caps_switch` still lists Caps_Lock (shift level) beside Mode_switch.
            # The level matcher would press Shift to reach Caps_Lock; the group action is the base key.
            client_names = self.keycode_mappings.get(client_keycode, ())
            if is_group_switch_keysyms(client_names):
                return client_keycode, group
            pure_caps = any(
                "Caps_Lock" in names and not is_group_switch_keysyms(names)
                for names in self.keycode_mappings.values()
            )
            if not pure_caps:
                fallback = 0
                for keycode, names in self.keycode_mappings.items():
                    if not is_group_switch_keysyms(names):
                        continue
                    if "Caps_Lock" in names:
                        return keycode, group
                    fallback = fallback or keycode
                if fallback:
                    return fallback, group
        if self.x11_keycodes and client_keycode > 0:
            keycode = self.keycode_translation.get((client_keycode, keyname), 0) or client_keycode
            keysyms = self.keycode_mappings.get(keycode, ())
            if keyname in keysyms or canonical in keysyms:
                groups = [kgroup for kgroup, entries in self.keyval_mappings.get(X11Keyboard.parse_keysym(canonical), {}).items()
                          if any(entry[0] == keycode for entry in entries)]
                if groups and group not in groups:
                    group = min(groups)
                kmlog(keyname, "do_get_keycode (%i, %s)=%s (native keymap)", client_keycode, keyname, keycode)
                return keycode, group
            kmlog(keyname,
                  "native keycode %i resolved to %i with keysyms=%s; matching by keysym instead",
                  client_keycode, keycode, keysyms)
            return self.find_matching_keycode(client_keycode, canonical, pressed, modifiers, keyval, keystr, group)
        keycode, rgroup = self.find_matching_keycode(client_keycode, canonical, pressed, modifiers, keyval, keystr, group)
        if keycode < 0 and canonical != keyname:
            kmlog(keyname, "do_get_keycode: trying the client's keysym name %r", keyname)
            keycode, rgroup = self.find_matching_keycode(client_keycode, keyname, pressed, modifiers, keyval, keystr, group)
        if keycode < 0 and pressed and self.allocate_keycode(canonical) >= 0:
            keycode, rgroup = self.find_matching_keycode(client_keycode, canonical, pressed, modifiers, keyval, keystr, group)
        if keycode in self.dynamic_keycodes:
            # mark it as recently used:
            self.dynamic_keycodes[keycode] = self.dynamic_keycodes.pop(keycode)
        return keycode, rgroup

    def allocate_keycode(self, keyname: str) -> int:
        """
        Map a keysym which is missing from the keymap to a free keycode,
        or to the least recently used of the keycodes we have already allocated.
        ie: a macOS client has many more keysyms than there are free keycodes,
        so `map_missing_keysyms` cannot add all of them up front.
        """
        if self.raw or self.query_struct or not is_usable_keysym(X11Keyboard.parse_keysym(keyname)):
            return -1
        with xlog:
            if free_keycodes := get_free_keycodes():
                keycode = free_keycodes[0]
            else:
                # never re-use a key that is still pressed, or its release would send the wrong keysym:
                reusable = [keycode for keycode in self.dynamic_keycodes if keycode not in self.keys_pressed]
                if not reusable:
                    log.warn("Warning: keymap is full, cannot add keysym %r", keyname)
                    return -1
                keycode = reusable[0]
            log("allocate_keycode(%r) using keycode %i, replacing %r", keyname, keycode, self.dynamic_keycodes.get(keycode))
            self.dynamic_keycodes.pop(keycode, None)
            self.dynamic_keycodes[keycode] = keyname
            # `map_all_keynames` only adds entries, remove the ones for the keysym we are replacing:
            for key, value in tuple(self.keycode_translation.items()):
                if value == keycode:
                    del self.keycode_translation[key]
            X11Keyboard.set_xmodmap([("keycode", keycode, [keyname])])
            self.keys_changed()
            return keycode
        return -1

    def find_matching_keycode(self, client_keycode: int, keyname: str,
                              pressed: bool, modifiers: list[str], keyval: int, keystr: str, group: int) -> tuple[int, int]:
        """
        from man xmodmap:
        The list of keysyms is assigned to the indicated keycode (which may be specified in decimal,
        hex or octal and can be determined by running the xev program).
        Up to eight keysyms may be attached to a key, however the last four are not used in any major
        X server implementation.
        The first keysym is used when no modifier key is pressed in conjunction with this key,
        the second with Shift, the third when the Mode_switch key is used with this key and
        the fourth when both the Mode_switch and Shift keys are used.
        """
        keycode = -1
        rgroup = group

        def klog(msg: str, *args) -> None:
            kmlog(keyname, "do_get_keycode%s" + msg,
                  (client_keycode, keyname, pressed, modifiers, keyval, keystr, group), *args)

        def kml(msg: str, *args) -> None:
            kmlog(keyname, msg, *args)

        # non-native: try harder to find matching keysym
        # first, try to honour shift state:
        lock = ("lock" in modifiers) and (SHIFT_LOCK or (bool(keystr) and keystr.isalpha()))
        shift = ("shift" in modifiers) ^ lock
        mode = 0
        numlock = 0
        numlock_modifier = None
        for mod, keynames in self.keynames_for_mod.items():
            if "Num_Lock" in keynames:
                numlock_modifier = mod
                break
        for mod in modifiers:
            names = self.keynames_for_mod.get(mod, [])
            if "Num_Lock" in names:
                numlock = 1
            for name in names:
                if name in ("ISO_Level3_Shift", "Mode_switch"):
                    mode = 1
                    break

        def toggle_modifier(mod: str) -> None:
            keynames = self.keynames_for_mod.get(mod, set())
            if keyname in keynames:
                kml("not toggling '%s' since '%s' should deal with it", mod, keyname)
                # the keycode we're returning is for this modifier,
                # assume that this will end up doing what is needed
                return
            if mod in modifiers:
                kml(f"removing {mod!r} from modifiers")
                modifiers.remove(mod)
            else:
                kml(f"adding {mod} to modifiers")
                modifiers.append(mod)

        def apply_level(sublevel: int) -> None:
            # toggle the modifiers needed to reach this level within its group:
            # keypad overrules shift state (see #2702):
            if keyname.startswith("KP_"):
                # Preserve the existing Shift policy (#2702): Shift+keypad
                # still enables NumLock. Otherwise select the matched level.
                target_numlock = "shift" in modifiers or bool(sublevel & 1)
                if numlock_modifier and target_numlock != bool(numlock):
                    toggle_modifier(numlock_modifier)
            elif (sublevel & 1) ^ shift:
                # shift state does not match
                toggle_modifier("shift")
            if int(bool(sublevel & 2)) ^ mode:
                # try to set / unset mode:
                for mod, keynames in self.keynames_for_mod.items():
                    if "ISO_Level3_Shift" in keynames or "Mode_switch" in keynames:
                        # found mode switch modified
                        toggle_modifier(mod)
                        break

        def level_cost(sublevel: int) -> int:
            # how far this level is from the modifier state we already have:
            # `mode` is harder to toggle than `shift` - see `get_levels`
            return int(bool(sublevel & 1) != shift) + 2 * int(bool(sublevel & 2) != mode)

        def find_keyval_keycode(kv: int) -> tuple[int, int]:
            rgroup = group
            # `apply_level` can only reach the first four levels of a group, using `shift` and `mode`:
            group_mapping = {
                kgroup: [entry for entry in entries if entry[1] < 4]
                for kgroup, entries in self.keyval_mappings.get(kv, {}).items()
            }
            if any(group_mapping.values()):
                # this keyval was found!
                # try to preserve the group:
                entries = group_mapping.get(group, ())
                if not entries:
                    # this keysym is not available in the client's group,
                    # use the lowest group that does have it:
                    # (the keycode is usually the same in every group,
                    # so what we are really choosing here is the group to switch to)
                    for kgroup in sorted(group_mapping):
                        if group_mapping[kgroup]:
                            entries = group_mapping[kgroup]
                            rgroup = kgroup
                            break
                if entries:
                    # of the keys which can produce this keysym in this group,
                    # use the one needing the fewest modifier changes:
                    keycode, sublevel = min(entries, key=lambda entry: level_cost(entry[1]))
                    kml("keyval %#x found at level %i of keycode %i in group %i",
                        kv, sublevel, keycode, rgroup)
                    # like the core keymap lookup below, leave the modifiers and the group alone
                    # for keys with only one keysym, ie: `Shift+Page_Up` must keep `Shift`,
                    # and must not switch layout group
                    keysyms = self.keycode_mappings.get(keycode, ())
                    if keysyms and len(set(filter(None, keysyms))) <= 1:
                        kml("keyval %#x is the only keysym of keycode %i, keeping group %i and the modifiers",
                            kv, keycode, group)
                        return keycode, group
                    apply_level(sublevel)
                    return keycode, rgroup
            return -1, rgroup

        if self.groups > 1 and not keyname.startswith("KP_"):
            # the keysyms of each keycode list the groups one after the other, each one as wide as the key type,
            # ie: `c C Cyrillic_es Cyrillic_ES` with `us,ru` but `q Q at Greek_OMEGA` with `de`,
            # so with more than one group, the indexes recorded in `keycode_translation`
            # do not match the `group * 4 + mode * 2 + shift` levels from `get_levels`,
            # use the group and level from the XKB keymap instead
            # (but not for the keypad: its `NumLock` levels are only handled by the lookup below)
            keycode, rgroup = find_keyval_keycode(X11Keyboard.parse_keysym(keyname))
            if keycode >= 0:
                return keycode, rgroup

        levels = get_levels(bool(mode), shift, bool(group))
        level0 = levels[0]
        kml("will try levels: %s", levels)
        for level in levels:
            keycode = self.keycode_translation.get((keyname, level), -1)
            if keycode < 0:
                continue
            keysyms = self.keycode_mappings.get(keycode, ())
            klog("=%i (level=%i, shift=%s, mode=%i, keysyms=%s)", keycode, level, shift, mode, keysyms)
            uq_keysyms = set(keysyms)
            if len(uq_keysyms) <= 1 or (len(keysyms) > level0 and keysyms[level0] == ""):
                # if the keysym we would match for this keycode is 'NoSymbol',
                # then we can probably ignore it ('NoSymbol' shows up as "")
                # same if there's only one actual keysym for this keycode
                kml("not toggling any modifiers state for keysyms=%s", keysyms)
                break

            apply_level(level % 4)
            rgroup = level // 4
            if rgroup != group:
                kml("switching group from %i to %i", group, rgroup)
            break
        # this should not find anything new?:
        if keycode < 0:
            keycode = self.keycode_translation.get(keyname, -1)
            klog("=%i, %i (keyname translation)", keycode, rgroup)
            if keycode < 0:
                # could this be a modifier?
                modname = {"ctrl": "control"}.get(keyname.lower(), keyname.lower())
                for modkey in self.keynames_for_mod.get(modname, ()):
                    keycode = self.keycode_translation.get(modkey, -1)
                    if keycode >= 0:
                        break
            if keycode < 0:
                lowercase = dict((x.lower(), x) for x in self.keycode_translation.keys() if isinstance(x, str))
                if match := lowercase.get(keyname, ""):
                    keycode = self.keycode_translation.get(match, -1)
        # noinspection PyChainedComparisons
        if keycode < 0 and keyval > 0:
            # last resort, find using the keyval:
            keycode, rgroup = find_keyval_keycode(keyval)
        return keycode, rgroup

    def get_current_mask(self) -> list[str]:
        # this is only called from an existing xsync context in this module
        return mask_to_names(X11Keyboard.query_mask(), self.modifier_map)

    def make_keymask_match(self, modifier_list: Sequence[str], ignored_modifier_keycode=0, ignored_modifier_keynames=None) -> None:
        """
            Given a list of modifiers that should be set, try to press the right keys
            to make the server's modifier list match it.
            Things to take into consideration:
            * mod_managed is a list of modifiers which are "server-managed":
                these never show up in the client's modifier list as it is not aware of them,
                so we just always leave them as they are and rely on some client key event to toggle them.
                ie: "num" on win32, which is toggled by the "Num_Lock" key presses.
            * when called from '_handle_key', we ignore the modifier key which may be pressed
                or released as it should be set by that key press event.
            * when called from mouse position/click/focus events we ignore 'mod_pointermissing'
                which is set by the client to indicate modifiers which are missing from mouse events.
                ie: on win32, "lock" is missing.
                (we know this is not a keyboard event because ignored_modifier_keynames is None..)
            * if the modifier is a "nuisance" one ("lock", "num", "scroll") then we must
                simulate a full keypress (down then up).
            * some modifiers can be set by multiple keys ("shift" by both "Shift_L" and "Shift_R" for example)
                so we try to find the matching modifier in the currently pressed keys (keys_pressed)
                to make sure we unpress the right one.
        """
        if not self.keynames_for_mod:
            log("make_keymask_match: ignored as keynames_for_mod not assigned yet")
            return
        keysyms = {name for names in self.keycode_mappings.values() for name in names}
        # The modifier map stores the first keysym only. On `grp:caps_switch` that is
        # `Mode_switch`, while `Caps_Lock` is still on the key, so lock cannot be synthesized.
        lock_names = self.keynames_for_mod.get("lock", ())
        caps_group_switch = any(
            "Caps_Lock" in names and is_group_switch_keysyms(names)
            for names in self.keycode_mappings.values()
        )
        group_lock = (
            bool(GROUP_SWITCH_KEYSYMS.intersection(lock_names))
            or caps_group_switch
            or ("Caps_Lock" not in keysyms and any(
                is_group_switch_keysyms(names) for names in self.keycode_mappings.values()
            ))
        )
        if ignored_modifier_keynames is None:
            # this is not a keyboard event, ignore modifiers in "mod_pointermissing"
            def is_ignored(modifier: str, _modifier_keynames: Sequence[str]) -> bool:
                return modifier in (self.mod_pointermissing or ())
        else:
            # keyboard event: ignore the keynames specified
            # (usually the modifier key being pressed/unpressed)
            def is_ignored(_modifier: str, modifier_keynames: Sequence[str]) -> bool:
                return len(set(modifier_keynames or ()) & set(ignored_modifier_keynames or ())) > 0

        def filtered_modifiers_set(modifiers: Sequence[str]) -> set[str]:
            m: set[str] = set()
            mm = self.mod_managed or ()
            for modifier in modifiers:
                if not modifier:
                    continue
                if modifier in mm:
                    log("modifier is server managed: %s", modifier)
                    continue
                keynames = self.keynames_for_mod.get(modifier, ())
                if modifier == "lock" and group_lock:
                    continue
                if is_ignored(modifier, keynames):
                    log("modifier '%s' ignored (in ignored keynames=%s)", modifier, keynames)
                    continue
                m.add(modifier)
            verboselog("filtered_modifiers_set(%s)=%s", modifiers, m)
            return m

        with xsync:
            current = filtered_modifiers_set(self.get_current_mask())
            wanted = filtered_modifiers_set(modifier_list or [])
            if current == wanted:
                return
            log("make_keymask_match(%s) current mask: %s, wanted: %s, ignoring=%s/%s, keys_pressed=%s",
                modifier_list, current, wanted,
                ignored_modifier_keycode, ignored_modifier_keynames, self.keys_pressed)
            fr = self.change_mask(current.difference(wanted), False, "remove", ignored_modifier_keycode)
            fa = self.change_mask(wanted.difference(current), True, "add", ignored_modifier_keycode)
            if not (fr or fa):
                return
            if fr:
                log.warn("Warning: failed to remove the following modifiers:")
                log.warn(" %s", csv(fr))
            if fa:
                log.warn("Warning: failed to add the following modifiers:")
                log.warn(" %s", csv(fa))
            # this should never happen.. but if it does?
            # something didn't work, use the big hammer and start again from scratch:
            keycodes = X11Keyboard.get_keycodes_down()
            log.warn(" keys still pressed=%s", keycodes)
            XTest.unpress_keys(tuple(keycodes.keys()))
            log.warn(" doing a full keyboard reset, keys now pressed=%s", X11Keyboard.get_keycodes_down())
            # and try to set the modifiers one last time:
            current = filtered_modifiers_set(self.get_current_mask())
            self.change_mask(current.difference(wanted), False, "remove", ignored_modifier_keycode)
            self.change_mask(wanted.difference(current), True, "add", ignored_modifier_keycode)

    def change_mask(self, modifiers: set[str], press: bool, info: str, ignored_modifier_keycode=0) -> list[str]:
        failed: list[str] = []
        for modifier in modifiers:
            if modifier not in self.keynames_for_mod:
                log.error(f"Error: unknown modifier {modifier!r}")
                log.error(" known modifiers: %s", csv(self.keynames_for_mod.keys()))
                continue
            keynames = self.keynames_for_mod.get(modifier, ())
            if not keynames:
                log.warn("Warning: found no keynames for '%s'", modifier)
                continue
            # find the keycodes that match the keynames for this modifier
            keycodes = []
            for keyname in keynames:
                # find the key which was pressed to set this modifier
                for keycode, name in self.keys_pressed.items():
                    if name == keyname:
                        log("found the key pressed for %s: %s", modifier, name)
                        keycodes.insert(0, keycode)
                keycodes_for_keyname = self.keycodes_for_modifier_keynames.get(keyname, ())
                for keycode in keycodes_for_keyname:
                    if keycode not in keycodes:
                        keycodes.append(keycode)
            if ignored_modifier_keycode and ignored_modifier_keycode in keycodes:
                log("modifier '%s' ignored (ignored keycode=%s)", modifier, ignored_modifier_keycode)
                continue
            # nuisance keys (lock, num, scroll) are toggled by a
            # full key press + key release (so act accordingly in the loop below)
            nuisance = modifier in self.mod_nuisance
            log("keynames(%s)=%s, keycodes=%s, nuisance=%s, nuisance keys=%s",
                modifier, keynames, keycodes, nuisance, self.mod_nuisance)
            modkeycode = 0
            if not press:
                # since we want to unpress something,
                # let's try the keycodes we know are pressed first:
                kdown = X11Keyboard.get_keycodes_down()
                pressed = [x for x in keycodes if x in kdown]
                others = [x for x in keycodes if x not in kdown]
                keycodes = pressed + others
            for keycode in keycodes:
                if nuisance:
                    XTest.xtest_fake_key(keycode, True)
                    XTest.xtest_fake_key(keycode, False)
                else:
                    XTest.xtest_fake_key(keycode, press)
                new_press = modifier in self.get_current_mask()
                success = not VERIFY_MODIFIERS or new_press == press
                if success:
                    modkeycode = keycode
                    log("change_mask(%s) modifier '%s' using keycode %s",
                        info, modifier, keycode)
                    break  # we're done for this modifier
                log("%s %s with keycode %s did not work", info, modifier, keycode)
                if press and not nuisance:
                    log(" trying to unpress it!")
                    XTest.xtest_fake_key(keycode, False)
                    # maybe doing the full keypress (down+up) worked:
                    new_press = modifier in self.get_current_mask()
                    if new_press == press:
                        modkeycode = keycode
                        break
                log("change_mask(%s) modifier '%s' using keycode %s, success: %s",
                    info, modifier, keycode, success)
            if not modkeycode:
                failed.append(modifier)
        log("change_mask(%s, %s, %s) failed=%s", modifiers, press, info, failed)
        return failed
