# Plan: Move CI-only tools into a locked `ci` dependency group

Date: 2026-11-29
Status: complete
Linked: TODO.md item "Move the CI-only tools (`pip-audit`, `pre-commit`, `zizmor`) out of inline workflow pins and into a `[dependency-groups]` entry"

## Goal

Move the CI-only tools (`pip-audit`, `pre-commit`, `zizmor`) out of inline
`uvx <tool>==<version>` pins in `.github/workflows/` and into a
`[dependency-groups]` entry named `ci` in `pyproject.toml`, locked in
`uv.lock` and run with `uv run --group ci --locked`. That buys hash
verification and Dependabot-driven bumps, which the inline `==` pins in
workflow `run:` steps do not get (Dependabot's `github-actions` ecosystem
updates `uses:` references, not versions inside `run:` steps).

## Background / current state

Verified in tree on branch `plan/ci-tool-groups`:

| Tool | Current pin | Where |
|---|---|---|
| `pre-commit` | `pre-commit==4.7.0` via `uvx --no-build` | `.github/workflows/ci.yml:34`, `.github/workflows/release.yml:74` |
| `pip-audit` | `pip-audit==2.10.1` via `uvx --no-build` | `.github/workflows/ci.yml:74`, `.github/workflows/dependency-audit.yml:57`, `.github/workflows/release.yml:168` |
| `zizmor` | `zizmor==1.31.0` via `uvx --no-build --python 3.12` | `.github/workflows/dependency-audit.yml:81` |
| `uv` | `==0.13.9` in `.github/uv.toml:4`, consumed via `version-file` | all `setup-uv` steps; guard: `hooks/scripts/check_pins.py:140-175` |

None of the three is in `uv.lock` today: `[package.dev-dependencies]` lists
only `dev = [basedpyright, hypothesis, pytest, pyyaml]` and
`build = [pillow, pyinstaller]`
(`uv.lock` `[package.dev-dependencies]` / `[package.metadata.requires-dev]`
sections). They are the exact hole named in
`dev-docs/plans/archive/2026-10-15-sha-pin-ci-tooling.md:545-561`: exact
`uvx` pins but no hashes, no guard, invisible to Dependabot.

Out of scope: `pyproject.toml:54` has a pre-existing
`uv_build>=0.12.10,<0.14.0` bound, while the archived plan records
`<0.13.0`. Leave it alone and do not conflate it with this change.

Existing groups in `pyproject.toml:41-51`:

```toml
[dependency-groups]
dev = [
    "pytest>=8",
    "hypothesis>=6",
    "basedpyright>=1.20",
    "pyyaml>=6",
]
build = [
    "pyinstaller==6.22.3",
    "pillow==13.0.0",
]
```

## Task 1: add the `ci` dependency group

Append to the `[dependency-groups]` table in `pyproject.toml`, following the
`build`-group precedent (`==` pins, locked):

```toml
ci = [
    "pip-audit==2.10.1",
    "pre-commit==4.7.0",
    "zizmor==1.31.0",
]
```

- Group name: `ci`, exactly as the TODO item prescribes.
- Pin style: exact `==`. A floating range reintroduces the
  unreviewed-upstream-release hole the `uvx ==` pins were added to close
  (`ci.yml:1-4`, `dependency-audit.yml:15-20`). Dependabot (`uv` ecosystem,
  monthly, minor+patch grouped) still proposes bumps as lock diffs.
- Python compatibility: `requires-python = ">=3.11"` (`pyproject.toml:9`)
  already covers the CI matrix (3.11/3.13). Verify at lock time that all
  three resolve on both interpreters (see Verification).
- Commands:

```sh
uv add --group ci "pip-audit==2.10.1" "pre-commit==4.7.0" "zizmor==1.31.0"
uv lock
uv sync --locked --group ci
```

### Excluded tools (no change)

- `basedpyright`, `pytest`, `hypothesis`, `pyyaml` — stay in `dev`. Test/type
  gates, already locked, already Dependabot-visible.
- `pyinstaller`, `pillow` — stay in `build`. They ship in the frozen app and
  must reach the `pip-audit` export (`release.yml:167` already passes
  `--group build`).
- `gitleaks`, `ruff`, `markdownlint-cli2`, `check-jsonschema` — stay as
  SHA-pinned pre-commit hook repos (`.pre-commit-config.yaml` remote repos).
  They run in pre-commit-managed envs, not via `uvx`, and `check-pins`
  already guards their SHAs.
