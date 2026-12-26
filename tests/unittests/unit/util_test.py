#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2011 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import unittest

from xpra.util.objects import AtomicInteger, MutableInteger, typedict
from xpra.util.screen import log_screen_sizes, MonitorLayout, combine_monitor_layouts, monitors_bounding_box
from xpra.util.str_fn import (
    std, alnum, nonl, pver,
    single_line, clean_text, truncate,
    obsc, redact_uri, csv, is_valid_hostname,
    ellipsize, repr_ellipsized, Ellipsizer,
    decode_str, nicestr,
    sort_human, sorted_nicely,
    parse_function_call,
    print_nested_dict,
)


class TestIntegerClasses(unittest.TestCase):

    def _test_IntegerClass(self, IntegerClass):
        a = IntegerClass()
        a.increase()
        a.decrease()
        self.assertEqual(int(a), 0)
        a.increase(10)
        self.assertEqual(int(a.get()), 10)
        a.decrease()        #9
        self.assertLess(int(a), 10)
        a.decrease(19)
        self.assertGreaterEqual(int(a), -10)
        self.assertEqual(int(IntegerClass(int(str(a)))), -10)

    def test_AtomicInteger(self):
        self._test_IntegerClass(AtomicInteger)

    def test_AtomicInteger_threading(self):
        a = AtomicInteger()
        N = 5000

        def increase():
            for _ in range(N):
                a.increase()

        def decrease():
            for _ in range(N):
                a.decrease()
        T = 20
        from threading import Thread
        threads = []
        for i in range(T):
            if i % 2 == 0:
                target = increase
            else:
                target = decrease
            t = Thread(target=target, name=str(target))
            t.daemon = True
            threads.append(t)
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def test_MutableInteger(self):
        self._test_IntegerClass(MutableInteger)


class TestMonitorLayout(unittest.TestCase):

    def test_monitor_coordinates(self):
        monitors = {
            0: {"geometry": (-1920, 0, 1920, 1080), "name": "left"},
            1: {"geometry": (0, -1200, 2560, 1200), "name": "primary"},
            2: {"geometry": (0, 0, 1280, 1024), "name": "lower"},
        }
        layout = MonitorLayout(monitors)
        self.assertTrue(layout)
        self.assertEqual((layout.min_x, layout.min_y), (-1920, -1200))
        self.assertEqual(layout.relative_position(-1820, 50), (0, 100, 50))
        self.assertEqual(layout.relative_position(100, -1100), (1, 100, 100))
        self.assertIsNone(layout.relative_position(4000, 4000))
        self.assertEqual(layout.normalized_position(-1820, 50), (100, 1250))
        self.assertEqual(layout.normalized_position(100, -1100), (2020, 100))
        self.assertEqual(layout.position(0, 100, 50, normalized=False), (-1820, 50))
        self.assertEqual(layout.position(0, 100, 50), (100, 1250))
        self.assertEqual(layout.position(1, 100, 100), (2020, 100))
        self.assertIsNone(layout.position(99, 0, 0))

        normalized = layout.normalized_monitors(monitors)
        self.assertEqual(normalized[0]["geometry"], (0, 1200, 1920, 1080))
        self.assertEqual(normalized[1]["geometry"], (1920, 0, 2560, 1200))
        self.assertEqual(normalized[2]["geometry"], (1920, 1200, 1280, 1024))
        self.assertEqual(monitors[0]["geometry"], (-1920, 0, 1920, 1080))

    def test_invalid_monitor_data(self):
        layout = MonitorLayout({
            "bad-index": {"geometry": (0, 0, 100, 100)},
            1: {"geometry": (0, 0, 0, 100)},
            2: {"geometry": (0, 0, 100)},
            3: None,
        })
        self.assertFalse(layout)
        self.assertIsNone(layout.relative_position(0, 0))


