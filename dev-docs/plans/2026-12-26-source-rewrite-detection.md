# Plan: detect a source rewritten in place at the same size

Date: 2026-12-26
Status: in-progress
Linked: `TODO.md` "Detect a source rewritten in place to the same size…";
`SPEC.md` §6.5

## Goal

Make `SPEC.md` §6.5's guarantee — "A source that changes between collection
and reading stops the run" — hold for an in-place rewrite that keeps the same
size. Today collection records each file's size and identity, and
`read_chunks` counts bytes read, so a replaced inode, a type change, or a
size change (before or during the read) fail, but a writer that rewrites the
same bytes range in the same file passes every check: identity is unchanged,
size is unchanged, and verification agrees with the new bytes.

Collection will also record each file's raw modification time. Opening a
source will re-check identity, type, size and modification time against the
record; the end of a read will re-check size and modification time as well.
The check stays metadata-only, so collection still reads nothing ahead of the
writer and dry runs stay cheap.

## Design

- `FileEntry` (`src/zipseal/collect.py`) gains
  `source_mtime: float | None = None` as its last field. It holds the raw
  `Stat.mtime` in seconds from collection, **not** `FileEntry.mtime`, which is
  the clamped zip timestamp (`DOS_MIN`..`DOS_MAX`) used for entry metadata.
  `collect._add` sets it to `st.mtime` for files and leaves it `None` for
  directories. Synthetic entries (`pipeline.py` manifest, test helpers) keep
  `None`; `open_source` already refuses entries whose `root` is `None`.
  The default at the end keeps every positional `FileEntry(...)` constructor
  working unchanged.
- `open_source` (`src/zipseal/sources.py`) keeps the existing per-component
  identity check for every path component. The leaf checks (`i == last`) run
  after the existing identity and type checks, never on ancestor directories:
  - `st.size != entry.size` → `_changed(entry, "the file size")`.
  - `entry.source_mtime is not None and st.mtime != entry.source_mtime` →
    `_changed(entry, "the file modification time")`.

  The timestamp comparison is exact float equality. Both sides are
  `Stat.mtime` from the same backend function (`os.stat`/`os.fstat` on POSIX;
  on Windows `_stat_of` in `_winapi.py`, which computes
  `(LastWriteTime - UNIX_EPOCH) / 10_000_000` from `FILE_BASIC_INFORMATION`),
  so an untouched file yields the identical float: no precision is lost
  between collection and check. Comparing against `os.stat().st_mtime` on
  Windows would not be exact, because CPython builds that from seconds and
  nanoseconds separately and can differ by one ulp. No change is needed in
  `fs.py` or `fs_windows.py`; both already expose `Stat.mtime`.
- `read_chunks` keeps the byte-count checks (growth past `entry.size` and a
  short read fail mid-stream, bounding the read to `size + 1` bytes). After
  the loop reaches `entry.size`, still inside the `try` body and before the
  `finally` that closes the handle, it `fstat`s the same open handle and
  fails with the same errors if `st.size != entry.size` or
  `entry.source_mtime is not None and st.mtime != entry.source_mtime`. This
  catches a same-size rewrite that happens while the file is being read, not
  just before it is opened. Whether the read is verified (`--no-verify` or
  not) makes no difference: the check lives in the read path.
- Error text follows the existing pattern:
  `"<arcname>: the file modification time changed since it was collected; nothing was written"`
  and `"... the file size changed since it was collected; ..."`.

## SPEC change

Rewrite the source-changes bullet in `SPEC.md` §6.5 to match what the code
enforces (leave the "original sketch" line in §5 Architecture that lists
`FileEntry` fields unchanged; it is explicitly the historical sketch):

- collection records the identity and type of every file and of every
  directory on the path to it, plus each file's size and raw modification
  time ("identity", not POSIX-only device and inode terms, since Windows
  records volume serial and file index);
- opening re-checks the path components, the leaf's identity and type, and
  the leaf's size and modification time;
- the end of the read re-checks size and modification time, so a rewrite
  during the read also stops the run;
- state the limit plainly: the check compares filesystem metadata, not file
  contents, so an in-place rewrite that leaves both size and modification
  time unchanged is not detected. That covers a rewrite within the timestamp
  resolution of the comparison (filesystem granularity or float rounding,
  whichever is coarser; about 238 ns at current epoch values) or one whose
  writer restores the old timestamp. A timestamp-only change (for example
  `touch`) also stops the run: the check is conservative.

## Non-goals