- `7zip`/`bsdtar`/`brew sevenzip`, runner images, `BUILD_PYTHON 3.13.17` —
  system/toolchain pins, out of scope.
- `uv` itself — stays in `.github/uv.toml`, guarded by `check-pins` rule 2.
  Do not add `uv` to any dependency group.

### Resolved during review

`dependency-audit.yml:81` passes `--python 3.12` to `uvx zizmor`. PyPI
metadata for `zizmor==1.31.0` declares `Requires-Python: >=3.11` and ships
wheels for CPython 3.11+ on the CI platforms. Drop the `--python 3.12`
override and let the job interpreter run it; re-confirm the resolved
`requires-python` in `uv.lock` after `uv lock`.

## Task 2: rewrite the workflow steps

General pattern: replace `uvx --no-build <tool>==<v> ...` with an explicit
sync plus `uv run --locked --group ci --no-sync <tool> ...`, mirroring
`latest-deps.yml:84-90` (`sync --group build`, then
`run --locked --no-build --no-sync`). Keep every job's existing `--no-build`
/ `--no-install-project` / `PYTHONPATH=src` hardening unchanged; only add
`--group ci`.

| File / job | From | To |
|---|---|---|
| `ci.yml:33` `checks` sync | `uv sync --locked` | `uv sync --locked --group ci` (project install stays; hooks need the project present, as today) |
| `ci.yml:34` `checks` hooks | `uvx --no-build pre-commit==4.7.0 run --all-files --show-diff-on-failure` | `uv run --locked --group ci --no-sync pre-commit run --all-files --show-diff-on-failure` |
| `ci.yml:59,73-74` `audit` | `uv sync --locked`, then `uv export --locked --no-dev ...` + `uvx --no-build pip-audit==2.10.1 -r ...` | `uv sync --locked --group ci`, then `uv export --locked --no-dev --no-group ci --no-hashes --format requirements-txt -o "$RUNNER_TEMP/req.txt"`, then `uv run --locked --group ci --no-sync pip-audit -r "$RUNNER_TEMP/req.txt"` |
| `dependency-audit.yml:56-57` weekly `audit` | same `export` + `uvx pip-audit` as above | same replacement as `ci.yml` `audit` |
| `dependency-audit.yml:70-81` `vulnerable-actions` | `uvx --no-build --python 3.12 zizmor==1.31.0 --format=json .` (job currently has no sync step) | `uv sync --locked --group ci` (add), then `uv run --locked --group ci --no-sync zizmor --format=json .` — drop the obsolete `--python 3.12` override; keep the `GH_TOKEN` fail-closed block, rc 10-14 handling, and the Python annotation filter verbatim |
| `release.yml:73-74` `check-hooks` | `uv sync --locked --no-build --no-install-project` + `uvx --no-build pre-commit==4.7.0 ...` | `uv sync --locked --no-build --no-install-project --group ci` + `uv run --locked --no-build --no-sync --group ci pre-commit run --all-files --show-diff-on-failure` |
| `release.yml:167-168` `check-audit` | `uv export --locked --no-dev --group build ...` + `uvx --no-build pip-audit==2.10.1 ...` | Add `uv sync --locked --no-build --no-install-project --group ci`, then `uv export --locked --no-dev --group build --no-group ci --no-hashes ...`, then `uv run --locked --no-build --no-sync --group ci pip-audit -r ...`. `--group build` stays: the frozen app's deps must stay in the audit. `--no-group ci` keeps the audit scope identical to today (app + build, not the auditing tools themselves). |
| `latest-deps.yml` | no `uvx` calls; it does not run these tools | **No change**, except the "Show what moved" log will now also list `ci`-group moves (desired: that is the Dependabot-preview signal). |

Flags / env notes:

- `--locked`: on every `sync`/`run`/`export`, as today. A stale lock fails
  instead of floating.
- `--no-build`: keep on all `sync`/`run` steps that already carry it
  (`release.yml` gates, `latest-deps.yml` style). `ci.yml:33` `checks` sync
  currently lacks it — leave that line's hardening as-is apart from adding
  the group (changing it is a separate hardening decision).
- `--no-install-project`: keep exactly where it is today (`release.yml`
  check jobs). Do not add it to `ci.yml` `checks`, which intentionally
  installs the project for hooks.
