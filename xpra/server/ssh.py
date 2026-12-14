# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import shlex
import socket
import base64
import hashlib
import binascii
from typing import Any
from subprocess import DEVNULL, Popen, PIPE
from time import monotonic
from threading import Event
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
import paramiko

from xpra.server.common import SSH_AGENT_DISPATCH
from xpra.util.str_fn import csv, decode_str
from xpra.util.env import envint, osexpand, first_time
from xpra.os_util import getuid, WIN32, POSIX
from xpra.util.system import stop_proc
from xpra.util.thread import start_thread
from xpra.util.parsing import str_to_bool
from xpra.common import SizedBuffer
from xpra.net.common import pretty_socket
from xpra.platform.paths import get_ssh_conf_dirs, get_xpra_command, get_app_dir
from xpra.log import Logger

log = Logger("network", "ssh")

BANNER = os.environ.get("XPRA_SSH_BANNER", "Xpra SSH Server")
SERVER_WAIT = envint("XPRA_SSH_SERVER_WAIT", 20)
# how long clients have to send their protocol banner, complete the key exchange and authenticate:
# (paramiko allows 15 seconds for the banner and for the key exchange,
# then we wait `SERVER_WAIT` seconds for an authenticated channel)
AUTH_TIMEOUT = envint("XPRA_SSH_AUTH_TIMEOUT", 60)
# how much data clients can send before they authenticate:
# (OpenSSH sends 11.5KB when offering 8 RSA-4096 keys before an RSA-8192 key is accepted,
# and paramiko disconnects clients after 10 failed authentication attempts)
MAX_PREAUTH_SIZE = envint("XPRA_SSH_MAX_PREAUTH_SIZE", 256 * 1024)
# paramiko reads whole packets in a single call, whatever their size,
# and the client can declare packets of up to 4GB:
PREAUTH_READ_SIZE = 64 * 1024
AUTHORIZED_KEYS = "~/.ssh/authorized_keys"
AUTHORIZED_KEYS_HASHES = os.environ.get("XPRA_AUTHORIZED_KEYS_HASHES",
                                        "md5,sha1,sha224,sha256,sha384,sha512").split(",")


def get_keyclass(keytype: str):
    if not keytype:
        return None
    # 'dsa' -> 'DSS'
    if keytype == "dsa" and hasattr(paramiko, "DSSKey"):
        return paramiko.DSSKey
    if keyclass := getattr(paramiko, keytype.upper() + "Key", None):
        return keyclass
    if keyclass := getattr(paramiko, keytype.upper() + "Key", None):
        return keyclass
    # Ed25519Key
    return getattr(paramiko, keytype[:1].upper() + keytype[1:] + "Key", None)


def detect_ssh_stanza(cmd: Sequence[str]) -> Sequence[str]:
    # plain 'ssh' clients execute a long command with if+else statements,
    # try to detect it and extract the actual command the client is trying to run.
    # ie:
    # ['sh', '-c',
    #  elif type "xpra" > /dev/null 2>&1; then xpra _proxy;\
    #  elif [ -x /usr/local/bin/xpra ]; then /usr/local/bin/xpra _proxy;\
    #  else echo "no xpra command found"; exit 1; fi']
    # if .* ; then .*/xpra _proxy;
    log(f"parse cmd={cmd} (len={len(cmd)})")
    if len(cmd) == 1:  # ie: 'thelongcommand'
        parse_cmd = cmd[0]
    elif len(cmd) == 3 and cmd[0] == "sh" and cmd[1] == "-c":  # ie: 'sh' '-c' 'thelongcommand'
        parse_cmd = cmd[2]
    else:
        return ()
    # for older clients, try to parse the long command
    # and identify the subcommands from there
    subcommands: dict[str, list[str]] = {}
    ifparts = parse_cmd.split("if ")
    log(f"ifparts={ifparts}")
    for s in ifparts:
        if any(s.startswith(x) for x in (
                "type \"xpra\"", "which \"xpra\"", "command -v \"xpra\"", "[ -x ")
               ) and s.find("then ") > 0:
            then_str = s.split("then ", 1)[1]
            # ie: then_str="$XDG_RUNTIME_DIR/xpra/xpra _proxy; el"
            if then_str.find(";") > 0:
                then_str = then_str.split(";")[0]
            parts = shlex.split(then_str)
            log(f"parts({then_str})={parts}")
            if len(parts) >= 2:
                subcommand = parts[1]  # ie: "_proxy"
                if subcommand not in subcommands:
                    subcommands[subcommand] = parts
    log(f"subcommands={subcommands}")
    # we must return a list as default value here,
    # for cythonized-more to match the type defined for `subcommands` values:
    return subcommands.get("_proxy", subcommands.get("list", []))


