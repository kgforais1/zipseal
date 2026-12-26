# Plan: Windows filesystem backend

Date: 2026-11-21
Status: in-progress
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
  packaging, acceptance, docs. Planned in
  [the packaging plan](2026-12-23-windows-packaging.md).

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
| `sources.py:26,33,37,41` | `O_NOFOLLOW`/`O_DIRECTORY`, `os.open(dir_fd)`, `os.fstat` | `open_dir_at`, `fstat` |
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

`FileEntry.root` becomes `Handle | None` (synthetic entries use `None`) and
`FileEntry.chain` a tuple of opaque `StatId`s, so shared code never names
`st_dev`/`st_ino`. `sources.open_source` uses `entry.root` directly;
`Collection.roots` exists only to own and close the handles. `_walk_dir`
consumes `relparts` from `walk` instead of splitting `dirpath`.

### Chunks (each a commit, each reviewed)

- [x] **1. Spike probe.** `tests/test_windows_spike.py`, marked
      `windows_spike`, registered in `pyproject.toml` and deselected by
      default like `slow`/`gui`; it skips off Windows. Windows-only names
      (`msvcrt`, `ctypes.wintypes`) live under a module-level
      `sys.platform == "win32"` guard, so collection works everywhere.
      It uses `ctypes` and `msvcrt` to answer:
      - `CreateFileW` on a directory with `FILE_FLAG_BACKUP_SEMANTICS`, and
        whether a child can be opened relative to that handle with
        `NtCreateFile` + `OBJECT_ATTRIBUTES.RootDirectory`;
      - `GetFileInformationByHandle` volume serial and file index, and how it
        maps to `os.stat().st_dev`/`st_ino`;
      - `FILE_FLAG_OPEN_REPARSE_POINT` on a symlink and a junction, and the
        `FILE_ATTRIBUTE_REPARSE_POINT`/`st_reparse_tag` values;
      - `msvcrt.open_osfhandle` over a Win32 handle, then `os.read`,
        `os.lseek`, `os.write`, `os.fsync` and a `pread` emulation;
      - `os.set_blocking` on such an fd, or the error that makes the backend
        treat blocking as a no-op on Windows;
      - `os.open(..., O_EXCL)`, `os.link` and `MoveFileEx` with and without
        `REPLACE_EXISTING`, including failures on FAT/exFAT and AV-locked
        files.
      `.github/workflows/windows-spike.yml` runs it on `windows-2025` for
      `push` to this branch with a `paths` filter (a `workflow_dispatch` only
      works once the file is on `main`). Findings are recorded here; the
      workflow stays as a manual diagnostic and the probe stays as a skipped
      test.
- [x] **2. `src/zipseal/fs.py`.** `Handle`, `Stat`, `StatId`, `Walk`, the
      `Backend` protocol and the POSIX implementation, selected by a factory.
      New `tests/test_fs.py`.
- [x] **3. `collect.py` through the backend.** Roots and chains become opaque;
      the collector keeps arcname, exclusion, collision and pruning logic.
      Existing tests pass except the sites that build synthetic entries:
      `test_roots_closed` checks handles through the backend, and
      `pipeline.py:43`, `tests/test_plan.py:21` and
      `tests/test_hide_names.py:88` pass `root=None` instead of `0`/`-1`.
      Synthetic entries carry no root and an empty chain.
- [x] **4. Remaining modules through the backend.** `sources.py`, `verify.py`,
      `write.py`, `zipcheck.py`, `output.py` and `pipeline.py`. `zipcheck`
      takes a `read_at` callable (or the backend plus handle) instead of an fd.
      `publish` maps `rename(replace=False)` for the backup move
      (`output.py:144`) and `rename(replace=True)` for the rollback restore
      (`output.py:218`); swapping them breaks publish or rollback.
      Existing suites pass; the monkeypatch sites moved to the backend
      signatures.
- [x] **5. Docs.** `SPEC.md` §6.5 notes the backend; `AGENTS.md` layout adds
      `fs.py`; `CHANGELOG.dev.md` entry.

### Interface sketch

