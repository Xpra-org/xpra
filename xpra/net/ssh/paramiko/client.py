# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import re
import sys
from time import sleep, monotonic
from typing import Any, NoReturn
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

from xpra.net.ssh.paramiko.util import (
    keymd5, get_key_fingerprints, get_sha256_fingerprint_for_key, load_private_key, SSHSocketConnection,
)
from xpra.scripts.main import InitException, InitExit
from xpra.scripts.args import shellquote
from xpra.net.connect import host_target_string
from xpra.platform.paths import get_ssh_known_hosts_files
from xpra.platform.info import get_username
from xpra.util.parsing import TRUE_OPTIONS, str_to_bool
from xpra.scripts.pinentry import input_pass, confirm
from xpra.net.ssh.util import get_default_keyfiles
from xpra.net.bytestreams import SOCKET_TIMEOUT
from xpra.exit_codes import ExitCode
from xpra.util.io import stderr_print, umask_context
from xpra.common import noerr, noop
from xpra.os_util import WIN32
from xpra.util.str_fn import csv
from xpra.util.env import envint, envbool, envfloat, first_time
from xpra.log import Logger

# pylint: disable=import-outside-toplevel

log = Logger("network", "ssh")

from paramiko.ssh_exception import SSHException, BadAuthenticationType, ProxyCommandFailure  # noqa: E402
from paramiko.transport import Transport  # noqa: E402
from paramiko import SSHConfig  # noqa: E402

WINDOW_SIZE = envint("XPRA_SSH_WINDOW_SIZE", 2 ** 27 - 1)
TIMEOUT = envint("XPRA_SSH_TIMEOUT", 60)

VERIFY_HOSTKEY = envbool("XPRA_SSH_VERIFY_HOSTKEY", True)
VERIFY_STRICT = envbool("XPRA_SSH_VERIFY_STRICT", False)
ADD_KEY = envbool("XPRA_SSH_ADD_KEY", True)
# which authentication mechanisms are enabled with paramiko:
NONE_AUTH = envbool("XPRA_SSH_NONE_AUTH", True)
PASSWORD_AUTH = envbool("XPRA_SSH_PASSWORD_AUTH", True)
AGENT_AUTH = envbool("XPRA_SSH_AGENT_AUTH", True)
KEY_AUTH = envbool("XPRA_SSH_KEY_AUTH", True)
FILTER_AUTH = envbool("XPRA_SSH_FILTER_AUTH", True)
PASSWORD_RETRY = envint("XPRA_SSH_PASSWORD_RETRY", 2)
SSH_AGENT = envbool("XPRA_SSH_AGENT", False)
BANNER = envbool("XPRA_SSH_BANNER", True)
assert PASSWORD_RETRY >= 0
LOG_FAILED_CREDENTIALS = envbool("XPRA_LOG_FAILED_CREDENTIALS", False)
TEST_COMMAND_TIMEOUT = envint("XPRA_SSH_TEST_COMMAND_TIMEOUT", 10)
EXEC_STDOUT_TIMEOUT = envfloat("XPRA_SSH_EXEC_STDOUT_TIMEOUT", 2)
EXEC_STDERR_TIMEOUT = envfloat("XPRA_SSH_EXEC_STDERR_TIMEOUT", 0)

MSYS_DEFAULT_PATH = os.environ.get("XPRA_MSYS_DEFAULT_PATH", "/mingw64/bin/xpra")
CYGWIN_DEFAULT_PATH = os.environ.get("XPRA_CYGWIN_DEFAULT_PATH", "/cygdrive/c/Program Files/Xpra/Xpra_cmd.exe")
DEFAULT_WIN32_INSTALL_PATH = "C:\\Program Files\\Xpra"
# use our own agent forwarding handler instead of paramiko's `AgentRequestHandler`,
# which cannot relay agent requests on MS Windows, see #4353
AGENT_OVERRIDE = envbool("XPRA_SSH_AGENT_OVERRIDE", WIN32)

PARAMIKO_SESSION_LOST = "No existing session"

WIN32_REGISTRY_QUERY = "REG QUERY \"HKEY_LOCAL_MACHINE\\Software\\Xpra\" /v InstallPath"

AUTH_MODES: Sequence[str] = os.environ.get("XPRA_PARAMIKO_AUTH_MODES", "none,agent,publickey,password").split(",")

if BANNER:
    from paramiko import auth_handler

    class AuthHandlerOverride(auth_handler.AuthHandler):

        def _parse_userauth_banner(self, m):
            banner = m.get_string()
            self.banner = banner
            if banner:
                try:
                    text = banner.decode("utf8")
                except UnicodeDecodeError:
                    text = repr(banner)
                log.info("SSH Authentication Banner:")
                for msg in text.splitlines():
                    log.info(f" {msg!r}")

    auth_handler.AuthHandler = AuthHandlerOverride
    from paramiko import transport
    transport.AuthHandler = AuthHandlerOverride


class SSHProxyCommandConnection(SSHSocketConnection):
    def __init__(self, ssh_channel, peername, target, info):
        super().__init__(ssh_channel, None, "", peername, target, info)
        self.process = None

    def error_is_closed(self, e) -> bool:
        if p := self.process:
            # if the process has terminated,
            # then the connection must be closed:
            if p[0].poll() is not None:
                return True
        return super().error_is_closed(e)

    def get_socket_info(self) -> dict[str, Any]:
        p = self.process
        if not p:
            return {}
        proc, _ssh, cmd = p
        return {
            "process": {
                "pid": proc.pid,
                "returncode": proc.returncode,
                "command": cmd,
            }
        }

    def close(self) -> None:
        try:
            super().close()
        except OSError:
            # this can happen if the proxy command gets a SIGINT,
            # it's closed already and we don't care
            log("SSHProxyCommandConnection.close()", exc_info=True)


def nolookup(*_args, **_kwargs) -> dict:
    return {}