- `--no-sync` on the `uv run` lines: required once the explicit `sync` step
  exists, so the run cannot re-resolve. This matches
  `latest-deps.yml:85-88`. `release.yml`'s `check-audit` job currently has no
  sync step, so it must gain `uv sync --locked --no-build
  --no-install-project --group ci` before its export/run pair; otherwise
  `uv run --no-sync` would have no `ci` environment. The inner `uv run` calls
  inside the `check-pins` (`uv run python ...`) and `basedpyright`
  (`uv run --group build ...`) hooks keep their own flags unchanged.
- `--no-project` steps (`pypi.yml:83`, `release.yml` version readers): do
  **not** add `--group ci` — they deliberately run without the project env.
- Caching: no workflow change. `setup-uv`'s default cache covers the larger
  env automatically; expect a larger cache for the pip-audit, pre-commit and
  zizmor trees and a little extra sync time on a cache miss. Measure the
  first run rather than relying on an estimate. No `UV_CACHE` /
  `cache-dependency-glob` edits needed.
- Header comments to update in the same diff: `ci.yml:1-4`
  ("uvx ... pins an exact version") and `dependency-audit.yml:15-20`
  ("Bump them by hand (or move them into a [dependency-groups] entry)") —
  rewrite to describe the group + `uv run --group ci --locked` form.

Steps that must **not** install the group: `test`
(`ci.yml:36-60`), `check-test` (`release.yml:121-151`), `package`
(`ci.yml:76-91`), `build-*`/`sign-*`/`publish`, `pypi.yml` — they neither
run the three tools nor should pay the sync cost.

## Task 3: `check-pins` / pre-commit / Dependabot interaction

- `hooks/scripts/check_pins.py` today enforces only `uses:` SHAs, `setup-uv`
  version pins, and hook `rev` SHAs. It explicitly does **not** parse `run:`
  text (known hole, archived plan "Known remaining holes"). After this change
  the `uvx ==` pins are gone, so the hole closes by deletion — but nothing
  stops a future `uvx tool==x` from reappearing. Add a rule 4 to
  `check_pins.py`: fail on `run:` steps matching an inline
  `uvx ... <name>==` pin for `pip-audit|pre-commit|zizmor` (and ideally any
  `uvx --no-build <pkg>==` inline pin), with fixture rows in
  `tests/test_check_pins.py` (pass: `uv run --group ci ...`; fail:
  `uvx --no-build pip-audit==...`, `uvx zizmor==...`, `--python 3.12`
  variant). Do not flag the `uvx --from "$wheel" zipseal ...` smoke calls
  (`ci.yml:91`, `pypi.yml:113`); those point at locally built artifacts, not
  registry pins. Update `dev-docs/README.md:131` hooks-table row to mention
  rule 4 and bump that file's `Last reviewed` date in the landing doc
  update.
- Pre-commit hook environments: unchanged.
  `.pre-commit-config.yaml:55-69` `local` hooks (`check-pins` via
  `uv run python`, `basedpyright` via `uv run --group build`) keep their
  entries. Bootstrapping wrinkle: CI's `pre-commit run` itself now comes
  from the `ci` group, and the hooks it spawns re-enter `uv run` — that
  already happens today for `build`, so no new deadlock, but the
  `checks`/`check-hooks` jobs must keep the explicit `sync --group ci`
  *before* the `pre-commit run` line (no `--no-sync` on the sync step).
- Dependabot: PEP 735 support for the `uv` ecosystem landed in
  dependabot-core PR #12720 (merged 2025-07-30; the Python-ecosystem issue
  #10847 was closed on 2026-02-13), so the `ci` group
  (`dependabot.yml:10-31`) is picked up automatically — no config change
  required. Minor/patch bumps
  join the existing `minor-and-patch` group; majors open individually. The
  `github-actions` group is unaffected (it never saw inline `run:` pins).
  Security advisories against `pip-audit`/`pre-commit`/`zizmor` now alert
  via the lock graph, which today is silent. Keep the
  `stream-zip`/`stream-unzip`/`uv-build` carve-outs as-is.

## Risks and trade-offs

- **App dependency closure (the TODO's stated cost): real but bounded.**
  `uv.lock` gains the `ci` group's transitive closure (notably `pip-audit`'s
  dep tree). It does not enter the shipped wheel/sdist
  (`project.dependencies` unchanged) nor the `pip-audit` export scope (kept
  out via `--no-group ci`). Cost is lock-diff size and reviewer attention
  on Dependabot PRs, not runtime attack surface. Mitigation: keep `==` pins
  so each bump is one deliberate PR.