def find_fingerprint(filename: str, fingerprint) -> bool:
    hex_fingerprint = binascii.hexlify(fingerprint).decode("ascii")
    log(f"looking for key fingerprint {hex_fingerprint!r} in {filename!r}")
    count = 0
    with open(filename, encoding="latin1") as f:
        for line in f:
            if line.startswith("#"):
                continue
            line = line.strip("\n\r")
            try:
                key = base64.b64decode(line.strip().split()[1].encode('ascii'))
            except Exception as e:
                log(f"ignoring line {line}: {e}")
                continue
            for hash_algo in AUTHORIZED_KEYS_HASHES:
                try:
                    hash_class = getattr(hashlib, hash_algo)  # ie: hashlib.md5
                    hash_instance = hash_class(key)  # can raise ValueError (ie: on FIPS compliant systems)
                except (AttributeError, ValueError):
                    hash_instance = None
                if not hash_instance:
                    if first_time(f"hash-{hash_algo}-missing"):
                        log.warn(f"Warning: unsupported hash {hash_algo!r}")
                        log.warn(f" in {filename!r}")
                    continue
                fp_plain = hash_instance.hexdigest()
                log(f"{hash_algo}({line})={fp_plain}")
                if fp_plain == hex_fingerprint:
                    return True
            count += 1
    log(f"no match in {count} keys from {filename!r}")
    return False


def proxy_start(channel, subcommand: str, args: list[str]) -> None:
    log(f"ssh proxy-start({channel}, {subcommand}, {args})")
    if subcommand == "_proxy_shadow_start":
        server_mode = "shadow"
    else:
        # ie: "_proxy_start_desktop" -> "start-desktop"
        server_mode = subcommand.replace("_proxy_", "").replace("_", "-")
    log.info(f"ssh channel starting proxy {server_mode} session")
    cmd = get_xpra_command() + [subcommand] + args
    try:
        # pylint: disable=consider-using-with
        proc = Popen(cmd, stdin=PIPE, stdout=PIPE, stderr=PIPE, bufsize=0, close_fds=True)
        proc.poll()
    except OSError:
        log.error(f"Error starting proxy subcommand `{subcommand}`", exc_info=True)
        log.error(f" with args={args}")
        return
    # pylint: disable=import-outside-toplevel
    from xpra.util.child_reaper import get_child_reaper

    def proxy_ended(*args) -> None:
        log("proxy_ended(%s)", args)

    def close() -> None:
        stop_proc(proc, f"ssh proxy start command {subcommand!r}")

    get_child_reaper().add_process(proc, f"proxy-start-{subcommand}", cmd, True, True, proxy_ended)

    def proc_to_channel(read: Callable[[int], SizedBuffer], send: Callable[[SizedBuffer], int]) -> None:
        while proc.poll() is None:
            # log("proc_to_channel(%s, %s) waiting for data", read, send)
            try:
                r = read(4096)
            except paramiko.buffered_pipe.PipeTimeout:
                log(f"proc_to_channel({read}, {send})", exc_info=True)
                close()
                return
            # log("proc_to_channel(%s, %s) %i bytes: %s", read, send, len(r or b""), ellipsizer(r))
            while r:
                try:
                    sent = send(r)
                    r = r[sent:]
                except OSError:
                    log(f"proc_to_channel({read}, {send})", exc_info=True)
                    close()
                    return

    # forward to/from the process and the channel:

    def stderr_reader() -> None:
        proc_to_channel(proc.stderr.read, channel.send_stderr)

    def stdout_reader() -> None:
        proc_to_channel(proc.stdout.read, channel.send)

    def stdin_reader() -> None:
        # read from channel, write to stdin
        stdin = proc.stdin
        while proc.poll() is None:
            r = channel.recv(4096)
            if not r:
                close()
                break
            stdin.write(r)
            stdin.flush()

    tname = subcommand.replace("_proxy_", "proxy-").replace("_", "-")
    start_thread(stderr_reader, f"{tname}-stderr", True)
    start_thread(stdout_reader, f"{tname}-stdout", True)
    start_thread(stdin_reader, f"{tname}-stdin", True)
    channel.proxy_process = proc