class TestCombinedMonitorLayouts(unittest.TestCase):

    SINGLE = {
        0: {"name": "left", "geometry": (0, 0, 1920, 1080), "workarea": (0, 24, 1920, 1056)},
    }
    DUAL = {
        0: {"name": "main", "geometry": (0, 0, 2560, 1440)},
        1: {"name": "side", "geometry": (2560, 0, 1280, 1024)},
    }

    def test_bounding_box(self):
        self.assertEqual(monitors_bounding_box(self.SINGLE), (1920, 1080))
        self.assertEqual(monitors_bounding_box(self.DUAL), (3840, 1440))
        self.assertEqual(monitors_bounding_box({}), (0, 0))

    def test_combine_horizontal(self):
        monitors, areas = combine_monitor_layouts([self.SINGLE, self.DUAL])
        self.assertEqual(areas, [(0, 0, 1920, 1080), (1920, 0, 3840, 1440)])
        # re-indexed from zero, so that they can be used as crtc indexes:
        self.assertEqual(sorted(monitors.keys()), [0, 1, 2])
        self.assertEqual(monitors[0]["geometry"], (0, 0, 1920, 1080))
        self.assertEqual(monitors[1]["geometry"], (1920, 0, 2560, 1440))
        self.assertEqual(monitors[2]["geometry"], (4480, 0, 1280, 1024))
        # the workarea is shifted with the geometry:
        self.assertEqual(monitors[0]["workarea"], (0, 24, 1920, 1056))
        self.assertEqual(monitors[2]["name"], "side")
        # the screen has to be big enough for all of them:
        self.assertEqual(monitors_bounding_box(monitors), (5760, 1440))
        # the inputs are left untouched:
        self.assertEqual(self.DUAL[0]["geometry"], (0, 0, 2560, 1440))

    def test_combine_vertical(self):
        monitors, areas = combine_monitor_layouts([self.SINGLE, self.DUAL], vertical=True)
        self.assertEqual(areas, [(0, 0, 1920, 1080), (0, 1080, 3840, 1440)])
        self.assertEqual(monitors[0]["geometry"], (0, 0, 1920, 1080))
        self.assertEqual(monitors[1]["geometry"], (0, 1080, 2560, 1440))
        self.assertEqual(monitors[2]["geometry"], (2560, 1080, 1280, 1024))

    def test_combine_negative_origin(self):
        # a client whose monitors are at negative coordinates is normalized first:
        offset = {
            0: {"geometry": (-1920, 0, 1920, 1080)},
            1: {"geometry": (0, -200, 2560, 1440)},
        }
        monitors, areas = combine_monitor_layouts([self.SINGLE, offset])
        self.assertEqual(areas, [(0, 0, 1920, 1080), (1920, 0, 4480, 1440)])
        self.assertEqual(monitors[1]["geometry"], (1920, 200, 1920, 1080))
        self.assertEqual(monitors[2]["geometry"], (3840, 0, 2560, 1440))

    def test_combine_empty(self):
        self.assertEqual(combine_monitor_layouts([]), ({}, []))
        # a peer with no usable monitors gets an empty area and contributes nothing:
        for empty in ({}, {0: {"geometry": (0, 0, 0, 100)}}, {0: None}):
            with self.subTest(empty=empty):
                monitors, areas = combine_monitor_layouts([empty, self.SINGLE])
                self.assertEqual(areas, [(0, 0, 0, 0), (0, 0, 1920, 1080)])
                self.assertEqual(len(monitors), 1)
                self.assertEqual(monitors[0]["geometry"], (0, 0, 1920, 1080))


