#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2016 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import shutil
import signal
import sys
import time
import tempfile
import unittest
import subprocess
from typing import NoReturn

from xpra.util.str_fn import repr_ellipsized, bytestostr
from xpra.util.env import envint, envbool, osexpand, set_environ, OSEnvContext
from xpra.os_util import (
    OSX, POSIX,
)
from xpra.util.io import pollwait
from xpra.platform.paths import get_xpra_command
from xpra.platform.dotxpra import DISPLAY_PREFIX
from xpra.scripts.display import X11_SOCKET_DIR, stat_display_socket
from xpra.config.defaults import get_defaults

from xpra.log import Logger

log = Logger("test")

XPRA_TEST_DEBUG = envbool("XPRA_TEST_DEBUG", False)
XVFB_TIMEOUT = envint("XPRA_TEST_XVFB_TIMEOUT", 8)
DELETE_TEMP_FILES = envbool("XPRA_DELETE_TEMP_FILES", True)
SHOW_XORG_OUTPUT = envbool("XPRA_SHOW_XORG_OUTPUT", False)
TEST_XVFB_COMMAND = os.environ.get("XPRA_TEST_VFB_COMMAND", "Xvfb")


def read_proc_pipe(fileobj, filetype="stdout") -> str:
    if not (fileobj and getattr(fileobj, "name", "") and os.path.exists(fileobj.name)):
        return ""
    try:
        with open(fileobj.name, "rb") as f:
            data = f.read()
    except OSError as e:
        return f"(failed to read {filetype} file {fileobj.name!r}: {e})"
    return data.decode("latin1").rstrip("\n\r")


def proc_pipes_str(proc) -> str:
    out = ""
    for filetype in ("stdout", "stderr"):
        fileobj = getattr(proc, f"{filetype}_file", None)
        if text := read_proc_pipe(fileobj, filetype):
            out += f"\n----- {filetype} ({fileobj.name}) -----\n{text}"
        else:
            out += f"\n----- no {filetype} -----"
    return out


def show_proc_pipes(proc) -> None:
    for line in proc_pipes_str(proc).splitlines():
        log.warn("%s", line)


def show_proc_error(proc, msg) -> NoReturn:
    if not proc:
        raise Exception("command failed to start: %s" % msg)
    log.warn("%s failed:", proc.command)
    returncode = proc.poll()
    log.warn("returncode=%s", returncode)
    sigsys = getattr(signal, "SIGSYS", 0)
    if sigsys and returncode in (-sigsys, 128 + sigsys):
        msg += " (killed by SIGSYS: a seccomp filter blocked a system call, see docs/Usage/Seccomp.md)"
    # include the subprocess output in the exception itself:
    # `log.warn` output ends up detached from the traceback in the test logs,
    # so the captured stdout/stderr would otherwise be effectively hidden
    raise Exception(f"{msg} command={proc.command}{proc_pipes_str(proc)}")


