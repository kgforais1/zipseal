"""Windows backend contract tests, run by the `windows-2025` job.

Collection and source reads (slices 2-3): the later-slice methods fail
closed, and
the collection-level tests mirror `tests/test_collect.py`'s expectations with
Windows semantics (junctions instead of symlink-to-dir, mode synthesis, no
undecodable names). Collected in the default suites but skipped off Windows by the
module-level `skipif`; the `check-windows` job runs the file explicitly on
`windows-2025`, where the tests execute.
"""

# The Windows-only names are defined under a platform guard.
# pyright: reportPossiblyUnboundVariable=false

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_collect import make, names, run  # type: ignore[import]

from zipseal.errors import WriteError
from zipseal.fs import Handle
from zipseal.options import Options
from zipseal.sources import read_chunks

if sys.platform == "win32":
    import msvcrt

    from zipseal.fs_windows import WindowsBackend

pytestmark = [
    pytest.mark.windows,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows only"),
]


def junction(link: Path, target: Path) -> None:
    """Create a junction; they need no privilege, unlike symlinks."""
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def backend() -> WindowsBackend:
    from zipseal.fs_windows import WindowsBackend

    return WindowsBackend()


@pytest.fixture
def root_handle(tree: Path, backend: WindowsBackend):
    """An open root handle that closes itself after the test."""
    handle = backend.open_root(tree / "tree")
    yield handle
    backend.close(handle)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """The walked tree; `tmp_path` itself is the parent holding it."""
    d = tmp_path / "tree"
    d.mkdir()
    (d / "a.txt").write_text("a")
    (d / "sub").mkdir()
    (d / "sub" / "b.txt").write_text("b")
    return tmp_path


def test_open_root_stat_at_fstat_and_stat_path_agree(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree / "tree")
    try:
        at = backend.stat_at(handle, "a.txt", follow=False)
        inside = backend.open_leaf_at(handle, "a.txt", follow=False)
        try:
            by_handle = backend.fstat(inside)
        finally:
            backend.close(inside)
        by_path = backend.stat_path(tree / "tree" / "a.txt")
    finally:
        backend.close(handle)
    assert at.kind == "file"
    assert at.identity == by_handle.identity == by_path.identity
    assert at.size == by_handle.size == by_path.size
    assert at.mode == by_handle.mode == by_path.mode


def test_open_dir_at_rejects_file(backend: WindowsBackend, root_handle: Handle) -> None:
    with pytest.raises(OSError):
        backend.open_dir_at(root_handle, "a.txt", follow=False)


def test_open_leaf_at_rejects_directory(backend: WindowsBackend, root_handle: Handle) -> None:
    with pytest.raises(OSError):
        backend.open_leaf_at(root_handle, "sub", follow=False)


def test_symlink_is_link_kind(tree: Path, backend: WindowsBackend, root_handle: Handle) -> None:
    link = tree / "tree" / "link"
    try:
        _symlink(link, tree / "tree" / "a.txt", to_dir=False)
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")
    found = backend.stat_at(root_handle, "link", follow=False)
    assert found.kind == "link"
    assert found.is_reparse
    target = backend.stat_at(root_handle, "a.txt", follow=False)
    assert found.identity != target.identity


def test_junction_is_link_kind(tree: Path, backend: WindowsBackend, root_handle: Handle) -> None:
    junction(tree / "tree" / "junc", tree / "tree" / "sub")
    found = backend.stat_at(root_handle, "junc", follow=False)
    assert found.kind == "link"
    assert found.is_reparse
    target = backend.stat_at(root_handle, "sub", follow=False)
    assert found.identity != target.identity


def test_follow_true_raises_not_implemented(backend: WindowsBackend, root_handle: Handle) -> None:
    with pytest.raises(NotImplementedError):
        backend.stat_at(root_handle, "a.txt", follow=True)
    with pytest.raises(NotImplementedError):
        backend.open_dir_at(root_handle, "sub", follow=True)
    with pytest.raises(NotImplementedError):
        backend.open_leaf_at(root_handle, "a.txt", follow=True)
    with pytest.raises(NotImplementedError):
        list(backend.walk(root_handle, "tree", follow=True))


