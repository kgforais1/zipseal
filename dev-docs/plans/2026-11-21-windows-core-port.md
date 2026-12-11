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
- Slice 5: `windows-2025` matrix, Windows test triage, artifact smoke,
  packaging, acceptance, docs.

## Slice 1 — spike, interface, POSIX backend

Goal: an internal filesystem interface the core calls, implemented for POSIX
with identical behaviour, plus a recorded Windows spike that settles the
handle, identity and I/O questions before Windows code is written.

### What moves behind the interface

Every OS primitive in the four modules, plus the byte I/O and the primitives
`write.py` and `zipcheck.py` sit on, goes through `fs.py`:

| Call site | Today | Backend operation |
|---|---|---|
| `collect.py:176` | `os.open(parent, O_DIRECTORY)` | `open_root(path)` |
| `collect.py:182,213` | `os.stat(name, dir_fd=..., follow_symlinks=...)` | `stat_at(parent, name, follow=)` |
| `collect.py:199` | `os.fwalk(top, dir_fd=...)` | `walk(root, top, follow=)` |
| `collect.py:202` | `os.fstat(dirfd)` | `fstat(handle)` |
| `collect.py:48` | `os.close(fd)` | `close(handle)` |
| `collect.py:98` | `os.stat(out.parent)` | `stat_path(path)` |
| `sources.py:26,33,37,41` | `O_NOFOLLOW`/`O_DIRECTORY`, `os.open(dir_fd)`, `os.fstat` | `open_dir_at`, `stat_at`, `fstat` |
| `sources.py:35,46` | non-blocking leaf open + `os.set_blocking` | `open_leaf_at`, `set_blocking` |
| `sources.py:70,84` | `os.read`, `os.close` | `read`, `close` |
| `verify.py:102,123` | `os.open(O_RDONLY + O_NOFOLLOW)`, `os.close` | `open_for_verify`, `close` |
| `verify.py:21-22` | `os.lseek`, `os.read` | `rewind`, `read` |
| `write.py:259,267,271` | `os.write`, `os.fsync`, `os.close` | `write`, `fsync`, `close` |
| `zipcheck.py:239,241` | `os.pread`, `os.fstat` | `pread`, `fstat` |
| `output.py:56,69,183` | `os.listdir` | `listdir` |
| `output.py:88,249` | `os.open(... O_EXCL + O_NOFOLLOW, 0o600)` | `create_exclusive` |
| `output.py:93,147` | `os.link` | `link` |
| `output.py:142` | `os.path.lexists` | `lexists` |
| `output.py:144,218` | `os.rename` | `rename(replace=)` |
| `output.py:102,152,172,208,232` | `os.unlink` | `unlink` |
| `pipeline.py:163` | `os.stat(path).st_size` | `stat_path` |
| `passwords.py:91` | `os.fstat(file.fileno())` | stays on the Python file object |

`FileEntry.root` becomes a `Handle` and `FileEntry.chain` a tuple of opaque
`StatId`s, so shared code never names `st_dev`/`st_ino`. `_walk_dir` consumes
`relparts` from `walk` instead of splitting `dirpath`.

### Chunks (each a commit, each reviewed)

- [ ] **1. Spike probe.** `tests/test_windows_spike.py`, marked
      `windows_spike` and skipped off Windows, using `ctypes` and `msvcrt` to
      answer:
      - `CreateFileW` on a directory with `FILE_FLAG_BACKUP_SEMANTICS`, and
        whether a child can be opened relative to that handle with
        `NtCreateFile` + `OBJECT_ATTRIBUTES.RootDirectory`;
      - `GetFileInformationByHandle` volume serial and file index, and how it
        maps to `os.stat().st_dev`/`st_ino`;
      - `FILE_FLAG_OPEN_REPARSE_POINT` on a symlink and a junction, and the
        `FILE_ATTRIBUTE_REPARSE_POINT`/`st_reparse_tag` values;
      - `msvcrt.open_osfhandle` over a Win32 handle, then `os.read`,
        `os.lseek`, `os.write`, `os.fsync` and a `pread` emulation;
      - `os.open(..., O_EXCL)`, `os.link` and `MoveFileEx` with and without
        `REPLACE_EXISTING`, including failures on FAT/exFAT and AV-locked
        files.
      `.github/workflows/windows-spike.yml` runs it on `windows-2025` for
      `push` to this branch with a `paths` filter (a `workflow_dispatch` only
      works once the file is on `main`). Findings are recorded here; the
      workflow stays as a manual diagnostic and the probe stays as a skipped
      test.