# emulate a basic echo command,
def get_echo_value(echo: str) -> str:
    if WIN32:
        if echo.startswith("%") and echo.endswith("%"):
            envname = echo[1:-1]
            if envname in ("OS", "windir"):
                return os.environ.get(envname, "")
    else:
        if echo.startswith("$"):
            envname = echo[1:]
            if envname in ("OSTYPE",):
                return sys.platform
    return ""


def run_list_command(channel, args: list[str]) -> None:
    cmd = get_xpra_command() + ["list"] + args
    status = 1
    try:
        try:
            with Popen(cmd, stdin=DEVNULL, stdout=PIPE, stderr=PIPE) as proc, ThreadPoolExecutor(max_workers=1) as executor:
                def forward(stream, send) -> None:
                    try:
                        while data := stream.read1(65536):
                            send(data)
                    except (OSError, EOFError):
                        if proc.poll() is None:
                            proc.terminate()
                        raise

                try:
                    stderr = executor.submit(forward, proc.stderr, channel.sendall_stderr)
                    forward(proc.stdout, channel.sendall)
                    stderr.result()
                    code = proc.wait()
                    status = code if code >= 0 else 128 - code
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                    proc.wait()
        except OSError as e:
            log("running ssh list command", exc_info=True)
            channel.sendall_stderr(f"Error running xpra list: {e}\n".encode())
        channel.send_exit_status(status)
    except (OSError, EOFError):
        log("sending ssh list response", exc_info=True)
    finally:
        channel.close()


