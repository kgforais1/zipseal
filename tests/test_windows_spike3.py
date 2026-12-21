"""Windows native probe, slice 4 of the port (output, verify, publication).

Extends the slice 1-3 probes with the questions the output path still needs:
a protected owner-only DACL at creation and its readback, delete-through-handle,
the shapes `open_for_verify` must reject, path operations on long output paths,
byte I/O on one shared fd, and Defender-style sharing violations.

Run only by `.github/workflows/windows-spike.yml`; the default run deselects
the `windows_spike` marker. Findings are recorded in
`dev-docs/plans/2026-11-21-windows-core-port.md`.
"""

# The Windows-only names below are defined under a sys.platform guard and
# are only reached when the marker runs on a Windows runner.
# pyright: reportPossiblyUnboundVariable=false

import ctypes
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.windows_spike,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows only"),
]

if sys.platform == "win32":
    from ctypes import wintypes

    from zipseal._winapi import (
        FILE_ATTRIBUTE_TAG_INFORMATION as FILE_ATTRIBUTE_TAG_INFORMATION_,
    )
    from zipseal._winapi import (
        IO_STATUS_BLOCK,
        STATUS_SUCCESS,
        kernel32,
        ntdll,
    )

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    NS = chr(92)
    GENERIC_WRITE = 0x40000000
    GENERIC_READ = 0x80000000
    DELETE = 0x00010000
    SYNCHRONIZE = 0x00100000
    READ_CONTROL = 0x00020000
    FILE_ALL_ACCESS = 0x001F01FF
    CREATE_NEW = 1
    OPEN_EXISTING = 3
    FILE_ATTRIBUTE_NORMAL = 0x00000080
    FILE_ATTRIBUTE_DIRECTORY = 0x00000010
    FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    FILE_SHARE_DELETE = 0x00000004
    FULL_SHARE = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
    TOKEN_QUERY = 0x0008
    TokenUser = 1
    DACL_SECURITY_INFORMATION = 0x00000004
    OWNER_SECURITY_INFORMATION = 0x00000001
    SE_FILE_OBJECT = 1
    SE_DACL_PROTECTED = 0x1000
    ERROR_SUCCESS = 0
    ERROR_ALREADY_EXISTS = 183
    ERROR_SHARING_VIOLATION = 32
    FileDispositionInfo = 4
    INFO_TAG = 35
    FILE_NON_DIRECTORY_FILE = 0x00000040
    FILE_OPEN_REPARSE_POINT = 0x00200000

    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.InitializeSecurityDescriptor.restype = wintypes.BOOL
    advapi32.InitializeSecurityDescriptor.argtypes = [wintypes.LPVOID, wintypes.DWORD]
    advapi32.SetSecurityDescriptorDacl.restype = wintypes.BOOL
    advapi32.SetSecurityDescriptorDacl.argtypes = [
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.LPVOID,
        wintypes.BOOL,
    ]
    advapi32.SetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi32.SetSecurityDescriptorControl.argtypes = [
        wintypes.LPVOID,
        wintypes.WORD,
        wintypes.WORD,
    ]
    advapi32.InitializeAcl.restype = wintypes.BOOL
    advapi32.InitializeAcl.argtypes = [wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD]
    advapi32.AddAccessAllowedAceEx.restype = wintypes.BOOL
    advapi32.AddAccessAllowedAceEx.argtypes = [
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
    ]
    advapi32.GetSecurityInfo.restype = wintypes.DWORD
    advapi32.GetSecurityInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.LPVOID),
    ]
    advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi32.GetSecurityDescriptorControl.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
    advapi32.GetSecurityDescriptorDacl.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.BOOL),
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.BOOL),
    ]
    advapi32.GetAce.restype = wintypes.BOOL
    advapi32.GetAce.argtypes = [
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
    ]
    advapi32.GetAclInformation.restype = wintypes.BOOL
    advapi32.GetAclInformation.argtypes = [
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.c_int,
    ]
    advapi32.GetLengthSid.restype = wintypes.DWORD
    advapi32.GetLengthSid.argtypes = [wintypes.LPVOID]
    advapi32.EqualSid.restype = wintypes.BOOL
    advapi32.EqualSid.argtypes = [wintypes.LPVOID, wintypes.LPVOID]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.LocalFree.restype = wintypes.HANDLE
    kernel32.LocalFree.argtypes = [wintypes.HANDLE]
    kernel32.DeleteFileW.restype = wintypes.BOOL
    kernel32.DeleteFileW.argtypes = [wintypes.LPCWSTR]
    kernel32.SetFileInformationByHandle.restype = wintypes.BOOL
    kernel32.SetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]

    class ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("AceCount", wintypes.DWORD),
            ("AclBytesInUse", wintypes.DWORD),
            ("AclBytesFree", wintypes.DWORD),
        ]

    class ACCESS_ALLOWED_ACE(ctypes.Structure):
        _fields_ = [
            ("Header", wintypes.DWORD),
            ("Mask", wintypes.DWORD),
            ("SidStart", wintypes.DWORD),
        ]

    class FILE_DISPOSITION_INFO(ctypes.Structure):
        _fields_ = [("DeleteFile", wintypes.BOOLEAN)]

    SECURITY_DESCRIPTOR_REVISION = 1
    ACL_REVISION = 2
    SD_BUFFER = 128
    ACL_BUFFER = 512

    def _user_sid() -> tuple[ctypes.Array, ctypes.c_void_p]:
        """The SID and the buffer it points into; keep both alive together."""
        token = wintypes.HANDLE()
        assert advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)
        )
        try:
            needed = wintypes.DWORD()
            advapi32.GetTokenInformation(token, TokenUser, None, 0, ctypes.byref(needed))
            buffer = ctypes.create_string_buffer(needed.value)
            assert advapi32.GetTokenInformation(
                token, TokenUser, buffer, needed.value, ctypes.byref(needed)
            )
            # TOKEN_USER starts with SID_AND_ATTRIBUTES { PSID Sid; DWORD Attr; }
            return buffer, ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        finally:
            kernel32.CloseHandle(token)

    def _owner_only_sd(sid: ctypes.c_void_p) -> tuple[ctypes.Array, ctypes.Array]:
        sd = ctypes.create_string_buffer(SD_BUFFER)
        acl = ctypes.create_string_buffer(ACL_BUFFER)
        sd_ptr = ctypes.cast(sd, wintypes.LPVOID)
        acl_ptr = ctypes.cast(acl, wintypes.LPVOID)
        assert advapi32.InitializeSecurityDescriptor(sd_ptr, SECURITY_DESCRIPTOR_REVISION)
        assert advapi32.InitializeAcl(acl_ptr, ACL_BUFFER, ACL_REVISION)
        assert advapi32.AddAccessAllowedAceEx(acl_ptr, ACL_REVISION, 0, FILE_ALL_ACCESS, sid)
        assert advapi32.SetSecurityDescriptorDacl(sd_ptr, True, acl_ptr, False)
        assert advapi32.SetSecurityDescriptorControl(sd_ptr, SE_DACL_PROTECTED, SE_DACL_PROTECTED)
        # The buffers are returned so the caller keeps them alive with the SD.
        return sd, acl

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", wintypes.LPVOID),
            ("bInheritHandle", wintypes.BOOL),
        ]

    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(SECURITY_ATTRIBUTES),
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]

    def _create_with_sd(path: Path, sd: ctypes.Array) -> int:
        sa = SECURITY_ATTRIBUTES(
            ctypes.sizeof(SECURITY_ATTRIBUTES),
            ctypes.cast(sd, wintypes.LPVOID),
            False,
        )
        handle = kernel32.CreateFileW(
            str(path),
            GENERIC_WRITE | DELETE | SYNCHRONIZE | READ_CONTROL,
            0,
            ctypes.byref(sa),
            CREATE_NEW,
            FILE_ATTRIBUTE_NORMAL,
            None,
        )
        if handle in (None, INVALID_HANDLE_VALUE):
            raise ctypes.WinError(ctypes.get_last_error())
        return handle

    def _read_dacl(handle: int, sid: ctypes.c_void_p) -> tuple[int, int, int, int]:
        """(control, ace count, first ACE mask, whether its SID is ours)."""
        owner = wintypes.LPVOID()
        dacl = wintypes.LPVOID()
        sd = wintypes.LPVOID()
        result = advapi32.GetSecurityInfo(
            handle,
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            ctypes.byref(owner),
            None,
            ctypes.byref(dacl),
            None,
            ctypes.byref(sd),
        )
        assert result == ERROR_SUCCESS, result
        try:
            assert advapi32.EqualSid(owner, sid), "the owner is not the process user"
            control = wintypes.WORD()
            revision = wintypes.DWORD()
            assert advapi32.GetSecurityDescriptorControl(
                sd, ctypes.byref(control), ctypes.byref(revision)
            )
            present = wintypes.BOOL()
            defaulted = wintypes.BOOL()
            the_dacl = wintypes.LPVOID()
            assert advapi32.GetSecurityDescriptorDacl(
                sd, ctypes.byref(present), ctypes.byref(the_dacl), ctypes.byref(defaulted)
            )
            assert present.value and not defaulted.value
            info = ACL_SIZE_INFORMATION()
            assert advapi32.GetAclInformation(the_dacl, ctypes.byref(info), ctypes.sizeof(info), 2)
            ace = wintypes.LPVOID()
            assert advapi32.GetAce(the_dacl, 0, ctypes.byref(ace))
            allowed = ctypes.cast(ace, ctypes.POINTER(ACCESS_ALLOWED_ACE)).contents
            sid_ptr = ctypes.byref(allowed, ACCESS_ALLOWED_ACE.SidStart.offset)
            ours = bool(advapi32.EqualSid(sid_ptr, sid))
            # The ACE header packs the ACE type in the low byte and flags above.
            flags = (allowed.Header >> 8) & 0x1F
            assert flags == 0, f"ACE flags {flags:#x}"
            return control.value, info.AceCount, allowed.Mask, ours
        finally:
            kernel32.LocalFree(sd)


