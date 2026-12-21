#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from itertools import product
from unittest.mock import Mock, patch

from xpra.gtk.dialogs import open_requests
from xpra.client.gtk3 import dialogs

BUTTON = "Open on server"


class OpenRequestsTest(unittest.TestCase):

    def get_buttons(self, dtype: str, openit: bool, remote_open: bool) -> list[str]:
        window = Mock(progress_bars={})
        with patch.object(open_requests, "Gtk"):
            open_requests.OpenRequestsWindow.action_buttons(window, Mock(), "id", dtype, False, openit, remote_open)
        return [call.args[0] for call in window.btn.call_args_list]

    def test_open_on_server_button(self):
        for dtype, openit, remote_open in product(("file", "url"), (True, False), (True, False)):
            with self.subTest(dtype=dtype, openit=openit, remote_open=remote_open):
                buttons = self.get_buttons(dtype, openit, remote_open)
                self.assertEqual(BUTTON in buttons, remote_open and (openit or dtype == "url"))
                self.assertIn("Cancel", buttons)
                self.assertIn("Open Locally" if dtype == "url" else "Download", buttons)

    def test_uses_server_capabilities(self):
        classes = [c for c in vars(dialogs).values() if isinstance(c, type) and hasattr(c, "do_ask_data_request")]
        self.assertTrue(classes)
        for dtype, files, urls in product(("file", "url"), (True, False), (True, False)):
            with self.subTest(dtype=dtype, files=files, urls=urls):
                file_sub = Mock(remote_open_files=files, remote_open_url=urls, remote_file_ask_timeout=10)
                client = Mock(sub_dialogs={})
                client.get_subsystem.return_value = file_sub
                window = object.__new__(open_requests.OpenRequestsWindow)
                window.requests = []
                window.populate_timer = 1
                window.populate_table = window.show = Mock()
                with patch.object(open_requests, "get_open_requests_window", return_value=window), \
                        patch("xpra.net.file_transfer.parse_transfer_icon", return_value=()), \
                        patch("xpra.net.file_icon.get_file_icon", return_value=()):
                    classes[0].do_ask_data_request(client, Mock(), "id", dtype, "name", 0, False, True)
                # `populate_table` passes this value to `action_buttons`:
                self.assertEqual(window.requests[0][-2], urls if dtype == "url" else files)


if __name__ == "__main__":
    unittest.main()
