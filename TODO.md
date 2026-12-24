# TODO

Last reviewed: 2026-12-24

Future work only. Each item is something nobody has started or finished.

When an item is done, delete it from this file in the same commit. Log the
work in `CHANGELOG.md` if users can see it, or in `CHANGELOG.dev.md` if they
cannot. Never mark items `[x]` here, and never keep a "done" section.

An item that needs more than a few lines of thought gets a plan in
`dev-docs/plans/`. Link it from the item.

## Next

- Nothing scheduled. Pick from Later.

## Later

- Add drag-and-drop to the GUI via `tkinterdnd2` ([GUI plan](dev-docs/plans/2026-10-10-gui.md)).
- Ship the Windows GUI as a downloadable zip once the core filesystem port
  lands. The macOS and Linux apps are covered by the executables plan; the
  CLI remains source-installable from GitHub with `uv tool install`.
  ([executables plan](dev-docs/plans/2026-11-02-gui-executables.md),
  [Windows port plan](dev-docs/plans/2026-11-21-windows-core-port.md)).
- Port the core's filesystem layer to Windows before shipping the Windows
  GUI: the `collect`/`sources`/`verify`/`output` paths use POSIX-only
  `O_DIRECTORY`, `O_NOFOLLOW`, `dir_fd` and `os.fwalk`, so the Windows app
  launches but cannot create archives. A production-parity backend
  abstraction is estimated at 15–26 person-days (3–5 focused weeks); a weak
  stdlib prototype is not shippable under the current security claims.
  PR #26 is the draft build half; see
  [the plan](dev-docs/plans/2026-11-21-windows-core-port.md) and
  [the investigation](dev-docs/investigations/2026-11-21-windows-core-portability.md).
- Reject archive path components that end in a dot or a space on Windows:
  extraction normalises them, so a name like `report.` can collide with
  `report` and round-trip wrongly. The collision check only folds case today.
  Do it in `collect._check_collisions` (shared, so it also covers a macOS
  archive opened on Windows), with a clear error.
- Bound or cancel directory enumeration on a disconnected UNC share:
  `NtQueryDirectoryFile` waits synchronously on the SMB server, so collection
  can hang for the OS retry period. A cancellable wait or a preflight
  reachability probe would give a bounded failure.
- Make the CLI exit with a clear "Windows is not supported yet" message
  instead of raising `AttributeError` from the POSIX-only filesystem layer
  when a Windows user tries to create an archive. The README now states the
  limit; a startup guard would be kinder. Do it with
  [the port](dev-docs/plans/2026-11-21-windows-core-port.md), or sooner if a
  Windows user reports the traceback.
- Ship Linux arm64 and Windows arm64 GUI executables once someone asks —
  deferred as non-goals in the
  [executables plan](dev-docs/plans/2026-11-02-gui-executables.md), where the
  research already exists: free `ubuntu-24.04-arm` and `windows-11-arm` runners
  for public repos, PyInstaller aarch64 Linux wheels and native Windows-arm64
  support. Do Linux arm64 first (no emulated fallback — x86_64 artifacts do not
  run there; start with the `.tar.gz` because aarch64 AppImage tooling is thin).
  Windows on ARM already runs the x64 zip via Prism emulation; a native build
  mainly needs a check that the arm64 python-build-standalone ships Tcl/Tk.
  Manual acceptance is possible with Windows 11 ARM under Parallels on the
  Apple Silicon Mac.
- Detect a source rewritten in place to the same size between collection and
  reading: identity and size still match, the writer hashes the new bytes and
  verification agrees with them, so nothing fails. Record each file's mtime at
  collection and compare it (plus size) when opening, or hash the source once
  during collection. `SPEC.md` §6.5's "A source that changes between
  collection and reading stops the run" is broader than what is enforced.
- Add an output-parent swap test and Unicode names to the round-trip strategy:
  both were left open in
  [the built-app tests plan](dev-docs/plans/archive/2026-12-22-built-app-tests.md).
  macOS normalises names on disk, so the Unicode case needs care.
- Finish the CLI end-to-end tests for the process contract (`--force`,
  `--no-verify`, partial failures): `tests/test_cli_process.py` now covers
  `--version`, `--self-test`, a usage error, a missing input, no-TTY stdin
  and the generated-password streams
  ([plan](dev-docs/plans/archive/2026-12-22-built-app-tests.md)).
