# This file is part of Xpra.
# Copyright (C) 2013 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import time
from stat import S_IRWXG, S_IRWXO, S_ISDIR, S_ISLNK, S_ISVTX, S_IWGRP, S_IWOTH
from time import monotonic
from multiprocessing import Queue as DefaultQueue, freeze_support, get_context
from typing import Any
from collections.abc import Callable

from xpra.common import noerr
from xpra.net.packet_type import SHUTDOWN_SERVER, HELLO
from xpra.util.system import stop_proc
from xpra.util.objects import typedict
from xpra.util.str_fn import repr_ellipsized, print_nested_dict, bytestostr, csv
from xpra.util.env import envint, envbool, envfloat
from xpra.net.constants import ConnectionMessage
from xpra.os_util import (
    get_username_for_uid, get_groups, get_home_for_uid, getuid, getgid, get_group_id, get_xpra_group,
    valid_uuid,
    WIN32, POSIX, OSX,
)
from xpra.util.io import umask_context
from xpra.net.common import Packet, is_request_allowed, packet_handler
from xpra.net.socket_util import GROUP_SOCKET_DIRS, SOCKET_DIR_MODE, get_group_socket_dir
from xpra.server import features
from xpra.server.core import ServerCore
from xpra.net.control.common import ArgsControlCommand, ControlError
from xpra.server.session_registry import Session
from xpra.server.session_registry.helper import load_session_registry
from xpra.util.child_reaper import get_child_reaper
from xpra.scripts.parsing import MODE_ALIAS
from xpra.util.parsing import str_to_bool
from xpra.config import InitException, InitExit
from xpra.config.defaults import make_defaults_struct
from xpra.config.types import PROXY_START_OVERRIDABLE_OPTIONS, OPTION_TYPES
from xpra.scripts.parsing import parse_display_name
from xpra.scripts.proxy import start_server_subprocess
from xpra.net.connect import connect_to
from xpra.util.thread import start_thread
from xpra.log import Logger, escape_log_message

log = Logger("proxy")
authlog = Logger("auth")


def safe_override_log_value(value) -> str:
    return escape_log_message("", repr(value))


freeze_support()
MQueue = get_context("fork").Queue if POSIX else DefaultQueue

PROXY_SOCKET_TIMEOUT = envfloat("XPRA_PROXY_SOCKET_TIMEOUT", 0.1)
PROXY_WS_TIMEOUT = envfloat("XPRA_PROXY_WS_TIMEOUT", 1.0)
assert PROXY_SOCKET_TIMEOUT > 0, "invalid proxy socket timeout"
CAN_STOP_PROXY = envbool("XPRA_CAN_STOP_PROXY", getuid() != 0 or WIN32)
STOP_PROXY_SOCKET_TYPES = os.environ.get("XPRA_STOP_PROXY_SOCKET_TYPES", "named-pipe").split(",")
STOP_PROXY_AUTH_SOCKET_TYPES = os.environ.get("XPRA_STOP_PROXY_AUTH_SOCKET_TYPES", "socket").split(",")
# something (a thread lock?) doesn't allow us to use multiprocessing on MS Windows:
PROXY_INSTANCE_THREADED = envbool("XPRA_PROXY_INSTANCE_THREADED", WIN32)
PROXY_SSL_THREADED = envbool("XPRA_PROXY_SSL_THREADED", False)
PROXY_CLEANUP_GRACE_PERIOD = envfloat("XPRA_PROXY_CLEANUP_GRACE_PERIOD", 0.5)
DANGEROUS_PROXY_START_OPTIONS = frozenset(("source", "source-start", "sessions-dir"))

MAX_CONCURRENT_CONNECTIONS = envint("XPRA_PROXY_MAX_CONCURRENT_CONNECTIONS", 200)
DEFAULT_ENV_WHITELIST: str = "LANG,HOSTNAME,PWD,TERM,SHELL,SHLVL,PATH,USER,HOME"
if WIN32:
    # DEFAULT_ENV_WHITELIST = "ALLUSERSPROFILE,APPDATA,COMMONPROGRAMFILES,COMMONPROGRAMFILES(X86),"+
    #                        "COMMONPROGRAMW6432,COMPUTERNAME,COMSPEC,FP_NO_HOST_CHECK,LOCALAPPDATA,"+
    #                        "NUMBER_OF_PROCESSORS,OS,PATH,PATHEXT,PROCESSOR_ARCHITECTURE,"+
    #                        "PROCESSOR_ARCHITECTURE,PROCESSOR_IDENTIFIER,PROCESSOR_LEVEL,"+
    #                        "PROCESSOR_REVISION,PROGRAMDATA,PROGRAMFILES,PROGRAMFILES(X86),"+
    #                        "PROGRAMW6432,PSMODULEPATH,PUBLIC,SYSTEMDRIVE,SYSTEMROOT,TEMP,TMP,"+
    #                        "USERDOMAIN,WORKGROUP,USERNAME,USERPROFILE,WINDIR,"+
    #                        "XPRA_REDIRECT_OUTPUT,XPRA_LOG_FILENAME,XPRA_ALL_DEBUG"
    DEFAULT_ENV_WHITELIST = "*"
ENV_WHITELIST: list[str] = os.environ.get("XPRA_PROXY_ENV_WHITELIST", DEFAULT_ENV_WHITELIST).split(",")


def get_socktype(proto) -> str:
    try:
        return proto._conn.socktype
    except AttributeError:
        return "unknown"


