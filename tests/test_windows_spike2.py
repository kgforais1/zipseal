"""Windows native probe, slice 2 of the port (collection and walking).

Extends spike 1 (`tests/test_windows_spike.py`) with what the collection path
still needs. Run only by `.github/workflows/windows-spike.yml`; the default
run deselects the `windows_spike` marker. Findings are recorded in
`dev-docs/plans/2026-11-21-windows-core-port.md`.
"""

# The Windows-only names below are defined under a sys.platform guard and
# are only reached when the marker runs on a Windows runner.
# pyright: reportPossiblyUnboundVariable=false

from __future__ import annotations

import ctypes
import os
import stat
import sys
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.windows_spike,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows only"),
]

if sys.platform == "win32":
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")

    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    FILE_LIST_DIRECTORY = 0x00000001
    FILE_READ_ATTRIBUTES = 0x0080
    FILE_WRITE_ATTRIBUTES = 0x0100
    SYNCHRONIZE = 0x00100000
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    OPEN_EXISTING = 3
    FILE_CREATE = 2
    FILE_ATTRIBUTE_NORMAL = 0x00000080
    FILE_ATTRIBUTE_DIRECTORY = 0x00000010
    FILE_ATTRIBUTE_READONLY = 0x00000001
    FILE_ATTRIBUTE_ARCHIVE = 0x00000020
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    FILE_SHARE_DELETE = 0x00000004
    FILE_DIRECTORY_INFORMATION = 1
    FILE_OPEN = 1
    FILE_DIRECTORY_FILE = 0x00000001
    FILE_SYNCHRONOUS_IO_NONALERT = 0x00000020
    FILE_OPEN_FOR_BACKUP_INTENT = 0x00004000
    FILE_BASIC_INFORMATION = 4
    FILE_ATTRIBUTE_TAG_INFORMATION = 35
    STATUS_SUCCESS = 0
    STATUS_BUFFER_OVERFLOW = 0x80000005
    STATUS_NO_MORE_FILES = 0x80000006
    STATUS_OBJECT_NAME_NOT_FOUND = 0xC0000034
    STATUS_OBJECT_NAME_COLLISION = 0xC0000035
    STATUS_OBJECT_PATH_NOT_FOUND = 0xC000003A
    STATUS_PENDING = 0x00000103

    class UNICODE_STRING(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.USHORT),
            ("MaximumLength", wintypes.USHORT),
            ("Buffer", wintypes.LPWSTR),
        ]

    class OBJECT_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.ULONG),
            ("RootDirectory", wintypes.HANDLE),
            ("ObjectName", ctypes.POINTER(UNICODE_STRING)),
            ("Attributes", wintypes.ULONG),
            ("SecurityDescriptor", wintypes.LPVOID),
            ("SecurityQualityOfService", wintypes.LPVOID),
        ]

    class IO_STATUS_BLOCK(ctypes.Structure):
        class _Value(ctypes.Union):
            _fields_ = [
                ("Status", wintypes.LONG),
                ("Pointer", wintypes.LPVOID),
            ]

        _anonymous_ = ("value",)
        _fields_ = [
            ("value", _Value),
            ("Information", ctypes.c_size_t),
        ]

    class BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", wintypes.DWORD),
            ("ftCreationTime", wintypes.FILETIME),
            ("ftLastAccessTime", wintypes.FILETIME),
            ("ftLastWriteTime", wintypes.FILETIME),
            ("dwVolumeSerialNumber", wintypes.DWORD),
            ("nFileSizeHigh", wintypes.DWORD),
            ("nFileSizeLow", wintypes.DWORD),
            ("nNumberOfLinks", wintypes.DWORD),
            ("nFileIndexHigh", wintypes.DWORD),
            ("nFileIndexLow", wintypes.DWORD),
        ]

    class FILE_BASIC_INFORMATION_(ctypes.Structure):
        _fields_ = [
            ("CreationTime", ctypes.c_longlong),
            ("LastAccessTime", ctypes.c_longlong),
            ("LastWriteTime", ctypes.c_longlong),
            ("ChangeTime", ctypes.c_longlong),
            ("FileAttributes", wintypes.ULONG),
        ]

    class FILE_ATTRIBUTE_TAG_INFORMATION_(ctypes.Structure):
        _fields_ = [
            ("FileAttributes", wintypes.ULONG),
            ("ReparseTag", wintypes.ULONG),
        ]

    class FILE_DIRECTORY_INFORMATION_(ctypes.Structure):
        """Only the fixed part; FileName is variable length at the end."""

        _fields_ = [
            ("NextEntryOffset", wintypes.ULONG),
            ("FileIndex", wintypes.ULONG),
            ("CreationTime", ctypes.c_longlong),
            ("LastAccessTime", ctypes.c_longlong),
            ("LastWriteTime", ctypes.c_longlong),
            ("ChangeTime", ctypes.c_longlong),
            ("EndOfFile", ctypes.c_longlong),
            ("AllocationSize", ctypes.c_longlong),
            ("FileAttributes", wintypes.ULONG),
            ("FileNameLength", wintypes.ULONG),
        ]

    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    ntdll.NtQueryDirectoryFile.restype = wintypes.ULONG
    ntdll.NtQueryDirectoryFile.argtypes = [
        wintypes.HANDLE,
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.LPVOID,
        ctypes.POINTER(IO_STATUS_BLOCK),
        ctypes.c_void_p,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.BOOLEAN,
        ctypes.c_void_p,
        wintypes.BOOLEAN,
    ]
    ntdll.NtQueryInformationFile.restype = wintypes.ULONG
    ntdll.NtQueryInformationFile.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(IO_STATUS_BLOCK),
        ctypes.c_void_p,
        wintypes.ULONG,
        wintypes.ULONG,
    ]
    ntdll.RtlNtStatusToDosError.restype = wintypes.ULONG
    ntdll.RtlNtStatusToDosError.argtypes = [wintypes.ULONG]
    ntdll.NtCreateFile.restype = wintypes.ULONG
    ntdll.NtCreateFile.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.ULONG,
        ctypes.POINTER(OBJECT_ATTRIBUTES),
        ctypes.POINTER(IO_STATUS_BLOCK),
        ctypes.POINTER(ctypes.c_longlong),
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.LPVOID,
        wintypes.ULONG,
    ]

    DIR_ACCESS = FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES | SYNCHRONIZE
    FULL_SHARE = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
    # FileName follows the fixed part as `FileNameLength` bytes of text.
    NAME_OFFSET = ctypes.sizeof(FILE_DIRECTORY_INFORMATION_)

    def _open(
        path: Path,
        access: int,
        disposition: int,
        flags: int = 0,
        share: int = FULL_SHARE,
    ) -> int:
        handle = kernel32.CreateFileW(str(path), access, share, None, disposition, flags, None)
        if handle in (None, INVALID_HANDLE_VALUE):
            raise ctypes.WinError(ctypes.get_last_error())
        return handle

    def _open_dir(path: Path) -> int:
        return _open(
            path,
            DIR_ACCESS,
            OPEN_EXISTING,
            FILE_FLAG_BACKUP_SEMANTICS,
        )

    def _nt_open(
        parent: int,
        name: str,
        access: int,
        disposition: int,
        options: int,
    ) -> tuple[int, int]:
        encoded = name.encode("utf-16-le")
        buffer = ctypes.create_unicode_buffer(name)
        unicode_name = UNICODE_STRING(
            len(encoded), len(encoded) + 2, ctypes.cast(buffer, wintypes.LPWSTR)
        )
        attributes = OBJECT_ATTRIBUTES(
            ctypes.sizeof(OBJECT_ATTRIBUTES),
            parent,
            ctypes.pointer(unicode_name),
            0x40,  # OBJ_CASE_INSENSITIVE
            None,
            None,
        )
        iosb = IO_STATUS_BLOCK()
        handle = wintypes.HANDLE()
        status = ntdll.NtCreateFile(
            ctypes.byref(handle),
            access,
            ctypes.byref(attributes),
            ctypes.byref(iosb),
            None,
            0,
            FULL_SHARE,
            disposition,
            options,
            None,
            0,
        )
        return status, (handle.value or 0)

    def _nt_create(parent: int, name: str, access: int, disposition: int) -> tuple[int, int]:
        encoded = name.encode("utf-16-le")
        buffer = ctypes.create_unicode_buffer(name)
        unicode_name = UNICODE_STRING(
            len(encoded), len(encoded) + 2, ctypes.cast(buffer, wintypes.LPWSTR)
        )
        attributes = OBJECT_ATTRIBUTES(
            ctypes.sizeof(OBJECT_ATTRIBUTES),
            parent,
            ctypes.pointer(unicode_name),
            0x40,  # OBJ_CASE_INSENSITIVE
            None,
            None,
        )
        iosb = IO_STATUS_BLOCK()
        handle = wintypes.HANDLE()
        status = ntdll.NtCreateFile(
            ctypes.byref(handle),
            access,
            ctypes.byref(attributes),
            ctypes.byref(iosb),
            None,
            0,
            FULL_SHARE,
            disposition,
            0,
            None,
            0,
        )
        return status, (handle.value or 0)

    def _query_directory(
        handle: int,
        buffer: ctypes.Array,
        size: int,
        single: bool,
        restart: bool,
    ) -> tuple[int, int]:
        """Return (status, bytes written); bytes written is 0 on overflow."""
        iosb = IO_STATUS_BLOCK()
        status = ntdll.NtQueryDirectoryFile(
            handle,
            None,
            None,
            None,
            ctypes.byref(iosb),
            ctypes.cast(buffer, ctypes.c_void_p),
            size,
            FILE_DIRECTORY_INFORMATION,
            single,
            None,
            restart,
        )
        return status, iosb.Information

    def _entries(buffer: ctypes.Array, size: int) -> list[tuple[str, int]]:
        """Walk one buffer's entries, following NextEntryOffset to zero."""
        found: list[tuple[str, int]] = []
        offset = 0
        while offset + NAME_OFFSET <= size:
            entry = ctypes.cast(
                ctypes.byref(buffer, offset), ctypes.POINTER(FILE_DIRECTORY_INFORMATION_)
            ).contents
            if offset + NAME_OFFSET + entry.FileNameLength > size:
                break
            name = ctypes.wstring_at(
                ctypes.addressof(buffer) + offset + NAME_OFFSET,
                entry.FileNameLength // 2,
            )
            found.append((name, entry.FileAttributes))
            if entry.NextEntryOffset == 0:
                return found
            offset += entry.NextEntryOffset
        raise AssertionError("buffer entries are not terminated")

    def _complete_entries(buffer: ctypes.Array, written: int) -> list[tuple[str, int]]:
        """Only the whole entries inside an overflowed buffer's written bytes."""
        found: list[tuple[str, int]] = []
        offset = 0
        while offset + NAME_OFFSET <= written:
            entry = ctypes.cast(
                ctypes.byref(buffer, offset), ctypes.POINTER(FILE_DIRECTORY_INFORMATION_)
            ).contents
            end = offset + NAME_OFFSET + entry.FileNameLength
            if end > written:
                return found  # a partial entry; the rest comes later
            found.append(
                (
                    ctypes.wstring_at(
                        ctypes.addressof(buffer) + offset + NAME_OFFSET,
                        entry.FileNameLength // 2,
                    ),
                    entry.FileAttributes,
                )
            )
            if entry.NextEntryOffset == 0:
                return found
            offset += entry.NextEntryOffset
        return found