def test_stat_path_follows_by_default(tree: Path, backend: WindowsBackend) -> None:
    junction(tree / "junc", tree / "tree")
    linked = backend.stat_path(tree / "junc")
    target = backend.stat_path(tree / "tree")
    assert linked.identity == target.identity
    assert linked.kind == "dir"
    strict = backend.stat_path(tree / "junc", follow=False)
    assert strict.kind == "link"
    assert strict.is_reparse


def test_missing_path_raises_file_not_found(
    tree: Path, backend: WindowsBackend, root_handle: Handle
) -> None:
    with pytest.raises(FileNotFoundError):
        backend.stat_path(tree / "missing.txt")
    with pytest.raises(FileNotFoundError):
        backend.stat_at(root_handle, "missing", follow=False)


def test_create_exclusive_applies_the_dacl(tree: Path, backend: WindowsBackend) -> None:
    from zipseal.fs_windows import _check_dacl, _user_sid

    path = tree / "tree" / "out.bin"
    handle = backend.create_exclusive(path, 0o600)
    try:
        _sid_buffer, sid = _user_sid()
        _check_dacl(msvcrt.get_osfhandle(handle), sid)
        assert path.exists()
        with pytest.raises(FileExistsError):
            backend.create_exclusive(path, 0o600)
    finally:
        backend.close(handle)


def test_pread_and_rewind(tree: Path, backend: WindowsBackend, root_handle: Handle) -> None:
    path = tree / "tree" / "data.bin"
    path.write_bytes(b"0123456789")
    handle = backend.open_leaf_at(root_handle, "data.bin", follow=False)
    try:
        assert backend.read(handle, 4) == b"0123"
        assert backend.pread(handle, 2, 6) == b"67"
        # pread restores the position the sequential reader left.
        assert backend.read(handle, 2) == b"45"
        backend.rewind(handle)
        assert backend.read(handle, 3) == b"012"
    finally:
        backend.close(handle)


def test_verify_reopen_shapes(tree: Path, backend: WindowsBackend) -> None:
    """A regular file opens; a directory, a junction and a link are refused."""
    path = tree / "tree" / "a.txt"
    handle = backend.open_for_verify(path)
    try:
        assert backend.read(handle, 16) == b"a"
    finally:
        backend.close(handle)

    with pytest.raises(OSError):
        backend.open_for_verify(tree / "tree")

    junction = tree / "tree" / "junc"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(tree / "tree" / "sub")],
        check=True,
        capture_output=True,
    )
    with pytest.raises(OSError):
        backend.open_for_verify(junction)

    link = tree / "tree" / "link.txt"
    try:
        link.symlink_to(path)
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")
    with pytest.raises(OSError):
        backend.open_for_verify(link)


def test_rename_with_and_without_replace(tree: Path, backend: WindowsBackend) -> None:
    first = tree / "first.txt"
    second = tree / "second.txt"
    first.write_text("first")
    second.write_text("second")
    with pytest.raises(FileExistsError):
        backend.rename(first, second, replace=False)
    assert second.read_text() == "second"
    backend.rename(first, second, replace=True)
    assert second.read_text() == "first"