- [ ] **2. `src/zipseal/fs.py`.** `Handle`, `Stat`, `StatId`, `Walk`, the
      `Backend` protocol and the POSIX implementation, selected by a factory.
      New `tests/test_fs.py`.
- [ ] **3. `collect.py` through the backend.** Roots and chains become opaque;
      the collector keeps arcname, exclusion, collision and pruning logic.
      Existing tests pass except `test_roots_closed`, which must check the
      backend's own `fstat` after close instead of `os.fstat` on an fd.
- [ ] **4. Remaining modules through the backend.** `sources.py`, `verify.py`,
      `write.py`, `zipcheck.py`, `output.py` and `pipeline.py`. `zipcheck`
      takes a `read_at` callable (or the backend plus handle) instead of an fd.
      Existing suites pass unchanged.
- [ ] **5. Docs.** `SPEC.md` §6.5/§6.7 note the per-platform implementation;
      `AGENTS.md` layout adds `fs.py`; `CHANGELOG.dev.md` entry.

### Interface sketch

```python
class Backend(Protocol):
    # names and handles
    def open_root(self, path: Path) -> Handle: ...
    def open_dir_at(self, parent: Handle, name: str) -> Handle: ...
    def open_leaf_at(self, parent: Handle, name: str) -> Handle: ...
    def open_for_verify(self, path: Path) -> Handle: ...
    def stat_at(self, parent: Handle, name: str, *, follow: bool) -> Stat: ...
    def stat_path(self, path: Path, *, follow: bool = True) -> Stat: ...
    def fstat(self, handle: Handle) -> Stat: ...
    def walk(self, root: Handle, top: str, *, follow: bool) -> Iterator[Walk]: ...
    # I/O on handles
    def read(self, handle: Handle, size: int) -> bytes: ...
    def pread(self, handle: Handle, size: int, offset: int) -> bytes: ...
    def write(self, handle: Handle, data: bytes) -> int: ...
    def rewind(self, handle: Handle) -> None: ...
    def fsync(self, handle: Handle) -> None: ...
    def set_blocking(self, handle: Handle, blocking: bool) -> None: ...
    def close(self, handle: Handle) -> None: ...
    # names and directories
    def listdir(self, path: Path) -> list[str]: ...
    def lexists(self, path: Path) -> bool: ...
    def rename(self, src: Path, dst: Path, *, replace: bool) -> None: ...
    def link(self, src: Path, dst: Path) -> None: ...
    def unlink(self, path: Path) -> None: ...
```

`Stat` carries `identity: StatId` (opaque, hashable), `kind` in
`file`/`dir`/`link`/`other`, `is_reparse: bool`, `mode`, `size` and `mtime`.
`Walk` yields `(relparts, dirnames, filenames, handle)`. On POSIX `Handle`
wraps an fd and `StatId` is `(st_dev, st_ino)`; on Windows they are a
`CreateFileW` handle and (volume serial, file index).

### Test plan

- The full fast suite passes after chunks 3 and 4; that is the
  no-behaviour-change gate. It is not a parity gate: the existing tests never
  touch `fs.py`.
- `tests/test_fs.py` covers identity, follow/no-follow stat, rejecting a
  directory open as a file, exclusive create, close-on-error, walk order and
  `relparts`, `read`/`pread`/`rewind`, and `rename(replace=)`.
- Contract tests: a component swapped between stat and open (TOCTOU) is
  refused; a symlink at the leaf is refused; exclusive create races lose
  cleanly; a failing operation closes every handle it opened.
- Windows reparse and identity tests are Slice 2 work. Slice 5 adds triage for
  the existing tests that cannot run unchanged on Windows (`chmod`, undecodable
  names, symlink privilege).

### Open questions for review

- Is one `Backend` protocol with I/O on it right, or should byte I/O stay on
  raw fds for POSIX and only the Windows backend wrap `ReadFile`?
- Does the spike need `NtCreateFile`, or is `CreateFileW` plus full paths
  enough for a fail-closed design (re-open every component and compare
  identity)?
- Should `walk` yield handles or `(relparts, dirnames, filenames)` plus a
  `dir_handle` passed back in for stat? The collector needs the latter to
  prune.
- Any remaining primitive the inventory misses (`os.utime`, directory fsync,
  `st_nlink`)?

### Estimate

Slice 1: 4–6 focused days, including the spike and the contract tests.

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
