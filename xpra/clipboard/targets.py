# This file is part of Xpra.
# Copyright (C) 2013 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import re
from collections.abc import Iterable, Sequence

from xpra.util.str_fn import bytestostr, csv, repr_ellipsized
from xpra.log import Logger

log = Logger("clipboard")


def _filter_targets(targets: Iterable[str]) -> Sequence[str]:
    targets_strs = tuple(bytestostr(x) for x in targets)
    f = tuple(target for target in targets_strs if not (must_discard(target) or must_discard_extra(target)))
    log("_filter_targets(%s)=%s", csv(targets_strs), f)
    warn_not_allowed(targets_strs)
    return f


# the ICCCM targets which trigger side effects instead of returning data:
# they are never exchanged, so there is no point in reporting them
SILENT_TARGETS = frozenset(("MULTIPLE", "DELETE", "INSERT_SELECTION", "INSERT_PROPERTY", "SAVE_TARGETS"))
# don't let a peer use up memory or flood the log with an endless stream of target names:
MAX_WARNED_TARGETS = 256
warned_targets: set[str] = set()


def warn_not_allowed(targets: Iterable[str]) -> None:
    """
    warn about the targets dropped only because they are not in the `clipboard-targets` allowlist,
    (once per target) so that users can decide to enable them
    """
    dropped: list[str] = []
    for target in targets:
        if target in warned_targets or target in SILENT_TARGETS or is_allowed(target):
            continue
        if must_discard_extra(target) or is_denied(target):
            # dropped regardless of the allowlist
            continue
        if len(warned_targets) >= MAX_WARNED_TARGETS:
            break
        warned_targets.add(target)
        dropped.append(target)
    if dropped:
        log.warn("Warning: dropping clipboard targets not allowed by the 'clipboard-targets' option:")
        log.warn(" %s", csv(repr_ellipsized(target, 64) for target in dropped))
        log.warn(" use '--clipboard-targets=safe,REGEX' to enable the ones you trust")


def must_discard_extra(target: str) -> bool:
    return any(x for x in DISCARD_EXTRA_TARGETS if x.match(target))


def is_allowed(target: str) -> bool:
    return target in ALLOW_TARGET_NAMES or any(x for x in ALLOW_TARGETS if x.fullmatch(target))


def is_denied(target: str) -> bool:
    return any(x for x in DISCARD_TARGETS if x.match(target))


def must_discard(target: str) -> bool:
    return not is_allowed(target) or is_denied(target)


TRANSLATED_TARGETS: dict[str, str] = {
    "application/x-moz-nativehtml": "UTF8_STRING",
}


def get_discard_targets(envname: str = "DISCARD", default_value: Iterable[str] = ()) -> Iterable[str]:
    _discard_target_strs_ = os.environ.get("XPRA_%s_TARGETS" % envname)
    if _discard_target_strs_ is None:
        return default_value
    return _discard_target_strs_.split(",")