def test_pread_restores_the_position_after_an_error(
    tree: Path,
    backend: WindowsBackend,
    root_handle: Handle,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import zipseal.fs_windows as fs_windows

    path = tree / "tree" / "data.bin"
    path.write_bytes(b"0123456789")
    handle = backend.open_leaf_at(root_handle, "data.bin", follow=False)
    try:
        assert backend.read(handle, 3) == b"012"
        real_read = fs_windows.os.read

        def boom(fd, size):  # type: ignore[no-untyped-def]
            raise OSError(5, "Input/output error")

        monkeypatch.setattr(fs_windows.os, "read", boom)
        with pytest.raises(OSError):
            backend.pread(handle, 2, 6)
        monkeypatch.setattr(fs_windows.os, "read", real_read)
        assert backend.read(handle, 2) == b"34"
    finally:
        backend.close(handle)


def test_read_keeps_control_bytes(tree: Path, backend: WindowsBackend, root_handle: Handle) -> None:
    """O_BINARY: 0x1A is data, not end-of-file, and CRLF stays CRLF."""
    path = tree / "tree" / "ctrl.bin"
    path.write_bytes(b"a\r\nb\x1ac\r\n")
    handle = backend.open_leaf_at(root_handle, "ctrl.bin", follow=False)
    try:
        assert backend.read(handle, 64) == b"a\r\nb\x1ac\r\n"
    finally:
        backend.close(handle)


def test_dacl_overrides_an_inheritable_everyone_ace(tree: Path, backend: WindowsBackend) -> None:
    """A file in a folder that grants Everyone still gets the owner-only DACL."""
    import ctypes
    from ctypes import wintypes

    from zipseal._winapi_security import (
        ACL_REVISION,
        DACL_SECURITY_INFORMATION,
        advapi32,
    )

    advapi32.ConvertStringSidToSidW.restype = wintypes.BOOL
    advapi32.ConvertStringSidToSidW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.LPVOID),
    ]
    advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.LPVOID,
    ]

    shared = tree / "shared"
    shared.mkdir()
    everyone = wintypes.LPVOID()
    assert advapi32.ConvertStringSidToSidW("S-1-1-0", ctypes.byref(everyone))
    acl = ctypes.create_string_buffer(512)
    acl_ptr = ctypes.cast(acl, ctypes.c_void_p)
    try:
        assert advapi32.InitializeAcl(acl_ptr, 512, ACL_REVISION)
        # Inherited by both files and folders (0x3), granting Everyone read.
        assert advapi32.AddAccessAllowedAceEx(acl_ptr, ACL_REVISION, 0x3, 0x80000000, everyone)
        result = advapi32.SetNamedSecurityInfoW(
            str(shared),
            1,  # SE_FILE_OBJECT
            DACL_SECURITY_INFORMATION,
            None,
            None,
            acl_ptr,
            None,
        )
        assert result == 0, result
    finally:
        kernel32_local_free = __import__(
            "zipseal._winapi", fromlist=["kernel32"]
        ).kernel32.LocalFree
        kernel32_local_free(everyone)

    out = shared / "out.bin"
    handle = backend.create_exclusive(out, 0o600)
    try:
        from zipseal.fs_windows import _check_dacl, _user_sid

        _sid_buffer, sid = _user_sid()
        _check_dacl(msvcrt.get_osfhandle(handle), sid)
    finally:
        backend.close(handle)


def test_collect_walks_the_tree(tree: Path) -> None:
    # Folders with contents are not entries; only files and empty folders are.
    with run([tree / "tree"], tree)[0] as c:
        assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]


def test_collect_pages_a_wide_directory(tree: Path) -> None:
    d = tree / "wide"
    d.mkdir()
    for i in range(200):
        (d / f"w{i:03d}.txt").write_text("x")
    with run([d], tree)[0] as c:
        assert len(names(c)) == 200


def test_collect_skips_junctions_with_a_warning(tree: Path) -> None:
    junction(tree / "tree" / "junc", tree / "tree" / "sub")
    c, warn = run([tree / "tree"], tree)
    # The junction itself is skipped, and its contents are never walked.
    with c:
        assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]
    assert warn.count("skipping symlink") == 1


def test_collect_skips_symlinks_with_a_warning(tree: Path) -> None:
    try:
        (tree / "tree" / "link").symlink_to(tree / "tree" / "a.txt")
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")
    c, warn = run([tree / "tree"], tree)
    with c:
        assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]
    assert warn.count("skipping symlink") == 1


def test_collect_unicode_names(tree: Path) -> None:
    import unicodedata

    make(tree, {"tree/naïve.txt": "x", "tree/日本語/notes.txt": "y"})
    with run([tree / "tree"], tree)[0] as c:
        found = sorted(names(c))
    assert "tree/naïve.txt" in found
    assert "tree/日本語/notes.txt" in found
    for name in found:
        assert unicodedata.is_normalized("NFC", name), name