class TestTypedict(unittest.TestCase):

    def test_typedict(self):
        d = typedict({
            b"bytekey" : b"bytevalue",
            "strkey" : "strvalue",
            "boolvalue" : True,
            "intpair" : (1, 2),
            "strtuple" : ["a", "b"],
        })
        #test all accessors:
        self.assertEqual(d.strget("strkey"), "strvalue")
        self.assertEqual(d.boolget("boolvalue"), True)
        self.assertEqual(d.intpair("intpair"), (1, 2))
        self.assertEqual(d.strtupleget("strtuple"), ("a", "b"))
        #intpair always returns a pair of ints (the default when missing or invalid):
        self.assertEqual(d.intpair("invalidkey"), (0, 0))
        self.assertEqual(d.intpair("invalidkey", (1, 2)), (1, 2))
        self.assertEqual(d.intpair("strkey", (3, 4)), (3, 4))
        #now test defaults:
        self.assertEqual(d.boolget("invalidkey"), False)
        self.assertEqual(d.boolget("invalidkey", False), False)
        self.assertEqual(d.boolget("invalidkey", True), True)
        self.assertEqual(d.intget("invalidkey"), 0)
        self.assertEqual(d.intget("invalidkey", 1), 1)
        self.assertEqual(d.strget("invalidkey"), "")

    def _test_values_type(self, d, getter, value_types, values_allowed=()):
        for k in d.keys():
            v = getter(k)
            self.assertIsNotNone(v, "expected value for %s key '%s'" % (type(k), k))
            self.assertIn(type(v), value_types)
            if values_allowed:
                self.assertIn(v, values_allowed, "unexpected value for %s" % k)

    def test_strget(self):
        d = typedict({"bytekey"    : b"bytevalue",
                      "unicodekey" : "unicodevalue"})
        self._test_values_type(d, d.strget, [str, ])

    def test_intget(self):
        d = typedict({
            "strvalue": "1",
            "unicodekey": 2,
            "float-coercion": 3.14,
        })
        self._test_values_type(d, d.intget, [int], [1, 2, 3])

    def test_numeric_list_conversion(self):
        original = ["1", b"2", 3]
        values = typedict({"items": original, "pair": ["4", "5"]})
        self.assertEqual(values.inttupleget("items"), (1, 2, 3))
        self.assertEqual(values.intpair("pair"), (4, 5))
        self.assertEqual(original, ["1", b"2", 3])
        # Conversion must validate later elements, too.
        invalid = typedict({"items": ["1", "invalid"]})
        self.assertEqual(invalid.inttupleget("items", (9,)), (9,))

    def test_boolget(self):
        d = typedict({"empty-string-is-false"          : b"",
                      "False boolean stays as it is"   : False,
                      "zero is False"                  : 0})
        self._test_values_type(d, d.boolget, [bool], [False])
        d = typedict({"non-empty-string-is-true"       : "hello",
                      "True boolean stays as it is"    : True,
                      "non-zero number is True"        : -1})
        self._test_values_type(d, d.boolget, [bool], [True])

    def test_dictget(self):
        d = typedict({"nested": {}})
        self._test_values_type(d, d.dictget, [dict])
        self.assertEqual(d.dictget("missing"), {})
        self.assertEqual(d.dictget("nested.missing"), {})
        self.assertIsNone(d.dictget("missing", default=None))
        self.assertEqual(d.dictget("missing", default={"default": True}), {"default": True})
        self.assertEqual(typedict({"not-a-dict": "value"}).dictget("not-a-dict"), {})
        self.assertIsNone(typedict({"not-a-dict": "value"}).dictget("not-a-dict", default=None))

    #def intpair(self, k, default_value=None):
    #def strtupleget(self, k, default_value=[]):
    #def inttupleget(self, k, default_value=[]):
    #def listget(self, k, default_value=[], item_type=None, max_items=None):


