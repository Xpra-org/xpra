#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import signal
import subprocess
import sys
import time
import unittest
from contextlib import nullcontext
from select import select
from textwrap import dedent
from threading import Thread
from unittest.mock import Mock, patch

from xpra.exit_codes import ExitCode
from xpra.net.packet_type import COMMAND_START
from xpra.os_util import POSIX, OPENBSD
from xpra.util.child_reaper import ChildReaper, get_child_reaper
from xpra.util.objects import AdHocStruct
from unit.test_util import silence_info
from unit.server.subsystem.servermixintest_util import ServerMixinTest


class ChildCommandMixinTest(ServerMixinTest):

    @unittest.skipIf(OPENBSD, "signal delivery to child commands differs on OpenBSD")
    def test_command_server(self):
        try:
            from xpra.platform.posix.xdg_helper import log
            c = silence_info(log)
        except ImportError:
            c = nullcontext()
        with c:
            self.do_test_command_server()

    def do_test_command_server(self):
        from xpra.server.subsystem import command
        opts = AdHocStruct()
        opts.exit_with_children = True
        opts.terminate_children = True
        opts.start_new_commands = True
        opts.start = []
        opts.start_child = []
        opts.start_late = []
        opts.start_child_late = []
        opts.start_after_connect = []
        opts.start_child_after_connect = []
        opts.start_on_connect = []
        opts.start_child_on_connect = []
        opts.start_on_disconnect = []
        opts.start_child_on_disconnect = []
        opts.start_on_last_client_exit = []
        opts.start_child_on_last_client_exit = []
        opts.exec_wrapper = None
        opts.start_env = []
        opts.source_start = []
        opts.chdir = ""

        # pynotify can cause crashes,
        # probably due to threading issues?

        # `setup_menu_watcher` belongs to `MenuProvider` (see `xpra/server/menu_provider.py`),
        # not to this subsystem: stubbing it here never had any effect.
        self._test_mixin_class(command.ChildCommandServer, opts)
        if not POSIX:
            return
        # test creating a temp file:
        import tempfile
        tmpfile = os.path.join(tempfile.gettempdir(), "xpra-test-start-command-%s" % os.getpid())
        assert not os.path.exists(tmpfile)
        cmd = ("touch", tmpfile)
        with silence_info(command):
            self.handle_packet((COMMAND_START, "test", cmd, True))
        time.sleep(1)
        info = self.mixin.get_info(self.protocol)
        commands = info.get("command")
        assert commands
        proc_info = commands.get(0)
        assert proc_info
        pid = proc_info.get("pid")
        assert pid
        assert os.path.exists(tmpfile)
        os.unlink(tmpfile)
        # test signals:
        with silence_info(command):
            self.handle_packet((COMMAND_START, "sleep", "sleep 10", True))
        time.sleep(1)
        info = self.mixin.get_info(self.protocol)
        commands = info.get("command")
        assert commands
        proc_info = commands.get(1)
        assert proc_info
        pid = proc_info.get("pid")
        assert pid
        assert proc_info.get("name") == "sleep"
        assert proc_info.get("dead") is False
        # send it a SIGINT:
        with silence_info(command):
            self.handle_packet(("command-signal", pid, "SIGINT"))
        time.sleep(1)
        get_child_reaper().poll()
        info = self.mixin.get_info(self.protocol)
        commands = info.get("command")
        assert commands
        proc_info = commands.get(1)
        assert proc_info.get("dead") is True
        assert proc_info.get("returncode") == -signal.SIGINT


