# AGENTS.md

Last reviewed: 2026-12-26

Single source of truth for AI coding agents in this repository. `CLAUDE.md` is a
thin pointer back here.

`zipseal` is a Python CLI that writes files and folders into AES-256 encrypted
zips. It can split output into self-contained parts that each stay under a size
cap. `zipseal-gui` is a Tkinter window over the same core. The design lives in
[`SPEC.md`](SPEC.md).

## Status

v0.4.0 is the latest published release (macOS, Linux and Windows); the CLI is
published on PyPI and remains source-installable. The Windows app ships as an
unsigned x64 zip.
The v1 plan is complete and archived in
[`dev-docs/plans/archive/`](dev-docs/plans/archive/). The frozen GUI
executables plan covers macOS, Linux and Windows. Future work is
in [`TODO.md`](TODO.md).

## Read this first

| If you are… | Read |
|---|---|
| Implementing a feature | `SPEC.md` §4–§6 for behavior, then the active plan for order and tests |
| Working on the GUI | `SPEC.md` §5.1, `src/zipseal/gui.py`, `src/zipseal/gui_view.py`, `user-docs/gui.md` |
| Touching passwords, encryption, or file writes | `SPEC.md` §6.5–§6.7 and §7, then the security rules below |
| Starting or finishing a plan, or logging done work | [`dev-docs/README.md`](dev-docs/README.md) |
| Picking the next task | [`TODO.md`](TODO.md) and the active plan in `dev-docs/plans/` |
| Resuming someone else's work | `.context/handoff.md`, if present |

## Commands

The project uses `uv`.

```sh
uv sync --group ci             # dependencies + locked CI gate tools (pre-commit, …)
uv run zipseal --help          # run the CLI
uv run zipseal-gui             # open the window (needs a display)
uv run pytest                  # fast tests (the gui and slow suites are deselected)
uv run pytest -m slow          # Zip64 / 4 GiB tests
uv run pytest -m gui           # tests that need a real Tk display
uv run --group ci pytest -q --cov=zipseal   # the coverage gate (99%)
uv build                       # sdist + wheel for PyPI
# Local frozen-GUI build. --target must be this machine (macos here).
# A bad --version stops first. PyInstaller writes dist/<version>.partial.
# On macOS the disk image is written into that tree. It replaces
# dist/<version>/ only after the freeze and hdiutil both succeed, as
# dist/<version>/zipseal-gui-<version>-macos-arm64.dmg.
# Linux has no display of its own: run the same command under xvfb-run.
uv python install 3.13.17
uv run --python 3.13.17 --group build python packaging/build.py --target macos --skip-sign
uv sync --group ci            # build sync drops ci; restore before commit or hooks
# Release runbook: dev-docs/releasing.md. A v* tag runs
# .github/workflows/release.yml; a dispatch is a rehearsal only.
uv run --group ci pre-commit run --all-files   # lint, format, secret scan, file-size policy
uv run python scripts/make_samples.py  # rebuild sample archives in sample-data/
scripts/install.sh             # put zipseal and zipseal-gui on PATH (editable)
open zipseal-gui.command       # what a Finder double-click does (macOS)
```

Once per clone, after `uv sync --group ci`, run
`uv run --group ci pre-commit install` to enable the git hook. Before every
commit, ensure the `ci` group is installed: after a plain `uv sync`, after
`uv run --group build …`, or any command that recreates the env without `ci`,
run `uv sync --group ci` so hook runs find the locked gate tools.

## Layout

