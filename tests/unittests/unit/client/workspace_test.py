#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from xpra.client.gtk3.gtk_client_window_base import GTKClientWindowBase
from xpra.client.gui.client_window_base import ClientWindowBase
from xpra.util import WORKSPACE_ALL, WORKSPACE_UNSET, typedict


def init_workspace(metadata: dict, client_properties: dict, max_window_size=None) -> typedict:
    window = SimpleNamespace(
        _client_properties=client_properties,
        max_window_size=max_window_size,
        get_desktop_workspace=lambda: 0,
        set_decorated=Mock(),
    )
    metadata = typedict(metadata)
    ClientWindowBase.init_window(window, metadata)
    return metadata


class WorkspaceTest(unittest.TestCase):

    def test_server_workspace_kept(self) -> None:
        self.assertEqual(init_workspace({"workspace": 2}, {})["workspace"], 2)
        self.assertEqual(init_workspace({"workspace": 2}, {"workspace": WORKSPACE_UNSET})["workspace"], 2)
        self.assertNotIn("workspace", init_workspace({}, {}))

    def test_client_property_overrides(self) -> None:
        for workspace in (0, 3, WORKSPACE_ALL):
            with self.subTest(workspace=workspace):
                metadata = init_workspace({"workspace": 2}, {"workspace": workspace})
                self.assertEqual(metadata["workspace"], workspace)

    def test_size_constraints_keep_workspace(self) -> None:
        metadata = init_workspace({"workspace": 2}, {}, (16384, 16384))
        self.assertEqual(metadata["workspace"], 2)
        self.assertEqual(metadata["size-constraints"], {})

    def test_first_map_applies_workspace(self) -> None:
        window = SimpleNamespace(
            wid=1,
            _backing=object(),
            _been_mapped=False,
            _client=SimpleNamespace(server_window_frame_extents=False),
            _client_properties={},
            _metadata=init_workspace({"workspace": 2}, {"workspace": WORKSPACE_UNSET}),
            _override_redirect=False,
            _window_state={},
            _window_workspace=WORKSPACE_UNSET,
            cancel_window_state_timer=Mock(),
            get_drawing_area_geometry=lambda: (0, 0, 100, 100),
            get_window_workspace=lambda: WORKSPACE_UNSET,
            has_toplevel_focus=lambda: False,
            cx=int, cy=int,
            send=Mock(),
            update_relative_position=Mock(),
        )

        def set_workspace(_workspace) -> None:
            self.assertTrue(window._been_mapped)

        window.set_workspace = Mock(side_effect=set_workspace)
        GTKClientWindowBase.process_map_event(window)
        window.set_workspace.assert_called_once_with(2)
        window.send.assert_called_once_with("map-window", 1, 0, 0, 100, 100, {"workspace": 2}, {})


if __name__ == "__main__":
    unittest.main()
