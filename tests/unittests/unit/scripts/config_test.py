#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import shutil
import tempfile
import unittest
import stat
from types import SimpleNamespace

from unittest.mock import patch

from xpra.config import InitException
from xpra.config.io import read_xpra_conf
from xpra.config.fixup import fixup_keyboard, fixup_options
from xpra.config.defaults import dict_to_validated_config, get_defaults, get_default_start_env
from xpra.config.vfb import detect_xvfb_command, detect_xdummy_command
from xpra.util.parsing import FALSE_OPTIONS, TRUE_OPTIONS


class LandlockConfigTest(unittest.TestCase):

    def test_environment_is_ignored(self):
        with patch.dict(os.environ, {"XPRA_LANDLOCK": "strict"}):
            self.assertEqual(get_defaults()["landlock"], "no")

    def test_configuration_aliases(self):
        for values, expected in ((FALSE_OPTIONS, "no"), (TRUE_OPTIONS, "default"),
                                 (("default",), "default"), (("strict",), "strict")):
            for value in values:
                with self.subTest(value=value):
                    options = dict_to_validated_config({"landlock": str(value).upper()})
                    fixup_options(options)
                    self.assertEqual(options.landlock, expected)

    def test_configuration_file(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch("xpra.config.defaults.GLOBAL_DEFAULTS", None):
            with open(os.path.join(directory, "xpra.conf"), "w", encoding="utf8") as config:
                config.write("landlock = STRICT\n")
            options = dict_to_validated_config(read_xpra_conf(directory))
            fixup_options(options)
            self.assertEqual(options.landlock, "strict")


class RemovedOptionsTest(unittest.TestCase):

    def test_encryption(self):
        for option in ("encryption", "encryption-keyfile", "tcp-encryption", "tcp-encryption-keyfile"):
            for value in ("AES", "./key.txt", "no", ["AES", "AES-CBC"]):
                with self.assertRaises(InitException) as cm:
                    dict_to_validated_config({option: value})
                self.assertIn(repr(option), str(cm.exception))
                self.assertIn("--bind-tcp", str(cm.exception))
            # blank values did not enable anything:
            options = dict_to_validated_config({option: ""})
            self.assertFalse(hasattr(options, option.replace("-", "_")))
        # the launcher's session files describe a single connection:
        options = dict_to_validated_config({"encryption": "AES"}, extras_types={"encryption": str})
        self.assertEqual(options.encryption, "AES")

    def test_configuration_file(self):
        with tempfile.TemporaryDirectory() as directory:
            with open(os.path.join(directory, "xpra.conf"), "w", encoding="utf8") as config:
                config.write("tcp-encryption = AES\n")
            with self.assertRaises(InitException):
                dict_to_validated_config(read_xpra_conf(directory))


class VFBParametersTest(unittest.TestCase):

    def test_rhel_weston_parameters(self):
        with patch("xpra.config.vfb.WIN32", False), patch("xpra.config.vfb.OSX", False), \
             patch("xpra.config.vfb.POSIX", True), patch("xpra.config.vfb.sys.platform", "linux"), \
             patch("xpra.config.vfb.is_DEB", return_value=False), \
             patch("xpra.config.vfb.can_use_fakescreenfps", return_value=True), \
             patch("xpra.util.system.get_distribution_version_id", return_value="10"), \
             patch("xpra.util.system.is_distribution_variant", return_value=True):
            command = detect_xvfb_command(depth=8, dpi=144, fps=30)
        self.assertEqual(command[0], "/usr/libexec/xpra/xpra_weston_xvfb")
        self.assertNotIn("Composite", command)
        self.assertEqual(command[command.index("-dpi") + 1], "144x144")
        self.assertEqual(command[command.index("-fakescreenfps") + 1], "30")

    def test_unreadable_xorg_fallback_depth(self):
        with patch("xpra.config.vfb.POSIX", True), patch("xpra.config.vfb.OSX", False), \
             patch("xpra.config.vfb.get_xorg_bin", return_value="/test/Xorg"), \
             patch("xpra.config.vfb.os.stat", return_value=SimpleNamespace(st_mode=stat.S_ISUID)):
            command = detect_xdummy_command(depth=8, dpi=144, fps=30)
        self.assertEqual(command[0], "Xvfb")
        self.assertEqual(command[command.index("-screen") + 2], "8192x4096x8")


class StartEnvironmentTest(unittest.TestCase):

    def test_settings_are_separate_from_comments(self):
        from xpra.scripts.parsing import parse_env
        with patch("xpra.config.defaults.WIN32", False), patch("xpra.config.defaults.OSX", False):
            environment = parse_env(get_default_start_env())
        self.assertEqual(environment.get("QT_AUTO_SCREEN_SET_FACTOR"), "0")
        self.assertEqual(environment.get("GTK_OVERLAY_SCROLLING"), "0")


class ReadConfTest(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="xpra-conf-test")
        self.conf_d = os.path.join(self.tmpdir, "conf.d")
        os.mkdir(self.conf_d)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def write(self, filename: str, contents: str) -> None:
        with open(os.path.join(self.tmpdir, filename), "w", encoding="utf8") as f:
            f.write(contents)

    def test_conf_d_order(self):
        # the numeric prefix decides which value wins,
        # no matter what order the directory happens to be read in:
        self.write("xpra.conf", "mode = seamless\n")
        for filename in ("55_server_x11.conf", "05_features.conf", "90_configure_tool.conf", "12_network.conf"):
            self.write(os.path.join("conf.d", filename), f"xvfb = {filename}\nmode = {filename}\n")
        conf = read_xpra_conf(self.tmpdir)
        self.assertEqual(conf.get("xvfb"), "90_configure_tool.conf")
        # `xpra.conf` is applied last, so it overrides the `conf.d` files:
        self.assertEqual(conf.get("mode"), "seamless")

    def test_missing_dir(self):
        self.assertEqual(read_xpra_conf(os.path.join(self.tmpdir, "does-not-exist")), {})


class FixupKeyboardTest(unittest.TestCase):

    @staticmethod
    def fixup(layouts, variants):
        class Options:
            keyboard_backend = "auto"
            keyboard_raw = "no"
        options = Options()
        options.keyboard_layouts = layouts
        options.keyboard_variants = variants
        fixup_keyboard(options)
        return options.keyboard_layouts, options.keyboard_variants

    def test_csv(self):
        # `str` is also a `Sequence`, so this used to be split into characters:
        self.assertEqual(self.fixup("fr,us", "oss,"), (["fr", "us"], ["oss", ""]))

    def test_single_value(self):
        self.assertEqual(self.fixup("fr", ""), (["fr"], []))

    def test_list_is_kept(self):
        self.assertEqual(self.fixup(["fr", "us"], []), (["fr", "us"], []))

    def test_duplicates_and_whitespace(self):
        self.assertEqual(self.fixup(" fr , us , fr ", "")[0], ["fr", "us"])


def main():
    unittest.main()


if __name__ == "__main__":
    main()
