# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from collections.abc import Callable
from typing import Any

import glob
import os
import sys
from functools import partial

from xpra.common import noerr
from xpra.os_util import POSIX, OSX, getuid, get_username_for_uid, find_group
from xpra.server.subsystem.stub import StubSubsystem
from xpra.scripts.server import VFBStartResult, verify_display
from xpra.config import InitExit
from xpra.config.vfb import xvfb_command
from xpra.scripts.common import no_gtk
from xpra.scripts.display import stat_display_socket, X11_SOCKET_DIR
from xpra.scripts.session import load_session_file
from xpra.util.child_reaper import get_child_reaper
from xpra.util.daemon import user_context
from xpra.util.env import envbool, osexpand
from xpra.util.io import is_writable
from xpra.util.parsing import ALL_BOOLEAN_OPTIONS, parse_resolutions, get_refresh_rate_for_value
from xpra.util.str_fn import get_rand_chars
from xpra.os_util import get_hex_uuid
from xpra.log import Logger
from xpra.exit_codes import ExitCode

SHARED_XAUTHORITY = envbool("XPRA_SHARED_XAUTHORITY", True)
log = Logger("server")


def validate_pixel_depth(pixel_depth, desktop_or_monitor=False) -> int:
    try:
        pixel_depth = int(pixel_depth)
    except ValueError:
        raise InitExit(ExitCode.UNSUPPORTED, f"invalid value {pixel_depth} for pixel depth, must be a number") from None
    if pixel_depth == 0:
        pixel_depth = 24
    if pixel_depth not in (8, 16, 24, 30):
        raise InitExit(ExitCode.UNSUPPORTED, f"invalid pixel depth: {pixel_depth}")
    if not desktop_or_monitor and pixel_depth == 8:
        raise InitExit(ExitCode.UNSUPPORTED, "pixel depth 8 is only supported in 'desktop' mode")
    return pixel_depth