def _requires_windows() -> None:
    if sys.platform != "win32":  # pragma: no cover - the marker skips first
        pytest.skip("Windows only")


def test_directory_handle_is_a_crt_fd_but_not_readable(tmp_path: Path) -> None:
    """Directory opens wrap to a CRT fd; reads on them fail, as expected."""
    _requires_windows()
    (tmp_path / "dir").mkdir()
    handle = _open_dir(tmp_path / "dir")
    fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    try:
        with pytest.raises(OSError):
            os.read(fd, 8)
        # Seeking a directory fd succeeds on this build; only reads fail.
        os.lseek(fd, 0, os.SEEK_SET)
    finally:
        os.close(fd)


def test_query_directory_full_buffer(tmp_path: Path) -> None:
    """One big buffer enumerates names and attributes; dot entries come back."""
    _requires_windows()
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "a.txt").write_text("x")
    (tmp_path / "dir" / "sub").mkdir()
    handle = _open_dir(tmp_path / "dir")
    try:
        size = 4096
        buffer = ctypes.create_string_buffer(size)
        seen: list[tuple[str, int]] = []
        restart = True
        while True:
            status, _written = _query_directory(handle, buffer, size, False, restart)
            restart = False
            if status == STATUS_NO_MORE_FILES:
                break
            assert status == STATUS_SUCCESS, f"NtQueryDirectoryFile {status:#010x}"
            seen.extend(_entries(buffer, size))
        names = {name for name, _ in seen}
        # NtQueryDirectoryFile returns "." and ".."; the backend filters them.
        assert {".", ".."} <= names
        assert names - {".", ".."} == {"a.txt", "sub"}
        attrs = dict(seen)
        assert attrs["sub"] & FILE_ATTRIBUTE_DIRECTORY
        assert not attrs["a.txt"] & FILE_ATTRIBUTE_DIRECTORY
    finally:
        kernel32.CloseHandle(handle)


