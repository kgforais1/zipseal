# Plan: finish the Windows port (packaging, matrix and acceptance)

Date: 2026-12-23
Status: draft
Linked: [the Windows core port](2026-11-21-windows-core-port.md) Slice 5;
PR #26 (stale draft build half); `TODO.md` "Port the core's filesystem layer"

## Goal

The Windows app ships as a downloadable, unsigned zip whose archive path is
tested on a real Windows runner: the full fast suite runs on `windows-2025`,
the release pipeline builds the zip and smokes the extracted artifact
(`--self-test`, then a launch), and the docs say plainly what Windows users
get and what the unsigned download means.

## What exists

- The core works on Windows (slices 2-4): collection, source reads, output,
  verification and publication, with `tests/test_fs_windows.py` and
  `tests/test_windows_archive.py` running in the `check-windows` job.
- `zipseal-gui --self-test` creates, verifies and reopens archives headlessly.
- PR #26 is the November draft of the Windows build job. It conflicts with
  today's `release.yml` (three files) and predates the backend, so it is redone
  here rather than merged; #26 closes when this lands.

## Chunks (each a commit, each reviewed)

- [ ] **1. This plan**, plus a pointer from the port plan's Slice 5 line.
- [ ] **2. The full Windows matrix with triage.** Add `windows-2025` to the
      test matrix in **both** `ci.yml` (3.11 and 3.13) and `release.yml`'s
      `check-test` (tag runs must not publish untested-on-Windows), and run the
      whole fast suite. Record the failure inventory in this plan from the
      first run: one row per test, its cause and its outcome. A deterministic
      POSIX-only test gets `skipif(os.name == "nt", reason="<cause>")` (prefer
      it to `xfail`); a test failing for any other reason is a bug to fix. The
      known categories besides the named ones: `test_fs.py` (constructs
      `PosixBackend`), `test_safe_writes.py` (monkeypatches `PosixBackend`),
      `test_single_archive.py` (symlink, FIFO, follow, mode), `test_passwords.py`
      (`0o600` assertions), `test_launcher.py` (POSIX launcher), and the
      7-Zip/`bsdtar`/GUI skips that stay macOS/Linux-only. Drop the separate
      `check-windows` job only once the matrix is green (the marked tests run
      there in the full suite).
- [ ] **3. The Windows release build.** Redo #26's `build-windows` job on the
      current `release.yml`: `windows-2025`, the uv-managed Python, the onedir
      freeze, **pack the zip**, and upload it. The icon and version resource
      must actually be wired: `packaging/zipseal-gui.spec`'s `EXE()` passes
      `icon=` (`icons.py` already emits `icon.ico`) and `version=` after
      `build.py` renders `packaging/windows/version_info.txt`
      (`render_windows_version_info()` is dead code today). Update
      `release.yml`'s header comment (it still says the Windows build is a
      draft in #26). Add `windows-2025` wherever `check-test` gates a tag, and
      add `build-windows` to the jobs a `workflow_dispatch` rehearsal runs.
      `publish` needs it and the zip joins **every** list: the
      `download-artifact` step, `SHA256SUMS`, the attestation subject, the
      release-notes downloads section and the upload globs.
      The extracted-artifact smoke runs `zipseal-gui.exe --self-test` (a real
      gate; the windowed exe has no console, so the exit code is the signal),
      then launches the exe, confirms the process is alive, and closes it (a
      launch-only smoke never passes, and there is no desktop to check a
      window on). Only a tag proves the publish path.
- [ ] **4. Docs.** `README.md` and `user-docs/gui.md` offer the Windows zip in
      the downloads table (unsigned, SmartScreen guidance), and
      `user-docs/troubleshooting-app.md` no longer says there is no Windows
      build; `SPEC.md`'s status and §6.5 no longer say the Windows app is
      deferred; `AGENTS.md` status; `dev-docs/releasing.md` records the Windows
      artifact, the runner image and the **pending acceptance** (durable: the
      plan will be archived); `CHANGELOG.md` (user-visible) and
      `CHANGELOG.dev.md`.
- [ ] **5. Acceptance.** The manual Windows 11 VM acceptance (download,
      unzip, run, create with a generated password, open in 7-Zip) needs a
      Windows machine. It is recorded as pending in `releasing.md` and
      `TODO.md` for the maintainer, not only here, since this plan will be
      archived; the CI artifact smoke covers everything a runner can.

## Test matrix and where things run

| What | Where | When |
|---|---|---|
| Full fast suite, 3.11 and 3.13 | `ubuntu-latest`, `windows-2025` | every push and PR |
| Full fast suite, 3.13 | `macos-latest` | every push and PR |
| Windows backend and archive suites | the Windows matrix (marked tests) | every push and PR |
| Extracted Windows zip: `--self-test`, then launch | `release.yml` `build-windows` | tag push (and a dispatch rehearsal of `main`) |
| Manual acceptance | a Windows 11 VM | per release |

## Open questions for review

1. **Does the Windows matrix replace `check-windows`?** Proposal: yes; the
   full suite on Windows runs the marked tests, so the separate job is
   redundant.
2. **How much triage is acceptable?** Proposal: only tests whose cause is
   genuinely POSIX-only, each with a reason. The known categories are chmod
   and other mode assertions (`test_passwords.py`, `test_single_archive.py`),
   FIFO, symlink privilege, undecodable names, `st_dev`, a module that builds
   `PosixBackend` (test_fs.py, test_safe_writes.py), the POSIX launcher, and
   the 7-Zip/`bsdtar`/GUI tests that stay macOS/Linux-only. A test that fails
   for another reason is a bug to fix, not to skip. The inventory in chunk 2
   is the record.
3. **Is the unsigned zip enough to advertise?** Proposal: yes, with the
   SmartScreen guidance already written, and signing stays a separate later
   decision (SignPath/MSIX are in the executables plan's non-goals here).
4. **Does the Windows zip include the CLI?** Proposal: no; it is the GUI
   onedir app, as #26 built it, and the CLI stays on PyPI.

## Estimate

2-4 focused days, most of it triage and one Windows CI iteration.

## Risks

- Windows runner sharing/AV interference on the full suite; the retry and
  full-share decisions from the earlier slices cover the known cases.
- `build.py`'s `tk_preflight()` is unproven on a headless Windows runner; if
  it fails there, the build job records the fallback rather than guessing.
- The windowed `zipseal-gui.exe` does not attach stdout, so the self-test gate
  relies on its exit code only.
- The release workflow's Windows build can only be proven by a tag or a
  dispatch rehearsal on `main`, so its first real run may be after merge.
- Without a Windows machine, the manual acceptance stays open.