def _requires_windows() -> None:
    if sys.platform != "win32":  # pragma: no cover - the marker skips first
        pytest.skip("Windows only")


def test_protected_owner_only_dacl(tmp_path: Path) -> None:
    """A DACL passed at creation is protected, has one ACE and is owner-only."""
    _requires_windows()
    _sid_buffer, sid = _user_sid()
    sd, _acl = _owner_only_sd(sid)
    path = tmp_path / "out.bin"
    handle = _create_with_sd(path, sd)
    try:
        control, count, mask, ours = _read_dacl(handle, sid)
        print(f"control={control:#06x} aces={count} mask={mask:#010x} ours={ours}")
        assert control & SE_DACL_PROTECTED
        assert count == 1
        assert mask == FILE_ALL_ACCESS
        assert ours
    finally:
        kernel32.CloseHandle(handle)


def test_delete_through_handle(tmp_path: Path) -> None:
    """FILE_DISPOSITION_INFO deletes with no sharing, so the handle is enough."""
    _requires_windows()
    _sid_buffer, sid = _user_sid()
    sd, _acl = _owner_only_sd(sid)
    handle = _create_with_sd(tmp_path / "gone.bin", sd)
    disposition = FILE_DISPOSITION_INFO(True)
    assert kernel32.SetFileInformationByHandle(
        handle,
        FileDispositionInfo,
        ctypes.byref(disposition),
        ctypes.sizeof(disposition),
    )
    kernel32.CloseHandle(handle)
    assert not (tmp_path / "gone.bin").exists()


