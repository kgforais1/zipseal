# Developer changelog

Internal changes that users cannot see: harness, hooks, CI, tests, docs-only
edits and refactors. User-visible changes go in [`CHANGELOG.md`](CHANGELOG.md).

## [Unreleased]

### Added

- Microsoft Store MSIX packaging: Partner Center identity, manifest,
  staging, and asset rendering (`packaging/msix.py`, `packaging/windows/`), `makeappx`
  packing with cleanup, release-workflow MSIX artifact + unsigned
  test-identity install smoke, artifact ignore policy, and the Store runbook
  with a privacy page ([plan](dev-docs/plans/2026-12-27-windows-store-msix.md)).
  The Windows workflow rehearsal (run 52223483071) verified the MSIX build and
  test-identity install smoke; Store submission and clean-VM acceptance remain
  pending.
- Investigated distribution, signing and promotion options: Microsoft Store
  MSIX is the recommended Windows path (free account, Store re-signing, no
  SmartScreen prompt), with AppImageHub/AppStream, winget/Scoop and metadata
  as low-cost follow-ups; macOS signing/notarization is already in place,
  Flathub/Snap are deferred and EV certificates are not useful
  ([investigation](dev-docs/investigations/2026-12-26-distribution-and-signing.md)).
- `zipseal-gui --gui-smoke` drives the real Tk window through a synthetic
  create-and-reopen round trip with a random, never-printed password; the
  Linux (xvfb) and Windows frozen-artifact smokes run it in `release.yml`
  (macOS keeps `--self-test` because its runner has no window server).
- v0.4.0 prepared, tagged, published to GitHub and PyPI; the release docs now
  mark v0.4.0 as latest (Windows `v0.4.0+`) and record the deferred manual
  acceptance in `dev-docs/releasing.md`.
- Tests cover the remaining statement branches across `zipcheck.py`,
  `write.py`, `output.py`, `collect.py`, `verify.py`, `cli.py`, `gui.py`,
  `selftest.py`, `pipeline.py`, `plan.py` and `sources.py`; statement coverage
  rose from about 94% to about 99.9% and the gate moved from 90% to 99%
  ([plan](dev-docs/plans/archive/2026-12-24-test-coverage-and-e2e.md)). New
  end-to-end tests round-trip an archive through the GUI controller (unmarked,
  all matrix jobs) and through the Tk view under xvfb.
- `scripts/smoke_wheel.sh` smokes the built wheel through the installed CLI:
  `--version`, `--self-test`, then a real create/reopen round trip with the
  password passed only through `--password-env`. `ci.yml` and `release.yml`
  call it, and the frozen-app smoke steps log what they proved (artifact and
  shapes); `releasing.md` notes those apps ship only the windowed binary.
- `release.yml` gains `build-linux`: it builds in a digest-pinned
  `ubuntu:22.04` container on `ubuntu-24.04`, measures the glibc floor from
  the bundled Python/Tcl/Tk, packages an AppImage (pinned `appimagetool`
  checksum) and a `tar.gz`, and smoke-tests both under `xvfb-run` by
  launching the AppImage with `--appimage-extract-and-run` and the extracted
  tarball, then finding the `zipseal` window.
  `publish` collects the AppImage, tarball and `build-info-linux.json` into
  `SHA256SUMS`, the attestations and the draft release.
- A macOS freeze writes `dist/<version>/zipseal-gui-<version>-macos-arm64.dmg`
  (`hdiutil create -format UDZO`) containing `zipseal-gui.app` and an
  Applications symlink. `Info.plist` now includes the bundle id
  `io.github.kgforais1.zipseal-gui`, the generated `icon.icns`, the utilities
  category, the copyright line, high-resolution mode, and
  `LSMinimumSystemVersion` `11.0` (the pinned Python's Mach-O minimum; no
  macOS 11 machine is available, so that launch will not be done).
- A `build` dependency group pinned to `pyinstaller==6.22.3`, locked in
  `uv.lock`, for the frozen GUI executables; builds run as
  `uv run --group build` (plan: `dev-docs/plans/2026-11-02-gui-executables.md`).
- Artifact ignore rules for those executables: `.gitignore` and
  `.forbidden-paths` gain `*.dmg`, `*.msi`, `*.exe`, `*.AppImage` and
  `*.tar.gz`, and `.forbidden-paths` also gains `build/` and `dist/`, so a
  force-added build output cannot be committed.
  `tests/test_packaging.py` exercises the hook against a synthetic `dist/`
  artifact in a throwaway repository.

- `packaging/`: the pieces the test list can check without freezing an app:
  `run_gui.py` (the PyInstaller entry point, guarded so importing it opens no
  window), `build.py` (CPython 3.13.17 from python-build-standalone
  `20261021`, a version reader, the Info.plist and
  Windows version-resource substitution, the `.spec`'s `datas`, and a
  preflight that refuses any other interpreter), an empty macOS
  `entitlements.plist`, the Linux `zipseal-gui.desktop` and an executable
  `AppRun`, and `pyproject.toml`'s `[tool.basedpyright].include` plus the
  basedpyright hook now covering `packaging/`.

- `packaging/icons.py`: the icon rasters are now generated at build time from
  `src/zipseal/icon.svg` rather than checked in, so `*.png` stays a forbidden
  path and no raster enters the repository. The toolchain is one pinned
  `resvg` release (`v0.49.0`), fetched for the build host into gitignored
  `build/tools/` and sha256-checked before the archive is extracted or its
  binary executed: resvg publishes no checksum file with a release, so the
  three digests (macOS arm64, Windows x64, Linux x86_64) were computed from
  the downloaded assets. 0.50.0's Linux asset needs GLIBC_2.43, newer than
  the `ubuntu:22.04` build container; 0.49.0 needs 2.35. Pillow is the second pinned build tool -
  `pillow==13.0.0` joins `pyinstaller==6.22.3` in the `build` dependency group
  and `uv.lock` - and it packs the multi-size `.ico`; macOS `iconutil` builds
  the `.icns` for a macOS target only. Everything lands in `build/icons/`,
  where `icon.png` is both the fallback `gui_view.set_icon` reads when Tk
  cannot load the SVG and the Linux desktop icon. `packaging/build.py`
  generates those icons after the interpreter check and before the PyInstaller
  freeze; a missing `build/icons/icon.png` fails there with an explicit
  message. `--target` has to be the machine's own platform.
  `tests/test_packaging_icons.py` loads `icons.py` by path, the way
  `tests/test_packaging.py` loads `build.py`, and covers the checksum
  mismatch (the asset is deleted and never executed), the `.ico` packing
  (the output lands under the directory the
  function was given, never under `src/`) and that no test reaches the network;
  the `.ico` test needs Pillow, so it runs where the `build` group is synced
  and skips where it is not. The download speaks https only to GitHub's
  release hosts and unpacking writes the bare `resvg` binary, so `ruff.toml`
  does not suppress the fetch (`S310`) or extract (`S202`) checks for
  `packaging/**`. The release binaries are not static
  ones: the Linux asset links glibc, provided by the pinned build container,
  and the macOS asset links libSystem.

