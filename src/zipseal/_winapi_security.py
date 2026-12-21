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

advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

DELETE = 0x00010000
READ_CONTROL = 0x00020000
FILE_ALL_ACCESS = 0x001F01FF
ERROR_SUCCESS = 0
DACL_SECURITY_INFORMATION = 0x00000004
SE_FILE_OBJECT = 1
SE_DACL_PROTECTED = 0x1000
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
