"""Open and read collected sources safely (SPEC.md §6.5).

Each source is reached from the root handle held since collection, one
component at a time. Every component's backend identity must match what
collection recorded, so a file or folder swapped in the meantime is refused.
"""

from collections.abc import Callable, Iterator

from zipseal.collect import Collection, FileEntry
from zipseal.errors import WriteError
from zipseal.fs import Handle

CHUNK = 1 << 16


def _changed(entry: FileEntry, what: str) -> WriteError:
    return WriteError(
        f"{entry.arcname}: {what} changed since it was collected; nothing was written"
    )


def open_source(collection: Collection, entry: FileEntry) -> Handle:
    """Return a read-only handle for a regular-file entry, after identity checks."""
    backend = collection.backend
    root = entry.root
    if root is None:
        raise WriteError(f"{entry.arcname}: synthetic entries cannot be read")
    fd = root
    owned: list[Handle] = []
    try:
        last = len(entry.relparts) - 1
        for i, (part, ident) in enumerate(zip(entry.relparts, entry.chain, strict=True)):
            try:
                if i < last:
                    fd = backend.open_dir_at(fd, part, follow=collection.follow_symlinks)
                else:
                    fd = backend.open_leaf_at(fd, part, follow=collection.follow_symlinks)
            except OSError:
                raise _changed(entry, "the file or a folder above it") from None
            owned.append(fd)
            st = backend.fstat(fd)
            if st.identity != ident:
                raise _changed(entry, "the file" if i == last else "a folder above it")
            if i == last:
                if st.kind != "file":
                    raise _changed(entry, "the file type")
                if st.size != entry.size:
                    raise _changed(entry, "the file size")
                if entry.source_mtime is not None and st.mtime != entry.source_mtime:
                    raise _changed(entry, "the file modification time")
        backend.set_blocking(fd, True)
        for other in owned[:-1]:
            backend.close(other)
        return owned[-1]
    except BaseException:
        for other in owned:
            backend.close(other)
        raise


def read_chunks(
    collection: Collection, entry: FileEntry, update: Callable[[bytes], None]
) -> Iterator[bytes]:
    """Open the entry lazily and yield its bytes, passing each chunk to `update`.

    Fails if the size differs from collection. Reads at most size + 1 bytes, so a
    growing file cannot run on.
    """
    backend = collection.backend
    fd = open_source(collection, entry)
    remaining = entry.size + 1
    total = 0
    try:
        while remaining > 0:
            try:
                chunk = backend.read(fd, min(CHUNK, remaining))
            except OSError as exc:
                raise WriteError(f"{entry.arcname}: cannot read: {exc.strerror}") from None
            if not chunk:
                break
            remaining -= len(chunk)
            total += len(chunk)
            if total > entry.size:
                raise _changed(entry, "the file size")
            update(chunk)
            yield chunk
        if total != entry.size:
            raise _changed(entry, "the file size")
        try:
            st = backend.fstat(fd)
        except OSError:
            raise _changed(entry, "the file") from None
        if st.size != entry.size:
            raise _changed(entry, "the file size")
        if entry.source_mtime is not None and st.mtime != entry.source_mtime:
            raise _changed(entry, "the file modification time")
    finally:
        backend.close(fd)
