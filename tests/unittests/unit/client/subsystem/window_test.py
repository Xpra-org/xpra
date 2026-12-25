#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import Mock, patch

from xpra.os_util import WIN32, OSX
from xpra.net.common import Packet
from xpra.net.packet_type import WINDOW_REFRESH, WINDOW_STACKING
from xpra.util.objects import AdHocStruct, typedict
from unit.process_test_util import DisplayContext
from unit.client.subsystem.clientmixintest_util import ClientMixinTest


class WindowManagerTest(ClientMixinTest):

    def test_wayland_orphan_popups_use_a_mapped_parent(self):
        from xpra.client.subsystem.window import WindowClient
        from xpra.client.subsystem.window import manager as manager_module

        # Qt can name an unmapped group leader (99) as its transient parent.
        # The menu and a plain Qt.Popup both lack WM_WINDOW_ROLE="popup".
        cases = (
            (True, 99, 1, 1),
            (True, 0, 1, 1),
            (True, 2, 1, 2),
            (True, 99, None, 99),
            (False, 99, 1, 99),
        )
        for window_type in ("POPUP_MENU", "NORMAL"):
            for wayland, transient_for, focused, expected_parent in cases:
                with self.subTest(window_type=window_type, wayland=wayland, transient_for=transient_for, focused=focused):
                    window_class = Mock()
                    client = Mock(subsystems={})
                    client.get_client_window_classes.return_value = (window_class,)
                    manager = WindowClient(client)
                    manager._focused = focused
                    for wid in (1, 2):
                        parent = Mock(_metadata=typedict({"pid": 123}))
                        parent.is_OR.return_value = False
                        parent.is_tray.return_value = False
                        manager._id_to_window[wid] = parent
                    metadata = typedict({
                        "pid": 123, "transient-for": transient_for, "window-type": (window_type,),
                    })
                    geometry = (141, 94, 120, 52)
                    with (
                        patch.object(manager_module, "is_Wayland", return_value=wayland),
                        patch.object(WindowClient, "assign_signal_watcher_pid", return_value=0),
                    ):
                        window = manager.make_new_window(3, geometry, geometry[2:], metadata, True, typedict())
                    self.assertIs(window, window_class.return_value)
                    args = window_class.call_args.args
                    self.assertEqual(args[6]["transient-for"], expected_parent)
                    self.assertEqual(args[4], geometry)
                    # the window is only given what it needs from the client:
                    self.assertNotIn(client, args)
                    self.assertIs(args[0], client.get_subsystem)
                    self.assertIs(args[1], client.is_readonly)
                    self.assertIs(args[-1], client.get_popup_menu_helper)

    def test_dismiss_popups(self):
        from xpra.client.subsystem.window import WindowClient

        client = Mock(**{"is_readonly.return_value": False})
        keyboard = Mock(grabbed=True)
        client.subsystems = {"keyboard": keyboard}
        window_client = WindowClient(client)
        popup = Mock()
        popup.is_OR.return_value = True
        popup.is_tray.return_value = False
        regular = Mock()
        regular.is_OR.return_value = False
        tray = Mock()
        tray.is_OR.return_value = True
        tray.is_tray.return_value = True
        window_client._id_to_window = {1: regular, 2: popup, 3: tray}

        for caps, readonly, expected in (({}, False, []), ({"window": {"dismiss": True}}, True, []),
                                         ({"window": {"dismiss": True}}, False, [("window-dismiss", 2)])):
            with self.subTest(caps=caps, readonly=readonly):
                client.reset_mock()
                popup.reset_mock()
                client.is_readonly.return_value = readonly
                keyboard.grabbed = True
                window_client._window_with_grab = 2
                window_client.pointer_grabbed = 2
                self.assertTrue(window_client.parse_server_capabilities(typedict(caps)))
                window_client.dismiss_popups()
                # the window which has the grab releases it natively:
                popup.do_window_ungrab.assert_called_once_with()
                self.assertIsNone(window_client._window_with_grab)
                self.assertIsNone(window_client.pointer_grabbed)
                self.assertFalse(keyboard.grabbed)
                self.assertEqual([tuple(args) for args, _kwargs in client.send.call_args_list], expected)

    def test_grab_cancelled(self):
        from xpra.client.subsystem.window import WindowClient

        client = Mock(subsystems={}, **{"is_readonly.return_value": False})
        window_client = WindowClient(client)
        popup = Mock()
        popup.is_OR.return_value = True
        popup.is_tray.return_value = False
        window_client._id_to_window = {2: popup}
        self.assertTrue(window_client.parse_server_capabilities(typedict({"window": {"dismiss": True}})))
        # nothing grabbed: activating another application leaves the popups alone
        window_client.grab_cancelled("WM_ACTIVATEAPP")
        popup.do_window_ungrab.assert_not_called()
        client.send.assert_not_called()
        window_client.window_grab(2, popup)
        # every one of our windows is told about the deactivation, only the first one dismisses:
        for reason in ("WM_ACTIVATEAPP", "WM_ACTIVATEAPP", "WM_CAPTURECHANGED", "WM_CANCELMODE"):
            window_client.grab_cancelled(reason)
        popup.do_window_ungrab.assert_called_once_with()
        self.assertFalse(window_client.is_grabbed(2))
        self.assertEqual([tuple(args) for args, _kwargs in client.send.call_args_list], [("window-dismiss", 2)])

    def test_window_grab(self):
        from xpra.client.subsystem.window import WindowClient

        client = Mock(subsystems={}, **{"is_readonly.return_value": False})
        window_client = WindowClient(client)
        native = Mock()
        # windows that cannot grab natively (ie: the terminal client's) only record the state:
        plain = object()
        window_client._id_to_window = {1: native, 2: plain}
        window_client.window_grab(1, native)
        native.do_window_grab.assert_called_once_with()
        self.assertTrue(window_client.is_grabbed(1))
        self.assertFalse(window_client.is_grabbed(2))
        window_client.window_ungrab()
        native.do_window_ungrab.assert_called_once_with()
        self.assertFalse(window_client.is_grabbed(1))
        window_client.window_grab(2, plain)
        self.assertTrue(window_client.is_grabbed(2))
        window_client.window_ungrab()
        self.assertFalse(window_client.is_grabbed(2))
        # nothing grabbed, nothing to release:
        native.reset_mock()
        window_client.window_ungrab()
        native.do_window_ungrab.assert_not_called()

    def test_force_ungrab_on_focus_loss(self):
        from xpra.client.subsystem.window import WindowClient
        from xpra.client.subsystem.window import grab as grab_module

        for enabled, caps, readonly, expected in (
            (True, {"force_ungrab": True}, False, [(7, )]),
            (True, {}, False, []),
            (False, {"force_ungrab": True}, False, []),
            (True, {"force_ungrab": True}, True, []),
        ):
            with self.subTest(enabled=enabled, caps=caps, readonly=readonly):
                client = Mock(subsystems={}, **{"is_readonly.return_value": readonly})
                window_client = WindowClient(client)
                self.assertTrue(window_client.parse_server_capabilities(typedict(caps)))
                window = Mock()
                window_client._id_to_window = {7: window}
                window_client.window_grab(7, window)
                with patch.object(grab_module, "FORCE_UNGRAB", enabled):
                    window_client.update_focus(7, False)
                window.do_window_ungrab.assert_called_once_with()
                self.assertFalse(window_client.is_grabbed(7))
                self.assertEqual([args for args, _kwargs in client.send_force_ungrab.call_args_list], expected)

    def test_destroy_grabbed_window_ungrabs_first(self):
        from xpra.client.subsystem.window import WindowClient

        client = Mock(subsystems={}, **{"is_readonly.return_value": False})
        window_client = WindowClient(client)
        calls = []
        window = Mock()
        window.do_window_ungrab.side_effect = lambda: calls.append("ungrab")
        window.destroy.side_effect = lambda: calls.append("destroy")
        window_client.window_grab(3, window)
        window_client.destroy_window(3, window)
        self.assertEqual(calls, ["ungrab", "destroy"])
        self.assertFalse(window_client.is_grabbed(3))

    def test_configure_after_the_pointer_motion(self):
        # once the server accepts a geometry, it forgets the moves needed by the pointer events sent before it,
        # so a pointer motion that is still waiting to be sent must go first, see #1941:
        from time import monotonic
        from xpra.client.subsystem.window import WindowClient
        from xpra.client.subsystem.pointer import PointerClient

        queue = []
        client = Mock(subsystems={}, _ordinary_packets=queue)
        client.send.side_effect = lambda *packet: queue.append(tuple(packet))
        pointer = client.subsystems["pointer"] = PointerClient(client)
        pointer.position_delay = 5
        window_client = WindowClient(client)
        configure = ("window-configure", 1, {"geometry": (10, 20, 100, 100), "resize-counter": 2})

        def motion(x: int, since_last: float) -> tuple:
            pointer.position_send_time = monotonic() - since_last
            pointer.send_mouse_position(1, 1, (x, 20, 5, 5), props={"resize-counter": 1})
            return tuple(pointer.position_pending)

        def sent() -> list[tuple]:
            return [tuple(packet) for packet in queue]

        # a motion waiting for the delay, which a newer motion replaces:
        motion(100, 0)
        self.assertTrue(pointer.position_timer)
        latest = motion(101, 0)
        window_client.send(*configure)
        self.assertEqual(sent(), [latest, configure])
        self.assertIsNone(pointer.position)
        self.assertFalse(pointer.position_timer)

        # a motion ready to be sent, but only once the other packets have been sent:
        queue.clear()
        ready = motion(102, 1)
        self.assertEqual(tuple(pointer.position), ready)
        window_client.send(*configure)
        self.assertEqual(sent(), [ready, configure])
        self.assertIsNone(pointer.position)

        # nothing is waiting:
        queue.clear()
        window_client.send(*configure)
        self.assertEqual(sent(), [configure])

        # the other window packets don't need to be sent in order with the pointer motion:
        queue.clear()
        motion(103, 0)
        window_client.send("window-map", 1, 10, 20, 100, 100, {})
        self.assertTrue(pointer.position_timer)
        self.assertEqual(len(queue), 1)

    def test_new_pointer_motion_survives_packet_selection(self):
        from xpra.client.base.client import XpraClientBase
        from xpra.client.subsystem.pointer import PointerClient

        client = XpraClientBase()
        pointer = client.subsystems["pointer"] = PointerClient(client)
        pointer.position_delay = 0
        pointer.send_mouse_position(0, 1, (10, 20))
        first = pointer.position

        def publish_new_motion(*_args) -> None:
            # The client publishes a new sample after the formatter snapshots the slot.
            pointer.send_mouse_position(0, 1, (11, 20))

        with patch("xpra.client.base.client.netlog", side_effect=publish_new_motion):
            self.assertEqual(client.next_packet(), (first, False, True))
        latest = pointer.position
        self.assertIsNot(latest, first)
        self.assertEqual(client.next_packet(), (latest, False, False))
        self.assertEqual(client.next_packet(), (("none",), True, False))
        pointer.flush_position()
        self.assertEqual(client.next_packet(), (("none",), True, False))

    def test_missing_resize_counter_defaults_to_zero(self):
        from xpra.client.subsystem.display import DisplayClient
        from xpra.client.subsystem.window.manager import WindowManagerClient

        resize_counters = []
        server_sizes = []

        class Window:
            @staticmethod
            def move_resize(_x, _y, _w, _h, resize_counter, server_size=None):
                resize_counters.append(resize_counter)
                server_sizes.append(server_size)

            @staticmethod
            def resize(_w, _h, resize_counter, server_size=None):
                resize_counters.append(resize_counter)
                server_sizes.append(server_size)

        manager = AdHocStruct()
        with patch("xpra.client.subsystem.display.check_display"):
            display = DisplayClient()
        manager.get_subsystem = lambda _name: display
        manager.get_window = lambda _wid: Window()
        WindowManagerClient._process_move_resize(
            manager, Packet("window-move-resize", 1, 2, 3, 4, 5),
        )
        WindowManagerClient._process_resized(
            manager, Packet("window-resized", 1, 4, 5),
        )
        self.assertEqual(resize_counters, [0, 0])
        # the windows also get the size in server pixels:
        self.assertEqual(server_sizes, [(4, 5), (4, 5)])

    @unittest.skipUnless(WIN32, "requires the native Win32 display subsystem")
    def test_win32_window_positions(self):
        from xpra.client.subsystem.window.manager import WindowManagerClient
        from xpra.client.win32.subsystem.display import Win32DisplayClient
        from xpra.util.screen import MonitorLayout

        display = Win32DisplayClient()
        manager = Mock(modal_windows=False)
        manager.get_subsystem.return_value = display
        manager.client.cook_metadata.side_effect = WindowManagerClient.cook_metadata
        parent = Mock(_pos=(-500, -300), sp=display.sp)
        manager._id_to_window = {1: parent}
        for origin, scale, expected, relative in (
            ((-1920, 0), (1, 1), (-1820, 80, 40, 20), (-480, -290)),
            ((0, -720), (1.5, 2), (150, -1280, 60, 40), (-470, -280)),
        ):
            with self.subTest(origin=origin):
                display.xscale, display.yscale = scale
                display._monitor_layout = MonitorLayout({
                    0: {"geometry": (0, 0, 1920, 1080)},
                    1: {"geometry": (*origin, 1920, 720)},
                })
                geometry = (100, 80, 40, 20)
                create = Packet("window-create", 2, *geometry, {})
                WindowManagerClient._process_new_common(manager, create, True)
                self.assertEqual(manager.make_new_window.call_args.args[1:3], (expected, (40, 20)))
                move = Packet("window-move-resize", 2, *geometry, 7)
                WindowManagerClient._process_move_resize(manager, move)
                manager.get_window.return_value.move_resize.assert_called_with(*expected, 7, server_size=geometry[2:])

                metadata = {"parent": 1, "relative-position": (20, 10)}
                create = Packet("window-create", 2, *geometry, metadata)
                WindowManagerClient._process_new_common(manager, create, True)
                self.assertEqual(manager.make_new_window.call_args.args[1], (*relative, *expected[2:]))

    def test_pause_windows_once_unpaused(self):
        # the `pause` signal fired by the UI thread watcher's polling thread
        # is deferred to the UI thread, where it may only run after the `unpause`:
        from types import SimpleNamespace
        from xpra.client.subsystem.window.manager import WindowManagerClient

        def pause_windows(power) -> int:
            refreshes = []
            manager = AdHocStruct()
            manager.get_subsystem = lambda _name: power
            manager.refresh_slowly = lambda: refreshes.append(True)
            WindowManagerClient.pause_windows(manager)
            return len(refreshes)

        self.assertEqual(pause_windows(SimpleNamespace(paused=True)), 1)
        self.assertEqual(pause_windows(SimpleNamespace(paused=False)), 0, "unpaused already")
        self.assertEqual(pause_windows(None), 1, "no power subsystem to check with")

    def test_video_decoders_changed(self):
        from xpra.client.subsystem.window import WindowClient

        client = Mock(subsystems={})
        client.idle_add = lambda fn, *args: fn(*args)
        manager = WindowClient(client)
        csc_modes = {"h264": [], "webp": ("BGRX", )}
        backing = Mock()
        backing.get_encoding_properties.return_value = {"encoding.full_csc_modes": csc_modes}
        # only the window which has a backing can be updated:
        manager._id_to_window = {1: Mock(_backing=backing), 2: Mock(_backing=None)}
        manager.video_decoders_changed()
        client.send.assert_called_once_with(
            WINDOW_REFRESH, 1, 0, 100, {"refresh-now": True}, {"encoding.full_csc_modes": csc_modes},
        )

    def test_restack_above_presents_the_window(self):
        from xpra.client.subsystem.window import manager as manager_module
        from xpra.client.subsystem.window.manager import WindowManagerClient

        def restack(wid: int, detail: int, sibling: int, focused=False):
            windows = {1: Mock(), 2: Mock()}
            windows[1].has_toplevel_focus.return_value = focused
            manager = AdHocStruct()
            manager.get_window = windows.get
            manager.window_stacking_changed = Mock()
            WindowManagerClient._process_restack(manager, Packet("window-restack", wid, detail, sibling))
            window = windows[wid]
            window.restack.assert_called_once_with(windows.get(sibling), int(detail == 0))
            manager.window_stacking_changed.assert_called_once_with()
            return window.present.called

        # above all other windows, ie: `_NET_ACTIVE_WINDOW`:
        self.assertTrue(restack(1, 0, 0))
        # already focused:
        self.assertFalse(restack(1, 0, 0, focused=True))
        # above or below a specific window, or below all the others:
        self.assertFalse(restack(1, 0, 2))
        self.assertFalse(restack(1, 1, 2))
        self.assertFalse(restack(1, 1, 0))
        # turned off:
        with patch.object(manager_module, "RESTACK_PRESENT", False):
            self.assertFalse(restack(1, 0, 0))

    def test_restack_above_activates_the_macos_application(self):
        import sys
        from types import SimpleNamespace
        from xpra.client.subsystem.window import manager as manager_module
        from xpra.client.subsystem.window.manager import WindowManagerClient

        def restack(detail: int, sibling: int, focused=False, osx=True, activate=True, present=True) -> list:
            window = Mock()
            window.has_toplevel_focus.return_value = focused
            manager = AdHocStruct()
            manager.get_window = {1: window}.get
            manager.window_stacking_changed = Mock()
            activated = []
            # a stand-in for the macOS platform module, which cannot be imported elsewhere:
            darwin_gui = SimpleNamespace(activate_window=activated.append)
            with (
                patch.dict(sys.modules, {"xpra.platform.darwin.gui": darwin_gui}),
                patch.object(manager_module, "OSX", osx),
                patch.object(manager_module, "OSX_RESTACK_ACTIVATE", activate),
                patch.object(manager_module, "RESTACK_PRESENT", present),
            ):
                WindowManagerClient._process_restack(manager, Packet("window-restack", 1, detail, sibling))
            return activated

        self.assertEqual(len(restack(0, 0)), 1)
        # not on other platforms, and not when turned off:
        self.assertEqual(restack(0, 0, osx=False), [])
        self.assertEqual(restack(0, 0, activate=False), [])
        self.assertEqual(restack(0, 0, present=False), [])
        # not when the window is already focused, or for other restacks:
        self.assertEqual(restack(0, 0, focused=True), [])
        self.assertEqual(restack(1, 0), [])

    @unittest.skipUnless(WIN32, "win32 only")
    def test_win32_window_stacking(self):
        from xpra.platform.win32 import constants as win32con
        from xpra.platform.win32.window_stacking import Win32WindowStackingWatcher

        def window(hwnd: int, tray=False):
            model = Mock()
            model.is_tray.return_value = tray
            model.get_window_handle.return_value = hwnd
            return model

        # a tray has no window handle at all: `get_window_handle` must not be called on it
        tray = Mock()
        tray.is_tray.return_value = True
        del tray.get_window_handle

        window_client = AdHocStruct()
        window_client._id_to_window = {
            1: window(0x101),
            2: window(0x102),
            3: window(0),
            4: tray,
        }
        window_client.server_window_stacking = True
        window_client.send_window_stacking = Mock()
        window_client.client = AdHocStruct()
        window_client.client.after_handshake = Mock()

        watcher = Win32WindowStackingWatcher(window_client)
        watcher.setup()
        window_client.client.after_handshake.assert_called_once_with(watcher.do_setup)

        prefix = "xpra.platform.win32.window_stacking."
        with patch(prefix + "get_hwnd_stacking", return_value=(0x999, 0x102, 0x101)) as get_hwnd_stacking:
            with patch(prefix + "SetWinEventHook", return_value=0x1234) as set_hook:
                watcher.do_setup()
        # a single hook covers `EVENT_OBJECT_CREATE` .. `EVENT_OBJECT_REORDER`:
        set_hook.assert_called_once()
        self.assertEqual(set_hook.call_args[0][:2], (win32con.EVENT_OBJECT_CREATE, win32con.EVENT_OBJECT_REORDER))
        # only the windows which do have a handle are looked up:
        self.assertEqual(get_hwnd_stacking.call_args[0][0], {0x101: 1, 0x102: 2})
        # `EnumWindows` returns the topmost window first, the packet is bottom-to-top:
        window_client.send_window_stacking.assert_called_once_with((1, 2))

        # events for the controls within a window must not trigger an update:
        watcher.win_event(0, win32con.EVENT_OBJECT_SHOW, 0x101, win32con.OBJID_CLIENT, 9, 0, 0)
        self.assertFalse(watcher.stacking_timer)
        watcher.win_event(0, win32con.EVENT_OBJECT_SHOW, 0x101, win32con.OBJID_CARET, win32con.CHILDID_SELF, 0, 0)
        self.assertFalse(watcher.stacking_timer)
        # whole windows appearing, disappearing or moving in the z-order do:
        watcher.win_event(0, win32con.EVENT_OBJECT_HIDE, 0x101, win32con.OBJID_WINDOW, win32con.CHILDID_SELF, 0, 0)
        self.assertTrue(watcher.stacking_timer)
        watcher.cancel_stacking_timer()
        # reorders are reported against the desktop window using `OBJID_CLIENT`:
        watcher.win_event(0, win32con.EVENT_OBJECT_REORDER, 0x10010, win32con.OBJID_CLIENT, win32con.CHILDID_SELF, 0, 0)
        self.assertTrue(watcher.stacking_timer)

        with patch(prefix + "UnhookWinEvent") as unhook:
            watcher.cleanup()
        unhook.assert_called_once_with(0x1234)
        self.assertFalse(watcher.stacking_timer)
        self.assertIsNone(watcher.hook)
        # the ctypes callback must outlive the hook: events queued before
        # `UnhookWinEvent` can still be delivered
        self.assertIsNotNone(watcher.callback)

    @unittest.skipUnless(OSX, "macOS only")
    def test_darwin_window_stacking(self):
        from xpra.platform.darwin.window_stacking import DarwinWindowStackingWatcher, get_notification_names

        def window(number: int, tray=False):
            model = Mock()
            model.is_tray.return_value = tray
            model.window_number = number
            return model

        # a tray is an `NSStatusItem`: `get_window_handle` must not be called on it
        tray = Mock()
        tray.is_tray.return_value = True
        del tray.get_window_handle

        window_client = AdHocStruct()
        window_client._id_to_window = {
            1: window(101),
            2: window(102),
            3: window(0),
            4: tray,
        }
        window_client.server_window_stacking = True
        window_client.send_window_stacking = Mock()
        window_client.client = AdHocStruct()
        window_client.client.after_handshake = Mock()

        watcher = DarwinWindowStackingWatcher(window_client)
        watcher.setup()
        window_client.client.after_handshake.assert_called_once_with(watcher.do_setup)

        def get_nswindow(win):
            number = win.window_number
            if not number:
                # not realized yet: no `NSWindow`
                return None
            nswindow = Mock()
            nswindow.windowNumber.return_value = number
            return nswindow

        prefix = "xpra.platform.darwin.window_stacking."
        # 999 is a window of ours which is not a client window (ie: the splash screen):
        with patch(prefix + "get_nswindow", side_effect=get_nswindow):
            with patch(prefix + "get_window_numbers", return_value=(999, 102, 101)):
                with patch(prefix + "NSNotificationCenter") as center:
                    watcher.do_setup()
        # a single observer for every notification, matched on the name only:
        add_observer = center.defaultCenter.return_value.addObserver_selector_name_object_
        self.assertEqual(add_observer.call_count, len(get_notification_names()))
        for call in add_observer.call_args_list:
            self.assertEqual(call[0][0], watcher.observer)
            self.assertEqual(call[0][1], b"orderMayHaveChanged:")
        # the window server returns the topmost window first, the packet is bottom-to-top:
        window_client.send_window_stacking.assert_called_once_with((1, 2))

        # the notifications are coalesced:
        self.assertFalse(watcher.stacking_timer)
        watcher.schedule_update()
        timer = watcher.stacking_timer
        self.assertTrue(timer)
        watcher.schedule_update()
        self.assertEqual(watcher.stacking_timer, timer)

        with patch(prefix + "NSNotificationCenter") as center:
            watcher.cleanup()
        center.defaultCenter.return_value.removeObserver_.assert_called_once()
        self.assertFalse(watcher.stacking_timer)
        self.assertIsNone(watcher.observer)

    def test_windowmanager(self):
        with DisplayContext():
            from xpra.client.subsystem.window import WindowClient
            # `get_mouse_position` delegates to the owning client
            # (`WindowPointer.get_mouse_position`), and the test harness
            # provides it as the client stand-in:
            opts = AdHocStruct()
            opts.system_tray = True
            opts.cursors = True
            opts.bell = True
            opts.input_devices = True
            opts.min_size = "100x100"
            opts.max_size = "2000x2000"
            opts.pixel_depth = 24
            opts.windows = True
            opts.sharing = "no"
            opts.window_close = "forward"
            opts.modal_windows = True
            opts.border = "red"
            opts.tray_icon = "yes"
            self._test_mixin_class(WindowClient, opts, {"window": {"stacking": True}})
            self.assertNotIn("sync-stacking", self.mixin.get_window_caps())
            self.mixin.send_window_stacking((3, 1, 3, 2))
            self.verify_packet(-1, (WINDOW_STACKING, [3, 1, 2]))
            packet_count = len(self.packets)
            self.mixin.send_window_stacking((3, 1, 2))
            self.assertEqual(len(self.packets), packet_count)
            self.mixin.server_window_stacking = False
            self.mixin.send_window_stacking((2, 1))
            self.assertEqual(len(self.packets), packet_count)

    def test_tray_not_available(self):
        from xpra.client.subsystem.window.tray import WindowTray
        tray = Mock()
        tray.make_system_tray.return_value = None
        with self.assertRaisesRegex(RuntimeError, "could not instantiate a system tray for window 0x10"):
            WindowTray.setup_system_tray(tray, tray, 16, 16, 24, 24, typedict())


def main():
    unittest.main()


if __name__ == '__main__':
    main()
