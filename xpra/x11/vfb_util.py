# This file is part of Xpra.
# Copyright (C) 2010 Antoine Martin <antoine@xpra.org>
# Copyright (C) 2008 Nathaniel Smith <njs@pobox.com>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

# DO NOT IMPORT GTK HERE: see
#  http://lists.partiwm.org/pipermail/parti-discuss/2008-September/000041.html
#  http://lists.partiwm.org/pipermail/parti-discuss/2008-September/000042.html
# (also do not import anything that imports gtk)

import glob
import shlex
import signal
from time import monotonic
from typing import Any, NoReturn
from collections.abc import Callable, Sequence
from subprocess import Popen, PIPE, run
import os.path

from xpra.common import noop
from xpra.config import InitException
from xpra.config.vfb import get_Xdummy_confdir
from xpra.util.str_fn import csv, obsc
from xpra.util.env import envint, envbool, shellsub, osexpand, get_exec_env, get_saved_env_var
from xpra.os_util import getuid, getgid, get_hex_uuid, POSIX, OSX, LINUX
from xpra.util.system import is_own_child
from xpra.util.io import is_writable, pollwait, osclose, get_status_output
from xpra.platform.displayfd import read_displayfd, parse_displayfd
from xpra.scripts.display import X11_SOCKET_DIR, find_free_x11_display
from xpra.log import Logger

VFB_WAIT = envint("XPRA_VFB_WAIT", 3)
XVFB_EXTRA_ARGS = os.environ.get("XPRA_XVFB_EXTRA_ARGS", "")
PRIVATE_XAUTH = envbool("XPRA_PRIVATE_XAUTH", False)
XAUTH_PER_DISPLAY = envbool("XPRA_XAUTH_PER_DISPLAY", True)


vfb_logger = None


def get_vfb_logger() -> Logger:
    global vfb_logger
    if not vfb_logger:
        vfb_logger = Logger("server", "x11", "screen")
    return vfb_logger


def create_xorg_device_configs(xorg_conf_dir: str, device_uuid: str, uid: int, gid: int) -> None:
    log = get_vfb_logger()
    log("create_xorg_device_configs(%s, %s, %i, %i)", xorg_conf_dir, device_uuid, uid, gid)
    if not device_uuid:
        return

    def makedir(dirname) -> None:
        log("makedir(%s)", dirname)
        os.mkdir(dirname)
        os.lchown(dirname, uid, gid)

    # create conf dir if needed:
    d = xorg_conf_dir
    dirs: list[str] = []
    while d and not os.path.exists(d):
        log("create_device_configs: dir does not exist: %s", d)
        dirs.insert(0, d)
        d = os.path.dirname(d)
    for d in dirs:
        makedir(d)

    conf_files: list[str] = []
    for i, dev_type in (
        (0, "pointer"),
        (1, "touchpad"),
    ):
        f = save_input_conf(xorg_conf_dir, i, dev_type, device_uuid, uid, gid)
        conf_files.append(f)


def save_input_conf(xorg_conf_dir: str, i, dev_type, device_uuid: str, uid: int, gid: int) -> str:
    # create individual device files:
    upper_dev_type = dev_type[:1].upper()+dev_type[1:]   # ie: Pointer
    product_name = f"Xpra Virtual {upper_dev_type} {device_uuid}"
    identifier = f"xpra-virtual-{dev_type}"
    conf_file = os.path.join(xorg_conf_dir, f"{i:02}-{dev_type}.conf")
    with open(conf_file, "w", encoding="utf8") as f:
        f.write(f"""Section "InputClass"
Identifier "{identifier}"
MatchProduct "{product_name}"
MatchIs{upper_dev_type} "True"
Driver "libinput"
Option "AccelProfile" "flat"
Option "Ignore" "False"
EndSection
""")
        os.fchown(f.fileno(), uid, gid)
    # Option "AccelerationProfile" "-1"
    # Option "AccelerationScheme" "none"
    # Option "AccelSpeed" "-1"
    return conf_file


def valid_xauth(filename: str, uid: int = getuid(), gid: int = getgid(), writable: bool = True) -> str:
    if not filename:
        return ""
    if not os.path.exists(filename):
        return ""
    if writable and not is_writable(filename, uid, gid):
        log = get_vfb_logger()
        log.info(f"ignoring non-writable XAUTHORITY={filename!r}")
        return ""
    return filename


