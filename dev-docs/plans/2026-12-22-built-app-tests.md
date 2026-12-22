# Plan: functional tests for the built apps and the GUI

Date: 2026-12-22
Status: draft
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

## Proposed additions

1. **`zipseal --self-test`** (a documented flag): in a fresh temporary folder,
   write a small tree, create an archive with a generated password, verify it,
   reopen it and compare every byte, delete everything, and print
   `zipseal: self-test ok`. Exit 0 on success, 3 on failure. No prompt, no Tk,
   no network. It lives in a new `src/zipseal/selftest.py` so the CLI and the
   window share one implementation.
2. **`zipseal-gui --self-test`**: `gui.main` handles it before importing
   `gui_view`, so the frozen app proves it can create, verify and open an
   archive without a display.
3. **`release.yml`**: the macOS smoke runs the built binary with `--self-test`
   (a real gate, not advisory) while keeping the launch check advisory; the
   Linux smoke runs `--self-test` for the AppImage and the tarball in addition
   to the window check; the Windows artifact smoke (Slice 5) runs it after
   extraction, then launches.
4. **The GUI view under xvfb**: an Ubuntu CI step `xvfb-run -a uv run pytest -m
   gui` so the window wiring is exercised (the marker is deselected by
   default).
5. **CLI subprocess tests**: run the console script for `--version`,
   `--self-test`, a usage error and a missing input, asserting exit codes and
   that nothing sensitive reaches stdout/stderr.

## Where and when

| Test | Job | Trigger |
|---|---|---|
| `--self-test` unit and in-process CLI tests | fast suite, every platform | every push and PR |
| CLI subprocess tests | fast suite (Ubuntu) | every push and PR |
| `gui` marker under xvfb | `test` job, Ubuntu 3.13 only | every push and PR |
| macOS built-app `--self-test` | `release.yml` `build-macos` | tag push |
| Linux built-app `--self-test` + window check | `release.yml` `build-linux` | tag push |
| Windows extracted-artifact `--self-test` + launch | `release.yml` `build-windows` (Slice 5) | tag push |
| Manual acceptance (real create/open by hand) | none | per release |

The self-test is cheap (a few files, no network), so it can also run on every
platform in the fast suite as a normal test.

## Chunks (each a commit, each reviewed)

- [ ] **1. This plan**, plus one line in the Windows port's Slice 5 saying the
      artifact smoke runs `--self-test` before launching.
- [ ] **2. `src/zipseal/selftest.py` and `--self-test` in the CLI.** The
      function returns an exit code and never prompts; `cli.py` exposes the
      flag. Tests: the happy path, a forced failure (a monkeypatched verify),
      and that the temporary folder is removed.
- [ ] **3. `zipseal-gui --self-test`.** `gui.main` checks `sys.argv` before
      importing `gui_view`; a packaging test asserts the flag is handled and Tk
      is not imported on that path.
- [ ] **4. `release.yml` smokes.** macOS runs the binary with `--self-test`
      (no `continue-on-error`) and keeps the advisory launch; Linux adds
      `--self-test` for both artifacts before the window check.
- [ ] **5. The `gui` marker under xvfb.** One Ubuntu step, `xvfb` installed
      like the release job does, `xvfb-run -a uv run pytest -m gui`.
- [ ] **6. CLI subprocess tests.** A small helper runs
      `[sys.executable, "-m", "zipseal", ...]` (and the console script where
      it exists) and asserts exit codes, `--version`, `--self-test`, and a
      usage error.
- [ ] **7. Docs and ticks.** `SPEC.md` §4 lists `--self-test`, `user-docs`
      mentions it as an install check, `AGENTS.md`, `CHANGELOG.dev.md`, and
      these boxes.

## Open questions for review

1. **Documented or hidden flag?** Proposal: documented. It is a genuinely
   useful "is this install healthy" check, and it is the same code the CI
   smoke uses.
2. **Where does the self-test write?** Proposal: `tempfile.mkdtemp()`, never
   the working directory, removed in a `finally`. It must not touch the user's
   files even on failure.
3. **Which password?** Proposal: a random one from `secrets`, never printed,
   so the self-test cannot leak anything.
4. **xz/zlib variant coverage:** Proposal: one small tree with a few files and
   an empty folder, a 200 KB file for multiple chunks, and both a plain and a
   split archive (a small `--max-size`) so the split and verify paths run.
5. **The xvfb GUI step's cost:** Proposal: a step in the existing Ubuntu 3.13
   test job rather than a new job, with `apt-get install xvfb`.
6. **Should the frozen macOS app's self-test be expected to pass?** The GUI
   bundle includes the shared core, so yes; the launch check stays advisory,
   but a self-test failure blocks the release.

## Estimate

1–2 focused days.

## Risks

- The frozen app may not bundle a module only the self-test imports; chunk 3
  must verify against the PyInstaller spec/build, and the release workflow is
  the only place that proves it.
- The xvfb GUI tests can be flaky on Tk timing; they assert widget state, not
  timing, and a failure fails the job like any other test.
