# Plan: functional tests for the built apps and the GUI

Date: 2026-12-22
Status: complete
Linked: `TODO.md` "CLI end-to-end tests"; the executables plan's acceptance
items; Slice 5 of the Windows port

## Goal

CI proves that a **built** app does its job, not just that it starts. Today the
frozen apps are only checked for launching (and on macOS only advisorily), the
window's own wiring is never tested in CI, and the CLI is tested in-process
rather than as a process.

## What exists today

- macOS DMG: the frozen app is launched for 10 s and killed, with
  `continue-on-error: true`; the runner has no window server. The real gates
  are codesign/spctl/stapler plus manual acceptance.
- Linux AppImage and tarball: launched under `xvfb-run`, and `xdotool` finds
  the `zipseal` window. Nothing creates an archive.
- GUI view (`gui_view.py`): needs a display, carries `gui`, and is never run in
  CI (it is omitted from coverage for that reason).
- CLI: tests call `cli.main()` in-process; few exercise the console script.
- Windows: the artifact smoke is Slice 5 of the Windows port, not yet written.

## `--self-test` specification

- **Grammar:** a standalone invocation. `cli.main` intercepts it before
  `parse_args` (the parser requires inputs and `-o`), and `gui.main` does the
  same with `sys.argv[1:]`. `zipseal --self-test extra` or any combination
  with paths, `-o`, password or archive options is a usage error (exit 1).
- **Output:** `zipseal: self-test ok` on stdout; on failure one line on stderr
  (`zipseal: self-test failed: <reason>`) and exit 3 (`EXIT_WRITE`, already in
  `SPEC.md` §4). The frozen app is `console=False`, so CI only sees the exit
  code there; it asserts the code, not the text.
- **Password:** `secrets.token_urlsafe(...)`, never printed.
- **Work:** in a `tempfile.TemporaryDirectory()`, write a small synthetic tree
  (text, binary containing `\\x00` and `\\x1a`, an empty folder, a 200 KB file
  for several chunks). Then, for each of four variants:
  - plain,
  - split (a small `--max-size`, and assert it produced more than one part),
  - `--hide-names`,
  - `--manifest`,
  create the archive through `write_archive`, reopen it with `stream_unzip`
  (the outer layer, then the inner `payload.zip` for hide-names), and compare
  every byte **in memory** with the input. For the manifest, check that every
  archived name appears in it. The folder must be gone afterwards, on success
  and on failure.
