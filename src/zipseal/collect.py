"""Walk the inputs into an ordered list of entries (SPEC.md §6.1, §6.5, §6.8).

Every input is opened through a directory handle for its parent folder, held for
the whole run. Each entry records the backend identity of every component between
that root and itself, so the writer can detect a file or folder swapped after
collection.
"""

import fnmatch
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO

from zipseal.errors import InputError
from zipseal.fs import Backend, Handle, Stat, StatId, get_backend
from zipseal.output import temp_name_re

DOS_MIN = datetime(1980, 1, 1, 0, 0, 0)
DOS_MAX = datetime(2107, 12, 31, 23, 59, 58)


@dataclass(frozen=True)
class FileEntry:
    root: Handle | None  # open directory handle; None for a synthetic entry
    relparts: tuple[str, ...]  # path from the root, as on disk
    arcname: str  # NFC, "/"-separated; directories end with "/"
    size: int
    mtime: datetime
    mode: int  # permission bits only
    is_dir: bool
    chain: tuple[StatId, ...]  # identity of each component in relparts
    # Raw fs mtime in seconds for files (None for dirs and synthetic entries);
    # `mtime` is the clamped zip timestamp, not usable for change detection.
    source_mtime: float | None = None


@dataclass
class Collection:
    roots: list[Handle] = field(default_factory=list)  # open directory handles
    entries: list[FileEntry] = field(default_factory=list)
    follow_symlinks: bool = False
    backend: Backend = field(default_factory=get_backend)

    def close(self) -> None:
        for handle in self.roots:
            self.backend.close(handle)
        self.roots.clear()

    def __enter__(self) -> "Collection":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _excluded(name: str, arcpath: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        target = arcpath if "/" in pattern else name
        if fnmatch.fnmatchcase(target, pattern):
            return True
    return False


def _clamp(st: Stat, arcname: str, warn: TextIO) -> datetime:
    try:
        when = datetime.fromtimestamp(st.mtime)
    except (OverflowError, OSError, ValueError):
        when = DOS_MIN if st.mtime < 0 else DOS_MAX
    if when < DOS_MIN or when > DOS_MAX:
        clamped = DOS_MIN if when < DOS_MIN else DOS_MAX
        print(
            f"zipseal: warning: {arcname}: timestamp {when:%Y-%m-%d} is outside the zip "
            f"range; stored as {clamped:%Y-%m-%d}",
            file=warn,
        )
        return clamped
    return when


class _OutputFilter:
    """Recognise this run's own output files when the output sits inside an input."""

    def __init__(self, output: Path, backend: Backend) -> None:
        out = Path(os.path.abspath(output))
        self.name = out.name
        stem, suffix = out.stem, out.suffix
        self.part_re = re.compile(
            re.escape(stem) + r"-(?:volume|part)\d+-of-\d+" + re.escape(suffix)
        )
        self.temp_re = temp_name_re(stem, suffix)
        try:
            self.dir_ident: StatId | None = backend.stat_path(out.parent).identity
        except OSError:
            self.dir_ident = None

    def skip(self, dir_ident: StatId, name: str) -> bool:
        if dir_ident != self.dir_ident:
            return False
        return (
            name == self.name
            or self.part_re.fullmatch(name) is not None
            or self.temp_re.fullmatch(name) is not None
        )


class _Walker:
    def __init__(self, excludes: list[str], follow: bool, output: Path, warn: TextIO) -> None:
        self.excludes = excludes
        self.follow = follow
        self.warn = warn
        self.collection = Collection(follow_symlinks=follow)
        self.output = _OutputFilter(output, self.collection.backend)
        self.undecodable: list[str] = []

    def _warn(self, message: str) -> None:
        print(f"zipseal: warning: {message}", file=self.warn)

    def _arcname(self, parts: tuple[str, ...], is_dir: bool) -> str | None:
        try:
            for part in parts:
                part.encode("utf-8")
        except UnicodeEncodeError:
            self.undecodable.append(os.fsencode("/".join(parts)).decode("utf-8", "replace"))
            return None
        name = unicodedata.normalize("NFC", "/".join(parts))
        return name + "/" if is_dir else name

    def _add(
        self,
        root: Handle,
        parts: tuple[str, ...],
        st: Stat,
        chain: tuple[StatId, ...],
    ) -> None:
        is_dir = st.kind == "dir"
        arcname = self._arcname(parts, is_dir)
        if arcname is None:
            return
        self.collection.entries.append(
            FileEntry(
                root=root,
                relparts=parts,
                arcname=arcname,
                size=0 if is_dir else st.size,
                mtime=_clamp(st, arcname, self.warn),
                mode=st.mode,
                is_dir=is_dir,
                chain=chain,
                source_mtime=None if is_dir else st.mtime,
            )
        )

    def _classify(self, st: Stat, display: str) -> str | None:
        """Return "dir", "file", or None (skipped with a warning)."""
        if st.kind == "link":
            self._warn(f"{display}: skipping symlink (use --follow-symlinks to follow)")
            return None
        if st.kind == "dir":
            return "dir"
        if st.kind == "file":
            return "file"
        self._warn(f"{display}: skipping special file (socket, FIFO or device)")
        return None

    def add_input(self, path: Path) -> None:
        absolute = Path(os.path.abspath(path))
        name = absolute.name
        if not name:
            raise InputError(f"{path}: cannot archive a filesystem root")
        try:
            parent = self.collection.backend.open_root(absolute.parent)
        except OSError as exc:
            raise InputError(f"{path}: {exc.strerror}") from None
        self.collection.roots.append(parent)
        try:
            st = self.collection.backend.stat_at(parent, name, follow=self.follow)
        except FileNotFoundError:
            raise InputError(f"{path}: no such file or folder") from None
        except OSError as exc:
            raise InputError(f"{path}: {exc.strerror}") from None
        kind = self._classify(st, str(path))
        if kind == "file":
            if not _excluded(name, name, self.excludes):
                self._add(parent, (name,), st, (st.identity,))
        elif kind == "dir":
            self._walk_dir(parent, name, st, absolute)

    def _walk_dir(self, root: Handle, top: str, top_st: Stat, input_path: Path) -> None:
        chains: dict[tuple[str, ...], tuple[StatId, ...]] = {(top,): (top_st.identity,)}
        dir_stats: dict[tuple[str, ...], Stat] = {(top,): top_st}
        has_children: set[tuple[str, ...]] = set()
        walker = None
        try:
            walker = self.collection.backend.walk(root, top, follow=self.follow)
            for entry in walker:
                relparts = entry.relparts
                chain = chains[relparts]
                here = self.collection.backend.fstat(entry.handle).identity
                if here != chain[-1]:
                    # The directory was swapped between stat and descent; its
                    # children would carry the old identity in their chains.
                    raise InputError(f"{'/'.join(relparts)}: changed during collection")
                keep_dirs: list[str] = []
                for name in sorted(entry.dirnames + entry.filenames):
                    parts = (*relparts, name)
                    arcpath = "/".join(parts)
                    display = arcpath
                    if self.output.skip(here, name):
                        continue
                    if _excluded(name, arcpath, self.excludes):
                        continue
                    try:
                        st = self.collection.backend.stat_at(entry.handle, name, follow=self.follow)
                    except OSError as exc:
                        self._warn(f"{display}: skipping ({exc.strerror})")
                        continue
                    kind = self._classify(st, display)
                    if kind is None:
                        continue
                    child_chain = (*chain, st.identity)
                    has_children.add(relparts)
                    if kind == "dir":
                        if st.identity in chain:
                            raise InputError(f"{display}: symlink cycle back to a parent folder")
                        if name not in entry.dirnames:
                            # It was listed as a file and is a folder now; the
                            # walk would never descend into it, losing its
                            # contents silently.
                            raise InputError(
                                f"{display}: changed from a file into a folder during collection"
                            )
                        chains[parts] = child_chain
                        dir_stats[parts] = st
                        keep_dirs.append(name)
                    else:
                        self._add(root, parts, st, child_chain)
                entry.dirnames[:] = [d for d in entry.dirnames if d in keep_dirs]
        except OSError as exc:
            # A raw OSError would escape main as a traceback; name the input
            # the way add_input does, without ever including file contents.
            raise InputError(f"{input_path}: {exc.strerror}") from None
        finally:
            close = getattr(walker, "close", None)
            if close is not None:
                close()
        # Store folders with nothing collected under them as directory entries.
        for parts, chain in chains.items():
            if parts not in has_children:
                self._add(root, parts, dir_stats[parts], chain)


def _check_collisions(entries: list[FileEntry]) -> None:
    """Fail on paths that would clash when extracted, including on case-insensitive disks:
    the same path twice, paths differing only in case, and a file whose name is also a
    folder on another entry's path."""
    folded: dict[str, list[FileEntry]] = {}
    for entry in entries:
        folded.setdefault(entry.arcname.casefold(), []).append(entry)
    lines = []
    for group in folded.values():
        if len(group) > 1:
            names = sorted({e.arcname for e in group})
            kind = "same path" if len(names) == 1 else "differ only in case"
            lines.append(f"  {', '.join(names)} ({kind}, {len(group)} sources)")
    files = {e.arcname.casefold(): e.arcname for e in entries if not e.is_dir}
    for entry in entries:
        parts = entry.arcname.rstrip("/").split("/")
        for depth in range(1, len(parts)):
            ancestor = "/".join(parts[:depth]).casefold()
            if ancestor in files:
                lines.append(
                    f"  {files[ancestor]}, {entry.arcname} (a file and a folder share a name)"
                )
                break
    if lines:
        raise InputError("archive path collisions:\n" + "\n".join(lines))


def collect(
    paths: list[Path],
    *,
    excludes: list[str],
    follow_symlinks: bool,
    output: Path,
    warn: TextIO | None = None,
) -> Collection:
    """Walk every input. The caller must close() the result (or use `with`)."""
    walker = _Walker(excludes, follow_symlinks, output, warn or sys.stderr)
    try:
        for path in paths:
            walker.add_input(path)
        if walker.undecodable:
            listing = "\n".join(f"  {p}" for p in walker.undecodable)
            raise InputError(f"file names that are not valid UTF-8:\n{listing}")
        walker.collection.entries.sort(key=lambda e: e.arcname)
        _check_collisions(walker.collection.entries)
    except BaseException:
        walker.collection.close()
        raise
    return walker.collection