class ChildCommandProcessGroupTest(unittest.TestCase):

    def setUp(self):
        if POSIX:
            previous = signal.signal(signal.SIGCHLD, signal.SIG_DFL)
            self.addCleanup(signal.signal, signal.SIGCHLD, previous)
        from xpra.server.subsystem import command
        server = Mock()
        server.get_child_env.return_value = os.environ.copy()
        self.command = command.ChildCommandServer(server)

    def test_readonly_start_and_signal(self):
        from xpra.server.subsystem.command import ChildCommandServer
        from xpra.net.common import Packet

        for readonly in (True, False):
            with self.subTest(readonly=readonly):
                server = AdHocStruct()
                server.is_readonly = lambda _proto: readonly
                server.start_new_commands = True
                server.get_server_source = lambda _proto: None
                server.start_command = Mock(return_value=None)
                with patch("xpra.server.subsystem.command.log"):
                    ChildCommandServer._process_start(server, object(), Packet(COMMAND_START, "test", "true", True))
                self.assertEqual(server.start_command.called, not readonly)
                procinfo = AdHocStruct()
                procinfo.returncode = None
                with (
                    patch("xpra.server.subsystem.command.COMMAND_SIGNALS", ("SIGTERM", )),
                    patch("xpra.server.subsystem.command.get_child_reaper") as reaper,
                    patch("xpra.server.subsystem.command.send_signame") as send_signame,
                    patch("xpra.server.subsystem.command.log"),
                ):
                    reaper.return_value.get_proc_info.return_value = procinfo
                    ChildCommandServer._process_signal(server, object(), Packet("command-signal", 1234, "SIGTERM"))
                    self.assertEqual(send_signame.called, not readonly)

    def test_server_core_is_readonly(self):
        from xpra.server.core import ServerCore
        ss = AdHocStruct()
        ss.effective_readonly = lambda: True
        server = AdHocStruct()
        server.readonly = False
        server.get_server_source = lambda _proto: ss
        self.assertFalse(ServerCore.is_readonly(server))
        self.assertTrue(ServerCore.is_readonly(server, "proto"))
        ss.effective_readonly = lambda: False
        self.assertFalse(ServerCore.is_readonly(server, "proto"))
        server.readonly = True
        self.assertTrue(ServerCore.is_readonly(server, "proto"))

    def test_is_readonly_without_a_source(self):
        from xpra.server.core import ServerCore
        from xpra.server.subsystem.stub import StubSubsystem
        server = AdHocStruct()
        server.readonly = False
        server.get_server_source = lambda _proto: None
        subsystem = StubSubsystem(server)
        for disconnecting, closed in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(disconnecting=disconnecting, closed=closed):
                proto = Mock(disconnecting=disconnecting)
                proto.is_closed.return_value = closed
                # the `hello` requests don't have a source, only refuse the packets of the clients that have gone:
                expected = disconnecting or closed
                self.assertEqual(ServerCore.is_readonly(server, proto), expected)
                self.assertEqual(subsystem.is_readonly(proto), expected)

    def test_readonly_client_disconnects_after_start(self):
        # the packet is queued for the main thread, which runs after the client's source has been removed:
        from xpra.net.common import Packet
        from xpra.server.core import ServerCore
        from xpra.server.subsystem.command import ChildCommandServer
        from xpra.server.subsystem.network import NetworkServer
        for readonly in (True, False):
            for disconnect in (True, False):
                with self.subTest(readonly=readonly, disconnect=disconnect):
                    proto = Mock(disconnecting=False, main_calls_queued=0, main_calls_done=0, socket_type="tcp")
                    proto.is_closed.return_value = False
                    sources = {proto: Mock(**{"effective_readonly.return_value": readonly})}
                    queue = []
                    server = Mock(spec=ServerCore, readonly=False, subsystems={}, call_in_main_thread=queue.append)
                    server.get_server_source = sources.get
                    server.cleanup_protocol = sources.pop
                    server.packet_handler_args = lambda *args: args
                    server.queue_main_call = ServerCore.queue_main_call
                    command = ChildCommandServer(server)
                    command.start_new_commands = True
                    with patch.object(ChildCommandServer, "start_command", return_value=None) as start_command, \
                            patch("xpra.server.subsystem.command.log"), patch("xpra.server.subsystem.network.netlog"):
                        packet = Packet(COMMAND_START, "test", "true", True)
                        ServerCore.call_packet_handler(server, True, command._process_start, proto, packet)
                        if disconnect:
                            NetworkServer(server).disconnect_protocol(proto, "client request")
                            self.assertEqual(sources, {})
                        start_command.assert_not_called()
                        for call in queue:
                            call()
                    self.assertEqual(start_command.called, not readonly and not disconnect)

    def test_start_child_failed(self):
        from xpra.server.subsystem import command
        missing = "/no/such/command"
        for start, start_child, exit_with_children, closing, exits in (
                ((), (missing, ), True, False, True),
                ((), (missing, ), False, False, False),
                ((), (missing, ), True, True, False),
                ((), (missing, "good"), True, False, False),
                (("good", ), (missing, ), True, False, True),
                ((missing, ), (), True, False, False),
        ):
            with self.subTest(start=start, start_child=start_child, exit_with_children=exit_with_children, closing=closing):
                server = Mock(_closing=closing, _exit_code=ExitCode.OK)
                server.idle_add = lambda fn, *args: fn(*args)
                ccs = command.ChildCommandServer(server)
                ccs.exit_with_children = exit_with_children

                def start_command(name, _cmd, ignore=False, **_kwargs):
                    if name == missing:
                        return None
                    ccs.children_started.append(Mock(ignore=ignore, dead=False))
                    return Mock()
                with patch.object(command.ChildCommandServer, "start_command", side_effect=start_command), \
                        patch.object(command, "log"):
                    ccs._exec_commands(start, start_child)
                self.assertEqual(server.clean_quit.called, exits)
                self.assertEqual(server._exit_code, ExitCode.COMPONENT_MISSING if exits else ExitCode.OK)

    def test_disconnect_commands_from_network_thread(self):
        from xpra.server.subsystem import command
        self.command.start_on_disconnect = ["notify %client.uuid %client.connection.type"]
        self.command.start_child_on_disconnect = ["child %client.connection.type"]
        expected = [["notify", "1234", "tcp"], ["child", "tcp"]]
        for main_thread in (True, False):
            with self.subTest(main_thread=main_thread), \
                    patch.object(command, "Popen") as popen, patch.object(command, "get_child_reaper"), \
                    patch.object(self.command, "idle_add") as idle_add, \
                    patch.dict(os.environ, {"XPRA_SESSION_DIR": ""}), silence_info(command):
                source = Mock()
                source.get_info.return_value = {"uuid": "1234", "connection": {"type": "tcp"}}
                if main_thread:
                    self.command.remove_client(self.command.server, source)
                else:
                    thread = Thread(target=self.command.remove_client, args=(self.command.server, source))
                    thread.start()
                    thread.join()
                # the source is closed as soon as the signal handlers return:
                source.get_info.return_value = {"uuid": "1234"}
                if not main_thread:
                    # the network thread's seccomp filter would deny starting the commands:
                    popen.assert_not_called()
                    idle_add.assert_called_once()
                    callback, *args = idle_add.call_args.args
                    callback(*args)
                self.assertEqual([call.args[0] for call in popen.call_args_list], expected)

    def test_no_disconnect_commands(self):
        source = Mock()
        with patch.object(self.command, "idle_add") as idle_add:
            self.command.remove_client(self.command.server, source)
        source.get_info.assert_not_called()
        idle_add.assert_not_called()

    def test_launch_process_group(self):
        from xpra.server.subsystem import command
        callback = Mock()
        for enabled, posix in ((True, True), (False, True), (True, False), (False, False)):
            with self.subTest(enabled=enabled, posix=posix), \
                    patch.object(command, "KILL_CHILD_PROCESS_GROUP", enabled), patch.object(command, "POSIX", posix), \
                    patch.object(command, "Popen") as popen, patch.object(command, "get_child_reaper") as reaper, \
                    patch.dict(os.environ, {"XPRA_SESSION_DIR": ""}), silence_info(command):
                self.command.start_command("test", ["test"], callback=callback)
                self.assertEqual(popen.call_args.kwargs.get("start_new_session", False), enabled and posix)
                reaper.return_value.add_process.assert_called_once_with(
                    popen.return_value, "test", ["test"], ignore=False, callback=callback, kill_process_group=enabled and posix)

    @unittest.skipUnless(POSIX, "requires POSIX process groups and fork")
    def test_descendant_cleanup(self):
        from xpra.server.subsystem import command
        script = dedent("""\
            import os, signal, sys
            if os.fork() == 0:
                def terminated(*args):
                    os.write(1, b'terminated\\n')
                    os._exit(0)
                signal.signal(signal.SIGTERM, terminated)
                print(os.getpid(), os.getpgrp(), os.getsid(0), flush=True)
                while True:
                    signal.pause()
            sys.stdin.buffer.read(1)
            sys.exit(int(sys.argv[1]))
            """)
        for enabled in (False, True):
            for returncode in (0, 7, -signal.SIGKILL):
                with self.subTest(enabled=enabled, returncode=returncode), \
                        patch.object(command, "KILL_CHILD_PROCESS_GROUP", enabled), \
                        patch("xpra.util.child_reaper.GLib.timeout_add"), \
                        patch("xpra.util.child_reaper.GLib.idle_add") as idle_add, \
                        patch.dict(os.environ, {"XPRA_SESSION_DIR": ""}), silence_info(command):
                    reaper = ChildReaper()
                    callback = Mock()
                    with patch.object(command, "get_child_reaper", return_value=reaper):
                        proc = self.command.start_command("test", [sys.executable, "-c", script, str(returncode)],
                                                          ignore=True, callback=callback, stdin=subprocess.PIPE,
                                                          stdout=subprocess.PIPE, bufsize=0)
                    self.assertIsNotNone(proc)
                    descendant = 0
                    descendant_done = False

                    def read_line():
                        self.assertTrue(select([proc.stdout], [], [], 5)[0], "timed out waiting for descendant output")
                        return proc.stdout.readline()

                    try:
                        descendant, pgid, sid = map(int, read_line().split())
                        self.assertEqual(pgid, proc.pid if enabled else os.getpgrp())
                        self.assertEqual(sid, proc.pid if enabled else os.getsid(0))
                        if returncode < 0:
                            proc.kill()
                        else:
                            proc.stdin.write(b"x")
                        self.assertEqual(proc.wait(timeout=5), returncode)
                        info = reaper.get_proc_info(proc.pid)
                        # Also exercise shutdown: no GLib callback is ever drained.
                        if returncode == 7:
                            reaper.cleanup()
                        else:
                            reaper.poll()
                        self.assertTrue(info.dead)
                        self.assertEqual(info.returncode, returncode)
                        callback.assert_not_called()
                        idle_add.assert_called_once_with(callback, proc)
                        if not enabled:
                            self.assertFalse(select([proc.stdout], [], [], .05)[0], "descendant exited with cleanup disabled")
                            os.kill(descendant, signal.SIGTERM)
                        self.assertEqual(read_line(), b"terminated\n")
                        self.assertEqual(read_line(), b"")
                        descendant_done = True
                    finally:
                        if descendant and not descendant_done:
                            try:
                                os.kill(descendant, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                        if proc.poll() is None:
                            proc.kill()
                        proc.wait(timeout=5)
                        proc.stdin.close()
                        proc.stdout.close()


def main():
    unittest.main()


if __name__ == '__main__':
    main()
