# Plan: raise coverage of edge/failure cases and end-to-end smokes

Date: 2026-12-24
Status: complete
Linked: [`2026-12-23-windows-packaging.md`](../2026-12-23-windows-packaging.md) (Slice 5 smokes/M4),
`TODO.md` "Raise the coverage gate"

## Goal

Make the tests prove more of the real failure surface and more of the real
shipped artifacts, not just the happy path: cover the uncovered error/edge
branches in core modules, add real GUI end-to-end coverage (a controller-level
create/reopen round trip plus a Tk view smoke), extend the wheel smoke with a
CLI create/reopen round trip through the installed entry point, and keep
`--self-test` as the frozen-app gate (they ship no CLI).

## Baseline (measured 2026-12-24, `main` @ 6edcad9)

- Local run (`uv run --group ci pytest -q --cov=zipseal`, macOS, Python
  3.12.14): **94.31%** statement total (gate 90%), **834 passed, 56 skipped,
  48 deselected**. A reviewer run of the same command gave 94.42% / 835 / 55;
  optional-tool tests (`7zz`, Pillow) vary the skip count between environments.
- Lowest modules: `zipcheck.py` 88%, `output.py` 89%, `cli.py` 91%,
  `collect.py` 92%, `verify.py` 93%, `selftest.py` 94%, `gui.py` 95%,
  `write.py` 96%.
- Omitted from coverage by config (not measured): `gui_view.py`,
  `fs_windows.py`, `_winapi.py`, `_winapi_security.py`.
- `-m gui` and `-m slow` are deselected by default. CI runs `-m gui` under xvfb
  on Ubuntu 3.13 only (no macOS/Windows GUI job). The `slow` (Zip64/4 GiB)
  suite is not in the default gate.
- Existing end-to-end: `zipseal --self-test` (`src/zipseal/selftest.py`) runs
  four real shapes through `run_job` (plain, split, hide-names, manifest) and
  decrypts/compares bytes in memory. CI smokes the wheel with `--self-test`;
  the release workflow smokes the macOS/Linux/Windows built artifacts with
  `--self-test` and a launch/alive check. `--self-test` already creates and
  reopens archives, including inside the frozen app; what is missing is a
  round trip through the **user front door** (installed CLI entry point, and
  the GUI path), and frozen artifacts ship no CLI binary at all
  (`console=False`; only `zipseal-gui`).

## Gaps

### A. Edge/failure-case coverage (code)

Uncovered branches are mostly defensive/error paths. Each needs a test that
constructs the condition, not a pragma:

- `zipcheck.py` (88%; run `--cov-report=term-missing` at implementation time,
  the missing-line set varies by platform/Python): malformed/truncated extra
  fields, duplicate extra field, truncated read, multi-disk/end-record
  mismatches, Zip64 locator/record edge cases, bad central-directory/name/flag/
  method combinations, and size/offset validation errors. Tests should craft
  small malformed zip bytes (or mutate a valid one) and assert the
  `VerifyError`/reason.
- `write.py` (96%; use `--cov-report=term-missing` at implementation time):
  the "does not fit in an empty part" branch for an over-cap single entry, the
  `fd is not None` close-on-setup failure path, and the outer-zip/write
  failure cleanup path. Use a tiny cap and a failing backend/write stub.
- `output.py` (89%), `collect.py` (92%), `verify.py` (93%), `cli.py` (91%),
  `gui.py` (95%), `selftest.py` (94%): cover the remaining defensive/error
  branches (refused/occupied output cases, collect error paths, verify error
  surfaces, CLI exit/error formatting, GUI error/status edges, selftest failure
  reporting). Prefer real filesystem/state setups; only stub where the
  condition cannot be reached otherwise.
- `fs_windows.py` / `_winapi*.py` remain omitted: they are Windows/ctypes code
  exercised by the Windows matrix and Windows-specific tests, not by the Linux
  coverage job. Do not add blanket pragmas; only keep the omit if the reason in
  `pyproject.toml` stays true, and add/keep Windows tests for their behavior.

Targets (recorded and checked in the PR): overall **>= 95.5%**, `zipcheck.py`
**>= 95%**, `output.py` **>= 93%**, no new omits or blanket pragmas, and keep
the gate honest.

### B. Built-app / package smoke depth

`--self-test` proves create-and-reopen inside the build; it bypasses the user
front door and the smoke jobs do not assert anything about the CLI entry
point. Frozen artifacts are windowed-only (`console=False`), so there is no
bundled CLI to drive; only the wheel has a CLI.

- Wheel/sdist (CI): after `uvx --from <wheel> zipseal --self-test`, also drive
  the installed `zipseal` entry point as a user would: create a small archive
  from a temp dir (password via `--password-env`, test-only value), then reopen
  and compare bytes with the test helper. Keep it fast and offline.
- Frozen apps (release workflow, per OS): keep `--self-test` as the create/
  reopen gate (it already runs the four shapes in-process). Then prove the app
  launches and stays alive; the only shipped binary is the GUI app, so a CLI
  round trip is impossible. Document this explicitly in the smoke comments and
  in `dev-docs/releasing.md`; if a future artifact ships a CLI, add the round
  trip then.
