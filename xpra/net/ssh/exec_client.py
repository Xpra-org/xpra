# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import sys
import os
import shlex
from typing import Any
from shutil import which
from subprocess import DEVNULL, PIPE, Popen
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from xpra.scripts.main import InitException, InitExit
from xpra.scripts.args import shellquote
from xpra.net.connect import host_target_string
from xpra.net.bytestreams import ConnectionClosedException
from xpra.common import noop
from xpra.util.thread import start_thread
from xpra.exit_codes import ExitCode
from xpra.os_util import gi_import, WIN32, OSX, POSIX
from xpra.util.env import envbool, restore_script_env, get_saved_env
from xpra.util.str_fn import redact_uri
from xpra.log import Logger, is_debug_enabled

# pylint: disable=import-outside-toplevel

log = Logger("network", "ssh")
if log.is_debug_enabled():
    import logging
    logging.getLogger("paramiko").setLevel(logging.DEBUG)

MAGIC_QUOTES = envbool("XPRA_SSH_MAGIC_QUOTES", True)

SSHPASS_ERRORS: dict[int, str] = {
    1: "Invalid command line argument",
    2: "Conflicting arguments given",
    3: "General runtime error",
    4: "Unrecognized response from ssh (parse error)",
    5: "Invalid/incorrect password",
    6: "Host public key is unknown. sshpass exits without confirming the new key.",
}


def connect_failed(_message) -> None:
    # by the time ssh fails, we may have entered the gtk main loop
    # (and more than once thanks to the clipboard code..)
    if "gi.repository.Gtk" in sys.modules:
        gtk = gi_import("Gtk")
        gtk.main_quit()


def get_win32_kwargs() -> dict[str, Any]:
    from subprocess import (
        CREATE_NEW_PROCESS_GROUP, CREATE_NEW_CONSOLE, STARTUPINFO, STARTF_USESHOWWINDOW,  # @UnresolvedImport
    )
    startupinfo = STARTUPINFO()
    startupinfo.dwFlags |= STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = 0  # aka win32.con.SW_HIDE
    flags = CREATE_NEW_PROCESS_GROUP | CREATE_NEW_CONSOLE
    return {
        "startupinfo": startupinfo,
        "creationflags": flags,
        "stderr": PIPE,
    }


def get_ssh_command(display_desc: dict) -> list[str]:
    remote_xpra: list[str] = display_desc["remote_xpra"]
    assert remote_xpra
    socket_dirs = list(display_desc.get("socket_dirs", ()))
    socket_dir = display_desc.get("socket_dir", "")
    if socket_dir and socket_dir not in socket_dirs:
        socket_dirs.insert(0, socket_dir)
    proxy_command: list[str] = display_desc["proxy_command"]  # ie: ["_proxy_start"]
    # display_as_args ie: ["--start=xterm", "--env=SSH_AGENT_UUID={uuid}", ":10"]
    display_as_args: list[str] = display_desc["display_as_args"]
    remote_cmd = ""
    for x in remote_xpra:
        check = "if" if not remote_cmd else "elif"
        if x == "xpra":
            # no absolute path, so use "command -v" to check that the command exists:
            pc = [f'{check} command -v "{x}" > /dev/null 2>&1; then']
        else:
            pc = [f'{check} [ -x {x} ]; then']
        pc += [x] + proxy_command + [shellquote(x) for x in display_as_args]
        for socket_dir in socket_dirs:
            pc.append(shellquote(f"--socket-dirs={socket_dir}"))
        remote_cmd += " ".join(pc) + ";"
    remote_cmd += "else echo \"no xpra command found\"; exit 1; fi"
    # how many times we need to escape the remote command string
    # depends on how many times the ssh command is parsed
    cmd = list(display_desc["full_ssh"])
    nssh = sum(int(x == "ssh") for x in cmd)
    if nssh >= 2 and MAGIC_QUOTES:
        for _ in range(nssh):
            remote_cmd = shlex.quote(remote_cmd)
    else:
        remote_cmd = f"'{remote_cmd}'"
    cmd.append(f"sh -c {remote_cmd}")
    # non-string arguments can make Popen choke,
    # instead of lazily converting everything to a string, we validate the command:
    for x in cmd:
        if not isinstance(x, str):
            raise InitException(f"argument is not a string: {x} ({type(x)}), found in command: {cmd}")
    # noinspection PyDeprecation
    executable = which(cmd[0]) or ""
    if not os.path.exists(executable):
        log.warn(f"Warning: ssh command {cmd[0]!r} not found!")
        log.warn(" trying to continue anyway..")
    return cmd


def redact_ssh_command(cmd: list[str], display_desc: dict) -> list[str]:
    # putty only accepts passwords on the command line,
    # the proxy's is found within the single `-proxycmd` argument, see `get_ssh_proxy_args`:
    redacted = ["***" if i > 0 and cmd[i - 1] == "-pw" else arg for i, arg in enumerate(cmd)]
    if proxy_password := display_desc.get("proxy_password"):
        redacted = [arg.replace(f"-pw {proxy_password}", "-pw ***") for arg in redacted]
    return redacted


def get_ssh_kwargs(exit_ssh=False) -> dict:
    kwargs = {
        "stderr": sys.stderr,
    }
    if WIN32:
        kwargs.update(get_win32_kwargs())
    elif not exit_ssh and not OSX:
        kwargs["start_new_session"] = True
    return kwargs