class TestModuleFunctions(unittest.TestCase):

    def test_log_screen_sizes(self):
        #whatever you throw at it, it should continue:
        log_screen_sizes(0, 0, None)
        log_screen_sizes(None, object(), ["invalid"])

    def test_pver(self):
        self.assertEqual(pver(""), "")
        self.assertEqual(pver("any string"), "any string")
        self.assertEqual(pver((1, 2, 3)), "1.2.3")

    def test_std(self):
        self.assertEqual(std(""), "")
        self.assertEqual(std("abcd"), "abcd")
        self.assertEqual(std("r1"), "r1")
        for invalid in ("*", "\n", "\r"):
            self.assertEqual(std(invalid), "")
            self.assertEqual(std("a"+invalid+"b"), "ab")

    def test_alnum(self):
        self.assertEqual(alnum("!\"$%^&*()_+{}:@~\\<>?/*-"), "")
        self.assertEqual(alnum("aBcD123"), "aBcD123")

    def test_nonl(self):
        self.assertEqual(nonl("\n\r"), "\\n\\r")
        self.assertEqual(nonl("A\nB\rC"), "A\\nB\\rC")

    def test_single_line(self):
        self.assertEqual(single_line("Mail\u202e\n(local)"), "Mail (local)")
        self.assertEqual(single_line("a\tb\r\nc\u2028d\x00\x1b[31m\u2066"), "a b  c d[31m")
        self.assertEqual(single_line("caf\u00e9 \U0001f468\u200d\U0001f469"), "caf\u00e9 \U0001f468\u200d\U0001f469")
        self.assertEqual(single_line("lone\ud800"), "lone?")

    def test_clean_text(self):
        self.assertEqual(clean_text("line1\n\tline2\x00\x1b[31m\ud800"), "line1\n\tline2[31m?")

    def test_truncate(self):
        self.assertEqual(truncate("abc", 3), "abc")
        self.assertEqual(truncate("abcd", 3), "ab\u2026")


class TestObsc(unittest.TestCase):

    def test_obscured_by_default(self):
        from xpra.util.env import OSEnvContext
        import os
        with OSEnvContext():
            os.environ.pop("XPRA_OBSCURE_PASSWORDS", None)
            result = obsc("secret")
            self.assertEqual(result, "******")

    def test_length_preserved(self):
        from xpra.util.env import OSEnvContext
        import os
        with OSEnvContext():
            os.environ.pop("XPRA_OBSCURE_PASSWORDS", None)
            for s in ("", "a", "hello", "p@ssw0rd!"):
                self.assertEqual(len(obsc(s)), len(s))

    def test_unobscured_when_disabled(self):
        from xpra.util.env import OSEnvContext
        import os
        with OSEnvContext():
            os.environ["XPRA_OBSCURE_PASSWORDS"] = "0"
            self.assertEqual(obsc("secret"), "secret")