def test_query_directory_single_entry_paging(tmp_path: Path) -> None:
    """Single-entry mode pages a directory without buffering it all."""
    _requires_windows()
    (tmp_path / "dir").mkdir()
    for i in range(20):
        (tmp_path / "dir" / f"f{i:02d}.txt").write_text("x")
    handle = _open_dir(tmp_path / "dir")
    try:
        size = 512
        buffer = ctypes.create_string_buffer(size)
        seen: list[str] = []
        restart = True
        while True:
            status, _written = _query_directory(handle, buffer, size, True, restart)
            restart = False
            if status == STATUS_NO_MORE_FILES:
                break
            assert status == STATUS_SUCCESS, f"NtQueryDirectoryFile {status:#010x}"
            seen.extend(name for name, _ in _entries(buffer, size))
        real = [name for name in seen if name not in (".", "..")]
        assert sorted(real) == [f"f{i:02d}.txt" for i in range(20)]
        assert "." in seen and ".." in seen
    finally:
        kernel32.CloseHandle(handle)


def test_query_directory_buffer_paging(tmp_path: Path) -> None:
    """Paging: partial lists, and keeping complete entries across an overflow.

    A buffer that fills ends the list with `NextEntryOffset == 0` and returns
    `STATUS_SUCCESS`, so the walk keeps calling until `STATUS_NO_MORE_FILES`.
    When a name does not fit, the call returns `STATUS_BUFFER_OVERFLOW` with
    whatever entries did fit; those are kept and the walk grows the buffer
    rather than restarting, which would repeat them.
    """
    _requires_windows()
    (tmp_path / "dir").mkdir()
    for i in range(6):
        (tmp_path / "dir" / f"s{i}.txt").write_text("x")
    # A component over 255 characters is a filesystem error, so stay under it.
    long_name = "long-" + "y" * 240 + ".txt"
    (tmp_path / "dir" / long_name).write_text("x")
    handle = _open_dir(tmp_path / "dir")
    try:
        size = 128
        seen: list[str] = []
        restart = True
        overflows = 0
        kept_from_overflow = 0
        paged = 0
        for _ in range(40):
            buffer = ctypes.create_string_buffer(size)
            status, written = _query_directory(handle, buffer, size, False, restart)
            restart = False
            if status == STATUS_NO_MORE_FILES:
                break
            paged += 1
            if status == STATUS_BUFFER_OVERFLOW:
                overflows += 1
                kept = _complete_entries(buffer, written)
                kept_from_overflow += len(kept)
                seen.extend(name for name, _ in kept)
                size *= 8
                continue
            assert status == STATUS_SUCCESS, f"NtQueryDirectoryFile {status:#010x}"
            seen.extend(name for name, _ in _entries(buffer, size))
        else:
            raise AssertionError("enumeration never finished")
        expected = {long_name} | {f"s{i}.txt" for i in range(6)}
        # Dot entries are filtered by the caller; a paged enumeration can
        # consume both of them while returning only one.
        real = [name for name in seen if name not in (".", "..")]
        assert set(real) == expected
        assert "." in seen or ".." in seen
        assert overflows >= 1, "the long name never overflowed the buffer"
        assert paged >= 2, "one call was enough; paging was never exercised"
        # This build returns nothing usable on overflow; the walk grows. If a
        # different build returns complete entries, they are kept instead.
        assert kept_from_overflow == 0, "this build returned entries on overflow"
    finally:
        kernel32.CloseHandle(handle)


