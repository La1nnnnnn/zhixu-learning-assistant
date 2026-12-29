let quizId=null,quizData=null,quizPoll=null,quizTimer=null,quizBusy=false,ringChart=null;
const typeNames={single:'单选题',boolean:'判断题',short:'简答题'},difficultyNames={easy:'简单',medium:'中等',hard:'较难'};

let quizLibrary='',examEditor=null,quizSequence=0;
const quizKey=part=>'zhixu-exam:'+quizLibrary+':'+part;
const examStatus={ready:'待作答',generating:'出题中',grading:'评分中',submitted:'已交卷，未评分',unknown:'结果未确认',saving:'正在保存成绩',save_pending:'成绩待保存',error:'处理失败'};
const examAction=(label,fn,cls='secondary')=>{
  const button=node('button',label,cls);button.type='button';button.onclick=fn;return button;
};
function examConfirm(title,description,label){
  return new Promise(resolve=>{
    const dialog=node('dialog',undefined,'remove-material exam-confirm');
    const heading=node('h2',title);heading.id='exam-confirm-title';dialog.setAttribute('aria-labelledby',heading.id);
    const cancel=examAction('取消',()=>dialog.close());
    const accept=examAction(label,()=>dialog.close('accepted'),'primary');
    const controls=node('div',undefined,'exam-controls');controls.append(cancel,accept);
    dialog.append(heading,node('p',description),controls);
    dialog.onclose=()=>{dialog.remove();resolve(dialog.returnValue==='accepted')};
    document.body.append(dialog);dialog.showModal();cancel.focus();
  });
}
async function leaveExam(){
  if(quizBusy)return false;
  if(!examEditor?.dirty())return true;
  return examEditor.flush();
}
window.addEventListener('beforeunload',e=>{
  if(examEditor?.dirty()){e.preventDefault();e.returnValue=''}
});
function mountDraft(a,area,questions){
  const key=quizKey('draft:'+a.id);
  let local=null;
  try{local=JSON.parse(sessionStorage.getItem(key)||'null')}catch{}
  let version=a.draft_version,stamp=a.draft_at;
  const draft={...(local?.values||a.draft)};
  let dirty=!!local,conflict=!!local&&version!==local.version,timer,inFlight;
  const draftHelp=node('div',undefined,'check-inline');
  const state=node('p',undefined,'exam-state');state.setAttribute('role','status');
  const compare=node('details',undefined,'exam-compare');compare.hidden=true;
  const show=text=>{
    state.textContent=text+(stamp?' · 上次保存 '+new Date(stamp).toLocaleTimeString()+' · 版本 '+version:'');
  };
  function persist(){
    try{sessionStorage.setItem(key,JSON.stringify({values:draft,version}))}catch{show('浏览器草稿不可用，请及时保存')}
  }
  async function compareDraft(){
    try{
      const latest=(await api('/assessments/'+a.id)).assessment;
      if(latest.status!=='ready'){show('试卷状态已改变，请核对原任务');return}
      compare.replaceChildren(node('summary','核对本机版本 '+latest.draft_version+' 与当前输入'));
      for(const q of questions)if((latest.draft[q.id]||'')!==(draft[q.id]||'')){
        compare.append(node('p','第 '+q.ordinal+' 题 · 本机：'+(latest.draft[q.id]||'未答')+' ／ 当前：'+(draft[q.id]||'未答')));
      }
      compare.append(examAction('保留当前输入并保存为新版本',async()=>{
        if(!await examConfirm('用当前输入更新草稿？','将替换刚才核对的本机版本。','保存新版本'))return;
        version=latest.draft_version;conflict=false;compare.hidden=true;dirty=true;await flush();
      }),examAction('放弃当前输入，读取本机版本',async()=>{
        if(!await examConfirm('放弃当前未保存的输入？','将读取本机最后保存的答案。','读取本机版本'))return;
        dirty=false;sessionStorage.removeItem(key);await openQuiz(a.id);
      }));
      compare.hidden=false;compare.open=true;
    }catch{show('暂时无法核对，请恢复连接后再保存')}
  }
  function change(id,value){
    const warning=$('quiz-answer-form')?.querySelector('.exam-error');if(warning?.textContent){warning.textContent='';$('toast').hidden=true}
    draft[id]=value;dirty=true;persist();clearTimeout(timer);
    show(conflict?'版本冲突，请先核对':'有未保存的输入');
    if(!conflict)timer=setTimeout(flush,650);else compareDraft();
  }
  const answers=()=>questions.map(q=>({question_id:q.id,user_answer:draft[q.id]||''}));
  async function flush(){
    clearTimeout(timer);
    if(inFlight)return inFlight;
    if(conflict){await compareDraft();return false}
    if(!dirty&&version>0){show('已保存到本机');return true}
    inFlight=(async()=>{
      do{
        const current=answers();
        show('正在保存…');
        try{
          const saved=await api('/assessments/'+a.id+'/draft',json({answers:current,version}));
          version=saved.version;stamp=saved.saved_at;draftHelp.replaceChildren();
          dirty=JSON.stringify(current)!==JSON.stringify(answers());
          if(dirty)persist();else try{sessionStorage.removeItem(key)}catch{}
        }catch(e){
          dirty=true;persist();conflict=e.message.includes('版本');
          show('保存未完成，当前输入已保留。'+e.message);
          if(conflict)await compareDraft();else if(e.status!==403)LocalCheck.attach(draftHelp,'draft');
          return false;
        }
      }while(dirty);
      show('已保存到本机');return true;
    })();
    try{return await inFlight}finally{inFlight=null}
  }
  show(conflict?'版本已变化，请核对':dirty?'已找回本页未保存的输入':stamp?'已保存到本机':'作答后自动保存到本机');
  if(conflict)compareDraft();
  const editor={draft,change,flush,dirty:()=>dirty,dispose:()=>clearTimeout(timer)};
  examEditor=editor;
  editor.controls=form=>{
    const actions=node('div',undefined,'exam-controls');
    const submit=node('button','提交答卷','primary');submit.type='submit';
    const save=examAction('保存草稿',flush);
    const pause=examAction('稍后继续',async()=>{if(await leaveExam())returnToSetup()});
    actions.append(submit,save,pause);
    const notice=node('p',undefined,'exam-error');notice.setAttribute('role','alert');
    form.append(state,draftHelp,compare,notice,actions);
    form.onsubmit=async e=>{
      e.preventDefault();if(quizBusy)return;
      const missing=questions.filter(q=>!q.is_optional&&!String(draft[q.id]||'').trim());
      if(missing.length){
        notice.textContent='请先完成第 '+missing.map(q=>q.ordinal).join('、')+' 题。必答题不能留空。';
        toast(notice.textContent);form.elements.namedItem(missing[0].id)?.[0]?.focus();return;
      }
      notice.textContent='';$('toast').hidden=true;
      const online=questions.some(q=>q.question_type==='short'&&draft[q.id]?.trim());
      if(!await examConfirm('确认交卷？','交卷后不能修改答案。'+(online?'先锁定本机答卷，联网评分需要另行确认。':'本次在本机判分，不调用在线评分。'),'确认交卷'))return;
      quizBusy=true;
      for(const el of form.elements)el.disabled=true;
      try{
        if(!await flush())return;
        try{
          await api('/assessments/'+a.id+'/submit',json({answers:answers(),version}));
        }catch(e){
          let latest;
          try{latest=(await api('/assessments/'+a.id)).assessment}catch{
            notice.textContent='交卷结果未确认，请先核对原任务。';
            LocalCheck.attach(notice,'submit','F4');
            submit.type='button';submit.textContent='核对交卷结果';submit.onclick=()=>openQuiz(a.id);return;
          }
          if(latest.status==='ready'){notice.textContent='未交卷，原稿已保留。'+e.message;LocalCheck.attach(notice,'submit','F3');return}
        }
        await openQuiz(a.id);
      }finally{quizBusy=false;for(const el of form.elements)el.disabled=false}
    };
    area.append(form);
  };
  return editor;
}
function renderExamState(area,a){
  const pending=['generating','grading','saving'].includes(a.status);
  const panel=node('section',undefined,'exam-panel');
  const title=node('h3',examStatus[a.status]||'请核对任务状态');
  const actions=node('div',undefined,'exam-controls');
  const detail=node('p',a.error||'');
  panel.setAttribute('role','status');panel.append(title,detail);
  if(a.operation_id){
    const tracking=node('details');tracking.append(node('summary','查看任务编号'),node('small',a.operation_id));panel.append(tracking);
  }
  if(pending)detail.textContent='可离开页面，稍后从测评历史查询。停止等待不会撤销已经发出的请求。';
  if(a.status==='saving')detail.textContent='正在本机保存评分结果，完成后自动显示成绩。';
  if(a.status==='submitted')detail.textContent='答卷已保存在本机，尚未计入成绩。可以稍后再评分。';
  if(a.status==='save_pending')detail.textContent='已收到完整评分。仅需在本机继续保存，不会再次联网。';
  if(a.status==='unknown')detail.textContent='原任务的结果尚未确认，可能已产生费用。请核对本机记录和服务方账单，不要重复发起。';
  async function run(endpoint,online){
    if(quizBusy||quizId!==a.id)return;
    const path='/assessments/'+a.id+'/'+endpoint;
    const payload={confirmed:!!online,operation:a.operation_id};
    if(online){
      try{if(!await authorizeOnline(path,payload))return}catch(e){toast(e.message);return}
    }
    quizBusy=true;
    try{
      await api(path,json(payload));
    }catch(e){toast('请核对原任务。'+e.message)}
    finally{quizBusy=false;await openQuiz(a.id)}
  }
  if(a.status==='submitted')actions.append(examAction(a.online_grade?'联网评分':'本机判分',()=>run('grade',a.online_grade),'primary'));
  if(a.status==='save_pending')actions.append(examAction('仅保存成绩',()=>run('save-result',false),'primary'));
  const insufficient=a.phase==='generation'&&/依据不足|不足以出题|缺少可用依据|无法覆盖全部选材/.test(a.error||'');
  if(a.status==='error'&&!insufficient)actions.append(examAction('重试本次任务',()=>run('retry',a.phase==='generation'||a.online_grade),'primary'));
  if(a.status==='error'&&insufficient)actions.append(examAction('重新选择资料',returnToSetup,'primary'));
  if(a.status==='save_pending')actions.append(LocalCheck.help('save'));
  if(!insufficient&&['error','unknown'].includes(a.status))
    actions.append(LocalCheck.help(a.phase==='generation'?'quiz':'grade',a.status==='unknown'?'F4':'F2'));
  if(pending||a.status==='unknown')actions.append(examAction('查询原任务',()=>openQuiz(a.id)));
  actions.append(examAction(pending?'停止等待':a.status==='submitted'?'稍后评分':'返回测评列表',returnToSetup));
  panel.append(actions);area.append(panel);
  if(a.submitted_at){
    const review=node('details',undefined,'exam-compare');review.append(node('summary','查看已交答卷'));
    for(const q of quizData.questions)review.append(node('p','第 '+q.ordinal+' 题 · '+q.content),node('p',a.submitted_answers[q.id]||'未选做'));
    area.append(review);
  }
}