def test_collect_long_paths(tree: Path) -> None:
    deep = tree / "tree"
    for i in range(12):
        deep = deep / f"level-{i:02d}-with-padding"
        deep.mkdir()
    (deep / "deep.txt").write_text("x")
    deep_arc = "tree/" + "/".join(f"level-{i:02d}-with-padding" for i in range(12))
    with run([tree / "tree"], tree)[0] as c:
        assert f"{deep_arc}/deep.txt" in names(c)


def test_collect_output_inside_input_is_skipped(tree: Path) -> None:
    out = tree / "tree" / "bundle.zip"
    out.write_text("an earlier run's output")
    with run([tree / "tree"], tree, output=out)[0] as c:
        assert "tree/bundle.zip" not in names(c)
        assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]


def test_junction_cycle_is_skipped_not_followed(tree: Path) -> None:
    junction(tree / "tree" / "sub" / "back", tree / "tree")
    c, warn = run([tree / "tree"], tree)
    with c:
        assert names(c) == ["tree/a.txt", "tree/sub/b.txt"]
    assert warn.count("skipping symlink") == 1


def test_kind_mapping_covers_every_kind() -> None:
    from zipseal._winapi import (
        FILE_ATTRIBUTE_DIRECTORY,
        FILE_ATTRIBUTE_REPARSE_POINT,
        _kind,
    )

    assert _kind(0, 0) == "file"
    assert _kind(FILE_ATTRIBUTE_DIRECTORY, 0) == "dir"
    assert _kind(FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT, 0xA0000003) == "link"
    assert _kind(FILE_ATTRIBUTE_REPARSE_POINT, 0xA000000C) == "link"
    assert _kind(0x40, 0) == "other"  # FILE_ATTRIBUTE_DEVICE


def test_ads_colon_name_is_not_separate_entry(
    tree: Path, backend: WindowsBackend, root_handle: Handle
) -> None:
    """An ADS write creates the base file; enumeration returns the base only."""
    ads = tree / "tree" / "data.txt:stream"
    with open(ads, "w", encoding="utf-8") as fh:
        fh.write("hidden")
    found = backend.stat_at(root_handle, "data.txt", follow=False)
    assert found.kind == "file"
    with run([tree / "tree"], tree)[0] as c:
        assert "tree/data.txt" in names(c)
        assert not any(":stream" in name for name in names(c))


def test_file_swapped_for_junction_changes_the_identity(
    tree: Path, backend: WindowsBackend, root_handle: Handle
) -> None:
    path = tree / "tree" / "swap.txt"
    path.write_text("x")
    # The parent handle is held across the swap, which is the race the
    # backend has to survive.
    first = backend.stat_at(root_handle, "swap.txt", follow=False)
    path.unlink()
    junction(path, tree / "tree" / "sub")
    second = backend.stat_at(root_handle, "swap.txt", follow=False)
    assert second.kind == "link"
    assert second.is_reparse
    assert second.identity != first.identity


def test_walk_rejects_a_top_directory_replaced_by_a_junction(
    tree: Path, backend: WindowsBackend
) -> None:
    import errno

    handle = backend.open_root(tree)
    try:
        # Keep the target: a dangling junction could fail with ENOENT instead.
        (tree / "tree").rename(tree / "moved")
        junction(tree / "tree", tree / "moved")
        with pytest.raises(OSError) as excinfo:
            list(backend.walk(handle, "tree", follow=False))
        assert excinfo.value.errno == errno.ELOOP
    finally:
        backend.close(handle)


def test_walk_abandonment_closes_the_current_handle(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree)
    try:
        walker = backend.walk(handle, "tree", follow=False)
        handles = [next(walker).handle, next(walker).handle]
        close = getattr(walker, "close", None)
        assert close is not None
        close()
        for held in handles:
            with pytest.raises(OSError):
                backend.fstat(held)
    finally:
        backend.close(handle)


def test_hardlink_pair_is_collected(tree: Path, backend: WindowsBackend) -> None:
    make(tree, {"tree/one.txt": "x"})
    os.link(tree / "tree" / "one.txt", tree / "tree" / "two.txt")
    with run([tree / "tree"], tree)[0] as c:
        assert names(c) == [
            "tree/a.txt",
            "tree/one.txt",
            "tree/sub/b.txt",
            "tree/two.txt",
        ]


