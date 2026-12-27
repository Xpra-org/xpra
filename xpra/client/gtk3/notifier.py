# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from collections.abc import Sequence

from xpra.notification.common import IconData
from xpra.os_util import gi_import
from xpra.notification.base import NotifierBase, NID
from xpra.log import Logger

Notify = gi_import("Notify")

log = Logger("notify")


class GINotifier(NotifierBase):

    def show_notify(self, dbus_id: str, tray, nid: NID,
                    app_name: str, replaces_nid: NID, app_icon: str,
                    summary: str, body: str, actions: Sequence[str], hints: dict, expire_timeout: int,
                    icon: IconData | None) -> None:
        if not self.dbus_check(dbus_id):
            return
        icon_string = self.get_icon_string(nid, app_icon, icon, hints)
        Notify.init(app_name or "Xpra")
        n = Notify.Notification.new(summary=summary, body=body, icon=icon_string)

        def closed(*_args) -> None:
            self.clean_notification(nid)

        n.connect("closed", closed)
        n.show()

    def close_notify(self, nid: NID) -> None:
        self.clean_notification(nid)

    def cleanup(self) -> None:
        Notify.uninit()
        super().cleanup()


def GI_Notifier_factory(*args) -> GINotifier | None:
    Notify.init("Xpra")
    # the first value says if a notification service has answered:
    info = Notify.get_server_info()
    log("GI_Notifier_factory%s server info=%s", args, info)
    if not info[0]:
        Notify.uninit()
        return None
    return GINotifier(*args)
