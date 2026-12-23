"""Native Windows security declarations (DACLs) for the output path.

Split from `_winapi.py` so both stay under the repository's soft file cap.
Constants, ctypes structures and advapi32 prototypes for building a
protected owner-only DACL and reading it back. Imported only on Windows.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":  # pragma: no cover - only imported on Windows
    raise ImportError("zipseal._winapi_security runs on Windows only")

import ctypes
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.LocalFree.restype = wintypes.HANDLE
kernel32.LocalFree.argtypes = [wintypes.HANDLE]
advapi32.ConvertStringSidToSidW.restype = wintypes.BOOL
advapi32.ConvertStringSidToSidW.argtypes = [
    wintypes.LPCWSTR,
    ctypes.POINTER(wintypes.LPVOID),
]

DELETE = 0x00010000
READ_CONTROL = 0x00020000
FILE_ALL_ACCESS = 0x001F01FF
ERROR_SUCCESS = 0
DACL_SECURITY_INFORMATION = 0x00000004
SE_FILE_OBJECT = 1
SE_DACL_PROTECTED = 0x1000
OWNER_SECURITY_INFORMATION = 0x00000001
SECURITY_DESCRIPTOR_REVISION = 1
ACL_REVISION = 2


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", wintypes.LPVOID),
        ("bInheritHandle", wintypes.BOOL),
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
advapi32.GetAclInformation.restype = wintypes.BOOL
advapi32.GetAclInformation.argtypes = [
    wintypes.LPVOID,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.c_int,
]
advapi32.GetAce.restype = wintypes.BOOL
advapi32.GetAce.argtypes = [
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.LPVOID),
]
advapi32.EqualSid.restype = wintypes.BOOL
advapi32.EqualSid.argtypes = [wintypes.LPVOID, wintypes.LPVOID]


TOKEN_QUERY = 0x0008
TOKEN_USER = 1
# Any of these in an allow ACE lets its holder read file data: FILE_READ_DATA,
# GENERIC_READ and GENERIC_ALL. Metadata-only rights (FILE_READ_ATTRIBUTES,
# READ_CONTROL, SYNCHRONIZE) do not count.
READ_BITS = 0x00000001 | 0x80000000 | 0x10000000
# SIDs that are not "other users" in the sense the POSIX check means:
# SYSTEM, Administrators and OWNER RIGHTS.
TRUSTED_SIDS = ("S-1-5-18", "S-1-5-32-544", "S-1-3-4")


def user_sid() -> tuple[ctypes.Array, ctypes.c_void_p]:
    """The process user's SID and the buffer it lives in; keep both alive."""
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        needed = wintypes.DWORD()
        advapi32.GetTokenInformation(token, TOKEN_USER, None, 0, ctypes.byref(needed))
        buffer = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(
            token, TOKEN_USER, buffer, needed.value, ctypes.byref(needed)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        # TOKEN_USER starts with SID_AND_ATTRIBUTES { PSID Sid; DWORD Attr; }.
        return buffer, ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
    finally:
        kernel32.CloseHandle(token)


def _known_sid(text: str) -> wintypes.LPVOID | None:
    found = wintypes.LPVOID()
    if not advapi32.ConvertStringSidToSidW(text, ctypes.byref(found)):
        return None
    return found


def readable_by_others(handle: int) -> bool:
    """True when the file's DACL lets a SID outside the trusted ones read it.

    The Windows analogue of the POSIX group/world-readable check. A DACL that
    cannot be read reports False, as before.
    """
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
    if result != ERROR_SUCCESS:
        return False
    allocated = [sid for text in TRUSTED_SIDS if (sid := _known_sid(text))]
    try:
        # The owner can be the Administrators group, so trust the process user too.
        _sid_buffer, me = user_sid()
        known = [owner, me] + allocated
        if not dacl:
            # A NULL DACL grants everyone full control.
            return True
        info = ACL_SIZE_INFORMATION()
        if not advapi32.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            return True
        for index in range(info.AceCount):
            ace = wintypes.LPVOID()
            if not advapi32.GetAce(dacl, index, ctypes.byref(ace)):
                continue
            header = ctypes.cast(ace, ctypes.POINTER(wintypes.DWORD)).contents.value
            if header & 0xFF != 0:  # only ACCESS_ALLOWED_ACE_TYPE
                continue
            allowed = ctypes.cast(ace, ctypes.POINTER(ACCESS_ALLOWED_ACE)).contents
            if not allowed.Mask & READ_BITS:
                continue
            ace_sid = ctypes.byref(allowed, ACCESS_ALLOWED_ACE.SidStart.offset)
            if not any(advapi32.EqualSid(ace_sid, other) for other in known):
                return True
        return False
    finally:
        kernel32.LocalFree(sd)
        for sid in allocated:
            kernel32.LocalFree(sid)
