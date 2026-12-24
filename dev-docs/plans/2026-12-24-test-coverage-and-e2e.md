# Plan: raise coverage of edge/failure cases and end-to-end smokes

Date: 2026-12-24
Status: draft
Linked: [`2026-12-23-windows-packaging.md`](2026-12-23-windows-packaging.md) (Slice 5 smokes/M4),
`TODO.md` "Raise the coverage gate"

## Goal

Make the tests prove more of the real failure surface and more of the real
shipped artifacts, not just the happy path: cover the uncovered error/edge
branches in core modules, add a real GUI end-to-end smoke that drives an
archive through the window, and make the built-artifact smokes perform a real
create/open round trip instead of only `--self-test` plus "process stayed
alive".

## Baseline (measured 2026-12-24, `main` @ 6edcad9)

- `uv run --group ci pytest -q --cov=zipseal`: **94.31%** statement total
  (gate 90%). **834 passed, 56 skipped, 48 deselected**.
- Lowest modules: `zipcheck.py` 88%, `output.py` 89%, `cli.py` 91%,
  `collect.py` 92%, `verify.py` 93%, `selftest.py` 94%, `gui.py` 95%,
  `write.py` 96%.
- Omitted from coverage by config (not measured): `gui_view.py`,
  `fs_windows.py`, `_winapi.py`, `_winapi_security.py`.
- `-m gui` and `-m slow` are deselected by default; CI runs `-m gui` under xvfb
  on Ubuntu. The `slow` (Zip64/4 GiB) suite is not in the default gate.
- Existing end-to-end: `zipseal --self-test` (`src/zipseal/selftest.py`) runs
  four real shapes through `run_job` (plain, split, hide-names, manifest) and
  decrypts/compares bytes in memory. CI smokes the wheel with `--self-test`;
  the release workflow smokes the macOS/Linux/Windows built artifacts with
  `--self-test` and a launch/alive check. None of those smokes creates and then
  reopens an archive through the built binary as a user would.

## Gaps

### A. Edge/failure-case coverage (code)

Uncovered branches are mostly defensive/error paths. Each needs a test that
constructs the condition, not a pragma:

- `zipcheck.py` (88%, missing 58,64,80,102,104,108,110,118,123,140,156-157,176,194,197,209,222,224,227,262,269,271,274):
  malformed/truncated extra fields, duplicate extra field, truncated read,
  multi-disk/end-record mismatches, Zip64 locator/record edge cases, bad
  central-directory/name/flag/method combinations, and size/offset validation
  errors. Tests should craft small malformed zip bytes (or mutate a valid one)
  and assert the `VerifyError`/reason.
- `write.py` (96%, missing 168,248-252,255,293): the "does not fit in an empty
  part" branch for an over-cap single entry, the `fd is not None` close-on-setup
  failure path, and the outer-zip/write failure cleanup path. Use a tiny cap
  and a failing backend/write stub.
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

Target: raise measured coverage meaningfully above 94.31% by covering real
branches (not by omitting files), and keep the gate honest.

### B. Built-app / package smoke depth

Current smokes prove the binary starts and `--self-test` exits 0. They do not
prove the packaged artifact can create and reopen a user archive on a clean
filesystem layout.

- Wheel/sdist (CI): after `uvx --from <wheel> zipseal --self-test`, also create
  a small archive via the installed CLI, then reopen/verify its contents (or run
  a second self-test-like round trip through the installed entry point against a
  temp dir). Keep it fast and offline.
- Frozen apps (release workflow, per OS): after `--self-test`, run a real round
  trip with the built artifact (create an encrypted archive from a temp input,
  then decrypt/reopen and compare bytes) using the built binary/CLI entry point
  that ships in the artifact. On macOS/Linux this can use the bundled CLI or the
  app's `--self-test` plus an explicit CLI round trip where available; on
  Windows use the extracted `zipseal-gui.exe --self-test` is already the gate,
  but add a CLI-style round trip if/when a console entry point is shipped, or
  otherwise document why the GUI exe is the only shipped binary. Do not weaken
  the existing gate.
- Make the smoke steps print what they proved (artifact name, round-trip shape)
  so a green job is auditable.

### C. GUI end-to-end smoke

The GUI has controller/view unit tests and runs under xvfb, but no test drives a
real create-archive flow through the window end to end.

- Add a `@pytest.mark.gui` end-to-end smoke that runs under xvfb (and is
  compatible with the macOS GUI check): build a small temp input, drive the GUI
  controller/view path to create an archive with a known password into a temp
  output, then reopen/decrypt the produced archive and assert bytes match.
  Prefer exercising the real `gui`/`gui_view` wiring (not only the controller in
  isolation) while keeping it deterministic (no real file dialogs; inject paths
  / use the controller's save/open helpers as the view would).
- Assert user-visible outcomes: status/progress reached done, output file exists
  with owner-only/private perms where applicable, and the archive contents round
  trip.
- Keep it fast and headless-friendly; no network, no real home-directory paths.

### D. Release/CI wiring and docs

- Wire any new smoke into `ci.yml` / `release.yml` without weakening existing
  gates. A release smoke that fails must fail the job.
- Keep the `slow` suite deselected by default; if a scheduled/manual Zip64 smoke
  is added, record it explicitly (separate job/dispatch) so the default gate
  stays fast.
- Update `dev-docs/releasing.md` to describe exactly what the artifact smokes
  prove now (and what remains manual: Windows M4 VM acceptance).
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
- [ ] **2. zipcheck/write edge-case coverage.** Add malformed-zip and
      write-failure tests covering the listed uncovered branches; confirm each
      asserts a real error path.
- [ ] **3. output/collect/verify/cli/gui/selftest edge-case coverage.** Cover
      remaining defensive/error branches with real setups.
- [ ] **4. GUI end-to-end smoke.** A `@pytest.mark.gui` test that creates and
      reopens an archive through the GUI wiring under xvfb/macOS.
- [ ] **5. Built-artifact round-trip smokes.** Deepen wheel and frozen-app
      smokes to perform a real create/open round trip; document what they prove.
- [ ] **6. Docs and gate check.** Update releasing/docs; record measured
      coverage delta; archive plan / update TODO when done.

## Verification

- `uv run --group ci pytest -q --cov=zipseal` stays green and coverage >= gate
  (report the new number in the PR).
- `uv run pytest -m gui -q` passes (xvfb on Linux; macOS GUI check).
- `uv run --group ci pre-commit run --all-files` clean.
- CI green on Ubuntu/macOS/Windows matrix; release-workflow smoke changes proven
  by a `main` dispatch rehearsal (no publish).

## Open questions for review

1. **Coverage target:** raise the gate after this lands (to the new measured
   floor minus a small margin), or just land the tests and keep 90% for now?
2. **Frozen-app round trip shape:** is `--self-test` plus an extra CLI round
   trip (where a CLI binary exists) enough, or should the smoke also drive the
   GUI binary to produce an archive? (GUI exe is windowed on Windows; no
   console.)
3. **Zip64/slow suite:** add a scheduled/manual workflow, or leave it manual as
   today?
