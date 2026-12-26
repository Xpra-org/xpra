#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# This file is part of Xpra.
# Copyright (C) 2020 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys
import unittest
import warnings
from unittest.mock import patch, MagicMock

from xpra.os_util import WIN32, POSIX, OSX
from xpra.util.env import nomodule_context
from xpra.scripts.parsing import (
    parse_ssh_option, get_ssh_args, get_ssh_proxy_args,
    audio_option, parse_env, parse_URL, _sep_pos, normalize_display_name,
    parse_display_name, parse_cmdline, do_parse_cmdline, get_usage,
)
from xpra.scripts.args import get_start_server_args, strip_defaults_start_child
from xpra.scripts.config import fixup_clipboard, get_defaults, make_defaults_struct, InitException
from xpra.util.objects import AdHocStruct
from xpra.util.parsing import FALSE_OPTIONS, TRUE_OPTIONS


class TestParsing(unittest.TestCase):

    def test_landlock_modes(self):
        for values, expected in ((FALSE_OPTIONS, "no"), (TRUE_OPTIONS, "default"),
                                 (("default",), "default"), (("strict",), "strict")):
            for value in values:
                for text in (str(value), str(value).upper()):
                    for args in ([f"--landlock={text}"], ["--landlock", text]):
                        with self.subTest(args=args):
                            options, _ = parse_cmdline(["xpra", "attach", *args])
                            self.assertEqual(options.landlock, expected)
        for value in ("auto", "unknown"):
            with self.assertRaises((SystemExit, InitException)):
                parse_cmdline(["xpra", "attach", f"--landlock={value}"])

    def test_landlock_ignores_environment(self):
        with patch.dict(os.environ, {"XPRA_LANDLOCK": "STRICT"}), \
             patch("xpra.scripts.config.GLOBAL_DEFAULTS", None):
            options, _ = parse_cmdline(["xpra", "attach", "--landlock=OFF"])
            self.assertEqual(options.landlock, "no")
            options, _ = parse_cmdline(["xpra", "attach"])
            self.assertEqual(options.landlock, "no")

    def test_menu_cache_usage(self):
        commands = {usage.split(" ", 1)[0] for usage in get_usage()}
        if POSIX and not OSX:
            self.assertIn("menu-cache", commands)

    def test_clipboard_auto(self):
        self.assertEqual(get_defaults()["clipboard"], "auto")

        def fixup(clipboard: str, win32: bool, osx: bool) -> str:
            options = AdHocStruct()
            options.clipboard = clipboard
            options.clipboard_direction = "both"
            with patch("xpra.scripts.config.WIN32", win32), \
                    patch("xpra.scripts.config.OSX", osx):
                fixup_clipboard(options)
            return options.clipboard

        self.assertEqual(fixup("auto", False, False), "auto")
        self.assertEqual(fixup("auto", True, False), "all")
        self.assertEqual(fixup("auto", False, True), "all")
        self.assertEqual(fixup("yes", True, False), "yes")

    def test_sharing_auto(self):
        sharing = get_defaults()["sharing"]
        self.assertIsInstance(sharing, str)
        self.assertEqual(sharing, "auto")

    def test_socket_dir_is_deprecated(self):
        with warnings.catch_warnings(record=True) as records:
            warnings.simplefilter("always", DeprecationWarning)
            opts, _args = parse_cmdline([
                "xpra", "start",
                "--socket-dir=/tmp/a",
                "--socket-dirs=" + os.path.pathsep.join(("/tmp/b", "/tmp/c")),
            ])
        self.assertEqual(opts.socket_dir, "/tmp/a")
        self.assertEqual(opts.socket_dirs, ["/tmp/a", "/tmp/b", "/tmp/c"])
        self.assertEqual(len(records), 1)
        self.assertIs(records[0].category, DeprecationWarning)
        self.assertIn("socket-dir", str(records[0].message))
        self.assertIn("socket-dirs", str(records[0].message))

    def test_socket_dir_deduplicates_socket_dirs(self):
        with warnings.catch_warnings(record=True) as records:
            warnings.simplefilter("always", DeprecationWarning)
            opts, _args = parse_cmdline([
                "xpra", "start",
                "--socket-dir=/tmp/a",
                "--socket-dirs=" + os.path.pathsep.join(("/tmp/b", "/tmp/a", "/tmp/c")),
            ])
        self.assertEqual(opts.socket_dirs, ["/tmp/a", "/tmp/b", "/tmp/c"])
        self.assertEqual(len(records), 1)

    def test_socket_dir_is_not_serialized(self):
        cmdline = [
            "xpra", "start",
            "--socket-dir=/tmp/a",
            "--socket-dirs=" + os.path.pathsep.join(("/tmp/b", "/tmp/c")),
        ]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            opts, _args = parse_cmdline(cmdline)
        args = get_start_server_args(opts, cmdline=cmdline)
        self.assertNotIn("--socket-dir=/tmp/a", args)
        self.assertIn("--socket-dirs=/tmp/a", args)
        self.assertIn("--socket-dirs=/tmp/b", args)
        self.assertIn("--socket-dirs=/tmp/c", args)

    def test_start_options_do_not_share_defaults(self):
        # the proxy strips the config file defaults from the start options,
        # which must not also remove the values given on the command line (#5133):
        for opt in (
            "start", "start-child", "start-late", "start-child-late",
            "start-after-connect", "start-child-after-connect",
            "start-on-connect", "start-child-on-connect",
            "start-on-disconnect", "start-child-on-disconnect",
            "start-on-last-client-exit", "start-child-on-last-client-exit",
        ):
            attr = opt.replace("-", "_")
            defaults = make_defaults_struct()
            opts, _ = do_parse_cmdline(["xpra", "_proxy_start", ":100", f"--{opt}=xterm"], defaults)
            self.assertIsNot(getattr(opts, attr), getattr(defaults, attr), opt)
            self.assertEqual(strip_defaults_start_child(getattr(opts, attr), getattr(defaults, attr)), ["xterm"], opt)

    def test_append_options_do_not_modify_defaults(self):
        for opt, value in (
            ("pulseaudio-configure-commands", "foo"),
            ("key-shortcut", "Control+F1:quit"),
            ("password-file", "/tmp/pw"),
        ):
            attr = opt.replace("-", "_")
            defaults = make_defaults_struct()
            before = list(getattr(defaults, attr) or [])
            opts, _ = do_parse_cmdline(["xpra", "attach", f"--{opt}={value}"], defaults)
            self.assertIn(value, getattr(opts, attr), opt)
            self.assertEqual(list(getattr(defaults, attr) or []), before, opt)

    def test_restricted_encoding_warnings(self):
        def warnings_for(*args: str) -> list[str]:
            command_args = list(args)
            option_names = {arg.split("=", 1)[0] for arg in args}
            if "--encodings" not in option_names:
                command_args.append("--encodings=all")
            if "--video-encoders" not in option_names:
                command_args.append("--video-encoders=all")
            with patch("xpra.scripts.parsing.warn") as warning:
                parse_cmdline(["xpra", "start", *command_args])
            return [call.args[0] for call in warning.call_args_list]

        messages = warnings_for("--encodings=h264,rgb")
        self.assertTrue(any("only a few encodings" in message for message in messages))
        self.assertTrue(any("best compression" in message for message in messages))
        self.assertTrue(any("will break things" in message for message in messages))

        messages = warnings_for("--video-encoders=nvenc")
        self.assertTrue(any("only one video encoder" in message for message in messages))
        self.assertTrue(any("best compression" in message for message in messages))
        self.assertTrue(any("will break things" in message for message in messages))

        for args in (
                (),
                ("--encodings=h264,rgb,jpeg",),
                ("--video-encoders=nvenc,x264",),
                ("--video-encoders=all",),
                ("--video-encoders=none",),
                ("--video-encoders=-nvenc",),
        ):
            self.assertEqual(warnings_for(*args), [], args)

    def test_ssh_parsing(self):
        assert parse_ssh_option("auto")[0] in ("paramiko", "ssh")
        assert parse_ssh_option("ssh") == ["ssh"]
        assert parse_ssh_option("ssh -v") == ["ssh", "-v"]
        with nomodule_context("paramiko"):
            def pssh(s, e):
                r = parse_ssh_option(s)[0]
                assert r == e, f"expected {e} got {r}"

            if WIN32:
                pssh("auto", "plink.exe")
            else:
                pssh("auto", "ssh")

        # args:
        def targs(e, *args):
            r = get_ssh_args(*args)
            assert r == e, f"expected {e} but got {r}"

        targs([], {"host": "host"})
        targs(["-pw", "password1", "-l", "username1", "-P", "2222", "-T", "host1"], {
            "username": "username1",
            "password": "password1",
            "host": "host1",
            "port": 2222,
        }, ["putty"])
        if not WIN32:
            keyfile = os.path.expanduser("~/key")
            targs(["-l", "username1", "-p", "2222", "-T", "host1", "-i", keyfile], {
                "username": "username1",
                "password": "password1",
                "host": "host1",
                "port": 2222,
                "key": keyfile,
            }, ["ssh"])

        # ssh proxy:
        def pargs(e, n, *args):
            r = get_ssh_proxy_args(*args)[:n]
            assert r == e, f"expected {e} but got {r}"

        pargs(["-o"], 1, {
            "proxy_username": "username1",
            "proxy_password": "password1",
            "proxy_host": "host1",
            "proxy_port": 2222,
        }, ["ssh"])
        pargs(["-proxycmd"], 1, {
            "proxy_username": "username1",
            "proxy_password": "password1",
            "proxy_host": "host1",
            "proxy_port": 2222,
        }, ["plink"])