def get_xauthority_path(display_name: str, uid: int = getuid(), gid: int = getgid(), username: str = "") -> str:
    # pylint: disable=import-outside-toplevel
    from xpra.platform.paths import get_xpra_runtime_dir
    # when running as root with `--uid`, the file must be usable by the target user:
    expanded_home = os.path.expanduser(f"~{username}")
    has_home = os.path.exists(expanded_home) and is_writable(expanded_home, uid, gid)
    if PRIVATE_XAUTH or (not has_home and os.environ.get("XDG_RUNTIME_DIR")):
        d = get_xpra_runtime_dir()
        if XAUTH_PER_DISPLAY:
            filename = "Xauthority-" + display_name.lstrip(":")
        else:
            filename = "Xauthority"
    else:
        if has_home:
            d = expanded_home
        else:
            d = os.environ.get("TMPDIR", "/tmp")
        filename = ".Xauthority"
    return os.path.join(d, filename)


def get_xvfb_env(xvfb_executable: str) -> dict[str, str]:
    keep = tuple(f"^{envname}$" for envname in (
        "SHELL", "HOSTNAME", "XMODIFIERS",
        "PWD", "HOME", "USERNAME", "LANG", "TERM", "USER",
        "XDG_RUNTIME_DIR", "XDG_DATA_DIR",
        "PATH", "LD_LIBRARY_PATH",
        "XAUTHORITY",
        "XPRA_SESSION_DIR",
    ))
    env = get_exec_env(keep=keep)
    if xvfb_executable.endswith("Xephyr"):
        env["DISPLAY"] = get_saved_env_var("DISPLAY")
    return env


def patch_xvfb_command_fps(xvfb_cmd: list[str], fps: int) -> None:
    # find the ["-fakescreenfps"] argument:
    try:
        fps_arg = xvfb_cmd.index("-fakescreenfps")
        xvfb_cmd[fps_arg + 1] = str(fps)
    except ValueError:
        from xpra.util.system import can_use_fakescreenfps
        if can_use_fakescreenfps():
            xvfb_cmd += ["-fakescreenfps", str(fps)]


def patch_xvfb_command_geometry(xvfb_cmd: list[str], vfb_geom, pixel_depth: int) -> None:
    if len(vfb_geom) < 2:
        return
    xvfb_executable = xvfb_cmd[0]
    if not (xvfb_executable.endswith("Xvfb") or xvfb_executable.endswith("Xephyr")):
        return
    w, h = vfb_geom[:2]
    pixel_depth = pixel_depth or 32
    if pixel_depth not in (8, 16, 24, 30, 32):
        raise ValueError(f"unsupported pixel depth {pixel_depth}")
    # find the ["-screen"] or ["screen", "0"] arguments:
    try:
        screen_arg = xvfb_cmd.index("-screen")
    except ValueError:
        # not found!
        screen_arg = -1
    if screen_arg > 0:
        # remove the screen number if specified:
        try:
            no_arg = xvfb_cmd.index("0")
        except ValueError:
            no_arg = -1
        if no_arg > 0 and no_arg == screen_arg + 1:
            xvfb_cmd.pop(no_arg)
        # remove the "-screen" argument and the geometry that follows:
        xvfb_cmd.pop(screen_arg)
        xvfb_cmd.pop(screen_arg)
    # this is the geometry we want to add:
    if xvfb_cmd[0].endswith("Xvfb"):
        # ie: "-screen 0 8192x4096x32"
        xvfb_cmd += ["-screen", "0", f"{w}x{h}x{pixel_depth}"]
    else:
        # play it safe, don't specify the screen number:
        xvfb_cmd += ["-screen", f"{w}x{h}x{pixel_depth}"]


def has_config_arg(xvfb_cmd: Sequence[str]) -> bool:
    """
    Whether `start_Xvfb` will find the `-config` argument that `patch_uinput` needs,
    ie: whether the uinput devices will be used by the vfb.
    (`start_Xvfb` appends `XVFB_EXTRA_ARGS` to the command before calling `patch_uinput`)
    """
    return "-config" in xvfb_cmd or "-config" in shlex.split(XVFB_EXTRA_ARGS)


