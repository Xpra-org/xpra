#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest
from unittest.mock import patch

from xpra.clipboard import targets as targets_module
from xpra.config import InitException
from xpra.clipboard.core import PREFERRED_TARGETS
from xpra.clipboard.targets import (
    EAGER_TARGETS,
    HTML_TARGETS,
    IMAGE_TARGETS,
    PLAIN_TEXT_TARGETS,
    RTF_TARGETS,
    TEXT_TARGETS,
    URI_TARGETS,
    UTF8_TEXT_FALLBACK_TARGETS,
    _filter_targets,
    choose_eager_targets,
    is_allowed,
    parse_allowed_targets,
    set_allowed_targets,
    is_utf8_target,
    must_discard,
    must_discard_extra,
)


class TestClipboardTargets(unittest.TestCase):

    def test_filter_keeps_valid(self):
        result = _filter_targets(["UTF8_STRING", "text/plain"])
        assert "UTF8_STRING" in result
        assert "text/plain" in result

    def test_filter_removes_discard(self):
        # "NeXTstep" matches ^NeXT pattern
        result = _filter_targets(["UTF8_STRING", "NeXTstep", "text/plain"])
        assert "NeXTstep" not in result
        assert "UTF8_STRING" in result

    def test_filter_removes_extra(self):
        # SAVE_TARGETS matches ^SAVE_TARGETS$ extra discard pattern
        result = _filter_targets(["UTF8_STRING", "SAVE_TARGETS"])
        assert "SAVE_TARGETS" not in result

    def test_must_discard(self):
        assert must_discard("NeXTstep")
        assert not must_discard("UTF8_STRING")

    def test_must_discard_serialized(self):
        for target in (
            "application/x-java-serialized-object; class=java.lang.String",
            "application/x-java-jvm-local-objectref; class=javax.swing.JComponent",
            "application/x-java-remote-object",
            "JAVA_DATAFLAVOR:application/x-java-jvm-local-objectref; class=java.lang.Object",
            "WindowsForms10PersistentObject",
            "System.Drawing.Bitmap",
            "Embed Source",
            "Object Descriptor",
            "application/x-qabstractitemmodeldatalist",
            "application/x-python-pickle",
            "application/vnd.php.serialized",
            "application/x-ruby-marshal",
        ):
            assert must_discard(target), f"{target!r} should be discarded"
        for target in ("text/plain", "text/html", "image/png", "text/uri-list"):
            assert not must_discard(target), f"{target!r} should not be discarded"

    def test_allowlist(self):
        for target in (
            "TARGETS", "TIMESTAMP", "UTF8_STRING", "STRING", "TEXT", "CF_UNICODETEXT",
            "text/plain;charset=utf-8", "text/x-moz-url", "TEXT/CALENDAR",
            "image/svg+xml", "image/x-xcf", "text/rtf", "application/rtf", "application/pdf",
            "application/x-moz-nativehtml",
        ):
            assert is_allowed(target), f"{target!r} should be allowed"
            assert not must_discard(target), f"{target!r} should not be discarded"
        for target in (
            "Native Text", "chromium/x-web-custom-data", "application/x-openoffice-embed-source-xml",
            "application/octet-stream", "GTK_TEXT_BUFFER_CONTENTS", "x-text/plain", "mytext/plain",
        ):
            assert not is_allowed(target), f"{target!r} should not be allowed"
            assert must_discard(target), f"{target!r} should be discarded"
        assert _filter_targets(["UTF8_STRING", "chromium/x-web-custom-data", "image/png"]) == ("UTF8_STRING", "image/png")

    def test_parse_allowed_targets(self):
        def allowed(value: str, target: str) -> bool:
            names, patterns = parse_allowed_targets(value)
            return target in names or any(x.fullmatch(target) for x in patterns)
        for value in ("", "safe", " SAFE ", "text/plain"):
            assert allowed(value, "TARGETS")
            assert not allowed(value, "chromium/x-web-custom-data")
        assert allowed("safe", "UTF8_STRING")
        assert allowed("safe", "image/x-xcf")
        # patterns must match the whole name, ignoring case:
        assert allowed("text/plain", "TEXT/PLAIN")
        assert not allowed("text/plain", "text/plainx")
        assert not allowed("text/plain", "UTF8_STRING")
        # extending the default list:
        extended = "safe,chromium/x-web-custom-data,application/x-openoffice-.*"
        assert allowed(extended, "UTF8_STRING")
        assert allowed(extended, "chromium/x-web-custom-data")
        assert allowed(extended, "application/x-openoffice-embed-source-xml")
        assert not allowed(extended, "application/x-qt-image")
        assert allowed("all", "application/x-anything")
        with self.assertRaises(ValueError):
            parse_allowed_targets("safe,(invalid")

    def test_allowed_target_groups(self):
        def allowed(value: str, target: str) -> bool:
            names, patterns = parse_allowed_targets(value)
            return target in names or any(x.fullmatch(target) for x in patterns)
        # a single group:
        for target in ("TARGETS", "UTF8_STRING", "text/plain", "text/html", "text/x-moz-url", "CF_UNICODETEXT"):
            assert allowed("text", target), f"{target!r} should be allowed by 'text'"
        for target in ("text/uri-list", "text/rtf", "image/png", "application/pdf", "image/x-xcf"):
            assert not allowed("text", target), f"{target!r} should not be allowed by 'text'"
        assert allowed("text,image", "image/x-xcf")
        assert allowed("uri", "text/uri-list") and not allowed("uri", "UTF8_STRING")
        # removing a group, in any order, with or without `safe`:
        for value in ("safe,no-image", "no-image,safe", "no-image", "NO-IMAGE"):
            for target in ("UTF8_STRING", "text/plain", "text/uri-list", "text/rtf", "application/pdf", "TARGETS"):
                assert allowed(value, target), f"{target!r} should be allowed by {value!r}"
            for target in ("image/png", "image/x-xcf", "IMAGE/PNG"):
                assert not allowed(value, target), f"{target!r} should not be allowed by {value!r}"
        # exclusions also apply to `all` and to regular expressions:
        assert not allowed("all,no-image", "image/png")
        assert allowed("all,no-image", "application/x-anything")
        assert not allowed("image/.*,no-image", "image/png")
        assert not allowed("safe,no-uri,no-rtf", "text/uri-list")
        assert not allowed("safe,no-uri,no-rtf", "text/rtf")
        assert allowed("safe,no-uri,no-rtf", "text/plain")
        # the required targets cannot be removed:
        assert allowed("no-text,no-uri,no-rtf,no-pdf,no-image", "TARGETS")
        assert not allowed("no-text,no-uri,no-rtf,no-pdf,no-image", "UTF8_STRING")
        # `safe` is the same as all the groups:
        assert parse_allowed_targets("safe") == parse_allowed_targets("text,uri,rtf,pdf,image")
        with self.assertRaises(ValueError):
            parse_allowed_targets("safe,no-foo")
        # inline global flags are rejected once wrapped by the exclusion prefix:
        with self.assertRaises(InitException):
            parse_allowed_targets("safe,no-image,(?i)application/x-foo")

    def test_set_allowed_targets(self):
        try:
            set_allowed_targets("safe,chromium/.*")
            assert not must_discard("chromium/x-web-custom-data")
            assert not must_discard("UTF8_STRING")
            # the denylist still applies:
            set_allowed_targets("all")
            assert not must_discard("application/x-anything")
            assert must_discard("application/x-java-serialized-object")
            # invalid values fallback to the default:
            set_allowed_targets("all,(invalid")
            assert must_discard("application/x-anything")
            assert not must_discard("UTF8_STRING")
        finally:
            set_allowed_targets("safe")

    def test_warn_not_allowed(self):
        targets_module.warned_targets.clear()
        try:
            with patch.object(targets_module, "log") as log:
                warn = log.warn
                _filter_targets([
                    "UTF8_STRING", "TARGETS", "MULTIPLE", "SAVE_TARGETS", "COMPOUND_TEXT",
                    "application/x-java-serialized-object", "chromium/x-web-custom-data", "Native Text",
                ])
                # only the targets which the option could enable are reported:
                messages = " ".join(str(call.args) for call in warn.call_args_list)
                assert "chromium/x-web-custom-data" in messages
                assert "Native Text" in messages
                for target in ("UTF8_STRING", "MULTIPLE", "SAVE_TARGETS", "COMPOUND_TEXT", "java"):
                    assert target not in messages, f"{target!r} should not be reported"
                # only once:
                warn.reset_mock()
                _filter_targets(["chromium/x-web-custom-data", "Native Text"])
                warn.assert_not_called()
                # bounded:
                _filter_targets(f"application/x-custom-{i}" for i in range(1000))
                assert len(targets_module.warned_targets) == targets_module.MAX_WARNED_TARGETS
                warn.reset_mock()
                _filter_targets(["application/x-one-more"])
                warn.assert_not_called()
        finally:
            targets_module.warned_targets.clear()

    def test_must_discard_extra(self):
        assert must_discard_extra("SAVE_TARGETS")
        assert not must_discard_extra("UTF8_STRING")

    def test_filter_empty(self):
        assert _filter_targets([]) == ()

    def test_filter_bytes_targets(self):
        # targets may arrive as bytes
        result = _filter_targets([b"UTF8_STRING", b"text/plain"])
        assert len(result) == 2

    def test_target_groups(self):
        assert "UTF8_STRING" in PLAIN_TEXT_TARGETS
        assert "text/plain" in PLAIN_TEXT_TARGETS
        assert "text/html" in HTML_TARGETS
        assert "text/uri-list" in URI_TARGETS
        assert "text/html" in TEXT_TARGETS
        assert not set(PLAIN_TEXT_TARGETS) & set(HTML_TARGETS)
        assert not set(PLAIN_TEXT_TARGETS) & set(URI_TARGETS)

    def test_text_aliases(self):
        for target in (
            "text/plain;charset=utf-8",
            "text/plain;charset=UTF-8",
            "text/plain;charset=utf8",
            "text/plain;charset=UTF8",
            "text/plain; charset=utf-8",
            "text/plain; charset=UTF-8",
        ):
            assert target in PLAIN_TEXT_TARGETS
            assert is_utf8_target(target)
        for target in (
            "text/html;charset=utf-8",
            "text/html;charset=UTF-8",
            "text/html; charset=utf-8",
            "text/html; charset=UTF-8",
        ):
            assert target in HTML_TARGETS
            assert target in TEXT_TARGETS
            assert is_utf8_target(target)
        assert not is_utf8_target("TEXT")
        assert not is_utf8_target("STRING")
        assert not is_utf8_target("text/plain")

    def test_utf8_text_fallback_targets(self):
        expected = {
            "text/csv",
            "text/tab-separated-values",
            "text/markdown",
        }
        assert expected == set(UTF8_TEXT_FALLBACK_TARGETS)
        for target in expected:
            assert target in TEXT_TARGETS
            assert target in PLAIN_TEXT_TARGETS
            assert is_utf8_target(target)

    def test_choose_eager_targets(self):
        targets = ("custom", "text/html", "UTF8_STRING", "text/uri-list", "UTF8_STRING")
        assert choose_eager_targets(targets) == ("UTF8_STRING", "text/html", "text/uri-list")
        assert choose_eager_targets(targets, ("text/html", "custom")) == ("text/html",)
        # an allowed target which is not in EAGER_TARGETS:
        assert choose_eager_targets(("text/x-moz-url",), ("text/x-moz-url",)) == ("text/x-moz-url",)
        # but not one the allowlist excludes:
        assert choose_eager_targets(("custom",), ("custom",)) == ()
        aliases = ("text/plain;charset=UTF-8", "text/html; charset=utf-8")
        assert choose_eager_targets(aliases) == aliases
        assert choose_eager_targets(UTF8_TEXT_FALLBACK_TARGETS) == UTF8_TEXT_FALLBACK_TARGETS
        # targets excluded by the allowlist are never chosen:
        try:
            set_allowed_targets("text")
            assert choose_eager_targets(("image/png", "UTF8_STRING")) == ("UTF8_STRING",)
            assert choose_eager_targets(("image/png", "application/pdf")) == ()
        finally:
            set_allowed_targets("safe")

    def test_rtf_negotiation(self):
        assert "text/rtf" in RTF_TARGETS
        assert "application/rtf" in RTF_TARGETS
        for target in RTF_TARGETS:
            assert target in EAGER_TARGETS
            assert target in PREFERRED_TARGETS
        assert "image/tiff" not in EAGER_TARGETS
        assert "image/tiff" not in PREFERRED_TARGETS

    def test_additional_image_targets(self):
        for target in ("image/webp", "image/bmp"):
            assert target in IMAGE_TARGETS
            assert target in EAGER_TARGETS
        assert "image/tiff" in IMAGE_TARGETS
        assert "image/tiff" not in EAGER_TARGETS


def main():
    unittest.main()


if __name__ == '__main__':
    main()
