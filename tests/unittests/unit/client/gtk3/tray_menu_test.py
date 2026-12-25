#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import patch


class FakeAudio:

    def __init__(self, audio_sink="auto", speaker_enabled=False):
        self.audio_sink = audio_sink
        self.speaker_enabled = speaker_enabled
        self.speaker_allowed = True
        self.server_send = True
        self.callbacks = {}
        self.calls = []

    def connect(self, signal, callback) -> None:
        self.callbacks[signal] = callback

    def start_receiving_audio(self) -> None:
        self.calls.append("start")
        self.speaker_enabled = True

    def stop_receiving_audio(self) -> None:
        self.calls.append("stop")
        self.speaker_enabled = False


class FakeClient:

    def __init__(self, audio):
        self.audio = audio

    def get_subsystem(self, subsystem):
        assert subsystem == "audio"
        return self.audio


class FakeMenuItem:

    def __init__(self, label=""):
        self.label = label
        self.active = False
        self.submenu = None
        self.callback = None

    def set_draw_as_radio(self, _draw_as_radio) -> None:
        pass

    def set_active(self, active) -> None:
        self.active = active

    def get_active(self):
        return self.active

    def get_label(self):
        return self.label

    def set_sensitive(self, _sensitive) -> None:
        pass

    def set_tooltip_text(self, _tooltip) -> None:
        pass

    def set_submenu(self, submenu) -> None:
        self.submenu = submenu

    def get_submenu(self):
        return self.submenu

    def connect(self, _signal, callback) -> None:
        self.callback = callback

    def activate(self) -> None:
        self.active = not self.active
        self.callback(self)


class FakeMenu:

    def __init__(self):
        self.children = []

    def append(self, item) -> None:
        self.children.append(item)

    def get_children(self):
        return self.children

    def show_all(self) -> None:
        pass


class FakeCheckItem(FakeMenuItem):
    """ like `Gtk.CheckMenuItem`, `set_active` fires the callback if the state changes """

    def __init__(self, label="", callback=None):
        super().__init__(label)
        self.callback = callback
        self.blocked = 0
        self.sensitive = True

    def set_active(self, active) -> None:
        if active != self.active:
            self.active = active
            if not self.blocked:
                self.callback(self)

    def activate(self) -> None:
        self.set_active(not self.active)

    def set_sensitive(self, sensitive) -> None:
        self.sensitive = sensitive

    def handler_block_by_func(self, func) -> None:
        assert func == self.callback
        self.blocked += 1

    def handler_unblock_by_func(self, func) -> None:
        assert func == self.callback
        self.blocked -= 1


def ensure_item_selected(menu, item) -> None:
    if item.get_active():
        for child in menu.get_children():
            if child is not item:
                child.set_active(False)
    elif not any(child.get_active() for child in menu.get_children() if child is not item):
        item.set_active(True)


