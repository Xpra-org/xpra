# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

from typing import Any
from collections.abc import Callable
from threading import Lock
from time import monotonic
from urllib.parse import unquote

from xpra.net.http.common import http_response, http_status_request, json_response
from xpra.util.env import envint
from xpra.util.str_fn import Ellipsizer
from xpra.util.io import load_binary_file
from xpra.util.parsing import FALSE_OPTIONS
from xpra.net.common import HttpResponse
from xpra.platform.paths import get_icon_filename
from xpra.server.subsystem.stub import StubSubsystem
from xpra.log import Logger

log = Logger("http")
ICON_CONVERSION_TIMEOUT = 5
DISCOVERY_CACHE_TTL = envint("XPRA_HTTP_DISCOVERY_CACHE_TTL", 5)


def invalid_path(uri: str) -> HttpResponse:
    log(f"invalid request path {uri!r}")
    return 404, {}, b""


def http_icon_response(icon_type: str, icon_data: bytes, idle_add: Callable) -> HttpResponse:
    log("http_icon_response%s", (icon_type, Ellipsizer(icon_data)))
    if not icon_data:
        icon_filename = get_icon_filename("noicon.png")
        icon_data = load_binary_file(icon_filename)
        icon_type = "png"
        log("using fallback transparent icon")
    if icon_type == "svg" and icon_data:
        from xpra.codecs.icon_util import svg_to_png  # pylint: disable=import-outside-toplevel
        # call svg_to_png via the main thread,
        # and wait for it to complete via an Event:
        icon: list[tuple[bytes, str]] = [(icon_data, icon_type)]
        from threading import Event
        event = Event()

        def convert() -> None:
            if event.is_set():
                return
            try:
                icon[0] = svg_to_png("", icon_data, 48, 48), "png"
            finally:
                event.set()

        idle_add(convert)
        if event.wait(ICON_CONVERSION_TIMEOUT):
            icon_data, icon_type = icon[0]
        else:
            event.set()
            log.warn("Warning: timed out converting HTTP menu icon to PNG")
    if icon_type in ("png", "jpeg", "svg", "webp"):
        mime_type = "image/" + icon_type
    else:
        mime_type = "application/octet-stream"
    return http_response(icon_data, mime_type)


def _filter_display_dict(display_dict: dict[str, Any], *whitelist: str) -> dict[str, Any]:
    displays_info = {}
    for display, info in display_dict.items():
        displays_info[display] = {k: v for k, v in info.items() if k in whitelist}
    log("_filter_display_dict(%s)=%s", display_dict, displays_info)
    return displays_info


class _DiscoveryCache:
    def __init__(self):
        self._lock = Lock()
        self._expires = float("-inf")
        self._response: HttpResponse | None = None

    def get(self, discover: Callable[[], dict[str, Any]], *fields: str) -> HttpResponse:
        # Serialize refreshes so HTTP workers arriving together share one scan.
        with self._lock:
            if monotonic() >= self._expires:
                self._response = None
                try:
                    self._response = json_response(_filter_display_dict(discover(), *fields))
                finally:
                    # Briefly suppress retries after a failed scan as well.
                    self._expires = monotonic() + DISCOVERY_CACHE_TTL
            response = self._response
        if response is None:
            raise RuntimeError("HTTP discovery refresh failed")
        status, headers, body = response
        return status, headers.copy(), body