def safe_lookup(config_obj, hostname: str) -> dict:
    try:
        _lookup = getattr(config_obj, "_lookup", nolookup)
        import paramiko
        # older versions don't have the same signature for `_lookup`:
        if getattr(paramiko, "__version_info__", (0, )) >= (3, 3):
            # completely duplicate the paramiko logic since they're unwilling to merge a trivial change :(
            options = _lookup(hostname=hostname)
            # Inject HostName if it was not set (this used to be done incidentally
            # during tokenization, for some reason).
            if "hostname" not in options:
                options["hostname"] = hostname
            # Handle canonicalization
            canon = options.get("canonicalizehostname", None) in ("yes", "always")
            maxdots = int(options.get("canonicalizemaxdots", 1))
            if canon and hostname.count(".") <= maxdots:
                # NOTE: OpenSSH manpage does not explicitly state this, but its
                # implementation for CanonicalDomains is 'split on any whitespace'.
                domains = options.get("canonicaldomains", "").split()
                hostname = config_obj.canonicalize(hostname, options, domains)
                # Overwrite HostName again here (this is also what OpenSSH does)
                options["hostname"] = hostname
                options = _lookup(hostname, options, canonical=True, final=True)
            else:
                options = _lookup(hostname, options, canonical=False, final=True)
        else:
            options = config_obj.lookup(hostname)
        return dict(options or {})
    except ImportError as e:
        log("%s.lookup(%s)", config_obj, hostname, exc_info=True)
        log.warn(f"Warning: unable to load SSH host config for {hostname!r}:")
        log.warn(f" {e}")
        if isinstance(e, ModuleNotFoundError):
            log.warn(" (looks like a 'paramiko' distribution packaging issue)")
    except KeyError as e:
        log("%s.lookup(%s)", config_obj, hostname, exc_info=True)
        log.info(f"paramiko ssh config lookup error for host {hostname!r}")
        if first_time("paramiko-#2338"):
            log.info(" %s: %s", type(e), e)
            log.info(" the paramiko project looks unmaintained:")
            log.info(" https://github.com/paramiko/paramiko/pull/2338")
    return {}


def load_ssh_config() -> SSHConfig:
    ssh_config = SSHConfig()
    etc = "etc" if sys.prefix == "/usr" else sys.prefix + "/etc"
    for config_file in (
            f"{etc}/ssh/ssh_config",
            os.path.expanduser("~/.ssh/config"),
    ):
        if not os.path.exists(config_file):
            continue
        with open(config_file, encoding="utf8") as f:
            try:
                ssh_config.parse(f)
            except Exception as e:
                log(f"parse({config_file})", exc_info=True)
                log.error(f"Error parsing {config_file!r}:")
                log.estr(e)
        log(f"parsed ssh config {config_file!r}")
    try:
        log("%i hosts found", len(ssh_config.get_hostnames()))
    except KeyError:
        pass
    return ssh_config


def stripped_config(config: dict, key: str, default_value):
    # paramiko does not strip comments from configs:
    # https://github.com/Xpra-org/xpra/issues/4503
    value = config.get(key, default_value)
    if isinstance(value, str):
        value = value.split("#", 1)[0]
    elif isinstance(value, list):
        value = [str(v).split("#", 1)[0] for v in value]
    return value


def parse_proxyjump(value: str) -> list[dict]:
    # parse an OpenSSH `ProxyJump` value into an ordered list of jump host descriptors.
    # the value is a comma separated list of `[user@]host[:port]` entries;
    # the special value `none` (or an empty string) disables jumping.
    jumphosts: list[dict] = []
    value = (value or "").split("#", 1)[0].strip()
    if not value or value.lower() == "none":
        return jumphosts
    for hop in value.split(","):
        hop = hop.strip()
        if not hop:
            continue
        username, sep, hostpart = hop.rpartition("@")
        if not sep:
            username = ""
        host = hostpart
        port = 0
        portstr = ""
        if host.startswith("["):
            # bracketed (IPv6) literal: `[addr]` or `[addr]:port`
            end = host.find("]")
            if end >= 0:
                rest = host[end + 1:]
                host = host[1:end]
                if rest.startswith(":"):
                    portstr = rest[1:]
        elif host.count(":") == 1:
            host, _, portstr = host.rpartition(":")
        if portstr:
            try:
                port = int(portstr)
            except ValueError:
                raise InitExit(ExitCode.SSH_FAILURE, f"invalid port in ProxyJump host {hop!r}") from None
        jumphosts.append({"host": host, "port": port, "username": username})
    return jumphosts


