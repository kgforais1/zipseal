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

- [x] **1. This plan**, plus a pointer from the port plan's Slice 5 line.
- [x] **2. The full Windows matrix with triage.** Add `windows-2025` to the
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
- [x] **3. The Windows release build.** Redo #26's `build-windows` job on the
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
- [x] **4. Docs.** `README.md` and `user-docs/gui.md` offer the Windows zip in
      the downloads table (unsigned, SmartScreen guidance), and
      `user-docs/troubleshooting-app.md` no longer says there is no Windows
      build; `SPEC.md`'s status and §6.5 no longer say the Windows app is
      deferred; `AGENTS.md` status; `dev-docs/releasing.md` records the Windows
      artifact, the runner image and the **pending acceptance** (durable: the
      plan will be archived); `CHANGELOG.md` (user-visible) and
      `CHANGELOG.dev.md`.
- [x] **5. Acceptance.** The manual Windows 11 VM acceptance (download,
      unzip, run, create with a generated password, open in 7-Zip) needs a
      Windows machine. It is recorded as pending in `releasing.md` and
      `TODO.md` for the maintainer, not only here, since this plan will be
      archived; the CI artifact smoke covers everything a runner can.

### Triage inventory

The final run on `74b4c02` is green for both Python versions on
`windows-2025`, so the separate `check-windows` job is dropped. The first
full `windows-2025` run (PR #57, 3.13) had **41 failures**; the next
run left **5 on 3.11** that the first fixes did not cover. Every one:

| Tests | Cause | Disposition |
|---|---|---|
| `test_fs.py` (whole module, 23 tests; 18 failed, the other 5 also stop running: `test_create_exclusive`, `..._race_is_won_once`, `test_follow_symlinks`, `test_missing_path_raises_file_not_found`, `test_open_dir_at_rejects_file_and_leaks_nothing`, `test_open_dir_at_symlink_to_dir`, `test_open_for_verify_never_follows`, `test_open_leaf_at_leaves_the_type_decision_to_the_caller`, `test_open_root_and_identity`, `test_read_pread_rewind_write_fsync`, `test_set_blocking`, `test_stat_mode_is_permission_bits_only`, `test_walk_abandonment_closes_the_current_handle`, `test_walk_ancestors_stay_open_while_descending`, `test_walk_break_closes_the_handle`, `test_walk_exception_in_body_closes_the_handle`, `test_walk_full_iteration_leaks_no_handles`, `test_walk_relparts_and_pruning`) | The module builds `PosixBackend`, whose `O_DIRECTORY`/`O_NOFOLLOW`/`dir_fd` do not exist on Windows | Module `skipif(os.name == "nt", "tests the POSIX backend directly")` |
| `test_launcher.py` (whole module, 10 tests; 7 failed: `test_launcher_finds_uv_outside_path`, `..._handles_spaced_clone_and_foreign_cwd`, `..._is_tracked_as_executable_shell_script`, `..._runs_uv_from_path`, `..._without_uv_explains_and_exits[eof]`, `...[return]`, `test_set_icon_keeps_file_bytes`) | The launcher and icon helper are POSIX shell scripts | Module `skipif(platform.system() == "Windows")` |
| `test_safe_writes.py` (6: `..._a_published_part_that_cannot_be_removed...`, `..._a_temp_file_that_cannot_be_deleted...`, `..._backup_deletion_failure_after_commit...`, `test_disk_full_is_a_write_error`, `test_failure_mid_part_leaves_nothing`, `test_force_failure_restores_originals`) | They patched `PosixBackend`, so the injected failure never fired on Windows | Fixed: `BACKEND = type(fs.get_backend())`; now they run on both |
| `test_passwords.py::test_file_first_line[...]` (4) and `test_file_readable_by_others_warns` | Windows has no POSIX mode bits, so the file looks group/world readable and warns (or the warning test fails once it does not) | Product fix: the ACL is checked on Windows (owner-only DACL, everyone-readable folder), the mode warning stays POSIX |
| `test_gui.py::test_build_options_maps_every_field` | It sets `follow_symlinks=True`, which is rejected on Windows | Guarded: the field is set and asserted only off Windows |
| `test_gui.py::test_save_as_opens_in_the_folder_with_only_the_name` | Windows `expanduser` mangles a literal `~name` | Product fix: `~name` stays literal on Windows; the assertion is the same on every platform |
| `test_single_archive.py::test_file_swapped_for_fifo_fails_fast` | No `os.mkfifo` on Windows | `skipif(os.name == "nt")` |
| `test_single_archive.py::test_name_that_looks_like_a_zip64_locator` | The name holds characters Windows filenames cannot | `skipif(os.name == "nt")` |
| `test_single_archive.py::test_round_trip` | It asserts `0o600`, which Windows does not report | Assertion guarded (POSIX only) |
| `test_single_archive.py::test_symlinked_root_and_folder_followed` | `--follow-symlinks` is rejected on Windows | `skipif(os.name == "nt")` |

The 7-Zip, `bsdtar` and GUI tests stay skipped on Windows by their markers
or missing tools, so interop coverage remains macOS/Linux-only.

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
