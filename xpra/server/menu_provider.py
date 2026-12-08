# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os.path
import sys
from subprocess import Popen, PIPE
from threading import Lock
from typing import Any
from collections.abc import Callable

from xpra.os_util import POSIX, OSX, LINUX, gi_import, get_gio
from xpra.util.env import envint, envbool
from xpra.util.thread import start_thread
from xpra.util.background_worker import add_work_item
from xpra.log import Logger

GLib = gi_import("GLib")

log = Logger("menu")

MENU_WATCHER = envbool("XPRA_MENU_WATCHER", True)
MENU_RELOAD_DELAY = envint("XPRA_MENU_RELOAD_DELAY", 5)
EXPORT_MENU_DATA = envbool("XPRA_EXPORT_MENU_DATA", True)


def install_menu_thread_seccomp() -> bool:
    if not LINUX:
        # seccomp is Linux specific,
        # `xpra.seccomp.menu` uses `os` flags which don't exist elsewhere:
        return False
    sclog = Logger("seccomp")
    try:
        from xpra.seccomp import menu as seccomp_menu
    except ImportError:
        return False
    try:
        return seccomp_menu.install_thread()
    except Exception:
        sclog.error("Error installing menu loading thread seccomp filter", exc_info=True)
        return False


def noicondata(menu_data: dict) -> dict:
    newdata = {}
    for k, v in menu_data.items():
        if k in ("IconData", b"IconData"):
            continue
        if isinstance(v, dict):
            newdata[k] = noicondata(v)
        else:
            newdata[k] = v
    return newdata


