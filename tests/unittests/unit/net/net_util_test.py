#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import io
import unittest
from unittest.mock import patch

from collections import defaultdict
from xpra.net import net_util
from xpra.net.net_util import (
    get_info, get_interfaces, get_interfaces_addresses,
    get_gateways, get_bind_IPs, do_get_bind_ifacemask,
    get_ssl_info, get_interface,
    get_iface, ip_match, get_net_sys_config,
)
from unit.test_util import silence_error


class TestVersionUtilModule(unittest.TestCase):

    def test_netifaces(self):
        ifaces = get_interfaces()
        if not ifaces:
            return
        ip_ifaces = defaultdict(list)
        for iface in ifaces:
            ipmasks = do_get_bind_ifacemask(iface)
            for ip, _ in ipmasks:
                ip_ifaces[ip].append(iface)
        for ip, ifaces in ip_ifaces.items():
            assert get_iface(ip) in ifaces, "expected interface for ip %s to be one of %s but got %s" % (
                ip, ifaces, get_iface(ip))
        ia = get_interfaces_addresses()
        assert ia
        #for iface, address in ia.items():
        #    iface2 = get_interface(address)
        #    assert iface2==iface, "expected %s but got %s" % (iface, iface2)
        get_gateways()
        get_bind_IPs()
        get_ssl_info()
        get_info()

        def invalid_iface(s):
            v = get_iface(s)
            if v:
                raise Exception("invalid IP '%s' should not return interface '%s'" % (s, v))
        invalid_iface("")
        invalid_iface("%")
        invalid_iface(":")
        with silence_error(net_util):
            invalid_iface("INVALIDHOSTNAME")
        invalid_iface("10.0.0")
        get_iface("localhost")

        assert not get_interface("invalid")

    def test_ip_match(self):
        self.assertTrue(ip_match("192.168.1.20", "192.168.1.1", "255.255.255.0"))
        self.assertFalse(ip_match("192.168.2.20", "192.168.1.1", "255.255.255.0"))
        mask = "ffff:ffff:ffff:ffff::/64"
        self.assertTrue(ip_match("2001:db8:1:10::5", "2001:db8:1:10::1", mask))
        # IPv6 groups are hexadecimal, "a" is not "10":
        self.assertFalse(ip_match("2001:db8:1:a::1", "2001:db8:1:10::1", mask))
        # compressed and uncompressed forms of addresses in the same network:
        self.assertTrue(ip_match("2001:db8::1", "2001:db8::2", mask))
        self.assertTrue(ip_match("2001:db8:0:0:1:2:3:4", "2001:db8::2", mask))
        self.assertFalse(ip_match("2001:db8:0:1::1", "2001:db8::2", mask))
        # different address families never match:
        self.assertFalse(ip_match("192.168.1.20", "2001:db8::2", mask))

    def test_net_sys_config_booleans(self):
        values = {
            "/proc/sys/net/ipv4/ip_forward": "0\n",
            "/proc/sys/net/ipv4/tcp_dsack": "1\n",
        }

        def fake_open(path, *_args, **_kwargs):
            if path not in values:
                raise FileNotFoundError(path)
            return io.StringIO(values[path])

        with patch.object(net_util, "net_sys_config", {}), \
                patch.object(net_util.os.path, "exists", return_value=True), \
                patch.object(net_util.io, "open", fake_open):
            config = get_net_sys_config()
        self.assertIs(config["ipv4"]["ip"]["forward"], False)
        self.assertIs(config["ipv4"]["tcp"]["dsack"], True)

    def test_net_sys_config_ports(self):
        values = {
            "/proc/sys/net/ipv4/ip_local_port_range": "32768\t60999\n",
            "/proc/sys/net/ipv4/ip_local_reserved_ports": "8080,9148-9150\n",
        }

        def fake_open(path, *_args, **_kwargs):
            if path not in values:
                raise FileNotFoundError(path)
            return io.StringIO(values[path])

        with patch.object(net_util, "net_sys_config", {}), \
                patch.object(net_util.os.path, "exists", return_value=True), \
                patch.object(net_util.io, "open", fake_open):
            config = get_net_sys_config()
        self.assertEqual(config["ipv4"]["ip"]["local_port_range"], (32768, 60999))
        self.assertEqual(config["ipv4"]["ip"]["local_reserved_ports"], "8080,9148-9150")

    def test_ssl_info(self):
        assert get_ssl_info(True)


def main():
    unittest.main()


if __name__ == '__main__':
    main()