DISCARD_EXTRA_TARGETS = tuple(re.compile(dt) for dt in get_discard_targets(
    "DISCARD_EXTRA", (
        r"^SAVE_TARGETS$",
        r"^COMPOUND_TEXT",
        r"GTK_TEXT_BUFFER_CONTENTS",
    )
))
DISCARD_TARGETS = tuple(re.compile(dt) for dt in get_discard_targets(
    "DISCARD", (
        r"^NeXT",
        r"^com\.apple\.",
        r"^CorePasteboardFlavorType",
        r"^dyn\.",
        r"^resource-transfer-format",  # eclipse
        r"^x-special/",  # ie: gnome file copy
        r"^application/vnd.portal.",  # portal uses dbus, which is not forwarded
        # serialized objects, which the receiving application may deserialize:
        # (instantiating arbitrary classes - a well known code execution vector)
        r"(?i)^JAVA_DATAFLAVOR:",  # Java AWT native names, ie: "JAVA_DATAFLAVOR:application/x-java-..."
        r"(?i)^application/x-java-",  # serialized-object, jvm-local-objectref, remote-object, etc
        r"(?i)^WindowsForms10PersistentObject",  # .NET BinaryFormatter
        r"(?i)^(CF_)?System\.",  # .NET type names, ie: "System.String", "System.Drawing.Bitmap"
        r"(?i)^(Embed Source|Embedded Object|Link Source|Link Source Descriptor|Object Descriptor"
        r"|ObjectLink|OwnerLink|Ole Private Data|Native)$",  # OLE objects
        r"(?i)^application/x-qabstractitemmodeldatalist",  # Qt QDataStream serialized QVariants
        r"(?i)^application/x-qstandarditemmodeldatalist",
        r"(?i)^application/(x-)?(python-)?pickle",  # Python pickle
        r"(?i)^application/x-python-serialize",
        r"(?i)^application/(vnd\.php\.|x-php-)serialized",  # PHP serialize()
        r"(?i)^application/x-ruby-marshal",  # Ruby Marshal
        r"(?i)^application/x-(perl-)?storable",  # Perl Storable
    )
))
UTF8_TEXT_FALLBACK_TARGETS: Sequence[str] = tuple(
    os.environ.get(
        "XPRA_CLIPBOARD_UTF8_TEXT_FALLBACK_TARGETS",
        "text/csv,text/tab-separated-values,text/markdown",
    ).split(",")
)
UTF8_TEXT_FALLBACK_TARGET_NAMES = frozenset(
    target.lower().replace(" ", "") for target in UTF8_TEXT_FALLBACK_TARGETS
)
DEFAULT_TEXT_TARGETS = (
    "UTF8_STRING,TEXT,STRING,"
    "text/plain;charset=utf-8,text/plain;charset=UTF-8,"
    "text/plain;charset=utf8,text/plain;charset=UTF8,"
    "text/plain; charset=utf-8,text/plain; charset=UTF-8,text/plain,"
    "text/html,text/html;charset=utf-8,text/html;charset=UTF-8,"
    "text/html; charset=utf-8,text/html; charset=UTF-8,"
    f"{','.join(UTF8_TEXT_FALLBACK_TARGETS)}"
)
TEXT_TARGETS: Sequence[str] = tuple(
    os.environ.get(
        "XPRA_CLIPBOARD_TEXT_TARGETS",
        DEFAULT_TEXT_TARGETS,
    ).split(",")
)
HTML_TARGETS: Sequence[str] = tuple(
    os.environ.get(
        "XPRA_CLIPBOARD_HTML_TARGETS",
        "text/html,text/html;charset=utf-8,text/html;charset=UTF-8,"
        "text/html; charset=utf-8,text/html; charset=UTF-8",
    ).split(",")
)
URI_TARGETS: Sequence[str] = tuple(
    os.environ.get("XPRA_CLIPBOARD_URI_TARGETS", "text/uri-list").split(",")
)
PLAIN_TEXT_TARGETS: Sequence[str] = tuple(
    target for target in TEXT_TARGETS if target not in HTML_TARGETS and target not in URI_TARGETS
)
RTF_TARGETS: Sequence[str] = tuple(
    os.environ.get("XPRA_CLIPBOARD_RTF_TARGETS", "text/rtf,application/rtf").split(",")
)
PDF_TARGETS: Sequence[str] = tuple(
    os.environ.get("XPRA_CLIPBOARD_PDF_TARGETS", "application/pdf").split(",")
)
IMAGE_TARGETS: Sequence[str] = tuple(
    os.environ.get(
        "XPRA_CLIPBOARD_IMAGE_TARGETS",
        "image/png,image/jpeg,image/tiff,image/webp,image/bmp",
    ).split(",")
)
DEFAULT_EAGER_TARGETS = (
    "UTF8_STRING,text/plain;charset=utf-8,text/plain;charset=UTF-8,"
    "text/plain;charset=utf8,text/plain;charset=UTF8,"
    "text/plain; charset=utf-8,text/plain; charset=UTF-8,text/plain,"
    "text/html,text/html;charset=utf-8,text/html;charset=UTF-8,"
    "text/html; charset=utf-8,text/html; charset=UTF-8,text/uri-list,TEXT,STRING,"
    f"{','.join(UTF8_TEXT_FALLBACK_TARGETS)},"
    f"{','.join(RTF_TARGETS)},image/png,image/jpeg,image/webp,image/bmp,application/pdf"
)
# the targets we send with the clipboard token to greedy clients,
# in the order in which they are collected:
# the cheap ones come first, so that they always fit within the token size limit
EAGER_TARGETS: Sequence[str] = tuple(
    os.environ.get(
        "XPRA_CLIPBOARD_EAGER_TARGETS",
        DEFAULT_EAGER_TARGETS,
    ).split(",")
)

