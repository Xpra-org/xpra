#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
Utility functions for loading xdg menus
using python-xdg
"""

import os
import re
import sys
import glob
import hashlib
import tempfile
from time import monotonic, sleep
from contextlib import nullcontext
from threading import RLock
from typing import Any
from collections.abc import Callable, Generator, Sequence

from xpra.util.env import envbool, envint, OSEnvContext, first_time, IgnoreWarningsContext, get_saved_env, get_xdg_home
from xpra.util.io import load_binary_file
from xpra.codecs import icon_util
from xpra.codecs.image_type import get_image_type
from xpra.platform.paths import get_icon_filename
from xpra.log import Logger

log = Logger("menu")

ENABLED: bool = envbool("XPRA_XDG", True)

LOAD_FROM_RESOURCES: bool = envbool("XPRA_XDG_LOAD_FROM_RESOURCES", ENABLED)
LOAD_FROM_PIXMAPS: bool = envbool("XPRA_XDG_LOAD_FROM_PIXMAPS", ENABLED)
LOAD_FROM_THEME: bool = envbool("XPRA_XDG_LOAD_FROM_THEME", ENABLED)
LOAD_GLOB: bool = envbool("XPRA_XDG_LOAD_GLOB", False)
LOAD_FROM_MENU: bool = envbool("XPRA_XDG_LOAD_FROM_MENU", True)
MENU_DELAY = envint("XPRA_MENU_DELAY", 0)

EXPORT_ICONS: bool = envbool("XPRA_XDG_EXPORT_ICONS", True)
DEBUG_COMMANDS: list[str] = os.environ.get("XPRA_XDG_DEBUG_COMMANDS", "").split(",")
EXPORT_TERMINAL_APPLICATIONS: bool = envbool("XPRA_XDG_EXPORT_TERMINAL_APPLICATIONS", False)
EXPORT_SELF: bool = envbool("XPRA_XDG_EXPORT_SELF", False)
LOAD_APPLICATIONS: list[str] = os.environ.get(
    "XPRA_MENU_LOAD_APPLICATIONS",
    f"{sys.prefix}/share/applications"
).split(":")

log("menu helper settings:")
log(f" {LOAD_FROM_RESOURCES=}")
log(f" {LOAD_FROM_PIXMAPS=}")
log(f" {LOAD_FROM_THEME=}")
log(f" {LOAD_GLOB=}")
log(f" {EXPORT_ICONS=}")
log(f" {DEBUG_COMMANDS=}")
log(f" {EXPORT_TERMINAL_APPLICATIONS=}")
log(f" {EXPORT_SELF=}")
log(f" {LOAD_APPLICATIONS=}")


load_lock = RLock()


def isvalidtype(v) -> bool:
    if isinstance(v, (list, tuple, Generator)):
        if not v:
            return True
        return all(isvalidtype(x) for x in v)
    return isinstance(v, (bytes, str, bool, int))


def export(entry, properties: Sequence[str]) -> dict[str, Any]:
    name = entry.getName()
    props: dict[str, Any] = {}
    if any(x and name.lower().find(x.lower()) >= 0 for x in DEBUG_COMMANDS):
        log_fn = log.info
    else:
        log_fn = log.debug
    for prop in properties:
        fn_name = f"get{prop}"
        try:
            fn = getattr(entry, fn_name, None)
            if callable(fn):
                # noinspection calling-non-callable
                v = fn()
                if isinstance(v, (list, tuple, Generator)):
                    log_fn(f"{prop}={v} (%s)", type(x for x in v))
                else:
                    log_fn(f"{prop}={v} ({type(v)})")
                if not isvalidtype(v):
                    log.warn(f"Warning: found invalid type for {v}: {type(v)}")
                else:
                    props[prop] = v
        except Exception as e:
            log_fn("error on %s", entry, exc_info=True)
            log.error(f"Error parsing {prop!r}: {e}")
    log_fn(f"properties({name})={props}")
    load_entry_icon(props)
    return props


MAX_THEMES: int = 8
IconTheme: type | None = None
Config: type | None = None
themes: dict[str, Any] = {}
IconLoadingContext: type = nullcontext
if LOAD_FROM_THEME:
    try:
        # noinspection PyPep8Naming
        from xdg import IconTheme as IT, Config as C

        IconTheme = IT
        Config = C
    except (ImportError, AttributeError):
        log("python xdg is missing", exc_info=True)
    else:
        class KeepCacheLoadingContext:
            __slots__ = ("cache_time",)

            def __enter__(self):
                self.cache_time: int = Config.cache_time
                Config.cache_time = 9999

            def __exit__(self, *_args):
                if self.cache_time != 9999:
                    Config.cache_time = self.cache_time

            def __repr__(self):
                return "KeepCacheLoadingContext"

        IconLoadingContext = KeepCacheLoadingContext

        def init_themes() -> None:
            # `get_themes` is public since pyxdg 0.29:
            get_themes = getattr(IconTheme, "get_themes", None) or getattr(IconTheme, "__get_themes", None)
            if not callable(get_themes):
                return
            global themes
            themes = {}

            def addtheme(name: str) -> None:
                if not name or name in themes or len(themes) >= MAX_THEMES:
                    return
                # noinspection calling-non-callable
                for theme in get_themes(name):  # pylint: disable=not-callable
                    if theme and theme.name not in themes:
                        themes[theme.name] = theme

            addtheme(Config.icon_theme)
            addtheme(get_saved_env().get("XDG_MENU_PREFIX", ""))
            addtheme(get_saved_env().get("XDG_SESSION_DESKTOP", ""))
            if len(themes) < MAX_THEMES:
                for x in glob.glob(f"{sys.prefix}/share/icons/*/index.theme"):
                    parts = x.split(os.path.sep)
                    addtheme(parts[-2])
                    if len(themes) > MAX_THEMES:
                        break
            log(f"icon themes={themes}")

        init_themes()

EXTENSIONS: Sequence[str] = ("png", "svg", "xpm")
RASTER_EXTENSIONS: Sequence[str] = tuple(ext for ext in EXTENSIONS if ext != "svg")
GLOBAL_MENU_ICON_CACHE_DIR = "/var/cache/xpra/menu-icons"
MENU_ICON_CACHE_VERSION = 1


def get_menu_icon_cache_dir() -> str:
    if os.geteuid() == 0:
        return GLOBAL_MENU_ICON_CACHE_DIR
    cache_home = os.path.expanduser(get_xdg_home("XDG_CACHE_HOME"))
    return os.path.join(cache_home, "xpra", "menu-icons")


def get_menu_icon_cache_dirs() -> tuple[str, ...]:
    cache_dir = get_menu_icon_cache_dir()
    if os.geteuid() == 0 or cache_dir == GLOBAL_MENU_ICON_CACHE_DIR:
        return (cache_dir,)
    return cache_dir, GLOBAL_MENU_ICON_CACHE_DIR


def cached_svg_filename(svg_data: bytes, cache_dir: str) -> str:
    digest = hashlib.sha256(f"xpra-menu-icon-v{MENU_ICON_CACHE_VERSION}\0".encode() + svg_data).hexdigest()
    return os.path.join(cache_dir, f"{digest}.png")


def load_cached_svg(svg_data: bytes) -> tuple[bytes, str] | tuple:
    for cache_dir in get_menu_icon_cache_dirs():
        filename = cached_svg_filename(svg_data, cache_dir)
        png_data = load_binary_file(filename)
        if png_data and get_image_type(png_data) == "png":
            return png_data, "png"
    return ()


def check_xdg() -> bool:
    if not ENABLED:
        return False
    try:
        # pylint: disable=import-outside-toplevel
        from xdg.Menu import Menu, MenuEntry
        if not (Menu and MenuEntry):
            # cythonized code can bind None for missing imports
            raise ImportError("xdg.Menu")
        return True
    except ImportError as e:
        if first_time("load-xdg"):
            log.warn("Warning: cannot load menu data")
            log.warn(f" {e}")
        return False


def clear_cache() -> None:
    log(f"clear_cache() IconTheme={IconTheme}")
    if not IconTheme:
        return
    with ic_lock:
        # added in pyxdg 0.29:
        if callable(pyxdg_clear_cache := getattr(IconTheme, "clear_cache", None)):
            pyxdg_clear_cache()
            return
        IconTheme.themes = []
        IconTheme.theme_cache = {}
        IconTheme.dir_cache = {}
        IconTheme.icon_cache = {}


def load_entry_icon(props: dict):
    names = []
    for x in ("Icon", "Name", "GenericName"):
        name = props.get(x)
        if name and name not in names:
            names.append(name)
    for x in ("Exec", "TryExec"):
        cmd = props.get(x, "")
        if cmd and not cmd.endswith(os.path.sep):
            cmd = os.path.basename(cmd).split(" ")[0]
            if cmd not in names:
                names.append(cmd)
    if set_icon_props(props, lambda extensions: do_find_icon(*names, extensions=extensions)):
        return props
    if (mime_names := get_mime_icon_names(props.get("MimeTypes", ()))) and \
            set_icon_props(props, lambda extensions: do_find_icon(*mime_names, extensions=extensions)):
        log(f"using mime type icon {props['IconFile']!r} for {names}")
        return props
    log(f"no icon found for {names} or mime types {mime_names} from {props}")
    return props


def get_mime_icon_names(mime_types: Sequence[str]) -> list[str]:
    """
    The icon names for these mime types, the specific ones first,
    using `get_icon()` and `get_generic_icon()` which were added in pyxdg 0.29
    """
    if not mime_types:
        return []
    try:
        from xdg.Mime import MIMEtype  # pylint: disable=import-outside-toplevel
    except ImportError:
        log("get_mime_icon_names(%s)", mime_types, exc_info=True)
        return []
    if not hasattr(MIMEtype, "get_generic_icon"):
        return []
    specific: list[str] = []
    generic: list[str] = []
    for mime_type in mime_types:
        try:
            mtype = MIMEtype(mime_type)
            icon_names = ((specific, mtype.get_icon()), (generic, mtype.get_generic_icon()))
        except Exception:
            log(f"invalid mime type {mime_type!r}", exc_info=True)
            continue
        for icon_list, icon_name in icon_names:
            if icon_name and icon_name not in icon_list:
                icon_list.append(icon_name)
    return specific + [name for name in generic if name not in specific]


def set_icon_props(props: dict[str, Any], find_fn: Callable[[Sequence[str]], str]) -> bool:
    """
    Sets 'IconFile', 'IconData' and 'IconType' using the icon file returned by `find_fn(extensions)`.
    SVG icons are exported using their cached PNG rendering, or if there is none,
    using the raster icon `find_fn` finds without SVG.
    'IconFile' remains the SVG file, so `cache_menu_icons` can still cache it.
    """
    filename = find_fn(EXTENSIONS)
    if not filename:
        return False
    props["IconFile"] = filename
    icondata = icon_util.load_icon_from_file(filename)
    if icondata and icondata[1] == "svg":
        icondata = load_cached_svg(icondata[0])
        if not icondata:
            log(f"no cached PNG icon found for SVG {filename!r}")
            if raster := find_fn(RASTER_EXTENSIONS):
                icondata = icon_util.load_icon_from_file(raster)
                log(f"using raster icon {raster!r} instead: %s", bool(icondata))
                if icondata and icondata[1] == "svg":
                    icondata = ()
    if not icondata:
        return False
    props["IconData"], props["IconType"] = icondata
    return True


def do_find_icon(*names: str, extensions=EXTENSIONS) -> str:
    if not EXPORT_ICONS:
        return ""
    return find_resources_icon(*names, extensions=extensions) or \
        find_pixmap_icon(*names, extensions=extensions) or \
        find_theme_icon(*names, extensions=extensions) or \
        find_glob_icon(*names, category="apps", extensions=extensions)


def find_icon(*names: str, extensions=EXTENSIONS) -> str:
    """ this function must not be called when loading the menus """
    return do_find_icon(*names, extensions=extensions) or find_menu_icon(*names, extensions=extensions)


def find_resources_icon(*names: str, extensions=EXTENSIONS) -> str:
    if not LOAD_FROM_RESOURCES:
        return ""
    # loads the icon from our own list of icons:
    for name in names:
        for ext in extensions:
            fn = get_icon_filename(name, ext=ext)
            if fn and os.path.exists(fn):
                return fn
    return ""


def find_pixmap_icon(*names: str, extensions=EXTENSIONS) -> str:
    if not LOAD_FROM_PIXMAPS:
        return ""
    pixmaps_dirs = [d + '/icons' for d in os.environ.get("XDG_DATA_DIRS", "").split(":") if d]
    pixmaps_dir = f"{sys.prefix}/share/pixmaps"
    icons_dir = f"{sys.prefix}/share/icons"
    pixmaps_dirs += [pixmaps_dir, os.path.join(pixmaps_dir, "comps"), icons_dir]
    for d in pixmaps_dirs:
        if not os.path.exists(d) or not os.path.isdir(d):
            continue
        for name in names:
            for ext in extensions:
                fn = os.path.join(d, f"{name}.{ext}")
                if fn and os.path.exists(fn):
                    return fn
    return ""


ic_lock = RLock()

# every icon name found in the directories `find_theme_icon` searches,
# or `None` until `load_theme_icon_names` has run:
theme_icon_names: frozenset[str] | None = None


def list_theme_icon_dirs() -> Generator[tuple[str, list[str]], None, None]:
    """ yields the path and the files of every directory of the icon themes """
    if not (IconTheme and themes):
        return
    for theme in tuple(themes.values()):
        for subdir in theme.getDirectories():
            for basedir in IconTheme.icondirs:
                icon_dir = os.path.join(basedir, theme.name, subdir)
                try:
                    yield icon_dir, os.listdir(icon_dir)
                except OSError:
                    continue


def load_theme_icon_names() -> None:
    """
    Lists the directories of the icon themes, so `find_theme_icon` can skip
    the (expensive) pyxdg lookups for names which have no icon.
    This does I/O, it must not be called from the main thread.
    """
    global theme_icon_names
    if not (IconTheme and themes):
        return
    start = monotonic()
    names: set[str] = set()
    for _icon_dir, entries in list_theme_icon_dirs():
        names.update(os.path.splitext(entry)[0] for entry in entries)
    theme_icon_names = frozenset(names)
    log("load_theme_icon_names() %i names in %ims", len(names), 1000 * (monotonic() - start))


def find_theme_icon(*names: str, extensions=EXTENSIONS) -> str:
    if not LOAD_FROM_THEME:
        return ""
    if not (IconTheme and Config and themes):
        return ""
    # skip the names we know are not in any theme:
    if (known := theme_icon_names) is not None:
        names = tuple(name for name in names if name in known)
    size = Config.icon_size or 32
    for name in names:
        for theme in themes.values():
            with ic_lock:
                try:
                    fn = IconTheme.LookupIcon(name, size, theme=theme, extensions=extensions)
                    if fn and os.path.exists(fn):
                        return fn
                except KeyError:
                    # theme_cache was cleared by another thread between the
                    # 'not in' check and the subsequent access in LookupIcon
                    log(f"find_theme_icon({names}) theme_cache race on {name=}, {theme=}", exc_info=True)
                except TypeError as e:
                    log(f"find_theme_icon({names}) error on {name=}, {size=}", exc_info=True)
                    if first_time("xdg-icon-lookup"):
                        log.warn(f"Warning: icon loop failure for {name} in {theme}")
                        log.warn(f" {e}")
                        log.warn(" this is likely to be this bug in pyxdg, fixed in version 0.29:")
                        log.warn(" https://github.com/Xpra-org/pyxdg/commit/0a666511dbc009fa89a2b658cf84dbfcdb7e8519")
    return ""


def add_entry_icon(entry_props: dict[str, Any], category: str):
    """ adds 'IconData' and 'IconType' to `entry_props` if we find a matching icon """
    if not entry_props:
        return
    names = []
    for prop in ("Name", "GenericName", "Exec", "TryExec"):
        if value := entry_props.get(prop, ""):
            names.append(str(value))
    set_icon_props(entry_props, lambda extensions: find_glob_icon(*names, category=category, extensions=extensions))


def find_glob_icon(*names: str, category: str = "categories", extensions=EXTENSIONS) -> str:
    if not LOAD_GLOB:
        return ""
    icondirs = getattr(IconTheme, "icondirs", [])
    if not icondirs:
        return ""
    dirnames = (category,)
    pathnames = []
    for name in names:
        for dn in dirnames:
            for d in icondirs:
                for ext in extensions:
                    pathnames += [
                        os.path.join(d, "*", "*", dn, f"{name}.{ext}"),
                        os.path.join(d, "*", dn, "*", f"{name}.{ext}"),
                    ]
    for pathname in pathnames:
        filenames = glob.glob(pathname)
        log("glob(%s) matches %i filenames", pathname, len(filenames))
        if filenames:
            for f in filenames:
                if icon_util.load_icon_from_file(f):
                    log(f"found icon for {names} with glob {pathname!r}: {f}")
                    return f
    return ""


def do_find_menu_icon(*names: str) -> str:
    """
    find a menu entry matching the name,
    then search using the icon name from this menu entry
    """
    if not LOAD_FROM_MENU or not menu_cache:
        return ""
    # WM_CLASS instance and class names can differ only in capitalization.
    wm_class_names = {name.casefold() for name in names if name}
    for category, cdata in menu_cache.items():
        entries = cdata.get("Entries", ())
        for key, edata in entries.items():
            cmd = os.path.basename(edata.get("Exec", "")).split(" ")[0]
            filename = edata.get("IconFile", "")
            if not filename:
                continue
            if any(value and value in names for value in (key, edata.get("Name"), cmd)):
                return filename
            startup_wm_class = edata.get("StartupWMClass") or ""
            if startup_wm_class and startup_wm_class.casefold() in wm_class_names:
                return filename
    return ""


def find_menu_icon(*names: str, extensions=EXTENSIONS) -> str:
    filename = do_find_menu_icon(*names)
    if filename and os.path.splitext(filename)[1].lstrip(".") in extensions:
        return filename
    return ""


def noicondata(d: dict) -> dict:
    return {k: v for k, v in d.items() if k and v and k != "IconData"}


def load_xdg_entry(de) -> dict[str, Any]:
    # not exposed:
    # * `MimeType` is a `re`
    # * `Version` is a `float`
    props: dict[str, Any] = export(de, (
        "Type", "VersionString", "Name", "GenericName", "NoDisplay",
        "Comment", "Icon", "Hidden", "OnlyShowIn", "NotShowIn",
        "Exec", "TryExec", "Path", "Terminal", "MimeTypes",
        "Categories", "StartupNotify", "StartupWMClass", "URL",
    ))
    if props.get("NoDisplay", False) or props.get("Hidden", False):
        return {}
    if de.getTryExec():
        try:
            command = de.findTryExec()
        except (AttributeError, OSError):
            command = de.getTryExec()
    else:
        command = de.getExec()
    if not command:
        # this command is not executable!
        return {}
    props["command"] = command
    if not EXPORT_SELF and command and command.find("xpra") >= 0:
        return {}
    if not EXPORT_TERMINAL_APPLICATIONS and props.get("Terminal", False):
        return {}
    icondata = props.get("IconData")
    if not icondata:
        add_entry_icon(props, category="apps")
    return props


def desktop_entry_id(entry) -> str:
    """ the desktop file id, without the `.desktop` extension, ie: "org.gnome.Nautilus" """
    return str(getattr(entry, "DesktopFileID", "") or "").removesuffix(".desktop")


def load_xdg_menu(submenu) -> dict[str, Any]:
    submenu_data: dict[str, Any] = export(submenu, (
        "Name", "GenericName", "Comment",
        "Path", "Icon",
    ))
    icondata = submenu_data.get("IconData")
    if not icondata:
        add_entry_icon(submenu_data, category="categories")
    entries_data = submenu_data.setdefault("Entries", {})
    from xdg.Menu import Menu, MenuEntry  # pylint: disable=import-outside-toplevel

    def add_entries(entries) -> None:
        for i, entry in enumerate(entries):
            if isinstance(entry, MenuEntry):
                de = entry.DesktopEntry
                name = de.getName()
                log("  - %-3i %s", i, name)
                try:
                    ed = load_xdg_entry(de)
                    # different applications can have the same name, so use the desktop file id:
                    if (key := desktop_entry_id(entry) or name) and ed:
                        entries_data[key] = ed
                except Exception as e:
                    log("load_xdg_menu(%s)", submenu, exc_info=True)
                    log.error(f"Error loading desktop menu entry {name!r}:")
                    log.error(f" {type(e)}: {e}")
            elif isinstance(entry, Menu):
                # merge up:
                add_entries(entry.Entries)

    add_entries(submenu.getEntries())
    if not entries_data:
        return {}
    return submenu_data


def remove_icons(menu_data: dict) -> dict:
    filt = {}
    for category, cdef in menu_data.items():
        fcdef: dict[str, Any] = dict(cdef)
        entries = dict(fcdef.get("Entries", {}))
        for entry, edef in tuple(entries.items()):
            nd = noicondata(edef)
            if entry and nd:
                entries[entry] = nd
        fcdef["Entries"] = entries
        filt[category] = fcdef
    return filt


menu_cache: dict[str, dict[str, Any]] = {}


def load_menu(force_reload=False, quiet=False) -> dict[str, dict[str, Any]]:
    global menu_cache
    if not check_xdg():
        return menu_cache
    if menu_cache and not force_reload:
        return menu_cache
    with load_lock:
        icon_util.large_icons.clear()
        start = monotonic()
        with IconLoadingContext():
            menu_cache = load_xdg_menu_data()
        end = monotonic()
        if menu_cache:
            count = sum(len(x) for x in menu_cache.values())
            submenus = len(menu_cache)
            elapsed = end - start
            log_fn = log.debug if quiet else log.info
            log_fn(f"loaded {count} start menu entries from {submenus} sub-menus in {elapsed:.1f} seconds")
        if (n_large := len(icon_util.large_icons)) and not quiet:
            log.warn(f"Warning: found {n_large} large icons:")
            for filename, size in icon_util.large_icons:
                log.warn(f" {filename!r} ({size // 1024} KB)")
            log.warn(" more bandwidth will be used by the start menu data")
    return menu_cache


def load_xdg_menu_data() -> dict:
    if not check_xdg():
        return {}
    menu = do_load_xdg_menu_data()
    if not menu:
        return {}
    entries = tuple(menu.getEntries())
    log(f"{menu}.getEntries()={entries}")
    if len(entries) == 1 and entries[0].Submenus:
        entries = entries[0].Submenus
        log(f"using submenus {entries}")
    menu_data = {}
    from xdg.Menu import Menu  # pylint: disable=import-outside-toplevel
    for i, submenu in enumerate(entries):
        if not isinstance(submenu, Menu):
            log(f"entry {submenu!r} is not a submenu")
            continue
        name = submenu.getName()
        log("* %-3i %s", i, name)
        if not submenu.Visible:
            log(f" submenu {name!r} is not visible")
            continue
        try:
            if md := load_xdg_menu(submenu):
                menu_data[name] = md
            else:
                log(" no menu data for %s", name)
        except Exception as e:
            log("load_xdg_menu_data()", exc_info=True)
            log.error("Error loading submenu '%s':", name)
            log.estr(e)
    if entries := load_applications(menu_data):
        # add an 'Applications' menu if we don't have one:
        if app_menu := menu_data.get("Applications"):
            app_menu.setdefault("Entries", {}).update(entries)
        else:
            menu_data["Applications"] = {
                "Name": "Applications",
                "Entries": entries,
            }
    return menu_data


PYXDG_URL = "https://github.com/Xpra-org/pyxdg"


def get_pyxdg_version() -> str:
    try:
        import xdg  # pylint: disable=import-outside-toplevel
    except ImportError:
        return ""
    return str(getattr(xdg, "__version__", ""))


def is_pyxdg_ast_error(e: BaseException) -> bool:
    """
    pyxdg versions older than 0.29 use `ast` APIs which newer Python versions have removed:
    `ast.Str` (Python 3.14) and the location arguments of `ast.Expression` (Python 3.15),
    so parsing any menu with rules fails, whatever the prefix or `XDG_CONFIG_DIRS`.
    """
    if not isinstance(e, (TypeError, AttributeError)) or "ast" not in str(e):
        return False
    filename = ""
    tb = e.__traceback__
    while tb:
        filename = tb.tb_frame.f_code.co_filename
        tb = tb.tb_next
    if not filename.endswith(os.path.join("xdg", "Menu.py")):
        return False
    # ie: "0.28" -> (0, 28), patched distro packages may still fail with a recent python:
    version = tuple(int(x) for x in re.findall(r"\d+", get_pyxdg_version())[:2])
    return version < (0, 29)


def log_pyxdg_ast_error(e: BaseException) -> None:
    if not first_time("xdg-menu-error"):
        return
    version = get_pyxdg_version() or "(unknown version)"
    log.error("Error parsing xdg menu data:")
    log.estr(e)
    log.error(f" pyxdg {version} is not compatible with Python {sys.version_info.major}.{sys.version_info.minor}")
    log.error(" please upgrade to pyxdg 0.29 or later:")
    log.error(f" {PYXDG_URL}")


def do_load_xdg_menu_data():
    sleep(MENU_DELAY)
    error = None
    from xdg.Menu import XMLMenuBuilder, parse

    def parse_menu():
        # KDELegacyDirs makes pyxdg run `kde-config`. Process creation is
        # deliberately forbidden by the menu seccomp policy, so omit those
        # legacy entries instead of triggering the policy while parsing them.
        from xpra.seccomp.menu import is_enabled as menu_seccomp_enabled
        if not menu_seccomp_enabled():
            return parse()

        class SandboxedXMLMenuBuilder(XMLMenuBuilder):
            def parse_kde_legacy_dirs(self, _filename, _parent) -> None:
                log("skipping KDE legacy menu directories under seccomp")

        return SandboxedXMLMenuBuilder().parse()
    # see ticket #2340,
    # invalid values for XDG_CONFIG_DIRS can cause problems,
    # so try unsetting it if we can't load the menus with it:
    default_xdg = f"{sys.prefix}/etc/xdg".replace("/usr/etc", "/etc")
    xdg_home = os.environ.get("XDG_CONFIG_HOME", "")
    for cd in (False, True):
        with OSEnvContext():
            if cd is True and not os.environ.pop("XDG_CONFIG_DIRS", ""):
                # was already unset
                continue
            # see ticket #2174,
            # things may break if the prefix is not set,
            # and it isn't set when logging in via ssh,
            # so we have to guess!
            config_dirs = []
            # XDG_CONFIG_HOME takes precedence so add it first:
            if xdg_home and os.path.isabs(xdg_home):
                config_dirs.append(f"{xdg_home}/xdg")
            for d in os.environ.get("XDG_CONFIG_DIRS", default_xdg).split(":"):
                if d not in config_dirs:
                    config_dirs.append(d)
            prefixes = [None, ""]
            # we sanitize the environment,
            # but perhaps the value from the existing environment was useful:
            if prefix := get_saved_env().get("XDG_MENU_PREFIX"):
                prefixes.append(prefix)
            if desktop := os.environ.get("XDG_SESSION_DESKTOP", ""):
                prefixes.append(f"{desktop}-")  # ie: "gnome-"
            for d in config_dirs:
                for path in glob.glob(f"{d}/menus/*applications.menu"):
                    filename = os.path.basename(path)  # ie: "gnome-applications.menu"
                    prefix = filename[:-len("applications.menu")]  # ie: "gnome-"
                    if prefix not in prefixes:
                        prefixes.append(prefix)
            log(f"load_xdg_menu_data() will try prefixes {prefixes} from config directories {config_dirs}")
            for prefix in prefixes:
                if prefix is not None:
                    os.environ["XDG_MENU_PREFIX"] = prefix
                try:
                    log("parsing xdg menu data for prefix %r with XDG_CONFIG_DIRS=%s and XDG_MENU_PREFIX=%s",
                        prefix, os.environ.get("XDG_CONFIG_DIRS"), os.environ.get("XDG_MENU_PREFIX"))
                    with IgnoreWarningsContext():
                        return parse_menu()
                except Exception as e:
                    log("load_xdg_menu_data()", exc_info=True)
                    if is_pyxdg_ast_error(e):
                        # retrying with other settings cannot help:
                        log_pyxdg_ast_error(e)
                        return {}
                    error = e
    assert error
    if not os.path.exists("/etc/xdg/menus"):
        log.warn("Warning: failed to parse menu data")
        log.warn(" '/etc/xdg/menus' is missing")
    elif first_time("xdg-menu-error"):
        log.error("Error parsing xdg menu data:")
        log.estr(error)
        log.error(" this is either a bug in python-xdg,")
        log.error(" or an invalid system menu configuration")
        log.error(" for more information, please see:")
        log.error(" https://github.com/Xpra-org/xpra/issues/2174")
    return {}


def load_applications(menu_data=None):
    entries: dict[str, Any] = {}
    if not LOAD_APPLICATIONS or not check_xdg():
        return entries

    def already_has_entry(key: str) -> bool:
        if not menu_data or not key:
            return False
        for menu_category in menu_data.values():
            if key in menu_category.get("Entries", {}):
                return True
        return False

    from xdg.Menu import MenuEntry  # pylint: disable=import-outside-toplevel
    from xdg.Exceptions import ParsingError
    for d in LOAD_APPLICATIONS:
        if not os.path.exists(d):
            continue
        for f in os.listdir(d):
            if not f.endswith(".desktop"):
                continue
            try:
                me = MenuEntry(f, d)
            except ParsingError:
                log(f"failed to load {f!r} from {d!r}", f, d, exc_info=True)
            else:
                ed = load_xdg_entry(me.DesktopEntry)
                if not ed:
                    continue
                key = desktop_entry_id(me)
                if key and ed.get("Name") and not already_has_entry(key):
                    entries[key] = ed
    log("entries(%s)=%s", LOAD_APPLICATIONS, remove_icons(entries))
    return entries


def load_desktop_sessions() -> dict[str, Any]:
    xsessions: dict[str, Any] = {}
    if not check_xdg():
        return xsessions
    xsessions_dir = f"{sys.prefix}/share/xsessions"
    if not os.path.exists(xsessions_dir) or not os.path.isdir(xsessions_dir):
        return xsessions
    with IconLoadingContext():
        from xdg.DesktopEntry import DesktopEntry  # pylint: disable=import-outside-toplevel
        for f in os.listdir(xsessions_dir):
            filename = os.path.join(xsessions_dir, f)
            de = DesktopEntry(filename)
            try:
                entry = load_xdg_entry(de)
                if not entry:
                    continue
                name = de.getName()
                if not entry.get("IconData"):
                    names = get_icon_names_for_session(name.lower())
                    if icon_filename := do_find_icon(*names):
                        entry["IconFile"] = icon_filename
                        if icondata := icon_util.load_icon_from_file(icon_filename):
                            if icondata[1] == "svg":
                                icondata = load_cached_svg(icondata[0])
                            if icondata:
                                entry["IconData"] = icondata[0]
                                entry["IconType"] = icondata[1]
                xsessions[name] = entry
            except Exception as e:
                log("load_desktop_sessions(%s)", remove_icons, exc_info=True)
                log.error(f"Error loading desktop session entry {filename!r}:")
                log.error(f" {type(e)}: {e}")
    return xsessions


def _menu_icon_files(data: Any) -> set[str]:
    filenames: set[str] = set()
    if not isinstance(data, dict):
        return filenames
    filename = data.get("IconFile")
    if isinstance(filename, str) and filename.lower().endswith(".svg"):
        filenames.add(filename)
    for value in data.values():
        if isinstance(value, dict):
            filenames.update(_menu_icon_files(value))
    return filenames


def get_desktop_entry_icon_names() -> set[str]:
    """
    The icon names that windows are likely to use:
    the `Icon` and `StartupWMClass` of all the desktop entries, and their filenames,
    including the ones that the menus do not show.
    """
    names: set[str] = set()
    for d in LOAD_APPLICATIONS:
        try:
            filenames = os.listdir(d)
        except OSError:
            continue
        for f in filenames:
            if not f.endswith(".desktop"):
                continue
            names.add(f[:-len(".desktop")])
            try:
                with open(os.path.join(d, f), encoding="utf8", errors="ignore") as desktop_file:
                    for line in desktop_file:
                        key, _, value = line.partition("=")
                        if key.strip() in ("Icon", "StartupWMClass") and value.strip():
                            names.add(value.strip())
            except OSError as e:
                log(f"failed to read {f!r} from {d!r}: {e}")
    return names


def _theme_svg_icon_files(names: set[str]) -> set[str]:
    """ the SVG files matching these icon names, in every icon theme """
    filenames = {name for name in names if os.path.isabs(name) and name.lower().endswith(".svg")}
    for icon_dir, entries in list_theme_icon_dirs():
        for entry in entries:
            root, ext = os.path.splitext(entry)
            if ext.lower() == ".svg" and root in names:
                filenames.add(os.path.join(icon_dir, entry))
    return filenames


def prepare_menu_icon_cache_dir() -> str:
    """Create the menu icon cache directory, returns an empty string if it is not writable, ie: read-only home"""
    cache_dir = get_menu_icon_cache_dir()
    mode = 0o755 if os.geteuid() == 0 else 0o700
    existed = os.path.isdir(cache_dir)
    try:
        os.makedirs(cache_dir, mode=mode, exist_ok=True)
        if not existed:
            os.chmod(cache_dir, mode)
    except OSError as e:
        log("prepare_menu_icon_cache_dir()", exc_info=True)
        log(f"cannot create menu icon cache directory {cache_dir!r}: {e}")
        return ""
    if not os.access(cache_dir, os.W_OK):
        log(f"menu icon cache directory {cache_dir!r} is not writable")
        return ""
    return cache_dir


def _write_cached_png(filename: str, png_data: bytes) -> None:
    cache_dir = os.path.dirname(filename)
    file_mode = 0o644 if os.geteuid() == 0 else 0o600
    fd, tmp_filename = tempfile.mkstemp(prefix=".menu-icon-", suffix=".png", dir=cache_dir)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(png_data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_filename, file_mode)
        os.replace(tmp_filename, filename)
    finally:
        try:
            os.unlink(tmp_filename)
        except FileNotFoundError:
            pass


def cache_menu_icons() -> int:
    """
    Load XDG application and desktop-session menus and cache their SVG icons as PNG,
    also cache the SVG theme icons of all the desktop entries, for the default window icons.
    """
    cache_dir = prepare_menu_icon_cache_dir()
    if not cache_dir:
        log.info("menu icon cache directory %r is not writable", get_menu_icon_cache_dir())
        return 0
    # the server process loads and logs the menu data itself:
    menu_data = load_menu(True, quiet=True)
    session_data = load_desktop_sessions()
    menu_filenames = _menu_icon_files(menu_data)
    menu_filenames.update(_menu_icon_files(session_data))
    filenames = menu_filenames | _theme_svg_icon_files(get_desktop_entry_icon_names())
    if filenames and not icon_util.load_rsvg():
        raise RuntimeError("the Rsvg bindings are required to cache SVG menu icons")
    modified = 0
    for filename in sorted(filenames):
        svg_data = load_binary_file(filename)
        if not svg_data or get_image_type(svg_data) != "svg":
            # only the menu icons are worth a warning, the themes have broken symlinks:
            (log.warn if filename in menu_filenames else log)("Warning: cannot cache invalid SVG menu icon %r", filename)
            continue
        cached_filename = cached_svg_filename(svg_data, cache_dir)
        cached_data = load_binary_file(cached_filename)
        if cached_data and get_image_type(cached_data) == "png":
            continue
        png_data = icon_util.svg_to_png(filename, svg_data)
        if not png_data or get_image_type(png_data) != "png":
            log.warn("Warning: failed to cache SVG menu icon %r", filename)
            continue
        try:
            _write_cached_png(cached_filename, png_data)
        except OSError as e:
            log.warn("Warning: failed to write cached menu icon %r", cached_filename)
            log.warn(" %s", e)
            continue
        modified += 1
    if modified > 0:
        log.info("cached %i of %i SVG menu icons in %r", modified, len(filenames), cache_dir)
    return modified


def get_icon_names_for_session(name: str) -> list[str]:
    aliases = {
        "deepin": ["deepin-launcher", "deepin-show-desktop"],
        "xfce": ["org.xfce.xfdesktop", ]
    }
    names = [name] + aliases.get(name, [])
    for split in (" on ", " session", "-session", " classic"):
        if name.find(split) > 0:  # ie: "gnome on xorg"
            short_name = name.split(split)[0]
            names += [
                short_name,
                f"{short_name}-session",
                f"{short_name}-desktop",
            ] + aliases.get(short_name, [])  # -> "gnome"
    return names