def patch_uinput(xvfb_cmd: list[str]) -> bool:
    # use uinput:
    # identify -config xorg.conf argument and replace it with the uinput one:
    try:
        config_argindex = xvfb_cmd.index("-config")
    except ValueError:
        log = get_vfb_logger()
        log.warn("Warning: cannot use uinput")
        log.warn(" '-config' argument not found in the xvfb command")
        return False
    if config_argindex + 1 >= len(xvfb_cmd):
        raise InitException("invalid xvfb command string: -config should not be last")
    xorg_conf = xvfb_cmd[config_argindex + 1]
    if xorg_conf.endswith("xorg.conf"):
        xorg_conf = xorg_conf.replace("xorg.conf", "xorg-uinput.conf")
        if os.path.exists(xorg_conf):
            xvfb_cmd[config_argindex + 1] = xorg_conf
    return True


def check_xorg_config(xvfb_cmd: list[str]) -> None:
    # without its config file, Xorg probes the real hardware instead of using the dummy driver,
    # and tries to take over a VT - which may interfere with other sessions (see #2834)
    try:
        xorg_conf = xvfb_cmd[xvfb_cmd.index("-config") + 1]
    except (ValueError, IndexError):
        return
    # relative paths are resolved by Xorg using its own search path:
    if os.path.isabs(xorg_conf) and not os.path.exists(xorg_conf):
        raise InitException(f"Xorg configuration file {xorg_conf!r} not found")


def patch_pixel_depth(xvfb_cmd: list[str], depth: int) -> None:
    try:
        config_argindex = xvfb_cmd.index("-depth")
    except ValueError:
        # maybe add it?
        xvfb_executable = xvfb_cmd[0]
        if xvfb_executable.endswith("Xorg") or xvfb_executable.endswith("Xdummy"):
            xvfb_cmd.append("-depth")
            xvfb_cmd.append(str(depth))
        return
    if config_argindex + 1 >= len(xvfb_cmd):
        raise InitException("invalid xvfb command string: -depth should not be last")
    xvfb_cmd[config_argindex + 1] = str(depth)


def get_logfile_arg(xvfb_cmd: list[str]) -> str:
    try:
        logfile_argindex = xvfb_cmd.index('-logfile')
        if logfile_argindex + 1 >= len(xvfb_cmd):
            raise InitException("invalid xvfb command string: -logfile should not be last")
        return xvfb_cmd[logfile_argindex+1]
    except ValueError:
        return ""


def mklogdir(xorg_log_file: str, uid: int, gid: int) -> None:
    # make sure the Xorg log directory exists:
    xorg_log_dir = os.path.dirname(xorg_log_file)
    if os.path.exists(xorg_log_dir):
        return
    log = get_vfb_logger()
    try:
        log("creating Xorg log dir '%s'", xorg_log_dir)
        os.mkdir(xorg_log_dir, 0o700)
        if POSIX and uid != getuid() or gid != getgid():
            try:
                os.lchown(xorg_log_dir, uid, gid)
            except OSError:
                log("lchown(%s, %i, %i)", xorg_log_dir, uid, gid, exc_info=True)
    except OSError as e:
        raise InitException(f"failed to create the Xorg log directory {xorg_log_dir!r}: {e}") from None


def get_user_popen_args(uid: int, gid: int) -> dict[str, Any]:
    """
    The `Popen` arguments for running a command as the user `uid` and `gid` when we're running as root.
    `Popen` switches uid, gid and groups after forking, in C, which is safe even when we have other threads,
    unlike calling `setuidgid()` from a `preexec_fn`: running python code in the child of a multithreaded
    process can deadlock, ie: if another thread was holding a lock used by `os.initgroups()`.
    The groups are looked up here, in the parent process.
    """
    if not POSIX or getuid() != 0 or (uid == 0 and gid == 0):
        return {}
    from pwd import getpwuid
    try:
        username = getpwuid(uid).pw_name
    except KeyError:
        raise ValueError(f"uid {uid} not found") from None
    return {
        "user": uid,
        "group": gid,
        "extra_groups": os.getgrouplist(username, gid),
    }


def x11_socket_dir_writable(uid: int, gid: int) -> bool:
    if os.path.exists(X11_SOCKET_DIR):
        return is_writable(X11_SOCKET_DIR, uid, gid)
    # the X11 server will have to create it:
    return is_writable(os.path.dirname(X11_SOCKET_DIR), uid, gid)


