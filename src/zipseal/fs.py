"""Filesystem backend shared by collection, sources, verification and output.

Slice 1 of the Windows port (plan: `dev-docs/plans/2026-11-21-windows-core-port.md`).
Callers see opaque handles and identities, so they never name `dir_fd`,
`st_dev` or `st_ino`. The POSIX implementation is the behaviour the core had
before the refactor; the Windows implementation lands in a later slice.

Contracts:

- `Handle` and `StatId` are opaque. `StatId` is comparable and hashable, and
  `stat_path`, `stat_at` and `fstat` return the same representation.
- `walk` is an `os.walk`-style generator: `Walk.dirnames` is the live list the
  backend reads back after the body, so callers prune in place. `Walk.handle`
  is valid while the walk is inside or below that directory, and ancestor
  handles stay open while the walk descends (as `os.fwalk` keeps them on its
  stack). It closes when the walk leaves the directory or finishes, or when
  the iterator is closed after an error or an early exit; callers that stop
  early must close the iterator (`collect` does so in a `finally`).
- Collisions raise the stdlib subclasses the call sites branch on:
  `FileExistsError` from `link` and `create_exclusive`,
  `FileNotFoundError` from a missing path. Other failures raise `OSError`.
- `rename(replace=False)` is an assertion that the destination does not exist.
  POSIX cannot enforce it (`os.rename` replaces); Windows will. The only caller
  passes a fresh token name.
"""

from __future__ import annotations

import os
import stat as statmod
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

Kind = Literal["file", "dir", "link", "other"]
Handle = int  # opaque to callers; the Windows backend will return CRT fds
StatId = tuple[int, int]


@dataclass(frozen=True)
class Stat:
    """One filesystem entry, as the shared code needs it."""

    identity: StatId
    kind: Kind
    # Always False on POSIX: a POSIX symlink is `kind == "link"`.
    is_reparse: bool
    mode: int
    size: int
    mtime: float


@dataclass
class Walk:
    """One directory during a walk; `dirnames` is live and `handle` is scoped.

    See the module docstring for the handle lifetime.
    """

    relparts: tuple[str, ...]
    dirnames: list[str]
    filenames: list[str]
    handle: Handle


class Backend(Protocol):
    """The OS operations the core needs, with no POSIX types in the signatures."""

    def open_root(self, path: Path) -> Handle: ...
    def open_dir_at(self, parent: Handle, name: str, *, follow: bool) -> Handle: ...
    def open_leaf_at(self, parent: Handle, name: str, *, follow: bool) -> Handle: ...
    def open_for_verify(self, path: Path) -> Handle: ...
    def create_exclusive(self, path: Path, mode: int) -> Handle: ...
    def stat_at(self, parent: Handle, name: str, *, follow: bool) -> Stat: ...
    def stat_path(self, path: Path, *, follow: bool = True) -> Stat: ...
    def fstat(self, handle: Handle) -> Stat: ...
    def walk(self, root: Handle, top: str, *, follow: bool) -> Iterator[Walk]: ...
    def read(self, handle: Handle, size: int) -> bytes: ...
    def pread(self, handle: Handle, size: int, offset: int) -> bytes: ...
    def write(self, handle: Handle, data: bytes | memoryview) -> int: ...
    def rewind(self, handle: Handle) -> None: ...
    def fsync(self, handle: Handle) -> None: ...
    def set_blocking(self, handle: Handle, blocking: bool) -> None: ...
    def close(self, handle: Handle) -> None: ...
    def listdir(self, path: Path) -> list[str]: ...
    def lexists(self, path: Path) -> bool: ...
    def rename(self, src: Path, dst: Path, *, replace: bool) -> None: ...
    def link(self, src: Path, dst: Path) -> None: ...
    def unlink(self, path: Path) -> None: ...


def _kind(mode: int) -> Kind:
    if statmod.S_ISDIR(mode):
        return "dir"
    if statmod.S_ISREG(mode):
        return "file"
    if statmod.S_ISLNK(mode):
        return "link"
    return "other"


def _stat(result: os.stat_result) -> Stat:
    return Stat(
        identity=(result.st_dev, result.st_ino),
        kind=_kind(result.st_mode),
        is_reparse=False,
        mode=statmod.S_IMODE(result.st_mode),
        size=result.st_size,
        mtime=result.st_mtime,
    )


class PosixBackend:
    """POSIX implementation; the operations are exactly what the core used."""

    def open_root(self, path: Path) -> Handle:
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY)

    def open_dir_at(self, parent: Handle, name: str, *, follow: bool) -> Handle:
        flags = os.O_RDONLY | os.O_DIRECTORY
        if not follow:
            flags |= os.O_NOFOLLOW
        return os.open(name, flags, dir_fd=parent)

    def open_leaf_at(self, parent: Handle, name: str, *, follow: bool) -> Handle:
        flags = os.O_RDONLY | os.O_NONBLOCK
        if not follow:
            flags |= os.O_NOFOLLOW
        return os.open(name, flags, dir_fd=parent)

    def open_for_verify(self, path: Path) -> Handle:
        return os.open(path, os.O_RDONLY | os.O_NOFOLLOW)

    def create_exclusive(self, path: Path, mode: int) -> Handle:
        return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)

    def stat_at(self, parent: Handle, name: str, *, follow: bool) -> Stat:
        return _stat(os.stat(name, dir_fd=parent, follow_symlinks=follow))

    def stat_path(self, path: Path, *, follow: bool = True) -> Stat:
        return _stat(os.stat(path, follow_symlinks=follow))

    def fstat(self, handle: Handle) -> Stat:
        return _stat(os.fstat(handle))

    def walk(self, root: Handle, top: str, *, follow: bool) -> Iterator[Walk]:
        walker = os.fwalk(top, dir_fd=root, follow_symlinks=follow)
        try:
            for dirpath, dirnames, filenames, dirfd in walker:
                yield Walk(tuple(dirpath.split("/")), dirnames, filenames, dirfd)
        finally:
            close = getattr(walker, "close", None)
            if close is not None:
                close()

    def read(self, handle: Handle, size: int) -> bytes:
        return os.read(handle, size)

    def pread(self, handle: Handle, size: int, offset: int) -> bytes:
        return os.pread(handle, size, offset)

    def write(self, handle: Handle, data: bytes | memoryview) -> int:
        return os.write(handle, data)

    def rewind(self, handle: Handle) -> None:
        os.lseek(handle, 0, os.SEEK_SET)

    def fsync(self, handle: Handle) -> None:
        os.fsync(handle)

    def set_blocking(self, handle: Handle, blocking: bool) -> None:
        os.set_blocking(handle, blocking)

    def close(self, handle: Handle) -> None:
        os.close(handle)

    def listdir(self, path: Path) -> list[str]:
        return os.listdir(path)

    def lexists(self, path: Path) -> bool:
        return os.path.lexists(path)

    def rename(self, src: Path, dst: Path, *, replace: bool) -> None:
        if replace:
            os.replace(src, dst)
        else:
            os.rename(src, dst)

    def link(self, src: Path, dst: Path) -> None:
        os.link(src, dst)

    def unlink(self, path: Path) -> None:
        os.unlink(path)


POSIX = PosixBackend()


def get_backend() -> Backend:
    """Return the backend for this platform.

    The Windows backend covers collection, walking and source reads;
    verification, output and publication still raise `NotImplementedError`, so
    a run that reaches one fails loudly rather than half-working.
    """
    if os.name == "nt":  # pragma: no cover - exercised on Windows only
        from zipseal.fs_windows import WindowsBackend

        return WindowsBackend()
    return POSIX
