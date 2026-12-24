---
name: backport-review
description: Review commits from a newer release branch for backport suitability, then safely port the selected fixes to a maintenance branch. Use for release backport triage or implementation, not ordinary feature development.
---

# Backport Review

Review a defined newer-branch range against the target maintenance branch and give each commit a concrete disposition: apply, port with prerequisites/conflicts, skip as feature/test/cosmetic/packaging-only, or already present. Do not treat every commit since a branch point as an intended review set: confirm the range from a user-supplied anchor, date window, or explicit commit list.

## Review

- Inspect the changed files and intent, then compare them with the target branch's current code. A different commit hash does not mean the fix is absent.
- Identify prerequisite and follow-up groups. A correction for a new feature is not a standalone backport; concurrency and ownership fixes often need their neighboring fixes applied in order.
- Separate runtime correctness fixes from tests, version bumps, documentation, feature work, and packaging changes. Mark packaging changes as conditional on the maintained package layout and platforms.
- State whether a patch applies cleanly only as supporting evidence; a conflict can still be a valuable, small port.
- Inspect the actual conflicting hunks before estimating port effort. A conflict confined to an import line may only require merging imports and applying the remaining change; distinguish that from conflicts in behavior or APIs.
- Give a concise per-commit breakdown with hashes, purpose, and the recommended disposition, followed by an ordered candidate set.

## Apply selected fixes

Before changing anything, inspect `git status` and preserve unrelated tracked and untracked work. Confirm the target branch and record its starting commit.

- Apply commits individually or in small dependency groups with provenance (`-x` when using cherry-pick).
- Never generate a mailbox by passing a list of revisions directly to `git format-patch`; it can be interpreted as ranges and include unintended history. Use one commit per patch or a verified explicit range.
- When conflicts arise, port the behaviour rather than blindly taking either side. Preserve target-branch logic that is not part of the fix, especially later local changes around lifecycle, threading, or platform-specific code.
- For an import-only conflict, merge the required imports, then check whether the remaining patch applies as written. Do not classify the whole commit as a substantial manual port because of that one hunk.
- Audit every name used by ported production code and tests against the target file's imports and definitions, including constants in branches tests may not exercise. Carry over required imports or adapt to the target API; for example, using `HELLO` in `control.py` requires an import in the target even when upstream already has one. Do this for cleanly applied patches too.
- Validate every added or changed repository-local import against the target tree before committing, including the module path and the imported symbol. Undefined-name lint treats `from xpra.config import InitExit` as a defined name even when `xpra.config` does not exist. Prefer an import already used for the same symbol in the target file or branch; if runtime imports are blocked by optional or compiled dependencies, inspect the target module and definition directly.
- Check test doubles against target runtime type requirements: objects passed to `isinstance` or `issubclass` must retain the required types. Do not rely on patching builtins inside a Cythonized module to hide an invalid mock; use a small real class or patch the caller at a suitable boundary, then execute the affected test on a target build.
- Review tests that load a module from a file path or import it under a second name. A Cython extension exports `PyInit_<basename>` and cannot load under an arbitrary basename; use a fresh interpreter and the real module name to test import-time behavior across `.py` and `.so` builds.
- Do not restore files deleted or superseded on the target solely to satisfy a source-branch patch. Adapt the affected callers instead, or skip the inapplicable portion.
- If a proposed regression test depends on a different target test lifecycle or environment, keep the production fix but omit or adapt the test; do not leave a known failing test behind.
- Update the target release's `docs/CHANGELOG.md` for user-facing fixes. Link each entry to its upstream GitHub commit and describe the observed problem rather than the implementation. Reuse the existing headings; add one only for a clear group, and combine links on one line only for tightly coupled fixes or follow-ups.
- Stop and report if the operation would overwrite unrelated work, needs unprovided authority, or the scope is no longer clear.

## Verify and hand off

- Run `git diff --check` and check for unresolved conflict markers.
- Run every added or modified test module in full on the target branch after applying the backport, including changes made during conflict resolution. If a changed test module cannot run or fails, report the specific blocker or failure and leave verification incomplete. Compilation, imports, and runs of individual test methods do not satisfy this requirement.
- For tests that exercise modules built by `--with-cythonize_more`, run the affected full test modules against both interpreted and Cythonized target builds. Confirm the runtime module paths; a source-only pass does not verify compiled import behavior or Cython type guards. If the compiled build cannot run, report that verification as incomplete.
- For working-tree test runs, put the target checkout first on `PYTHONPATH` and confirm that `xpra.__file__` and the module under test resolve to that checkout. An unrelated installed Xpra package can mask an invalid target import. If compiled extensions are missing, build them or use an environment built from the target commit and verify its package origin; otherwise report the test module as unverified and still validate changed import paths against the target tree.
- Before committing each port, check every Python file it changes, including tests, for undefined names with the repository's lint configuration; standalone Flake8 needs `--max-line-length=150`. Repeat over all ported Python files after the final port. Compilation, imports, and tests that miss a branch do not establish that its names are defined. If linting is unavailable, report that verification is incomplete.
- Run focused tests for production changes. When there are no test changes and focused tests are unavailable, run a compile/import check for changed Python modules and report the limitation.
- Report the applied commits, ports/adaptations, intentionally skipped candidates, verification performed, and any tests that could not be used.
- Preserve pre-existing untracked files and say so when they were present.
