"""Current-user protection for Windows settings and the Telethon session."""
import base64
import ctypes as ct
import os
import stat
from ctypes import wintypes as wt
from pathlib import Path

from ui_language import tr


class _Blob(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("data", ct.c_void_p)]


def _dpapi(key: str, value: bytes, *, decrypt: bool) -> bytes:
    crypt = ct.WinDLL("crypt32", use_last_error=True)
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    # Bind each ciphertext to its field. UI_FORBIDDEN also applies to scheduled runs.
    raw = ct.create_string_buffer(value)
    label = ct.create_string_buffer(key.encode("ascii"))
    source = _Blob(len(value), ct.addressof(raw))
    entropy = _Blob(len(label) - 1, ct.addressof(label))
    result = _Blob()
    if not operation(ct.byref(source), None, ct.byref(entropy), None, None, 1, ct.byref(result)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(result.data, result.size)
    finally:
        ct.memset(result.data, 0, result.size)
        kernel.LocalFree(ct.c_void_p(result.data))


def protect(key: str, value: str) -> dict:
    encrypted = _dpapi(key, value.encode("utf-8"), decrypt=False)
    return {"dpapi": base64.b64encode(encrypted).decode("ascii")}


def unprotect(key: str, value: dict) -> str:
    if value.keys() != {"dpapi"} or not isinstance(value["dpapi"], str) or not value["dpapi"]:
        raise ValueError("Invalid DPAPI field")
    encrypted = base64.b64decode(value["dpapi"], validate=True)
    return _dpapi(key, encrypted, decrypt=True).decode("utf-8")


class _SecurityAttributes(ct.Structure):
    _fields_ = [("length", wt.DWORD), ("descriptor", ct.c_void_p), ("inherit", wt.BOOL)]


def _check(ok):
    if not ok:
        raise ct.WinError(ct.get_last_error())


def _user_acl(advapi):
    # GetCurrentProcessToken() pseudo-handle, TokenUser. The first member is a PSID.
    token = wt.HANDLE(-4)
    size = wt.DWORD()
    advapi.GetTokenInformation(token, 1, None, 0, ct.byref(size))
    user = ct.create_string_buffer(size.value)
    _check(advapi.GetTokenInformation(token, 1, user, size, ct.byref(size)))
    sid = ct.c_void_p.from_buffer(user)
    # ACL header + one ACCESS_ALLOWED_ACE prefix + SID, FILE_ALL_ACCESS.
    acl = ct.create_string_buffer(16 + advapi.GetLengthSid(sid))
    _check(advapi.InitializeAcl(acl, len(acl), 2))
    _check(advapi.AddAccessAllowedAce(acl, 2, 0x1F01FF, sid))
    return acl


def _secure_file(path: Path, create: bool) -> None:
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    advapi = ct.WinDLL("advapi32", use_last_error=True)
    acl = _user_acl(advapi)
    # Apply the protected DACL at creation, before another process can open the file.
    descriptor = ct.create_string_buffer(8 + 4 * ct.sizeof(ct.c_void_p))
    _check(advapi.InitializeSecurityDescriptor(descriptor, 1))
    _check(advapi.SetSecurityDescriptorDacl(descriptor, True, acl, False))
    _check(advapi.SetSecurityDescriptorControl(descriptor, 0x1000, 0x1000))  # SE_DACL_PROTECTED
    attrs = _SecurityAttributes(ct.sizeof(_SecurityAttributes), ct.addressof(descriptor), False)
    kernel.CreateFileW.restype = wt.HANDLE
    # READ_CONTROL | WRITE_DAC | FILE_READ_ATTRIBUTES, OPEN_ALWAYS / OPEN_EXISTING, OPEN_REPARSE_POINT.
    handle = wt.HANDLE(kernel.CreateFileW(str(path), 0x60080, 3, ct.byref(attrs),
                                         4 if create else 3, 0x00200000, None))
    if handle.value == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        info = path.lstat()
        if info.st_nlink != 1 or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("Invalid session file")
        flags = wt.DWORD()
        _check(kernel.GetVolumeInformationByHandleW(handle, None, 0, None, None, ct.byref(flags), None, 0))
        if not flags.value & 8:  # FILE_PERSISTENT_ACLS
            raise OSError("No persistent ACLs")
        # OPEN_ALWAYS ignores the supplied descriptor on existing files. Replace all ACEs.
        error = advapi.SetSecurityInfo(handle, 1, wt.DWORD(0x80000004), None, None, acl, None)
        if error:
            raise ct.WinError(error)
    finally:
        kernel.CloseHandle(handle)


def restrict_session(path: str | Path, *, create: bool = False) -> bool:
    """Return False for a missing Windows session. Only explicit login/import may create it."""
    if os.name != "nt":
        return True
    try:
        _secure_file(Path(path), create)
    except (OSError, AttributeError) as exc:
        if not create and isinstance(exc, FileNotFoundError):
            return False
        raise OSError(tr('Не вдалося обмежити доступ до tg.session. Перевір права на файл і папку та використовуй диск NTFS.')) from None
    return True