- **Lock churn:** three more tools on the monthly Dependabot cadence.
  Expected: grouped minor/patch PRs, occasional majors. Mitigation: same
  review flow as `dev`/`build` bumps; `latest-deps.yml` surfaces breakage
  weekly before the lock refresh.
- **CI cost:** one extra group sync in 5 jobs (`checks`, 2x `audit`,
  `check-hooks`, `check-audit`) + a new sync in `vulnerable-actions`.
  Small Linux-minutes increase; macOS jobs untouched.
- **Hash verification gain:** `uv.lock` records `sha256` per file;
  `--locked` enforces the exact resolved tree. Stronger than today's `==` +
  PyPI immutability (which blocks same-version swaps but verifies nothing
  at install). Residual: still trusts the lock at bump-review time — review
  the diff, as with `dev`/`build`.
- **Local developer setup:** `uv sync` (default: project + `dev`) no longer
  suffices to run the gates that CI runs from the group. Document
  `uv run --group ci pre-commit install` and
  `uv run --group ci pre-commit run --all-files` (or sync `--group ci` and
  activate that environment) in `AGENTS.md`; a bare `pre-commit install` is
  no longer available after a plain `uv sync`.
- **Python 3.11/3.13:** `pip-audit` supports >=3.10, `pre-commit` and
  `zizmor` 1.31.0 support >=3.11; the obsolete `--python 3.12` override can
  be dropped. Re-confirm the locked `requires-python` after `uv lock`.
- **Rollback:** single revert — restore the six `uvx ...==...` call sites
  (2 pre-commit, 3 pip-audit, 1 zizmor), drop the `ci` group, `uv lock`, and
  **revert `check-pins` rule 4** (or relax it to allow those inline pins). Do
  not restore the inline pins while rule 4 still rejects them, or workflows
  will fail `check-pins` on the next push.

## Verification

```sh
export RUNNER_TEMP="$(mktemp -d)"   # also serves the export below
uv lock --check
uv sync --locked --group ci
uv run --locked --group ci --no-sync pre-commit --version   # expect 4.7.0
uv run --locked --group ci --no-sync pip-audit --version    # expect 2.10.1
uv run --locked --group ci --no-sync zizmor --version       # expect 1.31.0
uv sync --locked --group ci --python 3.11
uv run --locked --group ci --no-sync --python 3.11 pip-audit --version
uv run --locked --group ci --no-sync --python 3.11 pre-commit --version
uv run --locked --group ci --no-sync --python 3.11 zizmor --version
uv sync --locked --group ci --python 3.13
uv run --locked --group ci --no-sync --python 3.13 pip-audit --version
uv run --locked --group ci --no-sync --python 3.13 pre-commit --version
uv run --locked --group ci --no-sync --python 3.13 zizmor --version
uv export --locked --no-dev --no-group ci --no-hashes --format requirements-txt -o "$RUNNER_TEMP/req.txt"
uv run --locked --group ci --no-sync pip-audit -r "$RUNNER_TEMP/req.txt"
uv run --locked --group ci --no-sync pre-commit run --all-files --show-diff-on-failure
uv run python hooks/scripts/check_pins.py .pre-commit-config.yaml .github/workflows/ci.yml .github/workflows/dependency-audit.yml .github/workflows/release.yml .github/uv.toml
uv run pytest -q -k 'check_pins or pins'
uv run --locked --group ci --no-sync pre-commit run --all-files
grep -rnE 'uvx.*(pip-audit|pre-commit|zizmor)' .github/workflows/  # expect empty
```

### Acceptance criteria

- `uv.lock` contains `ci = [pip-audit, pre-commit, zizmor]` under
  `[package.metadata.requires-dev]` with `==` specifiers and hashes;
  `git diff --stat` shows `pyproject.toml` (`[dependency-groups]`) +
  `uv.lock` only for the tooling commit.
- No `uvx` invocation with an inline `pip-audit|pre-commit|zizmor` pin
  remains in any workflow.
- `check-pins` passes on the tree; new rule-4 fixture rows pass.
- `GH_TOKEN`-guarded zizmor step still fails closed on empty token and
  still gates only on `known-vulnerable-actions` (rc handling unchanged).
- Green CI on a PR: `CI / checks`, `CI / Tests (3.11/3.13 x ubuntu/macos)`,
  `CI / Dependency audit`, `Dependency audit / audit (weekly)` +
  `vulnerable-actions`, plus a `workflow_dispatch` rehearsal of
  `release.yml` (`check-hooks`, `check-test`, `check-audit` green;
  `build-*` unaffected).