class DisplayContext(OSEnvContext):

    def __init__(self):
        OSEnvContext.__init__(self)
        self.xvfb_process = None

    def __enter__(self):
        OSEnvContext.__enter__(self)
        if POSIX and not OSX:
            ProcessTestUtil.setUpClass()
            self.stu = ProcessTestUtil()
            # don't call `self.stu.setUp()`: `start_Xvfb` builds its own environment,
            # and adding variables to the environment is not thread safe (see `set_environ`):
            # the toolkit threads started by a previous `DisplayContext` may still be calling `getenv()`
            self.xvfb_process = self.stu.start_Xvfb()
            os.environ["GDK_BACKEND"] = "x11"
            os.environ["DISPLAY"] = self.xvfb_process.display or ""
            self.open_display_source(os.environ["DISPLAY"])

    def __exit__(self, *_args):
        if self.xvfb_process:
            # the GDK display connection must be closed *before* the Xvfb it is connected to:
            # a connection left pointing at a dead Xvfb causes an X11 IO error
            # the next time any code iterates a GTK main loop,
            # and GDK's IO error handler terminates the whole process
            # (killing every test that would have run after this one)
            # the toolkit objects which are no longer referenced must also be freed before that:
            # once the display is gone, freeing them crashes
            import gc
            gc.collect()
            self.close_display_source()
            self.xvfb_process.terminate()
            self.xvfb_process = None
            self.stu.tearDown()
            ProcessTestUtil.tearDownClass()
            # keep the variables set by `__enter__` rather than removing them,
            # so the next `DisplayContext` only replaces their values instead of adding them back:
            for k in ("DISPLAY", "GDK_BACKEND"):
                self.env.setdefault(k, "")
        OSEnvContext.__exit__(self)

    @staticmethod
    def open_display_source(display_name: str) -> None:
        from xpra.os_util import gi_import
        Gdk = gi_import("Gdk")
        manager = Gdk.DisplayManager.get()
        if manager.get_default_display() is None:
            # a previous `DisplayContext` closed the default display,
            # and GDK does not open a new one by itself:
            gdk_display = Gdk.Display.open(display_name)
            if gdk_display is None:
                raise RuntimeError(f"failed to open display {display_name!r}")
            manager.set_default_display(gdk_display)
        from xpra.x11.gtk.display_source import init_gdk_display_source
        init_gdk_display_source()
        # a test module may have imported Gtk before there was a display,
        # and Gtk's python overrides then refuse to create any window:
        gtk_overrides = sys.modules.get("gi.overrides.Gtk")
        if gtk_overrides and not getattr(gtk_overrides, "initialized", True):
            Gtk = gi_import("Gtk")
            result = Gtk.init_check()
            gtk_overrides.initialized = result[0] if isinstance(result, tuple) else bool(result)

    @staticmethod
    def close_display_source() -> None:
        from xpra.x11.gtk import display_source
        gdk_display = display_source.display
        display_source.close_gdk_display_source()
        if gdk_display:
            gdk_display.close()
        from xpra.x11.bindings.display_source import clear_display
        clear_display()

    def __repr__(self):
        return "DisplayContext"