def test_verify_open_shapes(tmp_path: Path) -> None:
    """FILE_NON_DIRECTORY_FILE + OPEN_REPARSE_POINT, then a tag check."""
    _requires_windows()
    path = tmp_path / "a.txt"
    path.write_text("x")
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink needs privilege: {exc}")

    def attempt(name: Path) -> tuple[int, int]:
        handle = kernel32.CreateFileW(
            str(name),
            GENERIC_READ,
            FULL_SHARE,
            None,
            OPEN_EXISTING,
            FILE_NON_DIRECTORY_FILE | FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        if handle in (None, INVALID_HANDLE_VALUE):
            return ctypes.get_last_error(), 0
        try:
            tag = FILE_ATTRIBUTE_TAG_INFORMATION_()
            iosb = IO_STATUS_BLOCK()
            status = ntdll.NtQueryInformationFile(
                handle,
                ctypes.byref(iosb),
                ctypes.byref(tag),
                ctypes.sizeof(tag),
                INFO_TAG,
            )
            assert status == STATUS_SUCCESS
            return 0, tag.ReparseTag
        finally:
            kernel32.CloseHandle(handle)

    junction = tmp_path / "junction"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(target)],
        check=True,
        capture_output=True,
    )

    def rejected(name: Path) -> bool:
        error, tag = attempt(name)
        # Either the open fails (a directory) or it succeeds on a link, whose
        # tag must then be non-zero: the backend rejects both.
        return error != 0 or tag != 0

    print("regular:", attempt(path))
    print("dir:", attempt(target))
    print("dir symlink:", attempt(link))
    print("junction:", attempt(junction))
    error, tag = attempt(path)
    assert error == 0 and tag == 0
    assert rejected(target)
    assert rejected(link)
    assert rejected(junction)


