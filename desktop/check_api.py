"""Verify the user-facing form and live transport only against a local stub, in a fresh test profile."""
import json, os, sys, time, threading, traceback, subprocess, uuid
from pathlib import Path
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'desktop'),str(root/'tools')]
import main, verify
verify.PORT=18762
verify.URL='http://127.0.0.1:18762'
calls=[]
fake='synthetic-local-settings-only'
report={}


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        calls.append(self.path=='/v1/chat/completions' and
                     self.headers.get('Authorization')=='Bearer '+fake and
                     body.get('model')=='fixture-chat' and 'thinking' not in body)
        raw=json.dumps({'choices':[{'message':{'content':'本机模拟响应'}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def capture(w):
    from System import Action
    from System.IO import FileStream,FileMode
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat as Format
    with FileStream(str(out/'api.png'),FileMode.Create) as stream:
        tasks=[]
        w.native.Invoke(Action(lambda:tasks.append(w.native.webview.CoreWebView2.CapturePreviewAsync(Format.Png,stream))))
        assert tasks[0].Wait(5000)


def check(w):
    try:
        assert w.events.loaded.wait(25)
        verify.PAGE_TOKEN=verify.page_token(verify.PORT)
        js=w.run_js
        def wait(expr):
            try:verify.wait_for(lambda:js(expr),10)
            except TimeoutError:raise AssertionError(expr)
        def form():
            js("$('api-settings-open').click()")
            wait("$('api-settings-dialog').open && !$('api-settings-key').disabled && !$('api-settings-save').disabled")
            assert js("!$('api-settings-model').disabled && !$('api-settings-base-url').disabled && !$('api-settings-key').value")
        def submit():
            js("$('api-settings-save').click()")
            wait("!$('api-settings-dialog').open")
        def settings():
            value=verify.http('/settings/llm')['settings']
            assert not value['locked_fields'] and 'api_key' not in value and fake not in str(value)
            return value

        form()
        state=settings()
        assert state['storage']=='windows-user'
        report['editable']=True
        if restarted:
            assert state['configured'] and state['model']=='fixture-chat'
            assert js("$('api-settings-model').value==='fixture-chat'")
            report['configured_restart_no_echo']=True
            return
        assert not state['configured'] and state['model']=='deepseek-flash'
        assert state['base_url']=='https://api.deepseek.com'
        time.sleep(.25)
        capture(w)
        js("document.querySelector('.api-settings-close').click()")
        payload=dict(scope='general',message='本机验证',request_id=uuid.uuid4().hex,new_chat=True)
        path='/conversations/'+uuid.uuid4().hex+'/messages'
        from http.client import HTTPConnection
        conn=HTTPConnection('127.0.0.1',verify.PORT,timeout=4)
        conn.request('POST','/api/online/preview',json.dumps(dict(path=path,payload=payload)),
                     {'Origin':verify.URL,'X-Zhixu-Page':verify.PAGE_TOKEN,'Content-Type':'application/json'})
        denied=conn.getresponse()
        assert denied.status==400 and '配置在线服务' in json.load(denied)['error']
        conn.close()
        assert verify.http('/documents')['documents']==[]
        report['local_without_key']=True
        form()
        js("document.querySelector('.api-settings-advanced').open=true;$('api-settings-key').value='synthetic-first-key';"+
           "$('api-settings-base-url').value='"+endpoint+"';$('api-settings-base-url').dispatchEvent(new Event('input'));"+
           "$('api-settings-model').value='fixture-chat';$('api-settings-save').click()")
        wait("!$('api-settings-error').hidden")
        assert not settings()['configured']
        report['provider_change_guard']=True
        js("$('api-settings-confirm-endpoint').click()")
        submit()
        assert settings()['configured']
        form()
        js("$('api-settings-key').value='"+fake+"'")
        submit()
        form()
        submit()
        state=settings()
        assert state['base_url']==endpoint and state['model']=='fixture-chat'
        assert fake.encode() not in (root/'lab'/name/'private/api.bin').read_bytes()
        assert not calls
        report['protected_save_replace_blank']=True
        report['calls_on_save']=len(calls)
        info=verify.http('/online/preview',dict(path=path,payload=payload))
        assert info['host']=='127.0.0.1' and info['model']=='fixture-chat'
        verify.http('/online/cancel',dict(ticket=info['ticket']))
        assert not calls
        report['cancel_no_call']=True
        res=verify.http(path,payload,approve=True)
        assert res['reply']=='本机模拟响应' and calls==[True]
        report['confirmed_local_stub_calls']=len(calls)
    except Exception:
        report['error']=traceback.format_exc()
        if w.events.loaded.is_set():
            report['ui']=w.run_js("document.querySelector('#api-settings-error')?.innerText")
    finally:
        print(json.dumps(report),flush=True)
        (out/('restart.json' if restarted else 'test.json')).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
        w.destroy()


restarted=len(sys.argv)>1
name=sys.argv[1] if restarted else 'desktop_api_test_'+datetime.now().strftime('%Y%m%d_%H%M%S')
assert name.startswith('desktop_api_test_') and name.removeprefix('desktop_api_test_').replace('_','').isdigit()
out=root/'validation'/name
out.mkdir(exist_ok=restarted)
print(name,flush=True)
os.environ['LLM_API_KEY']='synthetic-ignored-environment'
if restarted:
    main.run(name,verify.PORT,check,settings_test=True)
else:
    with HTTPServer(('127.0.0.1',0),Stub) as server:
        endpoint='http://127.0.0.1:'+str(server.server_port)+'/v1'
        threading.Thread(target=server.serve_forever,daemon=True).start()
        main.run(name,verify.PORT,check,settings_test=True)
        server.shutdown()
    if 'error' not in report:
        subprocess.run([sys.executable,'-B',__file__,name],check=True,timeout=90)
assert 'error' not in report