def start_Xvfb(xvfb_cmd: Sequence[str], vfb_geom, pixel_depth: int, fps: int, display_name: str, cwd,
               uid: int, gid: int, username: str, uinput_uuid="",
               prepare_uinput: Callable[[], None] = noop, uinput_seat="") -> tuple[Popen, str]:
    if not POSIX:
        raise InitException(f"starting an Xvfb is not supported on {os.name}")
    if not xvfb_cmd:
        raise InitException("the 'xvfb' command is not defined")
    if not display_name:
        raise ValueError("no display name")

    log = get_vfb_logger()
    log("start_Xvfb%s XVFB_EXTRA_ARGS=%s",
        (xvfb_cmd, vfb_geom, pixel_depth, fps, display_name, cwd, uid, gid, username, uinput_uuid, uinput_seat),
        XVFB_EXTRA_ARGS)
    use_display_fd = display_name[0] == "S"

    if OSX and not os.path.exists("/tmp/.X11-unix"):
        if getuid() == 0:
            try:
                os.mkdir("/tmp/.X11-unix", 0o1777)
            except OSError as e:
                raise InitException(f"failed to create /tmp/.X11-unix: {e}") from None
        else:
            # we can't create it directly, but running XQuartz will create it for us:
            # best ot use an X11 utility like `xset` rather than `open -a XQuartz`
            # because XQuartz will also launch an `xterm` - which we do not want.
            from xpra.platform.paths import get_app_dir
            base = get_app_dir()
            xset = os.path.join(base, "Resources", "bin", "xset")
            if not os.path.exists(xset) or not os.path.isfile(xset):
                raise InitException(f"xset not found at {xset!r}")
            log("using xset to start XQuartz and create /tmp/.X11-unix")
            code, out, err = get_status_output([xset, "-q"])
            if code != 0:
                log.warn("Warning: xset failed and returned %i", code)
                log.warn(" error output: %r", err.strip())
            log("xset -q output: %r", out.strip())
            if not os.path.exists("/tmp/.X11-unix"):
                raise InitException("XQuartz failed to create /tmp/.X11-unix, cannot start Xvfb")

    if use_display_fd and not x11_socket_dir_writable(uid, gid):
        # in `-displayfd` mode, the X11 server rejects every display number
        # for which it cannot create the socket file, so we have to choose one for it:
        if not LINUX:
            raise InitException(f"{X11_SOCKET_DIR!r} is not writable, cannot start a new display")
        display_name = find_free_x11_display()
        log.info(f"{X11_SOCKET_DIR!r} is not writable, using display {display_name}")
        use_display_fd = False

    etc_prefix = os.environ.get("XPRA_INSTALL_PREFIX", "")
    if etc_prefix.endswith("/usr"):
        etc_prefix = etc_prefix[:-4]

    subs: dict[str, str] = {
        "DISPLAY": display_name,
        "XORG_CONFIG_PREFIX": os.environ.get("XORG_CONFIG_PREFIX", etc_prefix),
    }

    def pathexpand(s: str) -> str:
        return osexpand(s, actual_username=username, uid=uid, gid=gid, subs=subs)
    subs |= {
        "XPRA_LOG_DIR": pathexpand(os.environ.get("XPRA_LOG_DIR", "")),
    }

    # identify logfile argument if it exists,
    # as we may have to rename it, or create the directory for it:
    # make sure all path values are expanded:
    xvfb_cmd = [pathexpand(s) for s in xvfb_cmd]
    if XVFB_EXTRA_ARGS:
        xvfb_cmd += shlex.split(XVFB_EXTRA_ARGS)
    if fps > 0:
        patch_xvfb_command_fps(xvfb_cmd, fps)
    if pixel_depth > 0:
        patch_pixel_depth(xvfb_cmd, pixel_depth)
    if vfb_geom:
        patch_xvfb_command_geometry(xvfb_cmd, vfb_geom, pixel_depth)

    xorg_log_file = get_logfile_arg(xvfb_cmd)
    tmp_xorg_log_file = ""
    if xorg_log_file:
        if use_display_fd:
            # keep track of it, so that we can rename it later:
            tmp_xorg_log_file = xorg_log_file
        mklogdir(xorg_log_file, uid, gid)

    if uinput_uuid and patch_uinput(xvfb_cmd):
        # create uinput device definition files:
        # (we have to assume that Xorg is configured to use this path..)
        xorg_conf_dir = pathexpand(get_Xdummy_confdir())
        create_xorg_device_configs(xorg_conf_dir, uinput_uuid, uid, gid)
        prepare_uinput()
        if uinput_seat:
            # only use the input devices on this seat: the session's own devices
            xvfb_cmd += ["-seat", uinput_seat]
    check_xorg_config(xvfb_cmd)

    xvfb_executable = xvfb_cmd[0]
    env = get_xvfb_env(xvfb_executable)
    log(f"xvfb env={env}")
    xvfb = None
    try:
        if use_display_fd:
            def displayfd_err(msg: str) -> NoReturn:
                if xvfb and xvfb.poll() is None:
                    log.error(" stopping vfb process with pid %i", xvfb.pid)
                    xvfb.terminate()
                raise InitException(f"{xvfb_executable}: {msg}")
            r_pipe, w_pipe = os.pipe()
            try:
                os.set_inheritable(w_pipe, True)
                xvfb_cmd += ["-displayfd", str(w_pipe)]
                xvfb_cmd[0] = f"{xvfb_executable}-for-Xpra-" + display_name.lstrip(":")

                # pylint: disable=consider-using-with
                xvfb = Popen(xvfb_cmd, executable=xvfb_executable,
                             process_group=0, **get_user_popen_args(uid, gid),
                             cwd=cwd, env=env, pass_fds=(w_pipe,))
                if xvfb.poll() is not None:
                    raise InitException(f"xvfb command has terminated: {xvfb_cmd}")
                # Read the display number from the pipe we gave to Xvfb
                try:
                    buf = read_displayfd(r_pipe, proc=xvfb)
                except OSError as e:
                    buf = b""
                    log("read_displayfd(%s)", r_pipe, exc_info=True)
                    displayfd_err(f"failed to read displayfd pipe {r_pipe}: {e}")
            finally:
                osclose(r_pipe, w_pipe)
            n = parse_displayfd(buf, displayfd_err)
            if n < 0:
                displayfd_err(f"failed to parse displayfd output {buf!r}")
            new_display_name = f":{n}"
            log(f"Using display number provided by {xvfb_executable}: {new_display_name}")
            if tmp_xorg_log_file:
                # ie: ${HOME}/.xpra/Xorg.${DISPLAY}.log -> /home/antoine/.xpra/Xorg.S14700.log
                f0 = shellsub(tmp_xorg_log_file, subs)
                subs["DISPLAY"] = new_display_name
                # ie: ${HOME}/.xpra/Xorg.${DISPLAY}.log -> /home/antoine/.xpra/Xorg.:1.log
                f1 = shellsub(tmp_xorg_log_file, subs)
                if f0 != f1:
                    try:
                        os.rename(f0, f1)
                    except Exception as e:
                        log.warn("Warning: failed to rename Xorg log file,")
                        log.warn(f" from {f0!r} to {f1!r}")
                        log.warn(f" {e}")
            display_name = new_display_name
        else:
            # use display specified
            xvfb_cmd[0] = f"{xvfb_executable}-for-Xpra-"+display_name.lstrip(":")
            xvfb_cmd.append(display_name)

            log("xvfb_cmd=%s", xvfb_cmd)
            # lead our own process group (new session), so `kill_xvfb` can stop the wrapper script's children too
            # (ie: weston and Xwayland started by `xpra_weston_xvfb`)
            # pylint: disable=consider-using-with
            xvfb = Popen(xvfb_cmd, executable=xvfb_executable,
                         start_new_session=True, **get_user_popen_args(uid, gid),
                         stdin=PIPE, env=env)
    except OSError as e:
        log("Popen%s", (xvfb_cmd, xvfb_executable, cwd), exc_info=True)
        raise InitException(f"failed to execute xvfb command {xvfb_cmd}: {e}") from None
    except Exception:
        if xvfb and xvfb.poll() is None:
            log.error(" stopping vfb process with pid %i", xvfb.pid)
            xvfb.terminate()
        raise
    log("xvfb process=%s", xvfb)
    log("display_name=%s", display_name)
    return xvfb, display_name