class SSHServer(paramiko.ServerInterface):
    def __init__(self, none_auth=False, pubkey_auth=True, password_auth=None, options=None, display_name=""):
        self.event = Event()
        self.none_auth = none_auth
        self.pubkey_auth = pubkey_auth
        self.password_auth = password_auth
        self.proxy_channel = None
        self.options = options or {}
        self.display_name = display_name
        self.agent = None
        self.transport = None

    def get_banner(self) -> tuple[str, str]:
        return f"{BANNER}\n\r", "EN"

    def get_allowed_auths(self, username: str) -> str:
        # return "gssapi-keyex,gssapi-with-mic,password,publickey"
        mods = []
        if self.none_auth:
            mods.append("none")
        if self.pubkey_auth:
            mods.append("publickey")
        if self.password_auth:
            mods.append("password")
        log("get_allowed_auths(%s)=%s", username, mods)
        return ",".join(mods)

    @staticmethod
    def check_channel_request(kind: str, chanid) -> int:
        log("check_channel_request(%s, %s)", kind, chanid)
        if kind == "session":
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_forward_agent_request(self, channel) -> bool:
        log(f"check_channel_forward_agent_request({channel}) SSH_AGENT_DISPATCH={SSH_AGENT_DISPATCH}")
        if SSH_AGENT_DISPATCH:
            # pylint: disable=import-outside-toplevel
            from paramiko.agent import AgentServerProxy
            self.agent = AgentServerProxy(self.transport)
            ssh_auth_sock = self.agent.get_env().get("SSH_AUTH_SOCK")
            log(f"agent SSH_AUTH_SOCK={ssh_auth_sock}")
            return bool(ssh_auth_sock)
        return False

    def check_auth_none(self, username: str) -> int:
        log("check_auth_none(%s) none_auth=%s", username, self.none_auth)
        if self.none_auth:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_auth_password(self, username: str, password: str) -> int:
        log("check_auth_password(%s, %s) password_auth=%s", username, "*" * len(password), self.password_auth)
        if not self.password_auth or not self.password_auth(username, password):
            return paramiko.AUTH_FAILED
        return paramiko.AUTH_SUCCESSFUL

    def check_auth_publickey(self, username: str, key) -> int:
        log("check_auth_publickey(%s, %r) pubkey_auth=%s", username, key, self.pubkey_auth)
        if not self.pubkey_auth:
            return paramiko.AUTH_FAILED
        if not POSIX or getuid() != 0:
            # pylint: disable=import-outside-toplevel
            import getpass
            sysusername = getpass.getuser()
            if sysusername != username:
                log.warn("Warning: ssh password authentication failed,")
                log.warn(" username does not match:")
                log.warn(f" expected {sysusername!r}, got {username!r}")
                return paramiko.AUTH_FAILED
        authorized_keys_filename = osexpand(AUTHORIZED_KEYS)
        if not os.path.exists(authorized_keys_filename) or not os.path.isfile(authorized_keys_filename):
            log("file '%s' does not exist", authorized_keys_filename)
            return paramiko.AUTH_FAILED
        fingerprint = key.get_fingerprint()
        if find_fingerprint(authorized_keys_filename, fingerprint):
            return paramiko.OPEN_SUCCEEDED
        return paramiko.AUTH_FAILED

    @staticmethod
    def check_auth_gssapi_keyex(username: str, gss_authenticated=paramiko.AUTH_FAILED, cc_file=None) -> int:
        log("check_auth_gssapi_keyex%s", (username, gss_authenticated, cc_file))
        return paramiko.AUTH_FAILED

    @staticmethod
    def check_auth_gssapi_with_mic(username: str, gss_authenticated=paramiko.AUTH_FAILED, cc_file=None) -> int:
        log("check_auth_gssapi_with_mic%s", (username, gss_authenticated, cc_file))
        return paramiko.AUTH_FAILED

    @staticmethod
    def check_channel_shell_request(channel) -> bool:
        log(f"check_channel_shell_request({channel})")
        return False

    def setup_agent(self, cmd) -> None:
        if SSH_AGENT_DISPATCH and self.agent:
            auth_sock = self.agent.get_env().get("SSH_AUTH_SOCK")
            log(f"paramiko agent socket={auth_sock!r}")
            if auth_sock:
                # pylint: disable=import-outside-toplevel
                from xpra.net.ssh.agent import setup_proxy_ssh_socket
                setup_proxy_ssh_socket(cmd, auth_sock=auth_sock)

    def check_channel_exec_request(self, channel, command: str | bytes) -> bool:
        def fail(*messages) -> bool:
            for m in messages:
                log.warn(m)
            self.event.set()
            channel.close()
            return False

        def csend(exit_status=0, out=None, err=None) -> bool:
            channel.exec_response = (exit_status, out, err)
            self.event.set()
            return True

        log(f"check_channel_exec_request({channel}, {command!r})")
        cmd = shlex.split(decode_str(command))
        log(f"check_channel_exec_request: cmd={cmd}")
        if not cmd:
            return fail("Warning: empty ssh command")
        stanza = detect_ssh_stanza(cmd)
        if stanza and stanza[1] == "list":
            cmd = stanza
        if cmd[0] == "command" and len(cmd) == 1:
            return csend(out="\r\n")
        if cmd == ["command", "-v", "xpra"]:
            return csend(out="xpra\r\n")
        if cmd[0] == "ver" and len(cmd) == 1:
            return csend(1, err=f"{cmd[0]}: not found\r\n")
        if cmd[0] == "echo" and len(cmd) == 2:
            # echo can be used to detect the platform,
            # so emulate a basic echo command,
            # just enough for the os detection to work:
            echo = get_echo_value(cmd[1]) + "\r\n"
            log(f"exec request {cmd} returning: {echo!r}")
            return csend(out=echo)
        if WIN32 and (" ".join(cmd)).find("REG QUERY") >= 0 and str(cmd).find(
                r"HKEY_LOCAL_MACHINE\\Software\\Xpra") > 0:
            # this batch command is used to detect the xpra.exe installation path
            # (see xpra/net/ssh.py)
            return csend(out=f"InstallPath {get_app_dir()}\r\n")
        if cmd[0] in ("type", "which") and len(cmd) == 2:
            xpra_cmd = cmd[-1]  # ie: $XDG_RUNTIME_DIR/xpra/xpra or "xpra"
            # only allow '*xpra' commands:
            if any(xpra_cmd.lower().endswith(x) for x in ("xpra", "xpra_cmd.exe", "xpra.exe")):
                # we don't really allow the xpra command to be executed anyway,
                # so just reply that it exists:
                return csend(out="xpra\r\n")
            return csend(1, err=f"type: {xpra_cmd!r}: not found\r\n")
        if (cmd[0].endswith("xpra") or cmd[0].endswith("Xpra_cmd.exe")) and len(cmd) >= 2:
            subcommand = cmd[1].strip("\"'").rstrip(";")
            log(f"ssh xpra subcommand: {subcommand}")
            if subcommand == "list":
                if any(not arg.startswith(("--socket-dir=", "--socket-dirs=")) for arg in cmd[2:]):
                    return fail("Warning: unsupported arguments for ssh xpra list")
                channel.list_args = cmd[2:]
                self.event.set()
                return True
            if subcommand.startswith("_proxy_"):
                proxy_start_enabled = str_to_bool(self.options.get("proxy-start"), False)
                if not proxy_start_enabled:
                    return fail(f"Warning: received a {subcommand!r} session request",
                                " this feature is not enabled with the builtin ssh server")
                proxy_start(channel, subcommand, cmd[2:])
            elif subcommand == "_proxy":
                display_name = getattr(self, "display_name", "")
                # if specified, the display name must match this session:
                display = ""
                for arg in cmd[2:]:
                    if not arg.startswith("--"):
                        display = arg
                if display and display_name != display:
                    return fail(f"Warning: the display requested {display!r}",
                                f" does not match the current display {display_name!r}")
                log(f"ssh 'xpra {subcommand}' subcommand: display_name={display_name!r}, agent={self.agent}")
                self.setup_agent(cmd)
            else:
                return fail(f"Warning: unsupported xpra subcommand '{cmd[1]}'")
            # we're ready to use this socket as an xpra channel
            self._run_proxy(channel)
            return True
        if stanza:
            self.setup_agent(stanza)
            self._run_proxy(channel)
            return True
        return fail("Warning: unsupported ssh command:", f" {cmd!r}")

    def _run_proxy(self, channel) -> None:
        pc = self.proxy_channel
        log(f"run_proxy({channel}) proxy-channel={pc}")
        if pc:
            self.proxy_channel = None
            pc.close()
        self.proxy_channel = channel
        self.event.set()

    @staticmethod
    def check_channel_pty_request(channel, term, width: int, height: int,
                                  pixelwidth: int, pixelheight: int, modes) -> bool:
        log("check_channel_pty_request%s", (channel, term, width, height, pixelwidth, pixelheight, modes))
        # refusing to open a pty:
        return False

    @staticmethod
    def enable_auth_gssapi() -> bool:
        log("enable_auth_gssapi()")
        return False