class TestAudioOption(unittest.TestCase):

    def test_audio_sink_option(self):
        options, _args = parse_cmdline(["xpra", "attach", "--audio-sink=pulsesink:device-name"])
        self.assertEqual(options.audio_sink, "pulsesink:device-name")

    def test_audio_sink_default(self):
        self.assertEqual(get_defaults()["audio-sink"], "auto")

    def test_no_returns_disabled(self):
        self.assertEqual(audio_option("no"), "disabled")

    def test_yes_returns_on(self):
        self.assertEqual(audio_option("yes"), "on")

    def test_false_returns_off(self):
        self.assertEqual(audio_option("false"), "off")

    def test_disabled_returns_disabled(self):
        self.assertEqual(audio_option("disabled"), "disabled")

    def test_on_returns_on(self):
        self.assertEqual(audio_option("on"), "on")


class TestParseEnv(unittest.TestCase):

    def test_basic(self):
        result = parse_env(["FOO=bar", "BAZ=qux"])
        self.assertEqual(result["FOO"], "bar")
        self.assertEqual(result["BAZ"], "qux")

    def test_comment_skipped(self):
        result = parse_env(["#COMMENTED=out", "REAL=value"])
        self.assertNotIn("COMMENTED", result)
        self.assertEqual(result["REAL"], "value")

    def test_missing_equals_skipped(self):
        result = parse_env(["NOEQUALS"])
        self.assertEqual(result, {})

    def test_multiple_equals_splits_on_first(self):
        result = parse_env(["K=a=b=c"])
        self.assertEqual(result["K"], "a=b=c")

    def test_empty_value(self):
        result = parse_env(["EMPTY="])
        self.assertEqual(result["EMPTY"], "")


