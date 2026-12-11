"""Windows handle, identity and reparse probe (Slice 1 of the Windows port).

Run only by `.github/workflows/windows-spike.yml`; the default test run
deselects the `windows_spike` marker. Every test answers one question the
backend plan depends on:

- can a directory handle be held and a child opened relative to it, or does
  that need `NtCreateFile` with `OBJECT_ATTRIBUTES.RootDirectory`;
- does `GetFileInformationByHandle` identity match `os.stat().st_dev`/`st_ino`;
- how do symlinks and junctions look through `FILE_FLAG_OPEN_REPARSE_POINT`;
- do `msvcrt.open_osfhandle` handles support `os.read`/`os.lseek`/`os.write`/
  `os.fsync`, and does `os.set_blocking` work;
- what do `O_EXCL`, `os.link` and `MoveFileEx` raise on a collision.

These are findings, not product assertions: a failure here records a Windows
behaviour, so most tests print the result instead of asserting a value.
"""

# The Windows-only names below are defined under a sys.platform guard and are
# only reached when the marker runs on a Windows runner.
# pyright: reportPossiblyUnboundVariable=false

import ctypes
import os
import stat
import subprocess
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
    FILE_READ_ATTRIBUTES = 0x0080
    SYNCHRONIZE = 0x00100000
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    FILE_SHARE_DELETE = 0x00000004
    OPEN_EXISTING = 3
    CREATE_NEW = 1
    FILE_ATTRIBUTE_NORMAL = 0x00000080
    FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    FILE_OPEN = 1
    FILE_OPEN_REPARSE_POINT = 0x00200000
    OBJ_CASE_INSENSITIVE = 0x00000040
    MOVEFILE_REPLACE_EXISTING = 0x00000001
    IO_REPARSE_TAG_SYMLINK = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
    IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)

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
    kernel32.GetFileAttributesW.restype = wintypes.DWORD
    kernel32.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetFileInformationByHandle.restype = wintypes.BOOL
    kernel32.GetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(BY_HANDLE_FILE_INFORMATION),
    ]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.MoveFileExW.restype = wintypes.BOOL
    kernel32.MoveFileExW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
    ]
    ntdll.NtCreateFile.restype = wintypes.LONG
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

    def _create_file(
        path: Path,
        access: int,
        disposition: int,
        flags: int = 0,
    ) -> int:
        handle = kernel32.CreateFileW(
            str(path),
            access,
            FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            None,
            disposition,
            flags
            | (FILE_ATTRIBUTE_NORMAL if disposition == CREATE_NEW else FILE_FLAG_BACKUP_SEMANTICS),
            None,
        )
        if handle in (None, INVALID_HANDLE_VALUE):
            raise ctypes.WinError(ctypes.get_last_error())
        return handle

    def _open_dir(path: Path) -> int:
        return _create_file(
            path,
            FILE_READ_ATTRIBUTES | SYNCHRONIZE,
            OPEN_EXISTING,
            FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT,
        )

    def _open_child(parent: int, name: str) -> tuple[int, int]:
        encoded = name.encode("utf-16-le")
        buffer = ctypes.create_unicode_buffer(name)
        unicode_name = UNICODE_STRING(
            len(encoded), len(encoded) + 2, ctypes.cast(buffer, wintypes.LPWSTR)
        )
        attributes = OBJECT_ATTRIBUTES(
            ctypes.sizeof(OBJECT_ATTRIBUTES),
            parent,
            ctypes.pointer(unicode_name),
            OBJ_CASE_INSENSITIVE,
            None,
            None,
        )
        status_block = IO_STATUS_BLOCK()
        handle = wintypes.HANDLE()
        status = ntdll.NtCreateFile(
            ctypes.byref(handle),
            FILE_READ_ATTRIBUTES | SYNCHRONIZE,
            ctypes.byref(attributes),
            ctypes.byref(status_block),
            None,
            0,
            FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            FILE_OPEN,
            FILE_OPEN_REPARSE_POINT,
            None,
            0,
        )
        return status, (handle.value or 0)

    def _identity(handle: int) -> tuple[int, int]:
        info = BY_HANDLE_FILE_INFORMATION()
        if not kernel32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        index = (info.nFileIndexHigh << 32) | info.nFileIndexLow
        return info.dwVolumeSerialNumber, index

    def _move(source: Path, target: Path, *, replace: bool) -> None:
        flags = MOVEFILE_REPLACE_EXISTING if replace else 0
        if not kernel32.MoveFileExW(str(source), str(target), flags):
            raise ctypes.WinError(ctypes.get_last_error())


def _requires_windows() -> None:
    if sys.platform != "win32":  # pragma: no cover - the marker skips first
        pytest.skip("Windows only")


def test_directory_handle_and_relative_child(tmp_path: Path) -> None:
    """Hold a directory handle, then open a child relative to it."""
    _requires_windows()
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "a.txt").write_text("x")
    parent = _open_dir(tmp_path / "dir")
    try:
        status, child = _open_child(parent, "a.txt")
        print(f"NtCreateFile relative status: {status:#010x}")
        assert status == 0, "NtCreateFile with RootDirectory failed; see status above"
        assert child
        os.close(msvcrt.open_osfhandle(child, os.O_RDONLY))
    finally:
        kernel32.CloseHandle(parent)


