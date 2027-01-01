# This file is part of Xpra.
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from xpra.net.common import Packet
from xpra.net.dispatch import PacketDispatcher
from xpra.net.packet_type import KEYBOARD_EVENT
from xpra.os_util import OSX, POSIX
from xpra.server import features
from xpra.server.subsystem.keyboard import KeyboardManager
from xpra.x11.server import input_batch


def key(down, wid=10, name="a", mods=(), code=29, **extra):
    attrs = {"modifiers": mods, "keyval": ord(name), "string": name, "keycode": code, "group": 0}
    attrs.update(extra)
    return Packet(KEYBOARD_EVENT, wid, name, down, attrs)


@unittest.skipUnless(POSIX and not OSX, "requires X11")
class ServerTests(unittest.TestCase):
    def test_batch_setting(self):
        from xpra.x11.server.seamless import SeamlessServer
        for keyboard, setting, expected in (
            (True, None, True),
            (True, "0", False),
            (True, "1", True),
            (False, None, False),
            (False, "1", False),
        ):
            with self.subTest(keyboard=keyboard, setting=setting), patch.dict(os.environ), patch.object(features, "keyboard", keyboard):
                os.environ.pop("XPRA_X11_INPUT_BATCH", None)
                if setting is not None:
                    os.environ["XPRA_X11_INPUT_BATCH"] = setting
                self.assertEqual(SeamlessServer(0).input_batches is not None, expected)