class HttpServer(StubSubsystem):
    """
    Mixin for servers that can handle http requests
    """
    __slots__ = ("scripts", "_displays_cache", "_sessions_cache")
    PREFIX = "http"

    def __init__(self, server=None):
        StubSubsystem.__init__(self, server)
        self.scripts = {}
        self._displays_cache = _DiscoveryCache()
        self._sessions_cache = _DiscoveryCache()

    def init(self, opts) -> None:
        http_scripts = opts.http_scripts
        if http_scripts.lower() in FALSE_OPTIONS:
            return
        script_options: dict[str, Callable[[str, bytes], HttpResponse]] = {
            "/Status": http_status_request,
            "/Info": self.http_info_request,
            "/Sessions": self.http_sessions_request,
            "/Displays": self.http_displays_request,
        }
        # menu data is owned by the MenuServer subsystem:
        menu = self.get_subsystem("menu")
        if menu and menu.provider:
            script_options |= {
                "/Menu": self.http_menu_request,
                "/MenuIcon": self.http_menu_icon_request,
                "/DesktopMenu": self.http_desktop_menu_request,
                "/DesktopMenuIcon": self.http_desktop_menu_icon_request,
            }
        if http_scripts.lower() in ("all", "*"):
            self.scripts = script_options
        else:
            for script in http_scripts.split(","):
                if not script.startswith("/"):
                    script = "/" + script
                handler = script_options.get(script)
                if not handler:
                    log.warn(f"Warning: unknown script {script!r}")
                else:
                    self.scripts[script] = handler
        log("init_http_scripts(%s)=%s", http_scripts, self.scripts)

    def cleanup(self) -> None:
        self.scripts = {}

    def get_info(self, _proto) -> dict[str, Any]:
        return {
            HttpServer.PREFIX: {"scripts": tuple(self.scripts.keys())},
        }

    def http_menu_request(self, _uri: str, _post_data: bytes) -> HttpResponse:
        menu = self.get_subsystem("menu").provider.get_menu_data(remove_icons=True)
        return json_response(menu or "not available")

    def http_desktop_menu_request(self, _uri: str, _post_data: bytes) -> HttpResponse:
        xsessions = self.get_subsystem("menu").provider.get_desktop_sessions(remove_icons=True)
        return json_response(xsessions or "not available")

    def http_menu_icon_request(self, uri: str, _post_data: bytes) -> HttpResponse:
        parts = unquote(uri).split("/MenuIcon/", 1)
        # ie: "/menu-icon/a/b" -> ['', 'a/b']
        if len(parts) < 2:
            return invalid_path(uri)
        path = parts[1].split("/")
        # ie: "a/b" -> ['a', 'b']
        category_name = path[0]
        if len(path) < 2:
            # only the category is present
            app_name = ""
        else:
            app_name = path[1]
        log("http_menu_icon_request: category_name=%s, app_name=%s", category_name, app_name)
        icon_type, icon_data = self.get_subsystem("menu").provider.get_menu_icon(category_name, app_name)
        return http_icon_response(icon_type, icon_data, self.idle_add)

    def http_desktop_menu_icon_request(self, uri: str, _post_data: bytes) -> HttpResponse:
        parts = unquote(uri).split("/DesktopMenuIcon/", 1)
        # ie: "/menu-icon/wmname" -> ['', 'sessionname']
        if len(parts) < 2:
            return invalid_path(uri)
        # in case the sessionname is followed by a slash:
        sessionname = parts[1].split("/")[0]
        log(f"http_desktop_menu_icon_request: {sessionname=}")
        icon_type, icon_data = self.get_subsystem("menu").provider.get_desktop_menu_icon(sessionname)
        return http_icon_response(icon_type, icon_data, self.idle_add)

    def http_displays_request(self, _uri: str, _post_data: bytes) -> HttpResponse:
        return self._displays_cache.get(self.server.get_displays, "state", "wmname", "xpra-server-mode")

    def http_sessions_request(self, _uri: str, _post_data: bytes) -> HttpResponse:
        return self._sessions_cache.get(self.server.get_xpra_sessions, "state", "username", "session-type", "session-name", "uuid")

    def http_info_request(self, _uri: str, _post_data: bytes) -> HttpResponse:
        return json_response(self.get_http_info())

    def get_http_info(self) -> dict[str, Any]:
        info = {
            "mode": self.server.session_type,
            "type": "Python",
            "uuid": self.get_subsystem("id").uuid,
        }
        if hasattr(self.server, "_server_sources"):
            info["clients"] = len(self.server._server_sources)
        return info
