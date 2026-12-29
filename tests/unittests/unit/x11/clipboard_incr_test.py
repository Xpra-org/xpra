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

# a selection of our own, so that a real clipboard is never touched:
SELECTION = "XPRAINCRTEST"

# An owner which cannot fit its answer in a single property switches to `INCR`
# and delivers it one chunk at a time. Nothing says the rest of the clipboard
# stops while it does: another target can be converted at the same time, and its
# answer lands on a property of its own.
#
# This runs in a subprocess: binding the X11 bindings to a display is process-global
# and cannot be undone, so doing it in the test process would leave every later test
# with a pointer to a display we are about to kill.
CHECKS = r"""
import struct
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
from xpra.x11.dispatch import add_event_receiver, remove_event_receiver
from xpra.x11.error import xsync, xswallow
from xpra.x11.selection.clipboard import X11Clipboard

SELECTION = sys.argv[1]
BIG = "BIGTARGET"
SMALL = "SMALLTARGET"
CHUNKS = [b"first-half-", b"second-half"]
# bigger than the 4MB we used to read from each property:
LARGE = "LARGETARGET"
LARGE_DATA = bytes(range(256)) * (5 * 4096)
LARGE_INCR = "LARGEINCRTARGET"
LARGE_CHUNKS = [LARGE_DATA, LARGE_DATA[::-1]]
INCR_CHUNKS = {BIG: CHUNKS, LARGE_INCR: LARGE_CHUNKS}
X11Window = X11WindowBindings()
failures = []


def check(name, condition, message):
    if not condition:
        failures.append("%s: %s" % (name, message))


# an owner which serves one target incrementally, and another one in a single property:
class Owner(GObject.GObject):
    __gsignals__ = {
        "x11-selection-request": one_arg_signal,
        "x11-property-notify-event": one_arg_signal,
    }

    def __init__(self, xid: int):
        super().__init__()
        self.xid = xid
        self.incr = {}      # property -> the chunks it has left to deliver

    def do_x11_selection_request(self, event) -> None:
        target = str(event.target)
        prop = str(event.property)
        with xsync:
            if target == "TARGETS":
                X11Window.XChangeProperty(event.requestor, prop, *targets_reply)
            elif chunks := INCR_CHUNKS.get(target):
                total = sum(len(chunk) for chunk in chunks)
                # an empty chunk terminates the transfer:
                self.incr[prop] = list(chunks) + [b""]
                X11Window.XChangeProperty(event.requestor, prop, "INCR", 32, struct.pack("@L", total))
            elif target == LARGE:
                X11Window.XChangeProperty(event.requestor, prop, "STRING", 8, LARGE_DATA)
            else:
                X11Window.XChangeProperty(event.requestor, prop, "STRING", 8, b"small-value")
            X11Window.sendSelectionNotify(event.requestor, event.selection, target, prop, event.time)

    def do_x11_property_notify_event(self, event) -> None:
        chunks = self.incr.get(event.atom)
        if not chunks:
            return
        with xswallow:
            X11Window.GetWindowPropertyType(event.window, event.atom, True)
            # still there: this notification is our own write, not the acknowledgement
            return
        with xsync:
            X11Window.XChangeProperty(event.window, event.atom, "STRING", 8, chunks.pop(0))
        if not chunks:
            del self.incr[event.atom]


GObject.type_register(Owner)


def pump(predicate, timeout=5) -> bool:
    context = GLib.MainContext.default()
    deadline = monotonic() + timeout
    while monotonic() < deadline and not predicate():
        context.iteration(False)
        sleep(0.005)
    return predicate()


with xsync:
    oxid = X11Window.CreateWindow(X11Window.get_root_xid(), -1, -1,
                                  event_mask=constants["PropertyChangeMask"],
                                  inputoutput=constants["InputOnly"])
owner = Owner(oxid)
add_event_receiver(oxid, owner)
with xsync:
    X11Window.XSetSelectionOwner(oxid, SELECTION)
    check("owner", X11Window.XGetSelectionOwner(SELECTION) == oxid, "could not take the selection")

helper = X11Clipboard(lambda *_args: None)
helper.init_proxies([SELECTION])
proxy = helper._clipboard_proxies[SELECTION]
proxy.set_enabled(True)
# the owner watches the requestor's properties, to serve the incremental transfer:
add_event_receiver(proxy.xid, owner)

big = []
small = []
proxy.get_contents(BIG, lambda *args: big.append(args))
# a second conversion, for another target, while the incremental one is still running:
proxy.get_contents(SMALL, lambda *args: small.append(args))
pump(lambda: bool(big) and bool(small))
check("small", small == [("STRING", 8, b"small-value")],
      "the single-property conversion got %r" % (small, ))
check("big", big == [("STRING", 8, b"".join(CHUNKS))],
      "the incremental conversion got %r" % (big, ))

# large properties must not be truncated,
# and the ones which are too big must be refused without waiting for the timeout:
from xpra.x11.selection import proxy as proxy_module
proxy_module.CONVERT_TIMEOUT = proxy_module.INCR_TIMEOUT = 10 * 1000
max_size = proxy_module.MAX_CLIPBOARD_PACKET_SIZE
for limit, large, large_incr in (
    (max_size, ("STRING", 8, LARGE_DATA), ("STRING", 8, b"".join(LARGE_CHUNKS))),
    (len(LARGE_DATA), ("STRING", 8, LARGE_DATA), ("STRING", 8, b"".join(LARGE_CHUNKS))),
    (len(LARGE_DATA) - 4, ("", 0, b""), ("", 0, b"")),
):
    proxy_module.MAX_CLIPBOARD_PACKET_SIZE = limit
    for target, expected in ((LARGE, large), (LARGE_INCR, large_incr)):
        replies = []
        proxy.get_contents(target, lambda *args: replies.append(args))
        pump(lambda: bool(replies))
        summary = [(dtype, dformat, len(data)) for dtype, dformat, data in replies]
        check("large", replies == [expected], "limit %i: %s gave %s" % (limit, target, summary))
        check("large", not proxy.incr_transfers, "limit %i: %s left a transfer behind" % (limit, target))
        # don't let the rest of an abandoned transfer interfere:
        owner.incr.clear()
proxy_module.MAX_CLIPBOARD_PACKET_SIZE = max_size

# targets lists with the right and the wrong types, 31 is `XA_STRING`:
for reply, expected in (
    (("ATOM", 32, struct.pack("@L", 31)), ("STRING", )),
    (("TARGETS", 32, struct.pack("@L", 31)), ("STRING", )),
    (("STRING", 8, b"abc"), ()),
):
    targets_reply = reply
    proxy.do_owner_changed()
    replies = []
    # every request must be answered:
    proxy.get_contents("TARGETS", lambda *args: replies.append(args))
    proxy.get_contents("TARGETS", lambda *args: replies.append(args))
    pump(lambda: len(replies) >= 2)
    data = reply[2] if expected else b""
    check("targets", replies == [("ATOM", 32, data)] * 2, "%s reply gave %r" % (reply[:2], replies))
    check("targets", proxy.targets == expected, "%s reply gave targets=%r" % (reply[:2], proxy.targets))

helper.cleanup()
remove_event_receiver(proxy.xid, owner)
remove_event_receiver(oxid, owner)
with xsync:
    X11Window.DestroyWindow(oxid)

for failure in failures:
    print("FAIL %s" % failure)
print("done")
"""


class X11ClipboardIncrTest(ServerTestUtil):

    def test_a_concurrent_conversion_is_not_swallowed_by_an_incremental_one(self):
        display = self.find_free_display()
        xvfb = self.start_Xvfb(display)
        try:
            env = os.environ.copy()
            env["DISPLAY"] = display
            proc = subprocess.run(
                (sys.executable, "-c", CHECKS, SELECTION),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, check=False, env=env, timeout=120,
            )
        finally:
            xvfb.terminate()
        self.assertEqual(proc.returncode, 0, f"checks did not run:\n{proc.stderr}")
        self.assertIn("done", proc.stdout, f"checks did not complete:\n{proc.stderr}")
        failures = [line for line in proc.stdout.splitlines() if line.startswith("FAIL ")]
        self.assertFalse(failures, "\n".join(failures))
        self.assertNotIn("timed out", proc.stderr, f"a conversion timed out:\n{proc.stderr}")
        # a transfer which is retired properly takes its timer with it:
        self.assertNotIn("incremental data timeout", proc.stderr, f"an incremental transfer was left behind:\n{proc.stderr}")


def main():
    # can only work with an X11 server
    if POSIX and not OSX:
        unittest.main()


if __name__ == '__main__':
    main()
