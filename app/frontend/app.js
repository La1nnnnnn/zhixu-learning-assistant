const $=id=>document.getElementById(id);let documents=[],conversation=null,busy=false,latestSources=[];let toastTimer;
function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,6000)}
async function api(path,options={}){const response=await fetch('/api'+path,{...options,headers:pageHeaders(options.headers)});let data;try{data=await response.json()}catch{throw Error('服务响应异常，请检查本地服务')}if(!response.ok){const error=Error(data?.error||'请求失败');error.status=response.status;throw error}return data}
const json=data=>({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function node(tag,text,className){const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(className)x.className=className;return x}
// Navigation is owned by modules.js so transitions and note guards share one path.
function sources(items,result='search'){
  items=remainingSources(items);
  latestSources=items;$('source-list').replaceChildren();$('source-count').textContent=items.length;
  for(const s of items){
    if(s.deleted){
      $('source-list').append(node('p','['+s.source_id+'] '+(s.reason==='removed'?'原件已删除':'来源暂不可用'),'source-empty'));
      continue;
    }
    const detail=node('details');
    detail.append(node('summary',`[${s.source_id}] ${s.filename}`));
    CitationCheck.bind(detail,s,result);
    $('source-list').append(detail);
  }
  if(!items.length)$('source-list').append(node('div','没有可展示的资料依据。','source-empty'));
}
function message(role,text,items=[],error=false,result='search'){
  const box=node('article',undefined,'message '+role+(error?' error':''));
  const body=node('pre',text);
  box.append(node('span',role==='user'?'你 · QUESTION':'知序 · LEARNING ASSISTANT','role'),body);
  if(items.length){
    const button=node('button','查看 '+items.length+' 处引用');
    button.onclick=()=>sources(items,result);
    box.retireSources=id=>{
      if(!items.some(s=>!s.deleted&&s.document_id===id))return;
      items=remainingSources(items);
      body.textContent='原件已删除。请从历史对话重新打开已清理的回答。';
    };
    for(const id of removedMaterials)box.retireSources(id);
    box.append(button);
  }
  $('messages').append(box);$('messages').scrollTop=$('messages').scrollHeight;return box;
}
function scope(){const value=$('scope').value;return value==='all'||value==='general'?{scope:value}:{scope:'document',document_id:value}}
function setBusy(state){busy=state;for(const id of ['send','search','new-chat','scope','scope-choose','toggle-history'])$(id).disabled=state;$('send').textContent=state?'正在处理…':'向助手提问';window.ConversationHistory?.setBusy(state)}
function renderLocalHealth(health){
  const recovery=health.index_recovery;
  $('health').textContent=health.index_status==='broken'?'索引异常 · 重启后自动修复':health.index_status==='recovering'?`本地索引恢复中 ${recovery?.completed||0}/${recovery?.total||0}`:health.model_ready?'本地模型已就绪':'本地模型未安装';
}
async function refresh(){try{const [docs,stats,health]=await Promise.all([api('/documents'),api('/progress/stats'),api('/health')]);archivedMaterials=docs.archived||[];documents=docs.documents.filter(d=>!removedMaterials.has(d.id)||['delete_failed','deleting'].includes(d.status));for(const d of archivedMaterials)retireView(d.id);renderDocuments();const previous=$('scope').value;$('scope').replaceChildren();for(const [value,label] of [['all','全部可用资料'],['general','通用知识 · 不检索资料'],...documents.filter(x=>['ready','partial'].includes(x.status)).map(x=>[x.id,readingRange.label(x)])]){const option=node('option',label);option.value=value;$('scope').append(option)}
const allOption=$('scope').querySelector('option[value="all"]');
if(documents.filter(x=>['ready','partial'].includes(x.status)).length>10){
  allOption.disabled=true;allOption.textContent='超过 10 份，请改用多选';
  if(!previous||previous==='all')$('scope').dataset.invalid='true';
}
if($('scope').dataset.invalid){const option=node('option','请选择新的提问范围');option.disabled=true;option.value='';$('scope').prepend(option);$('scope').value=''}else readingRange.restore('scope',previous);for(const key of ['documents','ready','questions','answered']){const element=$('stat-'+key);if(element)element.textContent=stats[key]};window.dispatchEvent(new CustomEvent('zhixu:data-refresh',{detail:{documents,stats}}));renderLocalHealth(health);$('chat-warning').hidden=health.llm_configured;$('chat-warning').textContent='在线服务尚未配置。可先使用本机检索和周报，在线问答需在右上角设置中配置服务。'}catch(error){$('health').textContent='本地服务未连接';toast(error.message)}}
let documentRenderSignature='';
function renderDocuments(force=false){
  const signature=JSON.stringify(documents);
  if(!force&&signature===documentRenderSignature)return;
  const opened=new Set([...$('document-list').querySelectorAll('details[open]')].map(detail=>detail.dataset.key));
  documentRenderSignature=signature;$('document-count').textContent=documents.length+' 份资料';$('document-list').replaceChildren();
  if(!documents.length){$('document-list').append(node('div','资料库还是空的。添加第一份课程资料，开始积累。','empty'));return}
  const names={queued:'排队中',parsing:'解析中',embedding:'向量化中',indexing:'建索引中',ready:'可检索',partial:'部分可用',view_only:'仅查看',error:'处理失败',deleting:'删除中',delete_failed:'清理未完成'};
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
    if(['ready','partial','view_only','error'].includes(d.status)){
      if(d.status==='error')actions.append(LocalCheck.help('parse'));
      if(['ready','partial'].includes(d.status))actions.append(LocalCheck.button('查看已读文字',()=>LocalCheck.read(d)));
      const retry=node('button','重新解析','secondary');retry.onclick=async()=>{
        if(!await examConfirm('确认重新解析？','会重建本机文字和索引，原读取确认将失效，相关试卷可能无法继续。原件和已保存成绩保留。','确认重新解析')){
          toast('已取消，原有内容保留。');return;
        }
        try{await api('/documents/'+d.id+'/reparse',{method:'POST'});await refresh()}catch(e){toast(e.message)}};
      const remove=node('button','删除','secondary');remove.onclick=()=>confirmDelete(d,actions);if(['ready','partial','view_only'].includes(d.status)){
        if(d.status==='view_only'&&/\.(pdf|png|jpe?g)$/i.test(d.name)){
          const show=node('button','查看原件','secondary');
          show.onclick=()=>readingRange.view(d);actions.append(show);
        }
        const save=node('button','导出原件','secondary');
        save.onclick=()=>window.MaterialLogs.exportOriginal(d);actions.append(save);
      }
      actions.append(retry,remove);
    }
    if(['delete_failed','deleting'].includes(d.status)){
      icon.textContent='…';const check=node('button','核对结果','secondary');check.onclick=()=>confirmDelete(d);actions.append(check);
    }
    row.append(icon,content,actions);$('document-list').append(row);
  }
}

async function upload(files){
  if(!files.length)return;
  if(files.length>10){toast('每批最多上传 10 份资料，请分批上传。');return}
  const panel=$('upload-results'),form=new FormData(),rows=[],valid=[];
  for(const file of files){
    const image=/\.(png|jpe?g)$/i.test(file.name),limit=image?20:100;
    const row={name:file.name};
    rows.push(row);
    if(!image&&!/\.(txt|md|docx|pptx|pdf)$/i.test(file.name))row.error='格式不支持，请先转换为支持的格式';
    else if(!file.size)row.error='空文件，请检查内容';
    else if(file.size>limit*1024*1024)row.error=(image?'图片':'文档')+'超过 '+limit+' MB，请压缩或拆分';
    else{valid.push(row);form.append('file',file)}
  }
  const render=()=>{
    const list=node('ul'),close=node('button','收起','text-button');
    close.onclick=()=>{panel.replaceChildren();panel.hidden=true};
    for(const r of rows){
      const text=r.error||r.notice||(r.duplicate?'重复，未再次添加':r.id?'已接收，解析状态见下方':'正在上传…');
      const li=node('li',r.name+' · '+text);
      if(r.id)li.dataset.uploadId=r.id;
      list.append(li);
    }
    panel.replaceChildren(node('strong','本批上传 · '+rows.length+' 份'),close,list);
    if(rows.some(r=>r.error||r.notice))LocalCheck.attach(panel,'upload',rows.some(r=>r.notice)?'F4':'F2');
    panel.hidden=false;
  };
  render();
  if(!valid.length)return;
  try{
    const data=await api('/documents/upload',{method:'POST',body:form});
    const results=data.results||[data];
    valid.forEach((row,i)=>{
      const result=results[i];
      if(result?.error)row.error=result.error;
      else if(result?.document){row.id=result.document.id;row.duplicate=result.duplicate}
      else row.notice='接收结果未确认，请核对资料列表';
    });
  }catch(e){
    if(e.status===403){panel.replaceChildren(node('p','访问受限，请核对资料库。'));return}
    for(const row of valid){
      if(e.status===400||e.status===413)row.error=e.status===413?'文件超过允许大小':e.message;
      else row.notice='接收结果未确认，请核对资料列表';
    }
  }
  for(const row of rows)if(row.id&&removedMaterials.has(row.id))row.name='已删除资料';
  render();
  await refresh();
}
$('files').onchange=e=>{upload([...e.target.files]);e.target.value=''};$('dropzone').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('files').click()}};for(const type of ['dragover','dragenter'])$('dropzone').addEventListener(type,e=>{e.preventDefault();$('dropzone').classList.add('drag')});$('dropzone').ondragleave=()=>$('dropzone').classList.remove('drag');$('dropzone').ondrop=e=>{e.preventDefault();$('dropzone').classList.remove('drag');upload(e.dataTransfer.files)};
async function ask(retrievalOnly=false){
  if(busy)return;
  if($('scope').dataset.invalid){toast('请重新选择提问范围');return}
  const question=$('question').value.trim();
  if(!question){toast('先写下一个问题');return}
  const id=conversation||crypto.randomUUID().replaceAll('-','');
  const path='/conversations/'+id+'/messages';
  const payload={message:question,request_id:crypto.randomUUID(),new_chat:!conversation};
  let pending=null,stopped=false;
  setBusy(true);
  try{
    const selection=scope().scope==='general'?{scope:'general'}:await readingRange.prepare('scope');
    if(!selection)return;
    Object.assign(payload,selection);
    if(!retrievalOnly&&!await authorizeOnline(path,payload))return;
    $('messages').querySelector('.welcome')?.remove();
    message('user',question);
    pending=message('assistant',retrievalOnly?'正在本地查找原文…':'正在查找资料并组织回答…');
    if(retrievalOnly){
      const data=await api('/search',json({query:question,request_id:payload.request_id,...selection}));
      pending.remove();
      const result=message('assistant',data.sources.length?'本机检索完成，请在右侧展开核对。':'没有命中可查原文，请调整问题或选择其他资料。',data.sources);
      if(!data.sources.length)result.append(LocalCheck.button('重新选择资料',()=>$('scope-choose').click()));
      sources(data.sources);
    }else{
      const waiting=new AbortController();
      const stop=node('button','停止等待','secondary');
      stop.onclick=()=>{stopped=true;stop.disabled=true;waiting.abort()};
      pending.append(stop,node('small',' 停止等待不会撤销已发出的请求，仍可能产生费用。'));
      $('messages').scrollTop=$('messages').scrollHeight;
      const data=await api(path,{...json(payload),signal:waiting.signal});
      pending.remove();
      const box=message('assistant',data.reply,data.sources,false,payload.request_id);
      if(data.costs){conversation=id;showAnswerCost(box,selection.scope)}
      else if(!data.sources?.length)box.append(LocalCheck.button('重新选择资料',()=>$('scope-choose').click()));
      sources(data.sources,payload.request_id);window.ConversationHistory?.refresh();
    }
    if($('question').value.trim()===question)$('question').value='';
    await refresh();
  }catch(e){
    if(!pending){
      toast(e.message);
      if(!e.status&&/fetch|连接|响应|网络/i.test(e.message)){
        const issue=message('assistant','本机服务暂不可用，未确认发送。当前输入仍保留。',[],true);
        LocalCheck.attach(issue,'ask');
      }
      return;
    }
    pending.remove();
    if(e.status===404&&!retrievalOnly){window.ConversationHistory?.missing(conversation);toast('对话已被删除，请重新选择范围。')}
    else{
      if(stopped&&$('question').value.trim()===question)$('question').value='';
      const box=message('assistant',stopped?'已停止等待。请求可能仍在处理并产生费用，请查询原任务。':e.status?e.message:'结果未确认，请先查询历史记录，不要重复发送。',[],true);
      if(e.status===403){box.replaceChildren(node('p','无权读取当前资料库，请核对入口后重新选择。'));return}
      const uncertain=stopped||!e.status||e.status===409||e.status>=500;
      if(!retrievalOnly){
        box.append(costNotice());
        const query=node('button','查询原任务','secondary');
        query.onclick=async()=>{
          try{
            const history=await api('/conversations/'+id);
            const reply=history.messages.find(m=>m.request_id===payload.request_id&&m.role==='assistant');
            if(!reply){toast('尚未取得有效结果，请核对服务方记录。');return}
            if(!box.isConnected)return;
            conversation=id;box.remove();
            showAnswerCost(message('assistant',reply.content,reply.sources,false,payload.request_id),reply.scope);sources(reply.sources,payload.request_id);
          }catch{toast('无法核对原任务，请保留当前输入。')}
        };
        if(uncertain)box.append(query);
        window.ConversationHistory?.refresh();
      }
      window.LocalCheck?.attach(box,retrievalOnly?'search':'ask',uncertain&&!retrievalOnly?'F4':'F2');
    }
  }finally{setBusy(false)}
}
$('question-form').onsubmit=e=>{e.preventDefault();ask()};$('search').onclick=()=>ask(true);$('question').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();ask()}};document.querySelectorAll('[data-question]').forEach(x=>x.onclick=()=>{$('question').value=x.dataset.question;$('question').focus()});// History actions and dialogs are owned by conversations.js.

$('scope').addEventListener('change',()=>{delete $('scope').dataset.invalid;sources([])});
window.addEventListener('DOMContentLoaded',()=>{refresh();setInterval(()=>{if(!busy)refresh()},3000)});


document.querySelectorAll("[data-enter]").forEach(button=>button.onclick=()=>{document.querySelector(`.nav[data-page="${button.dataset.enter}"]`).click();});