- Remove the temporary `--ignore-vuln CVE-2026-137940` from `release.yml`'s
  `pip-audit` once Pillow ships a fix for GHSA-rr9w-vmjp-9cg9 (ImageMath
  `INT32_MIN / -1` on a crafted TIFF). Pillow is build-only here (it packs
  the app's own SVG rasters into the `.ico`) and 13.0.0 is the latest release
  with no fix yet. The workflow's expiry guard fails on or after 2027-03-01 so the
  ignore cannot be forgotten; Dependabot's security updates will open a Pillow
  bump PR when a fixed release exists.
- Run the manual Windows 11 VM acceptance for the unsigned Windows zip
  (download, unzip, run, create with a generated password, open in 7-Zip),
  then record the date and Windows version in `dev-docs/releasing.md`
  ([packaging plan](dev-docs/plans/2026-12-23-windows-packaging.md)).
- Add a kill-mid-write test (SIGKILL, not `KeyboardInterrupt`) proving that,
  during the write phase, no part of this run is published under its final
  name and the next run stops on the leftover `.temp` file, as SPEC §6.8
  requires, once a way to kill a child deterministically exists. (With
  `--force`, old final-named parts remain until publish.)
- Run the full Windows archive path once Slice 4 lands: create, verify and
  open on `windows-2025` (the current job only collects and reads sources).
- Raise the coverage gate from 90% toward the measured total (about 95%)
  once the remaining lines have tests (statement coverage; enabling
  `branch = true` would be a separate decision). The weakest modules are
  `zipcheck.py` (mid-80s), `output.py` (about 89%) and `collect.py` (about
  92%); the hypothesis-driven roundtrip tests make per-file figures vary a
  little per run. `pytest-cov` and the threshold live in `pyproject.toml`; the
  `coverage` job enforces them.
- Consider `--format 7z`, `--oversize=volumes` and `--tight` (`SPEC.md` §6.2, §6.4, §6.7).
- Run the `7zz` interop tests on Linux: the `ubuntu-latest` image's `7zip`
  package ships `7z`, `7za` and `7zr`, not `7zz`, so `tests/test_sevenzip.py`
  skips on Linux and only macOS (`brew install sevenzip`) runs it. Either
  fetch a pinned `7zz` for Linux CI or prove `7z` handles the same AES zip
  and switch the tests to it.
- Split the files that grew past their caps so the file-size hook stops
  warning: `packaging/build.py` (692 lines), `tests/test_check_pins.py` (644
  lines) and `tests/test_packaging.py` (654 lines) by responsibility, and
  split `dev-docs/plans/2026-11-02-gui-executables.md` (1149 lines) into
  phased plans that link to each other, as `dev-docs/README.md` asks. The
  shell scanner is already split; every module is under 600 lines.
- The `check_pins.py` scanner cannot tell an unclosed `((` arithmetic command
  from an unclosed `((` subshell, so it abandons that line instead of reading
  its `<<` as a here-document. A here-document inside such a subshell is
  therefore read as code and can report a pin that never runs. Teach the
  scanner that a `((` group holding a `;` is a subshell, or track the group
  across lines, so the body is skipped.
- The `check_pins.py` shell scanner still has documented long-tail
  divergences from Bash, verified against Bash 5.3 and GNU coreutils:
  an unmatched backtick, an unclosed `$(` or another unparseable
  parenthesised line (for example `case x in (x $(uvx …);; esac`) reports a
  later pin that never runs, because the report is conservative on a line
  Bash rejects; `setsid`, `stdbuf` and `flock`
  before `uvx` are not followed;
  the arithmetic-command form `(( '$(uvx …)' ))`, which Bash runs, is not
  scanned (the `$(( … ))` form is), and a case pattern written with a space
  before its `)` (`case x in "x" ) "$(uvx …)";; esac`) hides the arm's
  substitution because the `)` looks like a stray token. The case nesting is
  tracked as a depth, and `case`/`esac` count only at a command position, so an
  arm word or assignment named `esac` and a nested case's `esac` do not clear
  the outer context. A bare `case` that is not a real case statement (missing
  `in`/`esac`, `case` as an argument, a reserved word as a pattern) still makes
  an unparseable line report conservatively; `env X=1 -S 'uvx …'`,
  `env -S 'X=1 -- uvx …'`, `timeout -k $X 5 uvx …`
  and `env -S "--split-string=-- uvx …"` (macOS rejects the nested form)
  are conservative over-reports. Very long single lines are quadratic (a
  5,000-word `timeout` prefix takes 2.3 s; an 8,000-part `uvx` argument takes
  1.5 s) but do not hang, an unclosed `$((` reports a later pin even though
  Bash rejects the line, nested command substitutions are followed 100
  levels deep, and a substitution that spans several lines inside a heredoc
  body is not scanned (`cat <<EOF` / `$(echo a` / `uvx …` / `echo b)` / `EOF`
  runs the pin). A `;` (or another operator character) inside `${…}` splits
  the word during tokenizing, so `uvx --from ${X:-a;#b} pre-commit==4.7.0`
  (which Bash runs) is silent; `${X#a}` and `${X:- #}` are handled. The archived plan's Phase 3 note that `timeout $(true) uvx`
  stays silent predates the fail-closed change that now reports it
  ([plan](dev-docs/plans/archive/2026-12-06-shell-scanner-split-and-gaps.md)).
