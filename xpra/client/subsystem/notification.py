# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.
# pylint: disable-msg=E1101

from time import monotonic
from typing import Any
from collections import deque
from collections.abc import Buffer, Sequence, Callable

from xpra.common import noop
from xpra.constants import NotificationID
from xpra.platform.paths import get_icon_filename
from xpra.platform.notification import get_backends
from xpra.net.common import Packet, packet_handler
from xpra.util.objects import typedict, make_instance
from xpra.util.str_fn import repr_ellipsized, csv
from xpra.util.env import envbool, envint, first_time
from xpra.client.base import features
from xpra.client.base.stub import StubClientSubsystem
from xpra.net.packet_type import NOTIFICATION_CLOSE, NOTIFICATION_SHOW, NOTIFICATION_ACTION
from xpra.log import Logger

log = Logger("notify")

NATIVE_NOTIFIER = envbool("XPRA_NATIVE_NOTIFIER", True)
THREADED_NOTIFICATIONS = envbool("XPRA_THREADED_NOTIFICATIONS", True)
# set this to 1 to prevent the server from bypassing "do not disturb" using critical notifications (urgency=2):
MAX_URGENCY = envint("XPRA_NOTIFICATION_MAX_URGENCY", 2)
# new notifications allowed within `RATE_WINDOW` seconds,
# (replacing an existing notification does not count)
RATE_LIMIT = envint("XPRA_NOTIFICATION_RATE_LIMIT", 20)
RATE_WINDOW = 10
MAX_NOTIFICATION_ACTION_FIELDS = 256
MAX_NOTIFICATION_ACTION_FIELD_SIZE = 4096
MAX_NOTIFICATION_HINTS = 32


notifier = None