class MenuProvider:
    __slots__ = (
        "dir_watchers", "menu_reload_timer",
        "on_reload", "menu_data", "desktop_sessions", "load_lock",
        "menu_cache_process", "menu_cache_pending", "stopped",
    )

    def __init__(self):
        self.dir_watchers: dict[str, Any] = {}
        self.menu_reload_timer = 0
        self.on_reload: list[Callable] = []
        self.menu_data: dict[str, Any] | None = None
        self.desktop_sessions: dict[str, Any] | None = None
        self.load_lock = Lock()
        self.menu_cache_process: Popen | None = None
        self.menu_cache_pending = False
        self.stopped = False

    def setup(self) -> None:
        if not EXPORT_MENU_DATA:
            return
        self.stopped = False
        if MENU_WATCHER:
            self.setup_menu_watcher()
        self.load_menu_data()

    def cleanup(self) -> None:
        self.stopped = True
        self.menu_cache_pending = False
        self.menu_cache_process = None
        self.on_reload = []
        self.cancel_menu_reload()
        self.cancel_dir_watchers()

    def setup_menu_watcher(self) -> None:
        try:
            self.do_setup_menu_watcher()
        except Exception as e:
            log("setup_menu_watcher()", exc_info=True)
            log.error("Error setting up menu watcher:")
            log.estr(e)

    def do_setup_menu_watcher(self) -> None:
        def directory_changed(*args) -> None:
            log(f"directory_changed{args}")
            self.schedule_menu_reload()

        from xpra.platform.paths import get_system_menu_dirs
        try:
            from watchdog.events import (
                FileSystemEvent, FileSystemEventHandler,
                EVENT_TYPE_MOVED, EVENT_TYPE_DELETED, EVENT_TYPE_CREATED, EVENT_TYPE_MODIFIED,
                # unused: EVENT_TYPE_CLOSED, EVENT_TYPE_OPENED
            )
            DIR_CHANGE_EVENT_TYPES = (EVENT_TYPE_MOVED, EVENT_TYPE_DELETED, EVENT_TYPE_CREATED, EVENT_TYPE_MODIFIED)
            from watchdog.observers import Observer

            class MenuDirEventHandler(FileSystemEventHandler):
                def on_any_event(self, event: FileSystemEvent) -> None:
                    if event.event_type in DIR_CHANGE_EVENT_TYPES:
                        directory_changed(event)

            event_handler = MenuDirEventHandler()
            observer = Observer()
            # alias so we can use the same method call as Gio to stop it:
            observer.cancel = observer.stop
            for menu_dir in get_system_menu_dirs():
                dir_path = os.path.abspath(menu_dir)
                if not os.path.exists(dir_path) or not os.path.isdir(dir_path):
                    continue
                if dir_path not in self.dir_watchers:
                    observer.schedule(event_handler, dir_path, recursive=True)
                    self.dir_watchers[dir_path] = observer
            log(f"using watchdog library: {observer} and {event_handler}")
            observer.start()
            watcher = "watchdog library"
        except ImportError as e:
            log(f"watchdog library not found: {e}, using Gio instead")
            Gio = get_gio()
            if not Gio:
                log.warn("Warning: neither watchdog nor Gio are available")
                log.warn(" menu changes will not be detected")
                return
            for menu_dir in get_system_menu_dirs():
                if menu_dir not in self.dir_watchers:
                    try:
                        gfile = Gio.File.new_for_path(menu_dir)
                        monitor = gfile.monitor_directory(Gio.FileMonitorFlags.NONE, None)
                        monitor.connect("changed", directory_changed)
                        self.dir_watchers[menu_dir] = monitor
                    except Exception as e:
                        log.warn("Warning: unable to use Gio file monitor: %s", e)
            watcher = "Gio file monitor"
        if self.dir_watchers:
            log.info("watching for applications menu changes in:")
            for wd in self.dir_watchers.keys():
                log.info(f" {wd!r}")
            log.info(f" using {watcher!r}")

    def cancel_dir_watchers(self) -> None:
        dw = self.dir_watchers
        self.dir_watchers = {}
        for monitor in set(dw.values()):
            monitor.cancel()

    def load_menu_data(self, force_reload: bool = False, cache: bool = True) -> None:
        if cache:
            self.start_menu_cache()
        # start loading in a thread,
        # as this may take a while and
        # so server startup can complete:

        def load() -> None:
            if install_menu_thread_seccomp():
                # Importing a module from newer source normally attempts a writable
                # pyc open. This flag is process-global, so leave it enabled to avoid
                # races between concurrent menu reloads and other lazy imports.
                sys.dont_write_bytecode = True
            try:
                self.get_menu_data(force_reload)
                self.get_desktop_sessions(force_reload)
            except ImportError as e:
                log.warn("Warning: cannot load menu data")
                log.warn(f" {e}")
            except Exception:
                log.error("Error loading menu data", exc_info=True)
            finally:
                self.clear_cache()
                if windowicon := sys.modules.get("xpra.server.window.windowicon"):
                    GLib.idle_add(windowicon.menus_reloaded)

        start_thread(load, "load-menu-data", True)

    def start_menu_cache(self) -> None:
        if self.stopped or not POSIX or OSX:
            return
        if proc := self.menu_cache_process:
            self.menu_cache_pending = True
            return
        from xpra.platform.paths import get_xpra_command
        cmd = get_xpra_command() + ["menu-cache"]
        try:
            proc = Popen(cmd, stdout=PIPE, text=True)
        except OSError as e:
            log.warn("Warning: failed to start menu icon cache subprocess")
            log.warn(" %s", e)
            return
        self.menu_cache_process = proc
        log("started menu icon cache subprocess %s", proc)

        def cache_ended(ended_proc: Popen) -> None:
            self.menu_cache_process = None
            output = ""
            if stdout := ended_proc.stdout:
                with stdout:
                    output = stdout.read()
            modified = 0
            for line in output.splitlines():
                if line.startswith("modified="):
                    try:
                        modified = int(line.split("=", 1)[1])
                    except ValueError:
                        log.warn("Warning: invalid menu-cache output %r", line)
            log("menu-cache ended with status %s, modified=%i", ended_proc.returncode, modified)
            if self.stopped:
                return
            pending = self.menu_cache_pending
            self.menu_cache_pending = False
            if pending:
                self.start_menu_cache()
            if modified > 0:
                self.load_menu_data(True, cache=False)

        from xpra.util.child_reaper import get_child_reaper
        get_child_reaper().add_process(proc, "menu-cache", cmd, ignore=True, forget=True, callback=cache_ended)

    def get_menu_data(self, force_reload=False, remove_icons=False, wait=True) -> dict[str, Any] | None:
        log("get_menu_data%s", (force_reload, remove_icons, wait))
        if not EXPORT_MENU_DATA:
            return {}
        lock = self.load_lock
        if lock.acquire(wait):  # pylint: disable=consider-using-with
            try:
                if self.menu_data is None or force_reload:
                    from xpra.platform.menu_helper import load_menu  # pylint: disable=import-outside-toplevel
                    self.menu_data = load_menu(force_reload)
                    add_work_item(self.got_menu_data)
            finally:
                lock.release()
        elif self.menu_data is None:
            # lock is held by the loader thread and data isn't ready yet
            return None
        if remove_icons and self.menu_data:
            return noicondata(self.menu_data)
        return self.menu_data or {}

    def got_menu_data(self) -> bool:
        log("got_menu_data(..) on_reload=%s", self.on_reload)
        for cb in self.on_reload:
            cb(self.menu_data)
        return False

    def clear_cache(self) -> None:
        from xpra.platform.menu_helper import clear_cache  # pylint: disable=import-outside-toplevel
        log("%s()", clear_cache)
        clear_cache()

    def cancel_menu_reload(self) -> None:
        if xmrt := self.menu_reload_timer:
            self.menu_reload_timer = 0
            GLib.source_remove(xmrt)

    def schedule_menu_reload(self) -> None:
        self.cancel_menu_reload()
        self.menu_reload_timer = GLib.timeout_add(MENU_RELOAD_DELAY * 1000, self.menu_reload)

    def menu_reload(self) -> bool:
        self.menu_reload_timer = 0
        log("menu_reload()")
        self.load_menu_data(True)
        return False

    def get_menu_icon(self, category_name: str, app_name: str) -> tuple[str, bytes]:
        menu_data = self.get_menu_data()
        if not menu_data:
            return "", b""
        category = menu_data.get(category_name)
        if not category:
            log("get_menu_icon: invalid menu category %r", category_name)
            return "", b""
        if not app_name:
            return category.get("IconType"), category.get("IconData")
        entries = category.get("Entries")
        if not entries:
            log("get_menu_icon: no entries for category %r", category_name)
            return "", b""
        # the entries are keyed by desktop file id, the html5 client uses the name:
        app = entries.get(app_name) or next((entry for entry in entries.values() if entry.get("Name") == app_name), None)
        if not app:
            log("get_menu_icon: no matching application for %r in category %r",
                app_name, category_name)
            return "", b""
        return app.get("IconType", ""), app.get("IconData", b"")

    def get_desktop_sessions(self, force_reload: bool = False, remove_icons: bool = False) -> dict[str, Any]:
        if force_reload or self.desktop_sessions is None:
            from xpra.platform.menu_helper import load_desktop_sessions  # pylint: disable=import-outside-toplevel
            self.desktop_sessions = load_desktop_sessions()
        desktop_sessions = self.desktop_sessions
        if remove_icons:
            desktop_sessions = noicondata(desktop_sessions)
        return desktop_sessions

    def get_desktop_menu_icon(self, sessionname: str) -> tuple[str, bytes]:
        desktop_sessions = self.get_desktop_sessions(False) or {}
        de = desktop_sessions.get(sessionname, {})
        return de.get("IconType", ""), de.get("IconData")

    def get_info(self, _proto) -> dict[str, Any]:
        return self.get_menu_data(remove_icons=True)


singleton: MenuProvider | None = None


def get_menu_provider() -> MenuProvider:
    global singleton
    if singleton is None:
        singleton = MenuProvider()
    assert singleton
    return singleton


def print_menu_data(data: dict[str, Any] | None) -> int:
    if not data:
        print("no menu data available")
        return 1
    from xpra.util.str_fn import print_nested_dict
    print_nested_dict(data)
    return 0


def run_applications_menu() -> int:
    return print_menu_data(MenuProvider().get_menu_data(remove_icons=True))


def run_sessions_menu() -> int:
    return print_menu_data(MenuProvider().get_desktop_sessions(remove_icons=True))