class TestRedactURI(unittest.TestCase):

    def test_unchanged(self):
        for uri in (
            "", ":10", ":10.0", "wayland-0", "@xpra/10", "10",
            "tcp://host", "tcp://host/", "tcp://host:10000/10", "tcp://bob@host:10000/10",
            "tcp://[::1]:10000/", "tcp://::1:10000/", "vsock://10:any/", "vnc+ssh://bob@host/10",
            "socket:///run/user/1000/xpra/10", "socket://bob@/run/user/1000/xpra/10",
            "named-pipe://Xpra\\10",
        ):
            self.assertEqual(redact_uri(uri), uri)

    def test_redacted(self):
        for uri, expected in {
            "tcp://bob:secret@host:10000/10": "tcp://bob:***@host:10000/10",
            "tcp://:secret@host/": "tcp://:***@host/",
            "tcp://bob:secret@[::1]:10000/": "tcp://bob:***@[::1]:10000/",
            "xpra+tcp://bob:secret@host/": "xpra+tcp://bob:***@host/",
            "socket://bob:secret@/run/xpra/10": "socket://bob:***@/run/xpra/10",
            # unescaped characters:
            "tcp://bob:sec@ret@host/": "tcp://bob:***@host/",
            "tcp://bob:sec/ret@host/10": "tcp://bob:***@host/10",
            "tcp://bob:sec?ret@host/10": "tcp://bob:***@host/10",
            "tcp://bob:sec#ret@host/10": "tcp://bob:***@host/10",
            "tcp://bob:s@ec/ret@host/10": "tcp://bob:***@host/10",
            "tcp://bob:12/secret@host/10": "tcp://bob:***@host/10",
            "tcp://bob:sec=ret@host/10": "tcp://bob:***@host/10",
            "tcp://bob:sec/ret==@host/10": "tcp://bob:***@..",
            "tcp://bob:/sec=ret@host/10": "tcp://bob:***@..",
            "tcp://bob:sec]/r=et@host/10": "tcp://bob:***@..",
            "tcp://bob:s@ec/r=et@host/10": "tcp://bob:***@..",
            # malformed URIs:
            "bob:secret@host": "bob:***@host",
            "bob:sec://ret@host": "bob:***@host",
            "tcp:bob:secret@host/": "tcp:***@host/",
            "tcp:/bob:secret@host/": "tcp:***@host/",
            "tcp:///bob:secret@host/": "tcp:///bob:***@host/",
            "tcp://[bob:secret@host/": "tcp://[bob:***@host/",
            "socket://bob:secret/run/xpra/10": "socket://bob:***@/run/xpra/10",
            "socket://bob:/sec=ret@/run/xpra/10": "socket://bob:***@..",
            # options:
            "tcp://host:10000/?password=secret": "tcp://host:10000/?..",
            "tcp://host:10000/10?a=b&password=sec/ret": "tcp://host:10000/10?..",
            "tcp://host:10000/?password=sec@ret": "tcp://host:10000/?..",
            "tcp://[::1]:10000/?password=sec@ret": "tcp://[::1]:10000/?..",
            "tcp://bob@host/?password=sec@ret": "tcp://bob@host/?..",
            "tcp://host/?password=sec#ret": "tcp://host/?..",
            "tcp://host/?password=sec\nret": "tcp://host/?..",
            "tcp://host/10#secret": "tcp://host/10#..",
            "tcp://host/10;password=secret": "tcp://host/10;..",
            "tcp://host/10,password=secret": "tcp://host/10,..",
            "tcp://host/10,password=sec@ret": "tcp://host/10,..",
            "tcp://host/password=secret": "tcp://host/..",
            "tcp://host/password=sec,ret": "tcp://host/..",
            "tcp://host:10000,password=secret": "tcp://host:10000,..",
            "tcp:host:10000?password=secret": "tcp:host:10000?..",
            ":10?password=secret": ":10?..",
            # both:
            "tcp://bob:secret@host/?password=secret": "tcp://bob:***@host/?..",
            "tcp://bob:secret@host/?password=sec@ret": "tcp://bob:***@..",
            "tcp://bob:sec/ret@host/?password=secret": "tcp://bob:***@host/?..",
            "tcp://bob:sec/ret@host/?password=sec@ret": "tcp://bob:***@..",
        }.items():
            with self.subTest(uri=uri):
                self.assertEqual(redact_uri(uri), expected)
                # logged after being parsed, or sent as the endpoint after being redacted:
                self.assertEqual(redact_uri(expected), expected)


class TestCsv(unittest.TestCase):

    def test_strings(self):
        self.assertEqual(csv(["a", "b", "c"]), "a, b, c")

    def test_integers(self):
        self.assertEqual(csv([1, 2, 3]), "1, 2, 3")

    def test_empty(self):
        self.assertEqual(csv([]), "")

    def test_single(self):
        self.assertEqual(csv(["only"]), "only")

    def test_non_iterable_fallback(self):
        # TypeError from join → falls back to str()
        self.assertEqual(csv(42), "42")


class TestIsValidHostname(unittest.TestCase):

    def test_valid(self):
        for h in ("localhost", "example.com", "sub.domain.org", "xpra-server"):
            self.assertTrue(is_valid_hostname(h), f"{h!r} should be valid")

    def test_valid_trailing_dot(self):
        self.assertTrue(is_valid_hostname("example.com."))

    def test_empty(self):
        self.assertFalse(is_valid_hostname(""))

    def test_too_long(self):
        self.assertFalse(is_valid_hostname("a" * 256))

    def test_label_starts_with_hyphen(self):
        self.assertFalse(is_valid_hostname("-bad.example.com"))

    def test_label_ends_with_hyphen(self):
        self.assertFalse(is_valid_hostname("bad-.example.com"))

    def test_empty_label(self):
        self.assertFalse(is_valid_hostname("double..dot.com"))


