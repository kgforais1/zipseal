"""Windows filesystem backend (Windows port, slices 2-4).

Collection, walking, source reads and the output path (exclusive creation with
a protected owner-only DACL, verification reopen, publication). The native
declarations live in `_winapi.py` and `_winapi_security.py`; every number there
was settled by the spikes, and the findings live in
[the plan](../../dev-docs/plans/2026-11-21-windows-core-port.md).
"""

from __future__ import annotations

import ctypes
import errno
import os
import sys
from collections.abc import Iterator
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from zipseal._winapi import (
    ANY_OPTIONS,
    ATTR_ACCESS,
    CREATE_NEW,
    DIR_ACCESS,
    DIR_OPTIONS,
    FILE_ATTRIBUTE_DIRECTORY,
    FILE_ATTRIBUTE_NORMAL,
    FILE_DISPOSITION_INFO,
    FILE_FLAG_BACKUP_SEMANTICS,
    FILE_FLAG_OPEN_REPARSE_POINT,
    GENERIC_WRITE,
    LEAF_ACCESS,
    LEAF_OPTIONS,
    MOVEFILE_REPLACE_EXISTING,
    REPARSE_OPTION,
    SYNCHRONIZE,
    _create_file,
    _enumerate,
    _nt_open,
    _stat_of,
    _tag,
    _with_sharing_retry,
    _wrap,
    kernel32,
)
from zipseal._winapi_security import (
    ACCESS_ALLOWED_ACE,
    ACL_REVISION,
    ACL_SIZE_INFORMATION,
    DACL_SECURITY_INFORMATION,
    DELETE,
    ERROR_SUCCESS,
    FILE_ALL_ACCESS,
    READ_CONTROL,
    SE_DACL_PROTECTED,
    SE_FILE_OBJECT,
    SECURITY_ATTRIBUTES,
    SECURITY_DESCRIPTOR_REVISION,
    advapi32,
)
from zipseal.fs import Handle, Stat, Walk

# pyright: reportPossiblyUnboundVariable=false
if sys.platform == "win32":  # pragma: no cover - off Windows the import above fails first
    import msvcrt

SD_BUFFER = 128
ACL_BUFFER = 512


def _user_sid() -> tuple[ctypes.Array, ctypes.c_void_p]:
    """The process user's SID and the buffer it lives in; keep both alive."""
    token = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        needed = ctypes.c_ulong()
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        buffer = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token, 1, buffer, needed.value, ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        # TOKEN_USER starts with SID_AND_ATTRIBUTES { PSID Sid; DWORD Attr; }.
        return buffer, ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
    finally:
        kernel32.CloseHandle(token)


def _owner_only_sd(sid: ctypes.c_void_p) -> tuple[ctypes.Array, ctypes.Array]:
    """A protected DACL with one ACE: the user gets FILE_ALL_ACCESS."""
    sd = ctypes.create_string_buffer(SD_BUFFER)
    acl = ctypes.create_string_buffer(ACL_BUFFER)
    sd_ptr = ctypes.cast(sd, ctypes.c_void_p)
    acl_ptr = ctypes.cast(acl, ctypes.c_void_p)
    if not advapi32.InitializeSecurityDescriptor(sd_ptr, SECURITY_DESCRIPTOR_REVISION):
        raise ctypes.WinError(ctypes.get_last_error())
    if not advapi32.InitializeAcl(acl_ptr, ACL_BUFFER, ACL_REVISION):
        raise ctypes.WinError(ctypes.get_last_error())
    if not advapi32.AddAccessAllowedAceEx(acl_ptr, ACL_REVISION, 0, FILE_ALL_ACCESS, sid):
        raise ctypes.WinError(ctypes.get_last_error())
    if not advapi32.SetSecurityDescriptorDacl(sd_ptr, True, acl_ptr, False):
        raise ctypes.WinError(ctypes.get_last_error())
    if not advapi32.SetSecurityDescriptorControl(sd_ptr, SE_DACL_PROTECTED, SE_DACL_PROTECTED):
        raise ctypes.WinError(ctypes.get_last_error())
    # The SD points into the ACL, so both buffers go back to the caller.
    return sd, acl


