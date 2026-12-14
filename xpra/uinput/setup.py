# This file is part of Xpra.
# Copyright (C) 2017 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
from time import monotonic, sleep
from typing import Any

from xpra.util.env import envbool

UINPUT_UUID_LEN: int = 12
# our udev rule gives the device nodes to the uid found in their `version` attribute,
# which the kernel stores as a 16-bit value: a larger uid would give them to another user
UINPUT_MAX_UID: int = 0xffff


def get_logger():
    from xpra.log import Logger
    return Logger("server", "util")


def get_uinput_device_path(device) -> str:
    log = get_logger()
    try:
        log("get_uinput_device_path(%s)", device)
        fd = device._Device__uinput_fd
        log("fd(%s)=%s", device, fd)
        import fcntl
        import ctypes
        path_len = 16
        buf = ctypes.create_string_buffer(path_len)
        # this magic value was calculated using the C macros:
        path_len = fcntl.ioctl(fd, 2148554028, buf)
        if 0 < path_len < 16:
            virt_dev_path = (buf.raw[:path_len].rstrip(b"\0")).decode()
            log("UI_GET_SYSNAME(%s)=%s", fd, virt_dev_path)
            uevent_path = "/sys/devices/virtual/input/%s" % virt_dev_path
            event_dirs = [x for x in os.listdir(uevent_path) if x.startswith("event")]
            log("event dirs(%s)=%s", uevent_path, event_dirs)
            for d in event_dirs:
                uevent_filename = os.path.join(uevent_path, d, "uevent")
                uevent_conf = open(uevent_filename, "rb").read()
                for line in uevent_conf.splitlines():
                    if line.find(b"=") > 0:
                        k, v = line.split(b"=", 1)
                        log("%s=%s", k, v)
                        if k == b"DEVNAME":
                            dev_path = (b"/dev/%s" % v).decode("latin1")
                            log(f"found device path: {dev_path}")
                            return dev_path
    except Exception as e:
        log("get_uinput_device_path(%s)", device, exc_info=True)
        log.error("Error: cannot query uinput device path:")
        log.estr(e)
    return ""


def has_uinput() -> bool:
    global _has_uinput
    if _has_uinput is None:
        _has_uinput = do_has_uinput()
    return _has_uinput


# cached result of `do_has_uinput`, `None` until it has been probed:
_has_uinput: bool | None = None


def do_has_uinput() -> bool:
    from xpra.os_util import OSX, WIN32
    if OSX or WIN32:
        return False
    if not envbool("XPRA_UINPUT", True):
        return False
    try:
        import uinput
        if not uinput:
            # cythonized code can bind None for missing imports
            raise ImportError("uinput")
    except ImportError:
        log = get_logger()
        log("do_has_uinput()", exc_info=True)
        log("no uinput module (not usually needed)")
        return False
    except Exception as e:
        log = get_logger()
        log("do_has_uinput()", exc_info=True)
        log.warn("Warning: the system python uinput module looks broken:")
        log.warn(" %s", e)
        return False
    try:
        # this is just a probe: close the file descriptor it hands back,
        # otherwise every call leaks one
        os.close(uinput.fdopen())  # @UndefinedVariable
    except Exception as e:
        log = get_logger()
        log("do_has_uinput()", exc_info=True)
        if isinstance(e, OSError) and e.errno == 19:
            log("no uinput: is the kernel module installed?")
        else:
            log.info("cannot use uinput for virtual devices,")
            log.info(" this is usually a permission issue:")
            log.info(" %s", e)
        return False
    return True


def create_uinput_device(uid: int, events, name: str) -> tuple[str, Any, str] | None:
    log = get_logger()
    import uinput  # @UnresolvedImport
    BUS_USB = 0x03
    # BUS_VIRTUAL = 0x06
    VENDOR = 0xffff
    PRODUCT = 0x1000
    # our 'udev_product_version' script will use the version attribute to set
    # the udev OWNER value
    VERSION = uid
    try:
        device = uinput.Device(events, name=name, bustype=BUS_USB, vendor=VENDOR, product=PRODUCT, version=VERSION)
    except OSError as e:
        log("uinput.Device creation failed", exc_info=True)
        if os.getuid() == 0:
            # running as root, this should work!
            log.error("Error: cannot open uinput,")
            log.error(" make sure that the kernel module is loaded")
            log.error(" and that the /dev/uinput device exists:")
            log.estr(e)
        return None
    dev_path = get_uinput_device_path(device)
    if not dev_path:
        device.destroy()
        return None
    return name, device, dev_path