def connect_to(display_desc: dict, debug_cb: Callable = noop) -> SSHSocketConnection:
    """
    `debug_cb(message)` is called with progress messages during connection setup,
    so that callers can surface them (ie: client splash screen, launcher status line).
    """
    log(f"connect_to({display_desc})")
    # plain socket attributes:
    host: str = display_desc["host"]
    port: int = display_desc.get("port", 0)
    # ssh and command attributes:
    default_username = get_username()
    username = display_desc.get("username", "")
    if "proxy_host" in display_desc:
        display_desc.setdefault("proxy_username", get_username())
    password: str = display_desc.get("password", "")
    remote_xpra = display_desc["remote_xpra"]
    proxy_command: Sequence[str] = display_desc["proxy_command"]  # ie: ["_proxy_start"]
    socket_dirs: list[str] = list(display_desc.get("socket_dirs", ()))
    socket_dir: str = display_desc.get("socket_dir", "")
    if socket_dir and socket_dir not in socket_dirs:
        socket_dirs.insert(0, socket_dir)
    display: str = display_desc.get("display", "")
    display_as_args: list[str] = display_desc["display_as_args"]  # ie: "--start=xterm :10"
    paramiko_config: dict = display_desc.copy()
    paramiko_config.update(display_desc.get("paramiko-config", {}))

    def fail(msg: str) -> NoReturn:
        log("connect_to(%s)", display_desc, exc_info=True)
        raise InitExit(ExitCode.SSH_FAILURE, msg) from None

    ssh_config = load_ssh_config()

    def ssh_lookup(key) -> dict:
        return safe_lookup(ssh_config, key)

    host_config: dict = ssh_lookup("*")
    host_config.update(ssh_lookup(host))
    log(f"host_config({host})={host_config}")

    # paramiko does not strip comments from configs:
    # https://github.com/Xpra-org/xpra/issues/4503
    def safeget(key: str, default_value: str | int | list) -> Any:
        return stripped_config(host_config, key, default_value)

    def configvalue(key: str, default_value):
        # if the paramiko config has a setting, honour it:
        if paramiko_config and key in paramiko_config:
            return paramiko_config.get(key)
        # fallback to the value from the host config:
        return safeget(key, default_value)

    def configbool(key: str, default_value=True) -> bool:
        return str_to_bool(configvalue(key, default_value), default_value)

    def get_keyfiles(config_name="key") -> list[str]:
        keyfiles: list[str] = safeget("identityfile", [])
        if keyfile := paramiko_config.get(config_name, ""):
            keyfiles.insert(0, keyfile)
        if not configbool("identitiesonly", False):
            keyfiles += get_default_keyfiles()
        return keyfiles

    if host_config:
        log(f"got host config for {host!r}: {host_config}")
        host = safeget("hostname", host)
        # don't override the username specified on the display string
        username = username or safeget("user", username) or default_username
        port = port or safeget("port", port) or 22
        paramiko_config["port"] = port  # ensure paramiko_config has the same port
        try:
            port = int(port)
        except (TypeError, ValueError):
            raise InitExit(ExitCode.SSH_FAILURE, f"invalid ssh port specified: {port!r}") from None
        if proxycommand := host_config.get("proxycommand", ""):
            log(f"found proxycommand={proxycommand!r} for host {host!r}")
            debug_cb(f"connecting to {host} using proxy command")
            from paramiko import ProxyCommand
            sock = ProxyCommand(proxycommand)
            log(f"ProxyCommand({proxycommand})={sock}")
            from xpra.util.child_reaper import get_child_reaper
            cmd = getattr(sock, "cmd", [])

            def proxycommand_ended(proc) -> None:
                log(f"proxycommand_ended({proc}) exit code={proc.poll()}")

            get_child_reaper().add_process(sock.process, "paramiko-ssh-client", cmd, True, True,
                                           callback=proxycommand_ended)
            proxy_keys = get_keyfiles("proxy_key")
            log(f"{proxy_keys=}")
            from paramiko.client import SSHClient
            ssh_client = SSHClient()
            ssh_client.load_system_host_keys()
            log("ssh proxy command connect to %s", (host, port, sock))
            ssh_client.connect(host, port, sock=sock)
            transport = ssh_client.get_transport()
            do_connect_to(transport, host, port,
                          username, password,
                          host_config,
                          proxy_keys,
                          paramiko_config,
                          debug_cb=debug_cb)
            chan = run_remote_xpra(transport, proxy_command, remote_xpra, socket_dirs, display_as_args, paramiko_config,
                                   debug_cb=debug_cb)
            peername = (host, port)
            conn = SSHProxyCommandConnection(chan, peername, peername, {"host": host, "port": port})
            conn.target = host_target_string("ssh", username, host, port or 22, display)
            conn.timeout = SOCKET_TIMEOUT
            if not display_desc.get("ssh_command"):
                conn.start_stderr_reader()
            conn.process = (sock.process, "ssh", cmd)
            from xpra.net import bytestreams
            bytestreams.CLOSED_EXCEPTIONS = tuple(list(bytestreams.CLOSED_EXCEPTIONS) + [ProxyCommandFailure])
            return conn

    keys = get_keyfiles()
    from xpra.net.socket_util import socket_connect

    def hop_keyfiles(hop_config: dict, keyfile: str) -> list[str]:
        keyfiles = list(stripped_config(hop_config, "identityfile", []))
        if keyfile:
            keyfiles.insert(0, keyfile)
        if not str_to_bool(stripped_config(hop_config, "identitiesonly", False), False):
            keyfiles += get_default_keyfiles()
        return keyfiles

    def connect_jumphosts(jumphosts: list[dict]):
        # connect through each jump host in turn, chaining `direct-tcpip` channels,
        # and return the transport of the last jump host:
        transport = None
        for hop in jumphosts:
            hop_host = hop["host"]
            hop_config = ssh_lookup("*")
            hop_config.update(ssh_lookup(hop_host))
            real_host = stripped_config(hop_config, "hostname", hop_host)
            hop_username = hop.get("username") or stripped_config(hop_config, "user", "") or default_username
            hop_port = hop.get("port") or stripped_config(hop_config, "port", 0) or 22
            try:
                hop_port = int(hop_port)
            except (TypeError, ValueError):
                raise InitExit(ExitCode.SSH_FAILURE,
                               f"invalid ssh port for jump host {hop_host!r}: {hop_port!r}") from None
            keyfiles = hop_keyfiles(hop_config, hop.get("key", ""))
            if transport is None:
                log("opening socket connection to jump host %r:%i", real_host, hop_port)
                debug_cb(f"connecting to jump host {real_host}:{hop_port}")
                sock = socket_connect(real_host, hop_port)
                if not sock:
                    fail(f"SSH proxy transport failed to connect to {real_host}:{hop_port}")
            else:
                log("opening proxy channel to jump host %r:%i", real_host, hop_port)
                debug_cb(f"connecting to jump host {real_host}:{hop_port}")
                sock = transport.open_channel("direct-tcpip", (real_host, hop_port), ("localhost", 0))
            transport = do_connect(sock, real_host, hop_port,
                                   hop_username, hop.get("password", ""),
                                   hop_config, keyfiles, paramiko_config, debug_cb=debug_cb)
        return transport

    def connect_via_jumphosts(jumphosts: list[dict]):
        middle_transport = connect_jumphosts(jumphosts)
        log("opening channel to %r:%i through %i jump host(s)", host, port, len(jumphosts))
        debug_cb(f"connecting to {host}:{port}")
        chan_to_target = middle_transport.open_channel("direct-tcpip", (host, port), ("localhost", 0))
        transport = do_connect(chan_to_target, host, port,
                               username or default_username, password,
                               host_config, keys, paramiko_config, debug_cb=debug_cb)
        chan = run_remote_xpra(transport, proxy_command, remote_xpra, socket_dirs, display_as_args, paramiko_config,
                               debug_cb=debug_cb)
        first = jumphosts[0]
        first_port = int(first.get("port") or 22)
        peername = (first["host"], first_port)
        conn = SSHProxyCommandConnection(chan, peername, peername, {"host": first["host"], "port": first_port})
        to_str = host_target_string("ssh", username or default_username, host, port, display)
        via_str = " via ".join(
            host_target_string("ssh", hop.get("username", ""), hop["host"], int(hop.get("port") or 22))
            for hop in jumphosts
        )
        conn.target = f"{to_str} via {via_str}"
        conn.timeout = SOCKET_TIMEOUT
        if not display_desc.get("ssh_command"):
            conn.start_stderr_reader()
        return conn

    # an explicit proxy host (from the connection URI / launcher) takes precedence,
    # just like an explicit `-o ProxyCommand` overrides a config `ProxyJump` with the native ssh client:
    if "proxy_host" in display_desc:
        return connect_via_jumphosts([{
            "host": display_desc["proxy_host"],
            "port": int(display_desc.get("proxy_port", 22)),
            "username": display_desc.get("proxy_username", username) or default_username,
            "password": display_desc.get("proxy_password", password),
            "key": display_desc.get("proxy_key", ""),
        }])

    if jumphosts := parse_proxyjump(configvalue("proxyjump", "") or ""):
        log(f"found ProxyJump jump hosts for {host!r}: {jumphosts}")
        return connect_via_jumphosts(jumphosts)

    # plain TCP connection to the server,
    # we open it then give the socket to paramiko:
    auth_modes = get_auth_modes(paramiko_config, host_config, password)
    log(f"authentication modes={auth_modes}")
    sock = None
    transport = None
    sockname = host
    username = username or default_username
    peername = ()
    port = port or 22
    while not transport:
        log("opening socket connection to %r:%i", host, port)
        debug_cb(f"connecting to {host}:{port}")
        sock = socket_connect(host, port)
        if not sock:
            fail(f"SSH failed to connect to {host}:{port}")
        sockname = sock.getsockname()
        peername = sock.getpeername()
        log(f"paramiko socket_connect: sockname={sockname}, peername={peername}")
        try:
            transport = do_connect(sock, host, port,
                                   username, password,
                                   host_config,
                                   keys,
                                   paramiko_config,
                                   auth_modes,
                                   debug_cb=debug_cb)
        except SSHAuthenticationError as e:
            log(f"paramiko authentication errors on socket {sock} with modes {auth_modes}: {e.errors}",
                exc_info=True)
            pw_errors = []
            for errs in e.errors.values():
                pw_errors += errs
            if ("publickey" in auth_modes or "agent" in auth_modes) and PARAMIKO_SESSION_LOST in pw_errors:
                # try connecting again but without 'key' and 'agent' authentication:
                # see https://github.com/Xpra-org/xpra/issues/3223
                for m in ("publickey", "agent"):
                    try:
                        auth_modes.remove(m)
                    except KeyError:
                        pass
                log.info(f"retrying SSH authentication with modes {csv(auth_modes)}")
                continue
            raise
        finally:
            if sock and not transport:
                noerr(sock.shutdown)
                noerr(sock.close)
                sock = None

    remote_port: int = display_desc.get("remote_port", 0)
    if remote_port:
        # we want to connect directly to a remote port,
        # we don't need to run a command
        debug_cb(f"opening channel to port {remote_port}")
        chan = transport.open_channel("direct-tcpip", ("localhost", remote_port), ('localhost', 0))
        log(f"direct channel to remote port {remote_port} : {chan}")
    else:
        chan = run_remote_xpra(transport, proxy_command, remote_xpra,
                               socket_dirs, display_as_args, paramiko_config, debug_cb=debug_cb)
    conn = SSHSocketConnection(chan, sock, sockname, peername, (host, port), {"host": host, "port": port})
    conn.target = host_target_string("ssh", username, host, port, display)
    conn.timeout = SOCKET_TIMEOUT
    if not display_desc.get("ssh_command"):
        conn.start_stderr_reader()
    log(f"paramiko.client.connect_to({display_desc})={conn}")
    return conn


