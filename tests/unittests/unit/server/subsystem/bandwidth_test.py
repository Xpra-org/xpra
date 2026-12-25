#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import subprocess
import sys
import unittest
from xpra.util.objects import typedict, AdHocStruct
from xpra.util.env import OSEnvContext
from unit.test_util import silence_info
from unit.server.subsystem.servermixintest_util import ServerMixinTest


class BandwidthTest(ServerMixinTest):

    def test_bandwidth(self):
        with OSEnvContext():
            os.environ["XPRA_PING_TIMEOUT"] = "1"
            from xpra.server.subsystem.bandwidth import BandwidthManager, MAX_BANDWIDTH_LIMIT
            from xpra.server.source import bandwidth
            assert bandwidth.BandwidthConnection.is_needed(typedict({"bandwidth": True}))
            opts = AdHocStruct()
            opts.bandwidth_limit = "1Gbps"
            opts.bandwidth_detection = False
            # the limit for all clients:
            capped_at = 1*1000*1000*1000    # == "1Gbps"
            with silence_info(bandwidth):
                self._test_mixin_class(BandwidthManager, opts, {}, bandwidth.BandwidthConnection)

            def get_info_limit(obj) -> int:
                print("%s.info=%s" % (obj, obj.get_info(),))
                return obj.get_info().get("bandwidth", {}).get("limit", 0)

            self.assertEqual(capped_at, get_info_limit(self.mixin))
            for v in (None, "foo", 1, 2.0, [], (), set()):
                try:
                    self.handle_packet(("bandwidth-status", v))
                except TypeError:
                    pass
                else:
                    raise Exception("should not allow %s (%s) as bandwidth-status" % (v, type(v)))
            self.handle_packet(("bandwidth-status", {}))
            for v in (None, "foo", 2.0, [], (), set()):
                try:
                    self.handle_packet(("bandwidth-limit", v))
                except (TypeError, ValueError):
                    pass
                else:
                    raise Exception("should not allow %s (%s) as connection-data" % (v, type(v)))
            with silence_info(bandwidth):
                self.handle_packet(("bandwidth-limit", 10*1024*1024))

            self.assertEqual(10*1024*1024, get_info_limit(self.source))
            with silence_info(bandwidth):
                self.handle_packet(("bandwidth-limit", MAX_BANDWIDTH_LIMIT+1))
            self.assertEqual(min(capped_at, MAX_BANDWIDTH_LIMIT), get_info_limit(self.source))

    def test_invalid_env_values(self):
        # invalid values must not prevent the subsystems from loading:
        for module, attr, env_name, valid, default, invalid in (
            ("xpra.net.device_info", "AUTO_BANDWIDTH_PCT", "XPRA_AUTO_BANDWIDTH_PCT", 50, 80, (-1, 1, 101)),
            ("xpra.server.source.audio", "VOLUME", "XPRA_NEW_STREAM_VOLUME", 0.5, 0.1, (-1, 0, 2, "nan")),
        ):
            code = f"from {module} import {attr}; print({attr})"
            for value in (valid, *invalid):
                with self.subTest(name=env_name, value=value):
                    env = os.environ | {env_name: str(value)}
                    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    lines = r.stdout.splitlines()
                    self.assertEqual(lines[-1], str(valid if value == valid else default))
                    warned = f"invalid value for {env_name}" in r.stdout + r.stderr
                    self.assertEqual(warned, value != valid)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
