# This file is part of Xpra.
# Copyright (C) 2011 Serviware (Arthur Huillet, <ahuillet@serviware.com>)
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import errno
import shlex
import socket
import signal
import threading
from weakref import WeakKeyDictionary
from time import sleep, time, monotonic
from types import FrameType
from typing import Any, NoReturn, TYPE_CHECKING
from collections.abc import Callable, Sequence, Iterable

from xpra.net.packet_type import INFO_RESPONSE, CONNECTION_CLOSE, CONNECTION_LOST, GIBBERISH, INVALID
from xpra.util.version import XPRA_VERSION, version_str, remote_compat_check
from xpra.exit_codes import ExitCode, ExitValue
from xpra.server import ServerExitMode
from xpra.server.glib_server import GLibServer
from xpra.util.parsing import TRUE_OPTIONS, FALSE_OPTIONS, parse_bool_or
from xpra.net.common import (
    is_connection_closing, is_connection_readonly, is_request_allowed, pretty_socket, has_websocket_handler,
    connection_close_info, HttpResponse, Packet,
    FULL_INFO, LOG_HELLO, BACKWARDS_COMPATIBLE, MIN_PROTOCOL_VERSION,
)
from xpra.net.constants import MAX_PACKET_SIZE, HTTP_UNSUPORTED, IP_SOCKTYPES, ConnectionMessage
from xpra.net.digest import get_caps as get_digest_caps
from xpra.net.socket_util import (
    PEEK_SIZE, PEEK_TIMEOUT_MS, SOCKET_PEEK_TIMEOUT_MS,
    setup_local_sockets, add_listen_socket, accept_connection, guess_packet_type,
    peek_connection, close_sockets, SocketListener, socket_fast_read,
    parse_bind_options, create_sockets, check_ssh_upgrades,
)
from xpra.net.bytestreams import (
    Connection, SocketConnection,
    set_socket_timeout, log_new_connection, SOCKET_TIMEOUT
)
if TYPE_CHECKING:
    # imported lazily at runtime (pulls in `ssl`); only needed here for type hints:
    from xpra.net.tls.connection import SSLSocketConnection
from xpra.net.net_util import get_network_caps, import_netifaces, get_all_ips
from xpra.net.protocol.factory import get_server_protocol_class
from xpra.net.protocol.socket_handler import SocketProtocol, INITIAL_DECOMPRESSED_SIZE
from xpra.net.compression import MAX_DECOMPRESSED_SIZE
from xpra.net.digest import get_salt, gendigest
from xpra.platform import set_name, threaded_server_init
from xpra.platform.paths import get_app_dir, get_system_conf_dirs, get_user_conf_dirs, get_xpra_command
from xpra.platform.dotxpra import DotXpra
from xpra.os_util import (
    force_quit, POSIX, WIN32, OSX,
    get_username_for_uid, getuid, gi_import,
)
from xpra.util.system import register_SIGUSR_signals, get_run_info, deadly_signal
from xpra.util.io import find_libexec_command
from xpra.util.background_worker import get_worker, quit_worker
from xpra.util.thread import start_thread, check_main_thread
from xpra.common import noop, noerr, stop_asyncio_loop
from xpra.util.objects import merge_dicts
from xpra.constants import DEFAULT_XDG_DATA_DIRS
from xpra.util.pysystem import dump_all_frames
from xpra.util.objects import typedict
from xpra.util.str_fn import csv, Ellipsizer, print_nested_dict, nicestr, strtobytes, hexstr
from xpra.util.env import envint, envbool, envfloat, first_time, restore_script_env
from xpra.log import Logger
from xpra.scripts.config import InitExit

# pylint: disable=import-outside-toplevel

GLib = gi_import("GLib")

log = Logger("server")
netlog = Logger("network")
ssllog = Logger("ssl")
httplog = Logger("http")
wslog = Logger("websocket")

main_thread = threading.current_thread()

MAX_CONCURRENT_CONNECTIONS = envint("XPRA_MAX_CONCURRENT_CONNECTIONS", 100)
# extra room for local (unix domain socket) connections, so network connections cannot lock them out:
MAX_CONCURRENT_LOCAL_CONNECTIONS = envint("XPRA_MAX_CONCURRENT_LOCAL_CONNECTIONS", 100)
SIMULATE_SERVER_HELLO_ERROR = envbool("XPRA_SIMULATE_SERVER_HELLO_ERROR", False)
SERVER_SOCKET_TIMEOUT = envfloat("XPRA_SERVER_SOCKET_TIMEOUT", 0.1)
UNAUTHENTICATED_HELLO_REQUESTS = tuple(
    x.strip() for x in
    os.environ.get("XPRA_UNAUTHENTICATED_HELLO_REQUESTS", "version,connect_test,id").split(",") if x.strip()
)

SYSCONFIG = envbool("XPRA_SYSCONFIG", FULL_INFO > 1)
SHOW_NETWORK_ADDRESSES = envbool("XPRA_SHOW_NETWORK_ADDRESSES", True)
INIT_THREAD_TIMEOUT = envint("XPRA_INIT_THREAD_TIMEOUT", 10)
HTTP_HTTPS_REDIRECT = envbool("XPRA_HTTP_HTTPS_REDIRECT", True)
SSL_PEEK = envbool("XPRA_SSL_PEEK", True)
VSOCK_MDNS = envbool("XPRA_VSOCK_MDNS", True)

ENV_BLOCKLIST = ("LS_COLORS", )


# class used to distinguish internal errors
# which should not be shown to the client,
# from useful messages we do want to pass on
class ClientException(Exception):
    pass


def force_close_connection(conn) -> None:
    try:
        conn.close()
    except OSError:
        netlog("close_connection()", exc_info=True)


def get_listen_families(sock, host: str) -> Sequence[int]:
    """
    the address families a wildcard listener accepts connections from:
    `0.0.0.0` is IPv4 only, `::` also accepts IPv4 unless the socket is IPv6 only
    """
    if host == "0.0.0.0":
        return (socket.AF_INET, )
    if host in ("::", "::/0"):
        if isinstance(sock, socket.socket) and sock.family == socket.AF_INET6:
            try:
                if sock.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY):
                    return (socket.AF_INET6, )
            except OSError:
                pass
            else:
                return (socket.AF_INET, socket.AF_INET6)
        if not socket.has_dualstack_ipv6():
            return (socket.AF_INET6, )
    return (socket.AF_INET, socket.AF_INET6)


def get_instance_subsystem_classes() -> tuple[type, ...]:
    """
    Subsystem classes for ServerCore. Each is instantiated and stored in
    `self.subsystems` keyed by `cls.PREFIX`.
    """
    from xpra.server.auth import AuthenticationManager
    from xpra.server.subsystem.platform import PlatformServer
    from xpra.server.subsystem.splash import SplashServer
    from xpra.server.subsystem.info import InfoServer
    from xpra.server.subsystem.control import ControlHandler
    from xpra.server.subsystem.daemon import DaemonServer
    from xpra.server.subsystem.id import IDServer
    from xpra.server.subsystem.sessionfiles import SessionFilesServer
    from xpra.server.subsystem.version import VersionServer
    from xpra.server.subsystem.process import ProcessServer
    from xpra.server import features
    classes: list[type] = []
    if features.landlock:
        # Confine before the remaining subsystems and listeners start.
        from xpra.server.subsystem.landlock import LandLock
        classes.append(LandLock)
    # IDServer must come before any subsystem that reads the server uuid.
    # SessionFilesServer must come before any subsystem that appends to
    # its `session_files` list during init().
    classes.extend((
        AuthenticationManager,
        PlatformServer,
        SplashServer,
        IDServer,
        SessionFilesServer,
        ProcessServer,
        DaemonServer,
        InfoServer,
        VersionServer,
    ))
    if features.control:
        classes.append(ControlHandler)
    if features.mdns:
        from xpra.server.subsystem.mdns import MdnsServer
        classes.append(MdnsServer)
    return tuple(classes)


INSTANCE_SUBSYSTEM_CLASSES = get_instance_subsystem_classes()
SIGNALS: dict[str, int] = {
    "init-thread-ended": 0,
    "running": 0,
    "client-exited": 0,
    "last-client-exited": 0,
    "new-ui-driver": 0,
    # (setting, value, source): `source` is `None` for the server wide settings
    "setting-changed": 3,
}


