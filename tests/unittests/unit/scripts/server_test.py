#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2023 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import tempfile
import unittest
from itertools import product
from unittest.mock import Mock, patch

from xpra.exit_codes import ExitCode
from xpra.os_util import POSIX, OSX
from xpra.scripts.config import InitException, InitExit, dict_to_validated_config
from xpra.scripts import server
from xpra.x11 import vfb_util


class TestServer(unittest.TestCase):

    def test_root_upgrade_with_uid_or_gid_refused(self):
        modes = ("upgrade", "upgrade-seamless", "upgrade-desktop", "upgrade-monitor")
        target_ids = ((1000, 1000), (1000, 0), (0, 1000))
        defaults = dict_to_validated_config({})
        opts = defaults.clone()
        opts.splash = False
        for mode, (uid, gid) in product(modes, target_ids):
            with self.subTest(mode=mode, uid=uid, gid=gid), \
                    patch("xpra.scripts.server.POSIX", True), \
                    patch("xpra.scripts.server.getuid", return_value=0), \
                    patch("xpra.scripts.server._do_run_server") as run_server:
                opts.uid, opts.gid = uid, gid
                with self.assertRaises(InitExit) as cm:
                    server.do_run_server("xpra", ["xpra", mode, ":100"], Mock(), opts, [":100"], mode, ":100",
                                         defaults)
                self.assertEqual(cm.exception.status, ExitCode.UNSUPPORTED)
                run_server.assert_not_called()

    @unittest.skipUnless(POSIX and not OSX, "X11 servers require a POSIX platform")
    def test_xvfb_startup_cookie(self):
        uid, gid = os.getuid(), os.getgid()
        cookie = "0123456789abcdef0123456789abcdef"
        placeholder = f"xpra-pending-{os.getpid()}/unix:0"
        defaults = dict_to_validated_config({})
        for fail_start in (False, True):
            with self.subTest(fail_start=fail_start), tempfile.TemporaryDirectory() as directory:
                xauthority = os.path.join(directory, "Xauthority")
                opts = defaults.clone()
                opts.uid, opts.gid = uid, gid
                opts.sessions_dir = directory
                opts.daemon = opts.use_display = False
                opts.input_devices = "none"
                opts.input_method = "none"
                opts.source = []
                calls = Mock()
                calls.start_Xvfb.return_value = (Mock(pid=1234), ":42")
                startup_error = InitException("Xvfb startup failed")
                if fail_start:
                    calls.start_Xvfb.side_effect = startup_error
                with patch.dict(os.environ, {"XPRA_PAM_OPEN": "0", "XPRA_LOG_TO_FILE": "0"}), \
                        patch.object(server, "nox", return_value=""), \
                        patch.object(server, "create_runtime_dir", return_value=""), \
                        patch.object(server, "get_options_file_contents", return_value="mode=seamless\n"), \
                        patch.object(server, "get_hex_uuid", return_value=cookie), \
                        patch.object(server, "SHARED_XAUTHORITY", False), \
                        patch.object(server, "getChildReaper", side_effect=InitException("Xvfb started")), \
                        patch("xpra.server.server_util.write_runner_shell_scripts"), \
                        patch("xpra.net.socket_util.create_sockets", return_value={}), \
                        patch.object(vfb_util, "get_xauthority_path", return_value=xauthority), \
                        patch.object(vfb_util, "xauth_add", calls.xauth_add), \
                        patch.object(vfb_util, "xauth_remove", calls.xauth_remove), \
                        patch.object(vfb_util, "start_Xvfb", calls.start_Xvfb):
                    with self.assertRaisesRegex(InitException, "Xvfb startup failed" if fail_start else "Xvfb started"):
                        server._do_run_server("xpra", ["xpra", "start"], Mock(), opts, [], "seamless", "", defaults,
                                              None, Mock())
                final_call = "xauth_remove" if fail_start else "xauth_add"
                self.assertEqual([name for name, _args, _kwargs in calls.mock_calls],
                                 ["xauth_add", "start_Xvfb", final_call])
                self.assertEqual(calls.xauth_add.call_args_list[0][0], (xauthority, placeholder, cookie, uid, gid))
                if fail_start:
                    calls.xauth_remove.assert_called_once_with(xauthority, placeholder, uid, gid)
                else:
                    self.assertEqual(calls.xauth_add.call_args[0], (xauthority, ":42", cookie, uid, gid))
                    self.assertEqual(calls.xauth_add.call_args[1], {"remove": placeholder})


if __name__ == "__main__":
    unittest.main()