def start_ssh(display_desc: dict, debug_cb: Callable = noop, **popen_kwargs) -> tuple[Popen, list[str], str]:
    if display_desc.get("is_putty"):
        # special env used by plink:
        env = os.environ.copy()
        env["PLINK_PROTOCOL"] = "ssh"
    else:
        env = display_desc.get("env", get_saved_env())
    kwargs = get_ssh_kwargs(display_desc.get("exit_ssh", False))
    kwargs.update(popen_kwargs)
    cmd = get_ssh_command(display_desc)
    try:
        debug_cb(f"starting {cmd[0]} tunnel")
        sshpass_command = ""
        password = display_desc.get("password")
        if password and not display_desc.get("is_putty", False):
            from xpra.platform.paths import get_sshpass_command
            if sshpass_command := get_sshpass_command():
                # sshpass -e ssh ...
                cmd.insert(0, sshpass_command)
                cmd.insert(1, "-e")
                env["SSHPASS"] = password
                # the password will be used by ssh via sshpass,
                # don't try to authenticate again over the ssh-proxy connection,
                # which would trigger warnings if the server does not require
                # authentication over unix-domain-sockets:
                del display_desc["password"]

        kwargs["env"] = restore_script_env(env)

        log_fn = log.info if is_debug_enabled("ssh") else log.debug
        log_fn("executing ssh command: " + shlex.join(redact_ssh_command(cmd, display_desc)))
        log_fn(f"{kwargs=}")
        child = Popen(cmd, **kwargs)
    except OSError as e:
        cmd_info = shlex.join(redact_ssh_command(cmd, display_desc))
        raise InitExit(ExitCode.SSH_FAILURE,
                       f"Error running ssh command {cmd_info!r}: {e}") from None
    return child, cmd, sshpass_command


def run_command(display_desc: dict) -> int:
    from xpra.net.ssh.command import copy_output
    child, _cmd, _sshpass = start_ssh(display_desc, stdin=DEVNULL, stdout=PIPE, stderr=PIPE)
    with child, ThreadPoolExecutor(max_workers=1) as executor:
        try:
            stderr = executor.submit(copy_output, child.stderr.read1, sys.stderr)
            copy_output(child.stdout.read1, sys.stdout)
            stderr.result()
            code = child.wait()
            return code if code >= 0 else 128 - code
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait()


def connect_to(display_desc: dict, debug_cb: Callable = noop, ssh_fail_cb=connect_failed):
    child, cmd, sshpass_command = start_ssh(display_desc, debug_cb, stdin=PIPE, stdout=PIPE)

    def abort_test(action) -> None:
        """ if ssh dies, we don't need to try to read/write from its sockets """
        exitcode = child.poll()
        if exitcode is not None:
            had_connected = conn.input_bytecount > 0 or conn.output_bytecount > 0
            if had_connected:
                error_message = f"cannot {action} using SSH"
            else:
                error_message = "SSH connection failure"
            sshpass_error = ""
            if sshpass_command:
                if sshpass_error := SSHPASS_ERRORS.get(exitcode, ""):
                    error_message += f": {sshpass_error}"
            debug_cb(error_message)
            ssh_fail_cb(error_message)
            if "ssh_abort" not in display_desc:
                display_desc["ssh_abort"] = True
                if not had_connected:
                    log.error("Error: SSH connection to the xpra server failed")
                    if sshpass_error:
                        log.error(f" {sshpass_error}")
                    else:
                        log.error(" check your username, hostname, display number, firewall, etc")
                    display_name = redact_uri(display_desc["display_name"])
                    log.error(f" for server: {display_name}")
                else:
                    log.error(f"The SSH process has terminated with exit code {exitcode}")
                ssh_cmd_info = " ".join(redact_ssh_command(display_desc["full_ssh"], display_desc))
                log.error(" the command line used was:")
                log.error(f" {ssh_cmd_info}")
            raise ConnectionClosedException(error_message) from None

    def stop_tunnel() -> None:
        close_tunnel_pipes(child)
        if not display_desc.get("exit_ssh", False):
            # leave ssh running
            return
        try:
            if child.poll() is None:
                child.terminate()
        except OSError as term_err:
            log.error(f"Error trying to stop ssh tunnel process: {term_err}", exc_info=True)

    host: str = display_desc["host"]
    port: int = display_desc.get("port", 22)
    username: str = display_desc.get("username", "")
    display: str = display_desc.get("display", "")
    info = {
        "host": host,
        "port": port,
    }
    from xpra.net.bytestreams import TwoFileConnection
    conn = TwoFileConnection(child.stdin, child.stdout,
                             abort_test, target=(host, port),
                             socktype="ssh", close_cb=stop_tunnel, info=info)
    conn.endpoint = host_target_string("ssh", username, host, port, display)
    conn.timeout = 0            # taken care of by abort_test
    conn.process = (child, "ssh", cmd)
    if child.stderr is not None:
        start_thread(stderr_reader, "ssh-stderr-reader", args=(child,), daemon=True)
    return conn


def close_tunnel_pipes(child: Popen) -> None:
    if POSIX:
        # on posix, the tunnel may be shared with other processes
        # so don't kill it... which may leave it behind after use.
        # but at least make sure we close all the pipes:
        for name, fd in {
            "stdin": child.stdin,
            "stdout": child.stdout,
            "stderr": child.stderr,
        }.items():
            try:
                if fd:
                    fd.close()
            except Exception as fd_err:
                log.error(f"Error closing ssh tunnel {name}: {fd_err}")


def stderr_reader(child: Popen) -> None:
    errs: list[str] = []
    while child.poll() is None:
        try:
            # noinspection PyTypeChecker
            v: bytes = child.stderr.readline()
        except OSError:
            log("stderr_reader()", exc_info=True)
            break
        if not v:
            log("SSH EOF on stderr")
            break
        try:
            s = v.rstrip(b"\n\r").decode("utf8")
        except UnicodeDecodeError:
            s = str(v.rstrip(b"\n\r"))
        if s:
            errs.append(s)
    if errs:
        log.warn("SSH stderr:")
        for err in errs:
            log.warn(f" {err}")
