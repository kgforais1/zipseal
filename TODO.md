# TODO

Last reviewed: 2026-12-05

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
- Consider `--format 7z`, `--oversize=volumes` and `--tight` (`SPEC.md` §6.2, §6.4, §6.7).
- Split the files that grew past their caps so the file-size hook stops
  warning. The word rules now live in `hooks/scripts/shell_words.py` (262
  lines) and the scanning half in `shell_scanner.py` (924 lines against a
  600-line soft cap and a 1000-line hard cap); `check_pins.py` is back to
  259 lines, and the word-rule tests live in `tests/test_shell_words.py`.
  Then split
  `packaging/build.py` (692 lines), `tests/test_check_pins.py` (841 lines) and
  `tests/test_packaging.py` (654 lines) by responsibility, and split
  `dev-docs/plans/2026-11-02-gui-executables.md` (1149 lines) into phased
  plans that link to each other, as `dev-docs/README.md` asks.
- The `check_pins.py` scanner cannot tell an unclosed `((` arithmetic command
  from an unclosed `((` subshell, so it abandons that line instead of reading
  its `<<` as a here-document. A here-document inside such a subshell is
  therefore read as code and can report a pin that never runs. Teach the
  scanner that a `((` group holding a `;` is a subshell, or track the group
  across lines, so the body is skipped.
- The `check_pins.py` shell scanner's final review round (real Bash 5.3
  differential, 528 tests, seeds 21/55/99/7/2/3/4 MISS=0) left non-blocking
  long-tail gaps, each verified against real Bash and each missed by the
  scanner at every commit: `timeout` skips only a bare duration
  (`timeout -k 10 5 uvx …`, `timeout -s KILL …`, `timeout --foreground …`,
  `timeout >/dev/null 5 uvx …`); `timeout`/`nohup` inside an `env -S`
  operand (`env -S "nohup uvx …"`); quoted wrapper names (`"env" uvx …`,
  `"nohup" uvx …`); one new conservative false report (`env -S "--" 2>&1 exec
  uvx …` — the redirection belongs to the `env` command, so Bash runs
  nothing); and the corpora barely generate `timeout`/`nohup` forms.
- The `check_pins.py` shell scanner still has documented long-tail
  divergences from Bash, each verified against Bash 5.3 and GNU coreutils:
  `time -p \`uvx …\` runs the pin but is silent; an unmatched backtick
  or `$(` reports a later pin that never runs; a `timeout` prefix whose
  expansion is non-empty (`timeout $(echo 5) uvx …`) is read as vanishing,
  because the substitution's value is unknowable statically; `env X=1 -S
  'uvx …'`, `env -S 'X=1 -- uvx …'`, `timeout -k $X 5 uvx …` and
  `time -"p" uvx …` over-report; `env -S "--split-string=-- uvx …"` is
  platform-dependent (macOS `env` rejects the nested form). Very long single
  lines are quadratic (a 5,000-word `timeout` prefix takes 2.3 s; an 8,000-part
  `uvx` argument takes 1.5 s) but do not hang, and nested command
  substitutions are followed 100 levels deep
  ([plan](dev-docs/plans/archive/2026-12-06-shell-scanner-split-and-gaps.md)).