def start_xvfb_standalone(xvfb_cmd: list[str], sessions_dir: str, pixel_depth=0, fps=0, display_name="",
                          daemon=False) -> int:
    # we may have to tweak the environment to emulate having an xpra session
    # as the default xvfb commands may refer to $XAUTHORITY and $XPRA_SESSION_DIR
    xauthority = os.environ.get("XAUTHORITY", "")
    uses_xauthority = "$XAUTHORITY" in xvfb_cmd
    if uses_xauthority and not valid_xauth(xauthority):
        xauthority = osexpand(get_xauthority_path(display_name))
        os.environ["XAUTHORITY"] = xauthority
    if "$XPRA_SESSION_DIR" in xvfb_cmd and "XPRA_SESSION_DIR" not in os.environ:
        from xpra.scripts.session import make_session_dir
        session_dir = make_session_dir("xvfb", sessions_dir, display_name)
        os.environ["XPRA_SESSION_DIR"] = session_dir
    vfb_geom = ()
    cwd = os.getcwd()

    def start() -> tuple[Popen, str]:
        return start_Xvfb(xvfb_cmd, vfb_geom, pixel_depth, fps, display_name,
                          cwd, uid=getuid(), gid=getgid(), username="", uinput_uuid="")
    try:
        if uses_xauthority:
            # we know which auth file the X server reads, so we can give it a cookie:
            xvfb, actual_display_name = start_with_xauth_cookie(xauthority, get_hex_uuid(), getuid(), getgid(), start)
        else:
            xvfb, actual_display_name = start()
    except Exception:
        log = get_vfb_logger()
        log.error("Error starting xvfb", exc_info=True)
        raise
    if actual_display_name != display_name:
        print(f"display {actual_display_name!r} started")
    if uses_xauthority:
        print(f"xauth cookie added to {xauthority!r}")
    print(f"xvfb pid: {xvfb.pid}")
    if daemon:
        return 0
    # the vfb leads its own process group, so it does not receive the signals sent to ours,
    # we have to stop it ourselves - and not just for control-c (`SIGINT`):
    received = signal.SIGINT

    def stop(signum: int, _frame) -> NoReturn:
        nonlocal received
        received = signum
        raise KeyboardInterrupt()
    stop_signals = (signal.SIGTERM, signal.SIGHUP)
    previous_handlers = {signum: signal.signal(signum, stop) for signum in stop_signals}
    try:
        return xvfb.wait()
    except KeyboardInterrupt:
        try:
            terminate_xvfb(xvfb.pid)
        except OSError as e:
            print(f"failed to terminate xvfb process: {e}")
        return 128 + received
    finally:
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)


