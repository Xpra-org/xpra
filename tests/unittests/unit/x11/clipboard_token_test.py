#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import subprocess
import sys
import unittest

from unit.server_test_util import ServerTestUtil
from xpra.os_util import OSX, POSIX

# Every change of owner must be announced to the peer, whatever type of peer it is,
# and it must only be announced once: a duplicate reaches the peer later,
# and can take the selection back from an application which has claimed it since.
#
# The applications which own the selection run in a process of their own:
# the X11 server only sends `SelectionClear` when a different client takes over.
#
# The checks also run in a subprocess: binding the X11 bindings to a display is process-global
# and cannot be undone (see `clipboard_incr_test`)
COMMON = r"""
import os
import sys
from time import monotonic, sleep

from xpra.os_util import gi_import
from xpra.x11.bindings.display_source import init_display_source
from xpra.x11.bindings.loop import register_glib_source

GObject = gi_import("GObject")
GLib = gi_import("GLib")

init_display_source()
register_glib_source(GLib.MainContext.default())

from xpra.util.gobject import one_arg_signal
from xpra.x11.bindings.core import constants
from xpra.x11.bindings.window import X11WindowBindings
from xpra.x11.dispatch import add_event_receiver
from xpra.x11.error import xsync
from xpra.x11.selection.common import strings_to_xatoms

X11Window = X11WindowBindings()
"""

OWNERS = COMMON + r"""
class Owner(GObject.GObject):
    __gsignals__ = {
        "x11-selection-request": one_arg_signal,
        "x11-selection-clear": one_arg_signal,
    }

    def __init__(self):
        super().__init__()
        with xsync:
            self.xid = X11Window.CreateWindow(X11Window.get_root_xid(), -1, -1,
                                              event_mask=constants["PropertyChangeMask"],
                                              inputoutput=constants["InputOnly"])
        add_event_receiver(self.xid, self)

    def do_x11_selection_clear(self, event) -> None:
        pass

    def do_x11_selection_request(self, event) -> None:
        target = str(event.target)
        prop = str(event.property)
        with xsync:
            if target == "TARGETS":
                X11Window.XChangeProperty(event.requestor, prop, "ATOM", 32, strings_to_xatoms(("UTF8_STRING", )))
            else:
                X11Window.XChangeProperty(event.requestor, prop, "UTF8_STRING", 8, b"value")
            X11Window.sendSelectionNotify(event.requestor, event.selection, target, prop, event.time)


GObject.type_register(Owner)

owners = {"first": Owner(), "second": Owner()}
loop = GLib.MainLoop()


def read_commands(fd, _condition) -> bool:
    data = os.read(fd, 4096)
    if not data:
        loop.quit()
        return False
    # ie: "first SELECTION", or "none SELECTION" to clear it
    for line in data.decode().splitlines():
        name, selection = line.split()
        with xsync:
            X11Window.XSetSelectionOwner(owners[name].xid if name in owners else 0, selection)
    return True


GLib.io_add_watch(sys.stdin.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, read_commands)
print("ready", flush=True)
loop.run()
"""

CHECKS = COMMON + r"""
import subprocess

from xpra.net.packet_type import CLIPBOARD_DATA
from xpra.x11.selection.clipboard import X11Clipboard

owners = subprocess.Popen((sys.executable, "-c", sys.argv[1]), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
if owners.stdout.readline().strip() != "ready":
    raise RuntimeError("the selection owners did not start")

# long enough for a duplicate to be sent, the longest delay is 80ms:
WAIT = 0.5


def pump() -> None:
    context = GLib.MainContext.default()
    deadline = monotonic() + WAIT
    while monotonic() < deadline:
        context.iteration(False)
        sleep(0.002)


class Case:
    def __init__(self, mode: str, xfixes: bool):
        self.name = "%s xfixes=%s" % (mode, xfixes)
        self.xfixes = xfixes
        self.selection = "XPRATOKENTEST" + mode + str(xfixes)
        self.tokens = 0
        self.helper = X11Clipboard(self.send)
        self.helper.init_proxies([self.selection])
        self.proxy = proxy = self.helper._clipboard_proxies[self.selection]
        proxy.set_enabled(True)
        # the steps follow each other too closely for the back-off, which would delay the tokens:
        proxy.TOKEN_BACKOFF_MAX = 0
        proxy.set_want_targets(mode != "bare")
        proxy.set_greedy_client(mode == "greedy")
        if not proxy.xfixes:
            print("FAIL no XFixes events")
        if not xfixes:
            # as if the extension was missing:
            proxy.xfixes = False
            proxy.do_selection_notify_event = lambda event: None

    def send(self, packet_type, *_args) -> None:
        if packet_type == CLIPBOARD_DATA:
            self.tokens += 1


cases = [Case(mode, xfixes) for mode in ("bare", "want", "greedy") for xfixes in (True, False)]

# who takes the selection, how many tokens this must send,
# and if this can be detected without XFixes: only when we are the one losing the selection
for owner, expected, always in (
    ("first", 1, False),
    ("second", 1, False),
    ("peer", 0, True),
    ("first", 1, True),
    ("second", 1, False),
    ("peer", 0, True),
    ("none", 1, True),
    ("first", 1, False),
    ("none", 0, True),
):
    for case in cases:
        case.tokens = 0
        if owner == "peer":
            case.proxy.got_token(("UTF8_STRING", ))
        else:
            owners.stdin.write("%s %s\n" % (owner, case.selection))
    owners.stdin.flush()
    pump()
    for case in cases:
        count = expected if (always or case.xfixes) else 0
        if case.tokens != count:
            print("FAIL %s: owner=%s sent %i tokens instead of %i" % (case.name, owner, case.tokens, count))

for case in cases:
    case.helper.cleanup()
owners.stdin.close()
owners.wait(10)
print("done")
"""


class X11ClipboardTokenTest(ServerTestUtil):

    def test_each_owner_change_sends_one_token(self):
        display = self.find_free_display()
        xvfb = self.start_Xvfb(display)
        try:
            env = os.environ.copy()
            env["DISPLAY"] = display
            proc = subprocess.run(
                (sys.executable, "-c", CHECKS, OWNERS),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, check=False, env=env, timeout=120,
            )
        finally:
            xvfb.terminate()
        self.assertEqual(proc.returncode, 0, f"checks did not run:\n{proc.stderr}")
        self.assertIn("done", proc.stdout, f"checks did not complete:\n{proc.stderr}")
        failures = [line for line in proc.stdout.splitlines() if line.startswith("FAIL ")]
        self.assertFalse(failures, "\n".join(failures))


def main():
    # can only work with an X11 server
    if POSIX and not OSX:
        unittest.main()


if __name__ == '__main__':
    main()
