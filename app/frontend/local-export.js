/* R-10. Keep destination handles and pending checks in this tab only. */
const LocalExport=(()=>{
  const titles={feedback:'脱敏报告',original:'资料原件',weekly:'学习周报',log:'资料追踪日志'};
  const pending=new Map(),receipts=new Map();
  // Only the operation and verified digest survive a same-tab reload. No paths or handles.
  function remember(key,data){
    if(data)receipts.set(key,data);else receipts.delete(key);
    try{
      if(data)sessionStorage.setItem(key,JSON.stringify(data));else sessionStorage.removeItem(key);
    }catch{}
  }
  function recall(key){
    if(receipts.has(key))return receipts.get(key);
    try{return JSON.parse(sessionStorage.getItem(key))}catch{return null}
  }
  let active=null;
  function button(label,action,style='secondary'){
    const b=node('button',label,style);
    b.type='button';b.onclick=action;return b;
  }
  async function matches(file,meta){
    if(file.size!==meta.size)return false;
    const hash=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());
    return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('')===meta.digest;
  }
  async function newFile(directory,name){
    // Never request a writer for an existing destination.
    try{
      await directory.getFileHandle(name);
      throw Error('exists');
    }catch(e){if(e.name!=='NotFoundError')throw e}
    const handle=await directory.getFileHandle(name,{create:true});
    if((await handle.getFile()).size)throw Error('exists');
    return handle;
  }
  async function open(kind,id,local){
    if(active)return;
    const key=kind+'/'+id,path='/exports/'+key+'/';
    const box=node('dialog',undefined,'trace-confirm local-export');
    box.setAttribute('aria-label','导出'+titles[kind]);
    const heading=node('h2','导出'+titles[kind]),preview=node('div'),target=node('div',undefined,'export-target');
    const status=node('p','正在读取本次内容…','export-status'),actions=node('div',undefined,'trace-controls');
    status.setAttribute('role','status');
    const body=node('div',undefined,'export-body');
    body.append(preview,target);
    box.append(heading,body,status,actions);
    document.body.append(box);box.showModal();
    let task=pending.get(key)||{operation:crypto.randomUUID().replaceAll('-','')};
    let busy=false,retired=false,directory=null,download=false,base,ext;
    const post=async(step,params={})=>{
      if(kind!=='feedback')return api(path+step,json({operation:task.operation,version:task.version,...params}));
      const text=local();
      if(!text)throw Error('unsafe');
      const bytes=new TextEncoder().encode(text);
      const hash=await crypto.subtle.digest('SHA-256',bytes);
      const digest=Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('');
      if(step!=='preview'&&task.version!==digest)throw Error('unsafe');
      return {text,version:digest,digest,size:bytes.length,filename:'知序-脱敏报告.md',scope:'仅本机留存，未发送给维护者'};
    };
    const cancelEvent=e=>e.preventDefault();
    const close=()=>{box.close();box.remove();active=null};
    const message=text=>{status.textContent=text};
    const lock=value=>{
      busy=value;
      for(const el of box.querySelectorAll('button,input'))el.disabled=value;
    };
    const receiptKey='export-receipt:'+libraryKey+':'+id;
    async function record(result,reason){
      if(kind!=='original')return;
      try{await post('result',{result,reason});return true}
      catch{if(box.open)status.append(' 资料操作记录未确认。')}
    }
    async function cancel(){
      if(busy)return;
      lock(true);await record('cancelled');close();toast('已取消保存。');
    }
    function invalid(text='资料或范围已变化，请返回原页面重新核对。'){
      retired=true;preview.replaceChildren();target.replaceChildren();
      message(text);actions.replaceChildren(button('返回',close));box.oncancel=close;
    }
    function retire(){
      retired=true;preview.replaceChildren();target.replaceChildren();
      if(!busy)invalid();
    }
    active={kind,id,retire};
    box.oncancel=e=>{e.preventDefault();if(!busy)cancel()};
    const guard=()=>{if(retired||!box.open)throw Error('stale')};
    function unknown(){
      pending.set(key,task);
      lock(false);box.oncancel=close;
      const check=button(task.handle?'重新核对原文件':'选择已下载文件核对',()=>{
        if(task.handle)return verify();
        const input=node('input');input.type='file';
        input.onchange=()=>{if(input.files.length&&box.open)verify(input.files[0])};
        input.click();
      },'primary');
      actions.replaceChildren(button('停止等待',close),...(kind==='feedback'?[]:[LocalCheck.help('export','F4')]),check);
      if(retired){preview.replaceChildren();target.replaceChildren()}
      else target.replaceChildren(node('strong',task.destination));
      message('保存结果未确认。只核对本次文件，不会再次写入。停止等待后可在本页原入口继续核对。');
    }
    async function sendReceipt(data){
      box.oncancel=cancelEvent;
      actions.replaceChildren();
      message('已保存到本机。正在核对操作记录…');
      try{
        await api(path+'result',json(data));
        remember(receiptKey,null);
        message('已保存到本机。已核对文件大小与内容，已导出文件由你管理。');
        actions.append(button('完成',close,'primary'));
      }catch{
        message('已保存到本机。资料操作记录未确认。可补记本次结果，不会再次保存文件。');
        actions.append(button('稍后补记',close),button('补记结果',()=>sendReceipt(data),'primary'));
      }
      box.oncancel=close;
    }
    async function success(){
      pending.delete(key);actions.replaceChildren();target.replaceChildren();preview.replaceChildren();
      message('已保存到本机。已核对文件大小与内容，已导出文件由你管理。');
      if(kind==='original'){
        const receipt={operation:task.operation,digest:task.digest,result:'ok'};
        remember(receiptKey,receipt);
        return sendReceipt(receipt);
      }
      actions.append(button('完成',close,'primary'));box.oncancel=close;
    }
    async function verify(file){
      lock(true);box.oncancel=cancelEvent;message('正在核对文件内容…');
      try{
        const saved=file||await task.handle.getFile();
        if(await matches(saved,task))return await success();
        if(file){
          unknown();message('所选文件与本次内容不一致。保存结果未确认，请重新选择实际下载的文件。');return;
        }
      }catch{unknown();return}
      pending.delete(key);
      await failure('保存内容与预览不一致。请检查目标文件，再换位置或修改文件名。','mismatch');
    }
    async function failure(reason,code){
      message('保存失败。'+reason+' 原内容仍可查看。');
      await record('failed',code);
      if(retired)return invalid();
      lock(false);
      box.oncancel=close;
      actions.replaceChildren(button('退出',close),...(kind==='feedback'?[]:[LocalCheck.help('export','F3')]),button('重新核对',()=>review(true),'primary'));
    }
    function destination(){
      if(download)return '浏览器下载位置 · '+task.filename;
      return directory?directory.name+' / '+base.value.trim()+ext:'尚未选择文件夹';
    }
    function controls(){
      const confirm=button(download?'确认下载':'确认保存',save,'primary');
      confirm.disabled=!download&&!directory;
      actions.replaceChildren(button('取消',cancel),confirm);
      const label=node('strong',destination());
      const update=()=>{label.textContent=destination();message('请重新核对文件名和保存位置，再确认本次保存。')};
      target.replaceChildren(node('span','保存位置','small'),label);
      const options=node('div',undefined,'trace-controls');
      if(directory&&!download){
        const name=node('label','文件名 ');
        name.append(base,node('span',ext));target.append(name);base.oninput=update;
      }
      if(typeof window.showDirectoryPicker==='function'){
        options.append(button(directory?'更换文件夹':'选择文件夹',async()=>{
          lock(true);
          try{
            const next=await window.showDirectoryPicker({mode:'readwrite'});
            guard();directory=next;download=false;controls();update();
          }catch(e){
            directory=null;download=false;controls();
            message(e.name==='AbortError'?'已取消选择，未创建文件。':'无法访问文件夹，请检查写入权限或选择其他位置。');
          }finally{lock(false);if(retired)invalid();else controls()}
        }));
      }
      if(!download)options.append(button('改用浏览器下载',()=>{
        directory=null;download=true;controls();message('请核对浏览器的下载位置和建议文件名，再确认下载。');
      },'text-button'));
      target.append(options,node('p',download?
        '位置由浏览器设置或下载窗口决定，知序无法读取完整路径。下载后需手动选择文件核对。':
        '仅显示所选文件夹名称。请在系统窗口核对完整路径，已有同名文件不会被覆盖。','small'));
    }
    async function review(retry=false){
      busy=true;box.oncancel=cancelEvent;
      actions.replaceChildren();preview.replaceChildren();target.replaceChildren();message('正在核对导出内容…');
      try{
        const meta=await post('preview');
        guard();
        if(retry&&meta.version!==task.version)return invalid();
        task={operation:task.operation,...meta};
        const dot=meta.filename.lastIndexOf('.');
        ext=meta.filename.slice(dot);
        base=node('input');base.value=meta.filename.slice(0,dot);base.maxLength=180;
        base.setAttribute('aria-label','导出文件名');
        preview.append(node('strong',meta.filename),node('p',meta.scope),
          node('p',(kind==='original'?'原格式 '+ext:'Markdown · UTF-8')+' · '+meta.size.toLocaleString()+' 字节','small'));
        if(kind!=='original')preview.append(node('pre',meta.text));
        else preview.append(node('p','原件可能含个人信息，请核对资料名称和保存位置。','small'));
        directory=null;download=typeof window.showDirectoryPicker!=='function';
        controls();message('仅保存到本机。确认前取消不会创建文件。');
        box.oncancel=e=>{e.preventDefault();if(!busy)cancel()};
        busy=false;
      }catch(e){
        if(kind==='feedback')return invalid('未能核对脱敏内容，请返回预览删减。');
        if(retired||[400,403,404,409].includes(e.status))return invalid('当前内容不可用，请返回原页面核对资料库或记录。');
        message('读取预览失败，未写入文件。');
        actions.append(button('退出',close),button('重读预览',()=>review(retry)),LocalCheck.help('preview'));
        box.oncancel=close;
      }
    }
    async function save(){
      if(busy||(!directory&&!download))return;
      const filename=download?task.filename:base.value.trim()+ext;
      if(!download&&(!base.value.trim()||/[<>:"/\\|?*\x00-\x1f]|[. ]$/.test(base.value.trim())||
          /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)/i.test(filename))){
        message('请填写有效的本机文件名。');return;
      }
      task.destination=destination();
      const version=task.version;
      lock(true);box.oncancel=cancelEvent;message('正在核对原内容…');
      let writer,committing=false;
      try{
        guard();
        let blob;
        if(kind==='feedback'){
          const checked=await post('check');
          blob=new Blob([checked.text],{type:'text/markdown;charset=utf-8'});
        }else{
          const opts=json({operation:task.operation,version,confirmed:true});
          const response=await fetch('/api'+path+'content',{...opts,headers:pageHeaders(opts.headers)});
          if(!response.ok){
            if([403,404,409].includes(response.status))return invalid();
            throw Error('read');
          }
          blob=await response.blob();
        }
        if(!await matches(blob,task))throw Error('read');
        guard();
        await post('check');guard();
        if(download){
          const a=node('a');a.href=URL.createObjectURL(blob);a.download=filename;
          a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
          delete task.text;unknown();return;
        }
        message('正在保存，请保持此页面打开…');
        task.handle=await newFile(directory,filename);guard();
        writer=await task.handle.createWritable();
        await writer.write(blob);guard();
        await post('check');guard();
        committing=true;await writer.close();delete task.text;
        await verify();
      }catch(e){
        if(committing){delete task.text;unknown();return}
        if(writer)try{await writer.abort()}catch{delete task.text;unknown();return}
        if(retired||[400,403,404,409].includes(e.status)){await record('failed');invalid();return}
        const reason=e.message==='exists'?'已存在同名文件，请修改名称或更换文件夹。':
          e.name==='NotAllowedError'?'没有写入权限，请换位置。':
          e.message==='read'?'无法核对原文件，未写入。':'请检查文件夹权限和可用空间，检查是否留下空文件。';
        const code=e.message==='exists'?'exists':e.name==='NotAllowedError'?'permission':
          e.message==='read'?'read':writer||task.handle?'write':undefined;
        await failure(reason,code);
      }
    }
    const receipt=kind==='original'&&recall(receiptKey);
    if(receipt)return sendReceipt(receipt);
    if(pending.has(key)){unknown();return}
    await review();
  }
  return {open,forgetReport(id){pending.delete('feedback/'+id)},retire(id){
    if(active&&(active.kind==='log'||(active.kind==='original'&&active.id===id)))active.retire();
  }};
})();
