# This file is part of Xpra.
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""Share X11 setup within small runs of already queued keyboard input."""
from threading import Lock

from xpra.net.common import Packet
from xpra.net.packet_type import KEYBOARD_EVENT
from xpra.server.source.keyboard import KeyboardConnection

MAX_PACKETS = 32
PLAIN = {c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
PLAIN.update({" ": "space", ".": "period", ",": "comma", "-": "minus"})
KEY_ATTRS = frozenset(("modifiers", "keyval", "string", "keycode", "group"))


def plain_key(packet: Packet) -> bool:
    p = packet.data
    if (len(p) != 5 or p[0] != KEYBOARD_EVENT or type(p[1]) is not int or not 0 < p[1] < 2**48
            or not isinstance(p[2], str) or type(p[3]) is not bool or not isinstance(p[4], dict)):
        return False
    attrs = p[4]
    if attrs.keys() != KEY_ATTRS:
        return False
    char = attrs["string"]
    return (attrs["modifiers"] in ((), []) and type(attrs["group"]) is int and attrs["group"] == 0
            and type(attrs["keycode"]) is int and 0 <= attrs["keycode"] < 2**32
            and isinstance(char, str) and len(char) == 1 and PLAIN.get(char) == p[2]
            and type(attrs["keyval"]) is int and attrs["keyval"] == ord(char))


def paired(packets: list[Packet], i: int) -> bool:
    if i + 1 >= len(packets):
        return False
    a, b = packets[i].data, packets[i + 1].data
    return a[3] and not b[3] and a[2] == b[2] and a[4] == b[4]


class InputBatches:
    def __init__(self, server):
        self.server = server
        self.lock = Lock()
        self.pending = None

    def queue(self, main, handler, proto, packet) -> bool:
        # Only intercept the registered keyboard event handler. Other packets
        # seal the current batch and go through the regular dispatcher.
        kb = self.server.subsystems.get("keyboard")
        if not main or not plain_key(packet) or not kb or handler != kb._process_event:
            with self.lock:
                self.pending = None
            return False
        # Keep the dispatcher's per-packet accounting. Never sleep with the
        # queue locked, as the main thread needs that lock to drain it.
        pending = self.server.queue_main_call(proto)
        self.server.throttle_pending_main_calls(pending)
        with self.lock:
            if self.pending:
                peer, callback, packets = self.pending
                if (peer is proto and callback is handler and packet[1] == packets[0][1]
                        and len(packets) < MAX_PACKETS):
                    packets.append(packet)
                    return True
            batch = proto, handler, [packet]
            self.pending = batch
        # Schedule immediately. No timer or delay for an isolated press.
        self.server.call_in_main_thread(lambda: self.dispatch(batch))
        return True

    def dispatch(self, batch) -> None:
        with self.lock:
            if self.pending is batch:
                self.pending = None
        proto, handler, packets = batch
        for _ in packets:
            self.server.complete_main_call(proto)
        ss = self.server.get_server_source(proto)
        if not ss:
            return
        keyboard = self.server.subsystems.get("keyboard")
        i = 0
        while i < len(packets) and not proto.is_closed() and not ss.is_closed():
            if (paired(packets, i) and paired(packets, i + 2)
                    and keyboard and handler == keyboard._process_event):
                try:
                    i2 = self.plain_run(keyboard, ss, proto, packets, i)
                except (AttributeError, TypeError, ValueError, KeyError, RuntimeError, AssertionError):
                    # Only preflight can propagate here, before any injections.
                    self.server.packet_handler_error(proto, packets[i])
                    i2 = i
                if i2 > i:
                    i = i2
                    continue
            try:
                handler(proto, packets[i])
            except (AssertionError, TypeError, ValueError, IndexError, RuntimeError):
                self.server.packet_handler_error(proto, packets[i])
            i += 1

    def plain_run(self, kb, ss, proto, packets: list[Packet], i: int) -> int:
        kc = getattr(ss, "keyboard_config", None)
        if (not kc or not kb.xkb or kc is not kb.config or kc.sync or kc.raw or not kc.enabled
                or kc.groups != 1 or kc.x11_keycodes or kb.keymap_changing_timer
                or not hasattr(kb.device, "key_batch")
                or kb.keys_pressed or kb.keys_timedout or kb.is_readonly(proto)
                or not ss.keyboard_input or ss.keyboard_record or self.server.ui_driver != ss.uuid
                or self.server.get_sources_by_type(KeyboardConnection) != (ss,)):
            return i
        window = self.server.subsystems.get("window")
        wid = packets[i][1]
        if not window or window.get_focus() != wid or window._has_grab:
            return i
        model = window.get_window(wid)
        if (not model or not model.is_managed() or model.is_OR() or model.is_tray()
                or not model.get_property("shown") or model.get_property("iconic")):
            return i
        # Only direct, unshifted level-zero mappings qualify. The regular
        # keycode translator below still owns press/release bookkeeping.
        end = i
        while paired(packets, end):
            name = packets[end][2]
            code = kc.keycode_translation.get((name, 0), -1)
            if code <= 0 or code in kc.dynamic_keycodes or ss.is_modifier(name, code):
                break
            end += 2
        if end < i + 4:
            return i
        try:
            current = i
            kb.set_keyboard_layout_group(0)
            window._focus(ss, wid, None)
            with kb.device.key_batch():
                start = i
                while i < end and not proto.is_closed() and not ss.is_closed():
                    current = i
                    p = packets[i].data
                    attrs = p[4]
                    mods = []
                    code, group = kb.get_keycode(ss, attrs["keycode"], p[2], True, mods, attrs["keyval"], attrs["string"], 0)
                    if mods or group != 0 or code != kc.keycode_translation.get((p[2], 0)):
                        break
                    if i == start:
                        ss.make_keymask_match(mods, code, ignored_modifier_keynames=[p[2]])
                    # In unsynchronised mode _handle_key emits both edges.
                    # Advance before injection so errors cannot replay a press.
                    i += 1
                    ss.key_events += 1
                    kb._handle_key(wid, True, p[2], attrs["keyval"], code, mods, False, False)
                    # Consume its redundant release only on success.
                    i += 1
                    ss.key_events += 1
                    ss.user_event("key-action")
                    ss.user_event("key-action")
        except Exception:  # noqa: BLE001 - X11 may fail after an injection, preserve the cursor for every backend error
            self.server.packet_handler_error(proto, packets[current])
        return i