- Make the smoke steps print what they proved (artifact name, shapes, exit
  code) so a green job is auditable.

### C. GUI end-to-end smoke

The GUI has controller/view unit tests, and CI runs `-m gui` under xvfb on
Ubuntu 3.13 only (other matrix jobs deselect `gui`). The controller
(`src/zipseal/gui.py`) is display-free, so an end-to-end test through it can
run unmarked on every matrix job; a real Tk view test stays under `gui`.

- Add an **unmarked** controller-level end-to-end test: build a small temp
  input, drive the real `JobSpec`/controller start path to create an archive
  with a known test password into a temp output, then reopen/decrypt the
  produced archive and assert bytes match. Assert status/progress reached done
  and file permissions where applicable. This runs on Linux, macOS and Windows
  matrix jobs and needs no display.
- Add a `@pytest.mark.gui` view-level smoke that drives the actual `gui_view`
  Tk widgets/actions under xvfb into the same round trip, so the view wiring is
  exercised, not just the controller. Keep it deterministic: set widget
  values / stub `filedialog`, then drive `Controller.start(JobSpec)`.
- No network, no real home-directory paths, no real passwords.

### D. Release/CI wiring and docs

- Wire any new smoke into `ci.yml` / `release.yml` without weakening existing
  gates. A release smoke that fails must fail the job.
- Keep the `slow` suite deselected by default; if a scheduled/manual Zip64 smoke
  is added, record it explicitly (separate job/dispatch) so the default gate
  stays fast.
- Update `dev-docs/releasing.md` to describe exactly what the artifact smokes
  prove now (and what remains manual: Windows M4 VM acceptance). Note that
  frozen artifacts ship only the windowed GUI binary (`console=False`), so
  `--self-test` is their round-trip gate.
- Update this plan's status/notes as chunks land; when complete, archive it and
  move the durable follow-ups to `TODO.md` per `dev-docs/README.md`.

## Non-goals

- No change to archive format, encryption, or CLI/GUI behavior except what is
  required to make a real defect testable/fixable.
- No new runtime dependencies. Test helpers stay in `tests/`.
- No weakening of the coverage gate, the self-test gate, or the
  no-plaintext-on-disk / no-password-in-argv rules.
- No claim that a smoke replaces manual Windows 11 acceptance (M4 stays
  recorded until done on a real VM).

## Chunks (each a commit, each reviewed)

- [ ] **1. This plan.**
- [x] **2. zipcheck/write edge-case coverage.** Add malformed-zip and
      write-failure tests covering the listed uncovered branches; confirm each
      asserts a real error path.
- [x] **3. output/collect/verify/cli/gui/selftest edge-case coverage.** Cover
      remaining defensive/error branches with real setups.
- [x] **4. GUI end-to-end smoke.** An unmarked controller-level create/reopen
      round trip (runs on every matrix job) plus a `@pytest.mark.gui`
      view-level smoke under xvfb.
- [x] **5. Built-artifact round-trip smokes.** Wheel: CLI create/reopen via
      `--password-env`. Frozen apps: keep `--self-test` as the round-trip gate;
      document that only the windowed GUI binary ships.
- [x] **6. Docs and gate check.** Update releasing/docs; record measured
      coverage delta; archive plan / update TODO when done.

## Verification

- `uv run --group ci pytest -q --cov=zipseal` stays green and the targets in
  section A are met (report the new numbers in the PR).
- `uv run pytest -m gui -q` passes under xvfb on Ubuntu 3.13.
- `uv run --group ci pre-commit run --all-files` clean.
- CI green on Ubuntu/macOS/Windows matrix; release-workflow smoke changes proven
  by a `main` dispatch rehearsal (no publish).

## Outcome (2026-12-24)

- Coverage rose from 94.31% (local baseline; 94.53% on the worktree) to
  about **99.9%** locally (`1824–1825` of 1827 statements run to run;
  `collect.py:294-295` are skipped on macOS and run on Linux, and
  `zipcheck.py:197` varies with the hypothesis fuzz). All measured modules are
  at 99% or above, almost all at 100%. The gate moved from 90% to **99%** and
  the matching `TODO.md` item is gone.
- Tests: 903 passed, 55 skipped, 49 deselected locally (`-m gui` adds 13).
- New end-to-end coverage: an unmarked controller create/reopen round trip
  and a `@pytest.mark.gui` view-level round trip through the window under
  xvfb; `scripts/smoke_wheel.sh` drives the installed CLI create/reopen in
  both `ci.yml` and `release.yml`, and the frozen-app smokes log what they
  proved while keeping `--self-test` as their gate (only the windowed binary
  ships).
- Open questions resolved: gate raised to 99%; frozen apps keep `--self-test`
  (no CLI binary ships); the slow/Zip64 suite stays manual as before.

## Open questions for review

1. **Coverage gate after this lands:** raise `fail_under` toward the new
   measured floor (minus a small margin), or keep 90% for now?
2. **Frozen-app smoke:** is keeping `--self-test` as the create/reopen gate
   (only the windowed GUI binary ships) enough, or should the smoke also add a
   headless GUI-driven archive check on the release runner?
3. **Zip64/slow suite:** add a scheduled/manual workflow, or leave it manual as
   today?