def terminate_xvfb(xvfb_pid: int) -> None:
    """
    Sends `SIGTERM` to the vfb, raises `OSError` if that fails.
    """
    if POSIX and is_own_child(xvfb_pid) and os.getpgid(xvfb_pid) == xvfb_pid != os.getpgrp():
        # the vfb leads its own process group (`start_Xvfb` uses `setpgrp` or `setsid`),
        # so this also stops any processes started by a wrapper script:
        get_vfb_logger()("killing process group %i", xvfb_pid)
        os.killpg(xvfb_pid, signal.SIGTERM)
    else:
        os.kill(xvfb_pid, signal.SIGTERM)


def kill_xvfb(xvfb_pid: int) -> None:
    log = get_vfb_logger()
    log.info("killing xvfb with pid %s", xvfb_pid)
    try:
        terminate_xvfb(xvfb_pid)
    except OSError as e:
        log.info("failed to kill xvfb process with pid %s:", xvfb_pid)
        log.info(" %s", e)
    xauthority = os.environ.get("XAUTHORITY", "")
    if PRIVATE_XAUTH and xauthority and os.path.exists(xauthority):
        os.unlink(xauthority)


def set_initial_resolution(resolutions, dpi: int = 0) -> None:
    log = get_vfb_logger()
    log("set_initial_resolution(%s)", resolutions)
    try:
        # pylint: disable=import-outside-toplevel
        from xpra.x11.bindings.randr import RandRBindings
        # try to set a reasonable display size:
        randr = RandRBindings()
        if not randr.has_randr():
            log.warn("Warning: no RandR support,")
            log.warn(" default virtual display size unchanged")
            return
        if randr.is_dummy16():
            monitors = {}
            x, y = 0, 0
            for i, res in enumerate(resolutions):
                assert len(res) == 3
                if not all(isinstance(v, int) for v in res):
                    raise ValueError(f"resolution values must be ints, found: {res} ({csv(type(v) for v in res)})")
                w, h, hz = res
                mdpi = dpi
                # guess the DPI if we don't have one:
                if mdpi <= 0:
                    # use a higher DPI for higher resolutions
                    if w >= 4096 or h >= 2560:
                        mdpi = 144
                    elif w >= 2560 or h >= 1440:
                        mdpi = 120
                    else:
                        mdpi = 96

                def rdpi(v: int) -> int:
                    return round(v * 25.4 / mdpi)
                monitors[i] = {
                    "name": f"VFB-{i}",
                    "primary": i == 0,
                    "geometry": (x, y, w, h),
                    "width-mm": rdpi(w),
                    "height-mm": rdpi(h),
                    "refresh-rate": hz*1000,
                    "automatic": True,
                }
                x += w
                # arranging vertically:
                # y += h
            randr.set_crtc_config(monitors)
            return
        res = resolutions[0][:2]
        sizes = randr.get_xrr_screen_sizes()
        size = randr.get_screen_size()
        log(f"RandR available, current {size=}, sizes available={sizes}")
        if res not in sizes:
            log.warn(f"Warning: cannot set resolution to {res}")
            log.warn(" (this resolution is not available)")
        elif res == size:
            log(f"initial resolution already set: {res}")
        else:
            log(f"RandR setting new screen size to {res}")
            randr.set_screen_size(*res)
    except Exception as e:
        log(f"set_initial_resolution({resolutions})", exc_info=True)
        log.error("Error: failed to set the default screen size:")
        log.estr(e)