class TrayMenuTest(unittest.TestCase):

    def setUp(self) -> None:
        from xpra.client.gtk3 import tray_menu
        update_config_patcher = patch.object(tray_menu, "update_config")
        update_config_patcher.start()
        self.addCleanup(update_config_patcher.stop)

    @staticmethod
    def make_speaker_menu(audio):
        from xpra.client.gtk3 import tray_menu
        helper = object.__new__(tray_menu.GTKTrayMenu)
        helper.client = FakeClient(audio)
        helper.menuitem = lambda title, *_args: FakeMenuItem(title)
        helper.after_handshake = lambda callback, *args: callback(*args)
        fake_gtk = SimpleNamespace(
            Menu=FakeMenu,
            MenuItem=FakeMenuItem,
            CheckMenuItem=FakeMenuItem,
            SeparatorMenuItem=FakeMenuItem,
        )
        with patch("xpra.audio.gstreamer_util.get_sink_plugins",
                   return_value=["pulsesink", "directsoundsink", "alsasink"]), \
                patch("xpra.audio.gstreamer_util.get_default_sink_plugin",
                      return_value="pulsesink"), \
                patch("xpra.audio.gstreamer_util.get_sink_devices", side_effect=lambda sink: {
                    "pulsesink": {
                        "pulse-hdmi": "HDMI / DisplayPort",
                        "speakers": "Built-in Audio Analog Stereo",
                    },
                    "directsoundsink": {
                        "{directsound-guid}": "Speakers (USB Audio)",
                    },
                }[sink]), \
                patch.object(tray_menu, "Gtk", fake_gtk), \
                patch.object(tray_menu, "ensure_item_selected", ensure_item_selected):
            speaker = helper.make_speakermenuitem()
        return speaker.get_submenu()

    def test_start_menu_checksum_includes_icons(self):
        from xpra.client.gtk3.tray_menu import start_menu_checksum
        menu = {
            "Utilities": {
                "IconData": b"category-one",
                "IconType": "png",
                "Entries": {
                    "Editor": {
                        "command": "editor",
                        "IconData": b"icon-one",
                        "IconType": "png",
                    },
                },
            },
        }
        checksum = start_menu_checksum(menu)
        menu["Utilities"]["Entries"]["Editor"]["IconData"] = b"icon-two"
        assert start_menu_checksum(menu) != checksum

    def test_top_level_menu_is_built_incrementally(self):
        from xpra.client.gtk3 import tray_menu

        callbacks = []

        class BuildMenu(FakeMenu):
            def connect(self, _signal, _callback) -> None:
                pass

            def show(self) -> None:
                pass

        class BuildItem(FakeMenuItem):
            def show_all(self) -> None:
                pass

        helper = object.__new__(tray_menu.GTKTrayMenu)
        helper.pending_later = 0
        helper.ready_callbacks = []
        helper.menu_deactivated = lambda *_args: None
        items = [BuildItem("one"), BuildItem("two")]
        populated = []

        def make_two():
            # like the submenus, populated using another `later` call:
            helper.later(lambda: populated.append("two"))
            return items[1]

        helper.get_menu_item_factories = lambda: (lambda: items[0], make_two)
        fake_gtk = SimpleNamespace(Menu=BuildMenu)
        fake_glib = SimpleNamespace(timeout_add=lambda _delay, callback: callbacks.append(callback) or len(callbacks))
        ready = []
        with patch.object(tray_menu, "Gtk", fake_gtk), patch.object(tray_menu, "GLib", fake_glib):
            menu = helper.setup_menu()
            helper.when_ready(lambda: ready.append(True))
            self.assertEqual(menu.get_children(), [])
            self.assertEqual(len(callbacks), 1)
            build = callbacks[0]
            self.assertTrue(build())
            self.assertEqual([x.get_label() for x in menu.get_children()], ["one"])
            self.assertTrue(build())
            self.assertEqual([x.get_label() for x in menu.get_children()], ["one", "two"])
            self.assertEqual(len(callbacks), 2)
            self.assertFalse(build())
            # the submenu has not been populated yet:
            self.assertEqual(ready, [])
            self.assertFalse(callbacks[1]())
            self.assertEqual(populated, ["two"])
            self.assertEqual(ready, [True])
            # once ready, callbacks fire immediately:
            helper.when_ready(lambda: ready.append(False))
            self.assertEqual(ready, [True, False])

    def test_speaker_menu_sink_selection(self):
        audio = FakeAudio(speaker_enabled=True)
        menu = self.make_speaker_menu(audio)
        items = menu.get_children()
        self.assertEqual([x.get_label() for x in items], ["Off", "", "Pulseaudio", "DirectSound", "ALSA"])
        pulse_items = items[2].get_submenu().get_children()
        self.assertEqual(
            [x.get_label() for x in pulse_items],
            ["Default", "", "HDMI / DisplayPort", "Built-in Audio Analog Stereo"],
        )
        self.assertTrue(pulse_items[0].get_active())

        items[4].activate()
        self.assertEqual(audio.audio_sink, "alsasink")
        self.assertEqual(audio.calls, ["stop", "start"])

        items[0].activate()
        self.assertEqual(audio.calls, ["stop", "start", "stop"])

    def test_speaker_menu_preserves_selected_sink_options(self):
        audio = FakeAudio("pulsesink:device=speakers")
        menu = self.make_speaker_menu(audio)
        items = menu.get_children()
        self.assertTrue(items[0].get_active())

        pulse_items = items[2].get_submenu().get_children()
        pulse_items[3].activate()
        self.assertEqual(audio.audio_sink, "pulsesink:device=speakers")
        self.assertEqual(audio.calls, ["start"])

    def test_speaker_menu_restores_selected_device(self):
        audio = FakeAudio("pulsesink:device=speakers", speaker_enabled=True)
        menu = self.make_speaker_menu(audio)
        items = menu.get_children()

        self.assertTrue(items[2].get_active())
        pulse_items = items[2].get_submenu().get_children()
        self.assertFalse(pulse_items[0].get_active())
        self.assertTrue(pulse_items[3].get_active())

    def test_speaker_menu_device_selection(self):
        audio = FakeAudio(speaker_enabled=True)
        menu = self.make_speaker_menu(audio)
        items = menu.get_children()

        pulse_items = items[2].get_submenu().get_children()
        pulse_items[2].activate()
        self.assertEqual(audio.audio_sink, "pulsesink:device=pulse-hdmi")
        self.assertEqual(audio.calls, ["stop", "start"])
        self.assertTrue(pulse_items[2].get_active())

        directsound_items = items[3].get_submenu().get_children()
        self.assertEqual(
            [x.get_label() for x in directsound_items],
            ["Default", "", "Speakers (USB Audio)"],
        )
        directsound_items[2].activate()
        self.assertEqual(audio.audio_sink, "directsoundsink:device={directsound-guid}")
        self.assertEqual(audio.calls, ["stop", "start", "stop", "start"])

    def test_speaker_menu_returns_to_off_when_sink_fails(self):
        audio = FakeAudio()
        audio.start_receiving_audio = lambda: audio.calls.append("start")
        menu = self.make_speaker_menu(audio)
        items = menu.get_children()

        items[2].get_submenu().get_children()[0].activate()
        self.assertEqual(audio.calls, ["start"])
        self.assertTrue(items[0].get_active())

    def make_toggle_item(self, name: str, **attrs):
        # returns the menu item, the client and a function which simulates a change made by the server
        from xpra.client.gtk3 import tray_menu
        callbacks = {}
        client = SimpleNamespace(readonly=False, sent=[], **attrs)
        client.on_server_setting_changed = lambda setting, cb: callbacks.setdefault(setting, []).append(cb)
        client.send_sharing_enabled = lambda: client.sent.append(client.client_supports_sharing)
        client.send_lock_enabled = lambda: client.sent.append(client.client_lock)
        client.send_cursors_enabled = lambda: client.sent.append(client.cursor.enabled)
        client.get_subsystem = lambda subsystem: getattr(client, subsystem)
        helper = object.__new__(tray_menu.GTKTrayMenu)
        helper.client = client
        helper.after_handshake = lambda callback, *args: callback(*args)
        with patch.object(tray_menu, "checkitem", FakeCheckItem), \
                patch.object(tray_menu, "set_sensitive", FakeCheckItem.set_sensitive):
            item = getattr(helper, f"make_{name}menuitem")()

        def server_change(setting: str, target, attr: str, value: bool) -> None:
            setattr(target, attr, value)
            with patch.object(tray_menu, "set_sensitive", FakeCheckItem.set_sensitive):
                for cb in callbacks[setting]:
                    cb(setting, value)
        return item, client, server_change

    def verify_server_toggle(self, item, client, change, preference) -> None:
        self.assertTrue(item.get_active())
        self.assertTrue(item.sensitive)
        change(False)
        self.assertFalse(item.get_active())
        self.assertFalse(item.sensitive)
        self.assertTrue(preference(), "the user's preference must not be modified")
        change(True)
        self.assertTrue(item.get_active())
        self.assertTrue(item.sensitive)
        self.assertEqual(client.sent, [])
        # but the user can still change it:
        item.activate()
        self.assertFalse(preference())
        self.assertEqual(client.sent, [False])

    def test_server_disables_cursors(self):
        cursor = SimpleNamespace(enabled=True, server_enabled=True, client_supports=True, reset_cursor=lambda: None)
        item, client, server_change = self.make_toggle_item("cursors", cursor=cursor)
        self.verify_server_toggle(item, client,
                                  lambda v: server_change("cursors", cursor, "server_enabled", v),
                                  lambda: cursor.enabled)

    def test_server_disables_sharing(self):
        item, client, server_change = self.make_toggle_item(
            "sharing", client_supports_sharing=True, server_sharing=True, server_sharing_toggle=True)
        self.verify_server_toggle(item, client,
                                  lambda v: server_change("sharing", client, "server_sharing", v),
                                  lambda: client.client_supports_sharing)

    def test_server_disables_lock(self):
        item, client, server_change = self.make_toggle_item(
            "lock", client_lock=True, server_lock=True, server_lock_toggle=True)
        self.verify_server_toggle(item, client,
                                  lambda v: server_change("lock", client, "server_lock", v),
                                  lambda: client.client_lock)

    def test_send_keys_menu(self):
        from xpra.client.gtk3 import tray_menu

        sent = []
        keyboard = SimpleNamespace(send_key_sequence=sent.append)
        helper = object.__new__(tray_menu.GTKTrayMenu)
        helper.client = SimpleNamespace(readonly=False, server_readonly=False, get_subsystem=lambda name: keyboard if name == "keyboard" else None)

        def menuitem(title, _icon_name="", _tooltip="", cb=None):
            item = FakeMenuItem(title)
            item.connect("activate", lambda *_args: cb())
            return item

        helper.menuitem = menuitem
        fake_gtk = SimpleNamespace(Menu=FakeMenu, SeparatorMenuItem=FakeMenuItem)
        with patch.object(tray_menu, "Gtk", fake_gtk):
            cab = helper.make_cabmenuitem()
            send = helper.make_sendkeysmenuitem()
        self.assertEqual(cab.get_label(), "Send Control-Alt-Backspace")
        cab.activate()
        self.assertEqual(sent, [("Control_L", "Alt_L", "BackSpace")])
        items = send.get_submenu().get_children()
        labels = [x.get_label() for x in items]
        self.assertEqual(labels[:13], [f"Control-Alt-F{i}" for i in range(1, 13)] + [""])
        self.assertIn("Alt-Tab", labels)
        sent.clear()
        items[6].activate()
        items[labels.index("Alt-Tab")].activate()
        self.assertEqual(sent, [("Control_L", "Alt_L", "F7"), ("Alt_L", "Tab")])


def main():
    unittest.main()


if __name__ == "__main__":
    main()
