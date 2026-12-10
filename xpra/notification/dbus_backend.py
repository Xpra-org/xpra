# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
from time import monotonic
from typing import Any
from collections.abc import Sequence

from xpra.exit_codes import ExitValue
from xpra.dbus.notifications import validated_hints
from xpra.notification.common import IconData, decompress_image_data, PROXY_NAME
from xpra.util.env import first_time
from xpra.util.str_fn import csv, Ellipsizer
from xpra.dbus.helper import native_to_dbus, dbus_to_native
from xpra.notification.base import NotifierBase, log, NID
import dbus
from dbus.mainloop.glib import DBusGMainLoop, threads_init
from dbus.exceptions import DBusException

threads_init()
DBusGMainLoop(set_as_default=True)

NOTIFICATION_APP_NAME = os.environ.get("XPRA_NOTIFICATION_APP_NAME", "%s (via Xpra)")
FD_NOTIFICATIONS = "org.freedesktop.Notifications"


class DBUSNotifier(NotifierBase):

    def __init__(self, *args):
        super().__init__(*args)
        self.app_name_format = NOTIFICATION_APP_NAME
        self.last_notification: Sequence[Any] = ()
        self.cleaning_up = False
        self.actual_notification_id: dict[int, int] = {}
        self.dbus_session = dbus.SessionBus()
        self.dbusnotify = self.setup_dbusnotify()
        server_info = self.get_server_information()
        self.loop_check(server_info)
        self.handles_actions = "actions" in self.get_capabilities()
        self.may_retry = True
        self.spec_version = self.get_spec_version(server_info)
        log("dbus.get_default_main_loop()=%s", dbus.get_default_main_loop())

    def setup_dbusnotify(self) -> dbus.Interface:
        self.org_fd_notifications = self.dbus_session.get_object(FD_NOTIFICATIONS, '/org/freedesktop/Notifications')
        self.org_fd_notifications.connect_to_signal("NotificationClosed", self.NotificationClosed)
        self.org_fd_notifications.connect_to_signal("ActionInvoked", self.ActionInvoked)
        # connect_to_signal("HelloSignal", hello_signal_handler, dbus_interface="com.example.TestService", arg0="Hello")
        dbusnotify = dbus.Interface(self.org_fd_notifications, FD_NOTIFICATIONS)
        log("using dbusnotify: %s(%s)", type(dbusnotify), FD_NOTIFICATIONS)
        return dbusnotify

    def get_server_information(self) -> tuple[str, ...]:
        server_info = tuple(str(dbus_to_native(x)) for x in self.dbusnotify.GetServerInformation())
        log("server info=%s", server_info)
        return server_info

    def loop_check(self, server_info: Sequence[str]) -> None:
        # if the notification service we would be forwarding to is an xpra forwarder,
        # (ie: we share the session bus with an xpra server which claimed the name)
        # then everything we send it comes straight back to us: refuse to use this backend.
        # (the caller falls back to another notifier - see `make_instance`)
        if server_info and server_info[0] == PROXY_NAME:
            raise RuntimeError(f"the {FD_NOTIFICATIONS!r} service on this bus is an xpra notification forwarder,"
                               " using it would create a loop")

    def get_spec_version(self, server_info: Sequence[str] = ()) -> tuple[int, ...]:
        if not server_info:
            server_info = self.get_server_information()
        try:
            self.spec_version = tuple(int(x) for x in server_info[3].split("."))[:2]  # "1.2" -> (1, 2)
        except (IndexError, TypeError, ValueError):
            self.spec_version = (0, 9)
        return self.spec_version

    def get_capabilities(self) -> Sequence[str]:
        caps = tuple(str(x) for x in self.dbusnotify.GetCapabilities())
        log("capabilities=%s", csv(caps))
        return caps

    def cleanup(self) -> None:
        # closing notifications from here races with the client shutting down
        # (main loop / session bus going away), so the async `CloseNotification`
        # calls below often fail with `NoReply: Remote peer disconnected` -
        # those failures are expected and should not be logged as warnings:
        self.cleaning_up = True
        nids = list(self.actual_notification_id.items())
        self.actual_notification_id = {}
        for nid, actual_id in nids:
            self.do_close(nid, actual_id)
        super().cleanup()
        self.dbusnotify = None

    def show_notify(self, dbus_id: str, tray, nid: NID,
                    app_name: str, replaces_nid: NID, app_icon: str,
                    summary: str, body: str, actions: Sequence[str], hints: dict, expire_timeout: int,
                    icon: IconData | None) -> None:
        if not self.dbus_check(dbus_id):
            return
        if not self.dbusnotify:
            return
        self.may_retry = True
        self.last_notification = (
            dbus_id, tray, nid,
            app_name, replaces_nid, app_icon,
            summary, body, actions, hints, expire_timeout,
            icon,
        )
        try:
            self.dbus_notify(*self.last_notification)
        except Exception as e:
            log("dbus_notify%s", self.last_notification, exc_info=True)
            log.error("Error: dbus notify failed")
            log.estr(e)
            self.notify_failed(nid)

    def dbus_notify(self, dbus_id: str, tray, nid: NID,
                    app_name: str, replaces_nid: NID, app_icon: str,
                    summary: str, body: str, actions: Sequence[str], hints: dict, expire_timeout: int,
                    icon: IconData | None) -> None:
        icon_string = self.get_icon_string(nid, app_icon, icon, hints)
        log("get_icon_string%s=%s", (nid, app_icon, Ellipsizer(icon)), icon_string)
        if app_name == "Xpra":
            # don't show "Xpra (via Xpra)"
            app_str = "Xpra"
        else:
            try:
                app_str = self.app_name_format % app_name
            except TypeError:
                app_str = app_name or "Xpra"

        def NotifyReply(notification_id) -> None:
            log("NotifyReply(%s) for nid=%i", notification_id, nid)
            self.actual_notification_id[int(nid)] = int(notification_id)

        def NotifyError(dbus_error, *args) -> bool:
            log("NotifyError(%s, %s) for nid=%i", dbus_error, args, nid)
            return self.NotifyError(nid, dbus_error)

        dbus_hints = self.to_dbus_hints(hints)
        replaces_id = 0
        if int(replaces_nid) > 0:
            replaces_id = self.actual_notification_id.get(int(replaces_nid), 0)
        log("calling %s%s", self.dbusnotify.Notify,
            (app_str, replaces_id, icon_string, summary, body, actions, dbus_hints, expire_timeout))
        self.dbusnotify.Notify(app_str, replaces_id, icon_string, summary, body, actions, dbus_hints, expire_timeout,
                               reply_handler=NotifyReply,
                               error_handler=NotifyError)

    def to_dbus_hints(self, h: dict) -> dbus.types.Dictionary:
        vhints = validated_hints(h)
        dbus_hints = dbus.types.Dictionary(vhints, signature="sv")
        for k, v in vhints.items():
            dbus_hints[native_to_dbus(k)] = native_to_dbus(v)
        # we always send the attribute as `image-data` in our own metadata:
        image_data: IconData | None = h.get("image-data")
        if image_data and image_data[0] == "png":
            args = decompress_image_data(image_data)
            if args and args[0] > 0 and args[1] > 0:
                if self.spec_version >= (1, 2):
                    image_attr = "image-data"
                elif self.spec_version == (1, 1):
                    image_attr = "image_data"
                else:
                    image_attr = "icon_data"
                from dbus import Struct
                elements = [native_to_dbus(x, intsize=32) for x in args]
                log("elements=%s", elements)
                dbus_hints[image_attr] = Struct(elements, signature="iiibiiay")
        log("to_dbus_hints(%s)=%s", h, dbus_hints)
        return dbus.types.Dictionary(dbus_hints, signature="sv")

    def _find_nid(self, actual_id) -> int:
        aid = int(actual_id)
        for k, v in self.actual_notification_id.items():
            if v == aid:
                return k
        return 0

    def NotificationClosed(self, actual_id: dbus.UInt32, reason) -> None:
        nid = self._find_nid(actual_id)
        reason_str = {
            1: "expired",
            2: "dismissed by the user",
            3: "closed by a call to CloseNotification",
            4: "Undefined/reserved reasons",
        }.get(int(reason), str(reason))
        log("NotificationClosed(%s, %s) nid=%s, reason=%s", actual_id, reason, nid, reason_str)
        if nid:
            self.actual_notification_id.pop(nid, None)
            self.clean_notification(nid)
            if self.closed_cb:
                self.closed_cb(nid, int(reason), reason_str)

    def ActionInvoked(self, actual_id: dbus.UInt32, action) -> None:
        nid = self._find_nid(actual_id)
        log("ActionInvoked(%s, %s) nid=%s", actual_id, action, nid)
        if nid and self.action_cb:
            self.action_cb(nid, str(action))
        self.clean_notification(nid)

    def NotifyError(self, nid: NID, dbus_error) -> bool:
        if not self.dbusnotify:
            return False
        try:
            if isinstance(dbus_error, DBusException):
                message = dbus_error.get_dbus_message()
                dbus_error_name = dbus_error.get_dbus_name()
                if dbus_error_name != "org.freedesktop.DBus.Error.ServiceUnknown":
                    log.error("unhandled dbus exception: %s, %s", message, dbus_error_name)
                    self.notify_failed(nid)
                    return False

                # we only keep the arguments of the last notification, so we can only retry that one:
                if not self.may_retry or not self.last_notification or self.last_notification[2] != nid:
                    log.error("Error: cannot send notification via dbus,")
                    log.error(" check that you notification service is operating properly")
                    self.notify_failed(nid)
                    return False
                self.may_retry = False

                log.info("trying to re-connect to the notification service")
                # try to connect to the notification again (just once):
                self.dbusnotify = self.setup_dbusnotify()
                # and retry - which will call us again if it fails:
                self.dbus_notify(*self.last_notification)
                return False
        except Exception:
            log("cannot filter error", exc_info=True)
        log.error("Error processing notification:")
        log.estr(dbus_error)
        self.notify_failed(nid)
        return False

    def close_notify(self, nid: NID) -> None:
        actual_id = self.actual_notification_id.get(int(nid))
        if actual_id is None:
            log("close_notify(%i) actual notification not found, already closed?", nid)
            return
        log("close_notify(%i) actual id=%s", nid, actual_id)
        self.do_close(nid, actual_id)

    def do_close(self, nid: NID, actual_id: int) -> None:
        log("do_close_notify(%i)", actual_id)
        if not self.dbusnotify:
            return

        def CloseNotificationReply() -> None:
            # `actual_notification_id` is keyed by our own notification id, not the actual one:
            self.actual_notification_id.pop(int(nid), None)
            self.clean_notification(nid)

        def CloseNotificationError(dbus_error, *_args) -> None:
            if self.cleaning_up:
                # shutting down: the close call failing is expected, don't warn
                log("error closing notification %s during cleanup: %s", actual_id, dbus_error)
            elif first_time(f"close-notification-{actual_id}"):
                log.warn("Error: error closing notification:")
                log.warn(" %s", dbus_error)
            self.clean_notification(nid)

        self.dbusnotify.CloseNotification(actual_id,
                                          reply_handler=CloseNotificationReply,
                                          error_handler=CloseNotificationError)


