"""Three real WebView2 launches, one synthetic lab, offline fixture only."""
from pathlib import Path
from datetime import datetime
import json, subprocess, sys, time, traceback

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'desktop'),str(root/'tools')]
import main,verify

stage=int(sys.argv[2]) if len(sys.argv)>1 else 1
name=sys.argv[1] if stage>1 else 'reminder_'+datetime.now().strftime('%Y%m%d_%H%M%S')
assert name.startswith('reminder_') and name[9:].replace('_','').isdigit()
out=root/'validation'/name
out.mkdir(exist_ok=stage>1)
verify.PORT=18764
verify.URL='http://127.0.0.1:18764'
results={}


def capture(w):
    from System import Action
    from System.IO import FileStream,FileMode
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat as Format
    with FileStream(str(out/'reminder.png'),FileMode.Create) as stream:
        tasks=[]
        w.native.Invoke(Action(lambda:tasks.append(w.native.webview.CoreWebView2.CapturePreviewAsync(Format.Png,stream))))
        assert tasks[0].Wait(5000)


def test(w):
    js=w.run_js
    try:
        assert w.events.loaded.wait(24)
        verify.PAGE_TOKEN=verify.page_token(verify.PORT)
        def wait(expr):
            try: verify.wait_for(lambda:js(expr),7)
            except TimeoutError:raise AssertionError(expr)
        def ask(number):
            wait("!$('send').disabled")
            js("$('scope').value='general';$('question').value='请介绍学习方法"+str(number)+"';$('send').click()")
        def dialog():
            wait("!!document.querySelector('dialog.online-confirm[open] .question-reminder')")
            assert js("document.querySelector('.question-reminder input:checked').value")=='always'
        def select(mode):
            js("document.querySelector('.question-reminder [value="+mode+"]').click()")
        def close(yes):
            cls='primary' if yes else 'secondary'
            js("document.querySelector('.online-confirm ."+cls+"').click()")
            wait("!document.querySelector('.online-confirm')&&!$('send').disabled")
        def arrived(n):
            wait("!$('send').disabled && document.querySelectorAll('.message.assistant .online-cost').length==="+str(n))
            assert js("!document.querySelector('.online-confirm')")
        js("document.querySelector('.nav[data-page=learn]').click()")
        wait("!!$('scope').querySelector('option[value=general]')")
        time.sleep(.5)
        if stage==1:
            ask(1);dialog();select('never');close(False)
            assert js("!document.querySelector('.restore-question-reminder')")
            assert not verify.http('/conversations')['conversations']
            results['cancel_did_not_send_or_remember']=True
            ask(2);dialog();close(True);arrived(1)
            ask(3);dialog();select('restart')
            time.sleep(.25)
            capture(w)
            close(True);arrived(2)
            ask(4);arrived(3)
            results['default_and_session']=True
            js('window.beforeRefresh=true;location.reload()')
            wait("!window.beforeRefresh && !!document.querySelector('.restore-question-reminder') && document.readyState==='complete'")
            results['session_after_reload']=True
        if stage==2:
            ask(5);dialog();select('never');close(True);arrived(1)
            results['restart_prompted']=True
            ask(6);arrived(2)
            results['never_skipped']=True
        if stage==3:
            ask(7);arrived(1)
            results['persistent_across_restart']=True
            doc=verify.upload('复习方法','主动回忆练习。试着复述，核对遗漏。')
            js("authorizeOnline('/assessments',{confirmed:true,document_id:'"+doc+"',question_count:5, request_id:crypto.randomUUID()})")
            wait("!!document.querySelector('dialog.online-confirm[open]')")
            assert js("!document.querySelector('.question-reminder')")
            close(False)
            results['quiz_still_confirmed']=True
            js("refresh()")
            wait("!!document.querySelector('#scope option[value=\""+doc+"\"]')")
            js("$('scope').value='"+doc+"';$('question').value='如何主动回忆？';$('question').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}))")
            arrived(2)
            results['document_question_enter']=True
            js("document.querySelector('.restore-question-reminder').click()")
            ask(8);dialog();close(False)
            results['restore']=True
            ask(9);dialog();select('never');close(True);arrived(3)
            # Only mock the settings form. No service configuration is actually saved.
            js("""window.realFetch=window.fetch;
                window.fetch=(path,opts)=>path==='/api/settings/llm'?
                  Promise.resolve(new Response(JSON.stringify({settings:{
                    configured:true,model:'offline-fixture',locked_fields:[],
                    base_url:'http://127.0.0.1:1/'+(opts.method==='PUT'?'v2':'v1')
                  }}))):realFetch(path,opts);
                $('api-settings-open').click()""")
            wait("!$('api-settings-save').disabled")
            js("$('api-settings-base-url').value='http://127.0.0.1:1/v2';$('api-settings-save').click()")
            wait("!$('api-settings-dialog').open&&!document.querySelector('.restore-question-reminder')")
            js("window.fetch=realFetch")
            ask(10);dialog();close(False)
            results['same_host_path_change']=True
    except Exception:
        results['error']=traceback.format_exc()
        if w.events.loaded.is_set():
            results['page']=js("document.querySelector('#page-learn')?.innerText.slice(-350)")
    finally:
        print(json.dumps(results),flush=True)
        (out/f'run{stage}.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
        w.destroy()


print(name,stage,flush=True)
main.run(name,verify.PORT,test)
assert 'error' not in results
if stage<3:
    subprocess.run([sys.executable,'-B',__file__,name,str(stage+1)],check=True,timeout=120)
