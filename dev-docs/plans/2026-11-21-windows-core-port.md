# Plan: Windows filesystem backend

Date: 2026-11-21 (slice 1 planned 2026-12-11)
Status: draft
Linked: `TODO.md` "Port the core's filesystem layer to Windows…";
[investigation](../investigations/2026-11-21-windows-core-portability.md);
PR #26 (draft build half)

## Goal

Make the frozen Windows GUI able to create, verify and open archives with the
same safety properties as macOS/Linux: no symlink or reparse traversal, held
identity checks, no plaintext, and no clobbering. Keep the business logic
shared; replace only the OS primitives.

## Non-goals

- No path-based `os.scandir` implementation that claims `SPEC.md` §6.5 parity.
- No Windows arm64, Store/MSIX or signing work here.
- No change to the macOS/Linux behavior.

## Decisions

1. **Filesystem backend abstraction.** A small internal interface with POSIX
   and Windows implementations; `Collection.roots` becomes opaque handles.
   Backends own walking, component open/stat, identity, exclusive create,
   verification reopen and close. Excludes/collisions, change detection,
   publication/rollback and archive logic stay shared.
2. **Reparse points.** Treat every reparse point (symlink, junction, mount
   point, other) as unsafe by default; disable `--follow-symlinks` on Windows
   until supported. Detect `FILE_ATTRIBUTE_REPARSE_POINT`/`st_reparse_tag`, not
   only `S_ISLNK`.
3. **Native spike before implementation.** Prove `CreateFileW` with
   `FILE_FLAG_OPEN_REPARSE_POINT`/`BACKUP_SEMANTICS` and
   `GetFileInformationByHandle`; if component-relative opens need
   `NtCreateFile` + `OBJECT_ATTRIBUTES.RootDirectory`, record the failing
   behavior and the design here before writing the backend.
4. **ACLs.** `0o600` is not a POSIX ACL on Windows. Implement a restrictive
   output ACL or re-express the `SPEC.md` requirement explicitly; do not
   silently weaken it.
5. **Tests before packaging.** Add `windows-2025` to the full pytest matrix and
   an extracted-artifact archive smoke (create/decrypt/open). Launch-only
   never passes.

## Slices

The port ships in slices, each its own branch and pull request. This file is
the roadmap; the checklist for the current slice is below it.

- **Slice 1 (this branch): spike + backend interface with the POSIX backend.**
  No behaviour change; macOS and Linux run the same operations through `fs.py`.
  The Windows implementation starts only after the spike answers Decision 3.
- Slice 2: Windows collection and walking (reparse defaults, identity).
- Slice 3: Windows source opening and race tests.
- Slice 4: Windows output create/verify/reopen, ACL and publication.
- Slice 5: `windows-2025` matrix, artifact smoke, packaging, acceptance, docs.

## Slice 1 — spike, interface, POSIX backend

Goal: an internal filesystem interface the four modules call, implemented for
POSIX with identical behaviour, plus a recorded Windows spike that settles the
handle and identity questions before Windows code is written.

### Chunks (each a commit, each reviewed)

- [ ] **1. Spike probe.** `tests/test_windows_spike.py`, marked
      `windows_spike` and skipped off Windows, using `ctypes` to answer:
      - `CreateFileW` on a directory with `FILE_FLAG_BACKUP_SEMANTICS`, and
        whether a child can be opened relative to that handle (with
        `NtCreateFile` + `OBJECT_ATTRIBUTES.RootDirectory` if needed);
      - `GetFileInformationByHandle` volume serial and file index, and how it
        maps to `os.stat().st_dev`/`st_ino`;
      - `FILE_FLAG_OPEN_REPARSE_POINT` on a symlink and a junction, and the
        `FILE_ATTRIBUTE_REPARSE_POINT`/`st_reparse_tag` values;
      - `os.open(..., O_EXCL)` and `os.link` behaviour and their errors.
      A temporary `.github/workflows/windows-spike.yml` (`workflow_dispatch`,
      `windows-2025`) runs it. Findings go in this plan; the workflow and probe
      are removed before the PR unless review keeps them.
- [ ] **2. `src/zipseal/fs.py`.** `Handle`, `Stat`, a `Backend` protocol and the
      POSIX implementation. New `tests/test_fs.py` covers identity, stat-at,
      exclusive create, error-close and walk order.