function stopQuizTimers(){clearTimeout(quizPoll);clearInterval(quizTimer)}
let historyRevision=0;
async function renderQuizHistory(){const revision=++historyRevision;const data=await api('/assessments/history');if(revision!==historyRevision)return;const box=$('quiz-history');box.replaceChildren();if(!data.assessments.length){box.textContent='暂无测评。完成一次知识试炼，留下真实记录。';return}for(const a of data.assessments){const row=node('div',undefined,'quiz-history-row');const names=(a.document_ids||[a.document_id]).map(id=>removedMaterials.has(id)?'已删除资料':documents.find(x=>x.id===id)?.name||'资料');row.append(node('span',`${names.join('、')} · ${new Date(a.created_at).toLocaleString()} · ${a.question_count}题 · ${a.score===null?(examStatus[a.status]||'状态待确认'):a.score+'分'+(a.score_policy==='points-v3'?'':' · 旧规则')}`));const button=node('button',a.status==='completed'?'查看结果':'继续 / 查看','secondary');button.onclick=async()=>{if(await leaveExam())await openQuiz(a.id)};row.append(button);box.append(row)}}
async function openQuiz(id){const previousState=quizData?.assessment?.id+':'+quizData?.assessment?.status;stopQuizTimers();const seq=++quizSequence;quizId=id;sessionStorage.setItem(quizKey('active'),id);$('quiz-setup').hidden=true;$('quiz-session').hidden=false;try{const result=await api('/assessments/'+id);if(seq!==quizSequence)return;quizData=result;quizData.sources=remainingSources(quizData.sources);if(removedMaterials.has(quizData.assessment.document_id)){quizData.assessment.document_name='已删除资料';quizData.assessment.source_blocked=true}renderQuiz();if(previousState!==id+':'+quizData.assessment.status)renderQuizHistory().catch(e=>toast(e.message));if($('page-quiz').classList.contains('active')&&previousState!==id+':'+quizData.assessment.status&&['grading','completed'].includes(quizData.assessment.status))requestAnimationFrame(()=>{const target=$('quiz-results')||$('quiz-session');target.setAttribute('tabindex','-1');target.focus({preventScroll:true});target.scrollIntoView({behavior:'instant',block:'start'});});if($('page-quiz').classList.contains('active')&&['generating','grading','saving'].includes(quizData.assessment.status))quizPoll=setTimeout(()=>openQuiz(id),2000)}catch(e){if(seq!==quizSequence)return;const host=$('quiz-session');
  host.replaceChildren(node('p',e.status===403?'访问受限，请核对当前资料库。':'暂时无法读取试卷，请检查本机服务后重新读取。'));
  host.append(examAction('返回测评列表',returnToSetup));
  if(e.status!==403)host.append(examAction('重新读取',()=>openQuiz(id)),LocalCheck.help('paper'))}}
