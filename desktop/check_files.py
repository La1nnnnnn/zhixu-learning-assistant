"""Windows-only checks using synthetic files and dialogs owned by this test window."""
import ctypes as c
from ctypes import wintypes as wt
import json, sys, time, traceback
from pathlib import Path
from datetime import datetime
root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'desktop'), str(root/'tools')]
import main, verify

name = 'desktop_files_'+datetime.now().strftime('%Y%m%d_%H%M%S')
out = root/'validation'/name
out.mkdir()
report = {}
verify.PORT = 18758
verify.URL = 'http://127.0.0.1:18758'
user = c.windll.user32
user.GetAncestor.restype = wt.HWND
user.GetDlgItem.restype = wt.HWND
user.FindWindowW.restype = wt.HWND
callback = c.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def controls(parent=None):
    found = []
    def visit(hwnd, param):
        cls = c.create_unicode_buffer(128)
        user.GetClassNameW(wt.HWND(hwnd), cls, len(cls))
        if user.IsWindowVisible(wt.HWND(hwnd)):
            found.append((hwnd,cls.value))
        return True
    if parent:
        user.EnumChildWindows(wt.HWND(parent), callback(visit),0)
    else:
        user.EnumWindows(callback(visit),0)
    return found


def own_dialog(owner):
    for h,cls in controls():
        if cls=='#32770' and user.GetAncestor(wt.HWND(h),3)==owner:
            return h


def choose(dialog, path=None):
    if path is None:
        user.PostMessageW(wt.HWND(dialog),0x10,0,0)
        return
    assert path.parent == out and path.resolve() == path
    def edit():
        return next((h for h,cls in controls(dialog) if cls=='Edit' and
                     user.GetDlgCtrlID(wt.HWND(h)) in (1001,1148,1152)),None)
    field = verify.wait_for(edit,4)
    assert user.SendMessageW(wt.HWND(field),12,0,str(path))
    time.sleep(.2)
    user.PostMessageW(wt.HWND(dialog),0x111,1,wt.HWND(user.GetDlgItem(wt.HWND(dialog),1)))