def run_xauth(filename: str, commands: Sequence[str], uid: int, gid: int) -> None:
    """
    Runs the xauth `commands` on `filename`, raises `OSError` if that fails.
    The commands are passed on stdin, because any local user can read the command line of any process.
    """
    xauth_args = ["-f", filename, "source", "-"]
    xauth_input = "".join(f"{command}\n" for command in commands).encode()
    xauth_cmd = ["xauth"] + xauth_args

    popen_args = get_user_popen_args(uid, gid)
    start = monotonic()
    log = get_vfb_logger()
    log("xauth command: %s", xauth_cmd)
    code = run(xauth_cmd, input=xauth_input, start_new_session=True, **popen_args).returncode
    end = monotonic()
    elapsed = round(end-start)
    if code != 0 and elapsed >= 10:
        log.warn(f"Warning: xauth command took {elapsed} seconds and failed")
        # took more than 10 seconds to fail, check for stale locks:
        if glob.glob(f"{filename}-*"):
            log.warn("Warning: trying to clean some stale xauth locks")
            xauth_cmd = ["xauth", "-b"]+xauth_args
            log(f"xauth command: {xauth_cmd}")
            code = run(xauth_cmd, input=xauth_input, start_new_session=True, **popen_args).returncode
    if code != 0:
        raise OSError(f"command \"{' '.join(xauth_cmd)}\" returned non-zero exit code: {code}")


def xauth_add(filename: str, display_name: str, xauth_data: str, uid: int, gid: int, remove: str = "") -> None:
    """
    Adds the cookie for `display_name`.
    The `remove` entry is removed in the same xauth run, so the file is never left without the cookie.
    """
    commands = [f"add {display_name} MIT-MAGIC-COOKIE-1 {xauth_data}"]
    log_commands = [f"add {display_name} MIT-MAGIC-COOKIE-1 {obsc(xauth_data)}"]
    if remove:
        commands.append(f"remove {remove}")
        log_commands.append(f"remove {remove}")
    log = get_vfb_logger()
    log("xauth_add%s commands=%s", (filename, display_name, obsc(xauth_data), uid, gid, remove), log_commands)
    try:
        run_xauth(filename, commands, uid, gid)
    except OSError as e:
        # trying to continue anyway!
        log.error(f"Error adding xauth entry for {display_name}")
        log.error(f" using xauth commands {log_commands}:")
        log.estr(e)


