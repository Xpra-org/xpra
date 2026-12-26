# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import re
import binascii
from functools import cache
from typing import Any
from collections.abc import Mapping, Sequence, Callable

from xpra.constants import RESOLUTION_ALIASES
from xpra.util.env import envfloat, envint
from xpra.util.str_fn import csv, single_line, truncate
from xpra.log import Logger


TRUE_OPTIONS: Sequence[str | bool] = ("yes", "true", "1", "on", True)
FALSE_OPTIONS: Sequence[str | bool] = ("no", "false", "0", "off", False)
ALL_BOOLEAN_OPTIONS: Sequence[str | bool] = tuple(list(TRUE_OPTIONS)+list(FALSE_OPTIONS))
OFF_OPTIONS: Sequence[str] = ("off", )

# the subsystems that can be synchronized with the other clients
# using the `sharing` option, ie: `sharing=sync-focus,sync-position`:
SYNC_SUBSYSTEMS: tuple[str, ...] = ("focus", "position", "pointer")

# how the virtual display can be shared between multiple clients,
# using the `sharing` option, ie: `sharing=combine`:
# (`combine` places each client's monitors side by side, horizontally)
SHARING_LAYOUTS: tuple[str, ...] = ("combine", )

MIN_SCALING = envfloat("XPRA_MIN_SCALING", 0.1)
MAX_SCALING = envfloat("XPRA_MAX_SCALING", 8)
SCALING_OPTIONS = [float(x) for x in
                   os.environ.get("XPRA_TRAY_SCALING_OPTIONS",
                                  "0.25,0.5,0.666,1,1.25,1.5,2.0,3.0,4.0,5.0").split(",")
                   if MAX_SCALING >= float(x) >= MIN_SCALING]
SCALING_EMBARGO_TIME = int(os.environ.get("XPRA_SCALING_EMBARGO_TIME", "1000")) / 1000
DEFAULT_REFRESH_RATE = envint("XPRA_DEFAULT_REFRESH_RATE", 50*1000)
MIN_REFRESH_DELAY = envint("XPRA_MIN_REFRESH_DELAY", 10)
MAX_REFRESH_DELAY = envint("XPRA_MAX_REFRESH_DELAY", 10000)


def clamp_refresh_delay(delay: int) -> int:
    # a delay of zero would make the refresh timer busy loop,
    # starving the main loop and everything else it services:
    v = max(MIN_REFRESH_DELAY, min(MAX_REFRESH_DELAY, delay))
    if v != delay:
        log = Logger("util")
        log.warn(f"Warning: clamping refresh delay from {delay}ms to {v}ms")
    return v


def r4cmp(v, rounding=1000.0):  # ignore small differences in floats for scale values
    return round(v * rounding)


def fequ(v1, v2) -> bool:
    return r4cmp(v1) == r4cmp(v2)


def scaleup_value(scaling) -> tuple[float, ...]:
    return tuple(v for v in SCALING_OPTIONS if r4cmp(v, 10) > r4cmp(scaling, 10))


def scaledown_value(scaling) -> tuple[float, ...]:
    return tuple(v for v in SCALING_OPTIONS if r4cmp(v, 10) < r4cmp(scaling, 10))


