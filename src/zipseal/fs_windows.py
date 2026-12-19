"""Windows filesystem backend for the collection path (Windows port, slice 2).

Collection and walking only. Everything the later slices own —
`open_for_verify`, `create_exclusive`, the byte I/O, `listdir`, `link`,
`rename`, `unlink` — raises `NotImplementedError` naming its slice, so the
Windows backend never half-works. Every number here was settled by the spikes
in `tests/test_windows_spike.py` and `tests/test_windows_spike2.py`; the
findings live in
[the plan](../../dev-docs/plans/2026-11-21-windows-core-port.md).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from zipseal.fs import Handle, Stat, Walk

if sys.platform != "win32":  # pragma: no cover - only imported on Windows
    raise ImportError("zipseal.fs_windows runs on Windows only")

# The Windows-only names below are defined after this guard, so nothing above
# it depends on them and collection stays clean on other platforms.
# pyright: reportPossiblyUnboundVariable=false

import ctypes
import errno
import msvcrt
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")

# `CreateFileW` returns the unsigned 64-bit value of -1, not -1 itself.
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

STATUS_SUCCESS = 0
STATUS_BUFFER_OVERFLOW = 0x80000005
STATUS_NO_MORE_FILES = 0x80000006

FILE_READ_ATTRIBUTES = 0x0080
FILE_WRITE_ATTRIBUTES = 0x0100
SYNCHRONIZE = 0x00100000
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_LIST_DIRECTORY = 0x00000001
OPEN_EXISTING = 3
FILE_CREATE = 2
FILE_ATTRIBUTE_NORMAL = 0x00000080
FILE_ATTRIBUTE_DIRECTORY = 0x00000010
FILE_ATTRIBUTE_READONLY = 0x00000001
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
FILE_ATTRIBUTE_DEVICE = 0x00000040
FILE_ATTRIBUTE_VIRTUAL = 0x00010000
REPARSE_OPTION = FILE_FLAG_OPEN_REPARSE_POINT
SPECIAL_ATTRS = FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DEVICE | FILE_ATTRIBUTE_VIRTUAL
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
FILE_DIRECTORY_FILE = 0x00000001
FILE_NON_DIRECTORY_FILE = 0x00000040
FILE_SYNCHRONOUS_IO_NONALERT = 0x00000020
FILE_OPEN_FOR_BACKUP_INTENT = 0x00004000
FILE_OPEN = 1
INFO_DIRECTORY = 1
INFO_BASIC = 4
INFO_TAG = 35
OBJ_CASE_INSENSITIVE = 0x00000040

FULL_SHARE = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
DIR_ACCESS = FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES | SYNCHRONIZE
ATTR_ACCESS = FILE_READ_ATTRIBUTES | SYNCHRONIZE
LEAF_ACCESS = GENERIC_READ | FILE_READ_ATTRIBUTES | SYNCHRONIZE
DIR_OPTIONS = FILE_DIRECTORY_FILE | FILE_SYNCHRONOUS_IO_NONALERT
LEAF_OPTIONS = FILE_NON_DIRECTORY_FILE | FILE_SYNCHRONOUS_IO_NONALERT
ANY_OPTIONS = FILE_OPEN_FOR_BACKUP_INTENT | FILE_SYNCHRONOUS_IO_NONALERT
UNIX_EPOCH = 116444736000000000
BUFFER = 4096
BUFFER_CAP = 1 << 22

# DOS error codes the shared code branches on, as errno values.
_ERRNO = {
    2: errno.ENOENT,  # ERROR_FILE_NOT_FOUND
    3: errno.ENOENT,  # ERROR_PATH_NOT_FOUND
    5: errno.EACCES,  # ERROR_ACCESS_DENIED
    32: errno.EACCES,  # ERROR_SHARING_VIOLATION
    80: errno.EEXIST,  # ERROR_FILE_EXISTS
    123: errno.EINVAL,  # ERROR_INVALID_NAME
    183: errno.EEXIST,  # ERROR_ALREADY_EXISTS
    206: errno.ENAMETOOLONG,  # ERROR_FILENAME_EXCED_RANGE
    267: errno.ENOTDIR,  # ERROR_DIRECTORY
}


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


class FILE_DIRECTORY_INFORMATION_(ctypes.Structure):
    """Ends at `FileNameLength`; `FileName` follows as text of that length."""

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


NAME_OFFSET = ctypes.sizeof(FILE_DIRECTORY_INFORMATION_)


class FILE_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("CreationTime", ctypes.c_longlong),
        ("LastAccessTime", ctypes.c_longlong),
        ("LastWriteTime", ctypes.c_longlong),
        ("ChangeTime", ctypes.c_longlong),
        ("FileAttributes", wintypes.ULONG),
    ]


class FILE_ATTRIBUTE_TAG_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("FileAttributes", wintypes.ULONG),
        ("ReparseTag", wintypes.ULONG),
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
kernel32.GetFileInformationByHandle.restype = wintypes.BOOL
kernel32.GetFileInformationByHandle.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(BY_HANDLE_FILE_INFORMATION),
]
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


NS = chr(92)  # a single backslash, for the Win32 path prefix
NT_PREFIX = NS + NS + "?" + NS
UNC_PREFIX = NS + NS + "?" + NS + "UNC" + NS


def _prefixed(path: Path) -> str:
    r"""Return the path in the Win32 `\\?\` (or `\\?\UNC\`) namespace.

    The prefix applies to absolute paths only, so a relative path is made
    absolute against the working directory first.
    """
    text = str(path)
    if text.startswith(NT_PREFIX):
        return text
    if text.startswith(NS + NS):
        return UNC_PREFIX + text[2:]
    if not path.is_absolute():
        path = Path(os.path.abspath(path))
    return NT_PREFIX + str(path)


def _raise(code: int, path: Path | None) -> OSError:
    """Turn a Win32 code into the errno-carrying OSError shared code expects.

    `OSError(errno, ...)` returns the right subclass for the errno (for
    example `FileNotFoundError` for ENOENT), which is the contract the shared
    code branches on.
    """
    number = _ERRNO.get(code, errno.EIO)
    filename = str(path) if path is not None else None
    return OSError(number, os.strerror(number), filename, code)


def _ntstatus_to_oserror(status: int, path: Path | None) -> OSError:
    code = ntdll.RtlNtStatusToDosError(status)
    return _raise(code, path)


def _create_file(path: Path, access: int, flags: int, share: int = FULL_SHARE) -> int:
    handle = kernel32.CreateFileW(_prefixed(path), access, share, None, OPEN_EXISTING, flags, None)
    if handle in (None, INVALID_HANDLE_VALUE):
        raise _raise(ctypes.get_last_error(), path)
    return handle


def _nt_open(parent: Handle, name: str, access: int, options: int, *, binary: bool) -> int:
    """Open `name` under the directory handle `parent`, case-insensitively.

    `parent` is a CRT fd, so it becomes an NT handle here; the caller keeps
    owning and closing the fd.
    """
    parent_handle = msvcrt.get_osfhandle(parent)
    encoded = name.encode("utf-16-le")
    buffer = ctypes.create_unicode_buffer(name)
    unicode_name = UNICODE_STRING(
        len(encoded), len(encoded) + 2, ctypes.cast(buffer, wintypes.LPWSTR)
    )
    attributes = OBJECT_ATTRIBUTES(
        ctypes.sizeof(OBJECT_ATTRIBUTES),
        wintypes.HANDLE(parent_handle),
        ctypes.pointer(unicode_name),
        OBJ_CASE_INSENSITIVE,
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
        FILE_OPEN,
        options,
        None,
        0,
    )
    if status != STATUS_SUCCESS:
        raise _ntstatus_to_oserror(status, None)
    raw = handle.value
    if raw is None:
        raise OSError(errno.EIO, "zipseal: the handle was not returned")
    return _wrap(raw, binary=binary)


def _wrap(raw: int, *, binary: bool) -> Handle:
    """Wrap a Win32 handle in a CRT fd; close the raw handle if that fails."""
    flags = os.O_RDONLY
    if binary:
        flags |= os.O_BINARY
    try:
        return msvcrt.open_osfhandle(raw, flags)
    except BaseException:
        kernel32.CloseHandle(raw)
        raise


def _tag(handle: int) -> FILE_ATTRIBUTE_TAG_INFORMATION:
    record = FILE_ATTRIBUTE_TAG_INFORMATION()
    iosb = IO_STATUS_BLOCK()
    status = ntdll.NtQueryInformationFile(
        handle,
        ctypes.byref(iosb),
        ctypes.byref(record),
        ctypes.sizeof(record),
        INFO_TAG,
    )
    if status != STATUS_SUCCESS:
        raise _ntstatus_to_oserror(status, None)
    return record


def _basic(handle: int) -> FILE_BASIC_INFORMATION:
    record = FILE_BASIC_INFORMATION()
    iosb = IO_STATUS_BLOCK()
    status = ntdll.NtQueryInformationFile(
        handle,
        ctypes.byref(iosb),
        ctypes.byref(record),
        ctypes.sizeof(record),
        INFO_BASIC,
    )
    if status != STATUS_SUCCESS:
        raise _ntstatus_to_oserror(status, None)
    return record


def _stat_of(fd: Handle) -> Stat:
    """Identity, kind, mode, size and mtime, all from the handle."""
    handle = msvcrt.get_osfhandle(fd)
    info = BY_HANDLE_FILE_INFORMATION()
    if not kernel32.GetFileInformationByHandle(handle, ctypes.byref(info)):
        raise _raise(ctypes.get_last_error(), None)
    if info.dwVolumeSerialNumber == 0:
        raise OSError(errno.EIO, "zipseal: a zero volume serial cannot identify files")
    tag = _tag(handle)
    basic = _basic(handle)
    index = (info.nFileIndexHigh << 32) | info.nFileIndexLow
    reparse = tag.ReparseTag != 0
    if reparse:
        kind = "link"
    elif tag.FileAttributes & FILE_ATTRIBUTE_DIRECTORY:
        kind = "dir"
    elif tag.FileAttributes & SPECIAL_ATTRS:
        kind = "other"
    else:
        kind = "file"
    readonly = bool(tag.FileAttributes & FILE_ATTRIBUTE_READONLY)
    if kind == "dir":
        mode = 0o755
    elif readonly:
        mode = 0o444
    else:
        mode = 0o644
    return Stat(
        identity=(info.dwVolumeSerialNumber, index),
        kind=kind,
        is_reparse=reparse,
        mode=mode,
        size=(info.nFileSizeHigh << 32) | info.nFileSizeLow,
        mtime=(basic.LastWriteTime - UNIX_EPOCH) / 10_000_000,
    )


def _enumerate(fd: Handle) -> tuple[list[str], list[str]]:
    """Names of one directory, split into dirs and files, without `.`/`..`."""
    handle = msvcrt.get_osfhandle(fd)
    dirnames: list[str] = []
    filenames: list[str] = []
    size = BUFFER
    restart = True
    while True:
        buffer = ctypes.create_string_buffer(size)
        iosb = IO_STATUS_BLOCK()
        status = ntdll.NtQueryDirectoryFile(
            handle,
            None,
            None,
            None,
            ctypes.byref(iosb),
            ctypes.cast(buffer, ctypes.c_void_p),
            size,
            INFO_DIRECTORY,
            False,
            None,
            restart,
        )
        restart = False
        if status == STATUS_NO_MORE_FILES:
            return dirnames, filenames
        if status == STATUS_BUFFER_OVERFLOW:
            for name, attrs in _entries_in(buffer, iosb.Information):
                if name not in (".", ".."):
                    _split(name, attrs, dirnames, filenames)
            size *= 2
            if size > BUFFER_CAP:
                raise OSError(errno.ENAMETOOLONG, "zipseal: a name is too long to list")
            continue
        if status != STATUS_SUCCESS:
            raise _ntstatus_to_oserror(status, None)
        for name, attrs in _entries_in(buffer, iosb.Information):
            if name not in (".", ".."):
                _split(name, attrs, dirnames, filenames)


def _entries_in(buffer: ctypes.Array, written: int) -> Iterator[tuple[str, int]]:
    """Yield whole entries inside what was actually written."""
    offset = 0
    while offset + NAME_OFFSET <= written:
        entry = ctypes.cast(
            ctypes.byref(buffer, offset), ctypes.POINTER(FILE_DIRECTORY_INFORMATION_)
        ).contents
        end = offset + NAME_OFFSET + entry.FileNameLength
        if end > written:
            return
        name = ctypes.wstring_at(
            ctypes.addressof(buffer) + offset + NAME_OFFSET,
            entry.FileNameLength // 2,
        )
        yield name, entry.FileAttributes
        if entry.NextEntryOffset == 0:
            return
        offset += entry.NextEntryOffset


def _split(name: str, attrs: int, dirnames: list[str], filenames: list[str]) -> None:
    # A reparse point is never descended into; the caller stats it and warns.
    if attrs & FILE_ATTRIBUTE_DIRECTORY and not attrs & FILE_ATTRIBUTE_REPARSE_POINT:
        dirnames.append(name)
    else:
        filenames.append(name)


@dataclass
class _Frame:
    """One directory frame of the walk: its parts, its handle, and its names.

    `names` is the live list the caller prunes in place, exactly as `os.fwalk`
    passes it on; the pending children are read from it only when the walk
    resumes, so a pruned name is never descended into.
    """

    parts: tuple[str, ...]
    handle: Handle
    names: list[str]
    descended: set[str] = field(default_factory=set)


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
        frames: list[_Frame] = [_Frame((top,), top_fd, [])]
        current: Handle | None = None
        try:
            dirnames, filenames = _enumerate(top_fd)
            frames[0].names = dirnames
            yield Walk((top,), dirnames, filenames, top_fd)
            while frames:
                frame = frames[-1]
                descended = False
                for name in reversed(frame.names):
                    if name in frame.descended:
                        continue
                    try:
                        child = self.open_dir_at(frame.handle, name, follow=follow)
                    except OSError:
                        # A directory this run cannot list is skipped, not
                        # fatal: os.fwalk does the same with onerror=None.
                        frame.descended.add(name)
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
                    frame.descended.add(name)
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