def _tag(handle: int) -> FILE_ATTRIBUTE_TAG_INFORMATION_:
    """FileAttributeTagInformation: attributes plus the reparse tag."""
    record = FILE_ATTRIBUTE_TAG_INFORMATION_()
    iosb = IO_STATUS_BLOCK()
    status = ntdll.NtQueryInformationFile(
        handle,
        ctypes.byref(iosb),
        ctypes.byref(record),
        ctypes.sizeof(record),
        FILE_ATTRIBUTE_TAG_INFORMATION,
    )
    assert status == STATUS_SUCCESS, f"NtQueryInformationFile {status:#010x}"
    return record


def _basic(handle: int) -> FILE_BASIC_INFORMATION_:
    """FileBasicInformation: times and attributes."""
    record = FILE_BASIC_INFORMATION_()
    iosb = IO_STATUS_BLOCK()
    status = ntdll.NtQueryInformationFile(
        handle,
        ctypes.byref(iosb),
        ctypes.byref(record),
        ctypes.sizeof(record),
        FILE_BASIC_INFORMATION,
    )
    assert status == STATUS_SUCCESS, f"NtQueryInformationFile {status:#010x}"
    return record


def test_attribute_tag_and_basic_information(tmp_path: Path) -> None:
    """Tags and times come from the handle, without a path lookup."""
    _requires_windows()
    path = tmp_path / "a.txt"
    path.write_text("x")
    handle = _open(path, FILE_READ_ATTRIBUTES | SYNCHRONIZE, OPEN_EXISTING)
    try:
        tag = _tag(handle)
        assert tag.FileAttributes & FILE_ATTRIBUTE_ARCHIVE
        assert tag.ReparseTag == 0
        basic = _basic(handle)
        unix_seconds = (basic.LastWriteTime - 116444736000000000) / 10000000
        assert abs(unix_seconds - path.stat().st_mtime) < 2
    finally:
        kernel32.CloseHandle(handle)


