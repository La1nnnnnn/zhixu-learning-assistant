"""Only the packaged launcher enables this sibling userdata layout."""
import ctypes as c
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
ENABLED = (HERE / 'portable.flag').is_file()
BASE = HERE.parent.parent
USER = BASE / 'userdata'
LIBRARY = USER / 'library'
PRIVATE = USER / 'private'
TEMP = USER / 'temp'
PROFILE = USER / 'webview'
PORT = 18758


def initialize():
    if not ENABLED or HERE.parent.name != 'program':
        raise RuntimeError('请从完整解压的文件夹启动知序。')
    for folder in (USER, LIBRARY, PRIVATE, TEMP, PROFILE):
        if folder.resolve() != folder:
            raise RuntimeError('请使用真实的本地资料目录，不能使用链接目录。')
        folder.mkdir(exist_ok=True)
    with tempfile.TemporaryFile(dir=TEMP):
        pass


def check_webview():
    path = HERE / 'deps/webview/lib/runtimes/win-x64/native/WebView2Loader.dll'
    loader = c.WinDLL(str(path))
    get_version = loader.GetAvailableCoreWebView2BrowserVersionString
    get_version.argtypes = [c.c_wchar_p, c.POINTER(c.c_void_p)]
    get_version.restype = c.c_long
    ptr = c.c_void_p()
    try:
        if get_version(None, c.byref(ptr)) < 0 or not ptr.value:
            raise RuntimeError('需要 Microsoft Edge WebView2 Runtime。请按使用说明安装后重试。')
    finally:
        if ptr.value:
            c.windll.ole32.CoTaskMemFree(ptr)
