#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from threading import Event, Thread
from unittest.mock import Mock, patch

from xpra.codecs.constants import CodecStateException, TransientCodecException

try:
    from xpra.codecs.nvidia.cuda import context
except ImportError:
    context = None


@unittest.skipIf(context is None, "PyCUDA is not available")
class TestCUDAContext(unittest.TestCase):

    def make_context(self, initialized=False):
        device = Mock()
        cuda_context = Mock()
        device.make_context.return_value = cuda_context
        cdc = context.cuda_device_context(0, device)
        if initialized:
            cdc.context = cuda_context

        def free():
            # `free()` pushes the context, so don't let the failures injected by the tests get in the way:
            cuda_context.push.side_effect = None
            cuda_context.pop.side_effect = None
            cdc.free()
        self.addCleanup(free)
        return cdc, device, cuda_context

    def assert_lock_available(self, cdc, expected=True):
        # RLock is reentrant, so acquisition must be checked from another thread.
        results = []

        def acquire():
            acquired = cdc.lock.acquire(False)
            if acquired:
                cdc.lock.release()
            results.append(acquired)

        thread = Thread(target=acquire, daemon=True)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results, [expected])

    def test_no_device(self):
        with self.assertRaisesRegex(CodecStateException, "device id 3"):
            context.cuda_device_context(3, None)
        with patch.object(context, "init_all_devices", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "no valid CUDA devices"):
                context.check_devices()

    def test_enter_failure_releases_lock(self):
        for operation in ("creation", "initial-pop", "push"):
            for error_type in (RuntimeError, KeyboardInterrupt):
                with self.subTest(operation=operation, error_type=error_type):
                    cdc, device, cuda_context = self.make_context(initialized=operation == "push")
                    error = error_type(operation)
                    if operation == "creation":
                        device.make_context.side_effect = error
                    elif operation == "initial-pop":
                        cuda_context.pop.side_effect = error
                    else:
                        cuda_context.push.side_effect = error
                    with self.assertRaises(error_type) as caught:
                        with cdc:
                            self.fail("entered a failed context")
                    self.assertIs(caught.exception, error)
                    self.assert_lock_available(cdc)

    def test_exit_failure_releases_lock(self):
        for error_type in (RuntimeError, KeyboardInterrupt):
            with self.subTest(error_type=error_type):
                cdc, _, cuda_context = self.make_context(initialized=True)
                error = error_type("pop failed")
                cuda_context.pop.side_effect = error
                with self.assertRaises(error_type) as caught:
                    with cdc:
                        pass
                self.assertIs(caught.exception, error)
                self.assert_lock_available(cdc)

    def test_body_failure_releases_lock(self):
        cdc, _, cuda_context = self.make_context(initialized=True)
        error = RuntimeError("body failed")
        with self.assertRaises(RuntimeError) as caught:
            with cdc:
                raise error
        self.assertIs(caught.exception, error)
        cuda_context.pop.assert_called_once_with()
        self.assert_lock_available(cdc)

    def test_normal_entry_and_exit(self):
        cdc, device, cuda_context = self.make_context()
        with cdc as current:
            self.assertIs(current, cuda_context)
            self.assert_lock_available(cdc, False)
        self.assert_lock_available(cdc)
        device.make_context.assert_called_once()
        cuda_context.push.assert_called_once_with()
        self.assertEqual(cuda_context.pop.call_count, 2)

    def test_failed_nested_entry_keeps_outer_lock(self):
        cdc, _, cuda_context = self.make_context(initialized=True)
        with cdc:
            cuda_context.push.side_effect = RuntimeError("nested push failed")
            with self.assertRaisesRegex(RuntimeError, "nested push failed"):
                with cdc:
                    self.fail("entered a failed context")
            self.assert_lock_available(cdc, False)
        self.assert_lock_available(cdc)

    def test_busy_context_is_skipped(self):
        cdc, device, cuda_context = self.make_context()
        ready = Event()
        release = Event()

        def hold_lock():
            with cdc.lock:
                ready.set()
                release.wait(5)

        thread = Thread(target=hold_lock, daemon=True)
        thread.start()
        try:
            self.assertTrue(ready.wait(5))
            with self.assertRaises(TransientCodecException):
                with cdc:
                    self.fail("entered a busy context")
            device.make_context.assert_not_called()
            cuda_context.push.assert_not_called()
        finally:
            release.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assert_lock_available(cdc)

    def test_free_without_users(self):
        cdc, _, cuda_context = self.make_context(initialized=True)
        cdc.free()
        cuda_context.push.assert_called_once_with()
        cuda_context.detach.assert_called_once_with()
        self.assertIsNone(cdc.context)
        self.assertFalse(cdc)
        self.assertFalse(cdc.add_user())

    def test_free_waits_for_users(self):
        cdc, _, cuda_context = self.make_context(initialized=True)
        self.assertTrue(cdc.add_user())
        self.assertTrue(cdc.add_user())
        cdc.free()
        cuda_context.detach.assert_not_called()
        # the users can still use the context to clean up:
        self.assertIs(cdc.context, cuda_context)
        self.assertTrue(cdc)
        # but nothing new can start using it:
        self.assertFalse(cdc.add_user())
        with self.assertRaises(TransientCodecException):
            with cdc:
                self.fail("entered a context which is being freed")
        self.assert_lock_available(cdc)
        cdc.remove_user()
        cuda_context.detach.assert_not_called()
        cdc.remove_user()
        cuda_context.detach.assert_called_once_with()
        self.assertIsNone(cdc.context)
        # freeing again is harmless:
        cdc.free()
        cdc.do_free()
        cuda_context.detach.assert_called_once_with()

    def test_users_without_free(self):
        cdc, _, cuda_context = self.make_context(initialized=True)
        self.assertTrue(cdc.add_user())
        cdc.remove_user()
        cuda_context.detach.assert_not_called()
        with cdc as current:
            self.assertIs(current, cuda_context)

    def test_free_during_threaded_cleanup(self):
        # mimics nvenc's `threaded-clean`, which pushes the context while it releases its resources
        # and must still be able to pop it when `free()` is called in the meantime:
        cdc, _, cuda_context = self.make_context(initialized=True)
        calls = []
        cuda_context.push.side_effect = lambda: calls.append("push")
        cuda_context.pop.side_effect = lambda: calls.append("pop")
        cuda_context.detach.side_effect = lambda: calls.append("detach")
        self.assertTrue(cdc.add_user())
        pushed = Event()
        freed = Event()

        def threaded_clean():
            with cdc.lock:
                context = cdc.context
                context.push()
                pushed.set()
                freed.wait(5)
                calls.append("release resources")
                context.pop()
            cdc.remove_user()

        thread = Thread(target=threaded_clean, daemon=True)
        thread.start()
        self.assertTrue(pushed.wait(5))
        # this must not block, even though the cleanup thread holds the device lock:
        cdc.free()
        self.assertEqual(calls, ["push"])
        freed.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        # the context is made current before detaching it, so that pycuda destroys it from any thread:
        self.assertEqual(calls, ["push", "release resources", "pop", "push", "detach"])
        self.assertIsNone(cdc.context)


if __name__ == "__main__":
    unittest.main()