class TestParseURL(unittest.TestCase):

    def test_encryption_options(self):
        key = os.urandom(32).hex()
        for scheme in ("xpra+tcp", "xpra", "xpraws", "ws"):
            address, opts = parse_URL(f"{scheme}://user:password@host:10000/?quality=75&keydata={key}")
            self.assertEqual(opts["quality"], 75)
            self.assertIn(f"?encryption=AES&keydata={key}", address)
            self.assertTrue(address.startswith(("tcp://", "ws://")))
        for query in ("encryption=", "encryption=no", "encryption=AES-GCM", "keydata=weak",
                      f"encryption=no&keydata={key}", f"keydata={key}&keydata={key}",
                      "keyfile=./key.txt", "encryption-keyfile=./key.txt", "padding=16"):
            with self.subTest(query=query), self.assertRaises(InitException):
                parse_URL(f"tcp://host:10000/?{query}")
        with self.assertRaises(InitException):
            parse_URL(f"tcp://host:10000/?keydata={key}", "strict")
        for scheme in ("ssh", "quic", "rfb"):
            with self.assertRaises(InitException):
                parse_URL(f"{scheme}://host:10000/?keydata={key}")

    def test_encryption_link_reaches_connection(self):
        key = os.urandom(32).hex()
        for scheme in ("xpra", "xpra+tcp", "xpraws"):
            opts, args = parse_cmdline(["xpra", "attach", f"{scheme}://user:password@host:10000/10?keydata={key}"])
            desc = parse_display_name(opts, args[1])
            self.assertEqual(desc["type"], "ws" if scheme == "xpraws" else "tcp")
            self.assertEqual((desc["encryption"], desc["keydata"], desc["display"]), ("AES", key, "10"))
            self.assertNotIn(key, desc["display_name"])
            opts, args = parse_cmdline(["xpra", "attach", f"{scheme}://user:password@host:10000/?encryption=AES"])
            desc = parse_display_name(opts, args[1])
            self.assertEqual(desc["password"], "password")
            self.assertNotIn("keydata", desc)
        with self.assertRaises(InitException):
            parse_cmdline(["xpra", "attach", f"xpra://host:10000/?keydata={key}", "--attach-urls=strict"])
        with patch.dict(os.environ, {"XPRA_PARSING_STRICT": "1"}), self.assertRaises(InitException):
            parse_display_name(_make_opts(), f"tcp://host:10000/?keydata={key}")

    def test_tcp_with_params(self):
        address, opts = parse_URL("tcp://host:10000/?compression_level=1")
        self.assertIn("host:10000", address)
        # compression_level is typed as int in OPTION_TYPES
        self.assertEqual(opts.get("compression_level"), 1)

    def test_no_params(self):
        address, opts = parse_URL("tcp://host:10000/")
        self.assertEqual(opts, {})
        self.assertIn("host:10000", address)

    def test_xpra_prefix_stripped(self):
        address, opts = parse_URL("xpra+tcp://host:10000/")
        self.assertIn("host:10000", address)

    def test_path_included(self):
        address, opts = parse_URL("socket:///tmp/mysocket")
        self.assertIn("/tmp/mysocket", address)

    def test_unsafe_option_ignored(self):
        address, opts = parse_URL("tcp://host:10000/?start=xterm")
        self.assertEqual(opts, {})
        self.assertIn("host:10000", address)

    def test_strict_ignores_all_options(self):
        address, opts = parse_URL("tcp://host:10000/?compression_level=1", "strict")
        self.assertEqual(opts, {})
        self.assertIn("host:10000", address)

    def test_urls_disabled(self):
        with self.assertRaises(InitException):
            parse_URL("tcp://host:10000/", "no")

    def test_invalid_attach_urls_value(self):
        with self.assertRaises(InitException):
            parse_URL("tcp://host:10000/", "maybe")


