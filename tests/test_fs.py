"""Contract tests for the filesystem backend (POSIX implementation)."""

import errno
import os
import stat
import threading
from pathlib import Path

import pytest

from zipseal.fs import POSIX, PosixBackend, Stat, get_backend

pytestmark = pytest.mark.skipif(os.name == "nt", reason="tests the POSIX backend directly")


def fd_count() -> int:
    for directory in ("/dev/fd", "/proc/self/fd"):
        if os.path.isdir(directory):
            try:
                return len(os.listdir(directory))
            except OSError:
                break
    pytest.skip("cannot count open file descriptors on this platform")


@pytest.fixture
def backend() -> PosixBackend:
    return PosixBackend()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "a.txt").write_text("abc")
    (tmp_path / "d" / "sub").mkdir()
    (tmp_path / "d" / "sub" / "b.txt").write_text("b")
    return tmp_path


def test_open_root_and_identity(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root / "d")
    try:
        at = backend.stat_at(handle, "a.txt", follow=False)
        inside = backend.open_leaf_at(handle, "a.txt", follow=False)
        try:
            by_handle = backend.fstat(inside)
        finally:
            backend.close(inside)
        by_path = backend.stat_path(root / "d" / "a.txt")
    finally:
        backend.close(handle)
    assert at.kind == "file"
    assert at.identity == by_handle.identity == by_path.identity
    assert at.size == 3


def test_open_dir_at_rejects_file_and_leaks_nothing(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root / "d")
    try:
        before = fd_count()
        for _ in range(20):
            with pytest.raises(OSError) as excinfo:
                backend.open_dir_at(handle, "a.txt", follow=False)
            assert excinfo.value.errno == errno.ENOTDIR
        after = fd_count()
    finally:
        backend.close(handle)
    assert after == before


def test_open_leaf_at_leaves_the_type_decision_to_the_caller(
    root: Path, backend: PosixBackend
) -> None:
    handle = backend.open_root(root / "d")
    try:
        inside = backend.open_leaf_at(handle, "sub", follow=False)
        try:
            assert backend.fstat(inside).kind == "dir"
        finally:
            backend.close(inside)
    finally:
        backend.close(handle)


def test_follow_symlinks(root: Path, backend: PosixBackend) -> None:
    (root / "d" / "link").symlink_to("a.txt")
    handle = backend.open_root(root / "d")
    try:
        assert backend.stat_at(handle, "link", follow=False).kind == "link"
        assert backend.stat_at(handle, "link", follow=True).kind == "file"
        with pytest.raises(OSError) as excinfo:
            backend.open_leaf_at(handle, "link", follow=False)
        assert excinfo.value.errno == errno.ELOOP
        opened = backend.open_leaf_at(handle, "link", follow=True)
        try:
            assert backend.fstat(opened).kind == "file"
        finally:
            backend.close(opened)
    finally:
        backend.close(handle)


def test_open_dir_at_symlink_to_dir(root: Path, backend: PosixBackend) -> None:
    (root / "d" / "linkdir").symlink_to("sub")
    handle = backend.open_root(root / "d")
    try:
        with pytest.raises(OSError) as excinfo:
            backend.open_dir_at(handle, "linkdir", follow=False)
        # O_DIRECTORY + O_NOFOLLOW reports ELOOP or ENOTDIR, depending on the OS.
        assert excinfo.value.errno in (errno.ELOOP, errno.ENOTDIR)
        opened = backend.open_dir_at(handle, "linkdir", follow=True)
        try:
            assert backend.fstat(opened).kind == "dir"
        finally:
            backend.close(opened)
    finally:
        backend.close(handle)


def test_walk_relparts_and_pruning(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root)
    try:
        walked = list(backend.walk(handle, "d", follow=False))
    finally:
        backend.close(handle)
    assert sorted("/".join(entry.relparts) for entry in walked) == ["d", "d/sub"]
    by_path = {"/".join(entry.relparts): entry for entry in walked}
    assert by_path["d"].filenames == ["a.txt"]
    assert by_path["d/sub"].filenames == ["b.txt"]

    handle = backend.open_root(root)
    pruned: list[str] = []
    try:
        for entry in backend.walk(handle, "d", follow=False):
            pruned.append("/".join(entry.relparts))
            entry.dirnames[:] = [name for name in entry.dirnames if name != "sub"]
    finally:
        backend.close(handle)
    assert pruned == ["d"]


def test_walk_ancestors_stay_open_while_descending(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root)
    handles: list[int] = []
    try:
        for entry in backend.walk(handle, "d", follow=False):
            handles.append(entry.handle)
            if entry.relparts == ("d", "sub"):
                assert backend.fstat(handles[0]).kind == "dir"
    finally:
        backend.close(handle)
    for held in handles:
        with pytest.raises(OSError):
            backend.fstat(held)


def test_walk_abandonment_closes_the_current_handle(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root)
    try:
        walker = backend.walk(handle, "d", follow=False)
        first = next(walker)
        close = getattr(walker, "close", None)
        assert close is not None
        close()
        with pytest.raises(OSError):
            backend.fstat(first.handle)
    finally:
        backend.close(handle)


def test_walk_full_iteration_leaks_no_handles(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root)
    try:
        before = fd_count()
        assert [entry.relparts for entry in backend.walk(handle, "d", follow=False)]
        after = fd_count()
    finally:
        backend.close(handle)
    assert after == before


def test_walk_break_closes_the_handle(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root)
    try:
        walker = backend.walk(handle, "d", follow=False)
        current: int | None = None
        for entry in walker:
            current = entry.handle
            break
        assert current is not None
        close = getattr(walker, "close", None)
        assert close is not None
        close()
        with pytest.raises(OSError):
            backend.fstat(current)
    finally:
        backend.close(handle)


