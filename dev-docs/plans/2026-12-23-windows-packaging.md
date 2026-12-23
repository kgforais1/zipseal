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
- [ ] **2. The full Windows matrix with triage.** Add `windows-2025` to
      `ci.yml`'s test matrix (Python 3.11 and 3.13) and run the whole fast
      suite. Triage every failure in this plan's inventory: a POSIX-only test
      gets a per-test `skipif(os.name == "nt")` or `xfail(strict=True)` with a
      reason naming the cause, or is fixed. Drop the separate `check-windows`
      job once the matrix includes Windows (the marked tests run there in the
      full suite).
- [ ] **3. The Windows release build.** Redo #26's `build-windows` job on the
      current `release.yml`: `windows-2025`, the uv-managed Python, the onedir
      freeze with the icon and version resource, upload the zip. `publish`
      needs it and attaches the zip to the draft release. The extracted-
      artifact smoke runs `zipseal-gui.exe --self-test` (a real gate), then
      launches the exe, confirms the process is alive, and closes it (a
      launch-only smoke never passes).
- [ ] **4. Docs.** `README.md` and `user-docs/gui.md` offer the Windows zip in
      the downloads table (unsigned, SmartScreen guidance already in
      `troubleshooting-app.md`); `SPEC.md`'s status and §6.5 no longer say the
      Windows app is deferred; `AGENTS.md` status; `dev-docs/releasing.md`
      (the Windows artifact and the acceptance); `CHANGELOG.md` (user-visible)
      and `CHANGELOG.dev.md`.
- [ ] **5. Acceptance.** The manual Windows 11 VM acceptance (download,
      unzip, run, create with a generated password, open in 7-Zip) needs a
      Windows machine; it is recorded here as pending for the maintainer, with
      the CI artifact smoke covering everything a runner can.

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
   genuinely POSIX-only (chmod, FIFO, symlink privilege, undecodable names,
   `st_dev`), each with a reason; a test that fails for another reason is a
   bug to fix, not to skip.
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
- The release workflow's Windows build can only be proven by a tag or a
  dispatch rehearsal on `main`, so its first real run may be after merge.
- Without a Windows machine, the manual acceptance stays open.