def xauth_remove(filename: str, display_name: str, uid: int, gid: int) -> None:
    try:
        run_xauth(filename, [f"remove {display_name}"], uid, gid)
    except OSError as e:
        log = get_vfb_logger()
        log.warn(f"Warning: failed to remove xauth entry for {display_name}")
        log.warn(f" {e}")


def start_with_xauth_cookie(xauthority: str, xauth_data: str, uid: int, gid: int,
                            start: Callable[[], tuple[Popen, str]]) -> tuple[Popen, str]:
    """
    Calls `start` to start the X server, with the cookie already in its auth file.
    Until it finds a cookie there, the X server lets any local client connect,
    and those clients keep their access afterwards.
    We may not know the display number yet (`-displayfd` mode),
    so the cookie is added under a placeholder name that no client looks up,
    then replaced with the real display name once the X server has started.
    """
    placeholder = f"xpra-pending-{os.getpid()}/unix:0"
    xauth_add(xauthority, placeholder, xauth_data, uid, gid)
    try:
        xvfb, display_name = start()
    except Exception:
        xauth_remove(xauthority, placeholder, uid, gid)
        raise
    xauth_add(xauthority, display_name, xauth_data, uid, gid, remove=placeholder)
    return xvfb, display_name


def check_xvfb_process(xvfb=None, cmd: str = "Xvfb", timeout: int = 0, command=()) -> bool:
    if xvfb is None:
        # we don't have a process to check
        return True
    if pollwait(xvfb, timeout) is None:
        # process is running
        return True
    log = get_vfb_logger()
    log.error("")
    log.error("%s command has terminated! xpra cannot continue", cmd)
    log.error(" if the display is already running, try a different one,")
    log.error(" if the `xvfb` command is invalid, try a different one")
    if command:
        log.error(" full command: %r", shlex.join(command))
    log.error("")
    return False


def verify_display_ready(xvfb, display_name: str, shadowing_check=True, log_errors=True, timeout=VFB_WAIT) -> bool:
    from xpra.x11.bindings.wait_for_x_server import wait_for_x_server  # pylint: disable=import-outside-toplevel
    # Whether we spawned our server or not, it is now running -- or at least
    # starting.  First wait for it to start up:
    try:
        wait_for_x_server(display_name, timeout)
    except Exception as e:
        log = get_vfb_logger()
        log("verify_display_ready%s", (xvfb, display_name, shadowing_check), exc_info=True)
        if log_errors:
            log.error(f"Error: failed to connect to display {display_name!r}")
            log.estr(e)
        return False
    if shadowing_check and not check_xvfb_process(xvfb):
        # if we're here, there is an X11 server, but it isn't the one we started!
        log = get_vfb_logger()
        log("verify_display_ready%s display exists, but the vfb process has terminated",
            (xvfb, display_name, shadowing_check, log_errors))
        if log_errors:
            log.error(f"There is an X11 server already running on display {display_name}:")
            log.error("You may want to use:")
            log.error(f"  'xpra upgrade {display_name}' if an instance of xpra is still connected to it")
            log.error(f"  'xpra --use-display start {display_name}' to connect xpra to an existing X11 server only")
            log.error("")
        return False
    return True


def main() -> None:
    # pylint: disable=import-outside-toplevel
    import sys
    display = ""
    if len(sys.argv) > 1:
        display = sys.argv[1]
    from xpra.x11.bindings.wait_for_x_server import wait_for_x_server
    wait_for_x_server(display, VFB_WAIT)
    print("OK")


def run_xvfb(options, args: list[str]) -> int:
    display = "S" + str(os.getpid())
    if args:
        display = args[0]
        if not display.startswith(":"):
            raise ValueError(f"invalid display format {display!r}")
    from xpra.util.parsing import get_refresh_rate_for_value
    from xpra.config.vfb import xvfb_command
    fps = get_refresh_rate_for_value(options.refresh_rate, 60) if options.refresh_rate else 0
    xvfb_cmd = xvfb_command(options.xvfb, options.pixel_depth, options.dpi, fps)
    return start_xvfb_standalone(xvfb_cmd, options.sessions_dir, options.pixel_depth, fps, display, options.daemon)


if __name__ == "__main__":
    main()