def parse_scaling(desktop_scaling: str, root_w: int, root_h: int,
                  min_scaling=MIN_SCALING, max_scaling=MAX_SCALING) -> tuple[float, float]:
    log = Logger("util", "scaling")
    log("parse_scaling(%s)", (desktop_scaling, root_w, root_h, min_scaling, max_scaling))
    if desktop_scaling in TRUE_OPTIONS or desktop_scaling in FALSE_OPTIONS:
        return 1, 1
    if desktop_scaling.startswith("auto"):
        # figure out if the command line includes settings to use for auto mode:
        # here are our defaults:
        limits: list[tuple[int, int, float, float]] = [
            (3960, 2160, 1.0, 1.0),  # 100% no auto scaling up to 4k
            (7680, 4320, 1.25, 1.25),  # 125%
            (8192, 8192, 1.5, 1.5),  # 150%
            (16384, 16384, 5.0 / 3, 5.0 / 3),  # 166%
            (32768, 32768, 2, 2),
            (65536, 65536, 4, 4),
        ]  # 200% if higher (who has this anyway?)
        if desktop_scaling.startswith("auto:"):
            limstr = desktop_scaling[5:]  # ie: '1920x1080:1,2560x1600:1.5,...
            limp = limstr.split(",")
            limits = []
            for l in limp:
                try:
                    ldef = l.split(":")
                    if len(ldef) != 2:
                        raise ValueError(f"could not find 2 parts separated by ':' in {l!r}")
                    dims = ldef[0].split("x")
                    if len(dims) != 2:
                        raise ValueError(f"could not find 2 dimensions separated by 'x' in {ldef[0]!r}")
                    x, y = int(dims[0]), int(dims[1])
                    scaleparts = ldef[1].replace("*", "x").replace("/", "x").split("x")
                    if len(scaleparts) > 2:
                        raise ValueError(f"found more than 2 scaling dimensions in {ldef[1]!r}")
                    if len(scaleparts) == 1:
                        sx = sy = float(scaleparts[0])
                    else:
                        sx = float(scaleparts[0])
                        sy = float(scaleparts[1])
                    limits.append((x, y, sx, sy))
                    log("parsed desktop-scaling auto limits: %s", limits)
                except Exception as e:
                    log.warn("Warning: failed to parse limit string %r:", l)
                    log.warn(" %s", e)
                    log.warn(" should use the format WIDTHxHEIGTH:SCALINGVALUE")
        elif desktop_scaling != "auto":
            log.warn(f"Warning: invalid 'auto' scaling value {desktop_scaling}")
        sx, sy = 1.0, 1.0
        matched = False
        for mx, my, tsx, tsy in limits:
            if root_w * root_h <= mx * my:
                sx, sy = tsx, tsy
                matched = True
                break
        log("matched=%s : %sx%s with limits %s: %sx%s", matched, root_w, root_h, limits, sx, sy)
        return sx, sy

    def parse_item(v) -> float:
        div = 1
        try:
            if v.endswith("%"):
                div = 100
                v = v[:-1]
        except ValueError:
            pass
        if div == 1:
            try:
                return int(v)  # ie: desktop-scaling=2
            except ValueError:
                pass
        try:
            return float(v) / div  # ie: desktop-scaling=1.5
        except (ValueError, ZeroDivisionError):
            pass
        # ie: desktop-scaling=3/2, or desktop-scaling=3:2
        pair = v.replace(":", "/").split("/", 1)
        try:
            return float(pair[0]) / float(pair[1])
        except (ValueError, ZeroDivisionError):
            pass
        log.warn("Warning: failed to parse scaling value %r", v)
        return 0

    if desktop_scaling.find("x") > 0 and desktop_scaling.find(":") > 0:
        log.warn("Warning: found both 'x' and ':' in desktop-scaling fixed value")
        log.warn(" maybe the 'auto:' prefix is missing?")
        return 1, 1
    # split if we have two dimensions: "1600x1200" -> ["1600", "1200"], if not: "2" -> ["2"]
    values = desktop_scaling.replace(",", "x").split("x", 1)
    sx = parse_item(values[0])
    if not sx:
        return 1, 1
    if len(values) == 1:
        # just one value: use the same for X and Y
        sy = sx
    else:
        sy = parse_item(values[1])
        if not sy:
            return 1, 1
    log("parse_scaling(%s) parsed items=%s", desktop_scaling, (sx, sy))
    # normalize absolute values into floats:
    if sx > max_scaling or sy > max_scaling:
        log(" normalizing dimensions to a ratio of %ix%i", root_w, root_h)
        sx /= root_w
        sy /= root_h
    # this also rejects `nan`, which is what "0/0" gives us with cython's `cdivision`:
    if not (min_scaling <= sx <= max_scaling and min_scaling <= sy <= max_scaling):
        log.warn("Warning: scaling values %sx%s are out of range", sx, sy)
        return 1, 1
    log("parse_scaling(%s)=%s", desktop_scaling, (sx, sy))
    return sx, sy


def split_dict_str(s: str, sep: str = ",") -> list[str]:
    """Split *s* on *sep* but ignore separators inside parentheses.
    ie: "a=1,b=exec(x=2,y=3),c=4" -> ["a=1", "b=exec(x=2,y=3)", "c=4"]
    """
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in s:
        if ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth -= 1
            current.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    if current:
        parts.append("".join(current))
    return parts