```python
class Backend(Protocol):
    # names and handles
    def open_root(self, path: Path) -> Handle: ...
    def open_dir_at(self, parent: Handle, name: str, *, follow: bool) -> Handle: ...
    def open_leaf_at(self, parent: Handle, name: str, *, follow: bool) -> Handle: ...
    # always opens without following a symlink or reparse point
    def open_for_verify(self, path: Path) -> Handle: ...
    def create_exclusive(self, path: Path, mode: int) -> Handle: ...
    def stat_at(self, parent: Handle, name: str, *, follow: bool) -> Stat: ...
    def stat_path(self, path: Path, *, follow: bool = True) -> Stat: ...
    def fstat(self, handle: Handle) -> Stat: ...
    def walk(self, root: Handle, top: str, *, follow: bool) -> Iterator[Walk]: ...
    # I/O on handles
    def read(self, handle: Handle, size: int) -> bytes: ...
    def pread(self, handle: Handle, size: int, offset: int) -> bytes: ...
    def write(self, handle: Handle, data: bytes | memoryview) -> int: ...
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
`file`/`dir`/`link`/`other`, `is_reparse: bool`, `mode` (`stat.S_IMODE`
permission bits; `kind` carries the file type), `size` and `mtime`.
On POSIX `Handle` wraps an fd and `StatId` is `(st_dev, st_ino)`; on Windows
they are a `CreateFileW` handle and (volume serial, file index).

`Walk` is an `os.walk`-style generator yielding
`(relparts, dirnames, filenames, handle)`. `dirnames` is the live list the
backend reads back after the body, so the collector prunes in place.
`handle` is valid while the walk is inside or below that directory, and
ancestor handles stay open while the walk descends. The generator closes
them when it leaves the directory or finishes, or when the iterator is
closed after an error or an early exit; `collect` closes it in a `finally`,
and a contract test checks that the handles are closed afterwards.
`Collection` keeps a `Backend` and closes each root exactly once through it.

`StatId` must be comparable and hashable, and `stat_path`, `stat_at` and
`fstat` return the same representation per backend: `_OutputFilter`
compares the output folder's `stat_path` identity with the walked folder's
`fstat`. `listdir` is path-based and used only for the output tree; input
traversal never re-looks-up a path.

Exception contract: the backend raises the stdlib subclasses the call sites
already branch on. `link` and `create_exclusive` raise `FileExistsError`,
and cleanup paths rely on `FileNotFoundError`; a Windows backend that
raises bare `OSError` would silently change `publish`, `_rollback` and
`cleanup`. Everything else raises `OSError` as today.

`create_exclusive(path, mode)` keeps the mode argument: POSIX passes it to
`os.open` unchanged, and on Windows it is the Decision-4 ACL obligation —
apply a restrictive ACL or refuse; never create a full-access file.
`rename(replace=True)` is `os.replace` on POSIX and `MoveFileEx` with
`REPLACE_EXISTING` on Windows. `rename(replace=False)` declares that the caller expects the destination not
to exist. Windows enforces it: `MoveFileEx` without `REPLACE_EXISTING` fails
on an existing destination. POSIX maps it to `os.rename`, which is atomic
but replaces; no portable POSIX primitive enforces the negative, so
enforcement is Windows-only. The only caller (`output.py:144`) passes a
fresh token name, so this is an assertion, not a safety boundary.

### Spike findings

Run 48710735863 on `windows-2025`, 2026-12-11:

- **Relative opens work.** `NtCreateFile` with `OBJECT_ATTRIBUTES.RootDirectory`
  returned `STATUS_SUCCESS` for a child of a held directory handle, so the
  backend does not need full-path reopens: descriptor-relative traversal is
  available on Windows.
- **Identity is the handle's, not `st_dev`'s.** `GetFileInformationByHandle`
  gives (volume serial, 64-bit file index). On this runner the index equals
  `os.stat().st_ino`, but `os.stat().st_dev` was `0x984cdb17_4cdaeece` while
  the serial is `0x4cdaeece`: `st_dev` embedded the serial in its low 32 bits
  and was not equal to it. CPython does not promise that mapping, so the
  backend must compare its own identities and never a handle identity against
  `st_dev`.
- **Reparse points are distinguishable.** A directory symlink has
  `FILE_ATTRIBUTE_REPARSE_POINT` (`0x410` with the directory bit) and tag
  `0xA000000C`; a junction has the same attribute and tag `0xA0000003`.
  Opening with `FILE_FLAG_OPEN_REPARSE_POINT` returns the link's identity,
  which differs from the followed target's.
- **CRT fds work.** `msvcrt.open_osfhandle` handles accept `os.read`,
  `os.lseek`, `os.write` (bytes and `memoryview`) and `os.fsync`, and a
  `pread` emulation via `lseek` + `read`. `O_BINARY` is required: the CRT
  defaults to text mode.
- **`os.set_blocking` is unsupported** on a Windows file fd
  (`OSError(22, 'The parameter is incorrect', winerror=87)`), so the backend's
  `set_blocking` is a no-op there.
- **Collision errors already match.** `O_EXCL` and `os.link` raise
  `FileExistsError`, and `MoveFileEx` without `REPLACE_EXISTING` raised
  `FileExistsError` with `winerror=183` on its own. No translation is needed
  for these two paths.
- **Unanswered:** FAT/exFAT and antivirus-locked files were not exercised on
  the runner's NTFS. Slice 4's Windows tests must cover `os.link` and
  `MoveFileEx` behaviour there; the plan's existing risk note stands.

### Test plan

- The full fast suite passes after chunks 3 and 4; that is the
  no-behaviour-change gate. It is not a parity gate: no existing test imports
  or targets `fs.py` directly.
- `tests/test_fs.py` covers identity, follow/no-follow stat, `open_dir_at`
  on a file failing, `open_leaf_at` leaving the `S_ISREG` decision to
  `sources.open_source`, exclusive create, close-on-error, walk order and
  `relparts` including abandonment, `read`/`pread`/`rewind`, `write` +
  `fsync`, `set_blocking`, `lexists`, `link`/`unlink`, and
  `rename(replace=True/False)`; `replace=False` onto an existing destination
  replaces on POSIX and fails on Windows, and the test asserts both.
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
- Can the Windows backend honour the live-dirnames, one-handle-per-iteration
  contract without buffering a whole directory or keeping a directory handle
  open past the next iteration?
- Any remaining primitive the inventory misses (`os.utime`, directory fsync,
  `st_nlink`)?

### Estimate

Slice 1: 4–6 focused days, including the spike and the contract tests.

## Slice 2 — Windows collection and walking

Goal: a `WindowsBackend` in `src/zipseal/fs_windows.py` that answers the whole
`Backend` protocol so `collect()` walks inputs on Windows with the properties
`SPEC.md` §6.5 asks for, and a `windows-2025` job that runs the collection
tests. Methods that belong to later slices fail closed rather than
half-working. The POSIX backend is unchanged. Shared collector logic changes
in one deliberate way: when a name listed as a file is a directory by the time
it is stat'ed, `collect` now aborts with an `InputError` instead of archiving
the directory empty and losing its contents. That applies to every platform.

### Chunks (each a commit, each reviewed)

- [x] **1. Spike 2 (native).** Extend `tests/test_windows_spike.py` and run it
      on `windows-2025`, to answer what collection still needs:
      - open masks, per method: directories (`open_root`, `open_dir_at`) with
        `FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES | SYNCHRONIZE` and
        `FILE_FLAG_BACKUP_SEMANTICS`; leaves (`open_leaf_at`,
        `open_for_verify`) with `GENERIC_READ | FILE_READ_ATTRIBUTES |
        SYNCHRONIZE`, because the collector reads from them later;
        `create_exclusive` (Slice 4) with
        `GENERIC_WRITE | DELETE | SYNCHRONIZE` (`DELETE` lets a failure delete
        through the handle), `CREATE_NEW` and no sharing; every read open carries
        `FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE`, and
        `FILE_FLAG_OPEN_REPARSE_POINT` only when `follow=False`;
      - `msvcrt.open_osfhandle` on a **directory** handle (spike 1 proved file
        handles only), then that `os.close` releases it and reads/seeks fail
        on a directory as expected;
      - `NtQueryDirectoryFile` with `FileFullDirectoryInformation` on that
        handle: buffer sizing and paging — process entries until
        `NextEntryOffset == 0`, then call again unless the status is
        `STATUS_NO_MORE_FILES`; `STATUS_BUFFER_OVERFLOW` means more data is
        pending and the buffer must grow; `RestartScan` on the first call
        only; what a change during enumeration does, and whether
        `.`/`..` come back;
      - `NtQueryInformationFile(FileAttributeTagInformation)`: attributes plus
        reparse tag from a handle, with `FileBasicInformation` for times;
      - `RtlNtStatusToDosError`, so the backend raises the stdlib subclasses;
      - `CreateFileW` with the `\\?\` prefix on a long path, on non-ASCII
        names, and `\\?\UNC\` for a UNC path.
      Findings are recorded here; the probe stays a deselected, skipped test.
- [x] **2. `src/zipseal/fs_windows.py`,** implementing the whole protocol:
      opens through `NtCreateFile` (roots and `stat_path` through `CreateFileW`
      with the prefix helper); `stat_at`/`fstat`/`stat_path` from
      `GetFileInformationByHandle` plus the attribute/tag query, never
      `os.stat` (its `st_dev` is not the serial, per spike 1); `walk` from
      `NtQueryDirectoryFile`, buffering one directory's names into the live
      `dirnames` list — skipping `.` and `..`, and sending only
      `FILE_ATTRIBUTE_DIRECTORY` entries to `dirnames` — holding ancestor
      handles while descending, and closing everything on exhaustion, error
      or `close()`; `open_for_verify` and
      `create_exclusive` fail closed — `create_exclusive` refuses until the
      Decision-4 ACL exists, because a full-access file is not acceptable;
      every handle is wrapped once at open, so `read`/`write`/`fsync`/`close`
      are `os.read`/`os.write`/`os.fsync`/`os.close`, and `rewind` is
      `os.lseek(0)`; `pread` is emulated as `os.lseek` + `os.read` (not
      atomic, but each part handle is private); `set_blocking` is a no-op;
      `listdir`/`lexists`/
      `link`/`rename`/`unlink` use the Win32 calls (`os.link`, `MoveFileExW`).
      - `kind`: a reparse point with `follow=False` is `kind="link"`,
        `is_reparse=True`. The `follow=True` rule (return the target's
        kind) is defined for a later slice and unreachable from the CLI,
        because options reject `--follow-symlinks` on Windows.
      - `mode`: directories `0o755`; files `0o644`, or `0o444` when
        `FILE_ATTRIBUTE_READONLY`.
      - `mtime`: `ftLastWriteTime` to Unix seconds; zero and out-of-range times
        follow `_clamp`.
      - identity: `(volume serial, 64-bit index)`; a zero serial or a zero
        file index fails closed with an `OSError`, because either would make
        two different files share one identity. A directory whose
        identity matches an ancestor is the cycle check (`collect.py:219`);
        sibling hardlinks collect normally.
      - exceptions: `RtlNtStatusToDosError` mapped to `FileNotFoundError`,
        `FileExistsError` or `OSError`, because the collection paths branch on
        them.
- [x] **3. Wiring.** `get_backend()` returns it on `nt`; `--follow-symlinks` is
      rejected on Windows in options parsing (Decision 2); the one shared
      change is the file-to-directory abort described above.
- [x] **4. `tests/test_fs_windows.py`,** marked `windows` (registered in
      `pyproject.toml`; skipped off Windows, and the `check-windows` job runs
      the file explicitly), covering the backend contract and the plan's Test
      list: junction and symlink rejection, identity across
      calls, `stat_at` raising `FileNotFoundError`, `create_exclusive`
      refusing (the `NtCreateFile` `CREATE_NEW` collision mapping is proved by
      spike 2), a hardlink pair (both names collected, like POSIX), a
      junction cycle skipped not followed, Unicode and long paths,
      output-inside-input through `stat_path`, walk paging, dot entries in
      both lists, live-`dirnames` pruning with handle closure on abandonment,
      a swapped component (TOCTOU), the `_kind` mapping including `other`,
      and NTFS alternate data stream colon names.
- [x] **5. CI.** A `windows-2025` job running
      `uv run pytest tests/test_fs_windows.py tests/test_collect.py`, with a
      `windows` marker registered in `pyproject.toml`. Because that job runs
      `tests/test_collect.py`, its Windows-unsafe tests carry a per-test
      `skipif(os.name == "nt")` in this slice:
      `test_permission_bits_and_order` (mode synthesis), the symlink tests
      (privilege, and follow rejection), `test_special_files_skipped` (no
      `os.mkfifo`), `test_undecodable_names` (NTFS cannot hold the bytes) and
      `test_folder_keeps_top_name` (its chain asserts `os.stat`'s `st_dev`).
      The full suite and its remaining triage belong to Slice 5, and
      `tests/test_fs.py` constructs `PosixBackend` directly, so it stays
      POSIX-only there.
- [x] **6. Docs.** `SPEC.md` status and §6.5, `AGENTS.md`,
      `CHANGELOG.dev.md`, and these boxes.

### Chunk 2 design — `src/zipseal/fs_windows.py`

Target: one module under 500 lines, importable only on Windows, with no
change to shared code in this chunk (wiring is chunk 3).

#### Layout

| Part | Contents |
|---|---|
| Guard | `sys.platform == "win32"` check, `from __future__ import annotations`, `# pyright: reportPossiblyUnboundVariable=false` |
| Constants | the access masks, attributes, dispositions, info classes and NTSTATUS values the probe settled |
| Structures | `UNICODE_STRING`, `OBJECT_ATTRIBUTES`, `IO_STATUS_BLOCK`, `BY_HANDLE_FILE_INFORMATION`, `FILE_DIRECTORY_INFORMATION` (ends at `FileNameLength`, names at the fixed-part size), `FILE_BASIC_INFORMATION`, `FILE_ATTRIBUTE_TAG_INFORMATION` |
| Private helpers | `_prefixed`, `_create_file`, `_nt_open`, `_win32_to_oserror`, `_stat_of`, `_enumerate` |
| `WindowsBackend` | the protocol methods below |