- **Plaintext never touches disk:** only the synthetic inputs are written; the
  decrypted comparison happens in memory (AGENTS.md's rule covers temp files).
- **GUI extra:** `gui.main --self-test` runs the same check and then proves
  Tk is bundled (`import tkinter`, `TkVersion`), because a frozen app without
  Tcl/Tk would otherwise pass every non-manual gate. The CLI flag does not
  check Tk: the CLI works without it.

## Proposed additions

1. `--self-test` (documented) in `src/zipseal/selftest.py`, shared by the CLI
   and the window.
2. `zipseal-gui --self-test` handled before importing `gui_view`, with the Tk
   check above.
3. `release.yml`: the macOS smoke runs the built binary with `--self-test`
   under a `timeout` (a real gate, not advisory); the Linux smoke runs it for
   both artifacts (the AppImage through `--appimage-extract-and-run`, inside the
   same `xvfb-run` wrapper) plus the existing window check; the Windows
   artifact smoke (Slice 5) runs it after extraction, then launches.
4. The `gui` marker under xvfb on Ubuntu 3.13.
5. CLI subprocess tests for the console script.

## Where and when

| Test | Job | Trigger |
|---|---|---|
| `--self-test` unit and in-process CLI tests | fast suite, every platform | every push and PR |
| CLI subprocess tests (`uv run zipseal`) | fast suite (Ubuntu) | every push and PR |
| `gui` marker under xvfb | `test` job, Ubuntu 3.13 only | every push and PR |
| Core matrix additions (below) | fast suite, every platform | every push and PR |
| macOS built-app `--self-test` + advisory launch | `release.yml` `build-macos` | tag push |
| Linux built-app `--self-test` + window check | `release.yml` `build-linux` | tag push |
| Windows extracted-artifact `--self-test` + launch | `release.yml` `build-windows` (Slice 5) | tag push |
| Wheel-install smoke | `pypi.yml` and `release.yml` package job | publish and tag |
| Manual acceptance (real create/open by hand) | none | per release |

## Additional core tests from review

Ranked by value; the first six join this branch, the last waits.

1. **Hide-names x split x manifest matrix** (`test_hide_names.py`,
   `test_split.py`): outer names are generic, the inner archive extracts with
   an independent tool, and the manifest numbers every part.
2. **TOCTOU cases** (`test_safe_writes.py`): source shrinks/grows/swaps
   between collect and read, output-parent swap, existing output without
   `--force`, temp cleanup on failure (most exist; fill the gaps).
3. **CLI process contract** (`tests/test_cli_process.py`): no TTY and a
   missing password exits promptly, a generated password goes only to stderr
   and never into argv or logs, and the console script is installed.
4. **Hypothesis round-trip** (`test_roundtrip.py`): Unicode names, empty
   files, every level, and a split cap, reopened byte-identical.
5. **Headless GUI controller run** (`test_gui.py`): `Controller.start()`
   reaches `Done` for a tiny archive, not just view state.
6. **Wheel-install smoke** (`pypi.yml`, `release.yml` package job): install
   the built wheel in a clean venv, run the console script and `--self-test`.
7. **Full Windows matrix** (3.11/3.13) and the frozen-artifact self-test:
   Slice 5.

## Chunks (each a commit, each reviewed)

- [x] **1. This plan**, plus one line in the Windows port's Slice 5 saying the
      artifact smoke runs `--self-test` before launching. (done in 782d152)
- [x] **2. `src/zipseal/selftest.py` and `--self-test` in the CLI.** The
      grammar, output, variants and in-memory comparison above; `cli.py`
      intercepts it before parsing. Tests: the happy path, a forced failure
      (a monkeypatched verify), the temp folder removed after both, and the
      usage errors.
- [x] **3. `zipseal-gui --self-test`.** `gui.main` handles it before importing
      `gui_view`, runs the core check plus the Tk check. The packaging test
      asserts the import placement (`selftest` imported literally, not
      dynamically) and that Tk is not imported for the core path; only the
      release smoke can prove the bundle.
- [x] **4. `release.yml` smokes.** macOS: `timeout 120 "$binary" --self-test`
      without `continue-on-error`, the launch check still advisory. Linux:
      `--self-test` for the AppImage (`--appimage-extract-and-run`) and the
      tarball inside the existing `xvfb-run`, with a timeout, before the
      window check.
- [x] **5. The `gui` marker under xvfb.** One Ubuntu 3.13 step: install
      `xvfb`, prove the display and Tk (`xvfb-run -a python -c "import
      tkinter; tkinter.Tk().destroy()"`), then `xvfb-run -a uv run pytest -m gui
      -q -rs` and fail unless the summary shows at least one passed test (the
      module's `importorskip` would otherwise turn a broken Tk into green
      skips).
- [x] **6. CLI subprocess tests.** `tests/test_cli_process.py`, running
      `uv run zipseal ...` (the console script is installed in the test job):
      `--version`, `--self-test`, a usage error and a missing input, asserting
      exit codes and that no password material appears.
- [x] **7. Core matrix additions:** the hide-names x split x manifest matrix
      (item 1) and the level property in the round trip (item 4). Item 2's
      source shrink/grow/swap cases already exist in `test_single_archive.py`,
      and item 5 already exists in `test_gui.py`. Still open, recorded here:
      an output-parent swap test, Unicode names in the round-trip strategy
      (macOS normalises them on disk, so it needs care).
- [x] **8. Wheel-install smoke** in `pypi.yml` and the `release.yml` package
      job: a clean venv, the built wheel, the console script and `--self-test`.
- [x] **9. Docs and ticks.** `SPEC.md` §4 gains `--self-test` (and the exit
      code note), `user-docs` mentions it as an install check, `AGENTS.md`,
      `CHANGELOG.dev.md`, and these boxes.

## Open questions for review

1. **Documented or hidden flag?** Documented (review agreed): it is a
   genuinely useful "is this install healthy" check.
2. **Where does the self-test write?** `TemporaryDirectory`, never the working
   directory, removed on both outcomes.
3. **Which variants?** Plain, split, hide-names and manifest (review added the
   last two).
4. **The xvfb GUI step's cost:** a step in the existing Ubuntu 3.13 job.
5. **Should the frozen macOS app's self-test include Tk?** Yes for
   `zipseal-gui` (the bundle is the risk), no for the CLI flag.

## Estimate

2–3 focused days (the review added the core matrix and the wheel smoke).

## Risks

- The frozen app may not bundle a module only the self-test imports;
  PyInstaller follows literal imports, so chunk 3 states the invariant and the
  release smoke is the proof.
- The xvfb GUI tests can be flaky on Tk timing; they assert widget state, not
  timing, and a failure fails the job like any other test.
- Defender or a slow runner can make the self-test slow; the release steps
  carry timeouts.