PREFIX = "ssh_host_"
SUFFIX = "_key"


def load_host_key(ff: str):
    f = os.path.basename(ff)
    if not (f.startswith(PREFIX) and f.endswith(SUFFIX)):
        log.warn(f"Warning: unrecognized key file format {ff!r}")
        log.warn(f" key filenames should start with {PREFIX!r} and end with {SUFFIX!r}")
        return None
    keytype = f[len(PREFIX):-len(SUFFIX)]
    keyclass = get_keyclass(keytype)
    if not keyclass:
        log.warn(f"Warning: unknown host key format '{f}'")
        log(f"key type {f!r} is not supported, cannot load {ff!r}")
        return None
    log(f"loading {keytype} key from {ff!r} using {keyclass}")
    try:
        return keyclass(filename=ff)
    except OSError:
        log(f"cannot add host key {ff!r}", exc_info=True)
    except paramiko.SSHException as e:
        log(f"error adding host key {ff!r}", exc_info=True)
        log.error(f"Error: cannot add {keytype} host key {ff!r}:")
        log.estr(e)
    return None


class PreAuthSocket:
    """
    The socket we give to paramiko, which does not bound what unauthenticated clients can do:
    * it waits up to 15 seconds for each read of the protocol banner,
      so a client sending it one byte at a time keeps the connection open forever
    * there is no limit on the size of the banner or of the packets
    Until the client has authenticated, reads fail once the deadline has passed
    (paramiko polls the socket every 0.1 seconds, so this also applies to clients that don't send anything)
    or once the client has sent more than `max_size` bytes.
    """

    def __init__(self, sock, timeout: int, max_size: int, target=""):
        self.sock = sock
        self.timeout = timeout
        self.deadline = monotonic() + timeout
        self.max_size = max_size
        self.received = 0
        self.failed = False
        self.target = target
        self.transport: paramiko.Transport | None = None

    def __getattr__(self, attr: str):
        return getattr(self.sock, attr)

    def __repr__(self):
        return f"PreAuthSocket({self.sock})"

    def is_authenticated(self) -> bool:
        return bool(self.transport and self.transport.is_authenticated())

    def fail(self, message: str):
        if not self.failed:
            self.failed = True
            log.warn("Warning: SSH client %s %s", self.target, message)
        # no message: paramiko appends it to its own when reading the banner
        raise EOFError()

    def recv(self, n: int) -> bytes:
        if self.is_authenticated():
            return self.sock.recv(n)
        if monotonic() > self.deadline:
            self.fail(f"did not authenticate within {self.timeout} seconds")
        data = self.sock.recv(min(n, PREAUTH_READ_SIZE))
        self.received += len(data)
        if self.received > self.max_size:
            self.fail(f"sent more than {self.max_size} bytes without authenticating")
        return data


