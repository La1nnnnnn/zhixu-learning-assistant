// The main controller owns shared navigation, filters and component lifecycles.
let progressControllers=null,progressDocument=null,progressOptionsSignature='',progressDataSignature='',navigationSequence=0,progressSelectionSequence=0;
function currentPage(){return document.querySelector('.page.active')?.id.replace('page-','')||'home'}
function ensureProgress(){
  if(progressControllers)return progressControllers;
  progressControllers={
    documents:ProgressDocuments.mount({root:$('progress-documents'),summaryRoot:$('progress-summary'),api}),
    mastery:ProgressMastery.mount({root:$('progress-mastery'),api,echarts:window.echarts}),
    notes:ProgressNotes.mount({root:$('progress-notes'),api})
  };
  return progressControllers;
}
function updateProgressOptions(rows){
  rows=[...rows.filter(r=>!removedMaterials.has(r.id)),...archivedMaterials];
  const signature=JSON.stringify(rows.map(d=>[d.id,d.name]));if(signature===progressOptionsSignature)return;
  progressOptionsSignature=signature;const select=$('progress-document');select.replaceChildren();
  const all=node('option','全部资料');all.value='';select.append(all);
  for(const document of rows){const option=node('option',document.name);option.value=document.id;select.append(option)}
  if(progressDocument&&!rows.some(d=>d.id===progressDocument)){const option=node('option','所选资料已删除 · 可切换范围');option.value=progressDocument;select.append(option)}
  select.value=progressDocument||'';
}
async function refreshProgressData(includeNotes=false){
  const components=ensureProgress();
  await Promise.all([
    components.documents.setDocument(progressDocument),components.mastery.setDocument(progressDocument),
    includeNotes?components.notes.setDocument(progressDocument):Promise.resolve()
  ]);
  if(currentPage()==='progress')components.mastery.resize();
}
function confirmUnsavedNote(){
  return new Promise(resolve=>{
    const layer=node('div',undefined,'progress-page-leave');layer.setAttribute('role','dialog');layer.setAttribute('aria-modal','true');layer.setAttribute('aria-labelledby','progress-leave-title');
    const box=node('div'),heading=node('h2','笔记还有未保存的内容');heading.id='progress-leave-title';
    box.append(heading,node('p','暂时未能保存到资料库。你可以留在页面重试，或继续离开，当前笔记不会被主动清空。'));
    const actions=node('div',undefined,'progress-page-leave-actions'),stay=node('button','留下重试','primary'),leave=node('button','继续离开','secondary');
    const previous=document.activeElement;const finish=value=>{layer.remove();previous?.focus();resolve(value)};
    stay.onclick=()=>finish(false);leave.onclick=()=>finish(true);actions.append(stay,leave);box.append(actions);layer.append(box);document.body.append(layer);stay.focus();
    layer.onkeydown=event=>{if(event.key==='Escape'){event.preventDefault();finish(false)}if(event.key==='Tab'){event.preventDefault();(document.activeElement===stay?leave:stay).focus()}};
  });
}
async function flushProgressNotes(stillCurrent=()=>true){
  const notes=progressControllers?.notes;if(!notes||!notes.hasUnsavedChanges())return true;
  try{await notes.flush();if(!notes.hasUnsavedChanges())return true}catch{}
  if(!stillCurrent())return false;
  return confirmUnsavedNote();
}
async function loadModuleFrame(page){
  try{
    if(page==='quiz'){
      const [docs,health]=await Promise.all([api('/documents'),api('/health')]);if(currentPage()!=='quiz')return;
      quizLibrary=libraryKey;
      const select=$('quiz-document'),previous=select.value;select.replaceChildren(node('option','请选择已解析资料'));select.firstChild.value='';
      for(const d of docs.documents.filter(d=>['ready','partial'].includes(d.status))){const option=node('option',readingRange.label(d));option.value=d.id;select.append(option)}readingRange.restore('quiz-document',previous);
      await renderQuizHistory();if(currentPage()!=='quiz')return;
      const active=quizId||sessionStorage.getItem(quizKey('active'));if(active)await openQuiz(active);
    }
    if(page==='progress'){
      updateProgressOptions(documents);$('progress-document').value=progressDocument||'';const first=!progressControllers;await refreshProgressData(first);
    }
    if(page==='reports')await Promise.all([loadReports(),window.MaterialLogs.load()]);
  }catch(error){toast(error.message)}
}
async function navigatePage(page){
  const target=$('page-'+page);if(!target)return;
  const sequence=++navigationSequence,previous=currentPage();
  if(previous===page){window.PageTransitions?.cancel();return}
  if(previous==='quiz'&&!(await leaveExam()))return;
  if(previous==='progress'&&!(await flushProgressNotes(()=>sequence===navigationSequence)))return;
  if(sequence!==navigationSequence)return;
  const from=$('page-'+currentPage());
  const activate=()=>{
    if(sequence!==navigationSequence)return;
    if(currentPage()==='quiz')stopQuizTimers();
    document.querySelectorAll('.page,.nav').forEach(el=>el.classList.remove('active'));
    target.classList.add('active');document.querySelector('.nav[data-page="'+page+'"]')?.classList.add('active');
    window.dispatchEvent(new CustomEvent('zhixu:page-change',{detail:{page,previous}}));
    const heading=target.querySelector('h1');if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true})}
    window.scrollTo({top:0,behavior:'instant'});
    loadModuleFrame(page).then(()=>{if(currentPage()==='progress')progressControllers?.mastery.resize();if(currentPage()==='quiz')ringChart?.resize()});
  };
  if(window.PageTransitions){await PageTransitions.run({container:$('page-stage'),from,to:target,activate})}else activate();
  if(sequence===navigationSequence&&currentPage()==='progress')progressControllers?.mastery.resize();
  if(sequence===navigationSequence&&currentPage()==='quiz')ringChart?.resize();
}
window.navigatePage=navigatePage;
document.querySelectorAll('.nav').forEach(button=>button.addEventListener('click',()=>navigatePage(button.dataset.page).catch(error=>toast(error.message))));
$('progress-document').onchange=async event=>{
  const sequence=++progressSelectionSequence,requested=event.target.value||null,previous=progressDocument;
  if(!(await flushProgressNotes(()=>sequence===progressSelectionSequence&&currentPage()==='progress'))){if(sequence===progressSelectionSequence)event.target.value=previous||'';return}
  if(sequence!==progressSelectionSequence||currentPage()!=='progress')return;
  progressDocument=requested;try{await refreshProgressData(true)}catch(error){toast(error.message)}
};
$('progress-refresh').onclick=()=>refreshProgressData(false).catch(error=>toast(error.message));
window.addEventListener('zhixu:data-refresh',event=>{
  updateProgressOptions(event.detail.documents);
  const signature=JSON.stringify([event.detail.documents.map(d=>[d.id,d.status]),event.detail.stats]);
  const changed=signature!==progressDataSignature;progressDataSignature=signature;
  if(changed&&currentPage()==='progress'&&progressControllers)refreshProgressData(false).catch(error=>toast(error.message));
});
window.PageTransitions?.configure({durationMs:500,colorMode:'random',paletteId:'lavender'});