def test_identity_components(tmp_path: Path) -> None:
    """Handle identity vs os.stat: st_ino is the file index, st_dev is not the serial."""
    _requires_windows()
    path = tmp_path / "a.txt"
    path.write_text("x")
    st = path.stat()
    handle = _create_file(path, FILE_READ_ATTRIBUTES, OPEN_EXISTING)
    try:
        serial, index = _identity(handle)
    finally:
        kernel32.CloseHandle(handle)
    print(
        f"identity: serial={serial:#010x} index={index:#018x} "
        f"st_dev={st.st_dev:#018x} st_ino={st.st_ino:#018x} "
        f"st_dev_low32={st.st_dev & 0xFFFFFFFF:#010x}"
    )
    assert index == st.st_ino


def test_reparse_open_flag(tmp_path: Path) -> None:
    """Symlink and junction: attributes, reparse tag and the open flag."""
    _requires_windows()
    target = tmp_path / "target"
    target.mkdir()
    (target / "a.txt").write_text("x")
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")

    attributes = kernel32.GetFileAttributesW(str(link))
    print(f"symlink attributes: {attributes:#010x}")
    assert attributes != 0xFFFFFFFF, "GetFileAttributesW failed"
    assert attributes & FILE_ATTRIBUTE_REPARSE_POINT
    tag = os.lstat(link).st_reparse_tag
    print(f"symlink reparse tag: {tag:#010x}")
    assert tag == IO_REPARSE_TAG_SYMLINK

    followed = _create_file(link, FILE_READ_ATTRIBUTES, OPEN_EXISTING)
    direct = _create_file(
        link,
        FILE_READ_ATTRIBUTES,
        OPEN_EXISTING,
        FILE_FLAG_OPEN_REPARSE_POINT,
    )
    try:
        print(f"followed identity: {_identity(followed)}")
        print(f"reparse identity: {_identity(direct)}")
        assert _identity(followed) != _identity(direct)
    finally:
        kernel32.CloseHandle(followed)
        kernel32.CloseHandle(direct)


def test_junction_reparse_tag(tmp_path: Path) -> None:
    """Junctions may be creatable without the symlink privilege."""
    _requires_windows()
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "junction"
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.skip(f"mklink /J failed: {result.stdout}{result.stderr}")
    attributes = kernel32.GetFileAttributesW(str(link))
    print(f"junction attributes: {attributes:#010x}")
    assert attributes != 0xFFFFFFFF, "GetFileAttributesW failed"
    assert attributes & FILE_ATTRIBUTE_REPARSE_POINT
    tag = os.lstat(link).st_reparse_tag
    print(f"junction reparse tag: {tag:#010x}")
    assert tag == IO_REPARSE_TAG_MOUNT_POINT


def test_osfhandle_io(tmp_path: Path) -> None:
    """msvcrt.open_osfhandle, then read/lseek/write/fsync and a pread emulation."""
    _requires_windows()
    path = tmp_path / "a.txt"
    binary = getattr(os, "O_BINARY", 0)
    handle = _create_file(path, GENERIC_WRITE, CREATE_NEW)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_WRONLY | binary)
    except BaseException:
        kernel32.CloseHandle(handle)
        raise
    try:
        os.write(fd, b"hello")
        os.write(fd, memoryview(b"!"))
        os.fsync(fd)
    finally:
        os.close(fd)
    assert path.read_bytes() == b"hello!"

    handle = _create_file(path, GENERIC_READ, OPEN_EXISTING)
    fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | binary)
    try:
        assert os.read(fd, 6) == b"hello!"
        os.lseek(fd, 0, os.SEEK_SET)
        assert os.read(fd, 6) == b"hello!"
        os.lseek(fd, 1, os.SEEK_SET)
        print(f"pread emulation at 1: {os.read(fd, 3)!r}")
    finally:
        os.close(fd)
    print(f"O_BINARY={binary:#x}")


def test_set_blocking(tmp_path: Path) -> None:
    """Record whether os.set_blocking works on a Windows file descriptor."""
    _requires_windows()
    path = tmp_path / "a.txt"
    path.write_text("x")
    fd = os.open(path, os.O_RDONLY)
    try:
        try:
            os.set_blocking(fd, False)
            os.set_blocking(fd, True)
            print("set_blocking: supported")
        except (AttributeError, OSError) as exc:
            print(f"set_blocking: unsupported ({exc!r})")
    finally:
        os.close(fd)


def test_exclusive_create_and_link(tmp_path: Path) -> None:
    """O_EXCL and os.link collision errors."""
    _requires_windows()
    path = tmp_path / "a.txt"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with pytest.raises(FileExistsError):
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

    link = tmp_path / "b.txt"
    os.link(path, link)
    with pytest.raises(FileExistsError):
        os.link(path, link)
    print("O_EXCL and os.link raise FileExistsError")


def test_movefile_existing_error(tmp_path: Path) -> None:
    """MoveFileEx without REPLACE_EXISTING, and the error class it raises."""
    _requires_windows()
    source = tmp_path / "a.txt"
    target = tmp_path / "b.txt"
    source.write_text("a")
    target.write_text("b")
    try:
        _move(source, target, replace=False)
    except OSError as exc:
        print(f"no-replace error: {exc!r} winerror={getattr(exc, 'winerror', None)}")
        assert isinstance(exc, FileExistsError)
        assert getattr(exc, "winerror", None) == 183
    else:  # pragma: no cover - Windows always refuses here
        raise AssertionError("MoveFileEx without REPLACE_EXISTING overwrote the target")
    assert target.read_text() == "b"
    _move(source, target, replace=True)
    assert target.read_text() == "a"
