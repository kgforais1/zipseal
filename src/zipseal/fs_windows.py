"""Windows filesystem backend for the collection path (Windows port, slice 2).

Collection and walking only. Everything the later slices own raises
`NotImplementedError` naming its slice, so the Windows backend never
half-works. The native declarations live in `_winapi.py`; every number there
was settled by the spikes, and the findings live in
[the plan](../../dev-docs/plans/2026-11-21-windows-core-port.md).
"""

from __future__ import annotations

import errno
import msvcrt
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from zipseal._winapi import (
    ANY_OPTIONS,
    ATTR_ACCESS,
    DIR_ACCESS,
    DIR_OPTIONS,
    FILE_FLAG_BACKUP_SEMANTICS,
    FILE_FLAG_OPEN_REPARSE_POINT,
    LEAF_ACCESS,
    LEAF_OPTIONS,
    REPARSE_OPTION,
    _create_file,
    _enumerate,
    _nt_open,
    _stat_of,
    _tag,
    _wrap,
)
from zipseal.fs import Handle, Stat, Walk


@dataclass
class _Frame:
    """One directory frame of the walk: its parts, its handle, and its names.

    `names` is the live list the caller prunes in place, exactly as `os.fwalk`
    passes it on. `pending` is built at the first resume, after that pruning,
    so a pruned name is never descended into and each name is visited once.
    """

    parts: tuple[str, ...]
    handle: Handle
    names: list[str]
    pending: Iterator[str] | None = None


class WindowsBackend:
    """The collection-path backend. Later slices raise `NotImplementedError`."""

    def open_root(self, path: Path) -> Handle:
        return _wrap(
            _create_file(path, DIR_ACCESS, FILE_FLAG_BACKUP_SEMANTICS),
            binary=False,
        )

    def open_dir_at(self, parent: Handle, name: str, *, follow: bool) -> Handle:
        if follow:
            raise NotImplementedError("following symlinks on Windows lands in slice 3 of the port")
        return _nt_open(parent, name, DIR_ACCESS, DIR_OPTIONS | REPARSE_OPTION, binary=False)

    def open_leaf_at(self, parent: Handle, name: str, *, follow: bool) -> Handle:
        if follow:
            raise NotImplementedError("following symlinks on Windows lands in slice 3 of the port")
        return _nt_open(parent, name, LEAF_ACCESS, LEAF_OPTIONS | REPARSE_OPTION, binary=True)

    def stat_at(self, parent: Handle, name: str, *, follow: bool) -> Stat:
        if follow:
            raise NotImplementedError("following symlinks on Windows lands in slice 3 of the port")
        fd = _nt_open(parent, name, ATTR_ACCESS, ANY_OPTIONS | REPARSE_OPTION, binary=False)
        try:
            return _stat_of(fd)
        finally:
            os.close(fd)

    def stat_path(self, path: Path, *, follow: bool = True) -> Stat:
        flags = FILE_FLAG_BACKUP_SEMANTICS
        if not follow:
            flags |= FILE_FLAG_OPEN_REPARSE_POINT
        # follow=True opens the target the path resolves to, which is exactly
        # what _OutputFilter and the pipeline size check want.
        fd = _wrap(_create_file(path, ATTR_ACCESS, flags), binary=False)
        try:
            return _stat_of(fd)
        finally:
            os.close(fd)

    def fstat(self, handle: Handle) -> Stat:
        return _stat_of(handle)

    def walk(self, root: Handle, top: str, *, follow: bool) -> Iterator[Walk]:
        if follow:
            raise NotImplementedError("following symlinks on Windows lands in slice 3 of the port")
        # Depth-first, one frame per open directory, so the peak handle count is
        # the depth of the tree, not its width: `os.fwalk` behaves the same way.
        top_fd = self.open_dir_at(root, top, follow=follow)
        try:
            top_tag = _tag(msvcrt.get_osfhandle(top_fd))
        except BaseException:
            os.close(top_fd)
            raise
        if top_tag.ReparseTag != 0:
            os.close(top_fd)
            raise OSError(errno.ELOOP, f"{top}: a link appeared during the walk")
        frames: list[_Frame] = [_Frame((top,), top_fd, [])]
        current: Handle | None = None
        try:
            dirnames, filenames = _enumerate(top_fd)
            frames[0].names = dirnames
            yield Walk((top,), dirnames, filenames, top_fd)
            while frames:
                frame = frames[-1]
                if frame.pending is None:
                    frame.pending = iter(reversed(list(frame.names)))
                descended = False
                for name in frame.pending:
                    try:
                        child = self.open_dir_at(frame.handle, name, follow=follow)
                    except OSError as exc:
                        if exc.errno == errno.ENOTDIR:
                            # The caller recorded a directory and it is not one
                            # now: a swap, which must fail closed, not vanish.
                            raise
                        # A directory this run cannot list is skipped, not
                        # fatal: os.fwalk does the same with onerror=None.
                        continue
                    current = child
                    try:
                        tag = _tag(msvcrt.get_osfhandle(child))
                    except BaseException:
                        os.close(child)
                        current = None
                        raise
                    if tag.ReparseTag != 0:
                        os.close(child)
                        current = None
                        raise OSError(
                            errno.ELOOP,
                            f"{'/'.join((*frame.parts, name))}: a link appeared during the walk",
                        )
                    try:
                        child_dirs, child_files = _enumerate(child)
                    except BaseException:
                        os.close(child)
                        current = None
                        raise
                    frames.append(_Frame((*frame.parts, name), child, child_dirs))
                    current = None
                    yield Walk((*frame.parts, name), child_dirs, child_files, child)
                    descended = True
                    break
                if descended:
                    continue
                os.close(frame.handle)
                frames.pop()
        finally:
            if current is not None:
                os.close(current)
            for frame in frames:
                os.close(frame.handle)

    def close(self, handle: Handle) -> None:
        os.close(handle)

    def set_blocking(self, handle: Handle, blocking: bool) -> None:
        """A no-op: the probe proved `os.set_blocking` is unsupported on Windows."""
        return None

    # ---- later slices -------------------------------------------------

    def open_for_verify(self, path: Path) -> Handle:
        raise NotImplementedError("verification on Windows lands in slice 3")

    def create_exclusive(self, path: Path, mode: int) -> Handle:
        raise NotImplementedError("the Windows ACL decision (Decision 4) lands in slice 4")

    def read(self, handle: Handle, size: int) -> bytes:
        raise NotImplementedError("reading sources on Windows lands in slice 3")

    def pread(self, handle: Handle, size: int, offset: int) -> bytes:
        raise NotImplementedError("reading sources on Windows lands in slice 3")

    def write(self, handle: Handle, data: bytes | memoryview) -> int:
        raise NotImplementedError("writing parts on Windows lands in slice 4")

    def rewind(self, handle: Handle) -> None:
        raise NotImplementedError("writing parts on Windows lands in slice 4")

    def fsync(self, handle: Handle) -> None:
        raise NotImplementedError("writing parts on Windows lands in slice 4")

    def listdir(self, path: Path) -> list[str]:
        raise NotImplementedError("output checks on Windows land in slice 4")

    def lexists(self, path: Path) -> bool:
        raise NotImplementedError("output checks on Windows land in slice 4")

    def link(self, src: Path, dst: Path) -> None:
        raise NotImplementedError("publication on Windows lands in slice 4")

    def rename(self, src: Path, dst: Path, *, replace: bool) -> None:
        raise NotImplementedError("publication on Windows lands in slice 4")

    def unlink(self, path: Path) -> None:
        raise NotImplementedError("cleanup on Windows lands in slice 4")