def test_walk_exception_in_body_closes_the_handle(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root)
    try:
        walker = backend.walk(handle, "d", follow=False)
        current: int | None = None
        try:
            with pytest.raises(RuntimeError):
                for entry in walker:
                    current = entry.handle
                    raise RuntimeError("stop")
        finally:
            close = getattr(walker, "close", None)
            assert close is not None
            close()
        assert current is not None
        with pytest.raises(OSError):
            backend.fstat(current)
    finally:
        backend.close(handle)


def test_create_exclusive(root: Path, backend: PosixBackend) -> None:
    path = root / "out.temp"
    handle = backend.create_exclusive(path, 0o600)
    backend.close(handle)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        backend.create_exclusive(path, 0o600)

    victim = root / "target"
    victim.write_text("x")
    link = root / "victim-link"
    link.symlink_to(victim)
    with pytest.raises(FileExistsError):
        backend.create_exclusive(link, 0o600)


def test_create_exclusive_race_is_won_once(root: Path, backend: PosixBackend) -> None:
    path = root / "race"
    outcomes: list[str] = []
    lock = threading.Lock()

    def attempt() -> None:
        try:
            backend.close(backend.create_exclusive(path, 0o600))
            outcome = "created"
        except FileExistsError:
            outcome = "exists"
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(outcomes) == 8
    assert outcomes.count("created") == 1
    assert outcomes.count("exists") == 7


def test_read_pread_rewind_write_fsync(root: Path, backend: PosixBackend) -> None:
    path = root / "out.bin"
    handle = backend.create_exclusive(path, 0o600)
    try:
        assert backend.write(handle, b"abc") == 3
        assert backend.write(handle, memoryview(b"def")) == 3
        backend.fsync(handle)
    finally:
        backend.close(handle)
    assert path.read_bytes() == b"abcdef"

    reader = backend.open_root(root)
    try:
        inside = backend.open_leaf_at(reader, "out.bin", follow=False)
        try:
            assert backend.read(inside, 3) == b"abc"
            assert backend.pread(inside, 3, 1) == b"bcd"
            backend.rewind(inside)
            assert backend.read(inside, 3) == b"abc"
        finally:
            backend.close(inside)
    finally:
        backend.close(reader)


def test_open_for_verify_never_follows(root: Path, backend: PosixBackend) -> None:
    (root / "d" / "link").symlink_to("a.txt")
    with pytest.raises(OSError) as excinfo:
        backend.open_for_verify(root / "d" / "link")
    assert excinfo.value.errno == errno.ELOOP
    handle = backend.open_for_verify(root / "d" / "a.txt")
    try:
        assert backend.pread(handle, 3, 0) == b"abc"
    finally:
        backend.close(handle)


def test_missing_path_raises_file_not_found(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root / "d")
    try:
        with pytest.raises(FileNotFoundError):
            backend.stat_at(handle, "missing", follow=False)
    finally:
        backend.close(handle)
    with pytest.raises(FileNotFoundError):
        backend.rename(root / "missing", root / "target", replace=False)


def test_lexists_sees_a_dangling_link(root: Path, backend: PosixBackend) -> None:
    dangling = root / "dangling"
    dangling.symlink_to("missing")
    assert backend.lexists(dangling)
    assert not dangling.exists()


def test_rename_replace(root: Path, backend: PosixBackend) -> None:
    moved = root / "moved"
    absent = root / "absent"
    moved.write_text("moved")
    backend.rename(moved, absent, replace=False)
    assert absent.read_text() == "moved"
    assert not moved.exists()

    first = root / "one"
    second = root / "two"
    first.write_text("one")
    second.write_text("two")
    if os.name == "nt":
        with pytest.raises(FileExistsError):
            backend.rename(first, second, replace=False)
        assert second.read_text() == "two"
        assert first.exists()
    else:
        backend.rename(first, second, replace=False)
        assert second.read_text() == "one"
        assert not first.exists()

    third = root / "three"
    fourth = root / "four"
    third.write_text("three")
    fourth.write_text("four")
    backend.rename(third, fourth, replace=True)
    assert fourth.read_text() == "three"


def test_link_and_unlink(root: Path, backend: PosixBackend) -> None:
    source = root / "source"
    source.write_text("x")
    target = root / "target"
    backend.link(source, target)
    with pytest.raises(FileExistsError):
        backend.link(source, target)
    backend.unlink(target)
    with pytest.raises(FileNotFoundError):
        backend.unlink(target)


def test_listdir(root: Path, backend: PosixBackend) -> None:
    assert sorted(backend.listdir(root / "d")) == ["a.txt", "sub"]


def test_set_blocking(root: Path, backend: PosixBackend) -> None:
    handle = backend.open_root(root / "d")
    try:
        backend.set_blocking(handle, False)
        assert not os.get_blocking(handle)
        backend.set_blocking(handle, True)
        assert os.get_blocking(handle)
    finally:
        backend.close(handle)


def test_stat_mode_is_permission_bits_only(root: Path, backend: PosixBackend) -> None:
    path = root / "mode"
    path.write_text("x")
    path.chmod(0o640)
    found: Stat = backend.stat_path(path)
    assert found.mode == 0o640
    assert found.kind == "file"


@pytest.mark.skipif(os.name == "nt", reason="Windows backend lands later")
def test_get_backend_is_posix_here() -> None:
    assert get_backend() is POSIX
    assert POSIX.__class__ is PosixBackend