def run_command(display_desc: dict) -> int:
    from xpra.net.ssh.command import copy_output
    conn = connect_to(display_desc | {"ssh_command": True})
    chan = conn._socket
    transport = chan.get_transport()
    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            chan.settimeout(None)
            chan.shutdown_write()
            stderr = executor.submit(copy_output, chan.recv_stderr, sys.stderr)
            copy_output(chan.recv, sys.stdout)
            stderr.result()
            code = chan.recv_exit_status()
            return code if code >= 0 else int(ExitCode.SSH_FAILURE)
        finally:
            conn.close()
            transport.close()


def get_auth_modes(paramiko_config, host_config: dict, password: str) -> list[str]:
    def configvalue(key: str):
        # if the paramiko config has a setting, honour it:
        if paramiko_config and key in paramiko_config:
            return paramiko_config.get(key)
        # fallback to the value from the host config:
        return host_config.get(key)

    def configbool(key: str, default_value=True) -> bool:
        return str_to_bool(configvalue(key), default_value)

    if auth_str := configvalue("auth"):
        return auth_str.split("+")
    auth = []
    identitiesonly = configbool("identitiesonly", False)
    if not identitiesonly:
        if configbool("noneauthentication", NONE_AUTH):
            auth.append("none")
        if password and configbool("passwordauthentication", PASSWORD_AUTH):
            auth.append("password")
    if configbool("agentauthentication", AGENT_AUTH):
        auth.append("agent")
    # Some people do two-factor using KEY_AUTH to kick things off, so this happens first
    if configbool("keyauthentication", KEY_AUTH):
        auth.append("publickey")
    if not identitiesonly and not password and configbool("passwordauthentication", PASSWORD_AUTH):
        auth.append("password")
    return auth


class IAuthHandler:
    def __init__(self, password):
        self.authcount = 0
        self.password = password

    def handle_request(self, title: str, instructions, prompt_list) -> list:
        log("handle_request%s counter=%i", (title, instructions, prompt_list), self.authcount)
        p = []
        for pent in prompt_list:
            if self.password:
                p.append(self.password)
                self.password = None
            else:
                p.append(input_pass(pent[0]))
        self.authcount += 1
        log(f"handle_request(..) returning {len(p)} values")
        return p


def do_connect(chan, host: str, port: int,
               username: str, password: str,
               host_config: dict, keyfiles: list[str], paramiko_config: dict, auth_modes=AUTH_MODES,
               debug_cb: Callable = noop):
    transport = Transport(chan)
    transport.use_compression(False)
    log("SSH transport %s", transport)
    debug_cb("SSH negotiation")
    try:
        transport.start_client()
    except SSHException as e:
        log("SSH negotiation failed", exc_info=True)
        raise InitExit(ExitCode.SSH_FAILURE, "SSH negotiation failed: %s" % e) from None
    return do_connect_to(transport, host, port,
                         username, password,
                         host_config, keyfiles, paramiko_config, auth_modes, debug_cb=debug_cb)


