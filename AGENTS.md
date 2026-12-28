# Repository preferences

- Allow Python lines up to 150 characters. Do not flag or reflow lines merely
  because they exceed 79 or 120 characters.
- Use the repository's lint configuration. When running standalone Flake8
  without support for `pyproject.toml`, pass `--max-line-length=150` explicitly.
- Work locally. Never push commits or PR branches or trigger CI without clear explicit authorization; the user will
  push when desired.

# Backport verification

- For test modules that start Xvfb, request `require_escalated` on the first run.
  The sandbox blocks Xvfb from binding its local Unix sockets, including abstract
  sockets. Use the normal sandbox for checks that do not start an X server.
- For these Xvfb tests, use a temporary `XAUTHORITY` file with cookies for the
  test display numbers and pass the same file to Xvfb with `-auth` via
  `XPRA_TEST_VFB_COMMAND`. Keep `-nolisten tcp`. Run each Python test module in
  its own process because the display subsystem tests can leave `XPRA_NOX11`
  set for subsequent tests.