#### Method by method

`NtCreateFile` and `CreateFileW` do not share flags, so each call is specified
in its own vocabulary. `NtCreateFile` rows give (access, disposition,
`CreateOptions`, share, `OBJECT_ATTRIBUTES.Attributes`):

| Method | Access | Disposition | CreateOptions | Share |
|---|---|---|---|---|
| `open_dir_at` | same | `FILE_OPEN` | `FILE_DIRECTORY_FILE \| FILE_SYNCHRONOUS_IO_NONALERT`, plus `FILE_OPEN_REPARSE_POINT` when `follow=False` | full |
| `open_leaf_at` | `GENERIC_READ \| FILE_READ_ATTRIBUTES \| SYNCHRONIZE` | `FILE_OPEN` | `FILE_NON_DIRECTORY_FILE \| FILE_SYNCHRONOUS_IO_NONALERT`, plus `FILE_OPEN_REPARSE_POINT` when `follow=False` | full |
| `stat_at` (`follow=False`) | `FILE_READ_ATTRIBUTES \| SYNCHRONIZE` | `FILE_OPEN` | `FILE_SYNCHRONOUS_IO_NONALERT \| FILE_OPEN_FOR_BACKUP_INTENT \| FILE_OPEN_REPARSE_POINT` (no type flag: the child may be a file or a directory) | full |