```
SPEC.md               design; the source of truth for behavior
TODO.md               future work only; never records finished work
CHANGELOG.md          finished user-visible work
CHANGELOG.dev.md      finished internal work (harness, hooks, CI, tests)
src/zipseal/          cli, collect, errors, fs, fs_windows, _winapi,
                      _winapi_security, plan, passwords, sizes, sources, write,
                      verify, zipcheck, output, pipeline, options, job, progress,
                      selftest, gui, gui_view
packaging/            frozen-GUI build: build.py, icons.py, PyInstaller spec,
                      Linux AppRun and desktop file
tests/                pytest; fixtures are generated in tmp_path
user-docs/            docs for people who run zipseal or open its archives
dev-docs/plans/       active plans; finished ones move to plans/archive/
dev-docs/investigations/  dated research and spike write-ups
dev-docs/releasing.md release runbook
.github/workflows/release.yml  tag-to-draft release pipeline
.github/workflows/pypi.yml     Trusted Publishing for the CLI
hooks/scripts/        repo policy checks run by pre-commit
.context/             scratch and handoffs (gitignored)
sample-data/          local inputs and sample archives (gitignored)
src/zipseal/icon.svg  project icon (SVG; raster images are blocked); Tk 9 loads it
zipseal-gui.command   double-clickable macOS launcher (runs uv run zipseal-gui)
scripts/set-icon.sh   gives a file the icon in Finder; used by install.sh and the launcher
scripts/make_samples.py  rebuilds sample-data/ with synthetic inputs
```

## Security rules

These rules are the point of the tool. Treat a violation as a bug.

- Never default to ZipCrypto. AES-256 (WinZip AE-2) is the only default.
- Never put a password in argv, logs, exceptions, progress output, or test
  output. `--generate-password` prints it once, to `password_out`, which the
  CLI points at stderr, and the GUI points nowhere: a generated password is
  shown once in a modal (`SPEC.md` §5.1).
- Never write plaintext to disk. That includes temp files, the `--hide-names`
  inner zip, and debug dumps.
- Write parts as `.temp` files, verify, then rename. Delete every `.temp`
  file on failure. Create outputs with mode `0600`.
- Never commit real input data or generated archives. `.gitignore` blocks
  `*.zip`, `*.temp`, `*.partial` and volume files. Tests build their inputs in
  `tmp_path`. For manual runs, use `uv run python scripts/make_samples.py`,
  which builds synthetic inputs and sample archives in `sample-data/`
  (gitignored).
- Test passwords must be obviously fake, such as `test-password`. If gitleaks
  flags a fixture anyway, add a `# gitleaks:allow` comment on that line, and
  say why in the commit message. Never allowlist a whole folder.
- Error messages may name input files. They must never include file contents.
- The repo is meant to be safe to publish. Pre-commit blocks archives,
  images, documents, `sample-data/`, home-folder paths and real email
  addresses (see the hooks table in `dev-docs/README.md`). Never weaken
  `.forbidden-paths` or `.gitignore-protected` to get a commit through.

## Conventions

- Python 3.11+, `ruff` for lint and format (config in `ruff.toml`).
- Keep source files under 600 lines. `hooks/scripts/check_file_size.py` warns at
  600 and blocks at 1000.
- Every behavior in the plan's test list gets a pytest test. Mark slow
  tests with `@pytest.mark.slow`, tests that need a real Tk display with
  `@pytest.mark.gui`, and skip `7zz` tests when the binary is missing. Both
  markers are deselected by `addopts`; run their suites with `-m`. The GUI
  controller is plain Python with no Tk import, so it is tested headlessly.
- If code and `SPEC.md` disagree, fix one of them in the same change. Do not
  leave the spec stale.
- Follow the plan lifecycle and doc gardening rules in
  [`dev-docs/README.md`](dev-docs/README.md). In short: tick a plan box only
  when the task is verified, archive finished plans, delete finished items
  from `TODO.md`, and log the work in `CHANGELOG.md` (user-visible) or
  `CHANGELOG.dev.md` (internal).
- When behavior changes, update whichever of `SPEC.md`, `AGENTS.md` and
  `user-docs/` describes it, in the same commit.
- Use Conventional Commit prefixes (`feat:`, `fix:`, `docs:`, `chore:`, `test:`).

## Agent tooling policy

- Search and read targeted files before requesting broad repository context.
- Use one primary code-intelligence/indexing tool per role or task.
- Prefer a CLI plus task-specific skill for batch work; use MCP when persistent,
  interactive state materially helps.
- Record decisions, changed files, verification, and next steps in
  `.context/handoff.md` before changing agents or IDEs.
- Keep credentials, generated indexes, and local agent state (`.agent-state/`)
  out of version control.