def test_relative_directory_open_options(tmp_path: Path) -> None:
    """Which CreateOptions open a directory relative to its parent handle.

    `stat_at` has to open children whose type it does not know, so one option
    has to work for both. Results are recorded and the winning option is
    asserted after the run.
    """
    _requires_windows()
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "sub").mkdir()
    (tmp_path / "dir" / "a.txt").write_text("x")
    parent = _open_dir(tmp_path / "dir")
    options_rows = [
        ("none", 0),
        ("directory_file", FILE_DIRECTORY_FILE),
        ("backup_intent", FILE_OPEN_FOR_BACKUP_INTENT),
        ("directory_and_sync", FILE_DIRECTORY_FILE | FILE_SYNCHRONOUS_IO_NONALERT),
        ("backup_and_sync", FILE_OPEN_FOR_BACKUP_INTENT | FILE_SYNCHRONOUS_IO_NONALERT),
        ("directory_and_backup", FILE_DIRECTORY_FILE | FILE_OPEN_FOR_BACKUP_INTENT),
    ]
    worked: list[str] = []
    try:
        for label, options in options_rows:
            status, handle = _nt_open(
                parent,
                "sub",
                FILE_READ_ATTRIBUTES | SYNCHRONIZE,
                FILE_OPEN,
                options,
            )
            print(f"directory open {label}: {status:#010x}")
            if status == STATUS_SUCCESS:
                kernel32.CloseHandle(handle)
                worked.append(label)
            assert status != STATUS_PENDING, f"{label} would need an event"
        # The same option must also open a file child.
        for label, options in options_rows:
            if label not in worked:
                continue
            status, handle = _nt_open(
                parent, "a.txt", FILE_READ_ATTRIBUTES | SYNCHRONIZE, FILE_OPEN, options
            )
            print(f"file open {label}: {status:#010x}")
            if status == STATUS_SUCCESS:
                kernel32.CloseHandle(handle)
            else:
                worked.remove(label)
        assert worked, "no CreateOptions combination opened a directory"
        # And the surviving options must open the directory for listing.
        enumerable: list[str] = []
        for label in worked:
            options = dict(options_rows)[label]
            status, handle = _nt_open(parent, "sub", DIR_ACCESS, FILE_OPEN, options)
            if status != STATUS_SUCCESS:
                print(f"{label} cannot open for listing: {status:#010x}")
                continue
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
            try:
                size = 4096
                buffer = ctypes.create_string_buffer(size)
                status, _written = _query_directory(fd, buffer, size, False, True)
                names = [name for name, _ in _entries(buffer, size)]
            finally:
                os.close(fd)
            print(f"{label} enumerated: {sorted(n for n in names if n not in ('.', '..'))}")
            if names:
                enumerable.append(label)
        assert enumerable, "no option both opens either type and can list"
        print(f"usable options: {enumerable}")
    finally:
        kernel32.CloseHandle(parent)