class TestEllipsize(unittest.TestCase):

    def test_short_unchanged(self):
        self.assertEqual(ellipsize("hello", 100), "hello")
        self.assertEqual(ellipsize("hello", 5), "hello")

    def test_truncated(self):
        s = "a" * 200
        result = ellipsize(s, 20)
        self.assertEqual(len(result), 20)
        self.assertIn(" .. ", result)

    def test_limit_too_small_no_ellipsis(self):
        # limit <= 6: no ellipsis applied
        self.assertEqual(ellipsize("abcdefgh", 6), "abcdefgh")

    def test_repr_ellipsized_bytes(self):
        b = b"x" * 200
        result = repr_ellipsized(b, 20)
        self.assertIsInstance(result, str)
        self.assertLessEqual(len(result), 20)

    def test_repr_ellipsized_str(self):
        s = "hello world"
        result = repr_ellipsized(s, 100)
        self.assertIn("hello world", result)

    def test_repr_ellipsized_memoryview(self):
        mv = memoryview(b"hello")
        result = repr_ellipsized(mv, 100)
        self.assertIsInstance(result, str)


class TestEllipsizer(unittest.TestCase):

    def test_str_and_repr(self):
        e = Ellipsizer("hello", limit=100)
        self.assertIn("hello", str(e))
        self.assertIn("hello", repr(e))

    def test_none(self):
        e = Ellipsizer(None)
        self.assertEqual(repr(e), "None")

    def test_long_truncated(self):
        e = Ellipsizer("x" * 200, limit=20)
        self.assertEqual(len(str(e)), 20)


class TestDecodeStr(unittest.TestCase):

    def test_utf8_bytes(self):
        self.assertEqual(decode_str(b"hello"), "hello")

    def test_unicode_bytes(self):
        self.assertEqual(decode_str("café".encode("utf8")), "café")

    def test_plain_string_passthrough(self):
        self.assertEqual(decode_str("already a str"), "already a str")

    def test_latin1_fallback(self):
        # byte 0x80 is not valid utf8 but falls back gracefully
        result = decode_str(b"\x80")
        self.assertIsInstance(result, str)

    def test_alternate_encoding(self):
        self.assertEqual(decode_str("hello".encode("ascii"), "ascii"), "hello")


class TestNicestr(unittest.TestCase):

    def test_plain_string(self):
        self.assertEqual(nicestr("hello"), "hello")

    def test_integer(self):
        self.assertEqual(nicestr(42), "42")

    def test_enum_returns_value(self):
        from enum import Enum

        class Color(Enum):
            RED = "red"
        self.assertEqual(nicestr(Color.RED), "red")

    def test_int_enum(self):
        from enum import IntEnum

        class Status(IntEnum):
            OK = 0
        self.assertEqual(nicestr(Status.OK), "0")


class TestSortHuman(unittest.TestCase):

    def test_numeric_order(self):
        lst = ["item10", "item2", "item1"]
        result = sort_human(lst)
        self.assertEqual(result, ["item1", "item2", "item10"])

    def test_already_sorted(self):
        lst = ["a1", "a2", "a3"]
        self.assertEqual(sort_human(lst), ["a1", "a2", "a3"])

    def test_modifies_in_place(self):
        lst = ["b", "a"]
        returned = sort_human(lst)
        self.assertIs(returned, lst)
        self.assertEqual(lst, ["a", "b"])

    def test_dash_is_not_a_sign(self):
        lst = ["wayland-10", "wayland-2", "wayland-1"]
        self.assertEqual(sort_human(lst), ["wayland-1", "wayland-2", "wayland-10"])

    def test_mixed_numbers(self):
        self.assertEqual(sort_human([":10.0", ":2", ":1.5"]), [":1.5", ":2", ":10.0"])

    def test_superscript(self):
        self.assertEqual(sort_human(["m1\u00b2", "m1"]), ["m1", "m1\u00b2"])