def warn_dangerous_proxy_start_overrides() -> None:
    dangerous = DANGEROUS_PROXY_START_OPTIONS.intersection(PROXY_START_OVERRIDABLE_OPTIONS)
    if dangerous:
        log.warn("WARNING: dangerous proxy start options are enabled for clients!")
        log.warn(" XPRA_PROXY_START_OVERRIDABLE_OPTIONS includes: %s", ", ".join(sorted(dangerous)))
        log.warn(" Authenticated clients can set these options when starting a session.")


def prepare_directory_for_system_socket(socket_path: str) -> None:
    if not POSIX or OSX or not socket_path or socket_path.startswith("@"):
        return
    if not os.path.isabs(socket_path):
        socket_path = os.path.join(os.getcwd(), socket_path)
    parts = [part for part in socket_path.split("/") if part not in ("", ".")]
    socket_path = "/" + "/".join(parts)
    directory = get_group_socket_dir(socket_path)
    if ".." in parts and (directory or socket_path.startswith(tuple(d + "/" for d in GROUP_SOCKET_DIRS))):
        raise InitException(f"parent traversal in shared socket path {socket_path!r}")
    if not directory:
        return
    ensure_system_socket_dir(directory)
    for component in socket_path.removeprefix(directory + "/").split("/")[:-1]:
        directory = os.path.join(directory, component)
        try:
            try:
                info = os.lstat(directory)
            except FileNotFoundError:
                make_root_socket_directory(directory, 0o700)
                info = os.lstat(directory)
            check_trusted_socket_directory(directory, info)
        except OSError as e:
            raise InitException(f"failed to prepare socket parent directory {directory!r}: {e}") from e


def check_trusted_socket_directory(directory: str, info: os.stat_result) -> None:
    if not S_ISDIR(info.st_mode) or info.st_uid != 0:
        raise InitException(f"socket parent {directory!r} must be a root-owned directory")
    # A sticky directory protects the root-owned components checked below it.
    if info.st_mode & (S_IWGRP | S_IWOTH) and not info.st_mode & S_ISVTX:
        raise InitException(f"socket parent {directory!r} is writable by group or others without the sticky bit")


def make_root_socket_directory(directory: str, mode: int) -> bool:
    if os.geteuid() != 0:
        raise InitException(f"socket directory {directory!r} must be created by root")
    with umask_context(0):
        try:
            os.mkdir(directory, mode)
        except FileExistsError:
            return False
    return True


def ensure_system_socket_dir(directory: str) -> None:
    socket_dir_group = os.environ.get("XPRA_SOCKET_DIR_GROUP", get_xpra_group())
    xpra_group_id = get_group_id(socket_dir_group)
    required_mode = SOCKET_DIR_MODE | S_ISVTX
    # create the directory and verify its permissions
    # which should have been set correctly by tmpfiles.d,
    # but may have been set wrong if created by systemd's socket activation instead
    try:
        parent = "/"
        check_trusted_socket_directory(parent, os.lstat(parent))
        for component in directory.split("/")[1:-1]:
            parent = os.path.join(parent, component)
            info = os.lstat(parent)
            if parent == "/var/run" and S_ISLNK(info.st_mode):
                if info.st_uid != 0 or os.readlink(parent) not in ("../run", "/run"):
                    raise InitException(f"socket parent {parent!r} must be a root-owned symlink to '/run'")
                check_trusted_socket_directory("/run", os.lstat("/run"))
            else:
                check_trusted_socket_directory(parent, info)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        created = False
        try:
            fd = os.open(directory, flags)
        except FileNotFoundError:
            log.info("creating '%s' with permissions %s and group '%s'",
                     directory, oct(required_mode), socket_dir_group)
            # Set the group before granting group or other access.
            created = make_root_socket_directory(directory, required_mode & ~(S_IRWXG | S_IRWXO))
            fd = os.open(directory, flags)
        try:
            stat = os.fstat(fd)
            if stat.st_uid != 0:
                raise InitException(f"shared socket directory {directory!r} must be owned by root")
            # noinspection PyChainedComparisons
            if xpra_group_id >= 0 and stat.st_gid != xpra_group_id:
                if not created:
                    import grp
                    try:
                        group = grp.getgrgid(stat.st_gid)[0]
                    except KeyError:
                        group = str(stat.st_gid)
                    log.warn("Warning: invalid group on '%s': %s", directory, group)
                    log.warn(" changing to '%s'", socket_dir_group)
                os.fchown(fd, -1, xpra_group_id)
                stat = os.fstat(fd)
            mode = stat.st_mode
            if (mode & required_mode) != required_mode:
                mode |= required_mode
                if not created:
                    log.warn("Warning: invalid permissions on '%s' : %s", directory, oct(stat.st_mode))
                    log.warn(" changing to %s", oct(mode))
                os.fchmod(fd, mode)
            mode = os.fstat(fd).st_mode
            log("%s permissions: %s", directory, oct(mode))
        finally:
            os.close(fd)
    except OSError as e:
        raise InitException(f"failed to prepare the shared socket directory {directory!r}: {e}") from e


def get_proxy_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k in ENV_WHITELIST or "*" in ENV_WHITELIST}
    # env var to add to environment of subprocess:
    if extra_env_str := os.environ.get("XPRA_PROXY_START_ENV", ""):
        extra_env = {}
        for e in extra_env_str.split(os.path.pathsep):  # ie: "A=1:B=2"
            parts = e.split("=", 1)
            if len(parts) == 2:
                extra_env[parts[0]] = parts[1]
        log("extra_env(%s)=%s", extra_env_str, extra_env)
        env.update(extra_env)
    return env