`OBJECT_ATTRIBUTES.Attributes` is `OBJ_CASE_INSENSITIVE` (as in the probe), and
every handle is wrapped with `msvcrt.open_osfhandle`: directories with
`os.O_RDONLY`, leaves with `os.O_RDONLY | os.O_BINARY`. If the wrap fails, the
raw handle is closed before the error propagates, so no handle is leaked.

`CreateFileW` needs `FILE_FLAG_*` values instead, so `open_root` and
`stat_path` are:

| Method | Access | `dwFlagsAndAttributes` | Share |
|---|---|---|---|
| `open_root` | `FILE_LIST_DIRECTORY \| FILE_READ_ATTRIBUTES \| SYNCHRONIZE` | `FILE_FLAG_BACKUP_SEMANTICS` | full |
| `stat_path` (`follow=True` and `follow=False`) | `FILE_READ_ATTRIBUTES \| SYNCHRONIZE` | `FILE_FLAG_BACKUP_SEMANTICS`, plus `FILE_FLAG_OPEN_REPARSE_POINT` only when `follow=False` | full |

`stat_path(follow=True)` therefore works (the protocol default, used by
`_OutputFilter` and the pipeline size check, both of which open a path that
may be a directory), and it reports the identity of whatever the path resolves
to. `stat_at`, `open_dir_at`, `open_leaf_at` and `walk` do raise
`NotImplementedError` for `follow=True` in this slice.

**The probe gap is closed** (run 49149645334, `windows-2025`): a child opened
relatively can be a file or a directory with `none`,
`FILE_OPEN_FOR_BACKUP_INTENT` or
`FILE_OPEN_FOR_BACKUP_INTENT | FILE_SYNCHRONOUS_IO_NONALERT` in `CreateOptions`,
and all three also list the directory. `FILE_DIRECTORY_FILE` fails a
**file** child with `STATUS_NOT_A_DIRECTORY` (`0xc0000103`), so the final table
is:

| Method | Access | Disposition | CreateOptions | Share |
|---|---|---|---|---|
| `open_dir_at` | `FILE_LIST_DIRECTORY \| FILE_READ_ATTRIBUTES \| SYNCHRONIZE` | `FILE_OPEN` | `FILE_DIRECTORY_FILE \| FILE_SYNCHRONOUS_IO_NONALERT`, plus `FILE_OPEN_REPARSE_POINT` when `follow=False` | full |
| `open_leaf_at` | `GENERIC_READ \| FILE_READ_ATTRIBUTES \| SYNCHRONIZE` | `FILE_OPEN` | `FILE_NON_DIRECTORY_FILE \| FILE_SYNCHRONOUS_IO_NONALERT`, plus `FILE_OPEN_REPARSE_POINT` when `follow=False` | full |
| `stat_at` (type unknown) | `FILE_READ_ATTRIBUTES \| SYNCHRONIZE` | `FILE_OPEN` | `FILE_OPEN_FOR_BACKUP_INTENT \| FILE_SYNCHRONOUS_IO_NONALERT \| FILE_OPEN_REPARSE_POINT` | full |

