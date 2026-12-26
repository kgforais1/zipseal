# Plan: detect a source rewritten in place at the same size

Date: 2026-12-26
Status: draft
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
- `open_source` (`src/zipseal/sources.py`) checks the leaf handle's `fstat`
  after the existing identity and type checks:
  - `st.size != entry.size` → `_changed(entry, "the file size")`.
  - `entry.source_mtime is not None and st.mtime != entry.source_mtime` →
    `_changed(entry, "the file modification time")`.

  The comparison is exact float equality: both sides are `Stat.mtime` from
  the same backend path (`os.stat`/`os.fstat` on POSIX, `_stat_of` from
  `BY_HANDLE_FILE_INFORMATION`/`FILE_BASIC_INFORMATION` on Windows), so an
  untouched file gives the identical value and no arithmetic is involved.
  No change is needed in `fs.py` or `fs_windows.py`; both already expose
  `Stat.mtime`.
- `read_chunks` keeps the byte-count checks (growth past `entry.size` and a
  short read fail mid-stream, bounding the read to `size + 1` bytes). After
  the loop reaches `entry.size`, it `fstat`s the same open handle and fails
  with the same errors if `st.size != entry.size` or
  `entry.source_mtime is not None and st.mtime != entry.source_mtime`. This
  catches a same-size rewrite that happens while the file is being read, not
  just before it is opened. Whether the read is verified (`--no-verify` or
  not) makes no difference: the check lives in the read path.
- Error text follows the existing pattern:
  `"<arcname>: the file modification time changed since it was collected; nothing was written"`
  and `"... the file size changed since it was collected; ..."`.

## SPEC change

Rewrite the source-changes bullet in `SPEC.md` §6.5 to match what the code
enforces:

- collection records device, inode, type, size and the raw modification time
  of each file;
- opening re-checks the path components, the leaf's identity and type, and
  the leaf's size and modification time;
- the end of the read re-checks size and modification time, so a rewrite
  during the read also stops the run;
- state the limit plainly: the check compares filesystem metadata, not file
  contents, so an in-place rewrite that leaves both size and modification
  time unchanged is not detected. That covers a rewrite within the
  filesystem's timestamp granularity, or one whose writer restores the old
  timestamp. A timestamp-only change (for example `touch`) also stops the
  run: the check is conservative.

## Non-goals

- Content hashing during collection. It would catch a rewrite with a restored
  timestamp, but it reads every source twice (collection and write) and costs
  even on dry runs and large archives. It is a separate design change if the
  threat model later calls for it.
- Changes during collection itself, and directory timestamp changes.

## Tests

- `tests/test_single_archive.py` (POSIX, default suite):
  - Rewrite a collected file in place with different bytes of the same length
    and a later mtime (`os.utime` with the original mtime plus two seconds, so
    the test does not depend on timestamp granularity); `write_archive` raises
    `WriteError` matching `"modification time changed since it was collected"`,
    writes no output and leaves no `.temp` file.
  - Apply the same rewrite from a chunk callback during `read_chunks`; the
    read ends with the same `WriteError` and the archive run fails.
  - Rewrite a file whose original and new timestamps are both before the zip
    range (for example 1970-01-01 and 1975-01-01) at the same size; the run
    still fails. This proves the comparison uses the raw timestamp, not the
    clamped `FileEntry.mtime` `datetime`.
  - `touch` only (utime advances with the same bytes) also fails, locking in
    the conservative behavior described in SPEC.
  - Extend or truncate a collected file before `write_archive`: the error is
    the size error and appears before any output part is created.
  - Direct `open_source` call on a rewritten collected entry raises the
    modification-time error (close path cleanup stays covered).
- `tests/test_collect.py`:
  - A collected file's `FileEntry.source_mtime` equals `os.stat(path).st_mtime`
    and a directory entry's is `None`.
  - Synthetic entries keep `source_mtime is None`.
- `tests/test_fs_windows.py` (skipped off Windows, run by `windows-2025`):
  - Mirror the same-size rewrite test through the Windows backend (`run`
    helper then rewrite same size with a later mtime), expecting the
    modification-time `WriteError`.

## Docs and logs

- `SPEC.md` §6.5 bullet updated as above in the implementation commit that
  adds the checks.
- `TODO.md`: the item is linked from the plan when the plan lands, and deleted
  when the work completes.
- `CHANGELOG.md` under `[Unreleased]` → `Changed`: a source rewritten in place
  to the same size between collection and reading now stops the run.
- Completion: set the status to complete, `git mv` the plan to
  `dev-docs/plans/archive/`, update `TODO.md` and the changelog in the same
  commit.

## Chunks (each a commit, each reviewed)

- [ ] **1. Record the raw modification time.** Add
      `FileEntry.source_mtime`, set it in `collect._add`, add the
      `test_collect.py` assertions. No behavior change yet.
- [ ] **2. Enforce it on open and after the read.** Add the `open_source` and
      `read_chunks` checks, the POSIX and Windows tests, and the `SPEC.md`
      §6.5 update.
- [ ] **3. Finish.** Changelog, delete the TODO item, mark the plan complete and
      move it to `dev-docs/plans/archive/`; then the full local verification
      and a fresh review of the whole diff.

## Verification

- `uv run pytest tests/test_collect.py tests/test_single_archive.py`
- `uv run pytest` (fast suite, 99% coverage gate config unchanged)
- `uv run --group ci pytest -q --cov=zipseal` (the coverage gate)
- `uv run basedpyright`
- `uv run --group ci pre-commit run --all-files`
- Windows-specific tests run in the `windows-2025` CI job; they are skipped
  locally on macOS and must be green there before the PR is ready to merge.