def test_read_is_binary_and_exact(tree: Path, backend: WindowsBackend) -> None:
    """Reads return the bytes as stored: no CRLF translation, exact length."""
    path = tree / "tree" / "crlf.bin"
    path.write_bytes(b"a\r\nb\r\n")
    handle = backend.open_root(tree / "tree")
    try:
        fd = backend.open_leaf_at(handle, "crlf.bin", follow=False)
        try:
            # A shorter request is honoured exactly, which is what read_chunks
            # relies on to cap itself at size + 1.
            assert backend.read(fd, 3) == b"a\r\n"
            assert backend.read(fd, 64) == b"b\r\n"
            assert backend.read(fd, 64) == b""
        finally:
            backend.close(fd)
    finally:
        backend.close(handle)


def test_growth_during_read_is_refused_on_windows(tree: Path) -> None:
    """The size refusal also runs on Windows, not only in the POSIX suite."""
    c, _ = run([tree / "tree"], tree)
    with c:
        entry = next(e for e in c.entries if e.arcname == "tree/a.txt")
        received: list[bytes] = []

        def update(chunk: bytes) -> None:
            received.append(chunk)
            if len(received) == 1:
                with open(tree / "tree" / "a.txt", "ab") as fh:
                    fh.write(b"x")

        with pytest.raises(WriteError, match="file size changed"):
            for _chunk in read_chunks(c, entry, update):
                pass
    assert received == [b"a"]


def test_shrink_during_read_is_refused_on_windows(tree: Path) -> None:
    """A file truncated mid-read stops short of its collected size."""
    big = tree / "tree" / "big.bin"
    big.write_bytes(os.urandom(200_000))
    c, _ = run([tree / "tree"], tree)
    with c:
        entry = next(e for e in c.entries if e.arcname == "tree/big.bin")
        received = 0

        def update(chunk: bytes) -> None:
            nonlocal received
            first = received == 0
            received += len(chunk)
            if first:
                with open(big, "r+b") as fh:
                    fh.truncate(10)

        with pytest.raises(WriteError, match="file size changed"):
            for _chunk in read_chunks(c, entry, update):
                pass
    assert received == 65536  # exactly the first chunk