def test_path_operations_on_a_long_output(tmp_path: Path) -> None:
    r"""link, rename, listdir and unlink work under the \\?\ prefix."""
    _requires_windows()
    deep = tmp_path
    for i in range(16):
        deep = deep / f"part-{i:02d}-with-padding"
        deep.mkdir()
    long_dir = NS + NS + "?" + NS + str(deep)
    assert len(long_dir) > 260, len(long_dir)

    temp = long_dir + NS + "b-volume01.zip.temp"
    final = long_dir + NS + "b-volume01.zip"
    moved = long_dir + NS + "moved.zip"
    with open(temp, "w", encoding="utf-8") as fh:
        fh.write("x")
    os.link(temp, final)
    assert os.path.lexists(final)
    os.rename(final, moved)
    assert "moved.zip" in os.listdir(long_dir)
    os.unlink(temp)

    # A read-only file cannot be unlinked until the attribute is cleared.
    os.chmod(moved, 0o444)
    with pytest.raises(PermissionError):
        os.unlink(moved)
    os.chmod(moved, 0o644)
    os.unlink(moved)
    assert not os.path.lexists(moved)

    # MoveFileExW replaces only when asked.
    first = long_dir + NS + "first.txt"
    second = long_dir + NS + "second.txt"
    for name in (first, second):
        with open(name, "w", encoding="utf-8") as fh:
            fh.write(name)
    assert not kernel32.MoveFileExW(first, second, 0)
    assert kernel32.MoveFileExW(first, second, 1)  # MOVEFILE_REPLACE_EXISTING
    os.unlink(second)


def test_one_fd_shared_between_sequential_and_pread(tmp_path: Path) -> None:
    """The pread emulation restores the position the sequential reader needs."""
    _requires_windows()
    path = tmp_path / "a.bin"
    path.write_bytes(b"0123456789")
    fd = os.open(path, os.O_RDONLY | os.O_BINARY)
    try:
        assert os.read(fd, 4) == b"0123"
        position = os.lseek(fd, 0, os.SEEK_CUR)
        os.lseek(fd, 6, os.SEEK_SET)
        assert os.read(fd, 2) == b"67"
        os.lseek(fd, position, os.SEEK_SET)
        assert os.read(fd, 2) == b"45"
    finally:
        os.close(fd)


def test_sharing_violation_is_retryable(tmp_path: Path) -> None:
    """A held name gives winerror 32, which clears when the holder closes."""
    _requires_windows()
    path = tmp_path / "held.txt"
    path.write_text("x")
    holder = kernel32.CreateFileW(
        str(path),
        GENERIC_READ,
        0,  # no sharing
        None,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    assert holder not in (None, INVALID_HANDLE_VALUE)
    try:
        assert not kernel32.DeleteFileW(str(path))
        assert ctypes.get_last_error() == ERROR_SHARING_VIOLATION
    finally:
        kernel32.CloseHandle(holder)
    assert kernel32.DeleteFileW(str(path))
