/* A delete is never replayed on a timeout. Query its durable state first. */
const removedMaterials=new Set();
let archivedMaterials=[];
const sourceOwner=s=>s.document_id||s.source_id?.split('-')[0];
const remainingSources=items=>items.map(s=>removedMaterials.has(sourceOwner(s))
  ? {deleted:true,reason:'removed',source_id:s.source_id,document_id:sourceOwner(s)}:s);
const deletionChannel=typeof BroadcastChannel==='function'?new BroadcastChannel('zhixu-materials:'+libraryKey):null;
function retireView(id){
  if(removedMaterials.has(id))return;
  removedMaterials.add(id);
  window.LocalCheck?.retire(id);
  const uploads=$('upload-results');
  for(const row of uploads.querySelectorAll('[data-upload-id]')){
    if(row.dataset.uploadId===id)row.textContent='已删除资料';
  }
  readingRange.retire(id);
  window.LocalExport?.retire(id);
  window.MaterialLogs?.retire();
  if(latestSources.some(s=>s.document_id===id))sources(latestSources);
  for(const box of $('messages').querySelectorAll('.message.assistant'))box.retireSources?.(id);
  if(quizData?.sources?.some(s=>sourceOwner(s)===id)||quizData?.assessment?.document_id===id||quizData?.assessment?.document_ids?.includes(id)){
    quizData.sources=remainingSources(quizData.sources||[]);
    if(quizData.assessment.document_id===id||quizData.assessment.document_ids?.includes(id))quizData.assessment.document_name='已删除资料';
    quizData.assessment.source_blocked=true;
    // Replace old question text immediately, then read the committed server version.
    if(quizData.assessment.status==='completed'){
      quizData=null;
      $('quiz-session').replaceChildren();
      if(quizId){
        $('quiz-session').append(node('p','正在核对保留的测评记录…'));
        openQuiz(quizId);
      }
    }else renderQuiz();
  }
  for(const option of $('quiz-document').options)if(option.value===id)option.remove();
  if($('scope').value===id){
    $('scope').value='all';
    $('scope').dataset.invalid='true';
    toast('当前资料已删除，请重新选择提问范围。');
  }
  progressControllers?.notes.retire(id);
  if(currentPage()==='quiz')renderQuizHistory().catch(e=>toast(e.message));
}
if(deletionChannel)deletionChannel.onmessage=e=>{retireView(e.data);refresh()};
function markRemoved(id){
  retireView(id);
  deletionChannel?.postMessage(id);
}
function confirmDelete(d){
  if(document.querySelector('.remove-material'))return;
  $('toast').hidden=true;
  const dialog=node('dialog',undefined,'remove-material');
  dialog.setAttribute('aria-labelledby','remove-title');
  const title=node('h2','从知序删除这份资料？');title.id='remove-title';
  const heading=node('p',d.name,'remove-name');
  const info=node('div',undefined,'remove-info');
  const option=node('label',undefined,'quiz-clean-choice');
  const clearQuiz=node('input');clearQuiz.type='checkbox';clearQuiz.id='clear-related-quiz';
  option.append(clearQuiz,node('span','同时清理引用此资料的题干、选项、参考答案和解析（不可撤销）'));
  const status=node('p',undefined,'remove-status');status.setAttribute('role','status');
  const actions=node('div',undefined,'remove-actions');
  const cancel=node('button','取消','secondary');
  const submit=node('button','确认删除','primary');
  const download=node('button','先导出笔记','secondary');
  const path='/documents/'+encodeURIComponent(d.id);
  let op=crypto.randomUUID().replaceAll('-',''),mode='confirm',waiting=false;
  function setWaiting(value){
    waiting=value;
    for(const button of [cancel,submit,download,clearQuiz])button.disabled=value;
  }
  function show(state){
    if(['deleted','deleting','delete_failed'].includes(state.status))markRemoved(d.id);
    if(state.status==='deleted'){
      dialog.close();toast('已删除应用内副本。成绩、周报和笔记已保留。');refresh();return;
    }
    if(state.status==='delete_failed'||state.status==='deleting'){
      heading.textContent='资料已停止使用';download.hidden=true;option.hidden=true;
      title.textContent=state.status==='deleting'?'正在清理':'清理还没有完成';
      status.textContent='剩余项目：'+state.remaining.join('、');
      LocalCheck.attach(status,'remove',state.status==='delete_failed'?'F2':'F4');
      mode=state.status==='delete_failed'?'retry':'check';
      op=state.operation;cancel.textContent='关闭';
      submit.textContent=mode==='retry'?'继续清理':'核对结果';
      refresh();
    }else{
      mode='confirm';clearQuiz.checked=false;submit.textContent='确认删除';
      status.textContent='资料仍在库中。如需删除，请重新确认。';
    }
  }
  async function run(){
    if(waiting)return;
    setWaiting(true);
    const check=mode==='check';
    status.textContent=check?'正在核对状态…':'正在清理应用内副本…';
    try{
      const state=check?await api(path+'/deletion'):await api(path,{...json({operation:op,confirm:true,retry:mode==='retry',clear_quiz:mode==='confirm'&&clearQuiz.checked}),method:'DELETE'});
      show(state);
    }catch(e){
      if(!check&&[400,409].includes(e.status)){status.textContent=e.message;return}
      mode='check';submit.textContent='核对结果';cancel.textContent='关闭';
      status.textContent='暂时无法确认结果，请先核对状态。';LocalCheck.attach(status,'remove','F4');
      try{if(!check)show(await api(path+'/deletion'))}catch{}
    }finally{setWaiting(false)}
  }
  info.append(node('p','将清除应用内副本、已解析文字和检索索引。电脑上的源文件不受影响。'),
    node('p','保留成绩和周报。历史试题、对话、笔记与答卷可能含有原文。未完成的测评可能无法评分。'),
    node('p','你的笔记、提问和作答始终保留。笔记可在「旅程记录」的「已删除资料 · '+d.id.slice(0,6)+'」查看。'));
  clearQuiz.onchange=()=>{if(mode==='confirm')submit.textContent=clearQuiz.checked?'删除并清理试题':'确认删除'};
  function cancelRemoval(){
    if(mode==='confirm'&&!waiting)api('/material-logs/documents/'+d.id+'/cancel-delete',json({operation:op})).catch(()=>toast('取消操作记录未确认，未发起删除。'));
  }
  cancel.onclick=()=>{cancelRemoval();dialog.close()};submit.onclick=run;
  download.onclick=async()=>{
    setWaiting(true);
    try{
      const controller=progressControllers?.notes;
      if(controller?.hasUnsavedChanges())await controller.flush();
      if(controller?.hasUnsavedChanges())throw Error('请先在旅程记录中保存草稿。');
      const row=(await api('/progress')).progress.find(x=>x.document_id===d.id);
      if(!row?.notes){status.textContent='这份资料没有已保存的笔记。';return}
      const link=node('a');link.href=URL.createObjectURL(new Blob([row.notes],{type:'text/plain;charset=utf-8'}));
      link.download='知序笔记-'+d.id.slice(0,6)+'.txt';link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      dialog.close();toast('已请求下载，资料未删除。请核对文件后再决定是否删除。');
    }catch(e){status.textContent=e.message}finally{setWaiting(false)}
  };
  dialog.oncancel=e=>{if(waiting)e.preventDefault();else cancelRemoval()};
  dialog.onclose=()=>dialog.remove();
  actions.append(download,cancel,submit);dialog.append(title,heading,info,option,status,actions);
  document.body.append(dialog);dialog.showModal();cancel.focus();
  if(['deleting','delete_failed'].includes(d.status)){mode='check';download.hidden=true;run()}
}
