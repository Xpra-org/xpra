#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import shutil
import tempfile
import unittest

from unittest.mock import patch

from xpra.scripts.config import (
    read_xpra_conf, get_xpra_defaults_dirs, fixup_keyboard, fixup_options, dict_to_config, dict_to_validated_config, get_defaults,
)
from xpra.util.parsing import FALSE_OPTIONS, TRUE_OPTIONS


class ConfigReprTest(unittest.TestCase):

    def test_repr_hides_the_passwords(self):
        values = {
            "password": "S3cret",
            "ssl-key-password": "KeyS3cret",
            "register": ["tcp://bob:S3cret@host/", "tcp://host/"],
        }
        options = dict_to_config(values)
        with patch.dict(os.environ):
            os.environ.pop("XPRA_OBSCURE_PASSWORDS", None)
            text = repr(options)
        self.assertNotIn("S3cret", text)
        self.assertIn("'password': '******'", text)
        self.assertIn("'ssl_key_password': '*********'", text)
        self.assertIn("['tcp://bob:***@host/', 'tcp://host/']", text)
        self.assertEqual((options.password, options.ssl_key_password, options.register), tuple(values.values()))
        self.assertEqual(repr(dict_to_config({"password": "", "register": []})), "XpraConfig({'password': '', 'register': []})")

    def test_repr_redacts_registration_uri_with_password_obscuring_disabled(self):
        options = dict_to_config({"password": "S3cret", "register": ["tcp://bob:URIS3cret@host/?token=V4lue"]})
        with patch.dict(os.environ, {"XPRA_OBSCURE_PASSWORDS": "0"}):
            text = repr(options)
        self.assertIn("'password': 'S3cret'", text)
        self.assertIn("['tcp://bob:***@host/?..']", text)
        self.assertNotIn("URIS3cret", text)
        self.assertNotIn("V4lue", text)


class DefaultEnvironmentTest(unittest.TestCase):

    def test_environment_defaults(self):
        env = ["XPRA_TEST_ENV=1"]
        start_env = ["XPRA_TEST_START_ENV=1"]
        with patch("xpra.scripts.config.GLOBAL_DEFAULTS", None), \
             patch("xpra.scripts.config.get_default_env", return_value=env), \
             patch("xpra.scripts.config.get_default_start_env", return_value=start_env):
            defaults = get_defaults()
        self.assertEqual(defaults["env"], env)
        self.assertEqual(defaults["start-env"], start_env)


class UnexpandTest(unittest.TestCase):

    def test_unexpand_matches_directory_boundaries(self):
        from xpra.scripts import config as defaults
        expected = {
            "/run/user/1000": "$XDG_RUNTIME_DIR/",
            "/run/user/1000/xpra/clients": "$XDG_RUNTIME_DIR/xpra/clients",
            "/run/user/10001/xpra": "/run/user/10001/xpra",
            "/home/alice": "~/",
            "/home/alice/.xpra": "~/.xpra",
            "/home/alice2/.xpra": "/home/alice2/.xpra",
        }
        for suffix in ("", "/"):
            with patch.object(defaults, "POSIX", True), \
                 patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/run/user/1000" + suffix, "HOME": "/home/alice" + suffix}):
                for path, shortened in expected.items():
                    with self.subTest(path=path, suffix=suffix):
                        self.assertEqual(defaults.unexpand(path), shortened)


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
             patch("xpra.scripts.config.GLOBAL_DEFAULTS", None):
            with open(os.path.join(directory, "xpra.conf"), "w", encoding="utf8") as config:
                config.write("landlock = STRICT\n")
            options = dict_to_validated_config(read_xpra_conf(directory))
            fixup_options(options)
            self.assertEqual(options.landlock, "strict")


class ReadConfTest(unittest.TestCase):

    def test_default_directories_of_the_current_user(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("xpra.platform.paths.get_default_conf_dirs", return_value=[directory]), \
                 patch("xpra.platform.paths.get_system_conf_dirs", return_value=[]), \
                 patch("xpra.platform.paths.get_user_conf_dirs", return_value=[]):
                self.assertEqual(get_xpra_defaults_dirs(), [directory])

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
