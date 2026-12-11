const $=id=>document.getElementById(id);let documents=[],conversation=null,busy=false,latestSources=[];let toastTimer;
function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,6000)}
async function api(path,options={}){const response=await fetch('/api'+path,options);let data;try{data=await response.json()}catch{throw Error('服务响应异常，请检查本地服务')}if(!response.ok){const error=Error(data?.error||'请求失败');error.status=response.status;throw error}return data}
const json=data=>({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function node(tag,text,className){const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(className)x.className=className;return x}
// Navigation is owned by modules.js so transitions and note guards share one path.
function sources(items){
  latestSources=items;$('source-list').replaceChildren();$('source-count').textContent=items.length;
  for(const s of items){
    const detail=node('details'),excerpt=node('div',s.text,'excerpt');
    detail.append(node('summary',`[${s.source_id}] ${s.filename}`),node('small',`${s.deleted ? '来源已删除 · ' : ''}${s.context_location||s.location} · ${s.kind==='ocr'?'图片文字识别':'原生文字'}`));
    if(s.section_title)detail.append(node('small',s.section_title));
    detail.append(excerpt);
    const previewNotice=s.truncated?node('small','当前为命中位置附近的节选，可查看完整原文。'):null;
    if(previewNotice)detail.append(previewNotice);
    if(s.section_available&&!s.deleted){
      const expand=node('button','查看完整原文','secondary');expand.type='button';
      expand.onclick=async()=>{
        expand.disabled=true;expand.textContent='正在读取原文…';
        try{
          const data=await api(`/documents/${encodeURIComponent(s.document_id)}/section?location=${encodeURIComponent(s.location)}`);
          excerpt.textContent=data.section.text;
          if(previewNotice)previewNotice.remove();
          expand.textContent=data.section.truncated?`已展示前 ${data.section.text.length} 字，共 ${data.section.total_chars} 字`:'已展开完整原文';
          if(data.section.truncated)detail.append(node('small','章节较长，超出展示上限的内容请查阅原文件。'));
        }catch(error){expand.disabled=false;expand.textContent='重新读取完整原文';toast(error.message)}
      };
      detail.append(expand);
    }
    $('source-list').append(detail);
  }
  if(!items.length)$('source-list').append(node('div','没有可展示的资料依据。','source-empty'));
}
function message(role,text,items=[],error=false){const box=node('article',undefined,'message '+role+(error?' error':''));box.append(node('span',role==='user'?'你 · QUESTION':'知序 · LEARNING ASSISTANT','role'),node('pre',text));if(items.length){const button=node('button',`查看 ${items.length} 处原文依据`);button.onclick=()=>sources(items);box.append(button)}$('messages').append(box);$('messages').scrollTop=$('messages').scrollHeight;return box}
function scope(){const value=$('scope').value;return value==='all'||value==='general'?{scope:value}:{scope:'document',document_id:value}}
function setBusy(state){busy=state;for(const id of ['send','search','new-chat','scope','toggle-history'])$(id).disabled=state;$('send').textContent=state?'正在处理…':'向助手提问';window.ConversationHistory?.setBusy(state)}
function renderLocalHealth(health){
  const recovery=health.index_recovery;
  $('health').textContent=health.index_status==='broken'?'索引异常 · 重启后自动修复':health.index_status==='recovering'?`本地索引恢复中 ${recovery?.completed||0}/${recovery?.total||0}`:health.model_ready?'本地模型已就绪':'本地模型未安装';
}
async function refresh(){try{const [docs,stats,health]=await Promise.all([api('/documents'),api('/progress/stats'),api('/health')]);documents=docs.documents;renderDocuments();const previous=$('scope').value;$('scope').replaceChildren();for(const [value,label] of [['all','全部可用资料'],['general','通用知识 · 不检索资料'],...documents.filter(x=>['ready','partial'].includes(x.status)).map(x=>[x.id,x.name])]){const option=node('option',label);option.value=value;$('scope').append(option)}if([...$('scope').options].some(x=>x.value===previous))$('scope').value=previous;for(const key of ['documents','ready','questions','answered']){const element=$('stat-'+key);if(element)element.textContent=stats[key]};window.dispatchEvent(new CustomEvent('zhixu:data-refresh',{detail:{documents,stats}}));renderLocalHealth(health);$('chat-warning').hidden=health.llm_configured;$('chat-warning').textContent='DeepSeek 尚未配置：可先上传资料并使用“仅检索原文”。点击右上角齿轮打开API设置，保存后即可问答。'}catch(error){$('health').textContent='本地服务未连接';toast(error.message)}}
let documentRenderSignature='';
function renderDocuments(force=false){
  const signature=JSON.stringify(documents);
  if(!force&&signature===documentRenderSignature)return;
  const opened=new Set([...$('document-list').querySelectorAll('details[open]')].map(detail=>detail.dataset.key));
  documentRenderSignature=signature;$('document-count').textContent=documents.length+' 份资料';$('document-list').replaceChildren();
  if(!documents.length){$('document-list').append(node('div','资料库还是空的。添加第一份课程资料，开始积累。','empty'));return}
  const names={queued:'排队中',parsing:'解析中',embedding:'向量化中',indexing:'建索引中',ready:'可检索',partial:'部分解析',error:'处理失败',deleting:'删除中'};
  for(const d of documents){
    const row=node('article',undefined,'document-row');row.dataset.documentId=d.id;
    const icon=node('div',d.name.split('.').pop().toUpperCase(),'file-icon'),content=node('div',undefined,'doc-content');
    const report=d.parse_report||{},coverage=Number.isInteger(report.page_count)?' · '+report.text_page_count+'/'+report.page_count+' 页有可检索文字':'';
    content.append(node('div',d.name,'doc-name'),node('div',(d.size/1024/1024).toFixed(2)+' MB · '+d.chunk_count+' 个片段'+coverage+' · '+d.stage,'doc-meta'));
    if(d.error)content.append(node('div',d.error,'doc-warnings'));
    if(d.warnings.length){
      const detail=node('details');detail.dataset.key=d.id+':warnings';detail.open=opened.has(detail.dataset.key);
      detail.append(node('summary',d.warnings.length+' 项需要核对'),node('div',d.warnings.join('\n'),'doc-warnings'));content.append(detail);
    }
    if(report.page_count){
      const detail=node('details',undefined,'doc-parse-info');detail.dataset.key=d.id+':parse';detail.open=opened.has(detail.dataset.key);
      detail.append(node('summary','解析详情与图片局限'));
      const summary=node('div',undefined,'doc-parse-summary');
      summary.append(node('p','共 '+report.page_count+' 页；'+report.native_page_count+' 页有原生文字，'+report.ocr_page_count+' 页补充了图片文字识别。'));
      if(report.ocr_images)summary.append(node('p','图片OCR：'+report.ocr_text_images+'/'+report.ocr_images+' 张检出文字；'+report.images_without_text+' 张未检出文字。'));
      if(report.small_images_skipped)summary.append(node('p',report.small_images_skipped+' 张小图片未进行OCR（如图标、标志）；其视觉含义未纳入检索。'));
      for(const note of report.notes||[])summary.append(node('p',note));
      if(report.pages?.length){
        const pages=node('details');pages.dataset.key=d.id+':pages';pages.open=opened.has(pages.dataset.key);pages.append(node('summary','逐页提取情况'));
        const list=node('div',undefined,'doc-parse-pages');
        for(const page of report.pages)list.append(node('p','第 '+page.page+' 页：原生 '+page.native_chars+' 字 / 图片识别 '+page.ocr_chars+' 字'+(page.has_text?'':' · 需核对')));
        pages.append(list);summary.append(pages);
      }
      detail.append(summary);content.append(detail);
    }
    if(!report.page_count&&report.notes?.length){
      const info=node('details',undefined,'doc-parse-info');info.append(node('summary','结构提取说明'));
      for(const note of report.notes)info.append(node('p',note));content.append(info);
    }
    const actions=node('div',undefined,'doc-actions');actions.append(node('span',names[d.status]||d.status,'tag '+d.status));
    if(['ready','partial','error'].includes(d.status)){
      const retry=node('button','重新解析','secondary');retry.onclick=async()=>{try{await api('/documents/'+d.id+'/reparse',{method:'POST'});await refresh()}catch(e){toast(e.message)}};
      const remove=node('button','删除','secondary');remove.onclick=()=>confirmDelete(d,actions);actions.append(retry,remove);
    }
    row.append(icon,content,actions);$('document-list').append(row);
  }
}
function confirmDelete(d,container){container.replaceChildren(node('span','确认删除原文件、索引与资料记录？','small'));const yes=node('button','确认删除','secondary');yes.onclick=async()=>{try{await api('/documents/'+d.id,{method:'DELETE'});toast('资料已删除；历史对话保留');await refresh()}catch(e){toast(e.message)}};const no=node('button','取消','secondary');no.onclick=()=>renderDocuments(true);container.append(yes,no)}
async function upload(files){for(const file of files){if(file.size>100*1024*1024){toast(file.name+' 超过100MB');continue}const form=new FormData();form.append('file',file);try{toast('正在上传：'+file.name);const data=await api('/documents/upload',{method:'POST',body:form});toast(data.duplicate?'相同内容已存在，已复用资料记录':file.name+' 已保存，正在自动解析');await refresh()}catch(e){toast(file.name+'：'+e.message)}}}
$('files').onchange=e=>{upload([...e.target.files]);e.target.value=''};$('dropzone').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('files').click()}};for(const type of ['dragover','dragenter'])$('dropzone').addEventListener(type,e=>{e.preventDefault();$('dropzone').classList.add('drag')});$('dropzone').ondragleave=()=>$('dropzone').classList.remove('drag');$('dropzone').ondrop=e=>{e.preventDefault();$('dropzone').classList.remove('drag');upload(e.dataTransfer.files)};
async function ask(retrievalOnly=false){if(busy)return;const question=$('question').value.trim();if(!question){toast('先写下一个问题');return}setBusy(true);const empty=$('messages').querySelector('.welcome');if(empty)empty.remove();message('user',question);const pending=message('assistant',retrievalOnly?'正在本地查找原文…':'正在查找资料并组织回答…');try{if(retrievalOnly){const data=await api('/search',json({query:question,...scope()}));pending.remove();message('assistant','已找到以下相关片段，请在右侧展开核对。检索相关性不能替代答案依据。',data.sources);sources(data.sources)}else{if(!conversation)conversation=(await api('/conversations',json({}))).id;const data=await api(`/conversations/${conversation}/messages`,json({message:question,request_id:crypto.randomUUID(),...scope()}));pending.remove();message('assistant',data.reply,data.sources);sources(data.sources);window.ConversationHistory?.refresh()}$('question').value='';await refresh()}catch(e){pending.remove();if(e.status===404&&!retrievalOnly){window.ConversationHistory?.missing(conversation);toast('对话已被删除，已切换新对话，可以重新发送当前问题。')}else message('assistant',e.message,[],true)}finally{setBusy(false)}}
$('question-form').onsubmit=e=>{e.preventDefault();ask()};$('search').onclick=()=>ask(true);$('question').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();ask()}};document.querySelectorAll('[data-question]').forEach(x=>x.onclick=()=>{$('question').value=x.dataset.question;$('question').focus()});// History actions and dialogs are owned by conversations.js.

refresh();setInterval(()=>{if(!busy)refresh()},3000);


document.querySelectorAll("[data-enter]").forEach(button=>button.onclick=()=>{document.querySelector(`.nav[data-page="${button.dataset.enter}"]`).click();});