def files(w):
    owner = None
    try:
        assert w.events.loaded.wait(20)
        from System import Action
        from System.Drawing import Bitmap, Graphics, Brushes, Font, Color
        from System.Drawing.Imaging import ImageFormat
        verify.PAGE_TOKEN = verify.page_token(verify.PORT)
        owner = user.FindWindowW(None,w.title)
        assert owner
        js = w.run_js
        def gesture(expression):
            # Run on the test window's own WebView2. No remote debugging port.
            def send():
                w.native.webview.CoreWebView2.CallDevToolsProtocolMethodAsync(
                    'Runtime.evaluate',json.dumps(dict(expression=expression,userGesture=True)))
            w.native.Invoke(Action(send))
        def dialog():
            return verify.wait_for(lambda:own_dialog(owner),7)
        def click(text):
            gesture("[...document.querySelectorAll('.local-export button')].find(b=>b.textContent==="+json.dumps(text)+").click()")
        js("document.querySelector('.nav[data-page=library]').click()")
        time.sleep(.7)
        image = out/'offline-ocr.png'
        bmp = Bitmap(1000,240)
        g = Graphics.FromImage(bmp)
        g.Clear(Color.White)
        font = Font('Microsoft YaHei',42)
        g.DrawString('学习计划 2026',font,Brushes.Black,40.0,50.0)
        bmp.Save(str(image),ImageFormat.Png)
        g.Dispose()
        font.Dispose()
        bmp.Dispose()
        gesture("document.querySelector('#files').click()")
        choose(dialog(),image)
        docs = verify.wait_for(lambda:verify.http('/documents')['documents'],10)
        doc = docs[0]['id']
        result = verify.task('/documents/'+doc,'document','partial')
        report['file_open_ocr'] = result['document']['status']
        ocr=json.loads((root/'lab'/name/'jobs'/doc/'ocr-results.json').read_text(encoding='utf-8-sig'))
        report['ocr_text']=' '.join(line['text'] for item in ocr for line in item.get('lines',[]))
        assert '学习计划2026' in report['ocr_text'].replace(' ','')
        js("LocalExport.open('original',"+json.dumps(doc)+")")
        verify.wait_for(lambda:js("!!document.querySelector('.local-export .export-target strong')"),6)
        click('选择文件夹')
        try:
            choose(dialog())
            verify.wait_for(lambda:js("document.querySelector('.export-status').textContent.startsWith('已取消选择')"),5)
            report['folder_cancel'] = True
        except TimeoutError:
            report['folder_status']=js("document.querySelector('.export-status').textContent")
        click('改用浏览器下载')
        verify.wait_for(lambda:js("document.querySelector('.local-export > .trace-controls button.primary')?.textContent==='确认下载'"),5)
        click('确认下载')
        saved = out/'verified-copy.png'
        try:
            choose(dialog(),saved)
        except TimeoutError:
            report['status']=js("document.querySelector('.local-export')?.innerText")
            raise
        verify.wait_for(lambda:saved.is_file() and image.read_bytes()==saved.read_bytes(),10)
        report['download_identical'] = True
        click('选择已下载文件核对')
        choose(dialog(),saved)
        verify.wait_for(lambda:js("document.querySelector('.export-status').textContent.includes('已核对文件大小与内容')"),8)
        report['receipt_verified']=True
        click('完成')
        time.sleep(.4)
        gesture("navigator.permissions.query({name:'clipboard-write'}).then(p=>window.zxClip=p.state).catch(()=>window.zxClip='unavailable')")
        report['clipboard_write_permission']=verify.wait_for(lambda:js('window.zxClip'),4)
        directory=out/'verified-folder'
        directory.mkdir()
        js("LocalExport.open('original',"+json.dumps(doc)+")")
        verify.wait_for(lambda:js("!!document.querySelector('.local-export .export-target strong')"),6)
        click('选择文件夹')
        folder_dialog=dialog()
        choose(folder_dialog,directory)
        time.sleep(.8)
        if own_dialog(owner)==folder_dialog:
            report['folder_navigation']=True
            user.PostMessageW(wt.HWND(folder_dialog),0x111,1,wt.HWND(user.GetDlgItem(wt.HWND(folder_dialog),1)))
            time.sleep(.6)
        import clr
        sys.path.append(r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\WPF')
        clr.AddReference('UIAutomationClient')
        clr.AddReference('UIAutomationTypes')
        from System.Windows.Automation import AutomationElement as AE, TreeScope, Condition, ControlType, InvokePattern
        from System import IntPtr
        def permission():
            for hwnd,cls in controls():
                if user.GetAncestor(wt.HWND(hwnd),3)!=owner:
                    continue
                popup=AE.FromHandle(IntPtr(hwnd))
                elements=list(popup.FindAll(TreeScope.Subtree,Condition.TrueCondition))
                names=[e.Current.Name for e in elements]
                report.setdefault('prompts',[]).append([cls,[n[:120] for n in names if n and
                    any(word in n for word in ['允许','文件夹','保存更改','verified-folder','编辑','访问','查看','Allow','Edit files'])][:12]])
                if not any(directory.name in n for n in names):
                    continue
                for e in elements:
                    if e.Current.ControlType==ControlType.Button and e.Current.Name.startswith(('允许','编辑文件','查看文件','保存更改','Allow','Edit files','View files','准许','仅此一次','此次允许','在本次访问期间允许','查看此','编辑此','选择文件夹(&')):
                        e.GetCurrentPattern(InvokePattern.Pattern).Invoke()
                        time.sleep(.4)
                        return
        time.sleep(.8)
        permission()
        verify.wait_for(lambda:js("document.querySelector('.export-target strong').textContent.startsWith('verified-folder /')"),8)
        click('确认保存')
        time.sleep(.5)
        permission()
        verify.wait_for(lambda:js("document.querySelector('.export-status').textContent.includes('已核对文件大小与内容')"),10)
        assert (directory/image.name).read_bytes() == image.read_bytes()
        report['folder_verified']=True
        click('完成')
        time.sleep(.4)
    except Exception:
        report['error']=traceback.format_exc()
        if w.events.loaded.is_set():
            report['page']=w.run_js("document.querySelector('.local-export')?.innerText")
    finally:
        print(json.dumps(report),flush=True)
        (out/'files.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        if owner and own_dialog(owner):
            choose(own_dialog(owner))
            time.sleep(.4)
        if w.events.loaded.is_set():
            w.run_js("document.querySelectorAll('dialog[open]').forEach(d=>d.close())")
        w.destroy()


print(name,flush=True)
main.run(name,verify.PORT,files)
assert 'error' not in report