def close_all(transport, conn) -> None:
    if transport:
        log(f"close() closing {transport}")
        try:
            transport.close()
        except Exception:
            log(f"{transport}.close()", exc_info=True)
    log(f"close() closing {conn}")
    try:
        conn.close()
    except Exception:
        log(f"{conn}.close()")


def load_server_host_keys(host_keyfile: str) -> dict[Any, str]:
    host_keys = {}

    def add_host_key(key_path: str) -> bool:
        host_key = load_host_key(key_path)
        if host_key and host_key not in host_keys:
            host_keys[host_key] = key_path
        return bool(host_key)

    if host_keyfile:
        if not add_host_key(host_keyfile):
            log.error(f"Error: failed to load host key {host_keyfile!r}")
        return host_keys

    ssh_key_dirs = get_ssh_conf_dirs()
    log("trying to load ssh host keys from: " + csv(ssh_key_dirs))
    for d in ssh_key_dirs:
        fd = osexpand(d)
        log(f"osexpand({d})={fd}")
        if not os.path.exists(fd) or not os.path.isdir(fd):
            log(f"ssh host key directory {fd!r} is invalid")
            continue
        for f in os.listdir(fd):
            if f.startswith(PREFIX) and f.endswith(SUFFIX):
                add_host_key(os.path.join(fd, f))
    return host_keys


def wait_for_transport(t: paramiko.Transport, wait: Callable):
    """
    Wait up to `SERVER_WAIT` seconds, or until the transport is closed.
    paramiko only wakes up `accept()` if the transport closes while it is waiting,
    and nothing wakes up our own event, so wait in short steps.
    """
    deadline = monotonic() + SERVER_WAIT
    while t.is_active():
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        if r := wait(min(1, remaining)):
            return r
    return None


