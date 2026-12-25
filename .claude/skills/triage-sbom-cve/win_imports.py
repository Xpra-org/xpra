#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2026 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

"""
Show who uses a library in the published MS Windows builds:
    python3 -I win_imports.py 7.0.3-r0 libxml2 [--symbols 'xmlReg|xmlSchema'] [--branch stable]

For both the full and light builds, this prints:
* the bundled files whose path matches the (case-insensitive) library regex, including those inside nested zip files
* the binaries which import a matching DLL, with the functions they import from it
* the binaries which only mention it: possibly loaded at runtime (`LoadLibrary`, `ctypes`), or just a string
The zip files (~250MB for both) are downloaded once to `~/.cache/xpra-builds`, which can be deleted at any time.
Nothing is extracted, other than one importing binary at a time for `objdump`.
"""

import argparse
import hashlib
import io
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ProcessPoolExecutor
from urllib.request import urlopen

VARIANTS = ("Xpra", "Xpra-Light")
BINARIES = (".dll", ".pyd", ".exe")
CACHE = os.path.expanduser("~/.cache/xpra-builds")


def get_imports(data: bytes) -> dict[str, list[str]]:
    """ the functions imported from each DLL """
    with tempfile.NamedTemporaryFile(suffix=".dll") as f:
        f.write(data)
        f.flush()
        out = subprocess.run(["objdump", "-p", f.name], capture_output=True, text=True, check=True).stdout
    imports: dict[str, list[str]] = {}
    dll = ""
    for line in out.splitlines():
        if m := re.match(r"\s*DLL Name: (\S+)", line):
            dll = m.group(1)
            imports.setdefault(dll, [])
        elif not line.strip():
            dll = ""
        elif dll and (m := re.match(r"\s+[0-9a-f]+\s+(?:<none>\s+)?[0-9a-f]+\s+([A-Za-z_?@$][^\s]*)", line)):
            imports[dll].append(m.group(1))
    return imports


def get_build(branch: str, filename: str) -> bytes:
    """ the zip file contents, always verified against the published checksum """
    url = f"https://xpra.org/{branch}/windows/{filename}"
    with urlopen(url + ".sha1", timeout=60) as r:
        sha1 = r.read().split()[0].decode()
    cached = os.path.join(CACHE, filename)
    if os.path.exists(cached):
        with open(cached, "rb") as f:
            data = f.read()
        if hashlib.sha1(data).hexdigest() == sha1:
            return data
    with urlopen(url, timeout=60) as r:
        data = r.read()
    if hashlib.sha1(data).hexdigest() != sha1:
        raise RuntimeError(f"sha1 mismatch for {url}")
    os.makedirs(CACHE, exist_ok=True)
    with open(cached + ".tmp", "wb") as f:
        f.write(data)
    os.replace(cached + ".tmp", cached)
    return data


def scan(variant: str, args) -> str:
    data = get_build(args.branch, f"{variant}-x86_64_{args.version}.zip")
    library = re.compile(args.library, re.IGNORECASE)
    raw = re.compile(args.library.encode(), re.IGNORECASE)
    symbols = re.compile(args.symbols)
    files, users, mentions = [], [], []
    count = 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            # drop the `Xpra-x86_64_VERSION/` prefix:
            path = name.split("/", 1)[-1]
            if library.search(path):
                files.append(path)
            if path.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(z.read(name))) as nested:
                    files += [f"{path}!{n}" for n in nested.namelist() if library.search(n)]
            if not path.lower().endswith(BINARIES):
                continue
            count += 1
            binary = z.read(name)
            if not raw.search(binary):
                continue
            found = {dll: funcs for dll, funcs in get_imports(binary).items() if library.search(dll)}
            for dll, funcs in found.items():
                matching = sorted(f for f in funcs if symbols.search(f))
                users.append(f"{path} -> {dll}: {len(funcs)} imports, {len(matching)} matching: {' '.join(matching)}")
            if not found and not library.search(path):
                mentions.append(path)
    lines = [f"== {variant} {args.version}: {count} binaries scanned"]
    for title, values in (("bundled files", files), ("importers", users), ("mentioned, not imported", mentions)):
        lines.append(f"-- {title}: {len(values)}")
        lines += [f"   {v}" for v in values]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="show who uses a library in the MS Windows builds")
    parser.add_argument("version", help="ie: 7.0.3-r0")
    parser.add_argument("library", help="regular expression matching the DLL or file name, ie: libxml2")
    parser.add_argument("--symbols", default="", help="only show the imported functions matching this regular expression")
    parser.add_argument("--branch", default="stable")
    args = parser.parse_args()
    with ProcessPoolExecutor(len(VARIANTS)) as pool:
        for future in [pool.submit(scan, variant, args) for variant in VARIANTS]:
            print(future.result())
    return 0


if __name__ == "__main__":
    sys.exit(main())