class TestSortedNicely(unittest.TestCase):

    def test_numeric_order(self):
        items = ["file10.txt", "file2.txt", "file1.txt"]
        result = list(sorted_nicely(items))
        self.assertEqual(result, ["file1.txt", "file2.txt", "file10.txt"])

    def test_bytes_input(self):
        items = [b"z", b"a", b"m"]
        result = list(sorted_nicely(items))
        self.assertEqual(result, [b"a", b"m", b"z"])

    def test_superscript(self):
        self.assertEqual(sorted_nicely(["m1\u00b2", "m1"]), ["m1", "m1\u00b2"])

    def test_does_not_modify_original(self):
        original = ["c", "a", "b"]
        items = list(original)
        sorted_nicely(items)
        self.assertEqual(items, original)


class TestParseFunctionCall(unittest.TestCase):

    def test_no_parens_returns_name_and_empty_dict(self):
        name, args = parse_function_call("myfunc")
        self.assertEqual(name, "myfunc")
        self.assertEqual(args, {})

    def test_no_args(self):
        name, args = parse_function_call("myfunc()")
        self.assertEqual(name, "myfunc")
        self.assertEqual(args, {})

    def test_single_int_arg(self):
        name, args = parse_function_call("fn(x=1)")
        self.assertEqual(name, "fn")
        self.assertEqual(args["x"], 1)

    def test_single_float_arg(self):
        name, args = parse_function_call("RandomInvert(p=0.5)")
        self.assertEqual(name, "RandomInvert")
        self.assertAlmostEqual(args["p"], 0.5)

    def test_multiple_args(self):
        name, args = parse_function_call("fn(a=1, b=2)")
        self.assertEqual(name, "fn")
        self.assertEqual(args["a"], 1)
        self.assertEqual(args["b"], 2)

    def test_string_arg(self):
        name, args = parse_function_call('fn(mode="fast")')
        self.assertEqual(args["mode"], "fast")

    def test_commas_within_values(self):
        for text, expected in (
            ("fn(size=(3, 3), p=1)", {"size": (3, 3), "p": 1}),
            ("fn(size=[5, 9],sigma=(0.1, 2.0))", {"size": [5, 9], "sigma": (0.1, 2.0)}),
            ("fn(d={'a': (1, 2)}, p=1)", {"d": {"a": (1, 2)}, "p": 1}),
            ("fn(text='a,(b', p=1)", {"text": "a,(b", "p": 1}),
            ("fn(mode=fast, p=1)", {"mode": "fast", "p": 1}),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_function_call(text), ("fn", expected))

    def test_whitespace_around_name(self):
        name, args = parse_function_call("  fn  (x=1)")
        self.assertEqual(name, "fn")


class TestPrintNestedDict(unittest.TestCase):

    def test_flat_dict(self):
        output = []
        print_nested_dict({"key": "value"}, print_fn=output.append)
        self.assertTrue(any("key" in line for line in output))
        self.assertTrue(any("value" in line for line in output))

    def test_nested_dict(self):
        output = []
        print_nested_dict({"outer": {"inner": "val"}}, print_fn=output.append)
        combined = "\n".join(output)
        self.assertIn("outer", combined)
        self.assertIn("inner", combined)

    def test_version_key_formatting(self):
        output = []
        print_nested_dict({"version": (1, 2, 3)}, print_fn=output.append)
        combined = "\n".join(output)
        self.assertIn("1.2.3", combined)

    def test_empty_dict(self):
        output = []
        print_nested_dict({}, print_fn=output.append)
        self.assertEqual(output, [])


def main():
    unittest.main()


if __name__ == '__main__':
    main()