def test_relative_create_and_collision(tmp_path: Path) -> None:
    """NtCreateFile relative opens create, and a collision maps to 183."""
    _requires_windows()
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "a.txt").write_text("x")
    root = _open_dir(tmp_path / "dir")
    try:
        status, handle = _nt_create(root, "a.txt", GENERIC_WRITE, FILE_CREATE)
        assert status == STATUS_OBJECT_NAME_COLLISION, f"{status:#010x}"
        assert ntdll.RtlNtStatusToDosError(status) == 183
        if handle:
            kernel32.CloseHandle(handle)
        status, handle = _nt_create(
            root, "new.txt", GENERIC_WRITE | FILE_WRITE_ATTRIBUTES, FILE_CREATE
        )
        assert status == STATUS_SUCCESS, f"{status:#010x}"
        kernel32.CloseHandle(handle)
        assert (tmp_path / "dir" / "new.txt").exists()
    finally:
        kernel32.CloseHandle(root)


def test_rtlntstatustodoserror_mapping() -> None:
    """The statuses the collector branches on map to the stdlib subclasses."""
    _requires_windows()
    assert ntdll.RtlNtStatusToDosError(STATUS_OBJECT_NAME_NOT_FOUND) == 2
    assert ntdll.RtlNtStatusToDosError(STATUS_OBJECT_NAME_COLLISION) == 183
    assert ntdll.RtlNtStatusToDosError(STATUS_OBJECT_PATH_NOT_FOUND) == 3


def test_long_path_with_prefix(tmp_path: Path) -> None:
    """A path over MAX_PATH opens with the \\? prefix and non-ASCII names too."""
    _requires_windows()
    deep = tmp_path / "dir"
    deep.mkdir()
    parts = [f"p{i:03d}" for i in range(20)]
    for part in parts:
        deep = deep / part
        deep.mkdir()
    long_name = "uni-日本語-" + "y" * 180 + ".txt"
    target = deep / long_name
    plain = str(target)
    if len(plain) < 240:
        pytest.skip(f"the temp path is only {len(plain)} characters; no prefix needed")
    prefixed = "\\\\?\\" + plain
    assert len(prefixed) > 260
    handle = kernel32.CreateFileW(
        prefixed,
        GENERIC_WRITE,
        0,
        None,
        2,  # CREATE_NEW
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle in (None, INVALID_HANDLE_VALUE):
        error = ctypes.get_last_error()
        if error == 3:
            pytest.skip(f"long path refused: {error}")
        raise ctypes.WinError(error)
    kernel32.CloseHandle(handle)
    assert target.exists()


def test_unc_path_with_prefix() -> None:
    r"""The \?\UNC\ prefix opens a share path, when one is configured."""
    _requires_windows()
    share = os.environ.get("ZIPSEAL_UNC_SHARE")
    if not share:
        pytest.skip("no UNC share configured (set ZIPSEAL_UNC_SHARE)")
    inside = Path(share) / "zipseal-spike.txt"
    if inside.exists():
        inside.unlink()
    prefixed = "\\\\?\\UNC\\" + str(inside).removeprefix("\\")
    handle = kernel32.CreateFileW(
        prefixed,
        GENERIC_WRITE,
        0,
        None,
        2,  # CREATE_NEW
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle in (None, INVALID_HANDLE_VALUE):
        raise ctypes.WinError(ctypes.get_last_error())
    kernel32.CloseHandle(handle)
    try:
        assert inside.exists()
    finally:
        if inside.exists():
            inside.unlink()


def test_reparse_tag_for_a_symlink(tmp_path: Path) -> None:
    """Tag by handle matches os.lstat's st_reparse_tag when symlinks are allowed."""
    _requires_windows()
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")
    handle = _open(
        link,
        DIR_ACCESS,
        OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
    )
    try:
        record = _tag(handle)
        assert record.FileAttributes & 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
        assert record.ReparseTag == os.lstat(link).st_reparse_tag
    finally:
        kernel32.CloseHandle(handle)


def test_readonly_attribute_maps_to_the_mode_bits(tmp_path: Path) -> None:
    """FILE_ATTRIBUTE_READONLY is the input for the mode mapping."""
    _requires_windows()
    path = tmp_path / "ro.txt"
    path.write_text("x")
    os.chmod(path, stat.S_IREAD)
    handle = _open(path, FILE_READ_ATTRIBUTES | SYNCHRONIZE, OPEN_EXISTING)
    try:
        record = _tag(handle)
        assert bool(record.FileAttributes & FILE_ATTRIBUTE_READONLY)
    finally:
        kernel32.CloseHandle(handle)
