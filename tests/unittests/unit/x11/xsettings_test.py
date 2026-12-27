#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2020 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import struct
import unittest
import binascii
from unittest.mock import Mock, patch

from xpra.util.env import OSEnvContext
from unit.test_util import LoggerSilencer


class XSettingsTest(unittest.TestCase):

    def test_xsettings(self):
        from xpra.x11.subsystem.xsettings_prop import (
            xsettings_to_bytes, bytes_to_xsettings,
            get_local_byteorder,
            XSettingsType,
        )
        for v in (None, 10, "", (), [], (1, 2, 3), [1, ]):
            try:
                xsettings_to_bytes(v)
            except (ValueError, TypeError):
                continue
            else:
                raise RuntimeError(f"should not be able to parse {v!r}")

        for v in (None, 10, struct.pack(b"=BBBBII", 0, 0, 0, 0, 100, 2)):
            #setting_type, _, name_len = struct.unpack(b"=BBH", d[pos:pos + 4])
            try:
                assert not bytes_to_xsettings(v)
            except (ValueError, TypeError):
                continue
            else:
                raise RuntimeError(f"should not be able to parse {v!r}")

        for DEBUG_XSETTINGS in (True, False):
            with OSEnvContext():
                os.environ["XPRA_XSETTINGS_DEBUG"] = str(int(DEBUG_XSETTINGS))
                serial = 1
                data = b""
                l = len(data)
                v = struct.pack(b"=BBBBII", get_local_byteorder(), 0, 0, 0, serial, l)+data+b"\0"
                v1 = bytes_to_xsettings(v)
                assert v
                # get from cache:
                v2 = bytes_to_xsettings(v)
                assert v1==v2

                # test all types, set then get:
                # setting_type, prop_name, value, last_change_serial = setting
                settings = (
                    (XSettingsType.Integer, "int1", 1, 0),
                    (XSettingsType.String, "str1", "1", 0),
                    (XSettingsType.Color, "color1", (128, 128, 64, 32), 0),
                )
                serial = 2
                data = xsettings_to_bytes((serial, settings))
                assert data
                # parse it back:
                v = bytes_to_xsettings(data)
                rserial, rsettings = v
                assert rserial==serial
                assert len(rsettings)==len(settings)
        from xpra.x11.subsystem import xsettings_prop
        with LoggerSilencer(xsettings_prop):
            # test error handling:
            for settings in (
                (
                    # invalid color causes exception
                    (XSettingsType.Color, "bad-color", (128, ), 0),
                ),
                (
                    # invalid setting type is skipped with an error message:
                    (255, "invalid-setting-type", 0, 0),
                ),
            ):
                serial = 3
                data = xsettings_to_bytes((serial, settings))
                assert data
                v = bytes_to_xsettings(data)
                rserial, rsettings = v
                assert rserial==serial
                assert len(rsettings)==0
            # parsing an invalid data type (9) should fail:
            hexdata = b"000000000200000001000000090004007374723100000000010000003100000000"
            data = binascii.unhexlify(hexdata)
            v = bytes_to_xsettings(data)
            rserial, rsettings = v
            assert len(rsettings)==0

    def test_new_manager(self):
        # this module must be usable before the display is initialized:
        from xpra.x11.subsystem import xsettings_manager
        # large values are not cached by Python, so these are different objects:
        root, window = int("5000"), int("5000")
        watcher = Mock(_selection_atom=10)

        def message(xid: int, message_type="MANAGER", atom=10) -> bool:
            watcher.reset_mock()
            event = Mock(window=xid, message_type=message_type, data=(0, atom, 0, 0, 0))
            with patch.object(xsettings_manager, "get_root_xid", return_value=root):
                xsettings_manager.XSettingsWatcher.do_x11_client_message_event(watcher, event)
            return watcher.emit.called

        self.assertTrue(message(window))
        self.assertFalse(message(window + 1))
        self.assertFalse(message(window, "OTHER"))
        self.assertFalse(message(window, atom=11))

    def test_readonly_client(self):
        # readonly clients must not be able to modify the xsettings of the session:
        from xpra.net.common import Packet
        from xpra.server.subsystem.settings import SettingsServer
        from xpra.x11.subsystem.xsettings import XSettingsServer
        subsystems = {}
        ss = Mock()
        server = Mock(subsystems=subsystems)
        server.get_server_source = lambda _proto: ss
        subsystems["setting"] = settings = SettingsServer(server)
        subsystems["xsettings"] = xsettings = XSettingsServer(server)
        xsettings.init_packet_handlers()
        value = {"resource-manager": "test:\t1\n"}
        with patch.object(XSettingsServer, "idle_add") as idle_add:
            ss.effective_readonly.return_value = True
            settings._process_change("proto", Packet("setting-change", "xsettings", value))
            idle_add.assert_not_called()
            ss.effective_readonly.return_value = False
            settings._process_change("proto", Packet("setting-change", "xsettings", value))
            idle_add.assert_called_once_with(xsettings.update_server_settings, value)

    def test_new_readonly_client(self):
        # a readonly client must not reset the settings, not even when it is the only one:
        from unit.test_util import stubbable
        from xpra.x11.subsystem.xsettings import XSettingsServer
        sources = []
        xsettings = stubbable(XSettingsServer)(Mock(subsystems={}))
        xsettings.get_sources_by_type = lambda _type, exclude=None: [x for x in sources if x != exclude]
        xsettings.update_all_server_settings = Mock()
        for readonly, reset in ((True, None), (False, True), (True, None), (False, False)):
            with self.subTest(readonly=readonly, clients=len(sources)):
                ss = Mock()
                ss.effective_readonly.return_value = readonly
                sources.append(ss)
                xsettings.update_all_server_settings.reset_mock()
                xsettings.add_new_client(ss, {})
                if reset is None:
                    xsettings.update_all_server_settings.assert_not_called()
                else:
                    xsettings.update_all_server_settings.assert_called_once_with(reset)


def main():
    # can only work with an X11 server
    from xpra.os_util import OSX, POSIX
    if POSIX and not OSX:
        unittest.main()


if __name__ == '__main__':
    main()