class TestParseCmdline(unittest.TestCase):

    def test_dbus_keep(self):
        opts, _args = parse_cmdline(["xpra", "start", "--dbus=keep"])
        self.assertEqual(opts.dbus, "keep")

    def test_dbus_legacy_bool(self):
        opts, _args = parse_cmdline(["xpra", "start", "--no-dbus"])
        self.assertEqual(opts.dbus, "no")


class TestSepPos(unittest.TestCase):

    def test_colon_only(self):
        self.assertEqual(_sep_pos("host:10"), 4)

    def test_slash_only(self):
        self.assertEqual(_sep_pos("path/to"), 4)

    def test_colon_before_slash(self):
        self.assertEqual(_sep_pos("host:10/path"), 4)

    def test_slash_before_colon(self):
        self.assertEqual(_sep_pos("path/host:10"), 4)

    def test_neither(self):
        self.assertEqual(_sep_pos("hostname"), -1)


class TestNormalizeDisplayName(unittest.TestCase):

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            normalize_display_name("")

    def test_at_prefix_returned_as_is(self):
        result = normalize_display_name("@mysocket")
        self.assertEqual(result, "@mysocket")

    @unittest.skipUnless(POSIX and not OSX, "POSIX only")
    def test_absolute_path_gets_socket_scheme(self):
        result = normalize_display_name("/tmp/xpra.sock")
        self.assertEqual(result, "socket:///tmp/xpra.sock")

    def test_display_number_gets_colon(self):
        if POSIX:
            result = normalize_display_name("10")
            self.assertEqual(result, ":10")
            # with a screen number:
            self.assertEqual(normalize_display_name("10.0"), ":10.0")

    @unittest.skipUnless(POSIX, "POSIX only")
    def test_session_name_starting_with_digit(self):
        # only fully numeric names are display numbers,
        # anything else must be left alone so that it can be looked up
        # as a session name - see `find_session_by_name`:
        for name in ("2nd", "2nd session", "10ok"):
            self.assertEqual(normalize_display_name(name), name)

    def test_url_passthrough(self):
        result = normalize_display_name("tcp://host:10000/")
        self.assertIn("host:10000", result)


def _make_opts():
    """Return a minimal opts struct for parse_display_name."""
    from xpra.scripts.parsing import make_defaults_struct
    return make_defaults_struct()


@unittest.skipIf(WIN32, "not supported on Windows")
class TestParseDisplayNameSocket(unittest.TestCase):

    def test_abstract_socket(self):
        if WIN32:
            return
        opts = _make_opts()
        desc = parse_display_name(opts, "@mysocket")
        self.assertEqual(desc["type"], "socket")
        self.assertTrue(desc["local"])
        self.assertIn("socket_path", desc)


