---
name: triage-sbom-cve
description: Triage vulnerabilities reported by the daily "SBOM vulnerabilities" GitHub workflow against the MS Windows builds - work out whether xpra can reach the vulnerable code, then record each one in docs/Build/CVE.md as off or live. Use when the user links a failed SBOM scan run, asks to "turn off", "switch off", "record" or "check" a CVE, or asks how we reach a bundled library.
---

# triage-sbom-cve

`.github/workflows/sbom.yml` scans the published MS Windows builds daily, and fails when a CVE is not recorded in
`docs/Build/CVE.md`. For each new CVE, the question is: **can anything in our builds reach the vulnerable code?**

"Turn off CVE-X" is a request to check, not a conclusion: if the code turns out to be reachable,
record it as live and say so.

## Steps

Put downloads in the scratchpad. It is often on a small tmpfs with a quota, so never extract whole builds there.

### 1. Get the scan data

```sh
gh run download <run-id> --repo Xpra-org/xpra --dir "$SCRATCH/scans"
cat "$SCRATCH"/scans/sbom-report-*/report.md        # the new vulnerabilities are listed first
cat "$SCRATCH"/scans/sbom-vulnerabilities-*/version.txt
```

Without a run id, use `gh run list --repo Xpra-org/xpra --workflow sbom.yml --limit 5`.
Triage every new CVE in the report. If the user only named some of them, report the others rather than ignoring them.

### 2. Understand the vulnerability

- `https://cveawg.mitre.org/api/cve/<CVE>` has the description, affected versions and references as JSON.
- Read the upstream issue, fix and vulnerable function: scanner descriptions are often truncated or imprecise.
- Write down the exact precondition: which public functions must be called, with which options, on whose data.
- Find the fix version or commit. No fix yet: `unreleased`, linked to the fix PR / commit, or to the open issue.

### 3. Look for existing analysis

`grep -n <package> docs/Build/CVE.md`: the sections above the table (`Image data`, `libcurl`, `XML data`, ...)
and earlier rows for the same package usually cover most of the reachability argument.
They were written for a specific build: re-check any claim the new row depends on against the version being scanned.

### 4. Establish reachability

Work through these, stopping at the first which settles it. Each one is a different kind of `off`:

| Question | Typical evidence |
|---|---|
| Is it a false match? | CPE without a version bound, version compared with a date, other platform or architecture, disputed |
| Is the vulnerable file bundled? | the SBOM matches whole MSYS2 packages, `BUILD.py` deletes many files, tools and test programs are not shipped |
| Does anything import the vulnerable API? | `win_imports.py` below |
| Is it used internally by the library? | grep the library's source at the bundled version for other callers of the vulnerable function |
| Are the required options / state ever set? | source of the *calling* library, at the bundled version |
| Can untrusted data get there? | trace it in `xpra/`: packets from the peer, clipboard, menu icons, downloaded files |

```sh
python3 -I .claude/skills/triage-sbom-cve/win_imports.py <version> <library-regex> --symbols '<function-regex>'
```

This lists the bundled files, importers and imported functions for both the full and light builds.
The first run for a version downloads ~250MB to `~/.cache/xpra-builds` and can take a few minutes: start it in the
background during step 2. Later runs take seconds, and can run in parallel for several libraries. Run it once without `--symbols` too: an empty match is only meaningful if the total number of imports is not zero.
"Mentioned, not imported" binaries may load the library at runtime, so check what they are.

For the xpra side, look for the import or `gi_import` of the library and its wrappers, then follow the callers.
Read `packaging/MSWindows/BUILD.py` and the Windows section of `setup.py` for what is bundled or removed.
Consider the client and the server separately (the light build has no server), and pre-authentication access.

Pitfalls:
- An API which is not imported can still be reached *inside* the library, ie: libxml2's regular expressions through
  DTD validation. Always check the internal callers and what enables them.
- Local configuration files and files chosen by the administrator are trusted, data from the peer is not.
  "Requires a malicious server" is not a reason to switch a CVE off.
- "Not used by xpra" does not cover the other bundled libraries, plugins, `ssh.exe`, or GStreamer elements.

### 5. Record it

Let the script create the rows, so that the severity, package and versions match the scan:

```sh
S="$SCRATCH/scans"
python3 packaging/MSWindows/sbom_vulnerabilities.py --update \
  --variant-scan Xpra-Light <version> "$S/sbom-vulnerabilities-stable-Xpra-Light/grype.json" \
  --variant-scan Xpra <version> "$S/sbom-vulnerabilities-stable-Xpra/grype.json"
```

It adds every new CVE as `🔴 on`. Then edit each row by hand:

- `Issue`: rewrite it if the summary was truncated.
- `Upstream fix`: version, or a linked `unreleased`.
- `Live`: `off` only once step 4 is settled. When unsure, leave it `🔴 on` and tell the user what is missing.
- `Notes`: what the bug requires, then why our builds never do that. Name the functions and the callers.
  For live ones: who can trigger it, in which builds, the impact, and any workaround.

When the reasoning applies to more than one CVE, put it in a section above the table and link to it (`#xml-data`).
State which build was checked, and don't extend a claim to versions which were not.

Only use the `Ignored packages` table when *no* code path of a package can be reached: it hides all its future CVEs.
Suggest this to the user, don't do it unprompted.

A live CVE may need more than a row: suggest a package update, removing the file in `BUILD.py`,
or disabling the feature. Don't make those changes unless asked.

### 6. Verify

Run the step 5 command again without `--update`. It must show `0 new` for both variants, and `0 live` unless some were
left on. Then check that `git diff docs/Build/CVE.md` only touches the intended rows.

### 7. Report

Answer first: off or live, for each CVE. Then how we reach the library, why the vulnerable code is or isn't reachable,
the upstream fix status, and anything that could not be verified.

Commit only if the user asked for it, `docs/Build/CVE.md` alone as other files in the tree may have unrelated changes:
`git commit -m "<CVE> does not apply" docs/Build/CVE.md`, with the reason in the body.
Pushing a change to this file triggers the workflow again.
