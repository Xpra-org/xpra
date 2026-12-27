#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
import binascii
from unittest.mock import Mock, patch

from xpra.net.common import Packet
from xpra.util.objects import AdHocStruct

from unit.test_util import silence_info, stubbable
from unit.server.subsystem.servermixintest_util import ServerMixinTest


class WebcamMixinTest(ServerMixinTest):

    def test_webcam(self):
        from xpra.server.subsystem import webcam
        from xpra.server.source.webcam import WebcamConnection, log as sourcelog
        opts = AdHocStruct()
        opts.webcam = "yes"
        with silence_info(webcam):
            self._test_mixin_class(webcam.WebcamServer, opts, {}, WebcamConnection)
        if self.mixin.get_info(self.protocol).get("webcam", {}).get("virtual-video-devices", 0)>0:
            with silence_info(sourcelog):
                self.handle_packet(("webcam-start", 0, 640, 480))
            png_hex_data = "89504e470d0a1a0a0000000d4948445200000280000001e00802000000bab34bb3000005f34944415478daedd53101000008c330c0bfe7e1029e44429f769202006e8d040060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00060c0018300018300060c00060c00080010380010300060c00060c00062c010018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300018300060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00060c00080010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c00080010380010380010300060c00060c0018300018300060c00060c000800103c0bf05fda806bd1bd7b4640000000049454e44ae426082"
            png_data = binascii.unhexlify(png_hex_data)
            self.handle_packet(("webcam-frame", 0, 0, "png", 640, 480, png_data))
            self.handle_packet(("webcam-stop", 0, "end"))

    def test_webcam_client_processes(self):
        from xpra.server.source.webcam import WebcamConnection
        from xpra.server.subsystem import webcam

        def connect():
            source = WebcamConnection()
            source.init_state()
            source.protocol = Mock()
            source.send_async = Mock()
            sources[source.protocol] = source
            return source, source.protocol

        def popen(*_args, **_kwargs):
            processes.append(Mock(pid=1000 + len(processes)))
            return processes[-1]

        def handle(proto, *packet):
            handler = server._process_start if packet[0] == "webcam-start" else server._process_stop
            handler(proto, Packet(*packet))

        processes = []
        stopped = []
        sources = {}
        network = Mock(unix_socket_paths=["/socket"])
        server = stubbable(webcam.WebcamServer)(Mock(readonly=False, subsystems={"network": network}))
        server.idle_add = lambda fn, *args: fn(*args)
        server.enabled = server.client_mode = True
        server.get_server_source = lambda proto, _class=None: sources.get(proto)
        server.is_readonly = lambda _proto: False
        server.get_sources_by_type = lambda _class, exclude=None: [ss for ss in sources.values() if ss is not exclude]
        reaper = Mock()
        with (
            silence_info(webcam), patch.object(webcam, "log"), patch.object(webcam, "Popen", popen),
            patch.object(webcam, "get_child_reaper", lambda: reaper),
            patch.object(webcam, "stop_child_process", lambda proc, _name: stopped.append(proc)),
        ):
            source1, proto1 = connect()
            source2, proto2 = connect()
            for device_id in range(5):
                handle(proto1, "webcam-start", device_id, 640, 480)
            self.assertEqual(len(processes), webcam.MAX_WEBCAM_DEVICES)
            self.assertEqual(len(source1.webcam_pending_clients), webcam.MAX_WEBCAM_DEVICES)
            exit1 = reaper.add_process.call_args.kwargs["callback"]
            # another client can use the same device id, and can only stop its own:
            handle(proto2, "webcam-start", 0, 640, 480)
            self.assertEqual(len(processes), 2)
            handle(proto2, "webcam-stop", 0, "end")
            self.assertEqual(stopped, processes[1:2])
            self.assertEqual(source2.webcam_pending_clients, {})
            # restarting replaces the process, even if the old one takes a while to exit:
            handle(proto1, "webcam-start", 0, 640, 480)
            self.assertEqual(stopped, [processes[1], processes[0]])
            exit1(None)
            self.assertEqual(server.client_processes, {(proto1, 0): processes[2]})
            # the webcam-client connects:
            viewer = Mock(effective_readonly=lambda: True)
            server.add_new_webcam_client(viewer, 0)
            network.disconnect_client.assert_called_once()
            self.assertEqual(server.client_connections, {})
            target = Mock(effective_readonly=lambda: False)
            server.add_new_webcam_client(target, 0)
            self.assertEqual(server.client_connections, {(proto1, 0): target.protocol})
            # disconnecting stops it:
            sources.pop(proto1)
            server.cleanup_protocol(proto1)
            self.assertEqual(stopped[-1], processes[2])
            target.protocol.close.assert_called_once()
            self.assertEqual((server.client_processes, server.client_connections), ({}, {}))
            # a request that was still queued is ignored:
            server._start_webcam_client(proto1, 0, 640, 480)
            self.assertEqual(len(processes), 3)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