def make_ssh_server_connection(conn, socket_options: dict,
                               none_auth: bool = False,
                               password_auth: Callable[[str, str], bool] | None = None,
                               display_name: str = ""):
    log("make_ssh_server_connection%s", (conn, socket_options, none_auth, password_auth))
    ssh_server = SSHServer(none_auth=none_auth, password_auth=password_auth, options=socket_options,
                           display_name=display_name)
    DoGSSAPIKeyExchange = str_to_bool(socket_options.get("ssh-gss-key-exchange", False), False)
    sock = conn._socket
    t = None

    def close() -> None:
        close_all(t, conn)

    try:
        psock = PreAuthSocket(sock, AUTH_TIMEOUT, MAX_PREAUTH_SIZE, pretty_socket(conn.target))
        if hasattr(paramiko.Transport, "set_gss_host"):
            t = paramiko.Transport(psock, gss_kex=DoGSSAPIKeyExchange)
            gss_host = socket_options.get("ssh-gss-host", socket.getfqdn(""))
            t.set_gss_host(gss_host)
        else:
            # newer versions of paramiko (ie: 5.1) no longer support GSSAPI:
            if DoGSSAPIKeyExchange:
                log.warn("Warning: GSSAPI key exchange is not supported by paramiko %s", paramiko.__version__)
            t = paramiko.Transport(psock)
        psock.transport = t
        ssh_server.transport = t
        # load host keys:
        host_keyfile: str = socket_options.get("ssh-host-key", "")
        host_keys = load_server_host_keys(host_keyfile)
        if not host_keys:
            log.error("Error: cannot start SSH server,")
            log.error(" no readable SSH host keys found")
            close()
            return None
        log("loaded host keys: %s", tuple(host_keys.values()))
        # add them to the transport:
        for host_key in host_keys.keys():
            t.add_server_key(host_key)
        t.start_server(server=ssh_server)
    except EOFError:
        log("SSH connection closed", exc_info=True)
        close()
        return None
    except paramiko.SSHException as e:
        log("failed to start ssh server", exc_info=True)
        log.error("Error handling SSH connection:")
        log.estr(e)
        close()
        return None
    accepted = 0
    while t.is_active():
        try:
            chan = wait_for_transport(t, t.accept)
            if chan is None:
                if accepted and not t.is_active():
                    log("SSH client %s disconnected", pretty_socket(conn.target))
                else:
                    log.warn("Warning: SSH channel setup failed")
                    log.warn(" closing connection %s", conn)
                # prevent errors trying to access this connection, now likely dead:
                conn.set_active(False)
                close()
                return None
        except paramiko.SSHException as e:
            log("failed to open ssh channel", exc_info=True)
            log.error("Error opening channel:")
            log.estr(e)
            close()
            return None
        log(f"client authenticated, accepted channel={chan}")
        accepted += 1
        timedout = not wait_for_transport(t, ssh_server.event.wait)
        if timedout:
            if not t.is_active():
                log("SSH client %s disconnected without sending a command", pretty_socket(conn.target))
                close()
                return None
            log.warn("Warning: timeout waiting for xpra SSH subcommand,")
            log.warn(" closing connection from " + pretty_socket(conn.target))
            close()
            return None
        if proxy_channel := ssh_server.proxy_channel:
            if getattr(proxy_channel, "proxy_process", None):
                log("proxy channel is handled using a subprocess")
                return None
            from xpra.net.ssh.paramiko.util import SSHSocketConnection
            return SSHSocketConnection(proxy_channel, sock,
                                       conn.local, conn.endpoint, conn.target,
                                       socket_options=socket_options)
        if (list_args := getattr(chan, "list_args", None)) is not None:
            ssh_server.event.clear()
            run_list_command(chan, list_args)
            continue
        exec_response = getattr(chan, "exec_response", None)
        log(f"proxy channel={proxy_channel}, timedout={timedout}, exec_response={exec_response}")
        if exec_response:
            exit_status, out, err = exec_response
            if out:
                chan.sendall(out)
            if err:
                chan.sendall_stderr(err)
            chan.send_exit_status(exit_status)
            chan.close()
            # the client may now make another request on a new channel:
            ssh_server.event.clear()
    return None