class TestParseDisplayNameSsh(unittest.TestCase):

    def test_ssh_without_display(self):
        opts = _make_opts()
        desc = parse_display_name(opts, "ssh://somehost")
        self.assertEqual(desc["type"], "ssh")
        self.assertEqual(desc["host"], "somehost")
        # no display specified → no "display" key in desc
        self.assertFalse(desc.get("display"))

    def test_ssh_with_display(self):
        opts = _make_opts()
        desc = parse_display_name(opts, "ssh://somehost/10")
        self.assertEqual(desc["type"], "ssh")
        self.assertEqual(desc["host"], "somehost")
        self.assertEqual(desc.get("display"), "10")
        self.assertIn("10", desc.get("display_as_args", []))


@unittest.skipUnless(POSIX and not OSX, "vsock only available on Linux")
class TestParseDisplayNameVsock(unittest.TestCase):

    def _mock_vsock(self):
        vsock_mod = MagicMock()
        vsock_mod.PORT_ANY = 0xFFFFFFFF
        vsock_mod.CID_ANY = 0xFFFFFFFF
        vsock_mod.STR_TO_CID = {"HOST": 2, "HYPERVISOR": 0}
        return vsock_mod

    def test_vsock_numeric(self):
        vsock_mod = self._mock_vsock()
        with patch.dict(sys.modules, {"xpra.net.vsock.vsock": vsock_mod}):
            opts = _make_opts()
            desc = parse_display_name(opts, "vsock://3:5000/")
        self.assertEqual(desc["type"], "vsock")
        cid, port = desc["vsock"]
        self.assertEqual(cid, 3)
        self.assertEqual(port, 5000)

    def test_vsock_any_port(self):
        vsock_mod = self._mock_vsock()
        with patch.dict(sys.modules, {"xpra.net.vsock.vsock": vsock_mod}):
            opts = _make_opts()
            desc = parse_display_name(opts, "vsock://3")
        self.assertEqual(desc["type"], "vsock")
        _cid, port = desc["vsock"]
        self.assertEqual(port, vsock_mod.PORT_ANY)


@unittest.skipUnless(not WIN32, "not on Windows")
class TestParseDisplayNameHyperV(unittest.TestCase):

    def _mock_hyperv(self):
        # provide the HV_GUID_* attributes on the real socket module
        import socket as _socket
        patches = {}
        for attr in ("HV_GUID_ZERO", "HV_GUID_BROADCAST", "HV_GUID_CHILDREN",
                     "HV_GUID_LOOPBACK", "HV_GUID_PARENT"):
            if not hasattr(_socket, attr):
                patches[attr] = f"00000000-0000-0000-0000-{attr[-6:].lower():0>12}"
        return patches

    def test_hyperv_loopback(self):
        import socket as _socket
        socket_patches = self._mock_hyperv()
        common_mock = MagicMock()
        common_mock.verify_hyperv_available = MagicMock()
        with patch.dict(sys.modules, {"xpra.net.common": common_mock}):
            with patch.multiple(_socket, **socket_patches, create=True):
                opts = _make_opts()
                desc = parse_display_name(opts, "hyperv://loopback:20000/")
        self.assertEqual(desc["type"], "hyperv")
        vmid, service = desc["hyperv"]
        self.assertIsNotNone(vmid)
        self.assertIsNotNone(service)


class TestParseCmdlineMinimal(unittest.TestCase):

    def test_minimal_flag_sets_defaults(self):
        options, args = parse_cmdline(["xpra", "attach", "--minimal", "tcp://host:10000/"])
        # minimal mode disables features; some are stored as bool, others as "no"/"off" string
        from xpra.util.parsing import FALSE_OPTIONS

        def is_disabled(v):
            return not v or str(v).lower() in FALSE_OPTIONS
        self.assertTrue(is_disabled(options.audio))
        self.assertTrue(is_disabled(options.video))
        self.assertTrue(is_disabled(options.mmap))
        self.assertTrue(is_disabled(options.clipboard))
        self.assertTrue(is_disabled(options.opengl))

    def test_minimal_preserves_explicit_overrides(self):
        # explicit value on cmdline should survive the second parse pass
        options, args = parse_cmdline(["xpra", "attach", "--minimal", "--opengl=yes", "tcp://host:10000/"])
        self.assertEqual(options.opengl, "yes")


def main():
    unittest.main()


if __name__ == '__main__':
    main()
