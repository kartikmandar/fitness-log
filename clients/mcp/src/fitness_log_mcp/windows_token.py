"""Open Windows token files with a private discretionary access control list."""

import ctypes
from ctypes import wintypes
import msvcrt
import os


class InsecureTokenFile(Exception):
    """The Windows file cannot be verified as private."""


class FileAttributeTagInfo(ctypes.Structure):
    _fields_ = [("attributes", wintypes.DWORD), ("tag", wintypes.DWORD)]


class AclHeader(ctypes.Structure):
    _fields_ = [("revision", ctypes.c_ubyte), ("reserved", ctypes.c_ubyte),
                ("size", wintypes.WORD), ("ace_count", wintypes.WORD), ("reserved2", wintypes.WORD)]


class AceHeader(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("size", wintypes.WORD)]


class AccessAllowedAce(ctypes.Structure):
    _fields_ = [("header", AceHeader), ("mask", wintypes.DWORD), ("sid_start", wintypes.DWORD)]


_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_security = ctypes.WinDLL("advapi32", use_last_error=True)
_pointer = ctypes.c_void_p
_pointer_out = ctypes.POINTER(_pointer)
_dword_out = ctypes.POINTER(wintypes.DWORD)


def _function(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


_create_file = _function(_kernel, "CreateFileW", wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD,
                         wintypes.DWORD, _pointer, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
_close_handle = _function(_kernel, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
_file_type = _function(_kernel, "GetFileType", wintypes.DWORD, wintypes.HANDLE)
_file_information = _function(_kernel, "GetFileInformationByHandleEx", wintypes.BOOL, wintypes.HANDLE,
                              ctypes.c_int, _pointer, wintypes.DWORD)
_free = _function(_kernel, "LocalFree", _pointer, _pointer)
_get_process = _function(_kernel, "GetCurrentProcess", wintypes.HANDLE)
_open_process_token = _function(_security, "OpenProcessToken", wintypes.BOOL, wintypes.HANDLE,
                                wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
_token_information = _function(_security, "GetTokenInformation", wintypes.BOOL, wintypes.HANDLE,
                               ctypes.c_int, _pointer, wintypes.DWORD, _dword_out)
_get_security = _function(_security, "GetSecurityInfo", wintypes.DWORD, wintypes.HANDLE, ctypes.c_int,
                          wintypes.DWORD, _pointer_out, _pointer_out, _pointer_out, _pointer_out, _pointer_out)
_get_ace = _function(_security, "GetAce", wintypes.BOOL, _pointer, wintypes.DWORD, _pointer_out)
_equal_sid = _function(_security, "EqualSid", wintypes.BOOL, _pointer, _pointer)
_valid_sid = _function(_security, "IsValidSid", wintypes.BOOL, _pointer)
_well_known_sid = _function(_security, "IsWellKnownSid", wintypes.BOOL, _pointer, ctypes.c_int)

_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 1
_OPEN_EXISTING = 3
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_TYPE_DISK = 1
_FILE_ATTRIBUTE_TAG_INFO = 9
_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
_SE_FILE_OBJECT = 1
_OWNER_AND_DACL = 0x0001 | 0x0004
_TOKEN_USER = 1
_TOKEN_QUERY = 0x0008
_INHERIT_ONLY_ACE = 0x08
_ACCESS_ALLOWED_ACE_TYPE = 0
_ACCESS_DENIED_ACE_TYPE = 1
_TRUSTED_BUILTIN_SIDS = (22, 26)  # Local System and Builtin Administrators
_INVALID_HANDLE = _pointer(-1).value


def _process_user():
    token = wintypes.HANDLE()
    if not _open_process_token(_get_process(), _TOKEN_QUERY, ctypes.byref(token)):
        raise InsecureTokenFile
    try:
        size = wintypes.DWORD()
        _token_information(token, _TOKEN_USER, None, 0, ctypes.byref(size))
        if not size.value:
            raise InsecureTokenFile
        data = ctypes.create_string_buffer(size.value)
        if not _token_information(token, _TOKEN_USER, data, size.value, ctypes.byref(size)):
            raise InsecureTokenFile
        # TOKEN_USER begins with the pointer in SID_AND_ATTRIBUTES. Keep the buffer alive.
        return data
    finally:
        _close_handle(token)


def _check_acl(handle):
    token_user = _process_user()
    user_sid = _pointer.from_buffer(token_user)
    owner_sid, dacl, descriptor = _pointer(), _pointer(), _pointer()
    if _get_security(handle, _SE_FILE_OBJECT, _OWNER_AND_DACL, ctypes.byref(owner_sid), None,
                     ctypes.byref(dacl), None, ctypes.byref(descriptor)):
        raise InsecureTokenFile
    try:
        if not owner_sid or not dacl or not _equal_sid(owner_sid, user_sid):
            raise InsecureTokenFile
        for index in range(AclHeader.from_address(dacl.value).ace_count):
            ace = _pointer()
            if not _get_ace(dacl, index, ctypes.byref(ace)):
                raise InsecureTokenFile
            header = AceHeader.from_address(ace.value)
            if header.flags & _INHERIT_ONLY_ACE or header.type == _ACCESS_DENIED_ACE_TYPE:
                continue
            if header.type != _ACCESS_ALLOWED_ACE_TYPE:
                raise InsecureTokenFile
            offset = AccessAllowedAce.sid_start.offset
            if header.size < offset + 8:
                raise InsecureTokenFile
            sid = ace.value + offset
            # Beyond its fixed header, a SID has four bytes per subauthority.
            count = ctypes.c_ubyte.from_address(sid + 1).value
            if header.size < offset + 8 + 4 * count or not _valid_sid(sid):
                raise InsecureTokenFile
            if not (_equal_sid(user_sid, sid) or any(_well_known_sid(sid, kind) for kind in _TRUSTED_BUILTIN_SIDS)):
                raise InsecureTokenFile
    finally:
        _free(descriptor)


def open_private_token(path):
    """Return a read-only CRT descriptor for the handle whose owner and ACL were checked."""
    handle = _create_file(os.fspath(path), _GENERIC_READ, _FILE_SHARE_READ, None, _OPEN_EXISTING,
                          _FILE_FLAG_OPEN_REPARSE_POINT, None)
    if handle == _INVALID_HANDLE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = FileAttributeTagInfo()
        if (_file_type(handle) != _FILE_TYPE_DISK
                or not _file_information(handle, _FILE_ATTRIBUTE_TAG_INFO, ctypes.byref(attributes), ctypes.sizeof(attributes))
                or attributes.attributes & _FILE_ATTRIBUTE_REPARSE_POINT):
            raise InsecureTokenFile
        _check_acl(handle)
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        _close_handle(handle)
        raise
    return descriptor
