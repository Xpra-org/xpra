#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2014 Antoine Martin <antoine@xpra.org>

#runs all the files in "unit/" that end in "test.py"

import sys
import time
import shutil
import shlex
import signal
import os.path
import importlib.util
import subprocess
from argparse import ArgumentParser

TEST_COVERAGE = os.environ.get("XPRA_TEST_COVERAGE", "1") == "1"
# a test file that runs for longer than this many seconds is killed and reported as a failure,
# so that a hung test does not keep running until the CI runner is lost, along with the job's log:
# (the slowest test files take ~2 minutes on CI, 0 disables the timeout)
TEST_TIMEOUT = int(os.environ.get("XPRA_TEST_TIMEOUT", "600"))


def get_coverage_launcher() -> list[str]:
    if envvalue := os.environ.get("COVERAGE", ""):
        return shlex.split(envvalue)
    # the `coverage` scripts print a deprecation banner on stdout with newer coverage.py versions,
    # which would end up in the output of every command we run through it:
    if importlib.util.find_spec("coverage"):
        return [sys.executable, "-m", "coverage"]
    found = shutil.which("coverage") or shutil.which("python3-coverage")
    return [found] if found else []


COVERAGE = get_coverage_launcher()

# tests whose name starts with one of these prefixes are only run if the module they test was built:
REQUIRED_MODULES = {
    "unit.wayland.": "xpra.wayland.server",
    "unit.seccomp.": "xpra.seccomp",
    "unit.uinput_test": "xpra.uinput",
    "unit.codecs.pipewire_capture_test": "xpra.codecs.pipewire",
    "unit.server.portal_shadow_capture_test": "xpra.codecs.pipewire",
}


