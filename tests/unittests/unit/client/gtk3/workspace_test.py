#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.constants import WORKSPACE_UNSET, WORKSPACE_ALL
from xpra.util.objects import typedict
from xpra.client.gtk3.window.workspace import WorkspaceWindow


class WorkspaceTestWindow(WorkspaceWindow):
    """ just enough of a client window to exercise `init_workspace` """

    def __init__(self, metadata=None):
        self.wid = 1
        self._can_set_workspace = True
        self._been_mapped = False
        self._window_workspace = WORKSPACE_UNSET
        self._metadata = typedict(metadata or {})
        self.moved_to: list[int] = []

    def get_window_workspace(self) -> int:
        return WORKSPACE_UNSET

    def do_set_workspace(self, workspace) -> None:
        self.moved_to.append(workspace)

    def get_desktop_workspace(self) -> int:
        return 0

    def connect(self, *_args) -> None:
        pass

    def when_realized(self, *_args) -> None:
        pass


def init_workspace(metadata: dict, client_props: dict) -> typedict:
    metadata = typedict(metadata)
    WorkspaceTestWindow().init_workspace(metadata, typedict(client_props))
    return metadata


class WorkspaceTest(unittest.TestCase):

    def test_server_workspace_kept(self) -> None:
        # a client which reconnects has no client properties for this window,
        # the workspace the server sends must not be replaced with 'unset' (#5207):
        assert init_workspace({"workspace": 2}, {}).intget("workspace") == 2
        assert init_workspace({"workspace": 2}, {"workspace": WORKSPACE_UNSET}).intget("workspace") == 2
        assert "workspace" not in init_workspace({}, {})

    def test_client_property_overrides(self) -> None:
        assert init_workspace({"workspace": 2}, {"workspace": 3}).intget("workspace") == 3
        assert init_workspace({"workspace": 2}, {"workspace": 0}).intget("workspace") == 0
        assert init_workspace({}, {"workspace": WORKSPACE_ALL}).intget("workspace") == WORKSPACE_ALL

    def test_first_map_moves_window(self) -> None:
        # the workspace from the metadata must be applied when the window is first mapped,
        # even though `_been_mapped` is not set yet (#5207):
        window = WorkspaceTestWindow({"workspace": 2})
        assert window.get_map_client_properties() == {"workspace": 2}
        assert window.moved_to == [2]
        # but not when the metadata has no workspace:
        window = WorkspaceTestWindow()
        window.get_map_client_properties()
        assert not window.moved_to


def main():
    unittest.main()


if __name__ == '__main__':
    main()
