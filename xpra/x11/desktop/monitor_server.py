# This file is part of Xpra.
# Copyright (C) 2022 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
from typing import Any

from xpra.os_util import gi_import
from xpra.scripts.config import InitException
from xpra.net.common import Packet
from xpra.server.common import get_sources_by_type
from xpra.util.env import envbool
from xpra.x11.desktop.base import DesktopServerBase
from xpra.server.subsystem.window import WindowsConnection
from xpra.x11.common import X11Event
from xpra.x11.bindings.randr import RandRBindings
from xpra.x11.error import xsync, xlog, XError
from xpra.log import Logger

GObject = gi_import("GObject")

log = Logger("server")
metadatalog = Logger("x11", "metadata")
screenlog = Logger("screen")

MIN_SIZE = 640, 350
MAX_SIZE = 8192, 8192

DELETE_UNUSED_MONITORS = envbool("XPRA_DELETE_UNUSED_MONITORS", True)


def apply_monitor_config(monitor_defs: dict) -> bool:
    try:
        with xsync:
            if RandRBindings().set_crtc_config(monitor_defs):
                return True
        error = "the display did not accept this configuration"
    except (XError, RuntimeError) as e:
        screenlog("apply_monitor_config(%s)", monitor_defs, exc_info=True)
        error = str(e) or type(e)
    screenlog.error("Error: applying changes to the monitor configuration")
    screenlog.error(" %s", error)
    for mi, mdef in monitor_defs.items():
        screenlog.error(" * monitor %i", mi)
        for k, v in mdef.items():
            screenlog.error("   %s = %s", k, v)
    return False


def _adjust_monitor(model, delta_x: int, delta_y: int) -> None:
    screenlog("adjust_monitors(%s, %i, %i)", model, delta_x, delta_y)
    if delta_x == 0 and delta_y == 0:
        return
    x, y = model.get_geometry()[:2]
    new_x = max(0, x + delta_x)
    new_y = max(0, y + delta_y)
    if new_x != x or new_y != y:
        screenlog(f"adjusting monitor {model} from {x},{y} to {new_x},{new_y}")
        mdef = model.get_definition()
        mdef |= {
            "x": new_x,
            "y": new_y,
        }
        model.init(mdef)


