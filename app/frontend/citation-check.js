/* A mark belongs to one result and one verified citation, never to the whole file. */
window.CitationCheck=(()=>{
  async function controls(source,result,label,area,live){
    const host=node('div',undefined,'citation-mark');
    const text=node('p',undefined,'small');
    text.setAttribute('role','status');
    const action=LocalCheck.button('标记问题',toggle);
    const id=JSON.stringify([libraryKey,result,sourceOwner(source),source.source_id,source.location,source.text]);
    const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(id));
    const key='zhixu-flag:'+Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('');
    let marked=false;
    function render(cancelled=false){
      action.textContent=marked?'取消标记':'标记问题';
      action.setAttribute('aria-pressed',String(marked));
      action.setAttribute('aria-description',label);
      if(live())area.classList.toggle('citation-flagged',marked);
      text.textContent=marked?'你已将 '+label+' 标为「这部分内容无法核实」。仅本机可见，未提交反馈。':
        (cancelled?'已取消 '+label+' 的标记。':'标记只用于提醒自己复核这条引用。');
    }
    function toggle(){
      try{
        if(marked)localStorage.removeItem(key);else localStorage.setItem(key,'1');
        marked=!marked;render(!marked);
      }catch{text.textContent='标记未更新，请检查本机存储权限。'}
    }
    host.append(action,text);
    try{marked=localStorage.getItem(key)==='1';render()}
    catch{action.disabled=true;text.textContent='无法读取本机标记。'}
    return host;
  }

  async function read(path,signal,options={}){
    const timer=new AbortController();
    const abort=()=>timer.abort();
    const timeout=setTimeout(abort,12000);
    signal.addEventListener('abort',abort,{once:true});
    try{return await api(path,{...options,signal:timer.signal})}
    finally{clearTimeout(timeout);signal.removeEventListener('abort',abort)}
  }

  function reader(area,source,data,label,mark,live,deny){
    const expand=LocalCheck.button('查看完整原文',open);
    const path='/documents/'+encodeURIComponent(sourceOwner(source))+'/section?location='+encodeURIComponent(source.location);
    area.append(expand);
    let requestId;
    function open(){
      if(!live()||area.querySelector('dialog'))return;
      const box=node('dialog',undefined,'citation-reader');
      box.setAttribute('aria-label','引用原文');
      const heading=node('h2','引用原文');
      const close=LocalCheck.button('关闭',()=>box.close());
      const header=node('div',undefined,'citation-head');
      header.append(heading,close);
      const where=node('p',data.filename+' · '+label,'citation-location');
      const body=node('div',undefined,'citation-body');
      body.tabIndex=0;
      const status=node('p',undefined,'small');
      status.setAttribute('role','status');
      const footer=node('div',undefined,'citation-foot');
      const cancel=new AbortController();
      const current=()=>live()&&box.open&&box.isConnected;
      function dismiss(){
        cancel.abort();
        if(footer.contains(mark)&&live())area.append(mark);
        box.remove();
      }
      box.onclose=dismiss;
      box.append(header,where,status,body,footer);
      area.append(box);
      box.showModal();
      close.focus();
      async function load(){
        if(!current())return;
        status.textContent='正在读取引用所在的原文…';
        body.replaceChildren();
        try{
          requestId??=crypto.randomUUID().replaceAll('-','');
          const response=await read(path,cancel.signal,json({request_id:requestId}));
          if(!current())return;
          const section=response.section;
          if(!section?.text||section.location!==(data.context_location||data.location)||
             (!source.truncated&&section.text!==data.text)){
            box.close();deny(404);return;
          }
          status.textContent=section.truncated?'本处原文共 '+section.total_chars+' 字，已显示前 '+section.text.length+' 字。其余内容请查看原件。':
            '本处原文共 '+section.total_chars+' 字，仅展示引用所在范围。';
          body.textContent=section.text;
          body.scrollTop=0;
          footer.append(mark);
        }catch(error){
          if(!current())return;
          if([400,403,404,410].includes(error.status)){
            box.close();deny(error.status);return;
          }
          status.textContent=error.name==='AbortError'?'读取超时，请重试。':'暂时无法读取原文，请重试。';
          body.append(LocalCheck.button('重新读取原文',load),LocalCheck.help('search'));
        }
      }
      load();
    }
  }

  function bind(detail,source,result,quiz=false){
    const owner=sourceOwner(source),chunk=source.chunk_id||source.id||(quiz?source.source_id:null);
    const area=node('div',undefined,'citation-check');
    detail.append(area);
    const summary=detail.querySelector('summary');
    let request;
    const clear=()=>{
      request?.abort();
      area.querySelector('dialog[open]')?.close();
      area.replaceChildren();
      area.classList.remove('citation-flagged');
    };
    function deny(status){
      clear();
      if(!quiz)summary.textContent='资料引用';
      area.textContent=status===403?'受隐私权限限制，无法查看该资料。':
        status===410?'原资料已删除，无法查看原文。':'无法核对原文位置或内容，请重新检索。';
    }
    async function verify(){
      clear();
      if(!detail.open)return;
      if(!owner||!chunk||!source.location){deny(404);return}
      request=new AbortController();
      const {signal}=request;
      const live=()=>!signal.aborted&&detail.isConnected&&detail.open&&!removedMaterials.has(owner);
      area.append(node('p','正在核对原文…','small'));
      try{
        const data=await read('/documents/'+encodeURIComponent(owner)+'/citations/'+encodeURIComponent(chunk)+(quiz?'?quiz=1':''),signal);
        if(!live())return;
        if(data.location!==source.location||data.text!==source.text){deny(404);return}
        const location=data.context_location||data.location;
        const label=(quiz?'本题引用':'['+source.source_id+']')+' · '+location;
        const mark=await controls(source,result,label,area,live);
        if(!live())return;
        if(!quiz)summary.textContent='['+source.source_id+'] '+data.filename;
        area.replaceChildren(node('small',(quiz?data.filename+' · ':'')+location+' · '+(source.kind==='ocr'?'图片文字识别':'原生文字')));
        if(data.section_title)area.append(node('small',data.section_title));
        area.append(node(quiz?'pre':'div',data.text,quiz?'quiz-source':'excerpt'));
        if(!quiz&&source.section_available){
          if(source.truncated)area.append(node('small','当前为命中位置附近的节选。'));
          reader(area,source,data,label,mark,live,deny);
        }
        area.append(mark);
      }catch(e){
        if(!live())return;
        if([400,403,404,410].includes(e.status)){deny(e.status);return}
        area.replaceChildren(node('p',e.name==='AbortError'?'核对原文超时，请重试。':'当前无法查阅，可先做本地检查。'),
          LocalCheck.button('重新核对',verify),LocalCheck.help('search'));
      }
    }
    detail.addEventListener('toggle',()=>{if(detail.open)verify();else clear()});
  }
  return {bind};
})();
