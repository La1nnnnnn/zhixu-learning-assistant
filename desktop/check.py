"""Run with _runtime/python.exe -B desktop/check.py, then pass its lab name to test restart."""
from pathlib import Path
import os, sys, time, json, socket, sqlite3, traceback, threading
from datetime import datetime

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'desktop'), str(root/'tools')]
import main, verify

name = sys.argv[1] if len(sys.argv)>1 else 'desktop_check_'+datetime.now().strftime('%Y%m%d_%H%M%S')
assert name.startswith('desktop_check_') and name[14:].replace('_','').isdigit()
restart = len(sys.argv)>1
out = root/'validation'/name
data = verify.check_paths(name)
assert data.exists() == restart
out.mkdir(exist_ok=restart)
report = {}
verify.PORT = 18757
verify.URL = 'http://127.0.0.1:18757'


def capture(w):
    from System import Action
    from System.IO import FileStream, FileMode
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat as Format
    stream = FileStream(str(out/'home.png'), FileMode.Create)
    pending = []
    try:
        w.native.Invoke(Action(lambda: pending.append(
            w.native.webview.CoreWebView2.CapturePreviewAsync(Format.Png, stream))))
        assert pending[0].Wait(5000)
    finally:
        stream.Dispose()


def perform(w):
    try:
        assert w.events.loaded.wait(25)
        js = w.run_js
        verify.PAGE_TOKEN = verify.page_token(verify.PORT)
        assert w.gui.renderer == 'edgechromium'
        report['engine'] = w.gui.renderer
        report['health'] = main.health(verify.PORT, data)['model_ready']
        assert js("location.origin") == verify.URL
        assert js("typeof navigator.clipboard.writeText") == 'function'
        report['picker'] = js("typeof showDirectoryPicker")
        assert main.single(w.title, name) is None
        report['single_instance'] = True
        if restart:
            assert js("localStorage.getItem('zx-check')")=='saved'
            assert js("sessionStorage.getItem('zx-check')") is None
            assert len(verify.http('/documents')['documents']) >= 2
            report['reopen'] = True
            return
        js("localStorage.setItem('zx-check','saved');sessionStorage.setItem('zx-check','temporary')")
        time.sleep(.6)
        capture(w)
        w.maximize()
        assert w.events.maximized.wait(4)
        w.restore()
        w.minimize()
        assert w.events.minimized.wait(4)
        w.restore()
        report['window_controls'] = True
        report['pages'] = []
        for page in ['home','learn','quiz','progress','reports','library']:
            js("document.querySelector('.nav[data-page="+page+"]').click()")
            verify.wait_for(lambda:js("document.getElementById('page-"+page+"').classList.contains('active')"),5)
            report['pages'].append(page)
            time.sleep(.36)
        f = verify.seed('a')
        report['study'] = dict(quiz=f['score'],sources=f['sources'],weekly=True,notes=True)
        js("""(()=>{
            for(const mode of ['drop','input']){
                const transfer = new DataTransfer();
                transfer.items.add(new File(['合成资料：主动回忆与自测。'+mode],mode+'.txt',{type:'text/plain'}));
                if(mode==='drop')document.querySelector('#dropzone').dispatchEvent(
                  new DragEvent('drop',{dataTransfer:transfer,cancelable:true,bubbles:true}));
                else{let input=document.querySelector('#files');input.files=transfer.files;input.dispatchEvent(new Event('change'))}
            }
        })()""")
        verify.wait_for(lambda:len([d for d in verify.http('/documents')['documents'] if d['status']=='ready'])==4,35)
        report['synthetic_file_events'] = True
        js("LocalExport.open('original',"+json.dumps(f['doc'])+")")
        verify.wait_for(lambda:js("!!document.querySelector('.local-export .export-target strong')"),5)
        assert js("!!document.querySelector('.local-export button.primary:disabled')")
        js("document.querySelector('.local-export > .trace-controls button').click()")
        verify.wait_for(lambda:js("!document.querySelector('.local-export')"),5)
        report['export_preview_cancel'] = True
        js("window.location.reload()")
        time.sleep(1)
        assert js("sessionStorage.getItem('zx-check')")=='temporary'
        report['reload'] = True
    except Exception:
        report['error'] = traceback.format_exc()
    finally:
        print(json.dumps(report), flush=True)
        if w.events.loaded.is_set():
            w.run_js("document.querySelectorAll('dialog[open]').forEach(d=>d.close())")
        w.destroy()


print(name, flush=True)
main.run(name,verify.PORT,perform)
with socket.socket() as s:
    s.bind(('127.0.0.1',verify.PORT))
report['port_released'] = True
with sqlite3.connect(data/'learning.db') as db:
    assert db.execute('pragma quick_check').fetchone()[0]=='ok'
report['db_ok'] = True
(out/('restart.json' if restart else 'check.json')).write_text(json.dumps(report,indent=2),encoding='utf8')
assert 'error' not in report, report
print('PASS',name)