def get_proxy_instance_subsystem_classes() -> tuple[type, ...]:
    """
    Standalone instance-based subsystems for ProxyServer (in addition to
    the ones registered by ServerCore via its own
    `INSTANCE_SUBSYSTEM_CLASSES`).
    """
    from xpra.server.subsystem.sessionfiles import SessionFilesServer
    classes: list[type] = [SessionFilesServer]
    # must load menu before http to set `provider`
    if features.menu:
        from xpra.server.subsystem.menu import MenuServer
        classes.append(MenuServer)
    if features.http:
        from xpra.server.subsystem.http import HttpServer
        classes.append(HttpServer)
    if features.dbus:
        from xpra.server.subsystem.dbus import DbusManager
        classes.append(DbusManager)
    log("get_proxy_instance_subsystem_classes()=%s", csv(classes))
    return tuple(classes)


INSTANCE_SUBSYSTEM_CLASSES = get_proxy_instance_subsystem_classes()


class ProxyServer(ServerCore):
    """
        This is the proxy server you can launch with "xpra proxy",
        once authenticated, it will dispatch the connection to the session
        found via the configured session registry (see --session-registry).
        The default registry, "auth", preserves the historical behaviour of
        asking the authenticator via its get_sessions() method.
    """
    def __init__(self):
        log("ProxyServer.__init__()")
        if not hasattr(self, "subsystems"):
            self.subsystems: dict = {}
        ServerCore.__init__(self)
        # construct standalone instance-based subsystems specific to the proxy:
        for cls in INSTANCE_SUBSYSTEM_CLASSES:
            self.subsystems[cls.PREFIX] = cls(self)
        self.hello_request_handlers["stop"] = self._handle_hello_request_stop
        self.hello_request_handlers["register"] = self._handle_hello_request_register
        self.network._max_connections = MAX_CONCURRENT_CONNECTIONS
        self._start_sessions = False
        self.session_type = "proxy"
        # proxy servers may have to connect to remote servers,
        # or even start them, so allow more time before timing out:
        self.network._accept_timeout += 10
        self.pings = 0
        self._start_sessions = False
        self.session_registry = None
        self.socket_dirs: tuple[str, ...] = ()
        # keep track of the proxy process instances
        # the display they're on and the message queue we can
        # use to communicate with them
        self.instances = {}
        # connections used exclusively for requests:
        self._requests = set()
        # protocols holding live session registrations, mapped to the Session
        # they registered so we can `unregister` them on disconnect:
        self._registered_protos: dict = {}
        self.network._socket_timeout = PROXY_SOCKET_TIMEOUT
        self.network._ws_timeout = PROXY_WS_TIMEOUT
        self.session_registry_name = "auth"
        # `None` uses the default policy, see `handle_stop_request`:
        self.client_shutdown: bool | None = None

    def init(self, opts) -> None:
        log("ProxyServer.init(%s)", opts)
        warn_dangerous_proxy_start_overrides()
        self.client_shutdown = opts.client_shutdown
        self.pings = int(opts.pings)
        self._start_sessions = opts.proxy_start_sessions
        self.socket_dirs = tuple(opts.socket_dirs)
        self.session_registry_name = opts.session_registry or "auth"
        # super().init runs ServerCore.init which dispatches `init`
        # to every subsystem registered in self.subsystems (including `network`):
        super().init(opts)
        # ensure we cache the platform info before intercepting SIGCHLD
        # as this will cause a fork and SIGCHLD to be emitted:
        from xpra.util.version import get_platform_info
        get_platform_info()
        self.network.prepare_socket_path = prepare_directory_for_system_socket
        prepare_directory_for_system_socket(opts.system_proxy_socket)

    def setup(self) -> None:
        super().setup()
        if control := self.get_subsystem("control"):
            control.add_control_command("stop", ArgsControlCommand(
                "stop", "stops the proxy instance on the given display", self.handle_stop_command, min_args=1, max_args=1,
            ))
        id_subsystem = self.get_subsystem("id")
        self.session_registry = load_session_registry(
            self.session_registry_name,
            uuid=id_subsystem.uuid if id_subsystem else "",
        )
        authlog("proxy session registry: %s", self.session_registry)

    def install_signal_handlers(self, callback: Callable[[int], None]) -> None:
        from xpra.util.glib import register_SIGUSR_signals
        from xpra.util.glib import register_os_signals
        register_os_signals(callback, "Proxy Server")
        register_SIGUSR_signals("Proxy Server")

    def make_dbus_server(self):
        from xpra.server.proxy.proxy_dbus_server import Proxy_DBUS_Server  # pylint: disable=import-outside-toplevel
        return Proxy_DBUS_Server(self)

    def init_packet_handlers(self) -> None:
        super().init_packet_handlers()
        # add shutdown handler
        self._default_ui_packet_handlers[SHUTDOWN_SERVER] = self._process_proxy_shutdown_server

    def get_displays(self) -> dict[str, Any]:
        # override the default implementation to expose ALL displays
        from xpra.scripts.display import get_displays_info  # pylint: disable=import-outside-toplevel
        return get_displays_info(self.network.dotxpra)

    def get_xpra_sessions(self) -> dict[str, Any]:
        # override the default implementation to expose sessions for ALL displays
        from xpra.scripts.sessions import get_xpra_sessions  # pylint: disable=import-outside-toplevel
        return get_xpra_sessions(self.network.dotxpra)

    @packet_handler(SHUTDOWN_SERVER, manual=True)
    def _process_proxy_shutdown_server(self, proto, _packet: Packet) -> None:
        if proto not in self._requests:
            msg = "this connection has not requested to stop the proxy server"
            log.warn(f"Warning: shutdown refused, {msg}")
            self.network.send_disconnect(proto, msg)
            return
        self.clean_quit(False)

    def handle_stop_command(self, *args) -> str:
        display = args[0]
        log("stop command: will try to find proxy process for display %s", display)
        for instance, v in dict(self.instances).items():
            _, disp, _ = v
            if disp == display:
                log.info("stop command: found matching process %s with pid %i for display %s",
                         instance, instance.pid, display)
                self.stop_proxy(instance)
                return f"stopped proxy instance for display {display}"
        raise ControlError(f"no proxy found for display {display}")

    def stop_all_proxies(self, force: bool = False) -> None:
        instances = self.instances
        log("stop_all_proxies() will stop proxy instances: %s", instances)
        for instance in tuple(instances.keys()):
            self.stop_proxy(instance, force)
        log("stop_all_proxies() done")

    def stop_proxy(self, instance, force: bool = False) -> None:
        v = self.instances.get(instance)
        if not v:
            log.error("Error: proxy instance not found for %s", instance)
            return
        log("stop_proxy(%s) is_alive=%s", instance, instance.is_alive())
        if not instance.is_alive() and not force:
            return
        isprocess, _, mq = v
        log("stop_proxy(%s) %s", instance, v)
        # different ways of stopping for process vs threaded implementations:
        if isprocess:
            # send message:
            if force:
                try:
                    instance.terminate()
                except (OSError, AttributeError) as e:
                    log.error("Error stopping %s: %s", instance, e)
            else:
                noerr(mq.put_nowait, "stop")
                try:
                    mq.close()
                except Exception as e:
                    log("%s() %s", mq.close, e)
        else:
            # direct method call:
            instance.stop(None, "proxy server request")

    def cleanup(self) -> None:
        self.stop_all_proxies()
        if registry := self.session_registry:
            registry.cleanup()
        # super().cleanup runs ServerCore.cleanup which dispatches `cleanup` to
        # every subsystem and then closes protocols and sockets:
        super().cleanup()
        start = monotonic()
        live = True
        log("cleanup() proxy instances: %s", self.instances)
        while monotonic() - start < PROXY_CLEANUP_GRACE_PERIOD and live:
            if live := tuple(x for x in tuple(self.instances.keys()) if x.is_alive()):
                log("cleanup() still %i proxies alive: %s", len(live), live)
                time.sleep(0.1)
        if live:
            self.stop_all_proxies(True)
        log("cleanup() frames remaining:")
        from xpra.util.pysystem import dump_all_frames
        dump_all_frames(log)

    def log_closing_message(self) -> None:
        log.info("Proxy Server process ended")

    def hello_oked(self, proto, c: typedict, auth_caps: dict) -> None:
        if super().hello_oked(proto, c, auth_caps) or c.strget("request"):
            # already handled in superclass, which also rejects the requests we don't support
            return
        # `accept_protocol` would normally switch to long socket timeouts, but the parse thread must notice
        # `steal_connection` within `wait_for_io_threads_exit`'s timeout - even when starting a new session
        # takes longer than that and the client has nothing more to send while it waits for our hello.
        # Lowering the timeout afterwards would be racy: a read already in progress keeps its long timeout.
        proto.socket_timeout = self.network._socket_timeout
        self.network.accept_protocol(proto, c)
        self.proxy_auth(proto, c, auth_caps)

    def disconnect_all(self):
        # can be called by dbus handler DetachAllClients
        self.stop_all_proxies(True)

    # override the default hello info request handler:
    def _handle_hello_request_info(self, proto, _caps: typedict) -> bool:
        info = self.get_session_id_info(proto)
        log_file = os.environ.get("XPRA_SERVER_LOG", "")
        info["log-file"] = log_file
        self.do_send_info(proto, info)
        return True

    def _handle_hello_request_stop(self, proto, _caps: typedict) -> bool:
        self.handle_stop_request(proto)
        return True

    def _handle_hello_request_register(self, proto, caps: typedict) -> bool:
        # anyone allowed to register can impersonate any registered session,
        # so this must be enabled explicitly on the sockets used by the servers:
        if not is_request_allowed(proto, "register", False):
            authlog.error("Error: rejecting register request from %s", proto)
            authlog.error(" `register` requests are only accepted on sockets bound with `register=on`")
            self.network.send_disconnect(proto, ConnectionMessage.PERMISSION_ERROR,
                                         "`register` requests are not enabled on this socket")
            return True
        if not (registry := self.session_registry) or registry.NAME != "live":
            authlog.error("Error: rejecting register request from %s", proto)
            authlog.error(" the session registry is %r, register requires 'live'",
                          registry.NAME if registry else None)
            self.network.send_disconnect(proto, "register requires --session-registry=live")
            return True
        uuid = caps.strget("uuid")
        session_name = caps.strget("session-name")
        if not uuid:
            authlog.error("Error: rejecting register request: missing 'uuid'")
            self.network.send_disconnect(proto, "register: missing uuid")
            return True
        if not valid_uuid(uuid):
            authlog.error("Error: rejecting register request: invalid 'uuid'")
            self.network.send_disconnect(proto, "register: invalid uuid")
            return True
        displays = list(caps.strtupleget("displays"))
        if not displays:
            if display := caps.strget("display"):
                displays = [display]
        uid = gid = -1
        if proto.authenticators:
            try:
                uid = proto.authenticators[0].get_uid()
                gid = proto.authenticators[0].get_gid()
            except NotImplementedError:
                pass
        session = Session(uid=uid, gid=gid, displays=displays,
                          uuid=uuid, session_name=session_name,
                          endpoint=proto)
        try:
            registry.register(session)
        except Exception as e:
            authlog("registry.register(%s) failed", session, exc_info=True)
            self.network.send_disconnect(proto, f"register failed: {e}")
            return True
        self._registered_protos[proto] = session
        # the registration is never accepted as a client connection,
        # so cancel the login timer (ie: the challenge timeout) to keep it alive:
        self.network.cancel_verify_connection_accepted(proto)
        # acknowledge:
        proto.send_now(Packet(HELLO, self.make_hello(None)))
        authlog.info("registered session %r (uuid=%s) from %s",
                     session_name or "<unnamed>", uuid, getattr(proto._conn, "target", proto))
        return True

    def cleanup_protocol(self, protocol):
        if session := self._registered_protos.pop(protocol, None):
            self._unregister_session(session)
        return super().cleanup_protocol(protocol)

    def _unregister_session(self, session: Session) -> None:
        if registry := self.session_registry:
            try:
                registry.unregister(session)
            except Exception as e:
                authlog("unregister(%s) failed", session, exc_info=True)
                authlog.error("Error: session could not be unregistered")
                authlog.estr(e)

    def handle_stop_request(self, proto) -> None:
        socktype = get_socktype(proto)
        if socktype not in ("socket", "named-pipe"):
            # this includes ssh clients, as those connect via the unix domain socket
            msg = "proxy servers can only be stopped from local connections"
            log.warn(f"Warning: `stop` request denied for {socktype!r} connection")
            log.warn(f" {msg}")
            self.network.send_disconnect(proto, ConnectionMessage.PERMISSION_ERROR, msg)
            return
        if self.client_shutdown is None:
            default_can_stop = CAN_STOP_PROXY
            default_can_stop |= socktype in STOP_PROXY_SOCKET_TYPES
            default_can_stop |= (socktype in STOP_PROXY_AUTH_SOCKET_TYPES) and bool(proto.authenticators)
        else:
            default_can_stop = self.client_shutdown
        if not is_request_allowed(proto, "stop", default_can_stop):
            msg = "`stop` requests are not enabled for this proxy server connection"
            log.warn(f"Warning: {msg}")
            self.network.send_disconnect(proto, msg)
            return

        self._requests.add(proto)
        # send a hello back and the client should then send its "shutdown-server" packet
        capabilities = self.make_hello(None)
        proto.send_now(Packet(HELLO, capabilities))

        def force_exit_request_client() -> None:
            try:
                self._requests.remove(proto)
            except KeyError:
                pass
            if not proto.is_closed():
                self.network.send_disconnect(proto, "timeout")

        self.timeout_add(10 * 1000, force_exit_request_client)

    def proxy_auth(self, client_proto, c: typedict, auth_caps: dict) -> None:
        def disconnect(reason, *extras) -> None:
            log("disconnect(%s, %s)", reason, extras)
            self.network.send_disconnect(client_proto, reason, *extras)

        def nosession(*extras) -> None:
            disconnect(ConnectionMessage.SESSION_NOT_FOUND, *extras)

        # find the target server session:
        if not client_proto.authenticators:
            log.error("Error: the proxy server requires an authentication mode,")
            try:
                log.error(" client connection '%s' does not specify one", get_socktype(client_proto))
            except AttributeError:
                pass
            log.error(" use 'none' to disable authentication")
            nosession("no sessions found")
            return
        sessions: Session | bool | None = self._lookup_sessions(client_proto, c)
        if sessions is False:
            disconnect(ConnectionMessage.AUTHENTICATION_ERROR, "cannot access sessions")
            return
        authlog("proxy_auth(%s, {..}, %s) found sessions: %s", client_proto, auth_caps, sessions)
        if sessions is None:
            nosession("no sessions found")
            return
        self.proxy_session(client_proto, c, auth_caps, sessions)

    def _lookup_sessions(self, proto, client_caps: typedict | None = None):
        """
        Walk the protocol's authenticator chain and return the first non-None
        Session the configured registry returns. Returns False on registry
        error (caller should disconnect with AUTHENTICATION_ERROR), or None
        when no authenticator yielded a session.
        """
        registry = self.session_registry
        for authenticator in proto.authenticators:
            try:
                session = registry.lookup(authenticator, client_caps=client_caps)
            except Exception as e:
                authlog("registry %s lookup(%s) failed", registry, authenticator, exc_info=True)
                authlog.error("Error: failed to look up sessions for %s via %s", authenticator, registry)
                authlog.estr(e)
                return False
            authlog("%s.lookup(%s)=%s", registry, authenticator, session)
            if session:
                return session
        return None

    def proxy_session(self, client_proto, c: typedict, auth_caps: dict, sessions: Session,
                      started: tuple[Any, str, str] | None = None) -> None:
        def disconnect(reason, *extras) -> None:
            log("disconnect(%s, %s)", reason, extras)
            self.network.send_disconnect(client_proto, reason, *extras)

        def nosession(*extras) -> None:
            disconnect(ConnectionMessage.SESSION_NOT_FOUND, *extras)

        # `live` brokering: hand the existing registration connection over
        # to a ProxyInstance instead of dialing the server.
        if sessions.endpoint:
            self._broker_live_session(client_proto, c, auth_caps, sessions)
            return
        uid, gid, displays, env_options, session_options = sessions
        if POSIX:
            if getuid() == 0:
                if uid == 0 or gid == 0:
                    log.error("Error: proxy instances cannot run as root")
                    log.error(" use a different uid and gid (ie: nobody)")
                    disconnect(ConnectionMessage.AUTHENTICATION_ERROR, "cannot run proxy instances as root")
                    return
            else:
                uid = getuid()
                gid = getgid()
            username = get_username_for_uid(uid)
            password = None
            groups = get_groups(username)
            log("username(%i)=%s, groups=%s", uid, username, groups)
        else:
            # the auth module recorded the username we authenticate against
            assert client_proto.authenticators
            username = password = ""
            for authenticator in client_proto.authenticators:
                username = getattr(authenticator, "username", "")
                password = authenticator.get_password()
                if username:
                    break
        # ensure we don't loop back to the proxy:
        proxy_virtual_display = os.environ.get("DISPLAY", "")
        if proxy_virtual_display in displays:
            displays.remove(proxy_virtual_display)
        # remove proxy instance virtual displays:
        displays = [x for x in displays if not x.startswith(":proxy-")]
        # proxy sessions are non-interactive: prefer transports that don't
        # prompt (socket, then plain network), with ssh last since it may
        # require a password or a pinentry dialog.
        proxy_mode_order = {"socket": 0, "tcp": 1, "ssl": 2, "ws": 3, "wss": 4, "ssh": 5}

        def _mode_key(uri: str) -> tuple[int, int]:
            mode = uri.split(":", 1)[0] if "://" in uri else "socket"
            return proxy_mode_order.get(mode, 100), len(uri)
        displays = sorted(displays, key=_mode_key)
        # log("unused options: %s, %s", env_options, session_options)
        proc = None
        socket_path = None
        display = None
        sns = c.dictget("start-new-session")
        authlog("proxy_session: displays=%s, start_sessions=%s, start-new-session=%s",
                displays, self._start_sessions, sns)
        if not displays or sns:
            if not self._start_sessions:
                nosession("no displays found")
                return
            if started is None:
                def startup_failed() -> None:
                    if not client_proto.is_closed():
                        nosession("failed to start a new session")

                def start_session() -> None:
                    try:
                        result = self.start_new_session(username, password, uid, gid, sns, displays)
                        log("start_new_session%s=%s", (username, "..", uid, gid, sns, displays), result)
                    except Exception as e:
                        log("start_server_subprocess failed", exc_info=True)
                        log.error("Error: failed to start new session subprocess:")
                        log.estr(e)
                        self.idle_add(startup_failed)
                        return
                    self.idle_add(self.proxy_session, client_proto, c, auth_caps, sessions, result)

                start_thread(start_session, f"start_session({client_proto})")
                return
            if client_proto.is_closed():
                return
            proc, socket_path, display = started
        if display is None:
            display = typedict(c.dictget("session") or {}).strget("display")
            selected_display = sessions.selected_display
            authlog("proxy_session: proxy-virtual-display=%s (ignored), user specified display=%s, "
                    "selected=%s, found displays=%s",
                    proxy_virtual_display, display, selected_display, displays)
            if display and display == proxy_virtual_display:
                nosession("invalid display: proxy display")
                return
            if display:
                if display not in displays:
                    if selected_display in displays:
                        display = selected_display
                    elif f":{display}" in displays:
                        display = f":{display}"
                    else:
                        nosession(f"display {display!r} not found")
                        return
            elif len(displays) == 1 or selected_display in displays:
                # The registry can resolve one session with multiple transports.
                display = displays[0]
            else:
                nosession("please specify a display, more than one is available: " + csv(sorted(displays)))
                return

        connect = c.boolget("connect", True)
        # ConnectTestXpraClient doesn't want to connect to the real session either:
        ctr = c.strget("connect_test_request")
        log("connect=%s, connect_test_request=%s", connect, ctr)
        if not connect or ctr:
            log("proxy_session: not connecting to the session")
            hello = {"display": display}
            if socket_path:
                hello["socket-path"] = socket_path
            # echo mode if present:
            if mode := str(sns.get("mode", "")):
                hello["mode"] = mode
            client_proto.send_now(Packet(HELLO, hello))
            return

        def stop_server_subprocess() -> None:
            log("stop_server_subprocess() proc=%s", proc)
            stop_proc(proc, "server-subprocess")

        log("start_proxy(%s, {..}, %s) using server display at: %s", client_proto, auth_caps, display)

        opts = make_defaults_struct(username=username, uid=uid, gid=gid)
        opts.username = username
        try:
            disp_desc = parse_display_name(opts, display)
        except (InitException, InitExit, ValueError) as e:
            stop_server_subprocess()
            nosession("invalid display string")
            log.warn("Error: parsing failed for display string '%s':", display)
            for line in str(e).splitlines():
                log.warn(" %s", line)
            raise ValueError(f"parse error on {display!r}: {e}") from e
        if uid or gid:
            disp_desc["uid"] = uid
            disp_desc["gid"] = gid
        log("display description(%s) = %s", display, disp_desc)
        try:
            server_conn = connect_to(disp_desc)
        except Exception as e:
            log("cannot connect", exc_info=True)
            log.error("Error: cannot start proxy connection:")
            for x in str(e).splitlines():
                log.error(" %s", x)
            log.error(" connection definition:")
            print_nested_dict(disp_desc, prefix=" ", lchar="*", pad=20, print_fn=log.error)
            nosession("failed to connect to display")
            stop_server_subprocess()
            return
        log("server connection=%s", server_conn)

        cipher = cipher_mode = ""
        encryption_key = b""
        if auth_caps:
            if cipher := auth_caps.get("cipher"):
                from xpra.net.crypto import DEFAULT_MODE  # pylint: disable=import-outside-toplevel
                cipher_mode = auth_caps.get("cipher.mode", DEFAULT_MODE)
                encryption_key = self.get_encryption_key(client_proto.authenticators, client_proto.keyfile)

        use_thread = PROXY_INSTANCE_THREADED
        if not use_thread and PROXY_SSL_THREADED:
            client_socktype = get_socktype(client_proto)
            server_socktype = disp_desc["type"]
            if client_socktype in ("ssl", "wss", "ssh"):
                log.info("using threaded mode for %s client connection", client_socktype)
                use_thread = True
            elif server_socktype in ("ssl", "wss", "ssh"):
                log.info("using threaded mode for %s server connection", server_socktype)
                use_thread = True
        if use_thread:
            if env_options:
                log.warn("environment options are ignored in threaded mode")
            from xpra.server.proxy.instance_thread import ProxyInstanceThread
            pit = ProxyInstanceThread(session_options, self.pings,
                                      client_proto, server_conn,
                                      disp_desc, cipher, cipher_mode, encryption_key, c)
            pit.stopped = self.reap
            pit.run()
            self.instances[pit] = (False, display, None)
            return

        # this may block, so run it in a thread:
        def start_proxy_process() -> None:
            log("start_proxy_process()")
            message_queue = MQueue()
            client_conn = None
            process = None
            started = False
            try:
                # no other packets should be arriving until the proxy instance responds to the initial hello packet
                def unexpected_packet(packet) -> None:
                    if packet:
                        log.warn("Warning: received an unexpected packet")
                        log.warn(" from the proxy connection %s:", client_proto)
                        log.warn(" %s", repr_ellipsized(packet))
                        client_proto.close()

                client_conn = client_proto.steal_connection(unexpected_packet)
                client_state = client_proto.save_state()
                log("start_proxy_process(..) client connection=%s", client_conn)
                log("start_proxy_process(..) client state=%s", client_state)

                ioe = client_proto.wait_for_io_threads_exit(5 + self.network._socket_timeout)
                if not ioe:
                    log.error("Error: some network IO threads have failed to terminate")
                    client_proto.close()
                    return
                client_conn.set_active(True)
                from xpra.server.proxy.instance_process import ProxyInstanceProcess
                process = ProxyInstanceProcess(uid, gid, env_options, session_options, self.socket_dirs,
                                               self.pings,
                                               client_conn, disp_desc, client_state,
                                               cipher, cipher_mode, encryption_key, server_conn, c, message_queue)
                log("starting %s from pid=%s", process, os.getpid())
                self.instances[process] = (True, display, message_queue)
                process.start()
                started = True
                log("ProxyInstanceProcess started")
                popen = process._popen
                assert popen
                # when this process dies, run reap to update our list of proxy instances:
                get_child_reaper().add_process(popen, f"xpra-proxy-{display}",
                                               "xpra-proxy-instance", True, True, self.reap)
            except Exception as pie:
                log("start_proxy_process() failed", exc_info=True)
                log.error("Error starting proxy instance process:")
                log.estr(pie)
                # the child never started: drop the instance entry, no handover to signal
                if process is not None:
                    self.instances.pop(process, None)
            finally:
                # release our handle on the connections (the child has its own copy on success)
                if started:
                    log("handover complete: closing connection from proxy server")
                else:
                    log("closing connections after failed proxy instance startup")
                for conn in (client_conn, server_conn):
                    if conn:
                        try:
                            conn.close()
                        except OSError:
                            log("error closing %s", conn, exc_info=True)
                if started:
                    log("sending socket-handover-complete")
                    message_queue.put("socket-handover-complete")

        start_thread(start_proxy_process, f"start_proxy({client_proto})")

    def _broker_live_session(self, client_proto, c: typedict, auth_caps: dict, session: Session) -> None:
        """
        Hand the existing registration connection over to a brokering thread.
        The proxy stops processing packets on the registration proto,
        signals the server with a `handover` packet so it can hand its end
        to its local accept loop and immediately re-register,
        then runs a ProxyInstanceThread that adopts the existing proto.
        The client's hello is forwarded to the server through normal
        proxy mechanics, so the server produces a real hello response.
        """
        endpoint = session.endpoint
        if not endpoint or endpoint.is_closed():
            authlog.error("Error: live session %r has no usable endpoint", session.uuid)
            self.network.send_disconnect(client_proto, ConnectionMessage.SESSION_NOT_FOUND, "registered session is gone")
            return
        # Pop atomically so a second client cannot grab the same session
        # while we're brokering it. The server is expected to re-register
        # itself for the next client; if it never does, this session simply
        # disappears.
        self._unregister_session(session)
        self._registered_protos.pop(endpoint, None)

        authlog.info("brokering live session %r to %s",
                     session.session_name or session.uuid, get_socktype(client_proto))

        cipher = cipher_mode = ""
        encryption_key = b""
        if auth_caps:
            if cipher := auth_caps.get("cipher"):
                from xpra.net.crypto import DEFAULT_MODE  # pylint: disable=import-outside-toplevel
                cipher_mode = auth_caps.get("cipher.mode", DEFAULT_MODE)
                encryption_key = self.get_encryption_key(client_proto.authenticators, client_proto.keyfile)

        # the instance thread sends the `handover` packet to the registered server
        # before splicing packets through this connection:
        from xpra.server.proxy.instance_thread import ProxyInstanceThread
        disp_desc = {"type": get_socktype(endpoint), "display": session.session_name or session.uuid}
        pit = ProxyInstanceThread(session.session_options, self.pings,
                                  client_proto, endpoint._conn,
                                  disp_desc, cipher, cipher_mode, encryption_key, c,
                                  server_protocol=endpoint)
        pit.stopped = self.reap
        pit.run()
        self.instances[pit] = (False, session.session_name or session.uuid, None)

    def start_new_session(self, username: str, _password, uid: int, gid: int,
                          sess_options: dict, displays=()) -> tuple[Any, str, str]:
        log("start_new_session%s", (username, "..", uid, gid, sess_options, displays))
        sns = typedict(sess_options or {})
        mode = sns.strget("mode", "start")
        mode = MODE_ALIAS.get(mode, mode)
        if mode not in ("seamless", "desktop", "shadow", "monitor", "expand"):
            raise ValueError(f"invalid start-new-session mode {mode!r}")
        display = sns.strget("display")
        if display in displays:
            raise ValueError(f"display {display} is already active!")
        log("starting new server subprocess: mode=%s, display=%s", mode, display)
        args: list[str] = []
        if display:
            args = [display]
        # A root proxy must not read configuration files controlled by the session user.
        if POSIX and getuid() == 0:
            if uid <= 0 or gid <= 0:
                raise PermissionError("a root proxy requires a non-root session uid and gid")
            opts = make_defaults_struct()
        else:
            opts = make_defaults_struct(username=username, uid=uid, gid=gid)
        for k, v in sns.items():
            k = bytestostr(k)
            if k in ("mode", "display"):
                continue  # those special attributes have been consumed already
            if k not in PROXY_START_OVERRIDABLE_OPTIONS:
                log.warn("Warning: ignoring invalid start override")
                log.warn(" %s=%s", safe_override_log_value(k), safe_override_log_value(v))
                continue
            vt = OPTION_TYPES[k]
            try:
                if vt is str:
                    v = bytestostr(v)
                elif vt is bool:
                    v = str_to_bool(v)
                elif vt is int:
                    v = int(v)
                elif vt is list:
                    v = list(bytestostr(x) for x in v)
            except ValueError:
                log("start_new_session: override option %s", safe_override_log_value(k))
                log.warn("Warning: ignoring invalid value %s for %s (%s)", safe_override_log_value(v), safe_override_log_value(k), vt)
                continue
            values = v if isinstance(v, list) else [v]
            if any(isinstance(x, str) and any(ord(c) < 32 or ord(c) == 127 for c in x) for x in values):
                # these values end up on the new server's command line and in its saved config file:
                log.warn("Warning: ignoring start override with control characters for %s", safe_override_log_value(k))
                continue
            if v is not None:
                fn = k.replace("-", "_")
                curr = getattr(opts, fn, None)
                if curr != v:
                    log("start override: %24s=%-24s (default=%s)", safe_override_log_value(k), safe_override_log_value(v), safe_override_log_value(curr))
                    setattr(opts, fn, v)
                else:
                    log("start override: %24s=%-24s (unchanged)", safe_override_log_value(k), safe_override_log_value(v))
            else:
                log("start override: %24s=%-24s (invalid, unchanged)", safe_override_log_value(k), safe_override_log_value(v))
        opts.attach = False
        opts.start_via_proxy = False
        env = get_proxy_env()
        cwd = None
        if uid > 0:
            cwd = get_home_for_uid(uid) or None
            if not cwd or not os.path.exists(cwd):
                import tempfile
                cwd = tempfile.gettempdir()
        log("starting new server subprocess: options=%s", opts)
        log("env=%s", env)
        log("args=%s", args)
        log("cwd=%s", cwd)
        proc, socket_path, display = start_server_subprocess(sys.argv[0], args,
                                                             mode, opts, username, uid, gid, env, cwd)
        if proc:
            get_child_reaper().add_process(proc, "server-%s" % (display or socket_path), f"xpra {mode}", True, True)
        log("start_new_session(..) pid=%s, socket_path=%s, display=%s, ", proc.pid, socket_path, display)
        return proc, socket_path, display

    def reap(self, *args) -> None:
        log("reap%s", args)
        dead = []
        for instance in tuple(self.instances.keys()):
            # instance is a process
            if not instance.is_alive():
                dead.append(instance)
        log("reap%s dead processes: %s", args, dead or None)
        for p in dead:
            del self.instances[p]

    def get_threaded_info(self, proto, **kwargs) -> dict[str, Any]:
        authenticated = bool(proto and proto.authenticators)
        if not authenticated:
            info = self.get_minimal_server_info()
        else:
            # only show more info if we have authenticated
            # as the user running the proxy server process:
            info = super().get_threaded_info(proto, **kwargs)
            sessions = self._lookup_sessions(proto)
            if sessions and sessions is not False:
                uid, gid = sessions.uid, sessions.gid
                if not POSIX or (uid == getuid() and gid == getgid()):
                    self.reap()
                    i = 0
                    instances = dict(self.instances)
                    instances_info = {}
                    for proxy_instance, v in instances.items():
                        isprocess, d, _ = v
                        iinfo = {
                            "display": d,
                            "live": proxy_instance.is_alive(),
                        }
                        if isprocess:
                            iinfo.update({
                                "pid": proxy_instance.pid,
                            })
                        else:
                            iinfo.update(proxy_instance.get_info())
                        instances_info[i] = iinfo
                        i += 1
                    info["instances"] = instances_info
                    info["proxies"] = len(instances)
        if registry := self.session_registry:
            info.update(registry.get_info())
        info.setdefault("server", {})["type"] = "Python/GLib/proxy"
        return info