def do_connect_to(transport, host: str, port: int,
                  username: str, password: str,
                  host_config, keyfiles: Sequence[str], paramiko_config: dict, auth_modes=AUTH_MODES,
                  debug_cb: Callable = noop):
    AuthenticationManager(transport, host, port,
                          username, password, host_config, keyfiles, paramiko_config, auth_modes,
                          debug_cb=debug_cb).run()
    return transport


def load_host_keys() -> tuple[str, Any]:   # returns a HostKeys object
    from paramiko.hostkeys import HostKeys
    host_keys = HostKeys()
    host_keys_filename = ""
    known_hosts_files = get_ssh_known_hosts_files()
    for known_hosts in known_hosts_files:
        host_keys.clear()
        try:
            path = os.path.expanduser(known_hosts)
            if os.path.exists(path):
                host_keys.load(path)
                log("HostKeys.load(%s) successful", path)
                host_keys_filename = path
                break
        except OSError:
            log("HostKeys.load(%s)", known_hosts, exc_info=True)
    log("host keys=%s", host_keys)
    return host_keys_filename, host_keys


def lookup_host_keys(host_keys, host: str) -> dict:
    # `HostKeys.lookup` returns `None` if the host is not found,
    # and a `SubDict` - which is a `Mapping` but not a `dict` - if it is found,
    # so convert it to a real `dict`:
    try:
        return dict(host_keys.lookup(host) or {})
    except Exception:
        log("%s.lookup(%s)", host_keys, host, exc_info=True)
        return {}


def verify_hostkey(host: str, host_key, verifyhostkeydns: bool, stricthostkeychecking: bool, addkey: bool) -> str:
    host_keys_filename, host_keys = load_host_keys()
    # OpenSSH stores hostnames in lowercase, but paramiko's lookup is case-sensitive
    # (try the original case as well: we may have saved it that way)
    lhost = host.lower()
    keys = lookup_host_keys(host_keys, lhost) or lookup_host_keys(host_keys, host)
    known_host_key = keys.get(host_key.get_name())

    def keyname() -> str:
        return host_key.get_name().replace("ssh-", "")

    if known_host_key and host_key == known_host_key:
        assert host_key
        log("%s host key '%s' OK for host '%s'", keyname(), keymd5(host_key), host)
        return ""

    dnscheck = ""
    if verifyhostkeydns:
        try:
            from xpra.net.ssh.sshfp import check_host_key
            dnscheck = check_host_key(host, host_key)
        except ImportError as e:
            log("verifyhostkeydns failed", exc_info=True)
            log.info("cannot check SSHFP DNS records")
            log.info(" %s", e)
    log("dnscheck=%s", dnscheck)

    def adddnscheckinfo(q: list[str]):
        if dnscheck is not True:
            if dnscheck:
                q.append("SSHFP validation failed:")
                q.append(str(dnscheck))
            else:
                q.append("SSHFP validation failed")

    if dnscheck is True:
        # DNSSEC provided a matching record
        log.info("found a valid SSHFP record for host %s", host)
    elif known_host_key:
        log.warn("Warning: SSH server key mismatch")
        qinfo: list[str] = [
            "WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!",
            "IT IS POSSIBLE THAT SOMEONE IS DOING SOMETHING NASTY!",
            "Someone could be eavesdropping on you right now (man-in-the-middle attack)!",
            "It is also possible that a host key has just been changed.",
            f"The fingerprint for the {keyname()} key sent by the remote host is",
            keymd5(host_key),
        ]
        adddnscheckinfo(qinfo)
        if stricthostkeychecking:
            log.warn("Host key verification failed.")
            # TODO: show alert with no option to accept key
            qinfo += [
                "Please contact your system administrator.",
                "Add correct host key to get rid of this message.",
                f"Offending {keyname()} key in {host_keys_filename}",
                f"ECDSA host key for {keyname()} has changed and you have requested strict checking.",
            ]
            stderr_print(os.linesep.join(qinfo))
            return "SSH Host key has changed"
        if not confirm(qinfo):
            return "SSH Host key has changed"
        log.info("host key confirmed")
    else:
        assert (not keys) or (host_key.get_name() not in keys)
        if not keys:
            log.warn("Warning: unknown SSH host '%s'", host)
        else:
            log.warn("Warning: unknown %s SSH host key", keyname())
        qinfo = [
            f"The authenticity of host {host!r} can't be established.",
            f"{keyname()} key fingerprint is",
            keymd5(host_key),
        ]
        adddnscheckinfo(qinfo)
        if not confirm(qinfo):
            return f"Unknown SSH host {host!r}"
        log.info("host key confirmed")
    if not addkey:
        # we're done!
        return ""
    known_hosts_files = get_ssh_known_hosts_files()
    if not known_hosts_files:
        # we can't save it
        return ""
    if addkey:
        host_keys.add(lhost, host_key.get_name(), host_key)
        save_host_key(host_keys, host_keys_filename)
    return ""


def save_host_key(host_keys, host_keys_filename: str) -> None:
    filenames = [host_keys_filename] if host_keys_filename else []
    for known_hosts in get_ssh_known_hosts_files():
        filename = os.path.expanduser(known_hosts)
        if filename not in filenames:
            filenames.append(filename)
    # prefer the files that already exist,
    # only create a new one if we have to:
    existing = [filename for filename in filenames if os.path.exists(filename)]
    missing = [filename for filename in filenames if filename not in existing]
    log(f"save_host_key: {existing=}, {missing=}")
    for filename in existing + missing:
        try:
            log(f"adding key to {filename!r}")
            if not os.path.exists(filename):
                keys_dir = os.path.dirname(filename)
                if not os.path.exists(keys_dir):
                    log(f"creating keys directory {keys_dir!r}")
                    os.mkdir(keys_dir, 0o700)
                elif not os.path.isdir(keys_dir):
                    log.warn(f"Warning: {keys_dir!r} is not a directory")
                    log.warn(f" key not saved to {filename!r}")
                    continue
                log(f"creating known host file {filename!r}")
                with umask_context(0o133):
                    with open(filename, "ab+"):
                        log(f"{filename!r} has been created")
            host_keys.save(filename)
            return
        except OSError as e:
            log(f"failed to add key to {filename!r}", exc_info=True)
            log.error(f"Error adding key to {filename!r}")
            log.error(f" {e}")