def _handle_count() -> int:
    """OS handles held by this process; a leaked CRT fd keeps one open."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GetProcessHandleCount.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    count = wintypes.DWORD()
    assert kernel32.GetProcessHandleCount(kernel32.GetCurrentProcess(), ctypes.byref(count))
    return count.value


def test_open_source_reads_every_entry(tree: Path) -> None:
    # Big enough for several chunks, plus the zero-byte edge.
    (tree / "tree" / "big.bin").write_bytes(os.urandom(200_000))
    (tree / "tree" / "zero.txt").write_bytes(b"")
    c, _ = run([tree / "tree"], tree)
    with c:
        files = [e for e in c.entries if not e.is_dir]
        assert {e.arcname for e in files} == {
            "tree/a.txt",
            "tree/big.bin",
            "tree/sub/b.txt",
            "tree/zero.txt",
        }
        for entry in files:
            chunks: list[bytes] = []
            for _chunk in read_chunks(c, entry, chunks.append):
                pass
            assert b"".join(chunks) == tree.joinpath(*entry.relparts).read_bytes()
            assert sum(len(chunk) for chunk in chunks) == entry.size


def test_same_size_rewrite_is_refused(tree: Path) -> None:
    c, _ = run([tree / "tree"], tree)
    with c:
        entry = next(e for e in c.entries if e.arcname == "tree/a.txt")
        path = tree / "tree" / "a.txt"
        before = c.backend.stat_path(path).mtime
        assert entry.source_mtime == before
        path.write_bytes(b"b")  # same length as b"a"
        os.utime(path, (before + 2, before + 2))
        with pytest.raises(WriteError, match="file modification time changed"):
            for _chunk in read_chunks(c, entry, lambda _chunk: None):
                pass


def test_source_swapped_for_junction_is_refused(tree: Path) -> None:
    c, _ = run([tree / "tree"], tree)
    with c:
        entry = next(e for e in c.entries if e.arcname == "tree/a.txt")
        (tree / "tree" / "a.txt").unlink()
        junction(tree / "tree" / "a.txt", tree / "tree" / "sub")
        # Either the leaf open refuses the junction or the identity check does.
        with pytest.raises(WriteError, match="changed since it was collected"):
            for _chunk in read_chunks(c, entry, lambda _chunk: None):
                pass


def test_source_parent_swapped_is_refused(tree: Path) -> None:
    c, _ = run([tree / "tree"], tree)
    with c:
        entry = next(e for e in c.entries if e.arcname == "tree/sub/b.txt")
        (tree / "tree" / "sub").rename(tree / "old-sub")
        (tree / "tree" / "sub").mkdir()
        (tree / "tree" / "sub" / "b.txt").write_text("b")
        with pytest.raises(WriteError, match="^[^:]+: a folder above it changed"):
            for _chunk in read_chunks(c, entry, lambda _chunk: None):
                pass


def test_directory_as_source_is_refused(tree: Path) -> None:
    (tree / "tree" / "empty").mkdir()
    c, _ = run([tree / "tree"], tree)
    with c:
        entry = next(e for e in c.entries if e.is_dir)
        # A directory cannot be opened as a leaf at all (FILE_NON_DIRECTORY_FILE),
        # so the refusal is the generic open-failure one.
        with pytest.raises(WriteError, match="the file or a folder above it changed"):
            for _chunk in read_chunks(c, entry, lambda _chunk: None):
                pass


def test_failed_source_opens_leak_no_handles(tree: Path) -> None:
    c, _ = run([tree / "tree"], tree)
    with c:
        # The parent opens fine and the identity check then refuses; that is the
        # path that opens a handle and must close it.
        entry = next(e for e in c.entries if e.arcname == "tree/sub/b.txt")
        (tree / "tree" / "sub").rename(tree / "old-sub")
        (tree / "tree" / "sub").mkdir()
        (tree / "tree" / "sub" / "b.txt").write_text("b")
        for _ in range(2):  # warm up lazy imports and caches
            with pytest.raises(WriteError):
                for _chunk in read_chunks(c, entry, lambda _chunk: None):
                    pass
        before = _handle_count()
        for _ in range(20):
            with pytest.raises(WriteError, match="a folder above it changed"):
                for _chunk in read_chunks(c, entry, lambda _chunk: None):
                    pass
        after = _handle_count()
    assert after - before <= 1


def test_options_reject_follow_on_windows(tmp_path: Path) -> None:
    from zipseal.errors import UsageError

    with pytest.raises(UsageError):
        Options(paths=[tmp_path], output=tmp_path / "b.zip", follow_symlinks=True)
    Options(paths=[tmp_path], output=tmp_path / "b.zip")  # default is fine


def _symlink(link: Path, target: Path, *, to_dir: bool) -> None:
    link.symlink_to(target, target_is_directory=to_dir)


def test_dot_entries_are_filtered(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree)
    try:
        walker = backend.walk(handle, "tree", follow=False)
        first = next(walker)
        assert "." not in first.dirnames
        assert ".." not in first.dirnames
        assert "." not in first.filenames
        assert ".." not in first.filenames
        assert "sub" in first.dirnames
        assert "a.txt" in first.filenames
        close = getattr(walker, "close", None)
        assert close is not None
        close()
    finally:
        backend.close(handle)


def test_dirnames_pruning_skips_children(tree: Path, backend: WindowsBackend) -> None:
    handle = backend.open_root(tree)
    try:
        walker = backend.walk(handle, "tree", follow=False)
        first = next(walker)
        pruned = [name for name in first.dirnames if name != "sub"]
        first.dirnames[:] = pruned
        walked: list[str] = []
        for entry in walker:
            walked.append("/".join(entry.relparts))
        close = getattr(walker, "close", None)
        if close is not None:
            close()
        assert walked == [] or "tree/sub" not in walked
        assert not any(parts[1] == "sub" for parts in walked)
    finally:
        backend.close(handle)