class XpraMonitorServer(DesktopServerBase):
    """
        Virtualizes monitors
    """
    __gsignals__ = DesktopServerBase.__common_gsignals__

    def __init__(self):
        super().__init__()
        self.session_type: str = "X11 monitor"
        self.reconfigure_timer: int = 0

    def get_display_subsystem_class(self) -> type:
        from xpra.x11.desktop.display import XpraMonitorDisplayManager
        return XpraMonitorDisplayManager

    def get_window_subsystem_class(self) -> type:
        from xpra.x11.desktop.window import MonitorWindowServer
        return MonitorWindowServer

    def setup(self):
        super().setup()
        with xsync:
            if not RandRBindings().is_dummy16():
                display = os.environ.get("DISPLAY", "")
                raise InitException(f"the vfb display {display!r} cannot virtualize monitors - dummy RandR 1.6 missing")

    def init_randr(self) -> None:
        super().init_randr()
        from xpra.x11.vfb_util import set_initial_resolution
        screenlog(f"init_randr() randr={self.randr}, initial-resolutions={self.initial_resolutions}")
        if not RandRBindings().has_randr() or not self.initial_resolutions:
            return
        res = self.initial_resolutions
        with xlog:
            set_initial_resolution(res, self.dpi or self.default_dpi)

    def get_server_features(self, source=None) -> dict[str, Any]:
        capabilities = super().get_server_features(source)
        capabilities |= {
            "monitor": True,
            "multi-monitors": True,
            "monitors": self.get_monitor_config(),
            "monitors.min-size": MIN_SIZE,
            "monitors.max-size": MAX_SIZE,
        }
        return capabilities

    def do_x11_configure_event(self, event: X11Event) -> None:
        # the root window changed,
        # check to see if a monitor has been modified
        # do this via a timer to avoid running multiple times
        # as we get multiple events for the same change
        log("do_x11_configure_event(%s)", event)
        if not self.reconfigure_timer:
            self.reconfigure_timer = self.timeout_add(50, self.reconfigure)

    def reconfigure(self) -> None:
        try:
            self.do_reconfigure()
        finally:
            self.reconfigure_timer = 0

    def do_reconfigure(self) -> None:
        # verify that our models are up-to-date,
        # we look for the `crtcs` because that's what tools like `xrandr` can modify easily
        #  ie: `xrandr --output DUMMY1 --mode 1024x768`
        mdefs = {}
        with xlog:
            info = RandRBindings().get_all_screen_properties()
            crtcs = info.get("crtcs")
            outputs = info.get("outputs")
            monitors = info.get("monitors")

            def find_monitor(output_id):
                for minfo in monitors.values():
                    if output_id in minfo.get("outputs", ()):
                        return minfo
                return None

            screenlog("do_reconfigure() crtcs=%s", crtcs)
            screenlog("do_reconfigure() outputs=%s", outputs)
            screenlog("do_reconfigure() monitors=%s", monitors)
            if not crtcs or not outputs:
                return
            for i, crtc_info in crtcs.items():
                # find the monitor for this crtc:
                if crtc_info.get("noutput", 0) != 1:
                    screenlog(f"no outputs on crtc {i}")
                    continue
                output_id = crtc_info.get("outputs")[0]
                output_info = outputs.get(output_id)
                if not output_info:
                    screenlog(f"output {output_id} not found")
                    continue
                if output_info.get("connection") != "Connected":
                    screenlog(f"output {output_id} is not connected")
                    continue
                monitor_info = find_monitor(output_id)
                if not monitor_info:
                    screenlog(f"no monitor found for output id {output_id}")
                    return
                # get the geometry from the crtc:
                mdef: dict[str, int] = {k: v for k, v in crtc_info.items() if k in ("x", "y", "width", "height")}
                # add the millimeter dimensions from the output:
                mdef.update((k, v) for k, v in output_info.items() if k in ("mm-width", "mm-height"))
                # and some monitor attributes:
                mdef.update((k, v) for k, v in output_info.items() if k in ("primary", "automatic", "name"))
                mdefs[i] = mdef
                screenlog(f"do_reconfigure() {i}: {mdef}")
            if self.sync_monitors_to_models(mdefs):
                self.reconfigure_monitors()
        self.subsystems["window"].refresh_all_windows()

    def sync_monitors_to_models(self, monitors) -> int:
        # now update the monitor models with this data:
        screenlog("sync_monitors_to_models(%s)", monitors)
        mods = 0
        for i, monitor in monitors.items():
            wid = i + 1
            model = self.get_window(wid)
            if not model:
                # found a new monitor!
                screenlog("found a new monitor: %s", monitor)
                self.subsystems["window"].add_monitor_model(wid, monitor)
                continue
            mdef = model.get_definition()
            diff = [k for k in ("x", "y", "width", "height") if monitor.get(k) != mdef.get(k)]
            screenlog("model %i geometry modified %s from %s to %s",
                      wid, diff, [mdef.get(k) for k in diff], [monitor.get(k) for k in diff])
            if diff:
                # re-initialize with new geometry:
                log("was %s, now %s", mdef, monitor)
                model.init(monitor)
                model.emit("resized")
                mods += 1
            if mdef.get("name", "") != monitor.get("name", ""):
                model.name = monitor.get("name")
                screenlog(f"monitor {i} name has changed to {model.name!r}")
                # name is used to generate the window "title":
                model.notify("title")
        return mods

    def monitor_resized(self, model) -> None:
        delta_x, delta_y = model.resize_delta
        wid = self.subsystems["window"].get_wid(model)
        w, h = model.get_dimensions()
        screenlog("monitor_resized(%s) size=%s, delta=%s, wid=%#x",
                  model, (w, h), (delta_x, delta_y), wid)
        # unless we're already in the process of adjusting things:
        if not self.reconfigure_timer:
            previous = self.get_monitor_config()
            x, y = model.get_geometry()[:2]
            pw, ph = w - delta_x, h - delta_y
            previous[wid - 1] |= {"width": pw, "height": ph, "geometry": (x, y, pw, ph)}
            # we adjust the position of monitors after this one,
            # assuming that they are defined left to right!
            # first the models:
            self._adjust_monitors(wid, delta_x, delta_y)
            if not self.reconfigure_monitors(previous):
                # the clients have been told to use the previous size
                return
        for ss in self.window_sources():
            ss.resize_window(wid, model, w, h)

    def reconfigure_monitors(self, previous: dict[int, dict] | None = None) -> bool:
        """
        Apply the configuration of the monitor models to the display,
        if that fails then go back to the `previous` configuration.
        """
        # now we can do the virtual crtcs, outputs and monitors
        defs = self.get_monitor_config()
        screenlog("reconfigure_monitors(%s) definitions=%s", previous, defs)
        applied = apply_monitor_config(defs)
        if not applied and previous:
            self.restore_monitors(previous)
            defs = self.get_monitor_config()
        # and tell the client:
        self.setting_changed("monitors", defs)
        return applied

    def restore_monitors(self, previous: dict[int, dict]) -> None:
        screenlog.warn("Warning: restoring the previous monitor configuration")
        self.update_models(previous)
        # some of the changes may have been applied:
        apply_monitor_config(previous)

    def mirror_monitors(self, monitors: dict[int, dict]) -> bool:
        """ replace all the monitors with the ones from this client """
        mdefs = {}
        for i, monitor in monitors.items():
            x, y, w, h = monitor["geometry"]
            if w < MIN_SIZE[0] or h < MIN_SIZE[1] or w > MAX_SIZE[0] or h > MAX_SIZE[1]:
                screenlog.warn("Warning: cannot use the client's monitor layout")
                screenlog.warn(f" the size of monitor {i} is not supported: {w}x{h}")
                return False
            mdefs[i] = monitor | {"x": x, "y": y, "width": w, "height": h}
        previous = self.get_monitor_config()
        screenlog("mirror_monitors(%s) previous=%s", monitors, previous)
        if not mdefs:
            return False
        if not apply_monitor_config(mdefs):
            screenlog.warn("Warning: keeping the previous monitor configuration")
            apply_monitor_config(previous)
            return False
        if {i: mdef["geometry"] for i, mdef in mdefs.items()} != {i: mdef["geometry"] for i, mdef in previous.items()}:
            self.update_models(mdefs)
            self.setting_changed("monitors", self.get_monitor_config())
            self.subsystems["window"].refresh_all_windows()
        return True

    def update_models(self, mdefs: dict[int, dict]) -> None:
        """ add, remove and update the models to match these definitions, and tell the clients """
        window_server = self.subsystems["window"]
        for wid, model in tuple(window_server._id_to_window.items()):
            if wid - 1 not in mdefs:
                model.unmanage()
                window_server._remove_window(model)
        for i, mdef in mdefs.items():
            wid = i + 1
            model = self.get_window(wid)
            if not model:
                with xsync:
                    model = window_server.add_monitor_model(wid, mdef)
                self.send_new_monitor(model)
                continue
            # the client which requested this change may already be using the new size,
            # so always tell them:
            model.init(mdef)
            w, h = model.get_dimensions()
            for ss in self.window_sources():
                ss.resize_window(wid, model, w, h)

    def send_new_monitor(self, model) -> None:
        for ss in get_sources_by_type(self, WindowsConnection):
            self.subsystems["window"].send_new_desktop_model(model, ss)

    def validate_monitors(self) -> None:
        for model in self.subsystems["window"]._id_to_window.values():
            x, y, width, height = model.get_geometry()
            if x + width >= MAX_SIZE[0] or y + height >= MAX_SIZE[1]:
                new_x, new_y = 0, 0
                mdef = model.get_definition()
                mdef |= {
                    "x": new_x,
                    "y": new_y,
                }
                model.init(mdef)

    def _adjust_monitors(self, after_wid: int, delta_x: int, delta_y: int) -> None:
        models = {wid: model for wid, model in self.subsystems["window"]._id_to_window.items() if wid > after_wid}
        screenlog("adjust_monitors(%i, %i, %i) models=%s", after_wid, delta_x, delta_y, models)
        if (delta_x == 0 and delta_y == 0) or not models:
            return
        for wid, model in models.items():
            _adjust_monitor(model, delta_x, delta_y)

    def get_monitor_config(self) -> dict[int, dict]:
        monitor_defs = {}
        for wid, model in self.subsystems["window"]._id_to_window.items():
            monitor = model.get_definition()
            i = wid - 1
            monitor["index"] = i
            monitor_defs[i] = monitor
        return monitor_defs

    def remove_monitor(self, wid: int) -> None:
        model = self.get_window(wid)
        screenlog("removing monitor for wid %i : %s", wid, model)
        if not model:
            raise ValueError(f"monitor {wid:#x} not found")
        if len(self.subsystems["window"]._id_to_window) <= 1:
            raise RuntimeError("cannot remove the last monitor")
        previous = self.get_monitor_config()
        delta_x = -model.get_definition().get("width", 0)
        delta_y = 0  # model.monitor.get("width", 0)
        model.unmanage()
        wid = self.subsystems["window"]._remove_window(model)
        # adjust the position of the other monitors:
        self._adjust_monitors(wid, delta_x, delta_y)
        self.reconfigure_monitors(previous)

    def add_monitor(self, width: int, height: int) -> None:
        screenlog("add_monitor(%i, %i)", width, height)
        count = len(self.subsystems["window"]._id_to_window)
        if count >= 16:
            raise RuntimeError(f"already too many monitors: {count}")
        if not (isinstance(width, int) and isinstance(height, int)):
            raise ValueError(f"invalid dimension types: {width} ({type(width)}) and {height} ({type(height)})")
        if width < MIN_SIZE[0] or height < MIN_SIZE[1]:
            raise ValueError(f"monitor size {width}x{height} is too small, minimum is {MIN_SIZE}")
        if width > MAX_SIZE[0] or height > MAX_SIZE[1]:
            raise ValueError(f"monitor size {width}x{height} is too large, maximum is {MAX_SIZE}")

        # find the wid to use:
        # prefer just incrementing the wid, but we cannot go higher than 16

        def rightof(other_wid: int) -> tuple[int, int]:
            mdef = self.subsystems["window"]._id_to_window[other_wid].get_definition()
            ox = mdef.get("x", 0) + mdef.get("width", 0)
            oy = mdef.get("y", 0)  # +monitor.get("height", 0)
            return ox, oy

        # find a gap we can use in the window ids before 16:
        wid = 1
        for wid in range(1, 16):
            if wid not in self.subsystems["window"]._id_to_window:
                break
        screenlog(f"using {wid=}")
        previous = self.get_monitor_config()
        x = y = 0
        if wid > 1:
            x, y = rightof(wid - 1)
            self._adjust_monitors(wid - 1, width, 0)
        # ensure no monitors end up too far to the right or bottom:
        # (better have them overlap - though we could do something smarter here)
        self.validate_monitors()
        # now we can add our new monitor:
        display = self.subsystems["display"]
        xdpi = display.xdpi or display.dpi or 96
        ydpi = display.ydpi or display.dpi or 96
        wmm = round(width * 25.4 / xdpi)
        hmm = round(height * 25.4 / ydpi)
        index = wid - 1
        monitor = {
            "index": index,
            "name": f"VFB-{index}",
            "x": x,
            "y": y,
            "width": width,
            "height": height,
            "mm-width": wmm,
            "mm-height": hmm,
        }
        with xsync:
            model = self.subsystems["window"].add_monitor_model(wid, monitor)
        if self.reconfigure_monitors(previous):
            # send it to the clients:
            self.send_new_monitor(model)

    def _process_display_monitor_configure(self, proto, packet: Packet) -> None:
        if self.is_readonly(proto):
            return
        action = packet.get_str(1)
        if action == "remove":
            identifier = packet.get_str(2)
            if identifier == "wid":
                wid = packet.get_wid(3)
            elif identifier == "index":
                # index is zero-based
                wid = packet.get_u32(3) + 1
            else:
                raise ValueError(f"unsupported monitor identifier {identifier!r}")
            self.remove_monitor(wid)
        elif action == "add":
            resolution = packet[2]
            if isinstance(resolution, str):
                from xpra.util.parsing import parse_resolution
                resolution = parse_resolution(resolution, self.subsystems["display"].refresh_rate)
            if not isinstance(resolution, (tuple, list)):
                raise ValueError(f"invalid resolution: {resolution!r} ({type(resolution)}")
            if len(resolution) not in (2, 3) or not all(isinstance(res, int) for res in resolution):
                raise ValueError(f"invalid resolution type: {resolution!r}")
            width, height = resolution[:2]
            self.add_monitor(width, height)
        else:
            raise ValueError(f"unsupported monitor configuration action {action!r}")
        self.subsystems["window"].refresh_all_windows()

    def init_packet_handlers(self) -> None:
        super().init_packet_handlers()
        self.add_packets("display-monitor-configure", main_thread=True)
        self.add_legacy_alias("configure-monitor", "display-monitor-configure")


GObject.type_register(XpraMonitorServer)
