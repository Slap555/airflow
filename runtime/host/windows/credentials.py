from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Protocol

GENERIC = 1
LOCAL_MACHINE = 2
MAX_BLOB = 2560
SYSTEM32 = 0x800


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


class Vault(Protocol):
    def read(self, target: str, *, presence_only: bool = False) -> bytes | bool | None: ...
    def write(self, target: str, value: bytes) -> bool: ...


class CredentialManager:
    def __init__(self) -> None:
        self._api = ctypes.WinDLL("Advapi32.dll", winmode=SYSTEM32, use_last_error=True)
        pointer = ctypes.POINTER(Credential)
        self._api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                       ctypes.POINTER(pointer)]
        self._api.CredReadW.restype = wintypes.BOOL
        self._api.CredWriteW.argtypes = [pointer, wintypes.DWORD]
        self._api.CredWriteW.restype = wintypes.BOOL
        self._api.CredFree.argtypes = [ctypes.c_void_p]
        self._api.CredFree.restype = None

    def read(self, target: str, *, presence_only: bool = False) -> bytes | bool | None:
        pointer = ctypes.POINTER(Credential)()
        if not self._api.CredReadW(target, GENERIC, 0, ctypes.byref(pointer)):
            return None
        try:
            entry = pointer.contents
            if entry.Type != GENERIC or not 0 < entry.CredentialBlobSize <= MAX_BLOB or not entry.CredentialBlob:
                return None
            if presence_only:
                return True
            return ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize)
        finally:
            self._api.CredFree(pointer)

    def write(self, target: str, value: bytes) -> bool:
        buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
        entry = Credential(Type=GENERIC, TargetName=target, CredentialBlobSize=len(value),
                           CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
                           Persist=LOCAL_MACHINE, UserName="Airflow")
        try:
            return bool(self._api.CredWriteW(ctypes.byref(entry), 0))
        finally:
            ctypes.memset(buffer, 0, len(value))


def _target(name: str) -> str | None:
    from runtime.providers import registry

    return f"Airflow/{name}" if name in registry.key_names() else None


def _blob(value: str) -> bytes | None:
    if not value or any(not character.isprintable() for character in value):
        return None
    try:
        encoded = value.encode("utf-8")
    except UnicodeError:
        return None
    return encoded if len(encoded) <= MAX_BLOB else None


def get(name: str, vault: Vault | None = None) -> str | None:
    target = _target(name)
    if target is None:
        return None
    try:
        result = (vault if vault is not None else CredentialManager()).read(target)
        if not isinstance(result, bytes):
            return None
        value = result.decode("utf-8")
        return value if _blob(value) is not None else None
    except (OSError, UnicodeError):
        return None


def stored(name: str, vault: Vault | None = None) -> bool:
    target = _target(name)
    if target is None:
        return False
    try:
        return (vault if vault is not None else CredentialManager()).read(target, presence_only=True) is True
    except OSError:
        return False


def store(name: str, value: str, vault: Vault | None = None) -> bool:
    target, encoded = _target(name), _blob(value)
    if target is None or encoded is None:
        return False
    try:
        return (vault if vault is not None else CredentialManager()).write(target, encoded)
    except OSError:
        return False