def create_uinput_pointer_device(uuid: str, uid) -> tuple[str, Any, str] | None:
    if not envbool("XPRA_UINPUT_POINTER", True):
        return None
    from uinput import (
        REL_X, REL_Y, REL_WHEEL,
        BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_SIDE,
        BTN_EXTRA, BTN_FORWARD, BTN_BACK,
    )
    events = (
        REL_X, REL_Y, REL_WHEEL,
        BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_SIDE,
        BTN_EXTRA, BTN_FORWARD, BTN_BACK,
    )
    # REL_HIRES_WHEEL = 0x10
    # uinput.REL_HWHEEL,
    name = f"Xpra Virtual Pointer {uuid}"
    return create_uinput_device(uid, events, name)


def create_uinput_touchpad_device(uuid: str, uid: int) -> tuple[str, Any, str] | None:
    if not envbool("XPRA_UINPUT_TOUCHPAD", False):
        return None
    from uinput import BTN_TOUCH, ABS_X, ABS_Y, ABS_PRESSURE
    events = (
        BTN_TOUCH,
        ABS_X + (0, 2 ** 24 - 1, 0, 0),
        ABS_Y + (0, 2 ** 24 - 1, 0, 0),
        ABS_PRESSURE + (0, 255, 0, 0),
        # BTN_TOOL_PEN,
    )
    name = f"Xpra Virtual Touchpad {uuid}"
    return create_uinput_device(uid, events, name)


def create_uinput_devices(uinput_uuid: str, uid: int) -> dict[str, Any]:
    log = get_logger()
    try:
        import uinput  # @UnresolvedImport
        if not uinput:
            # cythonized code can bind None for missing imports
            raise ImportError("uinput")
    except (ImportError, NameError) as e:
        log.error("Error: cannot access python uinput module:")
        log.estr(e)
        return {}
    pointer = create_uinput_pointer_device(uinput_uuid, uid)
    touchpad = create_uinput_touchpad_device(uinput_uuid, uid)
    if not pointer and not touchpad:
        return {}

    def i(device):
        if not device:
            return {}
        name, uinput_pointer, dev_path = device
        return {
            "name": name,
            "uinput": uinput_pointer,
            "device": dev_path,
        }

    return {
        "pointer": i(pointer),
        "touchpad": i(touchpad),
    }


def create_input_devices(uinput_uuid: str, uid: int) -> dict[str, Any]:
    return create_uinput_devices(uinput_uuid, uid)


def get_udev_data_path(device_path: str) -> str:
    device_stat = os.stat(device_path)
    return f"/run/udev/data/c{os.major(device_stat.st_rdev)}:{os.minor(device_stat.st_rdev)}"


def read_udev_data(device_path: str) -> bytes:
    with open(get_udev_data_path(device_path), "rb") as data_file:
        return data_file.read()


def wait_for_input_devices(devices: dict[str, Any], timeout: float = 3) -> bool:
    """Wait for udev to classify virtual devices before Xorg enumerates them."""
    expected_properties = {
        "pointer": b"E:ID_INPUT_MOUSE=1",
        "touchpad": b"E:ID_INPUT_TOUCHPAD=1",
    }
    pending = {
        info["device"]: (device_type, expected_properties[device_type])
        for device_type, info in devices.items()
        if device_type in expected_properties and info.get("device")
    }
    if not pending:
        return True

    log = get_logger()
    deadline = monotonic() + timeout
    while pending and monotonic() < deadline:
        for device_path, (device_type, expected) in tuple(pending.items()):
            try:
                properties = read_udev_data(device_path)
                if expected in properties.splitlines():
                    log("udev classified %s device %s", device_type, device_path)
                    pending.pop(device_path)
            except OSError:
                pass
        if pending:
            sleep(0.05)

    if pending:
        log.warn("Warning: udev did not classify uinput devices before Xorg startup:")
        for device_path, (device_type, _) in pending.items():
            log.warn(" %s device %s", device_type, device_path)
        return False
    return True


def get_input_devices_seat(devices: dict[str, Any], uinput_uuid: str) -> str:
    """
    The seat our udev rule (`xpra_udev_seat`) assigned to the session's devices,
    so that the X11 server can be told to only use the devices of this seat.
    Returns an empty string when they are not on it: they are on the default seat,
    where the local desktop and the X11 servers of other sessions can also use them.
    """
    seat = f"seat-xpra-{uinput_uuid}"
    # Xorg finds the devices of its seat using the tag, then checks the property:
    expected = {f"E:ID_SEAT={seat}".encode(), f"G:{seat}".encode()}
    device_paths = [info["device"] for info in devices.values() if info.get("device")]
    if not device_paths:
        return ""
    for device_path in device_paths:
        try:
            properties = set(read_udev_data(device_path).splitlines())
        except OSError:
            return ""
        if not expected.issubset(properties):
            return ""
    return seat