def parse_simple_dict(s: str, sep: str = ",", nested: bool = False) -> dict[str, str | list[str] | dict[str, str]]:
    # parse the options string and add the pairs:
    # with `nested`, a value containing a '=' is parsed as a dictionary: "a=b=c" -> {"a": {"b": "c"}}
    # this is only wanted for the configuration files we generate ourselves,
    # option values often contain '=' characters: paths, uris, command lines, sub-options, etc
    d: dict[str, str | list[str] | dict[str, str]] = {}
    for el in split_dict_str(s, sep):
        if not el:
            continue
        if el.startswith("#") or el.find("=") < 0:
            continue
        try:
            k, v = el.split("=", 1)
            k = k.strip()
            v = v.strip()

            def may_add() -> str | list[str] | dict[str, str]:
                cur = d.get(k)
                if cur is None:
                    # first time we see this key 'k'
                    if nested:
                        vparts = v.split("=", 1)
                        if len(vparts) == 2 and "(" not in vparts[0]:
                            # looks like a nested dictionary
                            return {vparts[0]: vparts[1]}
                    # first value found for this key,
                    # keep it as a string - for now
                    return v
                if isinstance(cur, dict):
                    vparts = v.split("=", 1)
                    if len(vparts) != 2:
                        raise ValueError(f"cannot add {v} to dictionary {k}")
                    cur[vparts[0]] = vparts[1]
                    return cur
                if not isinstance(cur, list):
                    cur = [cur]
                cur.append(v)
                return cur

            d[k] = may_add()
        except Exception as e:
            log = Logger("util")
            log.warn("Warning: failed to parse dictionary option %r:", s)
            log.warn(" %s", e)
    return d


def parse_str_dict(s: str, sep: str = ",") -> dict[str, str]:
    # parse the options string and add the pairs:
    d: dict[str, str] = {}
    for el in s.split(sep):
        if not el or el.find("=") < 0:
            continue
        k, v = el.split("=", 1)
        d[k.strip()] = v.strip()
    return d


def parse_scaling_value(v) -> tuple[int, int] | None:
    if not v:
        return None
    if v.endswith("%"):
        num = int(v[:-1])
        if num <= 0:
            raise ValueError(f"invalid scaling value {v!r}, it must be positive")
        denom = 100
        if num > denom:
            raise ValueError(f"invalid scaling value {v!r}: cannot upscale")
        for div in (2, 5):
            while (num % div) == 0 and (denom % div) == 0:
                num = num // div
                denom = denom // div
        return num, denom
    values = v.replace("/", ":").replace(",", ":").split(":", 1)
    values = [int(x) for x in values]
    for x in values:
        if x <= 0:
            raise ValueError(f"invalid scaling value {x} in {v!r}, it must be positive")
    if len(values) == 1:
        ret = 1, values[0]
    else:
        if values[0] > values[1]:
            raise ValueError(f"invalid scaling value {v!r}: cannot upscale")
        ret = values[0], values[1]
    return ret


def from0to100(v):
    return intrangevalidator(v, 0, 100)


def intrangevalidator(v, min_value=None, max_value=None):
    v = int(v)
    if min_value is not None and v < min_value:
        raise ValueError(f"value must be greater than {min_value}")
    if max_value is not None and v > max_value:
        raise ValueError(f"value must be lower than {max_value}")
    return v


def parse_encoded_bin_data(data: str) -> bytes:
    if not data:
        return b""
    header = data.lower()[:10]
    if header.startswith("0x"):
        return binascii.unhexlify(data[2:])
    import base64
    if header.startswith("b64:"):
        return base64.b64decode(data[4:])
    if header.startswith("base64:"):
        return base64.b64decode(data[7:])
    try:
        return binascii.unhexlify(data)
    except (TypeError, binascii.Error):
        try:
            return base64.b64decode(data)
        except Exception:
            pass
    return b""


def str_to_bool(v: Any, default: bool = True) -> bool:
    if isinstance(v, str):
        v = v.lower().strip()
    if v in TRUE_OPTIONS:
        return True
    if v in FALSE_OPTIONS:
        return False
    return default