class InputTests(unittest.TestCase):
    def setUp(self):
        self.tasks = []
        self.proto = SimpleNamespace(is_closed=lambda: False, main_calls_queued=0, main_calls_done=0)
        self.kc = SimpleNamespace(
            enabled=True,
            sync=False,
            raw=False,
            groups=1,
            x11_keycodes={},
            dynamic_keycodes={},
            keycode_translation={("a", 0): 38},
        )
        self.ss = SimpleNamespace(
            uuid="me",
            is_closed=lambda: False,
            keyboard_config=self.kc,
            keyboard_input=True,
            keyboard_record=False,
            key_events=0,
            is_modifier=Mock(return_value=False),
            make_keymask_match=Mock(),
            user_event=Mock(),
        )
        self.model = SimpleNamespace(
            is_managed=lambda: True,
            is_OR=lambda: False,
            is_tray=lambda: False,
            get_property=lambda prop: prop == "shown",
        )
        self.window = SimpleNamespace(
            get_focus=lambda: 10, get_window=lambda wid: self.model, _has_grab=0, _focus=Mock()
        )
        self.handler = Mock()
        self.kb = SimpleNamespace(
            config=self.kc,
            xkb=True,
            keymap_changing_timer=0,
            keys_pressed={},
            keys_timedout={},
            is_readonly=lambda proto: False,
            device=SimpleNamespace(key_batch=nullcontext),
            set_keyboard_layout_group=Mock(),
            get_keycode=Mock(return_value=(38, 0)),
            _process_event=self.handler,
            _handle_key=Mock(),
        )
        self.server = SimpleNamespace(
            call_in_main_thread=self.tasks.append,
            queue_main_call=PacketDispatcher.queue_main_call,
            complete_main_call=PacketDispatcher.complete_main_call,
            throttle_pending_main_calls=Mock(),
            packet_handler_error=Mock(),
            get_server_source=lambda proto: self.ss,
            ui_driver="me",
            get_sources_by_type=lambda cls, exclude=None: (self.ss,),
            subsystems={"keyboard": self.kb, "window": self.window},
        )
        self.queue = input_batch.InputBatches(self.server)

    def submit(self, packet):
        return self.queue.queue(True, self.handler, self.proto, packet)

    def run_pending(self):
        while self.tasks:
            self.tasks.pop(0)()

    def pairs(self, n=2):
        for _ in range(n):
            self.assertTrue(self.submit(key(True)))
            self.assertTrue(self.submit(key(False)))

    def test_tap_not_delayed(self):
        self.submit(key(True))
        self.assertEqual(len(self.tasks), 1)
        self.run_pending()
        self.handler.assert_called_once()
        self.assertIsNone(self.queue.pending)

    def test_eligibility(self):
        for packet in (
            key(True, name="A"),
            key(True, name="á"),
            key(True, mods=("control",)),
            key(True, wid=-1),
            key(True, code=2**32),
            key(True, code=False),
            key(True, name="?"),
            Packet(KEYBOARD_EVENT, 1),
            Packet(KEYBOARD_EVENT, 1, [], True, {}),
            Packet(KEYBOARD_EVENT, 1, "a", True, {"keycode": 29}),
            key(True, group=1),
            key(True, extension="unknown"),
            key(True, keyval=98),
            key(True, string=[]),
        ):
            self.assertFalse(self.submit(packet))
        self.assertFalse(self.tasks)

    def test_same_window_pair_bound_and_counts(self):
        self.pairs(33)
        self.assertEqual(len(self.tasks), 3)
        self.assertEqual(self.proto.main_calls_queued, 66)
        self.assertEqual(self.server.throttle_pending_main_calls.call_count, 66)
        self.run_pending()
        self.assertEqual(self.proto.main_calls_done, 66)
        self.assertEqual(self.kb._handle_key.call_count, 32)
        self.assertEqual(self.ss.key_events, 64)
        self.assertEqual(self.ss.user_event.call_count, 64)
        self.assertEqual(self.handler.call_count, 2)
        self.assertEqual(self.ss.make_keymask_match.call_count, 2)
        self.assertEqual(self.window._focus.call_count, 2)

    def test_interleaved_packets(self):
        for barrier in (
            Packet("focus", 1, ()),
            Packet("keyboard-config", {}),
            Packet("pointer", 1),
            key(True, mods=("shift",)),
        ):
            self.pairs(1)
            self.assertFalse(self.submit(barrier))
            self.pairs(1)
            self.assertEqual(len(self.tasks), 2)
            self.run_pending()
        self.kb._handle_key.assert_not_called()
        self.assertEqual(self.handler.call_count, 16)

    def test_different_peers_windows_and_handlers(self):
        self.pairs(1)
        self.submit(key(True, wid=11))
        self.submit(key(False))
        self.queue.queue(True, self.handler, SimpleNamespace(main_calls_queued=0, main_calls_done=0), key(True))
        self.assertFalse(self.queue.queue(True, Mock(), self.proto, key(True)))
        self.assertEqual(len(self.tasks), 4)

    def test_not_a_matching_release(self):
        self.submit(key(True))
        self.submit(key(False, code=30))
        self.pairs(1)
        self.run_pending()
        self.assertEqual(self.handler.call_count, 4)
        self.kb._handle_key.assert_not_called()

    def test_guards_checked_at_dispatch(self):
        cases = (
            (self.kc, "sync", True),
            (self.kc, "raw", True),
            (self.kc, "groups", 2),
            (self.kc, "enabled", False),
            (self.kc, "dynamic_keycodes", {38: "a"}),
            (self.kc, "x11_keycodes", {1: "a"}),
            (self.kc, "keycode_translation", {}),
            (self.kb, "keys_pressed", {38: "a"}),
            (self.kb, "keys_timedout", {38: 1}),
            (self.kb, "is_readonly", lambda p: True),
            (self.kb, "config", None),
            (self.kb, "keymap_changing_timer", 1),
            (self.kb, "device", None),
            (self.ss, "keyboard_record", True),
            (self.ss, "keyboard_input", False),
            (self.ss, "is_modifier", lambda name, code: True),
            (self.server, "ui_driver", "another"),
            (self.server, "get_sources_by_type", lambda t: (self.ss, object())),
            (self.window, "get_focus", lambda: 11),
            (self.window, "_has_grab", 10),
            (self.window, "get_window", lambda wid: None),
            (self.model, "is_managed", lambda: False),
            (self.model, "get_property", lambda prop: True),
            (self.model, "get_property", lambda prop: False),
        )
        for obj, attr, value in cases:
            self.pairs()
            self.handler.reset_mock()
            with self.subTest(attr=attr), patch.object(obj, attr, value):
                self.run_pending()
                self.assertEqual(self.handler.call_count, 4)
                self.kb._handle_key.assert_not_called()

    def test_disconnect(self):
        self.pairs()
        self.proto.is_closed = lambda: True
        self.run_pending()
        self.assertEqual(self.proto.main_calls_done, 4)
        self.handler.assert_not_called()
        self.kb._handle_key.assert_not_called()

    def test_translation_changed(self):
        self.pairs()
        self.kb.get_keycode.return_value = (39, 0)
        self.run_pending()
        self.kb._handle_key.assert_not_called()
        self.assertEqual(self.handler.call_count, 4)

    def test_real_keyboard_dispatch(self):
        # Use the registered event handler and real unsynchronised key handling.
        class Keyboard(KeyboardManager):
            xkb = True

        self.server.idle_add = self.server.timeout_add = self.server.source_remove = Mock()
        self.server.set_ui_driver = Mock()
        kb = Keyboard(self.server)
        kb.config = self.kc
        kb.device = SimpleNamespace(key_batch=nullcontext, press_key=Mock())
        self.server.subsystems["keyboard"] = kb
        self.ss.get_keycode = Mock(return_value=(38, 0))
        kb.register_packet_handlers()
        self.handler, main = kb.get_packet_handler("event")
        self.assertTrue(main)
        self.pairs(3)
        self.run_pending()
        self.assertEqual([c.args for c in kb.device.press_key.call_args_list], [(38, True), (38, False)] * 3)
        self.assertEqual(self.ss.key_events, 6)
        self.assertEqual(kb.keys_pressed, {})
        self.assertEqual(self.ss.make_keymask_match.call_count, 1)
        self.server.packet_handler_error.assert_not_called()

    def test_failed_press_not_replayed(self):
        self.pairs()
        self.kb._handle_key.side_effect = RuntimeError("simulated failure")
        self.run_pending()
        self.server.packet_handler_error.assert_called_once()
        self.assertTrue(self.server.packet_handler_error.call_args.args[1][3])
        self.assertEqual(self.kb._handle_key.call_count, 1)
        self.assertEqual(self.handler.call_count, 3)
        self.assertFalse(self.handler.call_args_list[0].args[1][3])


if __name__ == "__main__":
    unittest.main()