# noinspection PyMethodMayBeStatic
class ServerCore(GLibServer):
    """
        This is the simplest base class for servers.
        It only handles the connection layer:
        authentication and the initial handshake.
    """
    __signals__ = SIGNALS

    def __init__(self):
        log("ServerCore.__init__()")
        # `self.subsystems` (keyed by PREFIX) is declared by `PacketDispatcher.__init__`,
        # which also routes packets to it; it is populated by subclass __init__
        # methods (ServerBase, ProxyServer, ...) as they instantiate their
        # subsystem classes.
        self.hello_request_handlers: dict[str, Callable[[Any, typedict], bool]] = {
            "connect_test": self._handle_hello_request_connect_test,
        }
        GLibServer.__init__(self)
        # construct standalone instance-based subsystems and register them:
        for cls in INSTANCE_SUBSYSTEM_CLASSES:
            self.add_subsystem(cls)
        self.start_time = time()
        self.session_type: str = "unknown"
        self._closing: bool = False
        self._exit_mode = ServerExitMode.UNSET
        # networking bits:
        self.sockets: list[SocketListener] = []
        self.bind_options: dict[str, Any] = {}
        self._potential_protocols: list[SocketProtocol] = []
        # the connections being identified, wrapped or upgraded in their own thread,
        # (ie: tls handshakes, ssh handshakes and authentication), which have no protocol yet:
        self._connecting = 0
        self._connecting_lock = threading.Lock()
        self._ssl_attributes: dict = {}
        self._accept_timeout: int = SOCKET_TIMEOUT + 1
        self.ssl_mode: str = ""
        self.ssl_upgrade = False
        self.websocket_upgrade = has_websocket_handler()
        self.ssh_upgrade = False
        self.rdp_upgrade = False
        self.http = False
        self.http_origin = "auto"
        self._html: bool | None = False
        self._www_dir: str = ""
        self._http_headers_dirs: list[str] = []
        self.socket_verify_timer: WeakKeyDictionary[SocketProtocol, int] = WeakKeyDictionary()
        self._max_connections: int = MAX_CONCURRENT_CONNECTIONS
        self._socket_timeout: float = SERVER_SOCKET_TIMEOUT
        self._ws_timeout: float = 5.0
        self.dotxpra: DotXpra | None = None
        self.unix_socket_paths: list[str] = []
        self.touch_timer: int = 0
        self.session_name = ""

        # Features:
        self.readonly = False
        self.compression_level = 1

        self._default_packet_handlers: dict[str, Callable] = {}

    def init_subsystems(self) -> None:
        """
        Hook for server variants that register backend-specific subsystems after
        construction. Core subsystems are registered during __init__.
        """

    def add_subsystem(self, cls):
        instance = cls(self)
        self.subsystems[cls.PREFIX] = instance
        return instance

    def init(self, opts) -> None:
        log("ServerCore.init(%s)", opts)
        # This shared worker must predate every filtered thread.  Otherwise the
        # first add_work_item() from one of them would create a worker which
        # inherits that thread's seccomp policy.
        get_worker()
        self.session_name = str(opts.session_name)
        set_name("Xpra", self.session_name or "Xpra")
        self.unix_socket_paths = []
        self.dotxpra = DotXpra(opts.socket_dirs + opts.client_socket_dirs)
        self.compression_level = opts.compression_level
        self.readonly = opts.readonly
        self.http = opts.http
        self.http_origin = opts.http_origin
        self.websocket_upgrade = opts.websocket_upgrade
        self.ssh_upgrade = opts.ssh_upgrade
        self.rdp_upgrade = opts.rdp_upgrade
        if self.http:
            self.init_html_proxy(opts)
        self._dispatch_fire("init", opts)
        self.init_ssl(opts)

    def init_ssl(self, opts) -> None:
        self.ssl_mode = opts.ssl
        try:
            from xpra.net.tls.file import get_ssl_attributes
        except ImportError as e:
            ssllog("init_ssl(..) no ssl: %s", e)
            self.ssl_upgrade = False
            return
        self._ssl_attributes = get_ssl_attributes(opts, True)
        ssllog("init_ssl(..) ssl attributes=%s", self._ssl_attributes)
        self.ssl_upgrade = opts.ssl.lower() not in FALSE_OPTIONS and opts.ssl_upgrade is not False
        log("ssl-upgrade(%s, %s)=%s", opts.ssl, opts.ssl_upgrade, self.ssl_upgrade)

    def setup(self) -> None:
        # the `landlock` subsystem comes first, so its `setup` confines the server
        # after all the `early_setup` calls and before any other `setup`:
        self._dispatch_fire("early_setup")
        self._dispatch_fire("setup")
        self.start_listen_sockets()
        self.init_packet_handlers()
        self.add_core_control_commands()

    def add_core_control_commands(self) -> None:
        from xpra.net.control.common import parse_boolean_value
        self.args_control("readonly", "set global readonly state", min_args=1, max_args=1,
                          validation=[parse_boolean_value])
        self.args_control("client-readonly", "set readonly state for client(s)", min_args=2, max_args=2,
                          validation=[str, parse_boolean_value])

    def args_control(self, name: str, descr: str, **kwargs) -> None:
        control = self.subsystems.get("control")
        if not control:
            return
        run = getattr(self, "control_command_%s" % name.replace("-", "_"), noop)
        if run == noop:
            log.warn("Warning: control command %r not found on %s", name, self)
            return
        kwargs["run"] = run
        from xpra.net.control.common import add_args_control_command
        add_args_control_command(control, name, descr, **kwargs)

    def add_control_command(self, name: str, control) -> None:
        control_subsystem = self.subsystems.get("control")
        if control_subsystem:
            control_subsystem.add_control_command(name, control)

    ######################################################################
    # run / stop:
    def signal_quit(self, signum, _frame=None) -> None:
        # don't log from the signal handler, which can interrupt a log write: `clean_quit` logs the closing message
        self.install_signal_handlers(deadly_signal)
        GLib.idle_add(self.clean_quit)
        GLib.idle_add(sys.exit, 128 + signum)

    def clean_quit(self, exit_mode=ServerExitMode.NORMAL) -> None:
        log("clean_quit(%s)", exit_mode)
        if self._exit_mode == ServerExitMode.UNSET:
            self._exit_mode = exit_mode
        GLib.timeout_add(5000, self.force_quit)
        self.closing()
        self.cleanup()
        self.quit_worker()

    def force_quit(self, exit_code: ExitValue = ExitCode.FAILURE) -> NoReturn:
        log("force_quit()")
        force_quit(int(exit_code))

    def quit_worker(self) -> None:
        quit_worker(self.quit)

    def quit(self, exit_mode=ServerExitMode.NORMAL) -> None:
        log("quit(%s)", exit_mode)
        if self._exit_mode == ServerExitMode.UNSET:
            self._exit_mode = exit_mode
        self.closing()
        noerr(sys.stdout.flush)
        stop = self._exit_mode not in (ServerExitMode.EXIT, ServerExitMode.UPGRADE)
        self.late_cleanup(stop=stop)
        self.do_quit()
        log("quit(%s) do_quit done!", exit_mode)
        dump_all_frames()

    def closing(self) -> None:
        if not self._closing:
            self._closing = True
            self.log_closing_message()

    def log_closing_message(self) -> None:
        exiting = self._exit_mode in (ServerExitMode.EXIT, ServerExitMode.UPGRADE)
        log.info("%s server is %s", self.session_type, ["terminating", "exiting"][exiting])

    def install_signal_handlers(self, callback: Callable[[int], None]) -> None:
        def os_signal(signum: signal.Signals | int, _frame: FrameType | None = None) -> None:
            callback(signum)

        signal.signal(signal.SIGINT, os_signal)
        signal.signal(signal.SIGTERM, os_signal)
        register_SIGUSR_signals(GLib.idle_add)

    def threaded_init(self) -> None:
        log("threaded_init() servercore start")
        # platform specific init:
        threaded_server_init()
        self.emit("init-thread-ended")

    def get_child_env(self) -> dict[str, str]:
        # base child env: filtered os.environ with script-launcher overrides reverted.
        # `ServerBase.get_child_env` merges subsystem contributions on top of this.
        env = {k: v for k, v in os.environ.items() if k not in ENV_BLOCKLIST}
        if OSX:
            env = restore_script_env(env)
        env.update(self._dispatch_merge("get_child_env"))
        return env

    # --------------------------------------------------------------------
    # subsystem lookup and dispatch helpers
    # `self.subsystems` stores subsystem instances, keyed by PREFIX.
    # --------------------------------------------------------------------

    def get_subsystem(self, prefix: str):
        return self.subsystems.get(prefix)

    @property
    def _server_sources(self) -> dict:
        client_session = self.get_subsystem("client-session")
        return client_session.sources if client_session else {}

    @property
    def ui_driver(self):
        client_session = self.get_subsystem("client-session")
        return client_session.ui_driver if client_session else None

    def get_server_source(self, proto):
        if client_session := self.get_subsystem("client-session"):
            return client_session.get_server_source(proto)
        return None

    def is_readonly(self, proto=None) -> bool:
        if self.readonly:
            return True
        if not proto:
            return False
        if ss := self.get_server_source(proto):
            return bool(getattr(ss, "effective_readonly", lambda: False)())
        # `hello` requests don't have a source either, but their connection is still open:
        return is_connection_closing(proto)

    def get_sources_by_type(self, atype=object, exclude=None) -> Sequence:
        if client_session := self.get_subsystem("client-session"):
            return client_session.get_sources_by_type(atype, exclude)
        return ()

    def set_ui_driver(self, source) -> None:
        if client_session := self.get_subsystem("client-session"):
            client_session.set_ui_driver(source)

    def setting_changed(self, setting: str, value: Any) -> None:
        if settings := self.get_subsystem("setting"):
            settings.setting_changed(setting, value)

    def parse_hello(self, ss, caps: typedict) -> str | ConnectionMessage:
        if client_session := self.get_subsystem("client-session"):
            return client_session.dispatch_parse_hello(ss, caps)
        return ""

    def add_new_client(self, ss, caps: typedict) -> None:
        if client_session := self.get_subsystem("client-session"):
            client_session.dispatch_add_new_client(ss, caps)

    def send_initial_data(self, ss) -> None:
        if client_session := self.get_subsystem("client-session"):
            client_session.dispatch_send_initial_data(ss)

    def client_startup_complete(self, ss) -> None:
        if client_session := self.get_subsystem("client-session"):
            client_session.client_startup_complete(ss)

    def sanity_checks(self, proto, caps: typedict) -> bool:
        if client_session := self.get_subsystem("client-session"):
            return client_session.sanity_checks(proto, caps)
        return True

    def disconnect_all(self) -> None:
        if client_session := self.get_subsystem("client-session"):
            client_session.disconnect_all()

    def cleanup_source(self, source) -> None:
        if client_session := self.get_subsystem("client-session"):
            client_session.do_cleanup_source(source)

    def last_client_exited(self) -> None:
        if client_session := self.get_subsystem("client-session"):
            client_session.last_client_exited()

    def get_sources_info(self, proto, server_sources=()) -> dict[str, Any]:
        if client_session := self.get_subsystem("client-session"):
            return client_session.get_sources_info(proto, server_sources)
        return {}

    def _dispatch_fire(self, method: str, *args, reverse: bool = False) -> None:
        subs = list(self.subsystems.values())
        if reverse:
            subs.reverse()
        for sub in subs:
            fn = getattr(sub, method, None)
            if not callable(fn):
                log.warn("Warning: no %r callable on %s", method, sub)
                continue
            try:
                # noinspection calling-non-callable
                fn(*args)
            except InitExit:
                raise
            except Exception:
                log.warn(f"Error: in {sub}.{method}", exc_info=True)

    def _dispatch_merge(self, method: str, *args) -> dict:
        info: dict = {}
        for sub in self.subsystems.values():
            fn = getattr(sub, method, None)
            try:
                # noinspection calling-non-callable
                d = fn(*args)
                log("dispatch-merge: %s()=%s", fn, d)
            except InitExit:
                raise
            except Exception:
                log.warn(f"Error: in {sub}.{method}", exc_info=True)
                continue
            if d:
                merge_dicts(info, d)
        return info

    def _dispatch_first_truthy(self, method: str, *args):
        for sub in self.subsystems.values():
            fn = getattr(sub, method, None)
            if not callable(fn):
                continue
            # noinspection calling-non-callable
            r = fn(*args)
            if r:
                return r
        return None

    def cleanup(self) -> None:
        self._dispatch_fire("cleanup", reverse=True)
        self.cancel_touch_timer()
        self.cleanup_all_protocols()
        self.do_cleanup()
        self.cleanup_sockets()
        stop_asyncio_loop()
        netlog("cleanup() done for server core")

    def do_cleanup(self) -> None:
        # allow just a bit of time for the protocol packet flush
        sleep(0.1)

    def late_cleanup(self, stop=True) -> None:
        self._dispatch_fire("late_cleanup", stop, reverse=True)
        self.cleanup_all_protocols(force=True)
        self._potential_protocols = []
        from xpra.util.child_reaper import reaper_cleanup
        reaper_cleanup()

    def cleanup_sockets(self) -> None:
        sockets = self.sockets
        self.sockets = []
        close_sockets(sockets)

    def init_html_proxy(self, opts) -> None:
        httplog(f"init_html_proxy(..) options: html={opts.html!r}")
        www_dir = self.parse_html_option(opts)
        self.init_www_dir(www_dir)

    # noinspection PySimplifyBooleanCheck
    def parse_html_option(self, opts) -> str:
        # opts.html can contain a boolean, "auto" or the path to the webroot
        www_dir = ""
        html = opts.html or ""
        if html and os.path.isabs(html):
            www_dir = html
            self._html = True
        elif not html or (html.lower() in FALSE_OPTIONS or html.lower() in TRUE_OPTIONS or html.lower() == "auto"):
            self._html = parse_bool_or("html", html)
        else:
            # assume that the html option is a request to open a browser
            self._html = True
            # find a socket we can connect the browser to:
            for mode, bind in {
                "ws": opts.bind_ws,
                "wss": opts.bind_wss,
                "tcp": opts.bind_tcp,
                "ssl": opts.bind_ssl,
            }.items():
                if bind:  # ie: ["0.0.0.0:10000", "127.0.0.1:20000"]
                    from xpra.net.common import open_html_url
                    # open via timeout_add so that the server is running by then,
                    # plus a slight delay so that it can settle down:
                    GLib.timeout_add(1000, open_html_url, html, mode, bind[0])
                    break
            else:
                log.warn("Warning: cannot open html client in a browser")
                log.warn(" no compatible socket found")
        if self._html is not False:  # True or None (for "auto")
            if not (opts.bind_tcp or opts.bind_ws or opts.bind_wss or opts.bind or opts.bind_ssl):
                # we need a socket!
                if self._html:
                    # html was enabled, so log an error:
                    httplog.error("Error: cannot use the html server without a socket")
                self._html = False
        httplog("init_html_proxy(..) html=%s", self._html)
        if not has_websocket_handler():
            if self._html is None:  # auto mode
                httplog.info("html server unavailable, cannot find websocket module")
            elif self._html:
                httplog.error("Error: cannot import websocket connection handler:")
                httplog.error(" the html server will not be available")
            self._html = False
            self.websocket_upgrade = False
        return www_dir

    # noinspection simplify-boolean-check
    def init_www_dir(self, www_dir: str) -> None:
        # make sure we have the web root:
        from xpra.platform.paths import get_resources_dir
        if self._html is False:
            self._www_dir = ""
        elif www_dir:
            self._www_dir = str(www_dir)
        else:
            # this is the default value which will be shown in the warning if we don't find a valid one:
            self._www_dir = os.path.abspath(os.path.join(get_resources_dir(), "www"))
            www_dirs: list[tuple[str, ...]] = [
                (get_resources_dir(), "html5"),
                (get_resources_dir(), "www"),
                (get_app_dir(), "www"),
            ]
            if POSIX:
                xdg_data_dirs = os.environ.get("XDG_DATA_DIRS", DEFAULT_XDG_DATA_DIRS)
                for d in xdg_data_dirs.split(":"):
                    www_dirs.append((d, "www"))
                for d in ("/usr/share/xpra", "/usr/local/share/xpra"):
                    www_dirs.append((d, "www"))
                www_dirs.append(("/var/www/xpra/www", ))
            for parts in www_dirs:
                www_dir = os.path.abspath(os.path.join(*parts))
                if os.path.exists(www_dir):
                    self._www_dir = www_dir
                    httplog("found html5 client in '%s'", www_dir)
                    break
        if not os.path.exists(self._www_dir) and self._html is not False:
            httplog.error("Error: cannot find the html web root")
            httplog.error(f" {self._www_dir!r} does not exist")
            httplog.error(" install the `xpra-html5` package")
            httplog.error(" or turn off the builtin web server using `html=no`")
            self._www_dir = "/usr/share/xpra/www/"
            self._html = False
        if self._html is not False:
            httplog.info(f"serving html content from {self._www_dir!r}")
            self._http_headers_dirs = []
            for d in get_system_conf_dirs():
                self._http_headers_dirs.append(os.path.join(d, "http-headers"))
            if not POSIX or getuid() > 0:
                for d in get_user_conf_dirs():
                    self._http_headers_dirs.append(os.path.join(d, "http-headers"))
            self._http_headers_dirs.append(os.path.abspath(os.path.join(self._www_dir, "../http-headers")))
            self._html = True

    def print_run_info(self) -> None:
        for run_info in get_run_info(f"{self.session_type} server"):
            log.info(run_info)

    def notify_new_user(self, ss) -> None:
        if notification := self.get_subsystem("notification"):
            notification.notify_new_user(ss)

    # #####################################################################
    # sockets / connections / packets:
    def parse_socket_options(self, opts) -> None:
        from xpra.scripts.main import validate_encryption
        validate_encryption(opts)
        opts.ssh_upgrade = check_ssh_upgrades(opts.ssh_upgrade)
        if opts.mode not in ("shadow", "desktop", "monitor"):
            opts.rfb_upgrade = 0
            if opts.bind_rfb:
                log.warn(f"Warning: bind-rfb sockets cannot be used with {opts.mode!r} mode")
                opts.bind_rfb = ()
            if opts.bind_rdp:
                log.warn(f"Warning: bind-rdp sockets cannot be used with {opts.mode!r} mode")
                opts.bind_rdp = ()

        self.bind_options = parse_bind_options(opts)

    def init_sockets(self, retry: int = 0) -> None:
        sockets = create_sockets(self.bind_options, retry=retry, sd_listen=POSIX and not OSX)
        self.sockets += sockets

    def init_local_sockets(self, opts, display_name: str, clobber: bool, cwd: str = "") -> None:
        uid = int(opts.uid)
        gid = int(opts.gid)
        username = get_username_for_uid(uid)
        session_dir = os.environ.get("XPRA_SESSION_DIR", "")
        netlog(f"init_local_sockets(.., {clobber}) {uid=}, {gid=}, {username=!r}, {session_dir=!r}")
        # setup unix domain socket:
        local_sockets = setup_local_sockets(
            opts.bind,  # noqa: F821
            opts.socket_dirs, session_dir,  # noqa: F821
            display_name, clobber,  # noqa: F821
            opts.mmap_group, opts.socket_permissions,  # noqa: F821
            username, uid, gid)
        netlog(f"done setting up local sockets: {local_sockets}")
        self.sockets += local_sockets

        # all unix domain sockets:
        ud_paths = [sock.address for sock in local_sockets if sock.socktype in ("socket", "named-pipe")]
        if ud_paths:
            os.environ["XPRA_SERVER_SOCKET"] = ud_paths[0]
            if opts.forward_xdg_open:
                xdg_open = find_libexec_command("xdg-open")
                if xdg_open:
                    libexec_dir = os.path.dirname(xdg_open)
                    os.environ["PATH"] = libexec_dir + os.pathsep + os.environ.get("PATH", "")
                    # `xdg-open` must use the same xpra as this server, from any directory:
                    command = [os.path.join(cwd or os.getcwd(), x) if sys.argv and x == sys.argv[0] else x
                               for x in get_xpra_command()]
                    os.environ["XPRA_SERVER_COMMAND"] = shlex.join(command)
        else:
            log.warn("Warning: no local server sockets,")
            if opts.forward_xdg_open:
                log.warn(" forward-xdg-open cannot be enabled")
            log.warn(" non-embedded ssh connections will not be available")

    def can_upgrade(self, socktype: str, tosocktype: str, options: dict[str, str]) -> bool:
        to_option_str = options.get(tosocktype, "")
        to_option = to_option_str.lower() in TRUE_OPTIONS
        netlog(f"can_upgrade%s {to_option_str=}, {to_option}", (socktype, tosocktype, options))
        if tosocktype in ("ws", "wss") and not has_websocket_handler():
            return False
        if tosocktype == "rfb":
            # only available with the RFBServer subsystem
            rfb = self.get_subsystem("rfb")
            return rfb is not None and rfb._rfb_upgrade > 0
        if tosocktype == "rdp":
            return self.rdp_upgrade
        if socktype in ("tcp", "socket", "vsock", "named-pipe"):
            if tosocktype == "ssl":
                if to_option_str:
                    return to_option
                return self.ssl_upgrade
            if tosocktype == "ws":
                if to_option_str:
                    return to_option
                return self.websocket_upgrade
            if tosocktype == "wss":
                if to_option_str:
                    return to_option
                return self.websocket_upgrade and self.ssl_upgrade
        if socktype == "ws" and tosocktype == "wss":
            if to_option_str:
                return to_option
            return self.ssl_upgrade
        if socktype == "ssl" and tosocktype == "wss":
            if to_option_str:
                return to_option
            return self.websocket_upgrade
        if tosocktype == "ssh":
            if to_option_str:
                return to_option
            return self.ssh_upgrade
        return False

    @staticmethod
    def get_vsock_endpoint(address) -> tuple:
        cid, port = address[0], address[1]
        try:
            from xpra.net.vsock.vsock import CID_ANY, CID_TYPES, get_local_cid  # pylint: disable=no-name-in-module
        except ImportError:
            return cid, port
        if cid == CID_ANY:
            local_cid = get_local_cid()
            if local_cid >= 0:
                cid = local_cid
        return CID_TYPES.get(cid, cid), port

    def start_listen_sockets(self) -> None:
        # All right, we're ready to accept customers:
        netlog("start_listen_sockets() sockets=%s", self.sockets)
        for listener in self.sockets:
            netlog(" add_listen_socket: %s", listener)
            GLib.idle_add(self.add_listen_socket, listener)
            address = listener.address
            socktype = listener.socktype
            if socktype in IP_SOCKTYPES and isinstance(address, (tuple, list)) and len(address) >= 2:
                host, port = address[0], address[1]
                log.info("listening on %s at %s:%s", socktype, host or "*", port)
                if host in ("", "*", "0.0.0.0", "::", "::/0"):
                    # wildcard address: show every interface address it resolved to
                    for ip in get_all_ips(get_listen_families(listener.socket, host)):
                        log.info("  %s://%s:%s", socktype, ip, port)
            if socktype == "vsock" and isinstance(address, (tuple, list)) and len(address) >= 2:
                cid, port = self.get_vsock_endpoint(address)
                log.info("listening on %s at %s:%s", socktype, cid, port)
                log.info("  %s://%s:%s", socktype, cid, port)
                if VSOCK_MDNS and (mdns := self.get_subsystem("mdns")):
                    mdns.extra_info["vsock"] = f"{cid}:{port}"
            if socktype == "socket" and address:
                if address.startswith("@"):
                    # abstract sockets can't be 'touch'ed
                    continue
                path = os.path.abspath(address)
                self.unix_socket_paths.append(path)
                netlog("added unix socket path: %s", path)
        if self.unix_socket_paths:
            self.touch_sockets()
            self.touch_timer = GLib.timeout_add(60 * 1000, self.touch_sockets)

    def cancel_touch_timer(self) -> None:
        if tt := self.touch_timer:
            self.touch_timer = 0
            GLib.source_remove(tt)

    def touch_sockets(self) -> bool:
        netlog("touch_sockets() unix socket paths=%s", self.unix_socket_paths)
        for sockpath in self.unix_socket_paths:
            if sockpath.startswith("@"):
                continue
            if not os.path.exists(sockpath):
                if first_time(f"missing-socket-{sockpath}"):
                    log.warn("Warning: the unix domain socket cannot be found:")
                    log.warn(" '%s'", sockpath)
                    log.warn(" was it deleted by mistake?")
                continue
            try:
                os.utime(sockpath, None)
            except OSError as e:
                if first_time(f"touch-{sockpath}"):
                    netlog.warn(f"Warning: unable to set modified time on {sockpath!r}: {e}")
                netlog("touch_sockets() error on %s", sockpath, exc_info=True)
        return True

    def init_packet_handlers(self) -> None:
        self._default_packet_handlers = {
            "hello": self._process_hello,
            "connection-close": self._process_connection_close,
            "ssl-upgrade": self._process_ssl_upgrade,
            CONNECTION_LOST: self._process_connection_lost,
            GIBBERISH: self._process_gibberish,
            INVALID: self._process_invalid,
        }
        self.add_legacy_alias("disconnect", "connection-close")
        netlog("initializing packet handlers for %s", list(self.subsystems))
        self._dispatch_fire("init_packet_handlers")

    def cleanup_all_protocols(self, reason: str | ConnectionMessage = "", force=False) -> None:
        protocols = self.get_all_protocols()
        self.cleanup_protocols(protocols, reason=reason, force=force)

    def get_all_protocols(self) -> Sequence[SocketProtocol]:
        protocols = list(self._potential_protocols)
        if client_session := self.get_subsystem("client-session"):
            protocols += list(client_session.sources)
        return tuple(protocols)

    def cleanup_protocols(self, protocols, reason: str | ConnectionMessage = "", force=False) -> None:
        if not reason:
            reason = {
                ServerExitMode.EXIT: ConnectionMessage.SERVER_EXIT,
                ServerExitMode.UPGRADE: ConnectionMessage.SERVER_UPGRADE,
            }.get(self._exit_mode, ConnectionMessage.SERVER_SHUTDOWN)
        netlog("cleanup_protocols(%s, %s, %s)", protocols, reason, force)
        for protocol in protocols:
            if force:
                self.force_disconnect(protocol)
            else:
                self.disconnect_protocol(protocol, reason)

    def add_listen_socket(self, listener: SocketListener) -> None:
        netlog("add_listen_socket(%s)", listener)
        add_listen_socket(listener, self, self._new_connection)

    def too_many_connections(self, socktype: str) -> bool:
        """
            Limit the number of concurrent connections,
            including the ones that are still being handled in their own thread.
            `_new_connection` calls this with `_connecting_lock` held,
            the QUIC listener calls it from the asyncio thread for each new stream.
        """
        count = len(self._potential_protocols) + self._connecting
        limit = self._max_connections
        if socktype == "socket":
            limit += MAX_CONCURRENT_LOCAL_CONNECTIONS
        if count < limit:
            return False
        netlog.error("Error: too many connections (%i)", count)
        return True

    def _new_connection(self, listener: SocketListener) -> bool:
        """
            Accept the new connection,
            verify that there aren't too many,
            start a thread to dispatch it to the correct handler.
        """
        log("_new_connection(%s)", listener)
        if self._closing:
            netlog("ignoring new connection during shutdown")
            return False
        socktype = listener.socktype
        if socktype == "named-pipe":
            from xpra.platform.win32.namedpipes.connection import NamedPipeConnection, log_new_pipe_connection
            handle = listener.socket.pending_handle
            conn: Connection = NamedPipeConnection(listener.socket.pipe_name, handle, listener.options,
                                                   server_side=True)
            log_new_pipe_connection(conn, conn.target)
            self.make_protocol(socktype, conn, listener.options)
            return True

        conn = accept_connection(listener, self._socket_timeout)
        if conn is None:
            return True
        with self._connecting_lock:
            if self.too_many_connections(socktype):
                netlog.error(" ignoring new one: %s", conn.endpoint)
                force_close_connection(conn)
                return True
            self._connecting += 1
        # from here on, we run in a thread, so we can poll (peek does)
        try:
            start_thread(self.handle_new_connection, f"new-{socktype}-connection", True,
                         args=(listener, conn))
        except Exception:
            self.connection_handled()
            raise
        return True

    def connection_handled(self) -> None:
        with self._connecting_lock:
            self._connecting -= 1

    def new_conn_err(self, conn, sock, socktype: str, address, packet_type: str, msg="") -> None:
        # not an xpra client
        netlog("new_conn_err", exc_info=True)
        log_fn = netlog.debug if packet_type == "http" else netlog.error
        log_fn("Error: %s connection failed:", socktype)
        if conn.remote:
            log_fn(" packet from %s", pretty_socket(conn.remote))
        if address:
            log_fn(" received on %s", pretty_socket(address))
        if packet_type:
            log_fn(" this packet looks like a %r packet", packet_type)
        else:
            log_fn(" invalid packet format, not an xpra client?")
        if msg:
            log_fn(" %s", msg)

        if packet_type == "xpra":
            # try xpra packet format:
            from xpra.net.packet_encoding import pack_one_packet
            packet_data = pack_one_packet((CONNECTION_CLOSE, "invalid protocol for this port"))
        elif packet_type == "http":
            # HTTP 400 error:
            packet_data = HTTP_UNSUPORTED
        else:
            packet_data = b"disconnect: connection setup failed"
            if msg:
                packet_data += b", %s?" % strtobytes(msg)
            packet_data += b"\n"
        try:
            # default to plain text:
            sock.settimeout(1)
            conn.write(packet_data)
        except IOError as e:
            netlog("error sending %r: %s", packet_data, e)
        GLib.timeout_add(500, force_close_connection, conn)

    def peek_connection(self, conn) -> bytes:
        timeout = PEEK_TIMEOUT_MS
        if conn.socktype == "rfb":
            # rfb does not send any data, waits for a server packet
            # so don't bother waiting for something that should never come:
            timeout = 0
        elif conn.socktype == "socket":
            timeout = SOCKET_PEEK_TIMEOUT_MS
        peek_data = b""
        if timeout > 0:
            peek_data = peek_connection(conn, timeout)
        return peek_data

    def guess_packet_type(self, peek_data: bytes):
        if peek_data:
            line1 = peek_data.split(b"\n")[0]
            netlog("socket peek hex=%s", hexstr(peek_data[:128]))
            netlog("socket peek line1=%s", Ellipsizer(line1))
        packet_type = guess_packet_type(peek_data)
        netlog("guess_packet_type(..)=%s", packet_type)
        return packet_type

    def handle_new_connection(self, listener: SocketListener, conn) -> None:
        try:
            self.do_handle_new_connection(listener, conn)
        except InitExit as e:
            netlog("handle_new_connection(%s, %s) failed: %s", listener, conn, e, exc_info=True)
            force_close_connection(conn)
        except ValueError as e:
            sock = conn._socket
            self.new_conn_err(conn, sock, conn.socktype, conn.remote, "", str(e))
        except OSError as e:
            netlog("handle_new_connection(%s, %s) socket wrapping failed", listener, conn, exc_info=True)
            sock = conn._socket
            self.new_conn_err(conn, sock, conn.socktype, conn.remote, "", str(e))
        finally:
            self.connection_handled()

    def do_handle_new_connection(self, listener: SocketListener, conn) -> None:
        """
            Use peek to decide what sort of connection this is,
            and start the appropriate handler for it.
        """
        # the listener's options are shared by all its connections:
        socket_options = conn.options
        sock = conn._socket
        address = conn.remote
        socktype = conn.socktype
        peername = conn.endpoint

        sockname = sock.getsockname()
        target = peername or sockname
        sock.settimeout(self._socket_timeout)

        netlog("handle_new_connection%s sockname=%s, target=%s", (listener, conn), sockname, target)
        # peek so we can detect invalid clients early,
        # or handle non-xpra / wrapped traffic:
        peek_data = self.peek_connection(conn)
        netlog("socket peek=%s", Ellipsizer(peek_data, limit=512))
        packet_type = self.guess_packet_type(peek_data)

        def can_upgrade_to(to_socktype: str) -> bool:
            return self.can_upgrade(socktype, to_socktype, socket_options)

        def conn_err(msg: str) -> tuple[bool, Any, bytes]:
            self.new_conn_err(conn, conn._socket, socktype, address, packet_type, msg)
            return False, None, b""

        if socktype in ("ssl", "wss"):
            # verify that this isn't plain HTTP / xpra:
            if packet_type not in ("ssl", ""):
                conn_err(f"packet is {packet_type!r} and not ssl")
                return
            # always start by wrapping with SSL:
            ssl_conn = self.ssl_wrap(conn, socket_options)
            if not ssl_conn:
                return
            # complete the TLS handshake on the connection-handler thread
            # before peeking or handing off: the lazy handshake inside recv()
            # would otherwise eat into the peek timeout budget (and with
            # TLS 1.3 can race with post-handshake writes like NewSessionTickets
            # and block the read thread):
            self.ssl_handshake(ssl_conn)
            http = socktype == "wss"
            can_peek = SSL_PEEK and (self.ssl_mode.lower() in TRUE_OPTIONS or self.ssl_mode == "auto")
            if can_peek and socktype == "ssl" and can_upgrade_to("wss"):
                # look for HTTPS request to handle:
                line1 = peek_data.split(b"\n")[0]
                if line1.find(b"HTTP/") > 0 or peek_data.find(b"\x08http/") > 0:
                    http = True
                else:
                    ssl_conn.enable_peek()
                    peek_data = peek_connection(ssl_conn)
                    line1 = peek_data.split(b"\n")[0]
                    http = line1.find(b"HTTP/") > 0
                    netlog("looking for 'HTTP' in %r: %s", line1, http)
            if http:
                if not self.http:
                    conn_err("the builtin http server is not enabled")
                    return
                self.start_http_socket(socktype, ssl_conn, socket_options, True, peek_data)
                return
            ssl_conn._socket.settimeout(self._socket_timeout)
            log_new_connection(ssl_conn, address)
            self.make_protocol(socktype, ssl_conn, socket_options)
            return

        if socktype == "ws":
            self.handle_ws_socket(conn, socket_options, peek_data)
            return

        if socktype == "rfb":
            self.handle_rfb_connection(conn)
            return

        if socktype == "rdp":
            self.handle_rdp_connection(conn)
            return

        if socktype == "ssh":
            conn = self.handle_ssh_connection(conn, socket_options)
            if not conn:
                return
            peek_data, packet_type = b"", ""

        if socktype in ("tcp", "socket", "named-pipe") and peek_data:
            # see if the packet data is actually xpra or something else
            # that we need to handle via a SSL wrapper or the websocket adapter:
            cont, conn, peek_data = self.may_wrap_socket(conn, socktype, address, socket_options, peek_data)
            netlog("may_wrap_socket(..)=(%s, %s, %r)", cont, conn, Ellipsizer(peek_data))
            if not cont:
                return
            packet_type = guess_packet_type(peek_data)

        pre_read = []
        if socktype == "socket" and not peek_data:
            # try to read from this socket,
            # so short-lived probes don't go through the whole protocol instantiation
            pre = socket_fast_read(conn)
            if pre is None:
                # still connected, just nothing to read yet:
                # clients can take a while to send their `hello` packet
                # (see `socket_fast_read`), so carry on without a pre-read
                netlog("%s connection has not sent anything yet", socktype)
            elif not pre:
                netlog("closing %s connection: no data", socktype)
                force_close_connection(conn)
                return
            else:
                pre_read.append(pre)
                packet_type = guess_packet_type(pre)

        if packet_type not in ("xpra", ""):
            conn_err("packet type is not xpra")
            return

        # get the new socket object as we may have wrapped it with ssl:
        sock = getattr(conn, "_socket", sock)
        sock.settimeout(self._socket_timeout)
        log_new_connection(conn, address)
        proto = self.make_protocol(socktype, conn, socket_options, pre_read=pre_read)
        rfb = self.subsystems.get("rfb")
        rfb_upgrade = getattr(rfb, "_rfb_upgrade", 0)
        if socktype == "tcp" and not peek_data and rfb_upgrade > 0:
            t = GLib.timeout_add(rfb_upgrade * 1000, rfb.try_upgrade_to_rfb, proto)
            rfb.socket_rfb_upgrade_timer[proto] = t

    def ssl_wrap(self, conn, socket_options: dict[str, Any]) -> "SSLSocketConnection | None":
        from xpra.net.tls.connection import SSLSocketConnection
        sock = conn._socket
        socktype = conn.socktype
        ssl_sock = self._ssl_wrap_socket(socktype, sock, socket_options)
        ssllog("ssl wrapped socket(%s)=%s", sock, ssl_sock)
        if ssl_sock is None:
            return None
        address = conn.remote
        peername = conn.endpoint
        sockname = ssl_sock.getsockname()
        target = peername or sockname
        ssl_conn = SSLSocketConnection(ssl_sock, sockname, address, target, socktype, socket_options=socket_options)
        ssllog("ssl_wrap(%s, %s)=%s", conn, socket_options, ssl_conn)
        return ssl_conn

    @staticmethod
    def ssl_handshake(ssl_conn) -> None:
        from xpra.net.tls.socket import ssl_handshake
        try:
            ssl_handshake(ssl_conn._socket)
        except BaseException:
            # the original socket has been detached by the ssl wrapper,
            # so closing the original connection would not close anything:
            force_close_connection(ssl_conn)
            raise

    def get_ssl_socket_options(self, socket_options: dict) -> dict[str, Any]:
        ssllog(f"get_ssl_socket_options({socket_options})")
        kwargs = {k.replace("-", "_"): v for k, v in self._ssl_attributes.items()}
        for k, v in socket_options.items():
            # options use '-' but attributes and parameters use '_':
            k = k.replace("-", "_")
            if k in ("ssl_mode", "ssl_upgrade"):
                # these options are handled by the server:
                continue
            if k.startswith("ssl_"):
                k = k[4:]
                kwargs[k] = v
        ssllog(f"get_ssl_socket_options({socket_options})={kwargs}")
        return kwargs

    def _ssl_wrap_socket(self, socktype: str, sock, socket_options):
        ssllog("ssl_wrap_socket(%s, %s, %s)", socktype, sock, socket_options)
        kwargs = self.get_ssl_socket_options(socket_options)
        try:
            from xpra.net.tls.socket import ssl_wrap_socket
            ssl_sock = ssl_wrap_socket(sock, **kwargs)
            ssllog("_ssl_wrap_socket(%s, %s)=%s", sock, kwargs, ssl_sock)
            if ssl_sock is None:
                # None means EOF! (we don't want to import ssl bits here)
                ssllog("ignoring SSL EOF error")
            return ssl_sock
        except Exception as e:
            ssllog("SSL error", exc_info=True)
            ssl_paths = [socket_options.get(x, kwargs.get(x)) for x in ("ssl-cert", "ssl-key")]
            cpaths = csv(f"{x!r}" for x in ssl_paths if x)
            log_fn = log.error if first_time(f"ssl-wrap-{socktype}-{socket_options}") else log.debug
            log_fn("Error: failed to create SSL socket")
            log_fn(" from %s socket: %s", socktype, sock)
            if not cpaths:
                log_fn(" no certificate paths specified")
            else:
                log_fn(" check your certificate paths: %s", cpaths)
            log_fn(" %s", e)
            noerr(sock.close)
            return None

    def handle_ws_socket(self, conn, socket_options: dict[str, Any], peek_data: bytes) -> None:
        packet_type = self.guess_packet_type(peek_data)
        is_ssl = False
        if peek_data:
            if packet_type == "ssl" and self.can_upgrade(conn.socktype, "wss", socket_options):
                ssllog("ws socket receiving ssl, upgrading to wss")
                conn = self.ssl_wrap(conn, socket_options)
                if conn is None:
                    return
                # complete the handshake here, with the ssl handshake timeout,
                # rather than lazily in the http handler's first `recv()` using the much shorter `_ws_timeout`:
                self.ssl_handshake(conn)
                # the peeked bytes are the encrypted ClientHello, not the http request:
                peek_data = b""
                is_ssl = True
            elif packet_type not in (None, "http"):
                raise ValueError(f"packet type is {packet_type!r} and not http")
        self.start_http_socket(conn.socktype, conn, socket_options, is_ssl, peek_data)

    def handle_ssh_connection(self, conn, socket_options: dict[str, Any]):
        from xpra.server.ssh import make_ssh_server_connection, log as sshlog
        socktype = conn.socktype_wrapped
        auth_module = self.get_subsystem("auth")
        auth_classes = auth_module.auth_classes if auth_module else {}
        # the `auth` option of the socket takes precedence, see `make_authenticators`:
        none_auth = not (socket_options.get("auth") or auth_classes.get(socktype))
        sshlog("handle_ssh_connection(%s, %s) socktype wrapped=%s", conn, socket_options, socktype)

        def ssh_password_authenticate(username, password) -> bool:
            if not POSIX or getuid() != 0:
                import getpass
                sysusername = getpass.getuser()
                if sysusername != username:
                    sshlog.warn("Warning: ssh password authentication failed,")
                    sshlog.warn(" username does not match:")
                    sshlog.warn(" expected '%s', got '%s'", sysusername, username)
                    return False
            if not auth_module:
                return False
            auth_modules = auth_module.make_authenticators(socktype, {"username": username}, conn)
            sshlog("ssh_password_authenticate auth_modules(%s, %s)=%s", username, "*" * len(password), auth_modules)
            for auth in auth_modules:
                # mimic a client challenge:
                digests = ("xor", )
                try:
                    salt, digest = auth.get_challenge(digests)
                    salt_digest = auth.choose_salt_digest(digests)
                    if digest != "xor":
                        raise ValueError(f"unexpected digest {digest}")
                    if salt_digest != "xor":
                        raise ValueError(f"unexpected salt digest {salt_digest}")
                except ValueError as e:
                    sshlog("authentication with %s", auth, exc_info=True)
                    sshlog.warn("Warning: ssh transport cannot use %r authentication:", auth)
                    sshlog.warn(" %s", e)
                    return False
                else:
                    client_salt = get_salt(len(salt))
                    combined_salt = gendigest("xor", client_salt, salt)
                    xored_password = gendigest("xor", password, combined_salt)
                    r = auth.authenticate(typedict({
                        "challenge_response": xored_password,
                        "challenge_client_salt": client_salt,
                    }))
                    sshlog("%s.authenticate(..)=%s", auth, r)
                    if not r:
                        return False
            return True

        display = self.get_subsystem("display")
        display_name = display.get_display_name() if display else os.environ.get("DISPLAY", "")

        ssh_conn = make_ssh_server_connection(
            conn, socket_options,
            none_auth=none_auth,
            password_auth=ssh_password_authenticate,
            display_name=display_name,
        )
        if ssh_conn:
            ssh_conn.socktype_wrapped = socktype
        return ssh_conn

    def cancel_upgrade_to_rfb_timer(self, protocol) -> None:
        if rfb := self.subsystems.get("rfb"):
            rfb.cancel_upgrade_to_rfb_timer(protocol)

    def make_protocol(self, socktype: str, conn, socket_options, protocol_class=SocketProtocol, pre_read=()):
        """ create a new xpra Protocol instance and start it """
        log("make_protocol%s", (socktype, conn, socket_options, protocol_class, pre_read))

        def xpra_protocol_class(conn):
            """ adds xpra protocol tweaks after creating the instance """
            protocol = protocol_class(conn, self.process_packet)
            protocol.large_packets.append(INFO_RESPONSE)
            # restrictions lifted once the `hello` has been accepted, see `ServerCore.call_hello_oked`:
            protocol.max_decompressed_size = INITIAL_DECOMPRESSED_SIZE
            # uncompressed packets must fit in the same limit:
            protocol.max_packet_size = min(protocol.max_packet_size, INITIAL_DECOMPRESSED_SIZE)
            protocol.allow_raw_chunks = False
            return protocol

        return self.do_make_protocol(socktype, conn, socket_options, xpra_protocol_class, pre_read)

    def do_make_protocol(self, socktype: str, conn, socket_options: dict[str, Any], protocol_class,
                         pre_read: Iterable[bytes] = ()) -> SocketProtocol:
        """ create a new Protocol instance and start it """
        netlog("make_protocol%s", (socktype, conn, socket_options, protocol_class, pre_read))
        socktype = socktype.lower()
        protocol = protocol_class(conn)
        protocol._pre_read = list(pre_read)
        protocol.socket_type = socktype
        self._potential_protocols.append(protocol)
        protocol.authenticators = ()
        protocol.invalid_header = self.invalid_header
        if enc := self.subsystems.get("encryption"):
            enc.parse_encryption(protocol, socket_options)
        netlog(f"starting {socktype} protocol")
        protocol.start()
        self.schedule_verify_connection_accepted(protocol, self._accept_timeout)
        return protocol

    def may_wrap_socket(self, conn, socktype: str, address, socket_options: dict, peek_data=b"") \
            -> tuple[bool, Any, bytes]:
        """
            Returns:
            * a flag indicating if we should continue processing this connection
            *  (False for webosocket and tcp proxies as they take over the socket)
            * the connection object (which may now be wrapped, ie: for ssl)
            * new peek data (which may now be empty),
        """
        if not peek_data:
            netlog("may_wrap_socket: no data, not wrapping")
            return True, conn, peek_data
        line1 = peek_data.split(b"\n")[0]
        packet_type = self.guess_packet_type(peek_data)
        if packet_type == "xpra":
            netlog("may_wrap_socket: xpra protocol header '%s', not wrapping", peek_data[0])
            # xpra packet header, no need to wrap this connection
            return True, conn, peek_data
        frominfo = pretty_socket(conn.remote)
        netlog("may_wrap_socket(..) peek_data=%s from %s", Ellipsizer(peek_data), frominfo)
        netlog("may_wrap_socket(..) peek_data got %i bytes", len(peek_data))
        netlog("may_wrap_socket(..) packet_type=%s", packet_type)

        def can_upgrade_to(to_socktype: str) -> bool:
            return self.can_upgrade(socktype, to_socktype, socket_options)

        def conn_err(msg: str) -> tuple[bool, Any, bytes]:
            self.new_conn_err(conn, conn._socket, socktype, address, packet_type, msg)
            return False, None, b""

        if packet_type == "ssh":
            if not can_upgrade_to("ssh"):
                conn_err("ssh upgrades are not enabled")
                return False, None, b""
            conn = self.handle_ssh_connection(conn, socket_options)
            return conn is not None, conn, b""
        if packet_type == "ssl":
            ssl_peek_data = peek_data
            sock, sockname, address, endpoint = conn._socket, conn.local, conn.remote, conn.endpoint
            sock = self._ssl_wrap_socket(socktype, sock, socket_options)
            if sock is None:
                return False, None, b""
            from xpra.net.tls.connection import SSLSocketConnection
            conn = SSLSocketConnection(sock, sockname, address, endpoint, "ssl", socket_options=socket_options)
            conn.socktype_wrapped = socktype
            self.ssl_handshake(conn)
            # Clear the pre-upgrade encrypted peek data: after wrapping, only
            # decrypted bytes peeked from `conn` may be passed on.
            peek_data = b""
            http = False
            ssl_mode = (socket_options.get("ssl-mode", "") or self.ssl_mode).lower()
            if ssl_mode == "tcp":
                http = False
            elif ssl_mode == "www":
                http = True
            elif ssl_mode == "auto" or ssl_mode in TRUE_OPTIONS and can_upgrade_to("wss"):
                # use the header to guess:
                if line1.find(b"HTTP/") > 0 or ssl_peek_data.find(b"\x08http/1.1") > 0:
                    http = True
                else:
                    conn.enable_peek()
                    peek_data = peek_connection(conn)
                    line1 = peek_data.split(b"\n")[0]
                    http = line1.find(b"HTTP/") > 0
            ssllog("may_wrap_socket SSL: %s, ssl mode=%s, http=%s", conn, ssl_mode, http)
            to_socktype = "wss" if http else "ssl"
            if not can_upgrade_to(to_socktype):
                conn_err(f"{to_socktype} upgrades are not enabled for this socket")
                return False, None, b""
            is_ssl = True
        else:
            http = line1.find(b"HTTP/") > 0
            is_ssl = False
        if http:
            if not has_websocket_handler():
                conn_err("websocket module is not installed")
                return False, None, b""
            ws_protocol = "wss" if is_ssl else "ws"
            if not can_upgrade_to(ws_protocol):
                conn_err(f"{ws_protocol} upgrades are not enabled for this socket")
                return False, None, b""
            self.start_http_socket(socktype, conn, socket_options, is_ssl, peek_data)
            return False, conn, b""
        return True, conn, peek_data

    def invalid_header(self, proto: SocketProtocol, data: bytes, msg="") -> None:
        netlog("invalid header: %s, input_packetcount=%s, websocket_upgrade=%s, ssl=%s",
               Ellipsizer(data), proto.input_packetcount, self.websocket_upgrade, bool(self._ssl_attributes))
        rfb = self.subsystems.get("rfb")
        if data == b"RFB " and getattr(rfb, "_rfb_upgrade", 0) > 0:
            netlog("RFB header, trying to upgrade protocol")
            rfb.cancel_upgrade_to_rfb_timer(proto)
            rfb.upgrade_protocol_to_rfb(proto, data)
            return
        conn = proto._conn
        if (not hasattr(proto, "steal_connection") or not isinstance(conn, SocketConnection) or conn.socktype_wrapped != conn.socktype
                or conn.socktype not in ("tcp", "socket", "vsock")
                or not (self.guess_packet_type(data) == "http" or data.startswith(b"HEAD "))):
            proto._invalid_header(proto, data, msg)
            return

        bufs = [data]
        with self._connecting_lock:
            conn = proto.steal_connection(bufs.append)
            # Keep the admission slot through the handoff. The stolen protocol won't emit CONNECTION_LOST.
            try:
                self._potential_protocols.remove(proto)
            except ValueError:
                pass
            self._connecting += 1
        try:
            self.cancel_verify_connection_accepted(proto)
            self.cancel_upgrade_to_rfb_timer(proto)
            # Start the worker from the main thread so it doesn't inherit the parse thread's seccomp filter.
            GLib.idle_add(self.start_late_http, proto, conn, b"".join(bufs))
        except Exception:
            force_close_connection(conn)
            self.connection_handled()
            netlog("failed to schedule late HTTP handoff", exc_info=True)
            raise

    def start_late_http(self, proto: SocketProtocol, conn: SocketConnection, header: bytes) -> bool:
        try:
            start_thread(self.handle_late_http, "late-http-connection", True, args=(proto, conn, header))
        except Exception:
            force_close_connection(conn)
            self.connection_handled()
            raise
        return False

    def handle_late_http(self, proto: SocketProtocol, conn: SocketConnection, header: bytes) -> None:
        try:
            if self._closing or not proto.wait_for_io_threads_exit(1):
                force_close_connection(conn)
                return
            conn.enable_peek(header)
            conn.set_active(True)
            socktype = conn.socktype
            timeout = SOCKET_PEEK_TIMEOUT_MS if socktype == "socket" else PEEK_TIMEOUT_MS
            deadline = monotonic() + timeout / 1000
            # The wrapper buffers bytes consumed by each peek for the eventual HTTP reader.
            request = header
            while b"\n" not in request and len(request) < PEEK_SIZE:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    break
                conn.set_timeout(remaining)
                try:
                    peeked = conn.peek(PEEK_SIZE)
                except TimeoutError:
                    break
                if len(peeked) <= len(request):
                    break
                request = peeked
            if b"\n" in request:
                cont, _, _ = self.may_wrap_socket(conn, socktype, conn.remote, conn.options, request)
                if not cont:
                    return
            self.new_conn_err(conn, conn._socket, socktype, conn.remote, "http", "invalid http request")
        except Exception:
            netlog("late HTTP handoff failed for %s", conn, exc_info=True)
            force_close_connection(conn)
        finally:
            self.connection_handled()

    # #####################################################################
    # http / websockets:
    def start_http_socket(self, socktype: str, conn, socket_options: dict[str, Any], is_ssl: bool = False,
                          peek_data: bytes = b""):
        frominfo = pretty_socket(conn.remote)
        line1 = peek_data.split(b"\n")[0]
        http_proto = "http" + ["", "s"][int(is_ssl)]
        netlog("start_http_socket(%s, %s, %s, %s, ..) http proto=%s, line1=%r",
               socktype, conn, socket_options, is_ssl, http_proto, line1)
        if line1.startswith(b"GET ") or line1.startswith(b"POST "):
            parts = line1.decode("latin1").split(" ")
            httplog("New %s %s request received from %s for '%s'", http_proto, parts[0], frominfo, parts[1])
            tname = parts[0] + "-request"
            req_info = http_proto + " " + parts[0]
        else:
            httplog("New %s connection received from %s", http_proto, frominfo)
            req_info = "wss" if is_ssl else "ws"
            tname = f"{req_info}-proxy"
        # we start a new thread,
        # only so that the websocket handler thread is named correctly:
        start_thread(self.start_http, f"{tname}-for-{frominfo}",
                     daemon=True, args=(socktype, conn, socket_options, is_ssl, req_info, line1, conn.remote))

    def start_http(self, socktype: str, conn, socket_options: dict[str, Any], is_ssl: bool, req_info: str,
                   line1: bytes, frominfo) -> None:
        httplog("start_http(%s, %s, %s, %s, %s, %r, %s) www dir=%s, headers dir=%s",
                socktype, conn, socket_options, is_ssl, req_info, line1, frominfo,
                self._www_dir, self._http_headers_dirs)
        try:
            from xpra.net.websockets.handler import WebSocketRequestHandler
            sock = conn._socket
            sock.settimeout(self._ws_timeout)

            def new_websocket_client(wsh) -> None:
                from xpra.net.websockets.protocol import WebSocketProtocol
                wslog("new_websocket_client(%s) socket=%s, headers=%s", wsh, sock, wsh.headers)
                newsocktype = "wss" if is_ssl else "ws"
                # authentication modules read the headers from this connection:
                conn.options["http-headers"] = dict(wsh.headers)
                # Restore the regular timeout after the HTTP request timeout.
                set_socket_timeout(conn, self._socket_timeout)
                self.make_protocol(newsocktype, conn, conn.options, WebSocketProtocol)

            scripts = self.get_http_scripts()
            conn.socktype = "wss" if is_ssl else "ws"
            redirect_https = False
            if HTTP_HTTPS_REDIRECT and req_info not in ("ws", "wss"):
                ssl_mode = (socket_options.get("ssl-mode", "") or self.ssl_mode).lower()
                redirect_https = not is_ssl and ssl_mode in TRUE_OPTIONS
            WebSocketRequestHandler(sock, frominfo, new_websocket_client,
                                    self._www_dir, self._http_headers_dirs, scripts,
                                    redirect_https, self.http_origin)
            return
        except (OSError, ValueError) as e:
            # don't log a full backtrace for `SSLV3_ALERT_CERTIFICATE_UNKNOWN`
            # and detect it without importing the ssl module
            exc_info = True
            if type(e).__name__ == "SSLError":
                reason = getattr(e, "reason", "")
                log(f"ssl socket error: {e}, library=%s, reason=%s", getattr(e, "library", ""), reason)
                if reason == "SSLV3_ALERT_CERTIFICATE_UNKNOWN":
                    exc_info = False
            httplog("start_http%s", (socktype, conn, is_ssl, req_info, frominfo), exc_info=exc_info)
            err = e.args[0]
            if err == 1 and line1 and line1[0] == 0x16:
                log_fn = httplog.debug
            elif err in (errno.EPIPE, errno.ECONNRESET):
                log_fn = httplog.debug
            else:
                log_fn = httplog.error
                log_fn("Error: %s request failure", req_info)
                log_fn(" errno=%s", err)
            log_fn(" for client %s:", pretty_socket(frominfo))
            if line1 and (line1[0] >= 128 or line1[0] == 0x16):
                log_fn(" request as hex: '%s'", hexstr(line1))
            else:
                log_fn(" request: %r", line1)
            log_fn(" %s", e)
        force_close_connection(conn)

    def get_http_scripts(self) -> dict[str, Callable[[str], HttpResponse]]:
        # loose coupling with xpra.server.subsystem.http:
        http = self.get_subsystem("http")
        return getattr(http, "scripts", {})

    def is_timedout(self, protocol: SocketProtocol) -> bool:
        v = not protocol.is_closed() and protocol in self._potential_protocols
        if client_session := self.get_subsystem("client-session"):
            v = v and not client_session.is_authenticated(protocol)
        netlog("is_timedout(%s)=%s", protocol, v)
        return v

    def schedule_verify_connection_accepted(self, protocol: SocketProtocol, timeout: int = 60) -> None:
        t = GLib.timeout_add(timeout * 1000, self.verify_connection_accepted, protocol)
        self.socket_verify_timer[protocol] = t

    def verify_connection_accepted(self, protocol: SocketProtocol) -> None:
        self.cancel_verify_connection_accepted(protocol)
        if self.is_timedout(protocol):
            conn = getattr(protocol, "_conn", None)
            elapsed = round(monotonic() - protocol.start_time)
            messages = [
                "Error: connection timed out",
                " " + str(conn or protocol),
                f" after {elapsed} seconds",
            ]
            if conn:
                messages += [
                    f" sent {conn.output_bytecount} bytes",
                    f" received {conn.input_bytecount} bytes",
                ]
                if conn.input_bytecount == 0:
                    try:
                        data = conn.peek(200)
                    except (OSError, ValueError):
                        log("cannot peek on %s", conn)
                        data = b""
                    if data:
                        messages.append(f" read buffer={data!r}")
                        if packet_type := self.guess_packet_type(data):
                            messages.append(f" looks like {packet_type!r}")
                    else:
                        # no data was ever received,
                        # this can happen with probes or browser connections,
                        # log at debug level only to avoid spamming the log:
                        for msg in messages:
                            netlog(msg)
                        messages = []
            for msg in messages:
                netlog.error(msg)
            self.send_disconnect(protocol, ConnectionMessage.LOGIN_TIMEOUT)

    def cancel_verify_connection_accepted(self, protocol: SocketProtocol) -> None:
        if t := self.socket_verify_timer.pop(protocol, None):
            GLib.source_remove(t)

    def send_disconnect(self, proto: SocketProtocol, *reasons) -> None:
        netlog("send_disconnect(%s, %s)", proto, reasons)
        self.cancel_verify_connection_accepted(proto)
        self.cancel_upgrade_to_rfb_timer(proto)
        if proto.is_closed():
            return
        proto.send_disconnect(reasons)
        GLib.timeout_add(1000, self.force_disconnect, proto)

    def force_disconnect(self, proto: SocketProtocol) -> None:
        netlog("force_disconnect(%s)", proto)
        self.cleanup_protocol(proto)
        self.cancel_verify_connection_accepted(proto)
        self.cancel_upgrade_to_rfb_timer(proto)
        proto.close()

    def disconnect_client(self, protocol: SocketProtocol, reason: str | ConnectionMessage, *extra) -> None:
        netlog("disconnect_client(%s, %s, %s)", protocol, reason, extra)
        if protocol and not protocol.is_closed():
            self.disconnect_protocol(protocol, reason, *extra)

    def disconnect_protocol(self, protocol: SocketProtocol, *reasons) -> None:
        netlog("disconnect_protocol(%s, %s)", protocol, reasons)
        i = nicestr(reasons[0])
        if len(reasons) > 1:
            i += " (%s)" % csv(reasons[1:])
        proto_info = f" {protocol}"
        try:
            conn = protocol._conn
            info = conn.get_info()
            endpoint = info.get("endpoint")
            if endpoint:
                proto_info = " " + pretty_socket(endpoint)
            else:
                proto_info = " " + pretty_socket(conn.local)
        except (KeyError, AttributeError):
            pass
        self.cancel_verify_connection_accepted(protocol)
        self.cancel_upgrade_to_rfb_timer(protocol)
        if not protocol.is_closed():
            self._log_disconnect(protocol, "Disconnecting client%s:", proto_info)
            self._log_disconnect(protocol, " %s", i)
            protocol.send_disconnect(reasons)
        self.cleanup_protocol(protocol)

    def cleanup_protocol(self, protocol: SocketProtocol):
        # Queued handlers may run once the source is gone, while the connection is still open.
        protocol.disconnecting = True
        try:
            self._potential_protocols.remove(protocol)
        except ValueError:
            pass
        source = None
        if client_session := self.get_subsystem("client-session"):
            source = client_session.cleanup_client_protocol(protocol)
        self._dispatch_fire("cleanup_protocol", protocol)
        return source

    def _process_connection_close(self, proto: SocketProtocol, packet: Packet) -> None:
        reason, *extra = connection_close_info(packet) or ("", )
        info = reason
        if extra:
            info += " (%s)" % csv(extra)
        # only log protocol info if there is more than one client:
        proto_info = self._disconnect_proto_info(proto)
        self._log_disconnect(proto, "client%s has requested disconnection: %s", proto_info, info)
        self.disconnect_protocol(proto, ConnectionMessage.CLIENT_REQUEST)

    def _log_disconnect(self, _proto: SocketProtocol, *args) -> None:
        netlog.info(*args)

    def _disconnect_proto_info(self, _proto) -> str:
        # overridden in server_base in case there is more than one protocol
        return ""

    def _process_connection_lost(self, proto: SocketProtocol, packet: Packet) -> None:
        netlog("process_connection_lost(%s, %s)", proto, packet)
        self.cancel_verify_connection_accepted(proto)
        self.cancel_upgrade_to_rfb_timer(proto)
        if proto in self._potential_protocols:
            if not proto.is_closed():
                self._log_disconnect(proto, "Connection lost")
                for extra in connection_close_info(packet):
                    self._log_disconnect(proto, " %s", extra)
            self._potential_protocols.remove(proto)
        self.cleanup_protocol(proto)

    def _process_gibberish(self, proto: SocketProtocol, packet: Packet) -> None:
        message = packet.get_str(1)
        data = packet.get_bytes(2)
        netlog("Received uninterpretable nonsense from %s: %s", proto, message)
        netlog(" data: %s", Ellipsizer(data))
        self.disconnect_client(proto, message)

    def _process_invalid(self, protocol: SocketProtocol, packet: Packet) -> None:
        message = packet.get_str(1)
        data = packet.get_bytes(2)
        netlog(f"Received invalid packet: {message}")
        netlog(" data: %s", Ellipsizer(data))
        self.disconnect_client(protocol, message)

    # #####################################################################
    # hello / authentication:
    def send_version_info(self, proto: SocketProtocol, full: bool = False) -> None:
        version = version_str() if (full and FULL_INFO) else XPRA_VERSION.split(".", 1)[0]
        proto.send_now(Packet("hello", {"version": version}))
        # client is meant to close the connection itself, but just in case:
        GLib.timeout_add(5 * 1000, self.send_disconnect, proto, ConnectionMessage.DONE, "version sent")

    def _process_hello(self, proto: SocketProtocol, packet: Packet) -> None:
        capabilities = packet.get_dict(1)
        c = typedict(capabilities)
        if LOG_HELLO:
            netlog.info(f"hello from {proto}:")
            print_nested_dict(c, print_fn=netlog.info)
        # the client can lower the compression level, but not raise it above ours (CPU cost):
        proto.set_compression_level(max(0, min(self.compression_level, c.intget("compression_level", self.compression_level))))
        proto.enable_compressor_from_caps(c)
        if not proto.enable_encoder_from_caps(c):
            # this should never happen:
            # if we got here, we parsed a packet from the client!
            # (maybe the client used an encoding it claims not to support?)
            self.disconnect_client(proto, ConnectionMessage.PROTOCOL_ERROR, "failed to negotiate a packet encoder")
            return
        # before we send anything (including hello request replies):
        proto.set_peer_protocol_version(c.inttupleget("protocol-version"), True)

        log("process_hello: capabilities=%s", capabilities)
        request = c.strget("request")
        if request in UNAUTHENTICATED_HELLO_REQUESTS:
            # these never proceed to authentication, even if they fail:
            self.handle_hello_request(request, proto, c)
            return

        # verify version, the client may require a more recent server version,
        # clients that don't expose a `protocol-version` are validated using their version string:
        verr = remote_compat_check(c.strget("version"), c.inttupleget("protocol-version"))
        if verr:
            self.disconnect_client(proto, ConnectionMessage.VERSION_ERROR, f"incompatible version: {verr!r}")
            proto.close()
            return

        # try to auto upgrade to ssl:
        # Older clients only advertise support in their packet-types list.
        ssl_upgrade = c.boolget("ssl-upgrade", BACKWARDS_COMPATIBLE and "ssl-upgrade" in c.strtupleget("packet-types"))
        encryption_caps = c.dictget("encryption")
        conn = getattr(proto, "_conn", None)
        if self.ssl_upgrade and ssl_upgrade and not encryption_caps and conn and conn.socktype in ("tcp",):
            options = conn.options
            if options.get("ssl-upgrade", "yes").lower() in TRUE_OPTIONS:
                ssl_options = self.get_ssl_socket_options(options)
                cert = ssl_options.get("cert", "")
                if cert:
                    log.info(f"sending ssl upgrade for {conn}")

                    # read the certificate from disk on the main thread, not the parse
                    # thread we are running on (which the seccomp filter forbids from
                    # opening files - see `docs/Usage/Seccomp.md`):
                    def send_ssl_upgrade() -> bool:
                        from xpra.net.tls.file import load_certificates
                        try:
                            cert_data = load_certificates(cert)
                        except (OSError, ValueError) as e:
                            log.error("Error: cannot load SSL certificates from %r: %s", cert, e)
                            self.disconnect_client(proto, ConnectionMessage.SERVER_ERROR, "invalid SSL certificate")
                            return False
                        ssl_attrs = {"cert-data": cert_data}
                        proto.send_now(Packet("ssl-upgrade", ssl_attrs))
                        return False
                    GLib.idle_add(send_ssl_upgrade)
                    return

        # if we're here, then we should have read everything that was sent by the client,
        # including any data we potentially peeked at:
        disable_peek = getattr(conn, "disable_peek", noop)
        disable_peek()

        # this will call call_hello_oked if successful
        # it may also just send challenge packets,
        # in which case we'll end up here parsing the hello again.
        # Spawn the authentication thread from the main thread (via `idle_add`) rather
        # than from the network parse thread we are running on: authentication modules
        # are instantiated here and may open files, sockets or subprocesses, and a
        # thread spawned by the parse thread would inherit its seccomp filter
        # (see `docs/Usage/Seccomp.md`).
        def authenticate() -> bool:
            if proto.is_closed():
                return False
            start_thread(self.verify_auth, "authenticate connection", daemon=True, args=(proto, packet, c))
            return False
        GLib.idle_add(authenticate)

    def verify_auth(self, proto: SocketProtocol, packet, c: typedict) -> None:
        """Verify authentication on a worker thread.

        ServerCore always registers AuthenticationManager. If the subsystem
        becomes optional, schedule fallback hello completion on the main thread.
        """
        if auth := self.get_subsystem("auth"):
            auth.verify_auth(proto, packet, c)
            return
        capabilities = packet.get_dict(1)
        GLib.idle_add(self.call_hello_oked, proto, typedict(capabilities), {})

    def _process_ssl_upgrade(self, proto: SocketProtocol, packet: Packet) -> None:
        socktype = proto._conn.socktype
        new_socktype = {"tcp": "ssl", "ws": "wss"}.get(socktype)
        if not new_socktype:
            raise ValueError(f"cannot upgrade {socktype} to ssl")
        self.cancel_verify_connection_accepted(proto)
        self.cancel_upgrade_to_rfb_timer(proto)
        if proto in self._potential_protocols:
            self._potential_protocols.remove(proto)
        ssllog("ssl-upgrade: %s", packet[1:])
        # stop the parse thread we are running on from reading the client's TLS handshake:
        conn = proto.steal_connection()
        # but wrap the socket from the main thread, because this parse thread's seccomp filter
        # does not allow it to import `xpra.net.tls.socket` or load the certificate files:
        GLib.idle_add(self.ssl_upgrade_connection, proto, conn, new_socktype)

    def ssl_upgrade_connection(self, proto: SocketProtocol, conn, new_socktype: str) -> None:
        # threads should be able to terminate immediately
        # as there's no traffic yet:
        ioe = proto.wait_for_io_threads_exit(1)
        if not ioe:
            self.disconnect_protocol(proto, "failed to terminate network threads for ssl upgrade")
            force_close_connection(conn)
            return
        options = conn.options
        socktype = conn.socktype
        ssl_sock = self._ssl_wrap_socket(socktype, conn._socket, options)
        if not ssl_sock:
            self.disconnect_protocol(proto, "failed to upgrade socket to ssl")
            force_close_connection(conn)
            return
        from xpra.net.tls.connection import SSLSocketConnection
        ssl_conn = SSLSocketConnection(ssl_sock, conn.local, conn.remote, conn.endpoint, "ssl", socket_options=options)
        ssl_conn.socktype_wrapped = socktype
        protocol_class = get_server_protocol_class(new_socktype)
        self.make_protocol(new_socktype, ssl_conn, options, protocol_class)
        ssllog.info("upgraded %s to %s", conn, new_socktype)

    def call_hello_oked(self, proto: SocketProtocol, c: typedict, auth_caps: dict) -> None:
        check_main_thread()
        # authentication runs in a thread and this is scheduled with `idle_add`,
        # the client may have disconnected in the meantime: the connection has already
        # been cleaned up, and a client source created now would never be removed.
        # (once we are past this check, the `connection-lost` handler runs after us)
        if proto.is_closed():
            log("call_hello_oked: %s is already closed", proto)
            return
        # the `hello` has been accepted, lift the restrictions used until now:
        proto.max_decompressed_size = MAX_DECOMPRESSED_SIZE
        proto.max_packet_size = max(proto.max_packet_size, MAX_PACKET_SIZE)
        proto.allow_raw_chunks = True
        try:
            if SIMULATE_SERVER_HELLO_ERROR:
                raise RuntimeError("Simulating a server error")
            self.hello_oked(proto, c, auth_caps)
        except ClientException as e:
            log("call_hello_oked(%s, %s, %s)", proto, Ellipsizer(c), auth_caps, exc_info=True)
            log.error("Error setting up new connection for")
            log.error(" %s:", proto)
            log.estr(e)
            self.disconnect_client(proto, ConnectionMessage.CONNECTION_ERROR, str(e))
        except Exception as e:
            # log exception but don't disclose internal details to the client
            log.error("server error processing new connection from %s: %s", proto, e, exc_info=True)
            self.disconnect_client(proto, ConnectionMessage.CONNECTION_ERROR, "error accepting new connection")

    def hello_oked(self, proto: SocketProtocol, c: typedict, auth_caps: dict) -> bool:
        if self._closing:
            self.disconnect_client(proto, ConnectionMessage.SERVER_EXIT, "server is shutting down")
            return True
        if request := c.strget("request"):
            return self.handle_hello_request(request, proto, c)
        if client_session := self.get_subsystem("client-session"):
            return client_session.hello_oked(proto, c, auth_caps)
        return False

    def handle_hello_request(self, request: str, proto, caps: typedict) -> bool:
        if not is_request_allowed(proto, request):
            msg = f"{request!r} requests are not enabled for this connection"
            log.error(f"Error: {msg}")
            self.send_disconnect(proto, ConnectionMessage.PERMISSION_ERROR, msg)
            return False
        if self.is_request_denied_by_readonly(proto, request):
            msg = f"{request!r} request denied by readonly mode"
            log.warn(f"Warning: {msg}")
            self.send_disconnect(proto, ConnectionMessage.PERMISSION_ERROR, msg)
            return False
        return self.do_handle_hello_request(request, proto, caps)

    def is_request_denied_by_readonly(self, proto, request: str) -> bool:
        # control commands are filtered by the `control` subsystem
        if request not in ("stop", "exit", "run", "exec", "detach"):
            return False
        if not (self.is_readonly(proto) or is_connection_readonly(proto)):
            return False
        if request in ("stop", "exit"):
            # there must be a way of stopping readonly sessions, so allow local connections
            # (which includes ssh clients, as those connect via the unix domain socket)
            socktype = getattr(getattr(proto, "_conn", None), "socktype", "")
            return socktype not in ("socket", "named-pipe")
        return True

    def do_handle_hello_request(self, request: str, proto, caps: typedict) -> bool:
        handler = self.hello_request_handlers.get(request)
        log("do_handle_hello_request(%s, %s, ..) handler=%s", request, proto, handler)
        if not handler:
            msg = f"no handler for hello request {request!r}"
            log.error(f"Error: {msg}")
            self.send_disconnect(proto, ConnectionMessage.PROTOCOL_ERROR, msg)
            return False
        if not handler(proto, caps):
            self.send_disconnect(proto, ConnectionMessage.PERMISSION_ERROR, f"hello request {request!r} rejected")
            return False
        return True

    def _handle_hello_request_connect_test(self, proto, caps: typedict) -> bool:
        ctr = caps.strget("connect_test_request")
        response = {"connect_test_response": ctr}
        proto.send_now(Packet("hello", response))
        return True

    def accept_protocol(self, proto: SocketProtocol, c: typedict) -> None:
        netlog("accept_protocol(%s, %s)", proto, c)
        self.accept_connection(proto)
        proto.parse_remote_caps(c)

    def accept_connection(self, proto: SocketProtocol) -> None:
        netlog("accept_connection(%s)", proto)
        if proto in self._potential_protocols:
            self._potential_protocols.remove(proto)
        self.cancel_verify_connection_accepted(proto)
        self.cancel_upgrade_to_rfb_timer(proto)
        # note: when uploading files, we send them in chunks smaller than this size
        proto.max_packet_size = MAX_PACKET_SIZE
        # use long timeouts from now on, unless the protocol requires otherwise:
        if not WIN32:
            set_socket_timeout(proto._conn, getattr(proto, "socket_timeout", None))

    def get_caps(self, source) -> dict:
        return self._dispatch_merge("get_caps", source)

    def make_hello(self, source) -> dict[str, Any]:
        now = time()
        capabilities = get_network_caps(FULL_INFO)
        capabilities |= self.get_caps(source)
        capabilities |= get_digest_caps()
        capabilities |= {
            "start_time": int(self.start_time),
            "current_time": int(now),
            "elapsed_time": int(now - self.start_time),
            "server.mode": self.session_type,
            # the minimum version we are willing to talk to:
            "protocol-version": MIN_PROTOCOL_VERSION,
        }
        if FULL_INFO > 0:
            capabilities["hostname"] = socket.gethostname()
        if source and "packet-types" in source.wants:
            packet_types = []
            if BACKWARDS_COMPATIBLE:
                packet_types += list(self.packet_alias.keys())
                packet_types += list(self.packet_alias.values())
            packet_types += self.get_packet_types()
            packet_types += list(self._default_packet_handlers)
            capabilities["packet-types"] = packet_types
        if self.session_name:
            capabilities["session_name"] = self.session_name
        if source and "features" in source.wants:
            capabilities.update(self.get_server_features(source))
        return capabilities

    def get_ui_info(self, proto, **kwargs) -> dict[str, Any]:
        info: dict[str, Any] = {}
        subsystems = kwargs.get("subsystems", ())
        for prefix, sub in self.subsystems.items():
            if subsystems and prefix not in subsystems:
                continue
            fn = getattr(sub, "get_ui_info", None)
            if not callable(fn):
                continue
            try:
                # noinspection calling-non-callable
                mixin_info = fn(proto, **kwargs)
            except Exception:
                log.warn(f"Error: in {sub}.get_ui_info", exc_info=True)
                continue
            merge_dicts(info, mixin_info)
        return info

    def get_server_features(self, source=None) -> dict[str, Any]:
        readonly = self.readonly
        if source and hasattr(source, "server_enforced_readonly"):
            readonly = source.server_enforced_readonly()
        caps: dict[str, Any] = {
            "readonly-server": True,
            "readonly": readonly,
        }
        if FULL_INFO:
            from xpra.scripts.parsing import get_subcommands
            caps["subcommands"] = get_subcommands()
        server_log = os.environ.get("XPRA_SERVER_LOG", "")
        if server_log:
            caps["server-log"] = server_log
        return caps

    def get_threaded_info(self, proto, **kwargs) -> dict[str, Any]:
        log("ServerCore.get_threaded_info(%s, %s)", proto, kwargs)
        start = monotonic()
        # this function is for non UI thread info, see also: `get_ui_info`
        info = {
            "subsystems": tuple(self.subsystems.keys()),
        }
        subsystems = kwargs.get("subsystems", ())
        for prefix, sub in self.subsystems.items():
            if subsystems and prefix not in subsystems:
                continue
            with log.trap_error(f"Error collecting information from {prefix}"):
                cstart = monotonic()
                mixin_info = sub.get_info(proto)
                # log("%s.get_info(%s)=%r", prefix, proto, Ellipsizer(mixin_info))
                merge_dicts(info, mixin_info)
                cend = monotonic()
                log("%s.get_info(%s) took %ims", prefix, proto, int(1000 * (cend - cstart)))

        if self.get_subsystem("info"):
            authenticated = bool(proto and proto.authenticators)
            socktype = getattr(getattr(proto, "_conn", None), "socktype", "")
            local = socktype in ("socket", "named-pipe")
            log("get_threaded_info(%s, %s) authenticated=%s, subsystems=%s, local=%s",
                proto, kwargs, authenticated, subsystems, local)
            full = FULL_INFO > 0 or authenticated or local
            server_info = self.get_server_info(full)
            merge_dicts(server_info, info)
            info = server_info
            if full and (not subsystems or "threads" in subsystems):
                from xpra.server.subsystem.info import get_thread_info
                info["threads"] = get_thread_info(proto)

        end = monotonic()
        log("ServerCore.get_info took %ims", (end - start) * 1000)
        return info

    def get_server_info(self, full=False) -> dict[str, Any]:
        if info := self.get_subsystem("info"):
            return info.get_server_info(full)
        return {}

    def get_session_id_info(self) -> dict[str, Any]:
        if id_subsystem := self.get_subsystem("id"):
            return id_subsystem.get_session_id_info()
        return {}

    def get_minimal_server_info(self) -> dict[str, Any]:
        if info := self.get_subsystem("info"):
            return info.get_minimal_server_info()
        return {}

    def get_socket_info(self) -> dict[str, Any]:
        si: dict[str, Any] = {}

        def add_listener(socktype: str, info) -> None:
            si.setdefault(socktype, {}).setdefault("listeners", []).append(info)

        def add_address(socktype: str, address, port: int) -> None:
            addresses = si.setdefault(socktype, {}).setdefault("addresses", [])
            if (address, port) not in addresses:
                addresses.append((address, port))
            if socktype == "tcp":
                if self.websocket_upgrade:
                    add_address("ws", address, port)
                if self._ssl_attributes:
                    add_address("ssl", address, port)
                if self.ssh_upgrade:
                    add_address("ssh", address, port)
            if socktype == "ws" and self._ssl_attributes:
                add_address("wss", address, port)

        netifaces = import_netifaces()
        for sock in self.sockets:
            socktype = sock.socktype
            address = sock.address
            if not address:
                continue
            add_listener(socktype, address)
            if not SHOW_NETWORK_ADDRESSES:
                continue
            if socktype not in ("tcp", "ssl", "ws", "wss", "ssh"):
                # we expose addresses only for TCP sockets
                continue
            upnp_address = sock.options.get("upnp-address", ())
            if upnp_address:
                add_address(socktype, *upnp_address)
            if len(address) != 2 or not isinstance(address[0], str) or not isinstance(address[1], int):
                # unsupported listener info format
                continue
            host, port = address
            if host not in ("0.0.0.0", "::/0", "::"):
                # not a wildcard address, use it as-is:
                add_address(socktype, host, port)
                continue
            if not netifaces:
                if first_time("netifaces-socket-address"):
                    netlog("get_socket_info()", backtrace=True)
                    netlog.warn("Warning: netifaces is missing")
                    netlog.warn(" socket addresses cannot be queried")
            else:
                for ip in get_all_ips():
                    add_address(socktype, ip, port)

        if auth := self.get_subsystem("auth"):
            auth.get_authenticator_info(si)
        return si

    ######################################################################
    # packet handling:
    def process_packet(self, proto, packet) -> None:
        authenticated = bool(self.get_server_source(proto))
        super().dispatch_packet(proto, packet, authenticated)

    def handle_invalid_packet(self, proto, packet: Packet) -> None:
        ss = self.get_server_source(proto)
        detached = ss is None and proto not in self._potential_protocols
        if detached:
            netlog("packet from detached protocol %s: %s", proto, packet)
        elif not self._closing and not proto.is_closed() and (ss is None or not ss.is_closed()):
            netlog("invalid packet: %s", packet)
            packet_type = packet.get_type()
            netlog.error(f"Error: unknown or invalid packet type {packet_type!r}")
            netlog.error(f" received from {proto}")
        # a detached protocol is closed once its disconnect packet has been sent:
        if not ss and not detached:
            proto.close()

    def handle_rfb_connection(self, conn, data: bytes = b"") -> None:
        if rfb := self.subsystems.get("rfb"):
            rfb.handle_rfb_connection(conn, data)
            return
        log.error("Error: RFB protocol is not supported by this server")
        log("handle_rfb_connection%s", (conn, data))
        force_close_connection(conn)

    def handle_rdp_connection(self, conn, data: bytes = b"") -> None:
        if rdp := self.subsystems.get("rdp"):
            rdp.handle_rdp_connection(conn, data)
            return
        if data and data[:2] != b"\x03\x00":
            raise ValueError("packet is not valid RDP")
        log.error("Error: RDP protocol is not supported by this server")
        log("handle_rdp_connection%s", (conn, data))
        force_close_connection(conn)

    #########################################
    # Control Commands
    #########################################

    def control_command_readonly(self, onoff) -> str:
        log("control_command_readonly(%s)", onoff)
        self.readonly = onoff
        self.setting_changed("readonly", onoff)
        msg = f"server readonly: {onoff}"
        log.info(msg)
        return msg

    def control_command_client_readonly(self, client_uuids: str, onoff) -> str:
        log("control_command_client_readonly(%s, %s)", client_uuids, onoff)
        sources = self.get_sources_by_type()
        if client_uuids != "*":
            uuids = tuple(x.strip() for x in client_uuids.split(",") if x.strip())
            sources = tuple(ss for ss in sources if getattr(ss, "uuid", "") in uuids)
        count = 0
        for ss in sources:
            if not hasattr(ss, "set_control_readonly"):
                continue
            ss.set_control_readonly(onoff)
            ss.send_setting_change("readonly", ss.server_enforced_readonly())
            self.emit("setting-changed", "readonly", ss.effective_readonly(), ss)
            count += 1
        msg = f"set client readonly={onoff} for {count} client(s)"
        log.info(msg)
        return msg