class AuthenticationManager:
    def __init__(self, transport, host: str, port: int, username: str, password: str,
                 host_config, keyfiles: Sequence[str], paramiko_config: dict, auth_modes=AUTH_MODES,
                 debug_cb: Callable = noop):
        log("AuthenticationManager%s",
            (transport, host, username, "..", host_config, keyfiles, paramiko_config, auth_modes))
        self.transport = transport
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.host_config = host_config
        self.keyfiles = keyfiles
        self.paramiko_config = paramiko_config
        self.auth_modes = tuple(auth_modes)
        self.valid_auth_modes = list(auth_modes)
        self.auth_errors: dict[str, list[str]] = {}
        self.debug_cb = debug_cb

    def configvalue(self, key: str) -> Any:
        # if the paramiko config has a setting, honour it:
        if key in self.paramiko_config:
            return self.paramiko_config.get(key)
        # fallback to the value from the host config:
        return (self.host_config or {}).get(key)

    def configbool(self, key: str, default_value=True) -> bool:
        return str_to_bool(self.configvalue(key), default_value)

    def configint(self, key: str, default_value=0) -> int:
        v = self.configvalue(key)
        if v is None:
            return default_value
        return int(v)

    def verify_hostkey(self, host_key):
        verifyhostkeydns = self.configbool("verifyhostkeydns", True)
        stricthostkeychecking = self.configbool("stricthostkeychecking", VERIFY_STRICT)
        addkey = self.configbool("addkey", ADD_KEY)
        port = self.configint("port", self.port)
        host = self.host
        if port != 22:
            host = f"[{host}]:{port}"  # this is how the host is stored in known_hosts for non-standard ports
        if err := verify_hostkey(host, host_key, verifyhostkeydns, stricthostkeychecking, addkey):
            self.transport.close()
            raise InitExit(ExitCode.SSH_KEY_FAILURE, err)

    def run(self) -> None:
        host_key = self.transport.get_remote_server_key()
        assert host_key, "no remote server key"
        log("remote_server_key=%s", keymd5(host_key))
        if self.configbool("verify-hostkey", VERIFY_HOSTKEY):
            self.debug_cb("verifying host key")
            self.verify_hostkey(host_key)
        else:
            log("ssh host key verification skipped")

        if banner := self.transport.get_banner():
            log.info("SSH server banner:")
            for x in banner.splitlines():
                log.info(f" {x}")

        log(f"starting authentication, authentication methods: {self.valid_auth_modes}")
        # per the RFC we probably should do none first always and read off the supported
        # methods, however, the current code seems to work fine with OpenSSH
        while not self.transport.is_authenticated() and self.valid_auth_modes:
            a = self.valid_auth_modes.pop(0)
            log("auth=%s", a)
            self.debug_cb(f"authenticating as {self.username}: {a}")
            if a == "none":
                self.auth_none()
            elif a == "agent":
                self.auth_agent()
            elif a == "publickey":
                self.auth_publickey()
            elif a == "password":
                self.auth_password()
            else:
                log.warn(f"Warning: invalid authentication mechanism {a}")
            # detect session-lost problems:
            # (no point in continuing without a session)
            if self.auth_errors and not self.transport.is_authenticated():
                for err_strs in self.auth_errors.values():
                    if PARAMIKO_SESSION_LOST in err_strs:
                        raise SSHAuthenticationError(self.host, self.auth_errors)
        if not self.transport.is_authenticated():
            self.transport.close()
            log(f"authentication errors: {self.auth_errors}")
            raise SSHAuthenticationError(self.host, self.auth_errors)

    def _check_allowed_types(self, failed_mode: str, exception) -> bool:
        if isinstance(exception, BadAuthenticationType):
            allowed_types = getattr(exception, "allowed_types", [])
            log("allowed types=%s", csv(allowed_types))
            if allowed_types and FILTER_AUTH:
                def is_allowed(mode: str) -> bool:
                    if mode in allowed_types:
                        return True
                    if mode == "agent":
                        # Agent keys use the publickey authentication method.
                        return "publickey" in allowed_types
                    return False
                allowed = list(filter(is_allowed, self.valid_auth_modes))
                log("filtered allowed types=%s from %s", allowed, self.valid_auth_modes)
                if allowed != self.valid_auth_modes:
                    log.info("remote ssh server supports authentication modes: %s", csv(allowed) or "none")
                    self.valid_auth_modes = allowed
            if failed_mode not in self.valid_auth_modes:
                # no need to record it
                return False
            err = "allowed types: %s" % csv(allowed_types)
        else:
            log("%r authentication failed", failed_mode, exc_info=True)
            err = str(exception)
        self.auth_errors.setdefault(failed_mode, []).append(err)
        return True

    def auth_none(self) -> None:
        log("trying none authentication")
        try:
            self.transport.auth_none(self.username)
        except SSHException as e:
            self._check_allowed_types("none", e)

    def auth_agent(self) -> None:
        from paramiko.agent import Agent
        allowed_key_fingerprints = get_key_fingerprints(self.keyfiles)
        agent = Agent()
        all_agent_keys = agent.get_keys()
        log("agent keys: %s", all_agent_keys)
        log("allowed key fingerprints: %s", allowed_key_fingerprints)
        # index the agent keys by fingerprint, preserving the order used by the agent:
        agent_fingerprints: dict[str, Any] = {}
        for agent_key in all_agent_keys:
            fingerprint = get_sha256_fingerprint_for_key(agent_key)
            if fingerprint and fingerprint not in agent_fingerprints:
                agent_fingerprints[fingerprint] = agent_key
        # just like openssh's `pubkey_prepare`,
        # the keys matching our keyfiles are tried first, in the order the keyfiles are configured:
        agent_keys = []
        for fingerprint in allowed_key_fingerprints:
            # `pop` so that each key is only tried once,
            # and so that `agent_fingerprints` is left with the keys we have no keyfile for:
            agent_key = agent_fingerprints.pop(fingerprint, None)
            if agent_key is not None:
                agent_keys.append(agent_key)
        log("agent keys matching fingerprints: %s", agent_keys)
        if not self.configbool("identitiesonly", False):
            # then the remaining agent keys, in the order used by the agent:
            agent_keys += list(agent_fingerprints.values())
        if not agent_keys:
            log.info("no ssh agent keys found")
            return
        tried = 0
        for agent_key in agent_keys:
            tried += 1
            log("trying ssh-agent key '%s'", keymd5(agent_key))
            try:
                self.transport.auth_publickey(self.username, agent_key)
                log("tried ssh-agent key '%s'", keymd5(agent_key))
                if self.transport.is_authenticated():
                    log("authenticated using agent and key '%s'", keymd5(agent_key))
                    return
            except AttributeError as e:
                log(f"auth_publickey({self.username}, {agent_key})")
                log.warn("Warning: paramiko bug during public key agent authentication")
                log.warn(f" {type(e)}: {e}")
                log.warn(f" using key {type(agent_key)}: {agent_key}")
            except SSHException as e:
                if self._check_allowed_types("agent", e):
                    log.info("SSH agent key '%s' rejected for user '%s'", keymd5(agent_key), self.username)
                    log("%s%s", self.transport.auth_publickey, (self.username, agent_key), exc_info=True)
                    if str(e) == PARAMIKO_SESSION_LOST:
                        # no point in trying more keys
                        break
        if not self.transport.is_authenticated():
            log.info("agent authentication failed, tried %i keys", tried)

    def auth_publickey(self) -> None:
        log(f"trying public key authentication using {self.keyfiles}")
        for keyfile_path in self.keyfiles:
            key = load_private_key(keyfile_path)
            if not key:
                if os.path.exists(keyfile_path):
                    log.error(f"Error: cannot load private key {keyfile_path!r}")
                continue
            log(f"auth_publickey using {keyfile_path!r}: {keymd5(key)}")
            try:
                self.transport.auth_publickey(self.username, key)
                if self.transport.is_authenticated():
                    return
            except SSHException as e:
                if self._check_allowed_types("publickey", e):
                    log(f"key {keyfile_path!r} rejected", exc_info=True)
                    log.info(f"SSH authentication using key {keyfile_path!r} failed:")
                    log.info(f" {e}")
                    if str(e) == PARAMIKO_SESSION_LOST:
                        # no point in trying more keys
                        return

    def auth_password(self) -> None:
        self.auth_interactive()
        if not self.transport.is_authenticated():
            if self.password:
                self.do_auth_password(self.password)
            else:
                tries = self.configint("numberofpasswordprompts", PASSWORD_RETRY)
                log("auth_password() numberofpasswordprompts=%i", tries)
                for _ in range(tries):
                    password = input_pass(f"please enter the SSH password for {self.username}@{self.host}:")
                    if not password:
                        break
                    self.do_auth_password(password)
                    if self.transport.is_authenticated():
                        break

    def do_auth_password(self, password: str) -> None:
        log("trying password authentication")
        emsgs = []
        try:
            self.transport.auth_password(self.username, password)
        except SSHException as authe:
            if self._check_allowed_types("password", authe):
                estr = getattr(authe, "message", str(authe))
                log("do_auth_password(..)", exc_info=True)
                emsgs = estr.split(";")
        if not self.transport.is_authenticated():
            log.info("SSH password authentication failed:")
            for emsg in emsgs:
                log.info(f" {emsg}")
            if log.is_debug_enabled() and LOG_FAILED_CREDENTIALS:
                log.info(f" invalid username {self.username!r} or password {password!r}")

    def auth_interactive(self) -> None:
        log("trying interactive authentication")
        try:
            iauthhandler = IAuthHandler(self.password)
            self.transport.auth_interactive(self.username, iauthhandler.handle_request, "")
        except SSHException as authe:
            if self._check_allowed_types("interactive", authe):
                estr = getattr(authe, "message", str(authe))
                log("auth_interactive(..)", exc_info=True)
                log.info("SSH password authentication failed:")
                for emsg in getattr(authe, "message", estr).split(";"):
                    log.info(f" {emsg}")


