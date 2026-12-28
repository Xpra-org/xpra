#!/usr/bin/env python3
"""
Turn the candidates found by tests/scripts/find_downstream_changes.py into a markdown review.

  review.py list [--since YYYY-MM-DD] [--source TEXT] [--new]
      one line per candidate: hash, date, size, whether it applies to HEAD, tree and subject
  review.py write NOTES.md OUTPUT.md
      copy the notes, turning each run of `- <hash> <description>` lines into a table
      with the link, author, date, size and conflicts of each commit

The hash is the commit, or for a distro patch file the start of its key, both as shown by `list`.
Only reads the fork cache and the source tree: the "applies" check uses a temporary index.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CACHE = Path(os.environ.get("XPRA_DOWNSTREAM_CACHE") or "~/.cache/xpra-downstream").expanduser()
ITEM = re.compile(r"^- `?([0-9a-f]{7,40})`?:? +(.+)$")
FORK_COMMIT = re.compile(r"https?://\S+/commit/([0-9a-f]{7,40})")
CONFLICT = re.compile(r"^error: (?:patch failed: (.+):\d+|(.+?): (?:does not exist|already exists|No such file).*)$", re.M)


def git(*args: str, cwd: Path = ROOT, stdin: bytes = b"", check: bool = True, env=None) -> subprocess.CompletedProcess:
    proc = subprocess.run(("git", "-C", str(cwd), *args), input=stdin, capture_output=True, env=env)
    if check and proc.returncode:
        raise RuntimeError(f"git {' '.join(args[:3])}: {proc.stderr.decode(errors='replace').strip()[:300]}")
    return proc


def text(*args: str, cwd: Path = ROOT, check: bool = True) -> str:
    return git(*args, cwd=cwd, check=check).stdout.decode(errors="replace")


class Review:
    def __init__(self, cache: Path, report: Path, tmp: str):
        self.net = cache / "net.git"
        self.candidates = json.loads((report / "candidates.json").read_text())
        self.env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"))
        self.head = text("rev-parse", "HEAD").strip()
        git("read-tree", self.head, env=self.env)
        # our commits link the fork commit that they came from:
        self.taken = {}
        for entry in text("log", "--since=2 years ago", "--format=%h%x00%B%x01").split("\x01"):
            ours, _, body = entry.strip().partition("\0")
            for sha in FORK_COMMIT.findall(body):
                self.taken[sha[:7]] = ours

    def find(self, sha: str) -> dict:
        """a candidate, or any other commit of a fetched fork, ie: the start of a series"""
        found = [c for c in self.candidates if (c["sha"] or c["key"]).startswith(sha)]
        if len(found) == 1:
            return found[0]
        if found:
            raise ValueError(f"{sha} matches {len(found)} candidates")
        full = text("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", cwd=self.net, check=False).strip()
        refs = text("for-each-ref", f"--contains={full}", "--format=%(refname)", "refs/remotes/f/",
                    cwd=self.net).split() if full else []
        for ref in refs:
            for c in self.candidates:
                if ref.startswith(f"refs/remotes/f/{c['sid']}/"):
                    return {"sha": full, "key": full, "url": c["url"], "sid": c["sid"], "blob": "", "path": ""}
        raise ValueError(f"{sha} is not in the candidates or in a fetched fork")

    def patch(self, c: dict) -> bytes:
        if c["sha"]:
            # some forks commit packages, which are slow to diff and don't matter here:
            binaries = [f":(exclude,literal){row[2]}" for row in self.numstat(c) if row[0] == "-"]
            return git("format-patch", "-1", "--stdout", c["sha"], "--", ":!tests", *binaries, cwd=self.net).stdout
        return git("cat-file", "blob", c["blob"], cwd=self.net).stdout

    def numstat(self, c: dict) -> list[list[str]]:
        """added, removed and path of each file, `-` for the lines of binary files"""
        stat = text("show", "--format=", "--numstat", "-z", "--no-renames", c["sha"], cwd=self.net)
        return [row.split("\t", 2) for row in stat.strip("\n").split("\0") if row]

    def applies(self, c: dict) -> str:
        patch = self.patch(c)
        if not patch.strip():
            return "no code"
        proc = git("apply", "--cached", "--check", "-", stdin=patch, check=False, env=self.env)
        if proc.returncode == 0:
            return "yes"
        files = dict.fromkeys(a or b for a, b in CONFLICT.findall(proc.stderr.decode(errors="replace")))
        return "no: " + (", ".join(f"`{f}`" for f in files) or "invalid patch")

    def details(self, c: dict) -> tuple[str, str, str, int, int]:
        """author, date (when it was last rebased), subject, lines added and removed"""
        if c["sha"]:
            author, date, subject = text("show", "-s", "--format=%an%x00%cs%x00%s", c["sha"],
                                         cwd=self.net).rstrip("\n").split("\0")
        else:
            author, date, subject = c["author"], c["date"][:10], c["subject"] or c["path"]
        rows = self.numstat(c) if c["sha"] else [f[1:3] for f in c["files"]]
        added, removed = (sum(int(row[i]) for row in rows if row[i] != "-") for i in (0, 1))
        return author, date, subject, added, removed

    @staticmethod
    def link(c: dict) -> str:
        base = c["url"].removesuffix(".git")
        gitlab = "gitlab" in base or "salsa" in base
        pagure = "src.fedoraproject.org" in base
        if c["sha"]:
            return base + ("/c/" if pagure else "/-/commit/" if gitlab else "/commit/") + c["sha"]
        ref = c["refs"][0]
        if pagure:
            return f"{base}/blob/{ref}/f/{c['path']}"
        return f"{base}/{'-/' if gitlab else ''}blob/{ref}/{c['path']}"

    def list(self, since: str, source: str, new: bool) -> None:
        def describe(c: dict) -> str:
            _, date, subject, added, removed = self.details(c)
            if date and date < since:
                return ""
            ours = self.taken.get(c["sha"][:7], "")
            state = f"taken:{ours}" if ours else self.applies(c).split(":")[0]
            return (f"{(c['sha'] or c['key'])[:10]} {date:<10} {f'+{added}-{removed}':<11} {state:<16} "
                    f"{c['sid']:<30} {subject[:100]}")

        todo = [c for c in self.candidates if source in c["sid"] and (c["new"] or not new)]
        with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            for line in pool.map(describe, todo):
                if line:
                    print(line)

    def table(self, items: list[tuple[str, str]]) -> list[str]:
        lines = ["| Commit | What it does | Author | Date | Lines | Applies |", "|---|---|---|---|---|---|"]
        for sha, description in items:
            c = self.find(sha)
            author, date, _, added, removed = self.details(c)
            ours = self.taken.get(c["sha"][:7], "")
            applies = f"already taken: `{ours}`" if ours else self.applies(c)
            cells = (f"[`{sha[:10]}`]({self.link(c)})", description, author, date, f"+{added} -{removed}", applies)
            lines.append("| " + " | ".join(re.sub(r"(?<!\\)\|", r"\\|", cell) for cell in cells) + " |")
        return lines

    def write(self, notes: str) -> tuple[str, int]:
        out, items, count = [], [], 0
        for line in notes.splitlines() + [None]:
            if line is not None and (m := ITEM.match(line)):
                items.append((m[1], m[2]))
                continue
            if items:
                out += self.table(items)
                count += len(items)
                items = []
            if line is not None:
                out.append(line.replace("{HEAD}", self.head[:10]))
        return "\n".join(out) + "\n", count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--report", type=Path, help="scan output directory (default: <cache>/report)")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("list")
    p.add_argument("--since", default="")
    p.add_argument("--source", default="")
    p.add_argument("--new", action="store_true", help="only the ones the last scan saw for the first time")
    p = sub.add_parser("write")
    p.add_argument("notes", type=Path)
    p.add_argument("output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        review = Review(args.cache, args.report or args.cache / "report", tmp)
        if args.command == "list":
            review.list(args.since, args.source, args.new)
            return 0
        content, count = review.write(args.notes.read_text())
    args.output.write_text(content)
    print(f"{count} commits -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