def DBUS_Notifier_factory(*args) -> DBUSNotifier | None:
    try:
        return DBUSNotifier(*args)
    except Exception as e:
        log.warn("Warning: failed to instantiate the dbus notification handler")
        if str(e).startswith("org.freedesktop.DBus.Error.ServiceUnknown:"):
            log.warn(f" you may need to start a notification service for {FD_NOTIFICATIONS!r}")
        else:
            log.warn(" %s", e)
        log.warn(" disable notification to avoid this warning")
        return None


def main():
    # pylint: disable=import-outside-toplevel
    from xpra.gtk.util import gtk_main
    from xpra.os_util import gi_import
    Gtk = gi_import("Gtk")
    GLib = gi_import("GLib")

    def show() -> bool:
        n = DBUS_Notifier_factory()
        # actions = ["0", "Hello", "1", "Bye"]
        actions = ()
        n.show_notify("", None, 0, "Test", 0, "",
                      "Summary", "Body line1\nline2...",
                      actions, {}, 0, None)
        return False

    GLib.idle_add(show)
    GLib.timeout_add(20000, Gtk.main_quit)
    gtk_main()


def run_notify(args: list[str]) -> ExitValue:
    title = args[0]
    body = args[1] if len(args) >= 2 else ""
    log.enable_debug()
    notifier = DBUSNotifier()
    notifier.app_name_format = "%s"
    actions = ()  # ("0", "Hello", "1", "Goodbye")
    hints = {
        "image-path": "/usr/share/xpra/icons/encoding.png",
    }
    nid = int(monotonic()) % 2**16
    notifier.show_notify("dbus-id", None, nid, "xpra test app", 0, "",
                         title, body,
                         actions, hints, 60*1000, None)
    nid += 1
    from xpra.os_util import gi_import
    GLib = gi_import("GLib")
    loop = GLib.MainLoop()
    GLib.timeout_add(5 * 1000, loop.quit)
    loop.run()
    return 0


if __name__ == "__main__":
    main()
