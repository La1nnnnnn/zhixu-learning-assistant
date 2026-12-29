"""Windows user-scoped protected API settings. No cleartext fallback."""
import ctypes as ct
from ctypes import wintypes as wt
from config import LLMSettings, _parse_env


class Blob(ct.Structure):
    _fields_ = [('size', wt.DWORD), ('data', ct.c_void_p)]


def protected_bytes(value, *, decrypt=False):
    crypt = ct.WinDLL('crypt32', use_last_error=True)
    free = ct.WinDLL('kernel32').LocalFree
    free.argtypes = [ct.c_void_p]
    free.restype = ct.c_void_p
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    transform.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p,
                          ct.c_void_p, wt.DWORD, ct.POINTER(Blob)]
    transform.restype = wt.BOOL
    raw = ct.create_string_buffer(value)
    source, result = Blob(len(value), ct.addressof(raw)), Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN. No machine-wide or roaming key option.
        if not transform(ct.byref(source), None, None, None, None, 1, ct.byref(result)):
            raise OSError('Windows 无法处理此账号的本机配置。')
        return ct.string_at(result.data, result.size)
    finally:
        ct.memset(ct.addressof(raw), 0, len(value))
        if result.data:
            ct.memset(result.data, 0, result.size)
            free(result.data)


class DesktopSettings(LLMSettings):
    DEFAULTS = {**LLMSettings.DEFAULTS, 'model': 'deepseek-flash'}

    def _read(self):
        if self.path.resolve() != self.path:
            raise OSError('配置路径不可用')
        if not self.path.exists():
            return '', {}
        try:
            text = protected_bytes(self.path.read_bytes(), decrypt=True).decode('utf-8')
        except (OSError, UnicodeError):
            raise OSError('请使用保存配置的 Windows 账号打开知序。') from None
        return _parse_env(text)

    def _encode(self, text):
        return protected_bytes(text.encode('utf-8'))

    def public(self):
        return {**super().public(), 'storage': 'windows-user'}