- `open_root(path)`: `\\?\`-prefixed `CreateFileW` with the `open_root` row
  above; errors mapped.
- `fstat(handle)`: `msvcrt.get_osfhandle`, then
  `GetFileInformationByHandle` (identity, size) and `NtQueryInformationFile`
  for `FileAttributeTagInformation` (attributes, reparse tag) and
  `FileBasicInformation` (times). Never `os.fstat`, whose `st_dev` is not the
  serial.
- `follow=True` raises `NotImplementedError` in this slice on
  `stat_at`, `open_dir_at`, `open_leaf_at` and `walk`: Decision 2 rejects
  `--follow-symlinks` on Windows, and a half-implemented follow is worse than
  none. `stat_path(follow=True)` stays available because `_OutputFilter` and
  the pipeline size check need it. Follow on Windows is later work.
- `stat_path(path, *, follow=True)`: the same, opening by prefixed path, so the
  identity matches `stat_at` and `fstat` exactly and `_OutputFilter` still
  matches.
- `close(handle)`: `os.close`.
- `set_blocking(handle, blocking)`: no-op; the probe proved it unsupported.
- Fail closed with a clear `NotImplementedError` naming the slice that lands
  it: `open_for_verify`, `create_exclusive` (Decision 4), `read`, `pread`,
  `write`, `rewind`, `fsync`, `listdir`, `lexists`, `link`, `rename`, `unlink`.

#### Walk design

- Open `top` under `root`, then keep a **DFS stack** of
  `(relparts, handle)`, matching `os.fwalk`'s order; children are pushed in
  reverse so the sorted names come out in order. A handle stays on the stack
  while its subtree is open and closes when the stack pops it, so ancestors
  stay open exactly as `os.fwalk` keeps them. A FIFO would hold every
  sibling's handle open at once.
- `_enumerate(fd)` returns `(dirnames, filenames)`, dropping `.` and `..`, and
  puts `FILE_ATTRIBUTE_DIRECTORY` entries in `dirnames`. An entry with
  `FILE_ATTRIBUTE_REPARSE_POINT` is **never** a dirname: it is returned as a
  filename, so the caller's `stat_at(follow=False)` reports `kind="link"`, warns
  and skips it — visible, not silent.
- After the body resumes, the walk opens each surviving name and pushes it;
  the directory's own handle stays on the stack until its subtree is done, so
  ancestors stay open while descending and close in `finally`-guarded pops.
- For each child just opened, the walk queries `FileAttributeTagInformation`.
  A reparse tag that appeared since enumeration **fails closed** with an
  `OSError`, rather than being re-classified: `collect` has already recorded
  the name as a directory, so silently demoting it would write an empty
  directory entry instead of the real one.
- A `finally` closes every handle still held (the current one plus the pending
  stack), so an early `close()` or an error cannot leak.
- A child that cannot be opened (locked, access denied) is skipped, not fatal:
  `os.fwalk` ignores a directory it cannot list, and so does this walk.
- `_enumerate` paging, as the probe settled it: a 4096-byte buffer,
  `RestartScan` on the first call only, `STATUS_SUCCESS` with
  `NextEntryOffset == 0` ends that buffer and the loop continues,
  `STATUS_NO_MORE_FILES` ends the directory, and `STATUS_BUFFER_OVERFLOW`
  grows the buffer (doubling, so a 255-character name needs a handful of
  retries, not hundreds) and continues from the position, never restarting.
  Parsing is bounded by `IO_STATUS_BLOCK.Information`, not the buffer size, so
  stale bytes are never read as entries; on overflow only the complete entries
  within `Information` are kept; growth is capped, and a cap hit fails closed.

#### Stat synthesis

- `kind`: `link` when `ReparseTag != 0`; otherwise `dir`, `file` or `other` from
  the attributes.
- `is_reparse`: `ReparseTag != 0`.
- `mode`: directories `0o755`; files `0o644`, or `0o444` with
  `FILE_ATTRIBUTE_READONLY`.
- `mtime`: `FileBasicInformation.LastWriteTime` to Unix seconds; zero and
  out-of-range values fall through `_clamp` unchanged.
- `identity`: `(volume serial, file index)`; a zero serial or index fails closed with an
  `OSError`, because `_OutputFilter` and the cycle check compare identities
  across roots and a degenerate volume would make two different files look
  alike.
- `size`: from `BY_HANDLE_FILE_INFORMATION`.

#### Errors

- `Nt*` functions return NTSTATUS and set no last error, so each one goes
  through `RtlNtStatusToDosError` first; `Win32` calls go through
  `ctypes.WinError`. The DOS error then becomes `OSError(errno, ...)` using the
  `errno` module's constants, with an explicit table:
  `ERROR_FILE_NOT_FOUND` (2) and `ERROR_PATH_NOT_FOUND` (3) to
  `FileNotFoundError`, `ERROR_FILE_EXISTS` (80) and
  `ERROR_ALREADY_EXISTS` (183) to `FileExistsError`,
  `ERROR_ACCESS_DENIED` (5) and `ERROR_SHARING_VIOLATION` (32) to
  `PermissionError`, `ERROR_DIRECTORY` (267) to `NotADirectoryError`, and
  `ERROR_INVALID_NAME` (123) to `OSError` (EINVAL).
  Everything the shared code branches on therefore raises the same subclass it
  sees on POSIX. Windows has no `ELOOP`, and no POSIX test in this slice
  depends on one.

#### Not in this chunk

- `get_backend()` wiring and the `--follow-symlinks` rejection (chunk 3),
  `tests/test_fs_windows.py` (chunk 4), the `windows-2025` job (chunk 5) and
  the docs pass (chunk 6).

### Interface notes for review

- The walk yields names only. `collect` sorts the names and calls back into
  `stat_at` for each one, so `Walk.relparts` is built by the collector from the
  parent parts plus each name, exactly as on POSIX.
- `open_leaf_at(follow=False)` on a reparse point opens the link itself.
  Following (`follow=True`) is not supported on Windows yet and unreachable
  from the CLI; `collect`'s cycle check still compares identities either way.
- `Handle` stays `int`. Handles the collector sees are CRT fds wrapped with
  `msvcrt.open_osfhandle`, so `close` is `os.close`; internal identity uses
  `msvcrt.get_osfhandle` plus `GetFileInformationByHandle`, and
  `os.stat`'s `st_dev`/`st_ino` are never consulted.
- Decision 4 (ACLs) stays open: `create_exclusive(path, mode)` keeps the mode
  argument, and the Windows implementation must apply a restrictive ACL or
  refuse — not create a full-access file.

### Open questions for review — proposals

1. **Enumeration:** `NtQueryDirectoryFile` on the held handle (decided).
   `FindFirstFileW` is rejected because it needs full paths and would give up
   descriptor-relative traversal.
2. **Reparse points above an input:** the input's parent is opened by path, so
   reparse points above the input resolve, matching POSIX's "symlinks above the
   input resolve normally". From the input down, reparse points are unsafe.
3. **`--follow-symlinks`:** rejected on Windows in options parsing
   (Decision 2). Implementing follow on Windows is later work.
4. **`create_exclusive`:** refuses until Decision 4 (Slice 4).
5. **Paths:** one prefix helper normalises absolute paths (`\\?\`, and
   `\\?\UNC\` for UNC) for roots, `stat_path` and later outputs; relative
   component names are never prefixed; components over 255 characters are a
   filesystem error, and trailing dot or space components are rejected
   rather than silently stripped.

### Risks for this slice

- Defender and other AV tools lock enumerated files intermittently. Opens use
  full sharing, and a locked file is a warning-skip, never a silent inclusion.
- OneDrive placeholders are reparse points, so before hydration they are
  skipped as unsafe and cannot be archived; record this as a known limitation.
- UNC/SMB identity can be degenerate. A zero volume serial fails closed rather
  than being accepted, because a degenerate volume makes two different files
  share one identity; a directory identity matching an ancestor still fails
  closed, and sibling hardlinks collect normally.
- ReFS 128-bit file ids truncate to 64 bits here, so two ids could collide.
  A collision between two file names is tolerated (as POSIX tolerates
  hardlinks); a directory identity matching an ancestor fails closed.
- CRT fd limits: the collector holds one fd per ancestor, bounded by the walk's
  lifetime.

### Spike 2 findings

Run 49137018179 on `windows-2025`, 2026-12-13:

- **Enumeration returns `.` and `..`, and a paged enumeration can consume
  both while returning only one.** They are filtered by the caller, so the
  backend only has to drop them; nothing else may depend on them.
  `NtQueryDirectoryFile` with
  `FileDirectoryInformation` (class 1) returns the dot entries first, so the
  backend filters them. Everything else matches the plan.
- **`FileDirectoryInformation` ends at `FileNameLength`** — no `EaSize` — and
  `FileName` starts at the fixed-part size (64 bytes). Names parsed correctly
  at that offset on the runner.
- **A directory handle wraps to a CRT fd.** `os.read` on it fails, as expected,
  but `os.lseek` on it **succeeds** on this build; `os.set_blocking` remains
  unsupported (spike 1).
- **A full buffer ends with `NextEntryOffset == 0`, not overflow.** A buffer
  that fills returns the entries that fit with `STATUS_SUCCESS`, so the walk
  keeps calling until `STATUS_NO_MORE_FILES`. `STATUS_BUFFER_OVERFLOW` comes
  back when the next entry does not fit, and on this build it carries nothing
  usable, so the walk grows the buffer and continues from the position —
  never restarting, which would repeat entries. Should a different build
  return complete entries on overflow, they are kept instead. This is the
  paging strategy for `walk`.
- **Full-buffer and single-entry enumeration both work**, with the position per
  handle and `RestartScan` only on the first call.
- Attributes from enumeration classify directories (`FILE_ATTRIBUTE_DIRECTORY`)
  and files; the reparse tag still comes from
  `NtQueryInformationFile(FileAttributeTagInformation)`, and times from
  `FileBasicInformation`, matching `os.lstat().st_reparse_tag` and
  `os.stat().st_mtime`.
- `RtlNtStatusToDosError` maps the not-found, collision and path-not-found
  statuses to 2, 183 and 3; `NtCreateFile` with `FILE_CREATE` relative to a
  held directory handle creates and reports a collision as 183.
- Components over 255 characters are refused by the filesystem
  (`OSError` EINVAL), which confirms Open Question 5: they must surface
  as an error, not be silently shortened.
- Long paths and non-ASCII names open with the `\\?\` prefix. The
  `\\?\UNC\` case is skipped in CI because no share is configured
  (`ZIPSEAL_UNC_SHARE`).

### Estimate

3–5 focused days: spike 2 half a day, `fs_windows.py` a day and a half, tests
and the CI job a day, then review.

## Slice 3 — Windows source opening and race tests

Goal: `sources.open_source` and `read_chunks` work on Windows through the
backend, with the same fail-closed identity checks as POSIX, and the races are
tested on `windows-2025`.

### Chunks (each a commit, each reviewed)

- [x] **1. Byte I/O in the backend.** `read` is `os.read` on the CRT fd (leaves
      are opened `O_BINARY`). `pread` and `rewind` stay fail-closed: their only
      caller is verification, which is Slice 4, and `pread` is emulated there
      as save-seek-read-restore (Windows has no `os.pread`), documented as
      single-threaded rather than single-reader because `verify` reads
      sequentially and then `zipcheck` preads the same fd.
- [x] **2. POSIX-source invariants.** In `test_single_archive.py` (the shared
      `read_chunks` path) and mirrored on Windows in `test_fs_windows.py`: a
      file that grows during
      iteration is refused and no post-collection byte reaches `update`,
      including growth by exactly one byte; a file that shrinks is refused;
      the size check is exercised from the `update` callback after the first
      chunk. A same-size rewrite is **not** detected: identity and size still
      match, the writer hashes the replacement bytes and verification agrees
      with that digest. That is a documented limitation (`TODO.md`), not a
      covered rejection.
- [x] **3. Source tests on Windows.** In `test_fs_windows.py`: collect a tree,
      then for every entry `open_source` + `read_chunks` and compare the bytes
      with the disk; a file swapped for a junction between collection and
      opening is refused with "changed since it was collected"; a parent folder
      swapped is refused the same way; a junction swap is refused either at
      open or by identity, and the type check is not separately reachable;
      a directory entry as a source
      is refused at open (`FILE_NON_DIRECTORY_FILE`) with the generic changed
      message; and repeated failed opens leave the CRT fd count unchanged.
- [x] **4. CI.** `check-windows` keeps running `test_fs_windows.py` and
      `test_collect.py`; no new job is needed.
- [x] **5. Docs and ticks.** `SPEC.md` §6.5 now says source opening on Windows
      is implemented; `get_backend`'s and
      `fs_windows`'s docstrings and the "lands in slice 3" messages are
      updated; `CHANGELOG.dev.md` entry, and these boxes.

### Notes

- `set_blocking` is a no-op on Windows (spike 1), so `open_source` cannot rely
  on it; the leaf stays blocking, which is what the reads want.
- `open_for_verify` stays fail-closed: verification on Windows is Slice 4.
- `--follow-symlinks` is still rejected on Windows, so `open_source` only ever
  sees `follow=False`.
- No device/named-pipe swap test: NTFS has no such directory entries, and the
  rooted `NtCreateFile` opens never reinterpret DOS device names.

### Estimate

1–2 focused days, mostly Windows-only CI iteration.

## Slice 4 — Windows output, verification and publication

Goal: the rest of the archive path works on Windows, so a frozen Windows build
can create, verify and publish archives with the same guarantees as POSIX: a
restrictive output ACL, exclusive creation, no-clobber publication with
rollback, and verification that reopens the part without following links.

### Decision 4 resolved

`0o600` is meaningless on Windows, so every file the backend creates gets a
restrictive DACL **at creation**, through `SECURITY_ATTRIBUTES` (or
`OBJECT_ATTRIBUTES.SecurityDescriptor`) on the `CREATE_NEW` call: a protected
DACL (`SE_DACL_PROTECTED`) with one `ACCESS_ALLOWED_ACE` granting
`FILE_ALL_ACCESS` to the process token's user SID, ACE flags `0`. No inherited
ACEs remain, so a file in a shared folder is still owner-only. The kernel
applies it, so there is no inherited-ACL window and no `SetSecurityInfo` after
the fact. On failure the backend deletes the file **through its handle**
(`FILE_DISPOSITION_INFO`), never by path.

After creation, the backend reads the DACL back with `GetSecurityInfo` and
checks it (protected, one ACE, the user SID, `FILE_ALL_ACCESS`). A mismatch, or
a filesystem that cannot hold one (FAT/exFAT, some SMB shares), closes,
deletes and raises an `OSError` (`EACCES`, or `ENOTSUP` for the filesystem):
zipseal refuses rather than writing a less-protected file, and the `WriteError`
wrapping stays at the call sites (`output.create_exclusive`, `write.py`). The
mode argument stays in the interface; POSIX passes it to `os.open`.

### Chunks (each a commit, each reviewed)

- [x] **1. Spike 3 (native).** Extend the probe and run it on `windows-2025`:
      - creation with a protected DACL: build the SD with the user SID, pass
        `SECURITY_ATTRIBUTES` to `CreateFileW(CREATE_NEW)`, then read back with
        `GetSecurityInfo` and dump the control flags, ACE count, SID and mask;
      - `open_for_verify` shapes: a regular file, a planted symlink, a junction
        and a directory, with `FILE_NON_DIRECTORY_FILE | FILE_FLAG_OPEN_REPARSE_POINT`
        (the `CreateFileW` spelling; `NtCreateFile` names the same value
        `FILE_OPEN_REPARSE_POINT`), and that `FILE_DISPOSITION_INFO` deletes
        a handle opened with `dwShareMode = 0`;
        and the tag query after the open;
      - `os.link`, `os.rename`/`MoveFileExW` (with and without replace),
        `os.unlink` (including a read-only file), `os.path.lexists` and
        `os.listdir` on long (`\\?\`) output paths;
      - `os.fsync`, `os.write` and `os.lseek` on a file CRT fd, and the `pread`
        emulation sharing one fd with a sequential reader;
      - whether a Defender-style sharing violation on link/unlink can be
        retried.
      Findings are recorded here; the probe stays deselected and skipped.
- [x] **2. Backend I/O finishes.** `create_exclusive` (create with the DACL,
      read back, `O_BINARY | O_WRONLY` wrap, delete-through-handle on
      failure), `open_for_verify` (`GENERIC_READ | FILE_READ_ATTRIBUTES |
      SYNCHRONIZE`, `FILE_NON_DIRECTORY_FILE | FILE_FLAG_OPEN_REPARSE_POINT`
      (`CreateFileW`),
      `O_BINARY`, then reject a reparse point or directory), `write`, `fsync`,
      `rewind`, `pread` (lseek/read/restore in a `finally`, documented as
      single-threaded), `listdir`, `lexists`, `link`, `rename(replace=)` and
      `unlink` (all path-based ones through `_prefixed`). `set_blocking` stays
      a no-op; every method maps its exceptions.
- [x] **3. `output.py` and `pipeline.py` on Windows.** `Output` works with the
      Windows backend: preflight (hardlink probe, leftover temps), publish
      (link-then-unlink, backup/rollback on `--force`), cleanup and the stale
      part warning. No shared code changes beyond what the backend requires.
- [x] **4. `tests/test_windows_archive.py`** (windows marker) plus backend
      tests in `test_fs_windows.py`:
      - backend: I/O, the DACL readback on a temp in a folder with an
        inheritable `Everyone` ACE, verify reopen against symlink, junction,
        directory and a regular file, rename with and without replace,
        `pread` position restore on success and error, `\r\n` and `\x1a`
        bytes surviving a read.
      - archive: basic, split, `--hide-names`, `--force` rollback, no-clobber,
        hardlink publication (the final name's identity equals the temp's),
        output-inside-input, and a long output path. `--force` over a
        read-only old part records the decision: clear `FILE_ATTRIBUTE_READONLY`
        or keep the backup-leftover warning.
      - `test_safe_writes.py` stays POSIX-only (it monkeypatches
        `PosixBackend`); its Windows analogues live in the new file.
- [x] **5. CI.** `check-windows` runs `tests/test_windows_archive.py` too.
      The full matrix and the released-artifact smoke stay in Slice 5.
- [x] **6. Docs.** `SPEC.md` §6.5 (the ACL and the remaining limits),
      `AGENTS.md`, `CHANGELOG.dev.md`, and these boxes.

### Notes

- A part handle has one reader: `verify` reads it sequentially, then
  `zipcheck` preads it, so the emulated `pread` restoring the position is
  correct without a lock.
- `create_exclusive` keeps raising `WriteError` at its call sites
  (`write.py`, `Output.new_temp`); the backend raises `FileExistsError`.
- The hardlink probe in preflight needs `create_exclusive`, `link` and
  `unlink` to work together, which is the first real exercise of the ACL path.
- `--follow-symlinks` stays rejected; publication uses `lexists` and
  `rename(replace=)`.
- Reopens keep `FULL_SHARE`, so Defender scanning a just-written part cannot
  cause a sharing violation.

### Risks for this slice

- Defender and other AV tools can hold temp/final names. Add a bounded retry
  on `ERROR_SHARING_VIOLATION` for link/unlink/rename, or `windows-2025` will
  flake.
- FAT/exFAT and some SMB shares cannot hold a DACL; the run refuses with a
  clear error rather than writing a less-protected file.
- `MoveFileExW` on `--force` rollback fails if the target is read-only or held
  without `FILE_SHARE_DELETE`; the retry and the read-only decision above
  cover it.
- ACL inheritance oddities on network shares can make the readback differ; the
  readback is the authority, and a mismatch fails closed.

### Spike 3 findings

Runs on `windows-2025`, 2026-12-21 (green after the fixes below):

- **A DACL passed at creation sticks.** `SECURITY_ATTRIBUTES` with a
  protected one-ACE DACL on `CreateFileW(CREATE_NEW)` reads back as
  `SE_DACL_PROTECTED`, one `ACCESS_ALLOWED` ACE, mask `FILE_ALL_ACCESS`, the
  process user's SID, flags 0. A file in a folder carrying an inheritable
  `Everyone` ACE still reads back owner-only.
- **Deletion through the handle works** with `FILE_DISPOSITION_INFO` on a
  handle opened with `dwShareMode = 0` (the mask needs `DELETE`).
- **The verify reopen needs a post-open check.** `FILE_FLAG_OPEN_REPARSE_POINT`
  opens a link rather than failing, so the backend asks for the tag after the
  open and rejects a reparse point (and a directory by attribute).
- **The `\\?\` prefix carries the path operations**: hardlink, rename,
  `listdir`, and unlink of a read-only file (which fails first with
  `PermissionError` until the attribute is cleared) all work past 260
  characters.
- **One fd can serve a sequential reader and the `pread` emulation** as long as
  the position is saved and restored.
- **A held name reports `ERROR_SHARING_VIOLATION`**, and the operation succeeds
  once the holder closes, so a bounded retry is sound.

### Estimate

3–5 focused days.

## Phases

- [x] Design/native spike; record findings here.
- [x] Backend interface + opaque root handles; POSIX backend unchanged.
- [x] Windows collection/walking; reparse defaults; identity checks.
- [x] Windows source opening and race tests.
- [x] Windows output create/verify/reopen; ACL decision; publication.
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
- [ ] Extracted frozen artifact creates and opens an archive (the shared
      `--self-test` flag from
      [the built-app tests plan](archive/2026-12-22-built-app-tests.md));
      launch-only does not pass.

## Estimate

15–26 person-days (3–5 focused weeks); see the investigation's phase table.

## Risks

Rooted Windows opens; identity across NTFS/ReFS/network volumes; sharing/AV
interference; ACL semantics.

## Review changes

- 2026-11-21: Draft from the investigation and the Greptile P1; no
  implementation started.
- 2026-12-11: Slice 1 reviewed to PASS by Muse Spark 1.3 Contributor and
  SubQ Savant 1.4 Free over six rounds. The interface gained byte I/O,
  `set_blocking`, `close`, `lexists`, `rename(replace=)`, the exception
  contract, opaque roots and `Stat` kinds; the test plan gained contract
  tests. Chunk 1 (probe and workflow) started.
- 2026-12-11: Slice 1 chunks 1–5 complete. A fresh full-branch review by
  NVIDIA Step 5 (high thinking) returned READY; its text and test findings
  were fixed. Ready for a pull request.