- `latest-deps.yml` weekly run still passes (it re-resolves including `ci`;
  "Show what moved" may list `ci` moves — informational only).

## Docs / TODO / lifecycle

- This plan file follows `dev-docs/README.md:38-60`: `draft` -> `approved`
  -> `in-progress` (tick boxes only when verified) -> `complete`, then
  `git mv` to `plans/archive/`. Never delete a plan.
- `CHANGELOG.dev.md`: yes — one `### Changed` entry under `[Unreleased]`
  (internal CI/harness change), e.g. "CI-only tools move from inline
  `uvx ==` pins to a locked `ci` dependency group run with
  `uv run --group ci --locked`; Dependabot now proposes bumps with hashes."
- `TODO.md`: delete the `pip-audit`/`pre-commit`/`zizmor` bullet
  (`TODO.md:20-26`) in the landing commit; while this plan is active the
  item links here.
- `dev-docs/releasing.md:414-422` ("Tool pins" section): update — the `uvx`
  pins paragraph moves to the `ci` group description; keep the
  `.github/uv.toml` and `BUILD_PYTHON` paragraphs unchanged, and bump its
  `Last reviewed` marker to the landing date.
- `dev-docs/README.md:131` hooks table: extend the `check-pins` row with the
  new `run:`-pin rule and bump its `Last reviewed` marker to the landing
  date.
- `AGENTS.md`: update the gate commands to `uv sync --group ci`,
  `uv run --group ci pre-commit install` and
  `uv run --group ci pre-commit run --all-files`. Bump its `Last reviewed`
  marker to the landing date. No new policy section.
- `SPEC.md`, `user-docs/`: no change (no user-visible behavior).
- `CHANGELOG.md`: no entry (not user-visible).

## Implementation order (small reviewable commits, one PR)

1. **Tooling commit:** `pyproject.toml` `ci` group + `uv lock`. Verify with
   the `lock --check` / version commands above. Review surface:
   `pyproject.toml` + `uv.lock` diff only.
2. **Workflow commit:** `ci.yml`, `dependency-audit.yml`, `release.yml`
   step rewrites + header-comment updates (table in Task 2). Verify `grep`
   for residual `uvx` pins; run the gate commands locally.
3. **Guard commit:** `check_pins.py` rule 4 + `tests/test_check_pins.py`
   rows + `dev-docs/README.md` hooks-table line. Verify
   `uv run pytest -q -k check_pins` and the real-tree test.
4. **Close-out commit:** plan `Status: complete` + `git mv` to
   `plans/archive/`, `TODO.md` line deletion, `CHANGELOG.dev.md` entry,
   `dev-docs/releasing.md` tool-pins update, and `Last reviewed` bumps for
   `AGENTS.md`, `dev-docs/README.md` and `dev-docs/releasing.md` because all
   three are edited. Final `uv run --locked --group ci pre-commit run
   --all-files` + full `uv run pytest -q`.

Do not bundle with the GUI/drag-and-drop, Windows-port, or 7z-format TODO
items.

## Checklist

- [x] Task 1: `ci` group added, `uv lock` fresh, versions verified on 3.11 and 3.13; `zizmor` 3.11+ requirement recorded and the `--python 3.12` override dropped.
- [x] Task 2: all six `uvx` call sites rewritten (2x pre-commit, 3x pip-audit, 1x zizmor + new sync), header comments updated, `grep` for residual inline pins empty.
- [x] Task 3: `check-pins` rule 4 + fixture rows land and pass; hooks table updated; Dependabot `uv` coverage confirmed (no `dependabot.yml` change needed).
- [x] Verification block green locally; PR CI green on head `08294a7`
  ([run 46996153887](https://github.com/kgforais1/zipseal/actions/runs/46996153887)):
  `Hooks`, `Dependency audit`, tests, and `Known-vulnerable actions (zizmor)`;
  weekly `Dependency audit (weekly)` skipped on PRs as designed.
- [ ] `release.yml` `check-*` rehearsal via `workflow_dispatch` on this
  branch (not run on this head; run before merge or rely on the matching jobs
  in `ci.yml`).
- [x] `latest-deps.yml` still targets `main` only (no PR trigger); the last
  scheduled green run predates this head — re-check after merge if `uv.lock`
  churns.
- [x] Close-out: plan archived, TODO line deleted, `CHANGELOG.dev.md` +
  `releasing.md` updated, `Last reviewed` bumped for `AGENTS.md`,
  `dev-docs/README.md` and `dev-docs/releasing.md`.