class SSHAuthenticationError(InitExit):
    def __init__(self, host, errors):
        super().__init__(ExitCode.CONNECTION_FAILED, f"SSH Authentication failed for {host!r}")
        self.errors = errors


def run_test_command(transport, cmd: str) -> tuple[list[str], list[str], int]:
    log(f"run_test_command(transport, {cmd})")
    try:
        chan = transport.open_session(window_size=None, max_packet_size=0, timeout=60)
        chan.set_name(f"run-test:{cmd}")
    except SSHException as e:
        log("open_session", exc_info=True)
        raise InitExit(ExitCode.SSH_FAILURE, f"failed to open SSH session: {e}") from None
    chan.exec_command(cmd)
    log(f"exec_command({cmd!r}) returned")
    start = monotonic()
    while not chan.exit_status_ready():
        if monotonic() - start > TEST_COMMAND_TIMEOUT:
            chan.close()
            raise InitException(f"SSH test command {cmd!r} timed out")
        log("exit status is not ready yet, sleeping")
        sleep(0.01)
    code = chan.recv_exit_status()
    log(f"exec_command({cmd!r})={code}")

    def chan_read(fileobj) -> list[str]:
        try:
            return fileobj.readlines()
        except OSError:
            log(f"chan_read({fileobj})", exc_info=True)
            return []
        finally:
            noerr(fileobj.close)

    # don't wait too long for the data:
    chan.settimeout(EXEC_STDOUT_TIMEOUT)
    out = chan_read(chan.makefile())
    log(f"exec_command out={out!r}")
    chan.settimeout(EXEC_STDERR_TIMEOUT)
    err = chan_read(chan.makefile_stderr())
    log(f"exec_command err={err!r}")
    try:
        chan.close()
    except EOFError:
        log("chan.close() raised EOFError - transport already closed")
    return out, err, code


def run_remote_xpra(transport, xpra_proxy_command: Sequence[str], remote_xpra: Sequence[str],
                    socket_dirs: Sequence[str], display_as_args: Sequence[str], paramiko_config: dict,
                    debug_cb: Callable = noop):
    log("run_remote_xpra%s", (transport, xpra_proxy_command, remote_xpra,
                              socket_dirs, display_as_args, paramiko_config))
    crf = ChannelRunFactory(transport, xpra_proxy_command, remote_xpra, socket_dirs, display_as_args, paramiko_config,
                            debug_cb=debug_cb)
    return crf.open()