def has_module(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


def exit_str(exit_code: int) -> str:
    # `Popen.returncode` is the negated signal number when the process was killed by a signal:
    if exit_code < 0:
        try:
            return f"exit code={exit_code}, killed by {signal.Signals(-exit_code).name}"
        except ValueError:
            pass
    return f"exit code={exit_code}"


def write(msg) -> None:
    sys.stdout.write(f"{msg}\n")
    sys.stdout.flush()


def show_system_state() -> None:
    # `axww` and these `-o` keywords are understood by both the procps and the BSD `ps`:
    for cmd in (
        ["ps", "axww", "-o", "pid,ppid,pgid,stat,etime,rss,command"],
        ["free", "-m"],
        ["df", "-h"],
    ):
        if not shutil.which(cmd[0]):
            continue
        write(f"$ {shlex.join(cmd)}")
        try:
            subprocess.run(cmd, timeout=30, check=False)
        except (OSError, subprocess.SubprocessError) as e:
            write(f" {e}")


def get_descendants(pid: int) -> list[int]:
    try:
        out = subprocess.run(["ps", "ax", "-o", "pid=,ppid="], capture_output=True, text=True,
                             timeout=30, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    children: dict[int, list[int]] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and all(part.isdigit() for part in parts):
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    descendants: list[int] = []
    todo = [pid]
    while todo:
        for child in children.get(todo.pop(), ()):
            descendants.append(child)
            todo.append(child)
    return descendants


def pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def kill_pids(pids: list[int], sig: int) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:
            pass


def kill_hung_test(proc: subprocess.Popen) -> None:
    show_system_state()
    if os.name != "posix":
        proc.kill()
        proc.wait()
        return
    # the processes started by the test, collected before they are re-parented by its death:
    descendants = get_descendants(proc.pid)
    # with `PYTHONFAULTHANDLER` set, `SIGABRT` makes the interpreter dump the python stack of every thread:
    write(f"sending SIGABRT to test process {proc.pid}")
    proc.send_signal(signal.SIGABRT)
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    if not descendants:
        return
    write(f"terminating the processes started by the test: {descendants}")
    kill_pids(descendants, signal.SIGTERM)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and any(pid_exists(pid) for pid in descendants):
        time.sleep(0.1)
    kill_pids([pid for pid in descendants if pid_exists(pid)], signal.SIGKILL)


def getargs() -> ArgumentParser:
    P = ArgumentParser()
    P.add_argument('--skip-fail', action='append', default=[])
    P.add_argument('--skip-slow', action='append', default=[])
    P.add_argument('--timeout', type=int, default=TEST_TIMEOUT,
                   help="kill test files that run for longer than this many seconds, 0 to disable")
    P.add_argument('-T', '--test', action='append')
    P.add_argument('test', nargs='*', default=[])
    return P


def get_coverage_command(unittests_dir: str) -> list[str]:
    import xpra
    source_dir = os.path.dirname(os.path.dirname(unittests_dir))
    os.environ["XPRA_SOURCE_DIR"] = source_dir
    xpra_mod_dir = os.environ.get("XPRA_MODULE_DIR", "") or os.path.dirname(xpra.__file__)
    data_file = os.path.abspath(os.environ.get("COVERAGE_FILE", os.path.join(unittests_dir, ".coverage")))
    rcfile = os.path.abspath(os.environ.get("COVERAGE_RCFILE", os.path.join(unittests_dir, ".coveragerc")))
    # Children may change directory, and their temporary cwd may be removed before `coverage combine`.
    return COVERAGE + ["run", "--parallel-mode", f"--data-file={data_file}", f"--rcfile={rcfile}",
                       f"--include={xpra_mod_dir}/*,{source_dir}/xpra/*"]


def main(args) -> int:
    unit_dir = os.path.abspath(os.path.dirname(__file__))
    unittests_dir = os.path.dirname(unit_dir)
    if TEST_COVERAGE:
        run_cmd = get_coverage_command(unittests_dir)
        #make sure we continue to use coverage to run sub-commands:
        xpra_cmd = os.environ.get("XPRA_COMMAND", shutil.which("xpra")) or "xpra"
        if xpra_cmd.find("coverage") < 0:
            os.environ["XPRA_COMMAND"] = shlex.join(run_cmd + shlex.split(xpra_cmd))
    else:
        run_cmd = [os.environ.get("PYTHON", "python3")]
    # a test that crashes in native code (ie: SIGSEGV) exits without a traceback or a unittest summary,
    # so make the interpreter dump the python stack of every thread when that happens:
    os.environ.setdefault("PYTHONFAULTHANDLER", "1")

    #ie: unit_dir = "/path/to/Xpra/trunk/src/unittests/unit"
    paths = args.test or [unit_dir]
    skip_fail = set(args.skip_fail)
    skip_slow = set(args.skip_slow)
    timeout = args.timeout or None

    #ie: unittests_dir = "/path/to/Xpra/trunk/src/unittests"
    sys.path.append(unittests_dir)

    passed: list[str] = []
    failed: list[tuple[str, int]] = []
    ignored: list[tuple[str, int]] = []
    skipped: list[str] = []
    timed_out: set[str] = set()
    timings: list[tuple[float, str]] = []

    def result_str(name: str, exit_code: int) -> str:
        if name in timed_out:
            return f"timed out after {timeout} seconds, {exit_str(exit_code)}"
        return exit_str(exit_code)

    def write_summary() -> None:
        write("************************************************************")
        write("test summary:")
        if timings:
            write("  slowest tests:")
            for duration, name in sorted(timings, reverse=True)[:5]:
                write(f"    - {name}: {duration:.2f} seconds")
        write(f"  successful tests: {len(passed)}")
        write(f"  failed tests: {len(failed)}")
        for name, exit_code in failed:
            write(f"    - {name} ({result_str(name, exit_code)})")
        if ignored:
            write(f"  ignored failures: {len(ignored)}")
            for name, exit_code in ignored:
                write(f"    - {name} ({result_str(name, exit_code)})")
        if skipped:
            write(f"  skipped tests: {len(skipped)}")
            for name in skipped:
                write(f"    - {name}")

    def run_file(p: str) -> int:
        #ie: "~/projects/Xpra/trunk/src/tests/unit/version_util_test.py"
        tfile = os.path.join(unittests_dir, p)
        if not (os.path.isfile(tfile) and tfile.startswith(unittests_dir) and tfile.endswith("test.py")):
            write(f"invalid file skipped: {p}  Expect {unittests_dir}/.../*test.py")
            skipped.append(p)
            return 0
        #ie: "unit.version_util_test"
        name = p.split(unittests_dir)[-1].split(".py")[0].replace(os.path.sep, ".").lstrip(".")
        if p in skip_slow or name in skip_slow:
            write(f"skipped slow test as requested: {p}")
            skipped.append(name)
            return 0
        for prefix, module in REQUIRED_MODULES.items():
            if name.startswith(prefix) and not has_module(module):
                write(f"skipped test, {module!r} is not available: {p}")
                skipped.append(name)
                return 0
        write(f"running {name} from {tfile}\n")
        cmd = run_cmd + [p]
        T0 = time.monotonic()
        try:
            with subprocess.Popen(cmd) as proc:
                try:
                    v = proc.wait(timeout)
                except subprocess.TimeoutExpired:
                    write(f"{name} is still running after {timeout} seconds")
                    timed_out.add(name)
                    kill_hung_test(proc)
                    v = proc.returncode
        except OSError as e:
            write(f"failed to execute {p} using {cmd}: {e}")
            v = 1
        if v != 0 and (p in skip_fail or name in skip_fail):
            write(f"ignore failure {result_str(name, v)} as requested: {p}")
            ignored.append((name, v))
            v = 0
        elif v != 0:
            write(f"failure on {name}, {result_str(name, v)}")
            failed.append((name, v))
        else:
            passed.append(name)
        T1 = time.monotonic()
        duration = T1 - T0
        timings.append((duration, name))
        write(f"ran {name} in {duration:.2f} seconds\n")
        return v

    def add_recursive(d: str) -> int:
        paths = os.listdir(d)
        ret = 0
        for path in paths:
            p = os.path.join(d, path)
            v = 0
            if os.path.isfile(p) and p.endswith("test.py"):
                v = run_file(p)
            elif os.path.isdir(p):
                v = add_recursive(p)
            if v != 0:
                ret = v
        return ret

    write("************************************************************")
    write(f"running all the tests in {paths}")
    ret = 0
    for x in paths:
        if os.path.isdir(x):
            r = add_recursive(x)
        else:
            r = run_file(x)
        if r != 0:
            ret = r
    write_summary()
    return ret


if __name__ == '__main__':
    sys.exit(main(getargs().parse_args()))