- `packaging/zipseal-gui.spec` and `packaging/build.py`'s freeze step: an
  onedir, windowed PyInstaller build of `packaging/run_gui.py` that bundles the
  SVG and the generated PNG under `_MEIPASS/zipseal/`, with `pytest`,
  `hypothesis`, `basedpyright` and `yaml` excluded, UPX left off, and no codesign identity.
  The spec loads `build.py` by path and reads its target and version from the
  environment `build.py` sets; only a `macos` target gets a `zipseal-gui.app`
  bundle. Before freezing, `build.py` opens and destroys a Tk root and fails
  unless the Tcl and Tk libraries resolve inside `sys.base_prefix`, so a host
  Tcl/Tk cannot reach the bundle. A missing display says to run under
  `xvfb-run` instead of looking like a broken Tcl/Tk. The version is checked
  before icons are generated. PyInstaller writes `dist/<version>.partial` and
  that replaces `dist/<version>/` only after the freeze succeeds, with
  `build/pyinstaller` as the work path. `--skip-sign`
  is required until signing exists. A `tests/test_packaging.py` case builds a
  fake `_MEIPASS` tree and asserts `gui.ICON` and its PNG sibling resolve
  inside it, and the freeze and preflight tests stub `subprocess` and
  `tkinter`, so no window opens and no PyInstaller run happens.

- `latest-deps.yml`: a weekly run (and on demand) that re-resolves uv.lock
  with `uv lock --upgrade` in the runner only, logs which versions moved, and
  runs the fast tests and basedpyright, so an upstream release that breaks
  zipseal shows up before the next lock refresh. The sync includes the
  `build` group, because basedpyright covers `packaging/` and Pillow is only
  there. A failing run is the notification, as in `dependency-audit.yml`.
- `tests/test_launcher.py` covers `zipseal-gui.command` (uv on and off
  `PATH`, a spaced clone path, a foreign working directory, no uv with
  Return or EOF) and `scripts/set-icon.sh`. `scripts/install.sh` now sets the
  launcher's icon ([plan](dev-docs/plans/archive/2026-10-18-gui-command-launcher.md)).

- `dependency-audit.yml`: re-runs ci.yml's uv.lock `pip-audit` weekly, so a
  new advisory fails a scheduled run on a quiet repo, and checks the
  SHA-pinned actions with zizmor's `known-vulnerable-actions` audit on PRs and
  weekly (Dependabot alerts never cover SHA-pinned actions).
- Shared core for both front ends (`Options` in `options.py`, `run_job` in
  `job.py`), so the CLI and the GUI cannot drift apart.
- A `Progress` protocol (`progress.py`) wired into `pipeline.write_archive`,
  `one_part`, the `write.py` chunk loop and the verify loop. The CLI's TTY
  progress lines are now one `Progress` implementation.
- GUI tests that run without a display: `tests/test_gui.py` drives the
  controller headlessly, and a `gui` pytest marker covers tests that need a
  real Tk window (deselected by default, run with `-m gui`).

