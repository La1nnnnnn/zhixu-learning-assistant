"""Run from the isolated runtime. No personal files, installed preview or real model."""
import io, sys, json, time, traceback
from datetime import datetime
from pathlib import Path
from docx import Document

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'desktop'),str(root/'tools')]
import main, verify

name='citation_window_'+datetime.now().strftime('%Y%m%d_%H%M%S')
out=root/'validation'/name
out.mkdir()
verify.PORT=18761
verify.URL=f'http://127.0.0.1:{verify.PORT}'
report={}


def capture(w):
    from System import Action
    from System.IO import FileStream, FileMode
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat as Format
    with FileStream(str(out/'reader.png'),FileMode.Create) as stream:
        tasks=[]
        w.native.Invoke(Action(lambda:tasks.append(w.native.webview.CoreWebView2.CapturePreviewAsync(Format.Png,stream))))
        assert tasks[0].Wait(5000)


def run(w):
    try:
        assert w.events.loaded.wait(25)
        verify.PAGE_TOKEN=verify.page_token(verify.PORT)
        doc=Document()
        doc.add_heading('复习的方法',1)
        for i in range(12):
            doc.add_paragraph(f'第 {i+1} 次练习。合上资料，试着用自己的话复述本节内容。再翻开原文核对遗漏，记下一个新问题。')
        buf=io.BytesIO()
        doc.save(buf)
        raw='--ZXFIX\r\nContent-Disposition: form-data; name="file"; filename="学习方法.docx"\r\nContent-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n'.encode()+buf.getvalue()+b'\r\n--ZXFIX--\r\n'
        doc_id=verify.http('/documents/upload',raw,binary=True)['document']['id']
        verify.task('/documents/'+doc_id,'document','ready')
        js=w.run_js
        def wait(expr,t=8):
            try:return verify.wait_for(lambda:js(expr),t)
            except TimeoutError:raise AssertionError(expr)
        js("document.querySelector('.nav[data-page=learn]').click(); refresh()")
        wait("document.querySelector('#scope option[value=\""+doc_id+"\"]')!==null")
        js("$('scope').value='"+doc_id+"';$('question').value='如何复习和核对遗漏？';$('search').click()")
        wait("!!document.querySelector('#source-list summary')",30)
        js("window.first=document.querySelector('#source-list details');first.open=true")
        wait("!!first.querySelector('.excerpt')")
        assert js("first.innerText.includes('学习方法.docx')")
        js("first.querySelector('.citation-mark button').click()")
        assert js("first.innerText.includes('你已将 [S1]') && first.innerText.includes('取消标记')")
        js("first.open=false")
        wait("!first.querySelector('.excerpt')")
        js("first.open=true")
        wait("first.innerText.includes('取消标记')")
        js("window.expand=()=>first.querySelector('.citation-check > button').click();expand()")
        wait("first.querySelector('.citation-reader[open] .citation-body')?.innerText.includes('第 12 次练习')")
        report['same_excerpt_opened']=js("first.querySelector('.excerpt').textContent===first.querySelector('.citation-body').textContent")
        assert report['same_excerpt_opened']
        report['label']=js("first.querySelector('.citation-location').textContent")
        time.sleep(.35)
        capture(w)
        js("first.querySelector('.citation-reader .citation-mark button').click()")
        assert js("!first.querySelector('.citation-flagged')&&!first.innerText.includes('这部分内容无法核实')&&first.innerText.includes('已取消')")
        js("first.querySelector('.citation-reader').close()")
        wait("!first.querySelector('dialog')&&!!first.querySelector('.citation-mark button')")
        js("first.open=false")
        wait("!first.querySelector('.excerpt')")
        js("first.open=true")
        wait("first.innerText.includes('标记问题')&&!first.innerText.includes('取消标记')")
        report['mark_undo_reopen']=True
        js("""window.savedFetch=window.fetch;
            window.fetch=(url,opts)=>String(url).includes('/section?')?
                new Promise((_,reject)=>opts.signal.addEventListener('abort',()=>reject(new DOMException('timeout','AbortError')))):
                savedFetch(url,opts);expand()""")
        wait("first.innerText.includes('读取超时')",16)
        js("window.fetch=savedFetch;first.querySelector('.citation-body button').click()")
        wait("first.querySelector('.citation-body')?.textContent.includes('第 12 次练习')")
        report['timeout_retry']=True
        js("first.querySelector('.citation-reader').close()")
        wait("!first.querySelector('dialog')")
        js("window.fetch=(url,opts)=>String(url).includes('/section?')?Promise.resolve(new Response('{}',{status:403})):savedFetch(url,opts);expand()")
        wait("first.innerText.includes('受隐私权限限制')")
        assert js("!first.querySelector('.excerpt,dialog')&&!first.innerText.includes('学习方法')")
        report['denied_hidden']=True
        js("window.fetch=savedFetch;first.open=false")
        time.sleep(.3)
        js("first.open=true")
        wait("!!first.querySelector('.excerpt')")
        js("expand()")
        wait("!!document.querySelector('dialog[open] .citation-mark')")
        js("retireView('"+doc_id+"')")
        assert js("!document.querySelector('dialog[open] .citation-mark')&&!document.querySelector('#source-list .excerpt')")
        report['retire_hidden']=True
    except Exception:
        report['error']=traceback.format_exc()
        if w.events.loaded.is_set():
            report['page']=w.run_js("document.querySelector('#source-list')?.innerText.slice(-220)")
    finally:
        (out/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        print(json.dumps(report),flush=True)
        w.destroy()


print(name,flush=True)
main.run(name,verify.PORT,run)
assert 'error' not in report
