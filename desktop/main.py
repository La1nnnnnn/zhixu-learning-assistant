"""Zhixu desktop preview. Never import app.config from the window process."""
import ctypes as c
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE/'deps'))
sys.path.insert(0, str(HERE))
import portable
os.chdir(ROOT)
HOST = '127.0.0.1'
TITLE = '知序 · 免安装版' if portable.ENABLED else '知序 · 桌面体验版'
user = c.windll.user32
kernel = c.WinDLL('kernel32', use_last_error=True)
kernel.CreateMutexW.restype = c.c_void_p
user.FindWindowW.restype = c.c_void_p


def notice(text, flags=0x30):
    return user.MessageBoxW(None, text, TITLE, flags | 0x10000)


def single(title, name):
    folder = portable.LIBRARY if name == 'portable' else ROOT/'lab'/name
    key = hashlib.sha256(str(folder).casefold().encode()).hexdigest()[:24]
    handle = kernel.CreateMutexW(None, False, 'Local\\Zhixu.' + key)
    if not handle:
        raise c.WinError(c.get_last_error())
    if c.get_last_error() != 183:
        return handle
    for _ in range(60):
        hwnd = c.c_void_p(user.FindWindowW(None, title))
        if hwnd.value:
            if user.IsIconic(hwnd):
                user.ShowWindowAsync(hwnd, 9)
            user.SetForegroundWindow(hwnd)
            break
        time.sleep(.1)
    else:
        notice('知序正在启动或完成上一轮任务，请稍后再试。', 0x40)
    kernel.CloseHandle(c.c_void_p(handle))
    return None


def health(port, data, *, configurable=False):
    http = HTTPConnection(HOST, port, timeout=6)
    try:
        http.request('GET', '/api/health')
        value = json.load(http.getresponse())
    finally:
        http.close()
    identity = str(ROOT/'app').casefold() + '\n' + str(data).casefold()
    expected = hashlib.sha256(identity.encode()).hexdigest()[:16]
    if (value.get('application') != 'zhixu' or value.get('instance_id') != expected
            or not value.get('worker_ready') or type(value.get('llm_configured')) is not bool
            or (not configurable and value['llm_configured'])):
        raise RuntimeError('隔离库或服务状态不匹配，已停止打开。')
    if not value['model_ready'] or not value['retrieval']['available']:
        raise RuntimeError('未找到本地向量模型或重排序模型，请检查 models 目录。')
    return value


def run(name='desktop_preview', port=18756, test=None, *, settings_test=False):
    configurable = test is None or settings_test
    if configurable and ((test is None and name != 'desktop_preview') or
                         (test is not None and not name.startswith('desktop_api_test_'))):
        raise ValueError('Invalid desktop profile')
    title = TITLE if test is None else '知序 · 隔离窗口测试'
    packaged = portable.ENABLED and test is None
    if packaged:
        name, port = 'portable', portable.PORT
        portable.check_webview()
    lock = single(title, name)
    if not lock:
        return
    proc = None
    try:
        data = portable.LIBRARY if packaged else ROOT/'lab'/name
        profile = portable.PROFILE if packaged else data/'webview'
        if profile.resolve() != profile or (not packaged and data.parent != ROOT/'lab'):
            raise RuntimeError('体验数据目录无效。')
        data.mkdir(exist_ok=True)
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind((HOST, port))
            except OSError as error:
                raise RuntimeError(f'本机端口 {port} 被占用或不可用。请稍后再试，其他服务未被停止。') from error
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        service_log = (portable.USER if packaged else data)/'service.log'
        with service_log.open('ab') as log:
            entry = HERE/'start_server.py' if configurable else ROOT/'tools/offline.py'
            proc = subprocess.Popen([ROOT/'_runtime/python.exe', '-B', entry,
                                     name, str(port), '--desktop'], cwd=ROOT, env=env,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        ready = threading.Event()

        def read_status():
            for line in proc.stdout:
                if line.strip() == b'READY':
                    ready.set()

        threading.Thread(target=read_status, daemon=True).start()
        import webview
        deadline = time.monotonic() + 65
        while not ready.wait(.1):
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(f'本机服务启动失败，请检查 {service_log.relative_to(portable.BASE if packaged else ROOT)}。')
        health(port, data, configurable=configurable)
        c.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Zhixu.Local.Portable' if packaged else 'Zhixu.Local.DesktopPreview')
        webview.settings.update(ALLOW_DOWNLOADS=True, ALLOW_FILE_URLS=False)
        url = f'http://{HOST}:{port}/'
        window = webview.create_window(title, url, width=1280, height=850, min_size=(760, 540),
                                       text_select=True, background_color='#F6F3E9')
        closing = threading.Event()
        permitted = threading.Event()

        def initialize(renderer):
            if renderer != 'edgechromium':
                notice('请先安装 Microsoft Edge WebView2 Runtime。')
                return False

        def navigate(sender, args):
            if not str(args.Uri).startswith(url):
                args.Cancel = True

        def configure():
            window.native.webview.NavigationStarting += navigate
            def no_password_manager(sender, args):
                if args.IsSuccess:
                    settings = sender.CoreWebView2.Settings
                    settings.IsPasswordAutosaveEnabled = False
                    settings.IsGeneralAutofillEnabled = False
            window.native.webview.CoreWebView2InitializationCompleted += no_password_manager

        def check_close():
            try:
                # Never block the UI thread waiting for JS. Reuse existing note
                # and exam handlers, including the note draft persistence hook.
                safe = window.run_js("""
                    window.dispatchEvent(new Event('beforeunload',{cancelable:true}))
                    && !document.querySelector('dialog.local-export[open]')
                    && !(typeof busy !== 'undefined' && busy)
                    && !(typeof quizBusy !== 'undefined' && quizBusy)
                """)
                if safe is not True and notice('有未保存的内容或正在处理的操作。\n仍要关闭知序吗？', 0x134) != 6:
                    return
                permitted.set()
                window.destroy()
            finally:
                closing.clear()

        def on_close():
            if permitted.is_set() or not window.events.loaded.is_set():
                return True
            if not closing.is_set():
                closing.set()
                threading.Thread(target=check_close, daemon=True).start()
            return False

        window.events.initialized += initialize
        window.events.before_show += configure
        window.events.closing += on_close
        webview.start(test, window if test else None, gui='edgechromium', private_mode=False,
                      storage_path=str(profile), icon=str(HERE/'zhixu.ico'),
                      localization={'windows.fileFilter.allFiles': '所有文件'})
    finally:
        try:
            if proc is not None:
                proc.stdin.close()
                proc.wait()
                proc.stdout.close()
        finally:
            kernel.CloseHandle(c.c_void_p(lock))


if __name__ == '__main__':
    try:
        if portable.ENABLED:
            portable.initialize()
        log_path = (portable.USER if portable.ENABLED else HERE)/'window.log'
        with log_path.open('a', encoding='utf-8', buffering=1) as log:
            sys.stdout = sys.stderr = log
            try:
                run()
            except Exception as error:
                traceback.print_exc()
                notice(f'{error}\n详细记录见 {log_path.parent.name}\\window.log。')
    except Exception as error:
        notice(f'无法创建本机数据目录。请完整解压到可写位置。\n{error}')