- `release.yml` and `dev-docs/releasing.md`: the Phase 2 tag-to-release
  pipeline, macOS-only at M2. A `v*` tag re-runs ci.yml's gates, builds an
  unsigned `.app`, signs/notarizes/staples it in a separate `release`-environment
  job, then publishes a draft release with `SHA256SUMS`, build provenance and
  the build info. `dev-docs/releasing.md` records the account split (`kgrizz-git`
  pushes tags, `kgforais1` reviews — both the maintainer's, with the
  environment's live settings recorded after a UI edit), the `v*` environment
  and rulesets, the secret names, the rollback procedure and the acceptance
  checklist; `check-doc-freshness` now requires its `Last reviewed` marker.
  The plan's Phase 0 `packaging/` box is ticked, and Phase 2's
  environment/ruleset box is ticked on the maintainer's 2026-11-17 acceptance
  of a one-account control (both accounts are theirs). The six Apple secrets
  were stored 2026-11-18; the review changes are logged in the plan.

### Changed

- `--gui-smoke` clicks Create archive and runs the normal `View.run()` loop,
  and a timeout reports the deadline and last status.
- The Windows release smoke bounds `--self-test` and `--gui-smoke` at 120s.
- Pruned completed Windows-port items from `TODO.md`: the Windows GUI zip,
  the Windows backend, Windows CLI support and the Windows archive matrix
  have all shipped, and the stale draft PR #26 is closed.
- The whole fast suite runs on `windows-2025` x Python 3.11/3.13 in `ci.yml`
  and in the release gates, replacing the separate `check-windows` job. The
  POSIX-only tests carry per-test or per-module skips with reasons, and the
  triage is inventoried in
  [the packaging plan](dev-docs/plans/2026-12-23-windows-packaging.md).
- `release.yml` builds the Windows app (`windows-2025`), packs the zip, and
  smokes the extracted artifact (`--self-test`, then launch); `publish`
  attaches it with the other platforms' checksums, notes and attestations.
  The Windows icon and version resource are wired in the PyInstaller spec.
- `zipseal --self-test` (and `zipseal-gui --self-test`) checks an
  installation end to end: four archive shapes created, verified and
  reopened in memory in a temporary folder, with a random unprinted
  password. The frozen-app release smokes and the wheel smoke run it, the
  GUI tests run under xvfb in CI, and the CLI gained subprocess tests.
  See [the plan](dev-docs/plans/archive/2026-12-22-built-app-tests.md).
- The Windows backend now covers the output path too: `create_exclusive`
  creates with a protected owner-only DACL (read back and checked, deleted
  through the handle on failure), `open_for_verify` reopens without following
  links, `pread` is emulated with a restored position, and the path
  operations go through the `\\?\` prefix with a sharing-violation retry.
  The native security declarations moved to `_winapi_security.py`. A new
  `tests/test_windows_archive.py` covers the archive path on `windows-2025`
  (basic, split, hide-names, no-clobber, `--force` replace/rollback/read-only,
  hardlink publication, output-inside-input, long paths and the DACL).
- Test coverage is measured in CI: `pytest-cov` joins the `ci` group, a
  `coverage` job runs the fast suite with `--cov=zipseal`, and
  `[tool.coverage]` gates it at 90% (currently 94.4% on the measured subset).
  `gui_view.py` (needs a display) and the Windows-only modules (exercised by
  the `check-windows` job, which does not measure coverage) are omitted;
  `__main__.py` is exercised in-process by `runpy`. The omit list and its
  reasons are in `pyproject.toml`.
- The Windows backend now reads source bytes too (`read` over the CRT fd
  opened `O_BINARY`), so `sources.open_source`/`read_chunks` work on Windows
  with the same identity checks as POSIX. `pread` and `rewind` stay
  fail-closed until verification lands. Windows source tests cover
  junction/parent swaps, a directory read as a source, and handle leaks;
  the shared read-time size checks gained dynamic grow/shrink tests.
- `src/zipseal/fs_windows.py` (with the native declarations in
  `src/zipseal/_winapi.py`) implements the collection path of the backend on
  Windows: relative `NtCreateFile` opens from held directory handles,
  handle-based identity, `NtQueryDirectoryFile` walking with the live
  `dirnames` list, and reparse points never descended. `get_backend()` selects
  it on Windows, and `--follow-symlinks` raises a `UsageError` there. The
  remaining methods fail closed until their slices. `tests/test_fs_windows.py`
  covers it on the new `windows-2025` job. The spike probes share the native
  declarations with the backend.
- Collection now fails closed when a name listed as a file is a folder by the
  time it is stat'ed, instead of archiving the folder empty and losing its
  contents. This is shared code and applies to every platform.
- `ci.yml` gains `check-windows`: a `windows-2025` job running
  `tests/test_fs_windows.py` and `tests/test_collect.py` on pushes to `main`
  and on pull requests, so the new Windows backend is exercised. Windows-unsafe
  `test_collect.py` cases (mode synthesis, symlinks, special files, undecodable
  names) carry per-test `skipif`s with reasons.
- The filesystem operations used by collection, source opening, verification
  and output moved behind `src/zipseal/fs.py`: a `Backend` protocol with
  opaque handles and identities, and the POSIX implementation. Behaviour is
  unchanged; this is Slice 1 of the
  [Windows backend plan](dev-docs/plans/2026-11-21-windows-core-port.md).
  The native probe runs in `.github/workflows/windows-spike.yml` and its
  findings are recorded in the plan.
- CI, `release.yml` and `latest-deps.yml` retry the Linux 7-Zip/bsdtar
  `apt-get update && apt-get install` up to three times, and fail with an
  `::error::` annotation when `7z` or `bsdtar` is still missing afterwards.
  A partial apt refresh on `ubuntu-26.04` (2026-12-10) left
  `libarchive-tools` unresolvable and failed one test job before pytest;
  without the check the bsdtar tests would have skipped silently.
- The scanner tests split into `tests/test_shell_scanner.py` and
  `tests/test_shell_scanner_edges.py`, the `timeout` parser moves to
  `hooks/scripts/shell_timeout.py`, and the `env` option/utility handling
  moves to `hooks/scripts/shell_env.py` (with `SHELL_KEYWORDS` in
  `shell_words.py`), keeping every module and test file under the soft cap.
  The new modules are listed in the `check-pins` trigger.
- The shell scanner's three highest-complexity functions are split into
  focused helpers (`_prefix_from_expanded_word`, `_skip_redirection_token`,
  `_redirection_start`, `_heredoc_at`, `_skip_group`,
  `_invocation_argument_index`, `_index_after_word`) so CodeFactor stops
  reporting complex methods. No behavior change: 528 tests pass and the fuzz
  corpora are byte-identical. `mccabe` drops `_consume_command_prefix` from 23
  to 8 ([plan](dev-docs/plans/2026-12-06-shell-scanner-split-and-gaps.md)).
- `hooks/scripts/shell_scanner.py` splits into `shell_lex.py` (continuations,
  comments, tokenizing), `shell_heredoc.py` (arithmetic/conditional groups and
  here-documents), `shell_env.py` (`env -S` splitting) and `shell_commands.py`
  (command positions and wrappers). The scanner keeps the driver and the names
  `check_pins.py` imports. No behavior change: all 39 top-level definitions
  moved verbatim, and the `check-pins` hook now triggers on the new modules
  ([plan](dev-docs/plans/2026-12-06-shell-scanner-split-and-gaps.md)).
- CI-only tools (`pip-audit`, `pre-commit`, `zizmor`) move from inline `uvx`
  pins to a locked `ci` dependency group, run with
  `uv run --locked --no-build --group ci`; workflow syncs add
  `--no-install-project` where appropriate. `check-pins` rejects inline
  regressions, including shell-wrapped and PEP 503-normalized package names
  ([plan](dev-docs/plans/archive/2026-11-29-ci-tool-dependency-group.md)).
- `hooks/scripts/check_pins.py`: quoted shell operators stay arguments,
  keywords only mark command positions when valid, continuations do not join
  onto comment-only following lines, and redirections are skipped without
  ending `uvx` argument collection; pytest covers the cases.
- Review follow-up: backslash-escaped operator tokens, `command`/`env`/`exec`
  wrappers (including leading flags/assignments), PEP 508 extras, brace-group
  separators, `uv tool run` pins, more shell keywords, and quoted `uvx` names
  (97 `test_check_pins` cases).
- CodeRabbit follow-up: leading redirections before `uvx` keep command position;
  continuation joins only on a single unquoted trailing backslash (99 tests).
- Further CodeRabbit: `env -u` wrapper operands, double-quoted line continuations,
  here-document body skipping, and block-scalar leading-redirection fixture (103 tests).
- More CodeRabbit: `env -S` splits its operand into command words, here-strings
  (`<<<`) no longer start delimiter tracking, the `<<-` operator is read from the
  source so tab stripping works, and heredoc bodies are found before continuation
  and comment normalization so a quoted body keeps its backslash-newline
  (116 `test_check_pins` cases).
- More CodeRabbit again: the words `env -S` splits out are an argument vector,
  so a separator inside the operand stays an argument and `uv tool run` is still
  detected; an unquoted here-document body is matched against the joined
  logical line, so a continued body line that joins into the delimiter closes
  it; a shift operator inside an arithmetic expansion or command is not a
  redirection; and the here-document test now uses different pins inside and
  after the body (123 `test_check_pins` cases). `TODO.md` records the files that
  grew past the file-size caps for a later split.
- Review follow-up: `env -S` skips the options and assignments `env` reads
  before the utility, an unclosed `[[` no longer hides a later here-document,
  `<<-` strips the leading tabs of the first physical body line only, so a
  continued line keeps its tab and does not close the body, and an unclosed
  `((` abandons its line so a multi-line arithmetic expression cannot hide a
  later pin (127 `test_check_pins` cases).
- Review follow-up: a separator glued to a closing parenthesis starts a
  command again, so `((x=1)); uvx …`, `(true); uvx …` and `if (( … )); then
  uvx …; fi` report the floating pin Bash would run, while a quoted operator
  run stays one argument. The shell operator sets are compacted so
  `check_pins.py` stays under the 1000-line hard cap (129 `test_check_pins`
  cases).
- Review follow-up: the clobber (`>|`) and read-write (`<>`) redirections and
  an IO-number redirection prefix (`2>&1 uvx …`) no longer hide a following
  pin, and a clobber target that looks like a command (`echo a >|uvx …`) is
  no longer reported. All forms were confirmed against real Bash (131
  `test_check_pins` cases).
- Review follow-up: an IO number is only read when the digits are glued to
  the redirection operator, so a spaced, escaped or quoted digit word
  (`2 >f uvx …`, `\2>&1 uvx …`) is no longer reported, while glued forms
  keep being reported (`10>&1 uvx …`, `a;2>&1 uvx …`). 132
  `test_check_pins` cases.
- The shell scanner moves from `check_pins.py` (1000 lines, at the hard cap)
  into its own `hooks/scripts/shell_scanner.py`; `check_pins.py` keeps the
  pin policy and re-exports the scanner names the tests reach through the
  guard module. Behavior is unchanged.
- Review follow-up: token offsets can sit one character late, which hid a
  pin behind a quoted or backslash-escaped redirect target (`2>"f" uvx …`,
  `true;>"f" uvx …`) and behind a heredoc dash with a spaced delimiter
  (`<<- EOF uvx …`); tokens are now located in the source text before the
  quoting checks, the dash is consumed as part of the operator, and a
  leading IO number is restricted to redirections starting with `<` or `>`
  (`2&>f uvx …` is no longer reported). 136 `test_check_pins` cases.
- Review follow-up: a differential fuzz against real Bash caught two bugs in
  the dash fix and two older misses. An empty quoted delimiter (`<<-"" uvx
  …`) merges with the dash into one token, so the dash is only consumed when
  the source after it separates; an empty word after an IO number no longer
  crashes the hook; a brace is an ordinary argument word (`uvx } zizmor==1
  …`); and a variable command word (`$X uvx …`, unset `X` vanishes at run
  time) keeps the command position open. The check-pins hook now also runs
  when `shell_scanner.py` itself changes. 140 `test_check_pins` cases.
- Review follow-up: a glued quoted separator (`echo ok;"uvx" zizmor==1.2.3`)
  starts a command again — the separator is located in the source like the
  redirections are. A variable word keeps the command position open only
  when it is bare (`$X uvx …`), not glued (`$X-1 uvx …` runs nothing); an
  expanded `env -S` word that starts with `$` and a backtick substitution
  (`&grave;true&grave; uvx …`) do the same; and `exec -a` takes its operand.
  Known limits, accepted: a variable glued to a quoted command (`$X"uvx" …`)
  needs run-time expansion, and redirect targets the scanner cannot resolve
  (`2> $X`, `2>*(glob)`, `1<2`) are reported conservatively. 144
  `test_check_pins` cases.
- Review follow-up: the variable and substitution rules are bounded to whole
  words, because `$X-1`, `$$` and a backtick word glued to more text name
  programs that cannot run. A single-quoted `env -S` operand was never
  expanded by the shell and stays literal. A vanishing expansion glued to a
  literal command name (`$X"uvx" zizmor==1.2.3` and its backtick and braced
  forms) may itself run the pinned command and is reported. A double-quoted
  variable runs the next word through env when `X=env`, so it is reported
  conservatively, while a single-quoted or escaped dollar stays silent. A
  quoted `uv` still executes, so `"uv" tool run zizmor==1.2.3` is reported.
  A word-internal `#` no longer ends the scan: `echo $#;uvx zizmor==1.2.3`
  runs the pinned command. The remaining limits need run-time values:
  assigned command words like `X=uvx; $X …` and glued quoted commands other
  than `uvx`. 150 `test_check_pins` cases.
- Review follow-up: braced expansions with a default (`${X:-} uvx …`) keep
  the command position open, a `#` after a brace is a word character (Bash
  only starts a comment at a word that begins with `#`), the glued-uvx rule
  works after a separator (`echo ok;$X"uvx" …`) because the word source is
  widened both ways from the located position, `$#` no longer counts as a
  vanishing expansion, `env -S` quote detection skips extra spacing and an
  escaped dollar, and `uvx$X` reports the pinned command itself. Two claims
  were verified INVALID against real Bash and not changed: an escaped space
  before `#` (`echo \ #realcomment;uvx …` — the `#` is mid-word, Bash runs
  the pin, the scanner agrees) and `${X:-uvx} zizmor==1.2.3` (a run-time
  value: the word is the command itself). 156 `test_check_pins` cases.
- Review follow-up: the glued and suffix expansions are bounded the same way
  `EXPANSION_WORD` is: `$?`, `$#`, `$0`, `$$` and `${#X}` expand to a number
  or a program name and never vanish, so `uvx$? zizmor==1.2.3`,
  `uvx${#X} …` and `$#"uvx" zizmor==1.2.3` are no longer reported. A
  variable, a positional parameter `$1`-`$9`, `$@`/`$*`, `${X}` with an empty
  default, or a backtick substitution still vanish, so those glued words are
  still reported. 157 `test_check_pins` cases.
- Review follow-up: every word rule now shares `VANISHING_EXPANSION`. A
  double-quoted variable glued to the pinned word (`echo ok;"$X"uvx …`),
  repeated expansions (`uvx$X$Y …`), quotes between and around the parts
  (`uvx"$X"`, `"uvx$X"`) and a single-quoted prefix (`'uvx'"$@" …`) are
  reported, while `${#X}`, `${X:-""}` (a quoted default keeps a word) and
  `$0` stay silent, in the standalone rule, the glued rule, the suffix rule
  and the `env -S` gate alike. The word scan skips quoted runs, so a quoted
  operator inside the word no longer splits it, and the glued
  `env --split-string=`/`-S` spellings detect an escaped dollar. The
  round-8 claims that an escaped space before `#` hides a comment and that a
  `{` comment opener is misread were verified INVALID against real Bash.
  160 `test_check_pins` cases.
- Review follow-up: every expansion in a word may be empty, so a word made
  only of expansions and the pinned spelling now counts as the pinned
  command: `$X$Y uvx …`, `$X$Y"uvx" …`, `"uvx"$X …`, `u'v'x$X …`,
  `$X\uvx …` and `uvx$X$Y …` are reported. The `uvx` spelling allows quotes
  and escapes between its letters, glue allows an escaped character, and the
  standalone word allows repeated expansions. 161 `test_check_pins` cases.
- Review follow-up: `$!`, a command substitution (`uvx$(true) …`) and quoted
  or escaped glue all count now, while an escaped dollar (`uvx\$X …`) and a
  dangling backslash do not, `${#X}` and `$0` stay silent in every rule, and
  a word made only of expansions and the pinned spelling (`$1uvx$Y …`,
  `u${X}v${Y}x …`) is the pinned command. The word rules (token offsets,
  quoting, the expansion patterns) move into `hooks/scripts/shell_words.py`
  so every file stays under the 1000-line hard cap: `shell_scanner.py`
  keeps the scanning and `check_pins.py` the policy. 163
  `test_check_pins` cases.
- Review follow-up: a differential fuzz found split regressions, all fixed.
  A synthetic `env -S` word now advances one token instead of comparing
  shifted offsets (so `env -S "${X}uvx …"` reports), the word span returns
  the tuple its annotation promises (an empty word no longer crashes the
  hook), an unterminated quotation closes like Bash instead of dropping the
  whole line, a bare quoted spelling needs at least one expansion
  (`'"uvx' …` is silent), a literal empty `env -S` field is a vanishing
  word, and the synthetic glued word is bounded to a `uvx` skeleton after
  the expansions are removed. Substitutions that expand to nothing are
  skipped as words and as glued parts of arguments
  (`uvx $(true) zizmor==1.2.3`), an `env -S` operand spans a glued `$(…)`,
  and `$"uvx"`, `$''u"v"x`, `` uvx`true` `` and mid-word substitutions
  spell the pinned command. The 4025-case real-Bash corpus now reports every
  invocation Bash runs. 167 `test_check_pins` cases.
- Review follow-up: locale-quoted (`$"uvx" …`) and ANSI-C-quoted
  (`$'uvx' …`) spellings, double-quoted expansions glued to more text
  (`$Y$"uvx" …`, `"$@"$1 uvx …`), mid-word substitutions in quoted
  spellings (`$"u"v"x"'' …`) and expansions glued to a quoted operand word
  (`env -S ""$X"u"v"x$Yu …`) are now classified. The word source resolves
  the locale and ANSI-C wrappers to plain double quotes, the synthetic
  skeleton tries both name lengths per expansion (a name Bash terminated
  at a quote reads short), empty pairs vanish, and a trailing escape is no
  longer accepted in the bare spelling (a trailing backslash can never end
  a word). Every fuzz seed now reports every invocation Bash runs.
  171 `test_check_pins` cases.
- Review follow-up: a glued `-S` operand that vanishes leaves a bare `-S`
  in Bash's argv, so the next word is the operand and `env -S"$X" 'uvx
  zizmor==1.2.3'` runs the pinned command — the scanner now reads it that
  way. A trailing `-S`/`--split-string=` option with no operand no longer
  indexes past the end of the line. 174 `test_check_pins` cases.
- Review follow-up: a glued operand may hold several expansions separated by
  empty pairs or quotes (`env -S"$X""$Y" …`, `env -S$X''$1 …`) and the `-S`
  letters may carry quotes or escapes between them (`env "-S"$X …`,
  `env -\S"$X" …`); both spellings now take the vanishing-operand fallback,
  while a literal operand keeps its own quote. Confirmed against real Bash.
- Review follow-up: the next-word fallback is bounded to a real vanishing
  operand — the next token must not be a separator, redirection or IO
  number (`env -S"$X" ; uvx zizmor==1.2.3` reports again), and the glued
  source must be exactly one quoted expansion, so literal text glued after
  it (`env -S"$X"foo …`) takes no fallback. Confirmed against real Bash.
- Review follow-up: `--` in an `env -S` argument vector now ends option
  parsing, so a vanished glued operand followed by `--` exposes the pinned
  command (`env -S"$X" -- uvx zizmor==1.2.3`). Option-looking words after
  that marker remain the command rather than being consumed as env options.
  Confirmed against real Bash. 175 scanner tests.
- Review follow-up: after a split `--`, env assignments are skipped before
  marking the utility. Shell-only `exec`, `builtin` and keywords no longer
  expose a later pin, while the real `command`, `env` and `time` executables
  still do. Confirmed against real Bash.
- Review follow-up: an expanded empty `env -S` word no longer ends wrapper
  parsing before a later `--`; variables and empty substitutions in spaced or
  glued operands now expose the pinned command exactly as real Bash does.
- Review follow-up: spaces inside an unquoted glued command substitution
  (`env -S$( true ) -- …` and `env -S$(true ) -- …`) stay inside the
  expansion instead of being split as env operand whitespace. Confirmed
  against real Bash.
- Review follow-up: after a split `--`, only a plain word is marked as env's
  utility; separators, redirections, IO numbers and vanishing words retain
  their shell meaning. The word predicates move into `shell_words.py` to stay
  under the scanner file-size cap. Confirmed against real Bash. 176 scanner
  tests.
- Review follow-up: `time`, nested `env` and `command` inside an `env -S`
  argument vector retain the command position, including after a split `--`;
  shell-only builtins and keywords remain silent. Confirmed against real
  Bash. 177 scanner tests.
- Review follow-up: redirections between a vanished glued `-S` operand and
  its real operand are skipped as shell syntax, so `env -S$(true) >/dev/null
  -- uvx …` and IO-number variants report. Confirmed against real Bash. 178
  scanner tests.
- Review follow-up: the external wrappers `timeout 5 uvx …` and `nohup uvx
  …` retain the pinned command position. Confirmed against real Bash. 180
  scanner tests.
- `Progress` gains `part_verifying`; `verify_part` reports plaintext byte
  progress through it, the GUI throttles it and shows a verification status,
  and the CLI ignores it. Tests cover core ordering, cancellation cleanup,
  hide-names totals, zero-byte parts, GUI throttling, and view status
  ([plan](dev-docs/plans/archive/2026-11-28-gui-cancel-verification.md)).
- PyPI Trusted Publishing: `.github/workflows/pypi.yml` builds `uv build`
  on a published release or explicit dispatch (never on a tag push), gates
  the upload behind the `pypi` environment, and publishes with PEP 740
  attestations. `ci.yml` builds and smokes the wheel; `pyproject.toml` gains
  the PyPI readme, URLs and classifiers. The first upload completed
  2026-11-28 in run 46201930145; the pending publisher converted to a normal
  publisher. The v0.3.0 page uses the tag's simpler metadata; the new
  metadata applies to the next tag
  ([plan](dev-docs/plans/2026-11-02-gui-executables.md)).
- v0.3.0 published on 2026-11-24. Docs mark it released, replace the temporary
  "until v0.3.0 is published, use the CLI" wording with an explicit statement
  that the CLI/source install remains available, and remove the CHANGELOG
  draft note. The v0.3.0 draft acceptance repeat and the approved v0.3.0
  macOS deviation (no new manual launch; DMG `5010da06…`) are recorded in the
  plan and release runbook; the strict clean-VM and M2 manual checks remain
  open.
- Release prep for v0.3.0: version bump, Linux download docs/glibc 2.35,
  Windows deferral, and the Phase 5 close-out. The tagged draft acceptance
  passed on 2026-11-24; the strict clean-VM check remains open.
- The Linux GUI acceptance for v0.3.0 is recorded as an accepted
  clean-container deviation: the rehearsal tarball added `/work/input`,
  generated a password, wrote a one-part AES-256 archive, and `7z t` reported
  `Everything is Ok` with the generated password (2 files, 48 bytes); `7z l`
  listed both files. The AppImage launched via `qemu-user-static`. The strict
  clean-VM check remains open.
- Phase 5 app docs: a downloads table and Linux first-run/FUSE notes, a new
  `user-docs/troubleshooting-app.md`, and `AGENTS.md`/`SPEC.md` updates. The
  docs record the glibc 2.35 floor and the deferred Windows build.
- The Linux rehearsal passed on 2026-11-22 (run 45077481075): `build-linux`
  built the AppImage and tarball, both smoke tests found the `zipseal` window,
  and `build-info-linux.json` reports `GLIBC_2.35`, Tk 9.0, Python 3.13.17
  and PyInstaller 6.22.3. The Phase 4 build, AppDir and smoke boxes are
  ticked; manual acceptance and Linux docs remain.
- The manual-acceptance gate now means no **user-installed** Python on `PATH`
  (no uv-managed, pyenv or Homebrew interpreter). Apple's `/usr/bin/python3`
  may be present: it ships with the OS and is not a user install. A clean
  Standard second account is the macOS clean environment, as the plan's M3
  milestone already allowed, so acceptance needs no separate hardware.
- Dependabot groups minor and patch version updates per ecosystem. The 0.x
  uv dependencies (`stream-zip`, `stream-unzip`, `uv-build`) stay individual
  because a 0.x minor bump may be breaking.
- CI validates `.github/dependabot.yml` with the `check-dependabot`
  pre-commit hook, which checks the vendored SchemaStore schema offline.
- Dependabot version updates for uv and GitHub Actions now run monthly, on
  the 22nd at 16:00 America/New_York, with a 7-day cooldown. Security updates
  are unaffected. The weekly dependency audit keeps its Thursday schedule.

- Every `uvx` call in `ci.yml` and `dependency-audit.yml` now passes
  `--no-build` and pins an exact version (`pip-audit==2.10.1`,
  `pre-commit==4.7.0`, `zizmor==1.31.0`). `--no-build` stops uv from falling
  back to an sdist build, which executes a package's PEP 517 backend at
  install time; the pins stop an unreviewed upstream release from reaching CI.
- ci.yml's audit job writes its requirements file to `$RUNNER_TEMP` instead of
  the shared `/tmp`.
- All three ci.yml jobs set `timeout-minutes`, which dependency-audit.yml
  already did. The 6-hour default let a hung `apt-get`, `brew` or PyPI call run
  until GitHub killed it.
- `pipeline.py`, `write.py` and the test helpers take `Options` instead of an
  `argparse.Namespace` (plan: `dev-docs/plans/2026-10-10-gui.md`).
- All four `.pre-commit-config.yaml` hook revs are pinned to commit SHAs (with
  the release tag kept as a comment), and two that had drifted are bumped
  (gitleaks v8.30.0 to v8.30.1, ruff-pre-commit v0.16.10 to v0.17.1). A tag can
  be moved; a SHA cannot (plan:
  `dev-docs/plans/archive/2026-10-15-sha-pin-ci-tooling.md`).
- All five `setup-uv` steps pin `version: "0.12.24"`. The input was unset, so
  every run resolved to `latest`.
- New `check-pins` policy hook: hook revs must be full SHAs (except
  `local`/`meta`) with tag comments, `setup-uv` steps must pin an exact
  `x.y.z` version, and remote `uses:` refs must pin full SHAs. It runs via
  `uv run python`, so PyYAML joins the `dev` group.
- `tests/test_check_pins.py`: 46 pytest cases covering the guard's fixture
  matrix (all three rules) plus quoted and multi-line `rev` layouts and
  case-varied `setup-uv` refs, so later edits cannot silently break it.

### Fixed

- Same-size source rewrite tests write replacement bytes with `write_bytes`,
  so Windows text-mode newline translation cannot change the file size and
  trip the size check before the modification-time check.
- `release.yml`'s `check-audit` ignores the build-only Pillow advisory
  GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940 (no fixed release yet; zipseal only
  opens its own rendered PNGs) and fails the job on or after 2027-03-01 so the
  ignore cannot outlast a fix.
- `check-pins` scans the substitution in a case arm whose pattern is quoted
  (`case x in "x") "$(uvx …)";; esac`). The quote delimiters are now part of
  the token walk, and a glued `)` counts as a case-pattern terminator only
  inside `case … esac`, so the pattern is not mistaken for a stray shell token
  while `echo "x") …` (a syntax error) still stays silent. The case context
  carries across physical lines, and a quoted `"case"` does not create it; the
  nesting is a depth counted only at command positions, so a nested case's
  `esac` or an arm word/assignment named `esac` does not close the outer
  statement. Reserved words open a command only at a command position, so
  `if case …` and `while case …` are recognised while `echo then esac` does
  not move the depth. A command substitution is one opaque word, so the word
  after it is an argument (`x) $(printf echo) esac ;;` keeps the case open),
  and pattern text such as `(esac)` is not a command position; the line is
  masked once per line, so a long case-heavy line stays linear.

- The pin guard scans substitutions wherever they run: `$( … )` inside double
  quotes (`echo "$(uvx …)"`), backticks at a command position or inside an
  argument (`echo \`uvx …\``), and assignments (`x="$(uvx …)"`), while single
  quotes and escaped `\$(`/`` \` `` stay literal (a line with an unquoted
  `\$(` or a standalone stray `)` is a Bash syntax error, so it stays
  silent); a case pattern's `)` no longer hides the arm's substitutions, and a
  substitution's own quotes are tracked separately from the outer line; a nested quoted or backtick
  substitution is followed too, including one inside arithmetic
  (`$(( $(uvx …) + 1 ))`, and `$(( '$(uvx …)' ))`, where arithmetic treats the
  quotes as ordinary characters) in code and in a heredoc body, where the
  substitution's own quoting still applies. `sudo` and `doas` are
  followed like the other wrappers, including their option operands and
  quoted names.
- The pin guard follows the remaining shapes the review found: a `v`-prefixed
  or `===` (PEP 440 arbitrary equality) version (`uvx pre-commit==v4.7.0`,
  `uvx pre-commit===4.7.0`, both normalised by uv),
  `uv >/dev/null tool run …` with redirections between the words, and env's
  long options that take a separate operand (`env --unset FOO uvx …`,
  `--chdir`, `--argv0`). A command substitution in an unquoted here-document
  body is scanned (the body still expands it), while literal body text and
  quoted bodies stay silent. A `timeout` prefix word that contains a runtime
  expansion is now fail-closed: the pin it could run is reported instead of
  assumed away, and the duration that follows accepts every spelling
  `strtod` parses (`1e1`, `0x10`, `.5e1`, `0xd`) and treats infinity, overflow
  and NaN as durations (including `nan(…)`), so the following command is
  checked on both GNU and BSD `timeout`; digit separators and unparseable
  words remain excluded. A `#` inside a `${…}` parameter expansion is no
  longer mistaken for a comment, even after a space. The hook resolves its targets from the checkout that contains
  it, and a workflow naming a deleted `.github/uv.toml` is reported (from
  parsed YAML, so a comment or script text cannot select the file).
- `check-pins` now checks every repository file its rules cover on each run
  (the config, `.github/uv.toml` and every workflow) instead of only the paths
  pre-commit passes. A change to a shell-scanner helper used to run a hook
  that checked nothing, and the hook no longer reads a path taken from its
  arguments (SonarCloud's path-traversal flow). A quoted PEP 508 pin with
  spaces around `==`
  (`uvx "pre-commit == 4.7.0"`) is now reported. `env -S` splits on GNU's
  `\_` separator, commands inside a `$( … )` argument are scanned for their
  own pins, and backslash-newline joining now happens before comment
  detection, so `#` inside a continued word stays part of the argument.
  Only a version-like string (a leading digit) counts after `==`, so
  `uvx "pre-commit ==="` is silent. A test asserts every
  `hooks/scripts/shell_*.py` is in the hook's `files:` filter, so a new
  scanner module cannot skip the hook, and nested command substitutions are
  followed 100 levels deep.
- `check-pins` no longer crashes on a quote-prefixed split option
  (`env ""-Sx …`), and follows a `timeout` prefix whose expansion carries a
  glued literal (`timeout $(true)5 uvx …`, `timeout $(true)-k 1 5 uvx …`,
  `timeout -k $(true)1 5 uvx …`): the word is opaque, so numeric prefix words
  are skipped and the first real command word is reported. A word made only of
  expansions (`$(true)$X5`) can vanish, and an arithmetic expansion
  (`$((1))`) is the duration.
- `check-pins` no longer scans a here-document body that follows
  `(( … ); cmd <<EOF`: an unclosed `((` with a `;` at its own level is nested
  subshells, not arithmetic, so the `<<` opens a real heredoc. A `;` inside
  `$( … )` is still legal arithmetic, and an unclosed `((` with no `;` (a
  multi-line arithmetic command) still abandons the line.
- `check-pins` reads `env`'s utility as a binary name: after `env`'s options
  end (including after `--`), a shell-only word (`exec`, `builtin`, a keyword)
  or an option-looking word is not a command, so `env -- exec uvx …`,
  `env -S "--" 2>&1 exec uvx …`, `env -S "" exec uvx …` and
  `env -S '-- -u HOME uvx …'` stay silent, while assignments, redirections,
  `time`, `command`, `timeout` and `uvx` still report, including when a
  redirection or a vanished word sits between env's options and the utility
  (`env -S '' 2>/dev/null -- uvx …`, `env 2>/dev/null -S 'uvx …'`,
  `env $X -- uvx …`). An assignment before `--` makes `--` the command name
  env tries to exec (`env X=1 -- uvx …` stays silent).
- `check-pins` sees wrappers whose name is quoted or partly quoted (`"env"
  uvx …`, `e"nv" …`, `"timeout" 5 …`, `"exec" …`, `"command" …`,
  `"time" …`): quoting suppresses syntax, not command lookup. `builtin` now
  resolves only builtin names, so `builtin uvx …` and `"builtin" uvx …` stay
  silent while `builtin command uvx …`, `builtin exec uvx …` and
  `builtin builtin …` still report. The `time` keyword accepts `-p` and `--`
  (also together, and including inside an `env -S` vector); a quoted flag is
  the command word, not an option.
- `check-pins` follows `nohup` and `timeout` inside an `env -S` argument
  vector, including the shell-single-quoted operand that `env` still splits
  (`env -S 'timeout 5 uvx …'`) and a nested split option
  (`env -S "-S uvx …"`, `env -S "-S -S uvx …"`, `-S --` and
  `--split-string=…`), including a split that expands to nothing (which used
  to raise `IndexError`). `exec` and `builtin` stay binary names there, and
  `env`'s own quoting still keeps one word.
- `check-pins` now sees the pin behind the `timeout` forms real Bash
  accepts: `-k 10`/`-k10`, `-s KILL`/`-sKILL`, `--kill-after=2`/`--kill-after
  2`, `--signal=KILL`, `--foreground`, `--preserve-status`, `-v`, `-f`, `-p`,
  `--`, a redirection before the duration, and a word that vanishes at run
  time before it (`timeout $(true) 5`, `timeout $X 5`, `` timeout `true` 5 ``,
  with quotes and escapes respected inside the substitution). A quoted empty
  argument, an arithmetic expansion (`$((1+1))`, including the `$((true) )`
  spelling that Bash reads as a command substitution) and a missing duration
  stay silent, and a `;` after `timeout` no longer swallows the next command.
  `_locate_token` also stops indexing from the end of the line for a synthetic
  `env -S` token
  ([plan](dev-docs/plans/2026-12-06-shell-scanner-split-and-gaps.md)).
- The release pipeline's `setup-uv` pin moves from uv 0.12.24 to 0.13.9.
  0.12.24's embedded Python manifest stops at 3.13.16 while `BUILD_PYTHON`
  is 3.13.17, so the first rehearsal failed `check-hooks` and
  `build-macos`/`sign-macos` would have failed too. The version now lives
  once in `.github/uv.toml` (`required-version = "==0.13.9"`); every
  `setup-uv` step passes `version-file: .github/uv.toml`, and `check-pins`
  rejects a step that omits it, names another file, sets both keys, or pins
  a range. The re-run on 2026-11-19 (run 44590496069) passed `check-hooks`,
  `check-test`, `check-audit` and `build-macos`; `sign-macos` and `publish`
  were skipped as designed.
- A macOS freeze that cannot remove a leftover `.dmg-staging` exits with
  `SystemExit` instead of a traceback. Packaging tests that drive `main`
  stub an arm64 machine, so Linux CI still reaches PyInstaller.
- The macOS freeze unlinks a symlink planted at the disk image path before
  `hdiutil` runs, so `hdiutil -ov` cannot write through to the link's target;
  a staging copy failure is a `SystemExit` that deletes the partial tree and
  keeps the published app; a `.dmg-staging` cleanup failure after a good image
  fails the build instead of publishing; and a non-arm64 Mac is refused before
  icons or PyInstaller with the same arm64 message `make_macos_dmg` uses.

- A macOS disk image is written into `dist/<version>.partial`, and that tree
  replaces `dist/<version>/` only after `hdiutil` succeeds. A failed image
  deletes the partial tree and leaves the previous freeze in place. The image
  is refused when its directory is not named `<version>` or `<version>.partial`.
  A leftover `.dmg-staging` entry, or a disk image that is not a file, is
  removed as a file, directory, or symlink without following the link.
- `packaging/build.py` checks `--version` before it generates icons or runs
  PyInstaller, and it only publishes `dist/<version>/` after the freeze
  succeeds. A version with a slash, `..`, or a non-ASCII digit is rejected.
  A failed freeze deletes its partial tree instead of replacing a finished
  app. Moving the previous tree aside, or putting it back when the new tree
  cannot take its place, exits with `SystemExit` rather than a traceback.
  An interrupted publish leaves that tree at `dist/<version>.previous`; the
  next run restores it when `dist/<version>/` is missing, and does not delete
  it first. A backup that cannot be removed gets the next suffix above any
  backup still present, so a missing older `.previous` is not reused. Recovery
  restores that highest suffix, so a touched or older `.previous` cannot beat
  a later `.previous-N`. Removing the backup after a
  successful publish does not fail the build. The PyInstaller and resvg
  `subprocess.run` calls are argument lists, and each carries a `nosemgrep`
  for OpenGrep's dangerous-subprocess rule so that false positive does not
  fail the Sourcery check. The spec calls `resolved_data_files()`, so the paths
  PyInstaller receives are absolute.
- A Tk preflight with no display names `xvfb-run`. The Linux container is
  what provides that display; macOS and Windows do not need it.
- `gui_view.set_icon` keeps the `PhotoImage` on the window, so a PNG (or SVG)
  icon is still there after `set_icon` returns.
- Packaging icon tests live in `tests/test_packaging_icons.py`, and the
  backup-order cases live in `tests/test_packaging_publish.py`. Each of those
  files, and `tests/test_packaging.py`, stays under the 600-line soft cap.
  The network-free icon test no longer fails on a host with no pinned resvg.
- `packaging/build.py` rejects a `--target` that is not the build machine.
  PyInstaller freezes the OS it runs on, so a mismatched target stopped
  before icon generation.
- Packaging tests that check a created file's mode keep the exact `0o600` and
  `0o755` bits on POSIX. On Windows they only require the file to be
  writable, because `chmod` there cannot set those bits.
- `packaging/icons.py` no longer accepts a path on the command line, and it
  no longer calls `urlopen` or `extractall`. Those were the Sonar security
  findings (a CLI path reached the unpack and `resvg`'s arguments) and the
  CodeFactor finding (an open URL with no scheme check). The download stays
  on https to GitHub's release hosts, and an archive contributes only its
  bare `resvg` or `resvg.exe` member.
- The basedpyright pre-commit hook runs `uv run --group build`, so the
  type check sees Pillow. A plain `uv sync` still omits the build group.
- `latest-deps.yml` syncs the `build` group before basedpyright. Both weekly
  Python jobs typecheck `packaging/`, which imports Pillow, and the
  typecheck step passes `--no-sync`, so it cannot install that group itself.
- `dependency-audit.yml` no longer prints advisory text unescaped. A newline in
  a GitHub advisory description used to end the `::error` annotation, and the
  rest of the text was parsed as runner commands.

## [0.1.0] - 2026-10-08

### Added

- Agent harness: `AGENTS.md`, `CLAUDE.md` pointer, `.gitignore`, `ruff.toml`.
- Pre-commit hooks: gitleaks, file hygiene, ruff, markdownlint, and the repo
  policy checks for file size, doc freshness and `TODO.md` size.
- `user-docs/` and `dev-docs/` folders, with plan lifecycle guidance in
  `dev-docs/README.md`.
- `TODO.md` for future work.

### Changed

- Applied the 2026-10-08 Grok 4.7 review to `SPEC.md` and the v1 plan:
  central-directory reservation in admission, explicit `ZIP_32`/`ZIP_64`,
  source-size checks, outer-layer overhead for `--hide-names`, rename only
  after every part verifies, and AE-2-only verification. Evidence is in
  `dev-docs/investigations/2026-10-08-stream-zip-spike.md`.
- Applied the 2026-10-08 Codex review to `SPEC.md` and the v1 plan: zlib's
  deflate bound, outer-layer bound, no-clobber publication with `--force`
  backups, source identity checks, Zip64 entry-count switch, structural
  verification, DOS-only timestamps, and `getpass` echo fallback.
- Applied the 2026-10-08 Muse Spark harness review: hooks match whole path
  segments, the freshness hook rejects malformed and future dates, the TODO
  hook checks only root `TODO.md`, a root `README.md`, and clearer
  `AGENTS.md` doc-update and test-password rules.
- Applied the 2026-10-08 re-reviews: a `--force` commit point, 64-bit
  methods for directories, full central-entry verification, two symlink
  traversal policies, `O_NONBLOCK` leaf opens, directory identity checks,
  and an empty-part pre-check. The TODO hook now checks `TODO.md` when run
  without arguments, and the freshness hook rejects trailing junk after the
  date.
- Phase 1 scaffold: `pyproject.toml` (uv, `src/` layout, `zipseal` console
  script), `errors.py`, `sizes.py`, `passwords.py`, the full argparse CLI,
  pytest markers, and a `basedpyright` pre-commit hook. 48 tests.
- Phase 2 collect: `collect.py` walks inputs through held directory
  descriptors with `os.fwalk`, records the identity chain of every entry,
  applies excludes, symlink policies, special-file skips, empty folders,
  NFC names, casefold collisions, timestamp clamping and output-in-input
  skipping. `--dry-run` lists entries. 66 tests.
- Phase 3 single archive: `plan.py` bounds (framing measured against
  stream-zip in tests), `sources.py` descriptor-based reads with identity
  checks, `write.py`, `verify.py`, `zipcheck.py` structural verification,
  and `output.py` no-clobber publication with `--force` backups. Fixed
  non-ASCII passwords, which stream-zip encodes as Latin-1. 110 tests.
- Phase 4 split: exact compressed-byte counting (design A, recorded in
  `dev-docs/investigations/2026-10-08-part-admission.md`), the §6.2
  admission rule, part rollover, `--order size` first-fit-decreasing, the
  empty-part pre-check, and a runtime check that predicted part sizes equal
  written sizes. `hypothesis` property test over random sizes and caps.
- Phase 5 safe writes: failure, interrupt, disk-full, `--force` rollback and
  commit-point tests. Source read errors now name the source file.
- Phase 6 and manifest: `plan.Layout` frames plain or nested parts; the
  outer layer is reserved with zlib's bound over the whole inner zip; both
  layers have exact runtime size accounting; verification decrypts the outer
  entry, streams the inner zip through `stream-unzip`, and parses its
  central directory from the retained tail. 147 tests.
- Phase 7 (partial): progress lines on a TTY, user docs (quick start, CLI
  reference, opening archives, security), root README, and slow tests for a
  file over 4 GiB and 10,000 small files.
- 7-Zip interop tests (`tests/test_sevenzip.py`), run against 7-Zip 26.04.
- Data hooks for publishing safely: forbidden tracked paths, protected `.gitignore` rules, and a home-path and email scan.
- MIT license. GitHub Actions CI: pre-commit hooks, tests on Linux and macOS with Python 3.11 and 3.13 (including 7-Zip and bsdtar interop), and a pip-audit dependency audit. Dependabot for uv and Actions.
- Applied the GLM 5.3 review of PR #1: see the plan's review log. 159 tests.
- Applied the kg-pr-review (DeepSeek) review of PR #1: the data hooks now fail closed outside a git repository, and only `noreply@anthropic.com` is allowlisted, not the whole domain.
- Applied the CodeRabbit review of PR #1: Actions pinned to commit SHAs (checkout v7.0.1, setup-uv v10.2.0), NUL-delimited `git ls-files` in the forbidden-paths hook, file-versus-folder collision detection, part numbers wide enough to sort past 999 parts, safer sample cleanup, and docs that no longer put the password on a `tar` command line.
- Applied the second CodeRabbit review: `persist-credentials: false` on every checkout, and the forbidden-paths hook decodes `git ls-files -z` output like the filesystem, so non-UTF-8 names are checked instead of crashing it.