- Content hashing during collection. It would catch a rewrite with a restored
  timestamp, but it reads every source twice (collection and write) and costs
  even on dry runs and large archives. It is a separate design change if the
  threat model later calls for it.
- Changes during collection itself, and directory timestamp changes.

## Tests

- `tests/test_single_archive.py` (default suite, runs on macOS, Linux and the
  `windows-2025` CI leg; the new tests must be Windows-safe and need no
  `skipif`):
  - Rewrite a collected file in place with different bytes of the same length
    and a later mtime (`os.utime` with the original mtime plus two seconds, so
    the test does not depend on timestamp granularity); `write_archive` raises
    `WriteError` matching `"modification time changed since it was collected"`,
    writes no final output and leaves no `.temp` file (`not out.exists()` and
    `leftovers(out.parent) == []`).
  - Apply the same rewrite from a chunk callback while iterating
    `read_chunks` directly (the callback cannot be injected through
    `write_archive`, which supplies its own digest update); the direct read
    raises the same `WriteError` (covers the post-read mtime check). Run-level
    failure is covered by the first bullet's `write_archive` test.
  - Rewrite a file whose original and new timestamps are both before the zip
    range (for example 1975-01-01 and 1979-01-01) at the same size; the run
    still fails. This proves the comparison uses the raw timestamp, not the
    clamped `FileEntry.mtime` `datetime`.
  - `touch` only (utime advances with the same bytes) also fails, locking in
    the conservative behavior described in SPEC.
  - Extend or truncate a collected file before `write_archive`: the run fails
    with the size error; the `.temp` file created before the read is cleaned
    up, so `not out.exists()` and `leftovers(out.parent) == []` hold.
  - Direct `open_source` call on a rewritten collected entry raises the
    modification-time error (close path cleanup stays covered).
  - Cover the post-read size check deterministically with a proxy
    `collection.backend` whose `fstat` reports a different size on the
    post-read call (the byte-count path catches changes during the reads
    themselves, so only a proxy can reach the final size raise).
- `tests/test_collect.py` (also runs on `windows-2025`):
  - A collected file's `FileEntry.source_mtime` equals
    `collection.backend.stat_path(full_path).mtime` (the same backend path,
    exact on every platform; do not compare with `os.stat().st_mtime` on
    Windows) and a directory entry's is `None`.
  - Synthetic entries keep `source_mtime is None`.
- `tests/test_fs_windows.py` (skipped off Windows, run by `windows-2025`):
  - Mirror the same-size rewrite test through the Windows backend (`run`
    helper, capture the collected mtime, rewrite same length, then `os.utime`
    to the captured mtime plus two seconds), expecting the modification-time
    `WriteError`.

## Docs and logs

- `SPEC.md` §6.5 bullet updated as above in the implementation commit that
  adds the checks.
- `TODO.md`: the item is already linked to this plan (`TODO.md`, commit
  `36a8ca8`); delete it when the work completes.
- `CHANGELOG.md` under `[Unreleased]` → `Changed`: a source whose size or
  modification time changed since collection (including an in-place same-size
  rewrite or a `touch`) now stops the run.
- Completion: set the status to complete, `git mv` the plan to
  `dev-docs/plans/archive/`, update `TODO.md` and the changelog in the same
  commit.

## Chunks (each a commit, each reviewed)

- [x] **1. Record the raw modification time.** Add
      `FileEntry.source_mtime`, set it in `collect._add`, add the
      `test_collect.py` assertions. No behavior change yet.
- [ ] **2. Enforce it on open and after the read.** Add the `open_source` and
      `read_chunks` checks, the `test_single_archive.py` and
      `tests/test_fs_windows.py` tests, and the `SPEC.md` §6.5 update.
- [ ] **3. Finish.** Changelog, delete the TODO item, mark the plan complete and
      move it to `dev-docs/plans/archive/`; then the full local verification
      and a fresh review of the whole diff.

## Verification

- `uv run pytest tests/test_collect.py tests/test_single_archive.py`
- `uv run pytest` (fast suite, 99% coverage gate config unchanged)
- `uv run --group ci pytest -q --cov=zipseal` (the coverage gate)
- `uv run basedpyright`
- `uv run --group ci pre-commit run --all-files`
- Windows: the new `test_single_archive.py` tests run in the `windows-2025`
  leg of the default suite, and `tests/test_fs_windows.py` is skipped locally
  on macOS; both must be green on `windows-2025` before the PR is ready to
  merge.