def parse_bool_or(k: str, v: Any, auto: bool | None = None) -> bool | None:
    if isinstance(v, str):
        v = v.lower().strip()
    if v in TRUE_OPTIONS:
        return True
    if v in FALSE_OPTIONS:
        return False
    if v is None or v == "auto":
        # keep default - which may be None!
        return auto
    try:
        return bool(int(v))
    except ValueError:
        Logger("util").warn(f"Warning: cannot parse value {v!r} for {k!r} as a boolean")
        return auto


@cache
def parse_sharing_sync(value: str) -> tuple[str, ...]:
    """
    which subsystems should be synchronized with the other clients?
    `sync` enables them all, individual subsystems can be selected
    using a comma separated list of `sync-$subsystem` values,
    ie: `sync-position,sync-pointer`
    """
    subsystems: list[str] = []
    for part in value.lower().replace("_", "-").split(","):
        part = part.strip()
        if part == "sync":
            return SYNC_SUBSYSTEMS
        if not part.startswith("sync-"):
            continue
        subsystem = part[len("sync-"):]
        if subsystem not in SYNC_SUBSYSTEMS:
            log = Logger("util", "sharing")
            log.warn(f"Warning: unknown synchronization subsystem {subsystem!r}")
            log.warn(" valid options are: %s", csv(SYNC_SUBSYSTEMS))
            continue
        if subsystem not in subsystems:
            subsystems.append(subsystem)
    Logger("sharing")("parse_sharing_sync(%r)=%s", value, subsystems)
    return tuple(subsystems)


def is_sharing_sync(value: str, subsystem: str = "") -> bool:
    """
    does the `sharing` option enable synchronization with the other clients?
    if a `subsystem` is specified, only that subsystem is checked
    """
    subsystems = parse_sharing_sync(value)
    if not subsystem:
        return bool(subsystems)
    return subsystem in subsystems


@cache
def parse_sharing_layout(value: str) -> str:
    """
    which multi-client display layout does the `sharing` option request?
    ie: `combine` arranges each client's monitors side by side.
    Returns an empty string when no layout is requested.
    """
    layout = ""
    for part in value.lower().replace("_", "-").split(","):
        part = part.strip()
        if part in SHARING_LAYOUTS:
            layout = part
            break
        # anything that looks like a layout but isn't one is worth warning about:
        if part.startswith("combine"):
            log = Logger("util", "sharing")
            log.warn(f"Warning: unknown sharing layout {part!r}")
            log.warn(" valid options are: %s", csv(SHARING_LAYOUTS))
    Logger("sharing")("parse_sharing_layout(%r)=%r", value, layout)
    return layout


def parse_sharing(value: str) -> bool | None:
    """ the `sharing` option is a boolean which also accepts the `sync` and layout values """
    if is_sharing_sync(value) or parse_sharing_layout(value):
        shared: bool | None = True
    else:
        shared = parse_bool_or("sharing", value)
    Logger("sharing")("parse_sharing(%r)=%s", value, shared)
    return shared


def print_bool(k, v, true_str='yes', false_str='no') -> str:
    if v is None:
        return "auto"
    if isinstance(v, bool):
        if v:
            return true_str
        return false_str
    Logger("util").warn(f"Warning: cannot print value {v!r} for {k!r} as a boolean")
    return ""


def parse_bool_or_int(k, v) -> int | float | bool:
    return parse_bool_or_number(int, k, v)


def parse_bool_or_number(numtype: Callable, k:str, v, auto=0) -> int | float | bool:
    if isinstance(v, str):
        v = v.lower()
    if v in TRUE_OPTIONS:
        return 1
    if v in FALSE_OPTIONS:
        return 0
    return parse_number(numtype, k, v, auto)


def parse_number(numtype, k, v, auto=0) -> int | float:
    if isinstance(v, str):
        v = v.lower()
    if v == "auto":
        return auto
    try:
        return numtype(v)
    except (ValueError, TypeError) as e:
        Logger("util").warn(f"Warning: cannot parse value {v!r} for {k} as a type {numtype}: {e}")
        return auto


def print_number(i, auto_value=0) -> str:
    if i == auto_value:
        return "auto"
    return str(i)