class XvfbManager(StubSubsystem):
    __slots__ = (
        "backend", "devices", "displayfd", "gid", "input_devices", "log_dir", "pixel_depth",
        "refresh_rate", "resize_display", "sessions_dir", "start_vfb", "uid", "uinput_seat", "uinput_uuid",
        "use_display", "username", "xauth_data", "xauthority", "xvfb_cmd", "xvfb_pidfile",
    )
    PREFIX = "xvfb"
    __signals__ = ["display-name"]

    def __init__(self, server=None):
        StubSubsystem.__init__(self, server)
        self.displayfd = ""
        self.backend = ""
        self.input_devices = ""
        self.pixel_depth = 0
        self.resize_display = ""
        self.refresh_rate = ""
        self.sessions_dir = ""
        self.log_dir = ""
        self.xvfb_cmd: list[str] = []
        self.xvfb_pidfile = ""
        self.uid = 0
        self.gid = 0
        self.username = ""
        self.start_vfb = False
        self.xauth_data = ""
        self.xauthority = ""
        self.use_display: bool | None = None
        self.uinput_uuid = ""
        self.uinput_seat = ""
        self.devices: dict[str, Any] = {}

    def init(self, opts) -> None:
        self.displayfd = str(opts.displayfd or "")
        self.backend = str(opts.backend or "")
        self.input_devices = str(opts.input_devices or "")
        self.pixel_depth = int(opts.pixel_depth or 0)
        self.resize_display = str(opts.resize_display or "")
        self.refresh_rate = str(opts.refresh_rate or "")
        self.sessions_dir = str(opts.sessions_dir or "")
        self.log_dir = str(opts.log_dir or "")
        self.xvfb_cmd = xvfb_command(opts.xvfb, self.pixel_depth, opts.dpi)
        self.uid = int(opts.uid)
        self.gid = int(opts.gid)
        if POSIX and self.uid and not self.gid:
            self.gid = find_group(self.uid)
        self.username = get_username_for_uid(self.uid)

    def prepare_vfb(self, display_name: str, start_vfb: bool, xauth_data: str,
                    pam, shadowing: bool, proxying: bool, encoder: bool, runner: bool,
                    clobber: int, use_display: bool | None, upgrading: bool,
                    progress: Callable) -> None:
        """
        The parts of the vfb setup which may need root privileges:
        this must be called before `ProcessServer.setup()` switches uid,
        whereas `setup_vfb()` must be called after it.
        """
        xauthority = ""
        session_files = self.get_subsystem("session-files")
        assert session_files
        if POSIX and (start_vfb or clobber or (shadowing and display_name.startswith(":"))) and "wayland" not in display_name:
            # cookies are only added when starting a display, or when an existing display cannot be accessed,
            # otherwise a read-only file is enough: ie: `--use-display=yes` with a cookie provided by a container:
            writable = start_vfb or use_display is None or upgrading
            # the xauthority file is usually in the user's home or runtime directory:
            # don't follow anything they may have planted there with root privileges
            # (but `resolve_x11_display` runs `xauth`, which switches uid itself)
            with user_context(self.uid, self.gid):
                xauthority = self.setup_xauthority(display_name, shadowing, writable)
            start_vfb, xauth_data, use_display = self.resolve_x11_display(
                display_name, xauthority, xauth_data, start_vfb, use_display,
                upgrading, shadowing, proxying, encoder, pam, progress,
            )

        self.xauthority = xauthority
        self.start_vfb = start_vfb
        self.xauth_data = xauth_data
        self.use_display = use_display
        self.prepare_input_devices(shadowing, proxying, encoder, runner)

    def prepare_input_devices(self, shadowing: bool, proxying: bool, encoder: bool, runner: bool) -> None:
        """
        Creates the uinput virtual devices, which requires access to `/dev/uinput`, usually root only.
        The X11 server is configured to use these devices, so they must exist before it starts.
        """
        self.uinput_uuid = ""
        self.uinput_seat = ""
        self.devices = {}
        if not POSIX or shadowing or proxying or encoder or runner or self.backend == "wayland":
            return
        if self.input_devices.lower() not in ("uinput", "auto"):
            return
        try:
            from xpra.uinput.setup import (
                has_uinput, create_input_devices, wait_for_input_devices, get_input_devices_seat,
                UINPUT_UUID_LEN, UINPUT_MAX_UID,
            )
        except ImportError:
            return
        if not has_uinput():
            return
        if self.uid > UINPUT_MAX_UID:
            if self.input_devices.lower() == "uinput":
                log.warn(f"Warning: cannot use uinput virtual devices for uid {self.uid}")
                log.warn(f" only users with a uid up to {UINPUT_MAX_UID} can own their device nodes,")
                log.warn(" falling back to XTest")
            else:
                log.info(f"not using uinput virtual devices: uid {self.uid} is greater than {UINPUT_MAX_UID}")
            return
        if self.start_vfb:
            # This only needs to be fairly unique.
            self.uinput_uuid = get_rand_chars(UINPUT_UUID_LEN).decode("latin1")
            if session_files := self.get_subsystem("session-files"):
                with user_context(self.uid, self.gid):
                    session_files.write_session_file("uinput-uuid", self.uinput_uuid)
            from xpra.x11.vfb_util import has_config_arg
            if has_config_arg(self.xvfb_cmd):
                self.devices = create_input_devices(self.uinput_uuid, self.uid) or {}
                wait_for_input_devices(self.devices)
                self.uinput_seat = get_input_devices_seat(self.devices, self.uinput_uuid)
                if self.devices and not self.uinput_seat:
                    log.warn("Warning: the uinput devices do not have their own seat,")
                    log.warn(" the local desktop and other sessions may also use them")
                    log.warn(" (is the xpra udev rule installed?)")
        elif not OSX:
            # re-create the devices used by the existing display:
            with user_context(self.uid, self.gid):
                uinput_uuid = load_session_file("uinput-uuid").decode("latin1")
            # the user can modify this file, and we use the value as root:
            if len(uinput_uuid) == UINPUT_UUID_LEN and uinput_uuid.isascii() and uinput_uuid.isalnum():
                self.uinput_uuid = uinput_uuid
            elif uinput_uuid:
                log.warn(f"Warning: ignoring invalid uinput uuid {uinput_uuid!r}")
            if self.uinput_uuid:
                self.devices = create_input_devices(self.uinput_uuid, self.uid) or {}

    def setup_vfb(self, display_name: str, protected_env: dict,
                  pam, shadowing: bool, proxying: bool, encoder: bool, runner: bool, starting: str,
                  progress: Callable) -> VFBStartResult:
        """
        Starts the vfb, once `ProcessServer.setup()` has switched uid and sourced the session environment,
        so that the vfb runs with it.
        """
        vfb_result = self.start_server_vfb(display_name, display_name, self.xauthority, protected_env,
                                           pam, shadowing, proxying, encoder, runner, starting,
                                           progress)
        self.emit("display-name", vfb_result.display_name)
        return vfb_result

    def resolve_x11_display(self, display_name: str, xauthority: str, xauth_data: str,
                            start_vfb: bool, use_display: bool | None, upgrading: bool,
                            shadowing: bool, proxying: bool, encoder: bool, pam,
                            progress: Callable) -> tuple[bool, str, bool | None]:
        if (use_display is not None and not upgrading) or proxying or encoder:
            return start_vfb, xauth_data, use_display

        # Figure out if we have to start the vfb or not.
        # Bail out if we need a display that is not running.
        if not display_name:
            if upgrading:
                raise InitExit(ExitCode.NO_DISPLAY, "no displays found to upgrade")
            return start_vfb, xauth_data, False

        progress(40, "connecting to the display")
        no_gtk()
        # Only retry when an existing display is expected.
        timeout = 1 if use_display or upgrading or shadowing else 0
        if verify_display(None, display_name, log_errors=False, timeout=timeout):
            progress(40, "connected to the display")
            return False, xauth_data, use_display

        stat = {}
        if display_name.startswith(":"):
            x11_socket_path = os.path.join(X11_SOCKET_DIR, "X" + display_name[1:])
            stat = stat_display_socket(x11_socket_path)
            log(f"stat_display_socket({x11_socket_path})={stat}")
            if not stat and (upgrading or shadowing):
                raise InitExit(ExitCode.NO_DISPLAY, f"cannot access display {display_name!r}")
            # No X11 socket to connect to, so we have to start one.
            start_vfb = True
        if stat:
            # We can't connect to the X11 display, but we can still stat its socket.
            # Perhaps we need to re-add an xauth entry.
            if not xauth_data:
                xauth_data = get_hex_uuid()
                if pam:
                    pam.set_items({"XAUTHDATA": xauth_data})
            from xpra.x11.vfb_util import xauth_add
            xauth_add(xauthority, display_name, xauth_data, self.uid, self.gid)
            if not verify_display(None, display_name, log_errors=False, timeout=1):
                log.warn(f"display {display_name!r} is not accessible")
            else:
                start_vfb = False
        return start_vfb, xauth_data, use_display

    def start_server_vfb(self, display_name: str, old_display_name: str, xauthority: str | None,
                         protected_env: dict, pam, shadowing: bool, proxying: bool, encoder: bool,
                         runner: bool, starting: str, progress: Callable) -> VFBStartResult:
        xvfb = None
        xvfb_pid = 0
        displayfd = 0
        if POSIX and self.displayfd:
            try:
                displayfd = int(self.displayfd)
            except ValueError as e:
                noerr(sys.stderr.write, f"Error: invalid displayfd {self.displayfd!r}:\n")
                noerr(sys.stderr.write, f" {e}\n")
                del e
        result_cmd = tuple(self.xvfb_cmd)
        if not POSIX or proxying or encoder or runner:
            return VFBStartResult(xvfb, xvfb_pid, self.devices, display_name, result_cmd, displayfd)

        if self.start_vfb:
            progress(40, "starting a virtual display")
            from xpra.x11.vfb_util import start_Xvfb, start_with_xauth_cookie
            assert not proxying and self.xauth_data and xauthority
            pixel_depth = validate_pixel_depth(self.pixel_depth, starting in ("desktop", "monitor"))
            session_files = self.get_subsystem("session-files")
            vfb_geom: tuple | None = ()
            resize = self.resize_display.lower()
            if resize not in ALL_BOOLEAN_OPTIONS and resize != "auto":
                sizes = self.resize_display.split(":", 1)[-1]
                if resolutions := parse_resolutions(sizes, self.refresh_rate):
                    vfb_geom = resolutions[0]
            fps = get_refresh_rate_for_value(self.refresh_rate, 60) if self.refresh_rate else 0
            # the vfb process changes to this directory with our uid, which may not be root anymore,
            # so use the one `ProcessServer.setup()` chose rather than the one we were started from:
            try:
                cwd = os.getcwd()
            except OSError:
                cwd = os.path.expanduser("~")
            # the uinput devices have already been created by `prepare_input_devices()`:
            start = partial(start_Xvfb, result_cmd, vfb_geom, pixel_depth, fps, display_name, cwd,
                            self.uid, self.gid, self.username, self.uinput_uuid, self.uinput_seat)
            try:
                xvfb, display_name = start_with_xauth_cookie(xauthority, self.xauth_data, self.uid, self.gid, start)
            except Exception:
                self.destroy_input_devices()
                raise
            xvfb_pid = xvfb.pid
            if session_files:
                self.xvfb_pidfile = session_files.write_session_file("xvfb.pid", str(xvfb.pid))
            log(f"saved xvfb.pid={xvfb.pid}")

            vfb_procinfo = get_child_reaper().add_process(xvfb, "xvfb", self.xvfb_cmd, ignore=True,
                                                          callback=self.xvfb_terminated)
            log("xvfb process info=%s", vfb_procinfo.get_info())
            os.environ["DISPLAY"] = display_name
            os.environ["CKCON_X11_DISPLAY"] = display_name
            os.environ.update(protected_env)
            if display_name != old_display_name and pam:
                pam.set_items({"XDISPLAY": display_name})
        elif not OSX and not shadowing and not proxying:
            try:
                xvfb_pid = int(load_session_file("xvfb.pid") or 0)
            except ValueError:
                pass
            log(f"reloaded xvfb.pid={xvfb_pid} from session file")
        return VFBStartResult(xvfb, xvfb_pid, self.devices, display_name, result_cmd, displayfd)

    def destroy_input_devices(self) -> None:
        devices = self.devices
        self.devices = {}
        for info in devices.values():
            if device := info.get("uinput"):
                try:
                    device.destroy()
                except Exception:
                    log("failed to destroy uinput device %s", device, exc_info=True)

    def xvfb_terminated(self) -> None:
        log(f"xvfb_terminated() removing {self.xvfb_pidfile!r}")
        if self.xvfb_pidfile:
            os.unlink(self.xvfb_pidfile)

    def setup_xauthority(self, display_name: str, shadowing: bool, writable: bool = True) -> str:
        from xpra.x11.vfb_util import get_xauthority_path, valid_xauth
        session_files = self.get_subsystem("session-files")
        assert session_files
        root = POSIX and getuid() == 0
        if xauthority := valid_xauth((load_session_file("xauthority")).decode(), self.uid, self.gid, writable):
            os.environ["XAUTHORITY"] = xauthority
            return xauthority

        if SHARED_XAUTHORITY:
            # Re-using this value is not always safe, but users expect commands
            # such as `DISPLAY=:10 xterm` to work in most cases.
            xauthority = os.environ.get("XAUTHORITY", "")
        if shadowing and not valid_xauth(xauthority, self.uid, self.gid, writable):
            # Look for xauth files in magic directories, see ticket #3917.
            xauth_time = 0.0
            candidates = (
                "/tmp/xauth*",
                "/tmp/.Xauth*",
                "/var/run/*dm/xauth*",
                "/var/run/lightdm/$USER/xauthority",
                "$XDG_RUNTIME_DIR/xauthority",
                "$XDG_RUNTIME_DIR/Xauthority",
                "$XDG_RUNTIME_DIR/gdm/xauthority",
                "$XDG_RUNTIME_DIR/gdm/Xauthority",
            )
            for globstr in candidates:
                for filename in glob.glob(osexpand(globstr, actual_username=self.username, uid=self.uid, gid=self.gid)):
                    if not os.path.isfile(filename):
                        continue
                    try:
                        stat_info = os.stat(filename)
                    except OSError:
                        continue
                    if not root and stat_info.st_uid != self.uid:
                        continue
                    if xauth_time == 0.0 or stat_info.st_mtime > xauth_time:
                        xauthority = filename
                        xauth_time = stat_info.st_mtime
        if not valid_xauth(xauthority, self.uid, self.gid, writable):
            xauthority = get_xauthority_path(display_name, self.uid, self.gid, self.username)
            xauthority = osexpand(xauthority, actual_username=self.username, uid=self.uid, gid=self.gid)
        assert xauthority
        if not os.path.exists(xauthority):
            if os.path.islink(xauthority):
                # broken symlink
                os.unlink(xauthority)
            log(f"creating XAUTHORITY file {xauthority!r}")
            # ie: "$XDG_RUNTIME_DIR/xpra" may not exist yet:
            os.makedirs(os.path.dirname(xauthority), mode=0o700, exist_ok=True)
            with open(xauthority, "ab") as xauth_file:
                os.fchmod(xauth_file.fileno(), 0o640)
                if root and (self.uid != 0 or self.gid != 0):
                    os.fchown(xauth_file.fileno(), self.uid, self.gid)
        elif writable and not is_writable(xauthority, self.uid, self.gid) and not root:
            log(f"chmoding XAUTHORITY file {xauthority!r}")
            os.chmod(xauthority, 0o640)
        session_files.write_session_file("xauthority", xauthority)
        log(f"using XAUTHORITY file {xauthority!r}")
        os.environ["XAUTHORITY"] = xauthority
        return xauthority

    def get_info(self, _proto) -> dict[str, Any]:
        return {
            "xvfb": {
                "backend": self.backend,
                "input-devices": self.input_devices,
                "displayfd": self.displayfd,
                "pixel-depth": self.pixel_depth,
                "resize-display": self.resize_display,
                "refresh-rate": self.refresh_rate,
                "start": self.start_vfb,
                "use-display": "auto" if self.use_display is None else bool(self.use_display),
            },
        }
