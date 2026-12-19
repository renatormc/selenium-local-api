"""Windows Credential Manager (generic credentials, shown there as ``<service>/<name>``)."""

import ctypes
import sys
from ctypes import wintypes
from typing import Any

from . import VaultError

assert sys.platform == "win32"

_TYPE_GENERIC = 1
_PERSIST_LOCAL_MACHINE = 2
_MAX_SECRET_BYTES = 5 * 512
_ERROR_NOT_FOUND = 1168


class _Credential(ctypes.Structure):
    _fields_ = (
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_void_p),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    )


_CredentialPointer = ctypes.POINTER(_Credential)
_advapi = ctypes.WinDLL("advapi32", use_last_error=True)
_advapi.CredWriteW.argtypes = (_CredentialPointer, wintypes.DWORD)
_advapi.CredReadW.argtypes = (
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(_CredentialPointer),
)
_advapi.CredDeleteW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
_advapi.CredEnumerateW.argtypes = (
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(ctypes.POINTER(_CredentialPointer)),
)
_advapi.CredFree.argtypes = (ctypes.c_void_p,)
_advapi.CredFree.restype = None


def _call(function: Any, *arguments: Any) -> bool:
    """Calls the function. Returns false if what it looks for doesn't exist."""
    if function(*arguments):
        return True
    error = ctypes.get_last_error()
    if error == _ERROR_NOT_FOUND:
        return False
    raise VaultError(f"Windows Credential Manager error {error}: {ctypes.FormatError(error)}")


class WindowsVault:
    def __init__(self, service: str) -> None:
        self._prefix = f"{service}/"

    def names(self) -> list[str]:
        count = wintypes.DWORD()
        found = ctypes.POINTER(_CredentialPointer)()
        arguments = (f"{self._prefix}*", 0, ctypes.byref(count), ctypes.byref(found))
        if not _call(_advapi.CredEnumerateW, *arguments):
            return []
        try:
            credentials = [found[i].contents for i in range(count.value)]
            return [c.TargetName[len(self._prefix) :] for c in credentials if c.Type == _TYPE_GENERIC]
        finally:
            _advapi.CredFree(found)

    def get(self, name: str) -> str | None:
        found = _CredentialPointer()
        if not _call(_advapi.CredReadW, self._prefix + name, _TYPE_GENERIC, 0, ctypes.byref(found)):
            return None
        try:
            credential = found.contents
            return ctypes.string_at(credential.CredentialBlob, credential.CredentialBlobSize).decode()
        finally:
            _advapi.CredFree(found)

    def put(self, name: str, secret: str) -> None:
        data = secret.encode()
        if len(data) > _MAX_SECRET_BYTES:
            raise VaultError("the user and password are too long for the Windows Credential Manager")
        buffer = ctypes.create_string_buffer(data, len(data))
        credential = _Credential(
            Type=_TYPE_GENERIC,
            TargetName=self._prefix + name,
            CredentialBlobSize=len(data),
            CredentialBlob=ctypes.cast(buffer, ctypes.c_void_p),
            Persist=_PERSIST_LOCAL_MACHINE,
        )
        if not _call(_advapi.CredWriteW, ctypes.byref(credential), 0):
            raise VaultError("Windows Credential Manager is not available in this session")

    def delete(self, name: str) -> None:
        _call(_advapi.CredDeleteW, self._prefix + name, _TYPE_GENERIC, 0)
