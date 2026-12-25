#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import MagicMock, patch

from xpra.util.objects import AdHocStruct
from xpra.client.subsystem.webcam import WebcamForwarder
from unit.test_util import stubbable
from unit.client.subsystem.clientmixintest_util import ClientMixinTest


class WebcamTest(ClientMixinTest):

    def test_suspend_resume_inactive(self):
        webcam = stubbable(WebcamForwarder)()
        with patch.object(webcam, "start_sending_webcam") as start:
            webcam.suspend_webcam(None)
            webcam.resume_webcam(None)
        assert webcam.resume_restart == ()
        start.assert_not_called()

    def test_suspend_resume_active(self):
        webcam = stubbable(WebcamForwarder)()
        webcam.client = MagicMock()
        webcam.server_enabled = True
        webcam.device = MagicMock()
        webcam.device_no = 7
        webcam.device_str = "/dev/video7"

        webcam.suspend_webcam(None)

        assert webcam.resume_restart == (7, "/dev/video7")
        assert webcam.device is None
        with patch.object(webcam, "start_sending_webcam") as start:
            webcam.resume_webcam(None)
        assert webcam.resume_restart == ()
        start.assert_called_once_with(7, "/dev/video7")

    def test_resume_disabled_by_server(self):
        # the server can disable webcams while the client is suspended
        from xpra.client.subsystem import webcam as webcam_module
        webcam = stubbable(WebcamForwarder)()
        webcam.server_enabled = False
        with patch("xpra.webcam.open_camera") as open_camera, patch.object(webcam_module, "log") as log:
            webcam.do_start_sending_webcam(7, "/dev/video7")
        open_camera.assert_not_called()
        log.warn.assert_called()

    def test_start_failure_cleans_csc(self):
        # or it would be used by the next device, which may use a different format
        for encodings, send_error in ((("nope", ), None), (("png", "jpeg"), RuntimeError("test"))):
            webcam = stubbable(WebcamForwarder)()
            webcam.client = MagicMock()
            webcam.server_enabled = True
            webcam.server_encodings = encodings
            webcam.get_subsystem = lambda _name: None
            webcam.send = MagicMock(side_effect=send_error)
            device = MagicMock()
            device.pixel_format = "YUYV"
            csc = MagicMock()
            with patch("xpra.webcam.open_camera", return_value=device), \
                    patch("xpra.webcam.make_csc", return_value=csc):
                webcam.do_start_sending_webcam(0, "/dev/video0")
            device.release.assert_called_once()
            csc.clean.assert_called_once()
            self.assertIsNone(webcam.csc)
            self.assertIsNone(webcam.device)
            self.assertEqual(webcam.device_no, -1)

    def test_no_image(self):
        # ie: the camera has been unplugged
        from xpra.client.subsystem import webcam as webcam_module
        webcam = stubbable(WebcamForwarder)()
        webcam.client = MagicMock()
        webcam.server_enabled = True
        webcam.device = device = MagicMock()
        device.read.return_value = None
        webcam.device_no = 7
        webcam.device_str = "/dev/video7"
        with patch.object(webcam_module, "may_notify_client") as notify, \
                patch.object(webcam_module, "log") as log:
            self.assertFalse(webcam.send_webcam_frame())
            log.error.assert_called_once()
            self.assertNotIn("exc_info", log.error.call_args.kwargs)
            self.assertIn("/dev/video7", notify.call_args.args[3])
            device.release.assert_called_once()
            self.assertIsNone(webcam.device)
            # already stopped, this is not an error:
            log.error.reset_mock()
            notify.reset_mock()
            self.assertFalse(webcam.send_webcam_frame())
            log.error.assert_not_called()
            notify.assert_not_called()

    def test_webcam(self):
        opts = AdHocStruct()
        opts.webcam = "on"
        self._test_mixin_class(WebcamForwarder, opts, {
            "webcam" : True,
            "webcam.encodings" : ("png", "jpeg"),
            "virtual-video-devices" : 1,
        })
        x = self.mixin
        if not x.device:
            print("no webcam device found, test skipped")
            return
        self.glib.timeout_add(2500, x.stop_sending_webcam)
        self.glib.timeout_add(5000, self.stop)
        self.main_loop.run()
        assert len(self.packets)>2
        self.verify_packet(0, ("webcam-start", 0, ))
        self.verify_packet(1, ("webcam-frame", 0, ))
        self.verify_packet(-1, ("webcam-stop", 0, ))


def main():
    unittest.main()


if __name__ == '__main__':
    main()