class ProcessTestUtil(unittest.TestCase):
    test_xvfb_command = TEST_XVFB_COMMAND

    def __init__(self, methodName='runTest'):
        if not hasattr(self, "runTest"):
            self.runTest = None
        unittest.TestCase.__init__(self, methodName)

    @classmethod
    def setUpClass(cls):
        cls.display_start = 100
        cls.temp_files = []
        cls.processes = []
        cls.xauthority_temp = None  #tempfile.NamedTemporaryFile(prefix="xpra-test.", suffix=".xauth", delete=False)
        #cls.xauthority_temp.close()
        #os.environ["XAUTHORITY"] = os.path.expanduser(cls.xauthority_temp.name)
        cls.default_env = os.environ.copy()
        cls.default_env.update({
            "XPRA_LOG_DIR": tempfile.gettempdir(),
            "XPRA_NOTTY": "1",
            "XPRA_WAIT_FOR_INPUT": "0",
            # `xpra list` re-probes the sockets it cannot identify,
            # and the default timeout for doing so is longer
            # than the time the tests are willing to wait for it:
            "XPRA_LIST_REPROBE_TIMEOUT": "5",
        })
        cls.default_config = get_defaults()
        log("setUpClass(%s) default_env=%s", cls, cls.default_env)

    @classmethod
    def tearDownClass(cls):
        if cls.xauthority_temp:
            os.unlink(cls.xauthority_temp.name)
        cls.stop_commands()
        if DELETE_TEMP_FILES:
            for x in cls.temp_files:
                try:
                    os.unlink(x)
                except OSError:
                    pass

    @classmethod
    def stop_commands(cls):
        for x in cls.processes:
            try:
                if x.poll() is None:
                    x.terminate()
                if stdout_file := getattr(x, "stdout_file", None):
                    try:
                        stdout_file.close()
                    except OSError:
                        pass
                if stderr_file := getattr(x, "stderr_file", None):
                    try:
                        stderr_file.close()
                    except OSError:
                        pass
            except OSError:
                log.error("failed to stop subprocess %s", x)

        def get_wait_for():
            return tuple(proc for proc in cls.processes if proc.poll() is None)

        wait_for = get_wait_for()
        start = time.monotonic()
        while wait_for and time.monotonic() - start < 5:
            if len(wait_for) == 1:
                pollwait(wait_for[0])
            else:
                time.sleep(1)
            wait_for = get_wait_for()

    def setUp(self):
        set_environ(self.default_env)

    @classmethod
    def get_default_run_env(cls):
        env = dict((k, v) for k, v in cls.default_env.items() if k.startswith(("XPRA", "COVERAGE_")) or k in (
            "HOME", "HOSTNAME", "SHELL", "TERM",
            "USER", "USERNAME", "PATH",
            "XAUTHORITY", "PWD",
            "PYTHONPATH", "SYSTEMROOT",
            "DBUS_SESSION_BUS_ADDRESS",
            "XDG_RUNTIME_DIR",
        ))
        log("get_default_run_env() env(%s)=%s", repr_ellipsized(cls.default_env), env)
        env["NO_AT_BRIDGE"] = "1"
        return env

    def get_run_env(self):
        return self.get_default_run_env()

    @classmethod
    def which(cls, cmd):
        return shutil.which(cmd) or cmd

    def run_command(self, command, **kwargs):
        return self.class_run_command(command, **kwargs)

    @classmethod
    def class_run_command(cls, command, **kwargs):
        if "env" not in kwargs:
            kwargs["env"] = cls.get_default_run_env()
        stdout_file = stderr_file = None
        if isinstance(command, (list, tuple)):
            strcommand = " ".join("'%s'" % x for x in command)
        else:
            strcommand = command
        if XPRA_TEST_DEBUG:
            log("************************")
            log("class_run_command(%s, %s)", command, repr_ellipsized(str(kwargs), 80))
            log("************************")
        else:
            if "stdout" not in kwargs:
                stdout_file = cls._temp_file(prefix="xpra-stdout-")
                kwargs["stdout"] = stdout_file
                log("stdout: %s for %s", stdout_file.name, strcommand)
            if "stderr" not in kwargs:
                stderr_file = cls._temp_file(prefix="xpra-stderr-")
                kwargs["stderr"] = stderr_file
                log("stderr: %s for %s", stderr_file.name, strcommand)
        try:
            log("class_run_command%s", (command, kwargs))
            proc = subprocess.Popen(args=command, **kwargs)
            proc.command = command
            proc.stdout_file = stdout_file
            proc.stderr_file = stderr_file
        except OSError as e:
            log.warn("class_run_command(%s, %s) %s", command, kwargs, e)
            raise
        cls.processes.append(proc)
        return proc

    @classmethod
    def get_xpra_cmd(cls):
        cmd = get_xpra_command()
        if cmd == ["xpra"]:
            cmd = [bytestostr(cls.which("xpra"))]
        pyexename = os.environ.get("PYTHON", "python3")
        exe = bytestostr(cmd[0])
        if exe.endswith(".exe"):
            exe = exe[:-4]
        if not (exe.endswith("python") or exe.endswith(pyexename) or exe == "coverage"):
            #prepend python / python3:
            cmd = [pyexename] + cmd
        return cmd

    @classmethod
    def show_proc_pipes(cls, proc):
        show_proc_pipes(proc)

    @classmethod
    def show_proc_error(cls, proc, msg):
        show_proc_error(proc, msg)

    @classmethod
    def get_command_output(cls, command, env=None, **kwargs):
        proc = cls.class_run_command(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
        out = proc.communicate()[0]
        return out

    @classmethod
    def _temp_file(cls, data=None, prefix="xpra-"):
        f = tempfile.NamedTemporaryFile(prefix=prefix, delete=False)
        if data:
            f.file.write(data)
        f.file.flush()
        cls.temp_files.append(f.name)
        return f

    def delete_temp_file(self, f):
        try:
            self.temp_files.remove(f.name)
        except ValueError:
            pass
        try:
            os.unlink(f.name)
        except OSError as e:
            log.error("Error deleting temp file '%s': %s", f.name, e)

    @classmethod
    def find_X11_display_numbers(cls):
        #use X11 sockets:
        X11_displays = set()
        if POSIX and os.path.exists(X11_SOCKET_DIR):
            for x in os.listdir(X11_SOCKET_DIR):
                if not x.startswith("X"):
                    continue
                try:
                    dno = int(x[1:])
                except ValueError:
                    continue
                sock_path = os.path.join(X11_SOCKET_DIR, x)
                if stat_display_socket(sock_path):
                    X11_displays.add(dno)
        return X11_displays

    @classmethod
    def find_X11_displays(cls):
        return ["%s%i" % (DISPLAY_PREFIX, x) for x in cls.find_X11_display_numbers()]

    @classmethod
    def find_free_display_no(cls, exclude=()):
        #X11 sockets:
        X11_displays = cls.find_X11_displays()
        start = cls.display_start % 10000
        for i in range(start, 20000):
            display = "%s%s" % (DISPLAY_PREFIX, i)
            if display in exclude:
                continue
            if display in X11_displays:
                continue
            cls.display_start += 100
            return i
        raise Exception("failed to find any free displays!")

    @classmethod
    def find_free_display(cls):
        return "%s%i" % (DISPLAY_PREFIX, cls.find_free_display_no())

    @classmethod
    def start_Xvfb(cls, display="", depth=24) -> subprocess.Popen:
        assert POSIX
        if not display:
            display = cls.find_free_display()
        env = {}
        for x in list(os.environ.keys()):
            if x in (
                    "LOGNAME", "USER", "PATH", "LANG", "TERM",
                    "HOME", "USERNAME", "PYTHONPATH", "HOSTNAME",
                    #"XAUTHORITY",
            ):  #DBUS_SESSION_BUS_ADDRESS
                #keep it
                env[x] = os.environ.get(x)
        from xpra.config.vfb import xvfb_command
        cmd = xvfb_command(cls.test_xvfb_command, depth=depth, dpi=0, fps=0)
        # we don't add a cookie for this display to the xauth file,
        # so with `-auth` the vfb would reject our own connections
        # whenever `XAUTHORITY` points to a file with cookies for other displays:
        if "-auth" in cmd:
            i = cmd.index("-auth")
            del cmd[i:i+2]
        cmd.append(display)
        tmpdir = tempfile.gettempdir()
        env["XPRA_LOG_DIR"] = tmpdir
        env["XPRA_SESSION_DIR"] = tmpdir
        env["XORG_CONFIG_PREFIX"] = ""
        cmd_expanded = [osexpand(v, subs=env) for v in cmd]
        cmdstr = " ".join("'%s'" % x for x in cmd_expanded)
        if SHOW_XORG_OUTPUT:
            stdout = sys.stdout
            stderr = sys.stderr
        else:
            stdout = cls._temp_file(prefix="Xorg-stdout-")
            log("stdout=%s for %s", stdout.name, cmd)
            stderr = cls._temp_file(prefix="Xorg-stderr-")
            log("stderr=%s for %s", stderr.name, cmd)
        xvfb = cls.class_run_command(cmd_expanded, env=env, stdout=stdout, stderr=stderr)
        if not SHOW_XORG_OUTPUT:
            # class_run_command only records capture files that it creates;
            # keep these explicitly supplied wrappers alive until teardown.
            xvfb.stdout_file = stdout
            xvfb.stderr_file = stderr
        xvfb.display = display
        log("xvfb(%s)=%s" % (cmdstr, xvfb))
        # wait for the X11 socket to accept connections,
        # rather than for the full timeout to elapse:
        sock_path = os.path.join(X11_SOCKET_DIR, "X%s" % display.lstrip(DISPLAY_PREFIX))
        start = time.monotonic()
        while time.monotonic() - start < XVFB_TIMEOUT:
            if xvfb.poll() is not None:
                break
            if stat_display_socket(sock_path):
                return xvfb
            time.sleep(0.1)
        if xvfb.poll() is not None:
            show_proc_error(xvfb, "xvfb command \"%s\" failed and returned %s" % (cmdstr, xvfb.poll()))
        show_proc_error(xvfb, "xvfb command \"%s\" did not create %r after %i seconds" % (cmdstr, sock_path, XVFB_TIMEOUT))