class ChannelRunFactory:

    def __init__(self, transport, xpra_proxy_command: Sequence[str], remote_xpra: Sequence[str],
                 socket_dirs: Sequence[str], display_as_args: Sequence[str], paramiko_config: dict,
                 debug_cb: Callable = noop):
        self.transport = transport
        self.xpra_proxy_command = xpra_proxy_command
        self.remote_xpra = remote_xpra
        self.socket_dirs = socket_dirs
        self.display_as_args = display_as_args
        self.paramiko_config = paramiko_config
        self.debug_cb = debug_cb

    def rtc(self, cmd: str) -> tuple[list[str], list[str], int]:
        return run_test_command(self.transport, cmd)

    def detectosname(self) -> str:
        # first, try a syntax that should work with any ssh server:
        r = self.rtc("echo %OS%")
        if r[2] == 0 and r[0]:
            name = r[0][-1].rstrip("\n\r")
            log(f"echo %OS%={name!r}")
            if name != "%OS%":
                # MS Windows OS will return "Windows_NT" here
                log.info(f"ssh server OS is {name!r}")
                return name
        # this should work on all other OSes:
        r = self.rtc("echo $OSTYPE")
        if r[2] == 0 and r[0]:
            name = r[0][-1].rstrip("\n\r")
            log(f"OSTYPE={name!r}")
            log.info(f"ssh server OS is {name!r}")
            return name
        return "unknown"

    def getexeinstallpath(self, osname: str) -> str:
        cmd = WIN32_REGISTRY_QUERY
        if osname == "msys":
            # escape for msys shell:
            cmd = cmd.replace("/", "//")
        r = self.rtc(cmd)
        if r[2] != 0:
            return ""
        lines = r[0]
        for line in lines:
            if qmatch := re.search(r"InstallPath\s*\w*\s*(.*)", line):
                return qmatch.group(1).rstrip("\n\r")
        return ""

    def get_which(self, find_command="which", command="xpra") -> str:
        r = self.rtc(f"{find_command} {command}")
        if r[2] != 0:
            return ""
        lines = r[0]
        if not lines:
            return ""
        # can be multiple lines when the command output is polluted
        for line in lines:
            line = line.rstrip("\n\r ").lstrip("\t ")
            if not line or line == "OK":
                continue
            # use the actual path returned by 'command -v' or 'which':
            if line.startswith(f"alias {command}="):
                # ie: "alias xpra='xpra -d proxy'" -> "xpra -d proxy"
                return line.split("=", 1)[1].strip("'")
            return line
        return ""

    def find_remote_xpra(self) -> str:
        log(f"find_remote_xpra() {self.remote_xpra=}")
        osname = self.detectosname()

        def winpath(p) -> str:
            if osname == "msys":
                return p.replace("\\", "\\\\")
            if osname == "cygwin":
                return "/cygdrive/" + p.replace(":\\", "/").replace("\\", "/")
            return p

        find_command = ""
        for xpra_cmd in self.remote_xpra:
            if osname.startswith("Windows") or osname in ("msys", "cygwin"):
                # on MS Windows,
                # always prefer the application path found in the registry:
                if installpath := self.getexeinstallpath(osname):
                    return winpath(f"{installpath}\\Xpra_cmd.exe")
                elif xpra_cmd.find("/") < 0 and xpra_cmd.find("\\") < 0:
                    test_path = winpath(f"{DEFAULT_WIN32_INSTALL_PATH}\\{xpra_cmd}")
                    cmd = f'dir "{test_path}"'
                    r = self.rtc(cmd)
                    if r[2] == 0:
                        return test_path

            if not find_command and not osname.startswith("Windows"):
                if self.rtc("command")[2] == 0:
                    find_command = "command -v"
                else:
                    find_command = "which"

            if find_command:
                if found := self.get_which(find_command, xpra_cmd):
                    return found

            if xpra_cmd == "xpra" and osname in ("msys", "cygwin"):
                default_path = CYGWIN_DEFAULT_PATH if osname == "cygwin" else MSYS_DEFAULT_PATH
                if default_path:
                    # try the default system installation path
                    r = self.rtc(f"command -v '{default_path}'")
                    if r[2] == 0:
                        return default_path  # ie: "/mingw64/bin/xpra"
        return ""

    def get_xpra_command(self) -> str:
        log(f"will try to run xpra from: {self.remote_xpra}")
        self.debug_cb("locating remote xpra")
        xpra_cmd = self.find_remote_xpra() or "xpra"
        log(f"adding {xpra_cmd=!r}")
        cmd = '"' + xpra_cmd + '" ' + ' '.join(shellquote(x) for x in self.xpra_proxy_command)
        for socket_dir in self.socket_dirs:
            cmd += f" \"--socket-dirs={socket_dir}\""
        if self.display_as_args:
            cmd += " "
            cmd += " ".join(shellquote(x) for x in self.display_as_args)
        log(f"cmd({self.xpra_proxy_command}, {self.socket_dirs}, {self.display_as_args})={cmd}")
        return cmd

    def open(self):
        cmd = self.get_xpra_command()

        # see https://github.com/paramiko/paramiko/issues/175
        # WINDOW_SIZE = 2097152
        log(f"trying to open SSH session, window-size={WINDOW_SIZE}, timeout={TIMEOUT}")
        try:
            chan = self.transport.open_session(window_size=WINDOW_SIZE, max_packet_size=0, timeout=TIMEOUT)
            chan.set_name("run-xpra")
        except SSHException as e:
            log("open_session", exc_info=True)
            raise InitExit(ExitCode.SSH_FAILURE, f"failed to open SSH session: {e}") from None
        agent_option = str(self.paramiko_config.get("agent", SSH_AGENT)) or "no"
        log(f"paramiko {agent_option=}")
        if agent_option.lower() in TRUE_OPTIONS:
            log.info("paramiko SSH agent forwarding enabled")
            if AGENT_OVERRIDE:
                from xpra.net.ssh.paramiko.agent import forward_agent
                forward_agent(chan)
            else:
                from paramiko.agent import AgentRequestHandler
                AgentRequestHandler(chan)
        log(f"channel exec_command({cmd!r})")
        self.debug_cb("starting remote xpra")
        chan.exec_command(cmd)
        log("exec_command sent, returning channel for service")
        return chan