def _check_dacl(handle: int, sid: ctypes.c_void_p) -> None:
    """Read the DACL back; refuse anything but the protected owner-only one."""
    dacl = ctypes.c_void_p()
    sd = ctypes.c_void_p()
    result = advapi32.GetSecurityInfo(
        handle,
        SE_FILE_OBJECT,
        DACL_SECURITY_INFORMATION,
        None,
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(sd),
    )
    if result != ERROR_SUCCESS:
        raise OSError(errno.EACCES, f"zipseal: cannot read the output DACL ({result})")
    try:
        control = ctypes.c_ushort()
        revision = ctypes.c_ulong()
        if not advapi32.GetSecurityDescriptorControl(
            sd, ctypes.byref(control), ctypes.byref(revision)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        present = wintypes.BOOL()
        defaulted = wintypes.BOOL()
        the_dacl = ctypes.c_void_p()
        if not advapi32.GetSecurityDescriptorDacl(
            sd,
            ctypes.byref(present),
            ctypes.byref(the_dacl),
            ctypes.byref(defaulted),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        if not present.value or defaulted.value:
            raise OSError(errno.EACCES, "zipseal: the output has no explicit DACL")
        info = ACL_SIZE_INFORMATION()
        if not advapi32.GetAclInformation(the_dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            raise ctypes.WinError(ctypes.get_last_error())
        ace = ctypes.c_void_p()
        if not advapi32.GetAce(the_dacl, 0, ctypes.byref(ace)):
            raise ctypes.WinError(ctypes.get_last_error())
        allowed = ctypes.cast(ace, ctypes.POINTER(ACCESS_ALLOWED_ACE)).contents
        sid_ptr = ctypes.byref(allowed, ACCESS_ALLOWED_ACE.SidStart.offset)
        own_sid = bool(advapi32.EqualSid(sid_ptr, sid))
        flags = (allowed.Header >> 8) & 0x1F
        ace_type = allowed.Header & 0xFF
        if (
            ace_type != 0  # ACCESS_ALLOWED_ACE_TYPE, not a deny ACE
            or not control.value & SE_DACL_PROTECTED
            or info.AceCount != 1
            or allowed.Mask != FILE_ALL_ACCESS
            or not own_sid
            or flags != 0
        ):
            raise OSError(
                errno.EACCES,
                "zipseal: the output DACL is not a protected owner-only DACL",
            )
    finally:
        kernel32.LocalFree(sd)


def _delete_through_handle(handle: int) -> bool:
    """Remove a file by its handle, so a failure never deletes by path."""
    disposition = FILE_DISPOSITION_INFO(True)
    return bool(
        kernel32.SetFileInformationByHandle(
            handle, 4, ctypes.byref(disposition), ctypes.sizeof(disposition)
        )
    )


def _move(src: Path, dst: Path, *, replace: bool) -> None:
    from zipseal._winapi import _prefixed, _raise

    flags = MOVEFILE_REPLACE_EXISTING if replace else 0
    if not kernel32.MoveFileExW(_prefixed(src), _prefixed(dst), flags):
        raise _raise(ctypes.get_last_error(), dst)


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
    """Collection, walking and source reads; later slices raise
    `NotImplementedError`."""

    def open_root(self, path: Path) -> Handle:
        return _wrap(
            _create_file(path, DIR_ACCESS, FILE_FLAG_BACKUP_SEMANTICS),
            binary=False,
        )

    def open_dir_at(self, parent: Handle, name: str, *, follow: bool) -> Handle:
        if follow:
            raise NotImplementedError("following symlinks is not supported on Windows")
        return _nt_open(parent, name, DIR_ACCESS, DIR_OPTIONS | REPARSE_OPTION, binary=False)

    def open_leaf_at(self, parent: Handle, name: str, *, follow: bool) -> Handle:
        if follow:
            raise NotImplementedError("following symlinks is not supported on Windows")
        return _nt_open(parent, name, LEAF_ACCESS, LEAF_OPTIONS | REPARSE_OPTION, binary=True)

    def read(self, handle: Handle, size: int) -> bytes:
        return os.read(handle, size)

    def stat_at(self, parent: Handle, name: str, *, follow: bool) -> Stat:
        if follow:
            raise NotImplementedError("following symlinks is not supported on Windows")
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
            raise NotImplementedError("following symlinks is not supported on Windows")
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
            raise OSError(errno.ELOOP, "a link appeared during the walk")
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
                            f"a link appeared during the walk at {'/'.join((*frame.parts, name))}",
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

    # ---- output and verification ---------------------------------------

    def open_for_verify(self, path: Path) -> Handle:
        # 0x40 is not a CreateFileW flag (it means FILE_ATTRIBUTE_DEVICE), so
        # a directory is refused by the missing BACKUP_SEMANTICS, and the
        # attribute check below says so explicitly.
        raw = _create_file(path, LEAF_ACCESS, FILE_FLAG_OPEN_REPARSE_POINT)
        try:
            tag = _tag(raw)
        except BaseException:
            kernel32.CloseHandle(raw)
            raise
        if tag.ReparseTag != 0 or tag.FileAttributes & FILE_ATTRIBUTE_DIRECTORY:
            kernel32.CloseHandle(raw)
            raise OSError(errno.EACCES, f"{path}: refusing to verify through a link")
        return _wrap(raw, binary=True)

    def create_exclusive(self, path: Path, mode: int) -> Handle:
        """Create with a protected owner-only DACL; `mode` is POSIX-only."""
        sid_buffer, sid = _user_sid()
        sd, acl = _owner_only_sd(sid)
        attributes = SECURITY_ATTRIBUTES(
            ctypes.sizeof(SECURITY_ATTRIBUTES),
            ctypes.cast(sd, ctypes.c_void_p),
            False,
        )
        raw = _create_file(
            path,
            GENERIC_WRITE | DELETE | SYNCHRONIZE | READ_CONTROL,
            FILE_ATTRIBUTE_NORMAL,
            share=0,
            disposition=CREATE_NEW,
            security=attributes,
        )
        try:
            _check_dacl(raw, sid)
        except BaseException as exc:
            deleted = _delete_through_handle(raw)
            kernel32.CloseHandle(raw)
            if not deleted:
                raise OSError(
                    errno.EACCES,
                    f"zipseal: {path} could not be deleted after a failed DACL check",
                ) from exc
            raise
        try:
            return _wrap(raw, binary=True, write=True, close_on_error=False)
        except BaseException:
            # Still ours: delete the file through the handle, then close it
            # exactly once.
            _delete_through_handle(raw)
            kernel32.CloseHandle(raw)
            raise

    def write(self, handle: Handle, data: bytes | memoryview) -> int:
        return os.write(handle, data)

    def rewind(self, handle: Handle) -> None:
        os.lseek(handle, 0, os.SEEK_SET)

    def fsync(self, handle: Handle) -> None:
        os.fsync(handle)

    def pread(self, handle: Handle, size: int, offset: int) -> bytes:
        """Emulated: Windows has no os.pread.

        Not atomic, but a part handle has one reader at a time (verify reads
        it sequentially, then zipcheck preads it), so restoring the position
        is enough.
        """
        position = os.lseek(handle, 0, os.SEEK_CUR)
        try:
            os.lseek(handle, offset, os.SEEK_SET)
            return os.read(handle, size)
        finally:
            os.lseek(handle, position, os.SEEK_SET)

    def listdir(self, path: Path) -> list[str]:
        from zipseal._winapi import _prefixed

        return os.listdir(_prefixed(path))

    def lexists(self, path: Path) -> bool:
        from zipseal._winapi import _prefixed

        return os.path.lexists(_prefixed(path))

    def link(self, src: Path, dst: Path) -> None:
        from zipseal._winapi import _prefixed

        _with_sharing_retry(os.link, _prefixed(src), _prefixed(dst))

    def rename(self, src: Path, dst: Path, *, replace: bool) -> None:
        _with_sharing_retry(_move, src, dst, replace=replace)

    def unlink(self, path: Path) -> None:
        """Remove a file, clearing the read-only attribute if Windows refuses.

        A `--force` run replaces old parts, which may be read-only; on POSIX
        `unlink` ignores the mode, so the retry keeps the behaviour aligned.
        """
        import stat

        from zipseal._winapi import _prefixed

        target = _prefixed(path)

        def remove() -> None:
            try:
                os.unlink(target)
            except PermissionError:
                if os.stat(target).st_mode & stat.S_IWRITE:
                    # Writable already: this is an ACL denial, not the attribute.
                    raise
                os.chmod(target, stat.S_IWRITE)
                os.unlink(target)

        _with_sharing_retry(remove)