def parse_with_unit(numtype:str, v, subunit="bps", min_value=250000) -> int | None:
    if isinstance(v, int):
        return v
    # special case for bandwidth-limit, which can be specified using units:
    try:
        v = str(v).lower().strip()
        if not v or v in FALSE_OPTIONS:
            return 0
        if v == "auto":
            return None
        r = re.match(r'([0-9.]*)(.*)', v)
        assert r
        f = float(r.group(1))
        unit = r.group(2).lower().strip()
        if unit.endswith(subunit):
            unit = unit[:-len(subunit)]     # ie: 10mbps -> 10m
        if unit == "k":
            f *= 1000
        elif unit == "m":
            f *= 1000000
        elif unit == "g":
            f *= 1000000000
        elif unit in ("", "b"):
            pass    # no multiplier
        else:
            raise ValueError(f"unknown unit {unit!r}")
        if min_value is not None and f < min_value:
            raise ValueError(f"value {f} is too low, minimum is {min_value}")
        return int(f)
    except Exception as e:
        raise ValueError(f"invalid value for {numtype} {v!r}: {e}") from None


def parse_resolution(res_str, default_refresh_rate=DEFAULT_REFRESH_RATE//1000) -> tuple[int, int, int] | None:
    if not res_str:
        return None
    s = res_str.upper()       # ie: 4K60
    res_part = s
    hz = get_refresh_rate_for_value(str(default_refresh_rate), DEFAULT_REFRESH_RATE, 1000)//1000
    for sep in ("@", "K", "P"):
        pos = s.find(sep)
        if 0 < pos < len(s)-1:
            res_part, hz = s.split(sep, 1)
            if sep != "@":
                res_part += sep
            break
    if res_part in RESOLUTION_ALIASES:
        w, h = RESOLUTION_ALIASES[res_part]
    else:
        try:
            parts = tuple(int(x) for x in res_part.replace(",", "x").split("X", 1))
        except ValueError:
            raise ValueError(f"failed to parse resolution {res_str!r}") from None
        if len(parts) != 2:
            raise ValueError(f"invalid resolution string {res_str!r}")
        w = parts[0]
        h = parts[1]
    return w, h, int(hz)


def parse_resolutions(s, default_refresh_rate=DEFAULT_REFRESH_RATE//1000) -> tuple | None:
    if not s or s.lower() in FALSE_OPTIONS:
        return None
    if s.lower() in ("none", "default"):
        return ()
    return tuple(parse_resolution(v, default_refresh_rate) for v in s.split(","))


def parse_env_resolutions(envkey: str = "XPRA_DEFAULT_VFB_RESOLUTIONS",
                          single_envkey: str = "XPRA_DEFAULT_VFB_RESOLUTION",
                          default_res: str = "8192x4096",
                          default_refresh_rate: int | str = DEFAULT_REFRESH_RATE//1000) -> tuple | None:
    if s := os.environ.get(envkey):
        return parse_resolutions(s, default_refresh_rate)
    return (parse_resolution(os.environ.get(single_envkey, default_res), default_refresh_rate), )


def get_refresh_rate_for_value(refresh_rate: str, invalue: int, multiplier=1) -> int:
    if refresh_rate.lower() in ("none", "auto"):
        # just leave it unchanged:
        return invalue

    def i(value, default: int) -> int:
        try:
            return int(value)
        except ValueError:
            return default

    # refresh rate can be a value (ie: 40), or a range (10-50)
    parts = refresh_rate.split("-", 1)
    if len(parts) > 1:
        minvr = i(parts[0], MIN_VREFRESH) * multiplier
        maxvr = i(parts[1], MAX_VREFRESH) * multiplier
        if minvr > maxvr:
            raise ValueError("the minimum refresh rate cannot be greater than the maximum")
        return min(maxvr, max(minvr, invalue))

    minvr = MIN_VREFRESH * multiplier
    maxvr = MAX_VREFRESH * multiplier
    if refresh_rate.endswith("%") > 0:
        mult = int(refresh_rate[:-1])  # ie: "80%" -> 80
        value = round(invalue * mult / 100)
        return min(maxvr, max(minvr, value))

    try:
        value = int(refresh_rate) * multiplier
        return min(maxvr, max(minvr, value))
    except ValueError:
        pass
    # fallback to client supplied value:
    return invalue


def adjust_monitor_refresh_rate(refresh_rate: str, mdef: dict[int, dict]) -> dict[int, dict]:
    adjusted: dict[int, dict] = {}
    for i, monitor in mdef.items():
        # make a copy, don't modify in place!
        # (as this may be called multiple times on the same input dict)
        mprops = dict(monitor)
        # keep `refresh-rate` as the real value reported by the monitor,
        # and expose the value adjusted by the `--refresh-rate` option as `refresh-rate.cooked`
        # (consumers that drive an actual display should prefer the cooked value):
        real = int(monitor.get("refresh-rate", DEFAULT_REFRESH_RATE))
        if refresh_rate and refresh_rate.lower() not in ("auto", "none"):
            cooked = get_refresh_rate_for_value(refresh_rate, real, 1000)
        else:
            # preserve the client's policy when the server has no override:
            cooked = int(monitor.get("refresh-rate.cooked") or real)
        if cooked:
            mprops["refresh-rate.cooked"] = cooked
        adjusted[i] = mprops
    return adjusted


def get_default_video_max_size() -> tuple[int, int]:
    svalues = os.environ.get("XPRA_VIDEO_MAX_SIZE", "").replace("x", ",").split(",")
    if len(svalues) == 2:
        try:
            return int(svalues[0]), int(svalues[1])
        except (TypeError, ValueError):
            pass
    return 4096, 4096


MAX_MONITORS = max(1, envint("XPRA_MAX_MONITORS", 16))
MAX_MONITOR_STRING = 64
MAX_MONITOR_INDEX = 255
MAX_MONITOR_DIMENSION = 32768
MAX_MONITOR_OFFSET = 32768
MAX_MONITOR_PHYSICAL_SIZE = 10000
MAX_MONITOR_REFRESH_RATE = 1000 * 1000
MAX_MONITOR_SCALE_FACTOR = 16
MAX_MONITOR_DEPTH = 128
MONITOR_STRINGS = ("manufacturer", "model", "subpixel-layout", "name", "colorspace")


def _monitor_integer(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("boolean is not an integer")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("fractional value is not an integer")
    return int(value)


def _monitor_rectangle(value: Any, *, workarea: bool = False) -> tuple[int, int, int, int]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)) or len(value) != 4:
        raise ValueError("monitor rectangle must contain four integers")
    x, y, width, height = (_monitor_integer(v) for v in value)
    minimum_size = 0 if workarea else 1
    if not -MAX_MONITOR_OFFSET <= x <= MAX_MONITOR_OFFSET or not -MAX_MONITOR_OFFSET <= y <= MAX_MONITOR_OFFSET:
        raise ValueError("monitor rectangle offset is out of range")
    if not minimum_size <= width <= MAX_MONITOR_DIMENSION or not minimum_size <= height <= MAX_MONITOR_DIMENSION:
        raise ValueError("monitor rectangle size is out of range")
    return x, y, width, height


def _monitor_text(value: Any) -> str:
    if not isinstance(value, (str, bytes, bytearray)):
        raise ValueError("monitor text must be a string")
    from xpra.util.str_fn import bytestostr
    # Bound the work done by decoding and cleaning locally supplied OS strings,
    # not just the resulting wire value.
    return truncate(single_line(bytestostr(value[:MAX_MONITOR_STRING * 4])), MAX_MONITOR_STRING)


def validated_monitor_data(monitors: Mapping, *, strict: bool = True) -> dict[int, dict[str, Any]]:
    """Return a detached, bounded monitor description safe to serialize or consume."""
    log = Logger("screen")
    validated: dict[int, dict[str, Any]] = {}
    if not isinstance(monitors, Mapping):
        if strict:
            raise TypeError(f"monitor data is not a dictionary: {type(monitors)}")
        log.warn("Warning: ignoring invalid monitor data of type %s", type(monitors))
        return validated
    if len(monitors) > MAX_MONITORS:
        log.warn("Warning: too many monitors, only using the first %i out of %i", MAX_MONITORS, len(monitors))
    for position, (raw_index, mon_def) in enumerate(monitors.items()):
        if position >= MAX_MONITORS:
            break
        try:
            index = _monitor_integer(raw_index)
            if not 0 <= index <= MAX_MONITOR_INDEX:
                raise ValueError("monitor index is out of range")
            if index in validated:
                raise ValueError("duplicate monitor index")
            if not isinstance(mon_def, Mapping):
                raise TypeError("monitor definition is not a dictionary")
        except (TypeError, ValueError) as e:
            if strict:
                raise ValueError(f"invalid monitor {raw_index!r}: {e}") from None
            log.warn("Warning: ignoring invalid monitor %r: %s", raw_index, e)
            continue
        vdef: dict[str, Any] = {}
        validated[index] = vdef
        for attr in MONITOR_STRINGS:
            if attr in mon_def:
                try:
                    vdef[attr] = _monitor_text(mon_def[attr])
                except (TypeError, ValueError) as e:
                    log.warn("Warning: ignoring invalid monitor %s %s: %s", index, attr, e)
        for attr in ("geometry", "workarea"):
            if attr in mon_def:
                try:
                    vdef[attr] = _monitor_rectangle(mon_def[attr], workarea=attr == "workarea")
                except (TypeError, ValueError) as e:
                    log.warn("Warning: ignoring invalid monitor %s %s: %s", index, attr, e)
        for attr, minimum, maximum in (
                ("refresh-rate", 1, MAX_MONITOR_REFRESH_RATE),
                ("refresh-rate.cooked", 1, MAX_MONITOR_REFRESH_RATE),
                ("scale-factor", 1, MAX_MONITOR_SCALE_FACTOR),
                ("width-mm", 1, MAX_MONITOR_PHYSICAL_SIZE),
                ("height-mm", 1, MAX_MONITOR_PHYSICAL_SIZE),
                ("depth", 1, MAX_MONITOR_DEPTH),
        ):
            if attr in mon_def:
                try:
                    value = _monitor_integer(mon_def[attr])
                    if not minimum <= value <= maximum:
                        raise ValueError(f"value is outside the range {minimum} to {maximum}")
                    vdef[attr] = value
                except (TypeError, ValueError) as e:
                    log.warn("Warning: ignoring invalid monitor %s %s: %s", index, attr, e)
        for attr in ("primary", "hdr"):
            if attr in mon_def:
                value = mon_def[attr]
                if isinstance(value, bool):
                    vdef[attr] = value
                else:
                    log.warn("Warning: ignoring invalid monitor %s %s: value is not a boolean", index, attr)
        if "colourspace" in mon_def:
            value = mon_def["colourspace"]
            if isinstance(value, Mapping):
                from xpra.util.colourspace import Colourspace
                fields = ("primaries", "transfer", "matrix", "range")
                canonical_input = {}
                try:
                    for field in fields:
                        if field in value:
                            canonical_input[field] = _monitor_text(value[field])
                except (TypeError, ValueError) as e:
                    log.warn("Warning: ignoring invalid monitor %s colourspace: %s", index, e)
                else:
                    vdef["colourspace"] = Colourspace.from_dict(canonical_input).to_dict()
            else:
                log.warn("Warning: ignoring invalid monitor %s colourspace: value is not a dictionary", index)
        if "icc" in mon_def:
            try:
                from xpra.net.icc import validate_icc_profile
                vdef["icc"] = validate_icc_profile(mon_def["icc"])
            except (TypeError, ValueError) as e:
                if strict:
                    raise
                log.warn("Warning: ignoring invalid monitor %s ICC profile: %s", index, e)
        # Monitor refresh rates are represented in mHz throughout Xpra.  Some
        # clients send Hz instead, which would otherwise be interpreted as a
        # tiny fractional rate by display and batching code.
        for attr in ("refresh-rate", "refresh-rate.cooked"):
            refresh_rate = vdef.get(attr, 0)
            if 0 < refresh_rate < 1000:
                normalized = refresh_rate * 1000
                log.warn("Warning: normalizing monitor %s %s from %sHz to %smHz", index, attr, refresh_rate, normalized)
                vdef[attr] = normalized
        # generate a name if we don't have one:
        name = vdef.get("name")
        if not name:
            manufacturer = vdef.get("manufacturer")
            model = vdef.get("model")
            if manufacturer and model:
                # ie: 'manufacturer': 'DEL', 'model': 'DELL P2715Q'
                if model.startswith(manufacturer):
                    name = model
                else:
                    name = f"{manufacturer} {model}"
            else:
                name = manufacturer or model or f"{index}"
            vdef["name"] = _monitor_text(name)
    return validated


MIN_VREFRESH = envint("XPRA_MIN_VREFRESH", 5)
MAX_VREFRESH = envint("XPRA_MAX_VREFRESH", 144)
