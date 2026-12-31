"""Protects the database key.

Windows: DPAPI (CryptProtectData), so only this Windows user on this PC can unwrap the key. NOT YET TESTED: it must be
run on the Windows laptop (Phase 0 test P0-1).
Other systems: a DEV-ONLY stand-in so the tests can run on the Mac. It is not secure and is never used in production.
"""
import base64
import hashlib
import os
import sys

from cryptography.fernet import Fernet


def new_key() -> bytes:
    return os.urandom(32)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _crypt32.CryptProtectData.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob), wintypes.LPVOID,
                                          wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(_Blob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_Blob),
                                            wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _kernel32.LocalFree.argtypes = [wintypes.HLOCAL]

    def _run(function, data: bytes, *middle) -> bytes:
        source = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
        target = _Blob()
        if not function(ctypes.byref(source), *middle, None, None, 0, ctypes.byref(target)):
            raise OSError(f"Windows data protection failed (error {ctypes.GetLastError()})")
        try:
            return ctypes.string_at(target.pbData, target.cbData)
        finally:
            _kernel32.LocalFree(target.pbData)

    def protect(key: bytes) -> bytes:
        return _run(_crypt32.CryptProtectData, key, "LabuuhCargoDatabaseKey", None)

    def unprotect(blob: bytes) -> bytes:
        return _run(_crypt32.CryptUnprotectData, blob, None, None)

    BACKEND = "windows-dpapi"
else:
    def _fernet() -> Fernet:
        seed = f"DEV-ONLY:{os.uname().nodename}:{os.getuid()}".encode()
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(seed).digest()))

    def protect(key: bytes) -> bytes:
        return _fernet().encrypt(key)

    def unprotect(blob: bytes) -> bytes:
        return _fernet().decrypt(blob)

    BACKEND = "dev-standin"