- [ ] **3. `collect.py` through the backend.** `Collection.roots` holds opaque
      handles; `_Walker` uses the backend walk and stat. No test changes: the
      existing collect suite must pass unchanged.
- [ ] **4. `sources.py`, `verify.py`, `output.py` through the backend.** Same
      constraint: existing suites pass unchanged; `create_exclusive`, the
      verify reopen and the publication primitives move behind the interface.
- [ ] **5. Docs.** `SPEC.md` §6.5/§6.7 note that the guarantees are implemented
      per platform; `AGENTS.md` layout adds `fs.py`; `CHANGELOG.dev.md` entry.

### Interface sketch

```python
class Backend(Protocol):
    def open_root(self, path: Path) -> Handle: ...
    def stat_at(self, parent: Handle, name: str, *, follow: bool) -> Stat: ...
    def open_dir_at(self, parent: Handle, name: str) -> Handle: ...
    def open_file_at(self, parent: Handle, name: str) -> Handle: ...
    def walk(self, root: Handle, top: str, *, follow: bool) -> Iterator[Walk]: ...
    def fstat(self, handle: Handle) -> Stat: ...
    def open_for_verify(self, path: Path) -> Handle: ...
    def create_exclusive(self, path: Path, mode: int) -> Handle: ...
    def stat_path(self, path: Path, *, follow: bool) -> Stat: ...
    def rename(self, src: Path, dst: Path) -> None: ...
    def link(self, src: Path, dst: Path) -> None: ...
    def unlink(self, path: Path) -> None: ...
```

`Walk` yields `(relparts, dirnames, filenames, handle)`, so the collector keeps
its arcname, exclusion and collision logic. Identity is `(st_dev, st_ino)` on
POSIX and (volume serial, file index) on Windows, opaque to callers.

### Test plan

- The fast suite (762 tests) passes unchanged after chunks 3 and 4; that is the
  no-behaviour-change gate.
- `tests/test_fs.py` covers handle identity, stat-at, exclusive create, walk
  order and close-on-error for the POSIX backend.
- The spike is proved by the Windows job output, recorded here; it is not part
  of the permanent matrix.
- `7zz` and `bsdtar` tests are untouched.

### Open questions for review

- Is `Backend` the right boundary, or should POSIX handles stay plain `int`s
  with a Windows-only wrapper?
- Does the spike need `NtCreateFile`, or is `CreateFileW` plus full paths enough
  for a fail-closed design (re-open each component and compare identity)?
- Should the spike job be deleted before the PR or kept as a manual diagnostic?
- Which operations does the sketch still miss (`os.set_blocking`, `st_nlink`,
  `os.replace` rollback paths, directory fsync, anything in `zipcheck`)?

### Estimate

Slice 1: 3–5 focused days; the spike may be half a day if `CreateFileW` suffices.

## Phases

- [ ] Design/native spike; record findings here.
- [ ] Backend interface + opaque root handles; POSIX backend unchanged.
- [ ] Windows collection/walking; reparse defaults; identity checks.
- [ ] Windows source opening and race tests.
- [ ] Windows output create/verify/reopen; ACL decision; publication.
- [ ] Windows tests: archive variants, replacement races, reparse points,
      no-clobber, hardlink rollback, Unicode/long paths, output-inside-input.
- [ ] CI: `windows-2025` in `check-test`; artifact archive smoke in
      `release.yml`.
- [ ] Packaging/acceptance/docs: PR #26, `SPEC.md`, `releasing.md`, manual
      acceptance.

## Test list

- [ ] `windows-2025` × Python 3.11/3.13 runs the fast suite.
- [ ] Basic, split and `--hide-names` archives are created and decrypt/open.
- [ ] Source/temp/final reparse points are rejected; junction tests are
      mandatory, symlink tests conditional on privilege.
- [ ] File and parent replacement, same-size swaps, growth/shrink and
      final-name races fail closed.
- [ ] Output no-clobber, `--force` rollback and hardlink publication.
- [ ] Unicode/long paths and output-inside-input.
- [ ] Extracted frozen artifact creates and opens an archive; launch-only
      does not pass.

## Estimate

15–26 person-days (3–5 focused weeks); see the investigation's phase table.

## Risks

Rooted Windows opens; identity across NTFS/ReFS/network volumes; sharing/AV
interference; ACL semantics.

## Review changes

- 2026-11-21: Draft from the investigation and the Greptile P1; no
  implementation started.
