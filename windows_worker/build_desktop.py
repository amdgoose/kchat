"""Private noninteractive desktop for secondary-logon build processes.

No access is granted to the interactive WinSta0 or the broker's default desktop.
The compiler can use the broker's noninteractive station and its own desktop.
"""

import ctypes as C
from ctypes import wintypes as W
import uuid


class TRUSTEE(C.Structure):
    _fields_ = [
        ('multiple', C.c_void_p),
        ('operation', C.c_int),
        ('form', C.c_int),
        ('type', C.c_int),
        ('name', C.c_void_p),
    ]


class ACCESS(C.Structure):
    _fields_ = [('permissions', W.DWORD), ('mode', C.c_int), ('inheritance', W.DWORD), ('trustee', TRUSTEE)]


class SA(C.Structure):
    _fields_ = [('length', W.DWORD), ('descriptor', C.c_void_p), ('inherit', W.BOOL)]


_granted = False


def create():
    global _granted
    user = C.WinDLL('user32', use_last_error=True)
    adv = C.WinDLL('advapi32', use_last_error=True)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    user.GetProcessWindowStation.restype = W.HANDLE
    user.GetUserObjectInformationW.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
    user.CreateDesktopW.argtypes = [W.LPCWSTR, C.c_void_p, C.c_void_p, W.DWORD, W.DWORD, C.POINTER(SA)]
    user.CreateDesktopW.restype = W.HANDLE
    user.CloseDesktop.argtypes = [W.HANDLE]
    kernel.LocalFree.argtypes = [C.c_void_p]
    adv.LookupAccountNameW.argtypes = [
        W.LPCWSTR,
        W.LPCWSTR,
        C.c_void_p,
        C.POINTER(W.DWORD),
        W.LPWSTR,
        C.POINTER(W.DWORD),
        C.POINTER(W.DWORD),
    ]
    adv.ConvertSidToStringSidW.argtypes = [C.c_void_p, C.POINTER(W.LPWSTR)]
    adv.GetSecurityInfo.argtypes = [
        W.HANDLE,
        C.c_int,
        W.DWORD,
        C.c_void_p,
        C.c_void_p,
        C.POINTER(C.c_void_p),
        C.c_void_p,
        C.POINTER(C.c_void_p),
    ]
    adv.SetEntriesInAclW.argtypes = [W.ULONG, C.POINTER(ACCESS), C.c_void_p, C.POINTER(C.c_void_p)]
    adv.SetSecurityInfo.argtypes = [W.HANDLE, C.c_int, W.DWORD, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p]
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        W.LPCWSTR,
        W.DWORD,
        C.POINTER(C.c_void_p),
        C.c_void_p,
    ]
    size = W.DWORD()
    domain_size = W.DWORD()
    kind = W.DWORD()
    adv.LookupAccountNameW(None, 'KChatCompiler', None, C.byref(size), None, C.byref(domain_size), C.byref(kind))
    sid = C.create_string_buffer(size.value)
    domain = C.create_unicode_buffer(domain_size.value)
    if not adv.LookupAccountNameW(
        None, 'KChatCompiler', sid, C.byref(size), domain, C.byref(domain_size), C.byref(kind)
    ):
        raise C.WinError(C.get_last_error())
    station = user.GetProcessWindowStation()
    name = C.create_unicode_buffer(512)
    needed = W.DWORD()
    if not user.GetUserObjectInformationW(station, 2, name, C.sizeof(name), C.byref(needed)):
        raise C.WinError(C.get_last_error())
    if name.value.lower() == 'winsta0':
        raise RuntimeError('Refus de donner accès au bureau interactif : lancer le worker comme tâche batch.')
    if not _granted:
        old = C.c_void_p()
        sd = C.c_void_p()
        new = C.c_void_p()
        result = adv.GetSecurityInfo(station, 7, 4, None, None, C.byref(old), None, C.byref(sd))
        if result:
            raise C.WinError(result)
        try:
            entry = ACCESS()
            entry.permissions = 0x2037F
            entry.mode = 1
            entry.trustee.form = 0
            entry.trustee.type = 1
            entry.trustee.name = C.cast(sid, C.c_void_p)
            result = adv.SetEntriesInAclW(1, C.byref(entry), old, C.byref(new))
            if result:
                raise C.WinError(result)
            result = adv.SetSecurityInfo(station, 7, 4, None, None, new, None)
            if result:
                raise C.WinError(result)
            _granted = True
        finally:
            if new:
                kernel.LocalFree(new)
            if sd:
                kernel.LocalFree(sd)
    text_sid = W.LPWSTR()
    if not adv.ConvertSidToStringSidW(sid, C.byref(text_sid)):
        raise C.WinError(C.get_last_error())
    try:
        sddl = 'D:(A;;GA;;;SY)(A;;GA;;;OW)(A;;0x000201ff;;;' + text_sid.value + ')'
    finally:
        kernel.LocalFree(text_sid)
    sd = C.c_void_p()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, C.byref(sd), None):
        raise C.WinError(C.get_last_error())
    try:
        sa = SA(C.sizeof(SA), sd, False)
        desktop_name = 'KChatBuild' + uuid.uuid4().hex
        handle = user.CreateDesktopW(desktop_name, None, None, 0, 0x10000000, C.byref(sa))
        if not handle:
            raise C.WinError(C.get_last_error())
        return name.value + '\\' + desktop_name, handle, user
    finally:
        kernel.LocalFree(sd)
