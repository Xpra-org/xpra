#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2024 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import warnings
import unittest
from unittest.mock import patch

from xpra.util.env import (
    OSEnvContext,
    hasenv, unsetenv, set_environ,
    envint, envbool, envfloat,
    osexpand, shellsub,
    decode_dict,
    first_time,
    IgnoreWarningsContext,
    ignorewarnings,
    SilenceWarningsContext,
    get_exec_env,
    save_env, get_saved_env, get_saved_env_var,
)

_TEST_VAR = "XPRA_TEST_UTIL_ENV"


class TestHasEnvUnsetenv(unittest.TestCase):

    def test_hasenv_present(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "1"
            self.assertTrue(hasenv(_TEST_VAR))

    def test_hasenv_absent(self):
        with OSEnvContext():
            os.environ.pop(_TEST_VAR, None)
            self.assertFalse(hasenv(_TEST_VAR))

    def test_unsetenv_removes(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "1"
            unsetenv(_TEST_VAR)
            self.assertFalse(hasenv(_TEST_VAR))

    def test_unsetenv_missing_is_noop(self):
        with OSEnvContext():
            os.environ.pop(_TEST_VAR, None)
            unsetenv(_TEST_VAR)   # must not raise


class TestSetEnviron(unittest.TestCase):

    def test_matches_target(self):
        with OSEnvContext():
            target = dict(os.environ)
            target.pop("PATH", None)
            target[_TEST_VAR] = "new"
            set_environ(target)
            self.assertEqual(dict(os.environ), target)

    def test_only_touches_differences(self):
        with OSEnvContext():
            os.environ[_TEST_VAR + "_DROP"] = "1"
            target = dict(os.environ)
            del target[_TEST_VAR + "_DROP"]
            target[_TEST_VAR] = "1"
            # `os.environ` calls the libc through the `os` module's `putenv` and `unsetenv`:
            with patch("os.putenv") as putenv, patch("os.unsetenv") as unset:
                set_environ(target)
            self.assertEqual(putenv.call_count, 1)
            self.assertEqual(unset.call_count, 1)
            self.assertEqual(dict(os.environ), target)


class TestEnvint(unittest.TestCase):

    def test_reads_integer(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "42"
            self.assertEqual(envint(_TEST_VAR), 42)

    def test_negative(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "-7"
            self.assertEqual(envint(_TEST_VAR, 0), -7)

    def test_missing_returns_default(self):
        with OSEnvContext():
            os.environ.pop(_TEST_VAR, None)
            self.assertEqual(envint(_TEST_VAR, 99), 99)

    def test_invalid_returns_default(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "notanint"
            self.assertEqual(envint(_TEST_VAR, 5), 5)


class TestEnvbool(unittest.TestCase):

    def _set(self, value):
        os.environ[_TEST_VAR] = value

    def test_true_values(self):
        for v in ("yes", "true", "on", "1", "YES", "True", "ON"):
            with OSEnvContext():
                self._set(v)
                self.assertTrue(envbool(_TEST_VAR), f"expected True for {v!r}")

    def test_false_values(self):
        for v in ("no", "false", "off", "0", "NO", "FALSE", "OFF"):
            with OSEnvContext():
                self._set(v)
                self.assertFalse(envbool(_TEST_VAR), f"expected False for {v!r}")

    def test_missing_returns_default(self):
        with OSEnvContext():
            os.environ.pop(_TEST_VAR, None)
            self.assertFalse(envbool(_TEST_VAR))
            self.assertTrue(envbool(_TEST_VAR, True))

    def test_invalid_returns_default(self):
        with OSEnvContext():
            self._set("maybe")
            self.assertFalse(envbool(_TEST_VAR, False))
            self.assertTrue(envbool(_TEST_VAR, True))


class TestEnvfloat(unittest.TestCase):

    def test_reads_float(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "3.14"
            self.assertAlmostEqual(envfloat(_TEST_VAR), 3.14)

    def test_integer_string(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "2"
            self.assertAlmostEqual(envfloat(_TEST_VAR), 2.0)

    def test_missing_returns_default(self):
        with OSEnvContext():
            os.environ.pop(_TEST_VAR, None)
            self.assertAlmostEqual(envfloat(_TEST_VAR, 1.5), 1.5)

    def test_invalid_returns_default(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "notafloat"
            self.assertAlmostEqual(envfloat(_TEST_VAR, 2.5), 2.5)


class TestShellsub(unittest.TestCase):

    def test_dollar_var(self):
        self.assertEqual(shellsub("$HOME/test", {"HOME": "/home/user"}), "/home/user/test")

    def test_braced_var(self):
        self.assertEqual(shellsub("${HOME}/test", {"HOME": "/home/user"}), "/home/user/test")

    def test_multiple_vars(self):
        result = shellsub("$A-$B", {"A": "hello", "B": "world"})
        self.assertEqual(result, "hello-world")

    def test_empty_subs(self):
        self.assertEqual(shellsub("no vars here", {}), "no vars here")

    def test_unknown_var_unchanged(self):
        self.assertEqual(shellsub("$UNKNOWN", {"OTHER": "x"}), "$UNKNOWN")

    def test_longer_names_are_not_replaced(self):
        subs = {"HOME": "/home/user", "USER": "user"}
        for text, expected in (
            ("$HOMEBREW_PREFIX/bin", "$HOMEBREW_PREFIX/bin"),
            ("$USER_DATA:$USER2", "$USER_DATA:$USER2"),
            ("${HOME}BREW", "/home/userBREW"),
            ("$HOME.$USER-$HOME", "/home/user.user-/home/user"),
            ("$USER$HOME", "user/home/user"),
        ):
            with self.subTest(text=text):
                self.assertEqual(shellsub(text, subs), expected)

    def test_values_are_not_interpreted(self):
        self.assertEqual(shellsub("$DIR/x", {"DIR": r"C:\1\g<0>"}), r"C:\1\g<0>/x")

    def test_values_are_not_expanded(self):
        subs = {"username": "${password}", "password": "x$password${username}"}
        for text, expected in (
            ("${username}", "${password}"),
            ("$username", "${password}"),
            ("${password}", "x$password${username}"),
            ("$password", "x$password${username}"),
        ):
            with self.subTest(text=text):
                self.assertEqual(shellsub(text, subs), expected)

    def test_adjacent_variables(self):
        # the value of one variable must not hide the end of another variable's name:
        for text in ("$USER$UID", "$USER${UID}", "${USER}$UID"):
            for subs in ({"USER": "bob", "UID": 1000}, {"UID": 1000, "USER": "bob"}):
                with self.subTest(text=text, subs=subs):
                    self.assertEqual(shellsub(text, subs), "bob1000")

    def test_osexpand_keeps_longer_names(self):
        with OSEnvContext(HOMEBREW_PREFIX="/opt/homebrew", USER_DATA="/data"):
            self.assertEqual(osexpand("$HOMEBREW_PREFIX/bin"), "/opt/homebrew/bin")
            self.assertEqual(osexpand("$USER_DATA/$USER", actual_username="bob"), "/data/bob")


class TestDecodeDict(unittest.TestCase):

    def test_basic(self):
        d = decode_dict("KEY=value\nKEY2=value2\n")
        self.assertEqual(d, {"KEY": "value", "KEY2": "value2"})

    def test_value_with_equals(self):
        d = decode_dict("PATH=/usr/bin:/bin\n")
        self.assertEqual(d["PATH"], "/usr/bin:/bin")

    def test_lines_without_equals_ignored(self):
        d = decode_dict("no_equals_here\nKEY=val\n")
        self.assertNotIn("no_equals_here", d)
        self.assertEqual(d["KEY"], "val")

    def test_empty_input(self):
        self.assertEqual(decode_dict(""), {})

    def test_empty_value(self):
        d = decode_dict("EMPTY=\n")
        self.assertEqual(d["EMPTY"], "")


class TestFirstTime(unittest.TestCase):

    def test_first_call_returns_true(self):
        import uuid
        key = f"test-first-time-{uuid.uuid4()}"
        self.assertTrue(first_time(key))

    def test_second_call_returns_false(self):
        import uuid
        key = f"test-first-time-{uuid.uuid4()}"
        first_time(key)
        self.assertFalse(first_time(key))

    def test_different_keys_are_independent(self):
        import uuid
        key1 = f"test-first-time-{uuid.uuid4()}"
        key2 = f"test-first-time-{uuid.uuid4()}"
        self.assertTrue(first_time(key1))
        self.assertTrue(first_time(key2))
        self.assertFalse(first_time(key1))
        self.assertFalse(first_time(key2))


class TestIgnoreWarningsContext(unittest.TestCase):

    def test_suppresses_deprecation_warning(self):
        with IgnoreWarningsContext():
            warnings.warn("test deprecation", DeprecationWarning, stacklevel=1)
        # no exception means warning was suppressed

    def test_repr(self):
        self.assertIn("IgnoreWarnings", repr(IgnoreWarningsContext()))

    def test_filters_restored(self):
        # the warnings which are ignored by default must stay ignored afterwards:
        with warnings.catch_warnings():
            warnings.resetwarnings()
            warnings.simplefilter("ignore", ResourceWarning)
            before = list(warnings.filters)
            with IgnoreWarningsContext():
                pass
            self.assertEqual(warnings.filters, before)
            ignorewarnings(lambda: None)
            self.assertEqual(warnings.filters, before)


class TestIgnorewarnings(unittest.TestCase):

    def test_calls_function(self):
        result = ignorewarnings(lambda: 42)
        self.assertEqual(result, 42)

    def test_passes_args(self):
        result = ignorewarnings(lambda a, b: a + b, 3, 4)
        self.assertEqual(result, 7)

    def test_suppresses_deprecation(self):
        def emit():
            warnings.warn("dep", DeprecationWarning, stacklevel=1)
        ignorewarnings(emit)   # must not propagate


class TestSilenceWarningsContext(unittest.TestCase):

    def test_suppresses_specified_category(self):
        with SilenceWarningsContext(DeprecationWarning):
            warnings.warn("test", DeprecationWarning, stacklevel=1)

    def test_repr(self):
        ctx = SilenceWarningsContext(DeprecationWarning)
        self.assertIsInstance(repr(ctx), str)

    def test_no_categories(self):
        with SilenceWarningsContext():
            pass  # should not raise

    def test_filters_restored(self):
        # contexts used from different threads must not enable the warnings which are ignored by default,
        # ie: a `ResourceWarning` for a process which is deliberately left running
        with warnings.catch_warnings():
            # the unittest runner shows all warnings, start from the interpreter's defaults instead:
            warnings.resetwarnings()
            warnings.simplefilter("ignore", ResourceWarning)
            self.enter_while_exiting()
            # `catch_warnings` is not thread safe, so the categories we ignore may stay ignored,
            # but no warnings must be enabled:
            self.assertEqual([f for f in warnings.filters if f[0] != "ignore"], [])
            self.assertIn(("ignore", None, ResourceWarning, None, 0), warnings.filters)

    @staticmethod
    def enter_while_exiting() -> None:
        # another thread enters a context while the first one is exiting,
        # so it saves the filters before the first one has restored them, and restores those last:
        import threading
        exiting, entered = threading.Event(), threading.Event()
        catch_warnings_exit = warnings.catch_warnings.__exit__

        def slow_exit(context, *args):
            if threading.current_thread() is first_thread:
                exiting.set()
                entered.wait(5)
            return catch_warnings_exit(context, *args)

        def first() -> None:
            with SilenceWarningsContext(DeprecationWarning):
                pass

        def second() -> None:
            exiting.wait(5)
            with SilenceWarningsContext(DeprecationWarning):
                entered.set()
                first_thread.join(5)

        with patch.object(warnings.catch_warnings, "__exit__", slow_exit):
            first_thread = threading.Thread(target=first)
            second_thread = threading.Thread(target=second)
            second_thread.start()
            first_thread.start()
            second_thread.join(10)


class TestGetExecEnv(unittest.TestCase):

    def test_returns_dict(self):
        env = get_exec_env()
        self.assertIsInstance(env, dict)

    def test_xpra_skip_ui_set(self):
        env = get_exec_env()
        self.assertEqual(env.get("XPRA_SKIP_UI"), "1")

    def test_removes_ls_colors(self):
        with OSEnvContext():
            os.environ["LS_COLORS"] = "rs=0:di=01;34"
            env = get_exec_env()
            self.assertNotIn("LS_COLORS", env)

    def test_keep_filter(self):
        with OSEnvContext():
            os.environ["XPRA_TEST_KEEP"] = "keep_me"
            os.environ["XPRA_TEST_DROP"] = "drop_me"
            env = get_exec_env(keep=("XPRA_TEST_KEEP",))
            self.assertIn("XPRA_TEST_KEEP", env)
            self.assertNotIn("XPRA_TEST_DROP", env)


class TestSavedEnv(unittest.TestCase):

    def test_save_and_get(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "saved_value"
            save_env()
            saved = get_saved_env()
            self.assertEqual(saved.get(_TEST_VAR), "saved_value")

    def test_get_saved_env_var(self):
        with OSEnvContext():
            os.environ[_TEST_VAR] = "myval"
            save_env()
            self.assertEqual(get_saved_env_var(_TEST_VAR), "myval")

    def test_get_saved_env_var_default(self):
        with OSEnvContext():
            os.environ.pop(_TEST_VAR, None)
            save_env()
            self.assertEqual(get_saved_env_var(_TEST_VAR, "fallback"), "fallback")

    def test_get_saved_env_returns_copy(self):
        save_env()
        env1 = get_saved_env()
        env1["MUTATED"] = "yes"
        env2 = get_saved_env()
        self.assertNotIn("MUTATED", env2)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