class NotificationClient(StubClientSubsystem):
    """
    Mixin for clients that handle notifications
    """
    __slots__ = ("callbacks", "client_supports", "enabled", "notifier", "server", "shown", "show_times")
    PREFIX = "notification"

    def __init__(self, client=None):
        StubClientSubsystem.__init__(self, client)
        self.client_supports = False
        self.server = False
        self.enabled = False
        self.notifier = None
        self.callbacks: dict[int, Callable] = {}
        # the notifications we have shown (used as an ordered set),
        # and when we have shown new ones, for rate limiting:
        self.shown: dict[int, None] = {}
        self.show_times: deque[float] = deque()

    def init(self, opts) -> None:
        self.enabled = opts.notifications

    def load(self):
        if not self.enabled:
            return
        try:
            from xpra import notification
            if not notification:
                # cythonized code can bind None for missing imports
                raise ImportError("xpra.notification")
        except ImportError:
            log.warn("Warning: notification module not found")
            self.enabled = False
            return
        self.client_supports = True
        self.notifier = self.make_notifier()
        log("using notifier=%s", self.notifier)
        self.enabled = self.notifier is not None
        self.client_supports = self.notifier is not None
        global notifier
        notifier = self.notifier

    def preload_decode(self) -> None:
        # `sanitize_icon_data` runs on the decode thread, where a first-time import
        # would be blocked by the seccomp filter - so do them here instead.
        # It also *encodes* a PNG, so pre-warm pillow's save path (which pulls in the
        # plugin's encoder) by actually encoding a throwaway image:
        if not self.enabled:
            return
        try:
            from PIL import Image
            from xpra.codecs.pillow.decoder import open_only
            from xpra.notification.common import image_data
            log("preload_decode() open_only=%s, image_data=%s", open_only, image_data)
            image_data(Image.new("RGBA", (1, 1)))
        except ImportError as e:
            log("preload_decode()", exc_info=True)
            log.info("notification icons require python-pillow: %s", e)

    def cleanup(self) -> None:
        n = self.notifier
        log("NotificationClient.cleanup() notifier=%s", n)
        if n:
            self.notifier = None
            with log.trap_error(f"Error on notifier {n!r} cleanup"):
                n.cleanup()
            global notifier
            notifier = None

    def parse_server_capabilities(self, c: typedict) -> bool:
        self.server = "notification" in c
        self.enabled = self.client_supports
        return True

    def get_caps(self) -> dict[str, Any]:
        enabled = self.client_supports
        caps: dict[str, Any] = {
            NotificationClient.PREFIX: enabled,
        }
        return caps

    def make_notifier(self):
        nc = self.client.get_notifier_classes()
        log("make_notifier() notifier classes: %s", csv(nc))
        return make_instance(nc, self.notification_closed, self.notification_action)

    def notification_closed(self, nid: int, reason=3, text="") -> None:
        log("notification_closed(%i, %i, %s)", nid, reason, text)
        self.shown.pop(nid, None)
        if callback := self.callbacks.pop(nid, None):
            callback("notification-close", nid, reason, text)
        elif self.server:
            self.send("notification-close", nid, reason, text)

    def notification_action(self, nid: int, action_id: str) -> None:
        log("notification_action(%i, %s)", nid, action_id)
        if callback := self.callbacks.get(nid, None):
            callback("notification-action", nid, action_id)
        elif self.server:
            self.send(NOTIFICATION_ACTION, nid, action_id)

    @staticmethod
    def get_native_notifier_classes() -> Sequence[Callable]:
        # the toolkit-independent (native) notifiers;
        # the concrete client's `get_notifier_classes` composes these with its
        # own toolkit-specific variants (see `UIXpraClient.get_notifier_classes`).
        ncs = get_backends() if NATIVE_NOTIFIER else ()
        log("get_native_notifier_classes() %s.%s()=%s (native=%s)",
            get_backends.__module__, get_backends.__name__, ncs, NATIVE_NOTIFIER)
        return ncs

    def notify_client(self, nid: int | NotificationID, summary: str, body: str, actions: Sequence[str] = (),
                      hints: dict | None = None, expire_timeout=10 * 1000, icon_name: str = "", callback=noop) -> None:
        log("notify_client%s client_supports=%s, notifier=%s",
            (nid, summary, body, actions, hints, expire_timeout, icon_name),
            self.client_supports, self.notifier)
        if callback:
            self.callbacks[nid] = callback
        n = self.notifier
        if not self.client_supports or not n:
            # just log it instead:
            log.info("%s", summary)
            if body:
                for x in body.splitlines():
                    log.info(" %s", x)
            return

        def show_notification() -> None:
            try:
                from xpra.notification.common import parse_image_path, strip_unsafe_markup
                icon_filename = get_icon_filename(icon_name)
                icon = parse_image_path(icon_filename)
                # the xpra system tray is owned by the `tray` subsystem (which may be disabled):
                tray_subsystem = self.get_subsystem("tray")
                tray = tray_subsystem.tray if tray_subsystem else None
                # the body may include messages from the server, ie: the disconnection reason
                n.show_notify("", tray, int(nid), "Xpra", int(nid), "",
                              summary, strip_unsafe_markup(body), actions, hints or {}, expire_timeout, icon)
            except Exception as e:
                log("failed to show notification", exc_info=True)
                log.error("Error: cannot show notification")
                log.error(" '%s'", summary)
                log.estr(e)

        if THREADED_NOTIFICATIONS:
            show_notification()
        else:
            self.idle_add(show_notification)

    def supported_icon_data(self, icon_data, what="icon"):
        if not isinstance(icon_data, (tuple, list)) or len(icon_data) != 4:
            return None
        coding, width, height, data = icon_data
        if not isinstance(coding, str) or type(width) is not int or type(height) is not int or not isinstance(data, Buffer):
            return None
        # drop icon data we have no decoder for,
        # weak dependency on the `Encodings` subsystem:
        encoding = self.get_subsystem("encoding")
        core_encodings = encoding.get_core_encodings() if encoding else ()
        if coding not in core_encodings:
            log.warn(f"Warning: unsupported notification {what} encoding {coding!r}")
            log.warn(f" supported encodings: {csv(core_encodings)}")
            return None
        return icon_data

    # these handlers hand the packet to the decode thread, which parses the icons the
    # server sent us; they must stay on the UI thread (`main_thread=True`) so that they
    # reach the decode queue in the order the server sent them - do not "optimize" it away.
    @packet_handler(NOTIFICATION_SHOW, main_thread=True)
    def _process_show(self, packet: Packet) -> None:
        if not self.enabled:
            log("process_notify_show: ignoring packet, notifications are disabled")
            return
        if len(packet) not in (9, 10, 12):
            raise ValueError(f"invalid notification packet size {len(packet)}")
        self.client._ui_event()
        from xpra.notification.common import (  # pylint: disable=import-outside-toplevel
            strip_unsafe_markup, limit_actions, clamp_expire_timeout,
            MAX_APP_NAME, MAX_SUMMARY, MAX_BODY,
        )
        from xpra.util.str_fn import single_line, clean_text, truncate  # pylint: disable=import-outside-toplevel
        dbus_id = packet.get_str(1, 128)
        nid = packet.get_u64(2)
        app_name = truncate(single_line(packet.get_str(3)), MAX_APP_NAME)
        replaces_nid = packet.get_u64(4)
        app_icon = packet.get_str(5, 128)
        summary = truncate(single_line(packet.get_str(6)), MAX_SUMMARY)
        # notification daemons may interpret the body as markup:
        body = truncate(strip_unsafe_markup(clean_text(packet.get_str(7))), MAX_BODY)
        expire_timeout = clamp_expire_timeout(packet.get_i64(8))
        icon = None
        actions: Sequence[str] = ()
        hints: dict = {}
        if len(packet) >= 10:
            # IconData or ()
            icon = packet.get_sequence(9)
        if len(packet) >= 12:
            actions = limit_actions(packet.get_strs(10, MAX_NOTIFICATION_ACTION_FIELDS, MAX_NOTIFICATION_ACTION_FIELD_SIZE))
            hints = dict(packet.get_dict(11, MAX_NOTIFICATION_HINTS))
        if "urgency" in hints:
            try:
                hints["urgency"] = min(MAX_URGENCY, max(0, int(hints["urgency"])))
            except (TypeError, ValueError):
                hints.pop("urgency")
        if not self.rate_check(nid, replaces_nid):
            log("rate limit: dropping notification %i %r", nid, summary)
            if first_time("notification-rate-limit"):
                log.warn("Warning: too many notifications, some have been dropped")
            self.notification_closed(nid, 4, "too many notifications")
            return
        # note: if the server doesn't support notification forwarding,
        # it can still send us the messages (via xpra control or the dbus interface)
        log("_process_show(%s) notifier=%s, server=%s",
            repr_ellipsized(packet), self.notifier, self.server)
        log("notification actions=%s, hints=%s", actions, hints)
        assert self.notifier
        self.add_decode_work(self._decode_notification_icons, dbus_id, nid, app_name, replaces_nid, app_icon,
                             summary, body, actions, hints, expire_timeout, icon)

    def rate_check(self, nid: int, replaces_nid: int) -> bool:
        if nid in self.shown or replaces_nid in self.shown:
            # this only updates a notification already on screen
            return True
        now = monotonic()
        while self.show_times and now - self.show_times[0] > RATE_WINDOW:
            self.show_times.popleft()
        if len(self.show_times) >= RATE_LIMIT:
            return False
        self.show_times.append(now)
        self.shown[nid] = None
        # in case we don't get notified when notifications are closed:
        while len(self.shown) > 256:
            self.shown.pop(next(iter(self.shown)))
        return True

    def _decode_notification_icons(self, dbus_id: str, nid: int, app_name: str, replaces_nid: int, app_icon: str,
                                   summary: str, body: str, actions: Sequence[str], hints: dict,
                                   expire_timeout: int, icon) -> None:
        """
        this runs from the decode thread (see `xpra/client/subsystem/decode.py`):
        every icon the server sent is re-encoded into a PNG of our own making, so that the
        notification backends - and the notification daemon we hand the icon to - never parse
        the bytes that came off the network. See `sanitize_icon_data`.
        """
        from xpra.notification.common import sanitize_icon_data  # pylint: disable=import-outside-toplevel
        # only decode icon encodings we actually have a decoder for:
        icon = sanitize_icon_data(self.supported_icon_data(icon, "icon"))
        for attr, what in (("app-icon-data", "app-icon"), ("image-data", "image")):
            if icon_data := hints.get(attr):
                if safe := sanitize_icon_data(self.supported_icon_data(icon_data, what)):
                    hints[attr] = safe
                else:
                    hints.pop(attr)
        self.idle_add(self._show_notification, dbus_id, nid, app_name, replaces_nid, app_icon,
                      summary, body, actions, hints, expire_timeout, icon)

    def _show_notification(self, dbus_id: str, nid: int, app_name: str, replaces_nid: int, app_icon: str,
                           summary: str, body: str, actions: Sequence[str], hints: dict,
                           expire_timeout: int, icon) -> None:
        """ this runs from the UI thread, with icons we have re-encoded ourselves """
        if not self.enabled or not self.notifier:
            return
        # this one of the few places where we actually do care about character encoding:
        # WindowTray is composed into the window subsystem only with systray enabled.
        window = self.get_subsystem("window") if features.systray else None
        if window:
            tray = window.get_tray_window(app_name, hints)
        else:
            tray_subsystem = self.get_subsystem("tray")
            tray = tray_subsystem.tray if tray_subsystem else None
        log("get_tray_window(%s)=%s", app_name, tray)
        try:
            self.notifier.show_notify(dbus_id, tray, nid,
                                      app_name, replaces_nid, app_icon,
                                      summary, body, actions, hints, expire_timeout, icon)
        except Exception as e:
            log("show_notify(..)", exc_info=True)
            log.error("Error: failed to show notification %r", summary)
            log.estr(e)
            # so the server doesn't think it is still on screen:
            self.notification_closed(nid, 4, "failed to show the notification")

    @packet_handler(NOTIFICATION_CLOSE, main_thread=True)
    def _process_close(self, packet: Packet) -> None:
        if not self.enabled:
            return
        packet.check_len(2, 2)
        assert self.notifier
        nid = packet.get_u64(1)
        log("_process_close(%s)", nid)
        # this goes through the decode queue (which is FIFO) even though it has nothing to
        # decode: otherwise a close could overtake the show it refers to (which now waits
        # for its icons to be decoded), leaving the notification stuck on screen
        self.add_decode_work(self._closed_notification, nid)

    def _closed_notification(self, nid: int) -> None:
        """ this runs from the decode thread, and only to preserve the ordering (see above) """
        self.idle_add(self._close_notification, nid)

    def _close_notification(self, nid: int) -> None:
        """ this runs from the UI thread """
        self.shown.pop(nid, None)
        if self.enabled and self.notifier:
            self.notifier.close_notify(nid)