function returnToSetup(){stopQuizTimers();quizSequence++;examEditor?.dispose();examEditor=null;quizId=null;sessionStorage.removeItem(quizKey('active'));$('quiz-session').hidden=true;$('quiz-setup').hidden=false;renderQuizHistory().catch(e=>toast(e.message))}
function renderQuiz(){examEditor?.dispose();examEditor=null;const area=$('quiz-session');area.replaceChildren();const a=quizData.assessment;const header=node('div',undefined,'quiz-session-head');header.append(node('h2',a.document_name),node('span',a.grading_policy==='optional-short-v2'?`${a.question_count-1}道必答 + 1道简答选做`:`${a.question_count}题 · 原必答规则`,'pill'));area.append(header);area.append(costNotice());
if(a.source_blocked&&!['completed','saving','save_pending','unknown'].includes(a.status)){
  area.append(node('p','原件已删除、暂不可用或读取范围无法核实。已保存的答卷会保留。请核对资料后重新出题。','honest-empty'));
  const back=node('button','返回测评列表','secondary');back.onclick=returnToSetup;area.append(back);return;
}
if(a.status==='completed'){renderQuizResult(area);return}
if(a.status!=='ready'){renderExamState(area,a);return}
const clock=node('span','','pill');header.append(clock);const tick=()=>{const sec=Math.max(0,Math.floor((Date.now()-new Date(a.started_at))/1000));clock.textContent=`用时 ${Math.floor(sec/60)}:${String(sec%60).padStart(2,'0')}`};tick();quizTimer=setInterval(tick,1000);
const editor=mountDraft(a,area,quizData.questions),draft=editor.draft;const form=node('form');form.id='quiz-answer-form';quizData.questions.forEach((q,i)=>{const card=node('article',undefined,'quiz-question'+(q.is_optional?' quiz-optional':''));card.append(node('small',`${i+1} / ${a.question_count} · ${typeNames[q.question_type]}${q.is_optional?' · 选做':''} · ${difficultyNames[q.difficulty]} · ${q.topic}`),node('h3',q.content));if(q.question_type==='short'){if(q.is_optional)card.append(node('p','选做题：留空不扣分，不计入总分或掌握度；作答后计入对应满分。用1～3句话、1～2个要点回答即可。','quiz-optional-note'));const label=node('label',q.is_optional?'你的答案（选做，可留空）':'你的答案');label.htmlFor='answer-'+q.id;const input=node('textarea');input.id='answer-'+q.id;input.name=q.id;input.maxLength=10000;input.placeholder=q.is_optional?'愿意尝试再填写，留空即可跳过。':'';input.value=draft[q.id]||'';input.oninput=()=>{editor.change(q.id,input.value)};card.append(label,input)}else for(const [key,value] of Object.entries(q.options)){const label=node('label',undefined,'quiz-option');const input=node('input');input.type='radio';input.name=q.id;input.value=key;input.checked=draft[q.id]===key;input.onchange=()=>{editor.change(q.id,key)};label.append(input,node('span',`${key}. ${value}`));card.append(label)}form.append(card)});
editor.controls(form)}
function renderQuizResult(area){const a=quizData.assessment,questions=quizData.questions;const correct=questions.filter(q=>q.earned_score===(q.max_score??1)).length,partial=questions.filter(q=>q.earned_score>0&&q.earned_score<(q.max_score??1)).length;const skipped=questions.filter(q=>q.is_skipped).length,scored=questions.length-skipped;const result=node('div',undefined,'quiz-result');result.id='quiz-results';const chart=node('div');chart.id='quiz-ring';chart.setAttribute('role','img');chart.setAttribute('aria-label',`测评得分${a.score}分`);result.append(chart,node('div',`总分 ${a.score} / 100\n正确 ${correct}题 · 部分正确 ${partial}题 · 错误 ${scored-correct-partial}题\n计分 ${scored}题 · 选做跳过 ${skipped}题（不计分）\n答题用时 ${a.elapsed_seconds}秒\n${a.score_policy==='points-v3'?'总分按实得分合计除以满分合计计算，跳过选做题不计入满分。':'旧规则 · 保留原始成绩，不纳入新统计。'}`,'quiz-result-text'));area.append(result);if(window.echarts){ringChart?.dispose();ringChart=echarts.init(chart);ringChart.setOption({animation:false,title:{text:String(a.score),subtext:'本次得分',left:'center',top:'32%',textStyle:{fontSize:32,color:'#61458d'}},series:[{type:'pie',radius:['65%','82%'],label:{show:false},data:[{value:a.score,itemStyle:{color:'#8460a3'}},{value:100-a.score,itemStyle:{color:'#e7dded'}}]}]})}else chart.textContent=`得分 ${a.score}分（图表资源未加载）`;
questions.forEach((q,i)=>{const grade=q.is_skipped?'skipped':q.earned_score===(q.max_score??1)?'correct':q.earned_score>0&&q.earned_score<(q.max_score??1)?'partial':'incorrect';const verdict={correct:'✓ 回答正确',partial:'△ 部分正确',incorrect:'✕ 回答错误',skipped:'— 未选做（不计分）'}[grade];const card=node('article',undefined,'quiz-question quiz-grade-'+grade);card.append(node('small',`${i+1} · ${typeNames[q.question_type]}${q.is_optional?' · 选做':''} · ${q.topic}`),node('strong',verdict,'quiz-verdict '+grade),node('h3',q.content));for(const [k,v]of Object.entries(q.options)){const selected=q.user_answer===k;const isCorrect=q.reference_answer===k;card.append(node('p',`${k}. ${v}${isCorrect?' · 正确答案':''}${selected?' · 你的选择':''}`,'quiz-reviewed-option '+(isCorrect?'correct':selected?'incorrect':'neutral')))}if(q.question_type==='short'){const label=node('label','你的答案 · '+verdict);const answer=node('textarea');answer.id='review-'+q.id;answer.value=q.user_answer||'未作答';answer.readOnly=true;answer.className='quiz-reviewed-answer '+grade;label.htmlFor=answer.id;card.append(label,answer)}else card.append(node('p','你的答案：'+(q.user_answer||'未作答'),'quiz-reviewed-answer '+grade));card.append(node('p','参考答案：'+q.reference_answer,'quiz-reference-answer'),node('strong',q.is_skipped?'本题未选做，不计入总分或掌握度':`本题得分 ${q.earned_score}${q.max_score!=null?' / '+q.max_score:'（旧规则）'}`));if(!q.is_skipped)card.append(node('p',q.feedback));const detail=node('details');detail.append(node('summary','查看资料依据与评分要点'));detail.append(node('p',q.rubric.join('；')));for(const ref of q.source_refs){const s=quizData.sources.find(x=>x.source_id===ref);if(s?.deleted)detail.append(node('p',s.reason==='removed'?'原件已删除':'来源暂不可用'));else if(s)CitationCheck.bind(detail,s,[a.id,q.id],true);else detail.append(node('p','原文位置无法核实。'))}card.append(detail);area.append(card)});const back=node('button','开始新测评','primary');back.onclick=returnToSetup;area.append(back);renderQuizHistory().catch(e=>toast(e.message));refresh();}
$('quiz-start').onclick=async()=>{
  const doc=$('quiz-document').value;
  if(!doc||!quizLibrary){toast('请选择已解析资料');return}
  const button=$('quiz-start'),key=quizKey('create-pending');
  button.disabled=true;
  $('quiz-recovery')?.remove();
  try{
    const pending=JSON.parse(sessionStorage.getItem(key)||'null');
    const count=Number($('quiz-count').value);
    if(pending){
      const known=await api('/assessments/requests/'+encodeURIComponent(pending.id));
      if(known.assessment_id){
        sessionStorage.removeItem(key);
        await openQuiz(known.assessment_id);return;
      }
      throw Error('原任务仍未确认');
    }

    const chosen=await readingRange.prepare('quiz-document');
    if(!chosen)return;
    const signature=JSON.stringify(chosen.selection_versions);
    const request=pending?.signature===signature&&pending.count===count?pending:{signature,count,id:crypto.randomUUID()};
    const payload={confirmed:true,...chosen,question_count:count,request_id:request.id};
    if(!await authorizeOnline('/assessments',payload))return;
    sessionStorage.setItem(key,JSON.stringify(request));
    const result=await api('/assessments',json(payload));
    sessionStorage.removeItem(key);
    await openQuiz(result.assessment_id);
  }catch(e){
    if(e.status===400)sessionStorage.removeItem(key);
    const unknown=!!sessionStorage.getItem(key);
    const panel=node('div',undefined,'check-inline');panel.id='quiz-recovery';
    panel.append(node('p',e.status===403?'访问受限，请核对资料库。':unknown?'出题未确认。请先查询原任务，不要重复出题。':e.message));
    if(unknown&&e.status!==403){
      const original=sessionStorage.getItem(key);
      const request=JSON.parse(original);
      panel.append(LocalCheck.lookup('/assessments/requests/',request.id,'assessment_id',async id=>{
        if(sessionStorage.getItem(key)===original)sessionStorage.removeItem(key);
        panel.remove();await openQuiz(id);
      }),LocalCheck.help('quiz','F4'));
    }else if(e.status!==403&&!/资料|范围|选材/.test(e.message))panel.append(LocalCheck.help('quiz'));
    $('quiz-setup').append(panel);
  }finally{button.disabled=false}
};
// Module entry/exit is coordinated by modules.js.
window.addEventListener('resize',()=>{ringChart?.resize()});

function updateQuizDistribution(){const n=Number($('quiz-count').value);const b=Math.floor((n-1)/2);$('quiz-distribution').textContent=`${n-1-b}道单选 + ${b}道判断 + 1道简答（选做） · 留空不计分，作答后计入满分`;}$('quiz-count').addEventListener('change',updateQuizDistribution);updateQuizDistribution();
