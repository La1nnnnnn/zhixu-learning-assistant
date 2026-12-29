/* Per-document notes. No learning status, scores or external model calls. */
(()=>{
  'use strict';
  const mounted=new WeakMap(),queues=new Map();let instance=0;
  const PREFIX='zhixu:progress-note:v2:'+libraryKey+':',LIMIT=20000,DELAY=800;
  const node=(tag,text,className)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(className)el.className=className;return el};
  function enqueue(id,action){
    const previous=queues.get(id)||Promise.resolve();const next=previous.catch(()=>{}).then(action);queues.set(id,next);
    next.finally(()=>{if(queues.get(id)===next)queues.delete(id)}).catch(()=>{});return next;
  }
  function mount({root,api}){
    if(!(root instanceof Element)||typeof api!=='function')throw Error('笔记组件需要独立容器和api函数');
    mounted.get(root)?.destroy();
    const entries=new Map();let activeId=null,destroyed=false,selection=0,storageUnavailable=false,compositionOwner=null;
    const heading=node('div',undefined,'progress-notes-head'),title=node('h2','个人笔记'),badge=node('span','自动保存','progress-notes-badge');heading.append(title,badge);
    const context=node('p','请选择一份资料，再记录你的理解。','progress-notes-context');
    const label=node('label','你的理解与复习要点','progress-notes-label'),editor=node('textarea',undefined,'progress-notes-editor');
    editor.id='progress-notes-editor-'+(++instance);label.htmlFor=editor.id;editor.rows=7;editor.maxLength=40000;
    editor.placeholder='记下一个理解、一处疑问，或下次需要验证的方案取舍…';editor.disabled=true;
    const footer=node('div',undefined,'progress-notes-footer'),status=node('span','请选择一份资料','progress-notes-status'),count=node('span','0 / 20000字','progress-notes-count');status.setAttribute('role','status');status.setAttribute('aria-live','polite');footer.append(status,count);
    const recovery=node('p',undefined,'progress-notes-recovery');recovery.hidden=true;
    const storageNotice=node('p','浏览器草稿暂不可用；编辑仍可保存到本地服务，请在离开前确认已保存。','progress-notes-storage');storageNotice.hidden=true;
    const actions=node('div',undefined,'progress-notes-actions'),save=node('button','立即保存','progress-notes-save');save.type='button';save.disabled=true;
    const retry=node('button','重试保存','progress-notes-retry');retry.type='button';retry.hidden=true;actions.append(save,retry);
    const help=LocalCheck.help('note');help.hidden=true;actions.append(help);
    const hint=node('p','停顿约0.8秒自动保存。笔记只记录你的想法，不改变测评成绩或掌握度。','progress-notes-hint');
    root.classList.add('progress-notes-root');root.replaceChildren(heading,context,label,editor,footer,recovery,storageNotice,actions,hint);
    const current=()=>entries.get(activeId);
    const dirty=entry=>entry.loaded&&entry.text!==entry.saved;
    function markStorageFailure(){storageUnavailable=true;if(!destroyed)storageNotice.hidden=false}
    function readDraft(id){
      try{const value=JSON.parse(localStorage.getItem(PREFIX+id)||'null');return value?.version===1&&typeof value.text==='string'?value:null}
      catch{markStorageFailure();return null}
    }
    function persist(entry,force=false){
      if(!entry.loaded)return;
      try{
        if(dirty(entry)||entry.saving||force)localStorage.setItem(PREFIX+entry.id,JSON.stringify({version:1,text:entry.text,updatedAt:Date.now()}));
      }catch{markStorageFailure()}
    }
    function clearSavedDraft(entry,text){
      try{
        const value=JSON.parse(localStorage.getItem(PREFIX+entry.id)||'null');
        if(value?.version===1&&value.text===text)localStorage.removeItem(PREFIX+entry.id);
      }catch{markStorageFailure()}
    }
    function render(updateEditor=false){
      if(destroyed)return;
      const entry=current();storageNotice.hidden=!storageUnavailable;
      if(!entry){context.textContent='请选择一份资料，再记录你的理解。';editor.disabled=true;if(updateEditor)editor.value='';status.textContent='请选择一份资料';status.dataset.state='idle';count.textContent='0 / 20000字';save.disabled=true;retry.hidden=help.hidden=true;recovery.hidden=true;return}
      context.textContent=entry.name?`当前资料：${entry.name}`:'正在读取资料笔记…';editor.disabled=!entry.loaded;
      if(updateEditor)editor.value=entry.text;
      const length=Array.from(entry.text).length;count.textContent=`${length} / ${LIMIT}字`;count.dataset.invalid=String(length>LIMIT);
      recovery.hidden=!entry.recovered;recovery.textContent='已恢复这份资料的未保存草稿；停顿后会继续自动保存。';
      let message,state;
      if(entry.loadError){message=entry.loadError;state='error'}
      else if(!entry.loaded){message='正在读取笔记…';state='loading'}
      else if(length>LIMIT){message='笔记最多20000字，请删减后再保存';state='error'}
      else if(entry.composing){message='中文输入中，完成后自动保存';state='pending'}
      else if(entry.saving){message=dirty(entry)?'正在保存，后续编辑会继续提交…':'正在保存…';state='saving'}
      else if(entry.error){message=entry.error;state='error'}
      else if(dirty(entry)){message='有未保存的修改，稍后自动保存';state='pending'}
      else{message='已保存到本地服务';state='saved'}
      status.textContent=message;status.dataset.state=state;save.disabled=!entry.loaded||entry.composing||length>LIMIT||(!dirty(entry)&&!entry.saving);
      retry.hidden=help.hidden=!(entry.loadError||entry.error);retry.disabled=entry.saving;
    }
    function schedule(entry){
      clearTimeout(entry.timer);entry.timer=null;
      if(destroyed||entry.composing||!dirty(entry)||Array.from(entry.text).length>LIMIT)return;
      entry.timer=setTimeout(()=>{entry.timer=null;saveEntry(entry).catch(()=>{})},DELAY);
    }
    function saveEntry(entry){
      clearTimeout(entry.timer);entry.timer=null;
      if(entry.promise)return entry.promise;
      if(!dirty(entry))return Promise.resolve({status:'idle'});
      if(entry.composing)return Promise.reject(Error('请先完成中文输入，再保存或切换资料'));
      if(Array.from(entry.text).length>LIMIT){entry.error='笔记最多20000字，请删减后再保存';render();return Promise.reject(Error(entry.error))}
      entry.saving=true;entry.error=null;render();
      entry.promise=(async()=>{
        try{
          while(dirty(entry)){
            if(destroyed)throw Error('笔记组件已关闭，未保存内容保留为草稿');
            if(entry.composing)throw Error('请先完成中文输入，再保存或切换资料');
            if(Array.from(entry.text).length>LIMIT)throw Error('笔记最多20000字，请删减后再保存');
            const text=entry.text;
            const result=await enqueue(entry.id,()=>{
              if(destroyed)throw Error('笔记组件已关闭，未保存内容保留为草稿');
              return api('/progress/'+encodeURIComponent(entry.id),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({notes:text})});
            });
            if(result?.status!=='saved')throw Error('保存响应异常，请重试');
            entry.saved=text;
            if(entry.text===text){entry.recovered=false;clearSavedDraft(entry,text)}else persist(entry);
          }
          return {status:'saved'};
        }catch(error){entry.error=error?.message||'笔记保存失败，请重试';persist(entry);throw Error(entry.error)}
        finally{entry.promise=null;entry.saving=false;render()}
      })();
      return entry.promise;
    }
    async function load(entry){
      if(entry.loading)return entry.loading;
      entry.loadError=null;render();
      entry.loading=(async()=>{
        try{
          const result=await api('/progress');if(destroyed)return {status:'destroyed'};
          const row=result?.progress?.find(row=>row.document_id===entry.id);
          if(!row)throw Error('这份资料不存在或已被删除，请重新选择资料');
          if(typeof row.notes!=='string')throw Error('笔记数据格式无效，请重试读取');
          entry.name=removedMaterials.has(entry.id)?'已删除资料 · '+entry.id.slice(0,6):typeof row.name==='string'?row.name:'所选资料';entry.saved=row.notes;
          const draft=readDraft(entry.id);entry.text=draft&&draft.text!==row.notes?draft.text:row.notes;
          entry.recovered=Boolean(draft&&draft.text!==row.notes);entry.loaded=true;
          if(draft&&draft.text===row.notes)clearSavedDraft(entry,row.notes);
          if(activeId===entry.id){render(true);if(entry.recovered)schedule(entry)}
          return {status:'ready'};
        }catch(error){entry.loadError=error?.message||'读取笔记失败，请重试';if(activeId===entry.id)render();return {status:'error',error:entry.loadError}}
        finally{entry.loading=null}
      })();return entry.loading;
    }
    async function setDocument(id){
      if(destroyed)return {status:'destroyed'};
      id=id===null||id===undefined||id===''?null:String(id);
      if(current()?.composing&&activeId!==id)throw Error('请先完成中文输入，再切换资料');
      persistAll();activeId=id;const version=++selection;
      if(id===null){render(true);return {status:'idle'}}
      if(!entries.has(id))entries.set(id,{id,name:'',text:'',saved:'',loaded:false,loading:null,loadError:null,error:null,recovered:false,composing:false,saving:false,promise:null,timer:null});
      const entry=current();render(true);
      if(entry.loaded)schedule(entry);
      const result=entry.loaded?{status:'ready'}:await load(entry);
      return version===selection?result:{status:'superseded'};
    }
    function persistAll(){entries.forEach(entry=>persist(entry))}
    function hasUnsavedChanges(){return [...entries.values()].some(entry=>dirty(entry)||entry.saving||entry.composing)}
    async function flush(){
      if(destroyed)throw Error('笔记组件已关闭');
      const pending=[...entries.values()].filter(entry=>dirty(entry)||entry.saving||entry.composing);
      if(pending.some(entry=>entry.composing))throw Error('请先完成中文输入，再保存或切换资料');
      persistAll();await Promise.all(pending.map(saveEntry));
      if(hasUnsavedChanges())throw Error('仍有未保存的笔记，请先保存或保留草稿后离开');
      return {status:pending.length?'saved':'idle'};
    }
    editor.addEventListener('input',()=>{
      const entry=current();if(!entry?.loaded||destroyed)return;
      entry.text=editor.value;entry.error=null;persist(entry,true);render();schedule(entry);
    });
    editor.addEventListener('compositionstart',()=>{const entry=current();if(!entry)return;compositionOwner=entry;entry.composing=true;clearTimeout(entry.timer);entry.timer=null;render()});
    editor.addEventListener('compositionend',()=>{
      const entry=compositionOwner;compositionOwner=null;if(!entry||destroyed)return;
      entry.composing=false;if(entry===current())entry.text=editor.value;persist(entry,true);render();schedule(entry);
    });
    save.onclick=()=>{flush().catch(()=>{})};
    retry.onclick=()=>{const entry=current();if(!entry)return;if(entry.loadError)load(entry).catch(()=>{});else flush().catch(()=>{})};
    const beforeUnload=event=>{if(!hasUnsavedChanges())return;persistAll();event.preventDefault();event.returnValue=''};
    window.addEventListener('beforeunload',beforeUnload);
    function destroy(){
      if(destroyed)return;persistAll();destroyed=true;selection++;
      entries.forEach(entry=>{clearTimeout(entry.timer);entry.timer=null});window.removeEventListener('beforeunload',beforeUnload);
      root.replaceChildren();root.classList.remove('progress-notes-root');mounted.delete(root);
    }
    function retire(id){
      const entry=entries.get(id);
      if(entry){entry.name='已删除资料 · '+id.slice(0,6);if(activeId===id)render()}
    }
    const controller={retire,setDocument,flush,hasUnsavedChanges,destroy};mounted.set(root,controller);return controller;
  }
  window.ProgressNotes={mount};
})();