# the clipboard protocol cannot work without these:
REQUIRED_TARGETS: Sequence[str] = ("TARGETS", "TIMESTAMP")
# the targets we know how to handle safely, used by the `safe` keyword of the `clipboard-targets` option:
SAFE_TARGET_NAMES = frozenset((
    "CF_UNICODETEXT",
    *TEXT_TARGETS, *URI_TARGETS, *RTF_TARGETS, *PDF_TARGETS, *IMAGE_TARGETS,
    *TRANSLATED_TARGETS,
))
SAFE_TARGET_PATTERNS: Sequence[str] = ("text/.*", "image/.*")


def parse_allowed_targets(value: str) -> tuple[frozenset[str], tuple[re.Pattern, ...]]:
    """
    parse the value of the `clipboard-targets` option:
    a comma separated list of regular expressions which must match the whole target name (ignoring case),
    `safe` stands for the default list of targets and `all` allows every target,
    ie: `safe,chromium/x-web-custom-data,application/x-openoffice-.*`
    raises `ValueError` if a regular expression is invalid
    """
    names: set[str] = set(REQUIRED_TARGETS)
    patterns: list[str] = []
    for entry in (value or "safe").split(","):
        entry = entry.strip()
        if not entry:
            continue
        keyword = entry.lower()
        if keyword == "safe":
            names |= SAFE_TARGET_NAMES
            patterns += SAFE_TARGET_PATTERNS
        elif keyword == "all":
            patterns.append(".*")
        else:
            patterns.append(entry)
    compiled: list[re.Pattern] = []
    for pattern in dict.fromkeys(patterns):
        try:
            compiled.append(re.compile(pattern, re.IGNORECASE))
        except re.error as e:
            raise ValueError(f"invalid clipboard target pattern {pattern!r}: {e}") from None
    return frozenset(names), tuple(compiled)


def set_allowed_targets(value: str) -> None:
    global ALLOW_TARGET_NAMES, ALLOW_TARGETS
    try:
        ALLOW_TARGET_NAMES, ALLOW_TARGETS = parse_allowed_targets(value)
    except ValueError as e:
        log.error("Error: %s", e)
        log.error(" using the default 'safe' clipboard targets")
        ALLOW_TARGET_NAMES, ALLOW_TARGETS = parse_allowed_targets("safe")
    log("allowed clipboard targets: %s", csv(sorted(ALLOW_TARGET_NAMES) + [x.pattern for x in ALLOW_TARGETS]))


ALLOW_TARGET_NAMES, ALLOW_TARGETS = parse_allowed_targets("safe")


def is_utf8_target(target: str) -> bool:
    """Return whether a text target carries UTF-8 encoded data."""
    name = bytestostr(target).lower().replace(" ", "")
    return any((
        name == "utf8_string",
        "charset=utf-8" in name,
        "charset=utf8" in name,
        name == "public.utf8-plain-text",
        name in UTF8_TEXT_FALLBACK_TARGET_NAMES,
    ))


def choose_eager_targets(targets: Iterable[str], preferred_targets: Iterable[str] = ()) -> Sequence[str]:
    available = tuple(dict.fromkeys(bytestostr(target) for target in targets))
    preferred = tuple(dict.fromkeys(bytestostr(target) for target in preferred_targets))
    supported = set(preferred or available)
    if eager := tuple(target for target in EAGER_TARGETS if target in available and target in supported):
        return eager
    common = tuple(target for target in preferred if target in available)
    return common[:1] or available[:1]
