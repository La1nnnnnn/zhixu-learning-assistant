// Markdown is built from text nodes. No model-supplied HTML, image or link is executed.
function reportInline(target,text){
  const pattern=/(\*\*([^*]+)\*\*|`([^`]+)`)/g;let cursor=0,match;
  while((match=pattern.exec(text))){target.append(document.createTextNode(text.slice(cursor,match.index)),node(match[2]?'strong':'code',match[2]||match[3]));cursor=pattern.lastIndex}
  target.append(document.createTextNode(text.slice(cursor)));
}
function renderReportMarkdown(text){
  const root=node('div',undefined,'report-markdown'),lines=text.replace(/\r/g,'').split('\n');let i=0;
  const cells=line=>line.trim().replace(/^\|/,'').replace(/\|$/,'').split(/(?<!\\)\|/).map(x=>x.trim().replace(/\\\|/g,'|'));
  const append=(tag,value,parent=root)=>{const el=node(tag);reportInline(el,value);parent.append(el);return el};
  while(i<lines.length){const line=lines[i];
    if(!line.trim()){i++;continue}
    if(/^```/.test(line)){const code=[];i++;while(i<lines.length&&!/^```/.test(lines[i]))code.push(lines[i++]);const pre=node('pre');pre.append(node('code',code.join('\n')));root.append(pre);i++;continue}
    const heading=line.match(/^(#{1,6})\s+(.+)$/);if(heading){append('h'+heading[1].length,heading[2]);i++;continue}
    if(/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)){root.append(node('hr'));i++;continue}
    if(line.includes('|')&&i+1<lines.length&&/^\s*\|?\s*:?-{3,}:?\s*\|/.test(lines[i+1])){
      const wrap=node('div',undefined,'report-table-wrap'),table=node('table'),thead=node('thead'),head=node('tr'),body=node('tbody');
      for(const c of cells(line))append('th',c,head);thead.append(head);table.append(thead,body);i+=2;
      while(i<lines.length&&lines[i].includes('|')&&lines[i].trim()){const row=node('tr');for(const c of cells(lines[i++]))append('td',c,row);body.append(row)}wrap.append(table);root.append(wrap);continue
    }
    const list=line.match(/^\s*(?:([-+*])|(\d+)\.)\s+(.+)$/);
    if(list){const tag=list[2]?'ol':'ul',box=node(tag);root.append(box);while(i<lines.length){const item=lines[i].match(/^\s*(?:([-+*])|(\d+)\.)\s+(.+)$/);if(!item||(item[2]?'ol':'ul')!==tag)break;append('li',item[3],box);i++}continue}
    if(/^>\s?/.test(line)){append('blockquote',line.replace(/^>\s?/,''));i++;continue}
    append('p',line);i++;
  }return root;
}

let reportId=null,reportPoll=null,reportLoading=false,reportSequence=0;
const reportStates={generating:'生成中',completed:'已完成',error:'生成失败',pending:'待处理'};
const reportTime=value=>new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'short',timeStyle:'short'}).format(new Date(value));
function reportPayload(){const value={period:$('report-period').value};if(value.period==='custom'){value.start_date=$('report-start').value;value.end_date=$('report-end').value}return value}
async function renderReportHistory(){
  const data=await api('/reports'),box=$('report-history');box.replaceChildren();
  if(!data.reports.length){box.append(node('p','暂无报告。完成问答或测评后，生成一份复盘。'));return}
  for(const report of data.reports){const row=node('article',undefined,'report-history-row'),text=node('div');text.append(node('strong',`${reportTime(report.period_start)} → ${reportTime(report.period_end)}`),node('p',`${reportStates[report.status]||report.status} · ${report.formula_version==='points-v3'?'按满分统计':'旧规则'} · 生成于 ${reportTime(report.created_at)}`,'small'));const view=node('button','查看','secondary');view.onclick=()=>openReport(report.id,true).catch(e=>toast(e.message));row.append(text,view);box.append(row)}
}
async function loadReports(){
  await renderReportHistory();
  if(!$('page-reports').classList.contains('active'))return;
  const active=reportId||localStorage.getItem('report-active:'+libraryKey);if(active)await openReport(active);
}
async function openReport(id,focus=false){
  clearTimeout(reportPoll);const sequence=++reportSequence;reportId=id;localStorage.setItem('report-active:'+libraryKey,id);
  const data=await api('/reports/'+id);if(sequence!==reportSequence)return;
  const report=data.report,area=$('report-detail');area.hidden=false;area.replaceChildren();$('report-generate').disabled=report.status==='generating';
  const header=node('div',undefined,'report-detail-head');header.append(node('h2','你的学习复盘'),node('span',reportStates[report.status]||report.status,'pill'));area.append(header);
  if(report.status==='generating'){
    area.append(node('p','已保存统计快照，正在生成学习观察与建议。可以离开页面，稍后从历史继续。','honest-empty'));
    reportPoll=setTimeout(()=>openReport(id).catch(reportReadError),2000);
  }else if(report.status==='error'){
    area.append(node('p',report.error||'生成失败，请重试','notice'));const retry=node('button','使用原快照重试','primary');retry.onclick=async()=>{retry.disabled=true;try{await api(`/reports/${id}/retry`,{method:'POST'});await openReport(id)}catch(e){toast(e.message);retry.disabled=false}};area.append(retry,LocalCheck.help('weekly'));
  }else if(report.status==='completed'){
    if(report.formula_version!=='points-v3')area.append(node('p','旧规则 · 以下保留生成时的内容，未重新计算。','notice'));
    const download=node('button','导出 Markdown','primary');
    download.onclick=()=>LocalExport.open('weekly',id);
    area.append(download,renderReportMarkdown(report.content||''));
  }
  if(report.status!=='generating'){
    const remove=node('button','删除这份报告','text-button');remove.onclick=()=>{const confirm=node('button','确认删除报告','secondary'),cancel=node('button','取消','secondary');confirm.onclick=async()=>{try{await api('/reports/'+id,{method:'DELETE'});localStorage.removeItem('report-active:'+libraryKey);reportId=null;reportSequence++;area.hidden=true;await renderReportHistory();toast('报告已删除')}catch(e){toast(e.message)}};cancel.onclick=()=>openReport(id).catch(e=>toast(e.message));remove.replaceWith(confirm,cancel)};area.append(remove);
    await renderReportHistory();
  }
  if(focus){area.setAttribute('tabindex','-1');area.focus({preventScroll:true});area.scrollIntoView({behavior:'instant',block:'start'})}
}
function reportReadError(error){toast(error.message);const area=$('report-detail');area.hidden=false;const button=node('button','重新读取报告','secondary');button.onclick=()=>openReport(reportId).catch(reportReadError);area.replaceChildren(node('p',error.message,'notice'),button);if(error.status!==403)LocalCheck.attach(area,'weekly','F4');$('report-generate').disabled=false}
$('report-period').onchange=e=>{$('report-dates').hidden=e.target.value!=='custom'};
const previewBox=$('report-summary');
let previewRevision=0;
for(const id of ['report-period','report-start','report-end']){
  $(id).addEventListener('change',()=>{previewRevision++;previewBox.hidden=true});
}
$('report-preview').onclick=async()=>{
  const rev=++previewRevision;
  previewBox.hidden=false;
  previewBox.replaceChildren(node('p','正在读取本机记录…'));
  try{
    const s=await api('/reports/preview',json(reportPayload()));
    if(rev!==previewRevision)return;
    previewBox.replaceChildren(node('p',reportTime(s.period_start)+' 至 '+reportTime(s.period_end)+'（北京时间，不含终点）'));
    if(!s.questions&&!s.source_checks&&!s.assessments&&!s.submitted_only){
      previewBox.append(node('p',s.excluded?'仅有旧规则或依据不足的成绩，请查看测评历史。':'该时段暂无学习记录'));return
    }
    previewBox.append(node('p','成功问答 '+s.answered+' 次 · 核对原文 '+s.source_checks+' 次 · 已交卷未出成绩 '+s.submitted_only+' 次'));
    previewBox.append(node('p',s.assessments?'有效测评 '+s.assessments+' 次 · 平均分 '+s.average_score+' · 计分 '+s.graded_questions+' 题':s.has_history?'本期暂无有效测评':'暂未测评'));
    for(const x of s.weak_points)previewBox.append(node('p',x.topic+' · '+x.earned_score+' / '+x.max_score+' 分 · '+x.question_count+' 题 · '+x.assessment_count+' 次测评'));
    if(s.excluded)previewBox.append(node('p',s.excluded+' 条旧规则或依据不足的记录未纳入。'));
  }catch(e){if(rev===previewRevision)previewBox.replaceChildren(node('p',e.message))}
};
$('report-generate').onclick=async()=>{
  if(reportLoading)return;
  const payload=reportPayload();if(payload.period==='custom'&&(!payload.start_date||!payload.end_date)){toast('请先选择开始和结束日期');return}
  $('weekly-recovery')?.remove();
  let pending;
  reportLoading=true;$('report-generate').disabled=true;$('toast').hidden=true;
  try{
    // Retain the request token if the response is lost; the server reuses the snapshot.
    try{pending=JSON.parse(localStorage.getItem('report-request:'+libraryKey)||'null')}catch{}
    const signature=JSON.stringify(payload);if(pending?.signature===signature){
      const known=await api('/reports/requests/'+encodeURIComponent(pending.request_id));
      if(known.report_id){await openReport(known.report_id,true);localStorage.removeItem('report-request:'+libraryKey);return}
      throw Error('原任务仍未确认');
    }else pending={signature,request_id:crypto.randomUUID()};
    localStorage.setItem('report-request:'+libraryKey,JSON.stringify(pending));
    const result=await api('/reports/generate',json({...payload,request_id:pending.request_id}));
    await renderReportHistory();await openReport(result.report_id,true);localStorage.removeItem('report-request:'+libraryKey);
  }catch(e){
    if(e.status===400)localStorage.removeItem('report-request:'+libraryKey);
    const unknown=!e.status||e.status>=500;
    const text=e.status===403?'访问受限，请核对当前资料库。':unknown?'报告结果未确认，再次点击将先核对原任务。':e.message;
    toast(text);$('report-generate').disabled=false;
    const panel=node('div',undefined,'check-inline');panel.id='weekly-recovery';panel.append(node('p',text));
    if(unknown&&pending?.request_id)panel.append(LocalCheck.lookup('/reports/requests/',pending.request_id,'report_id',async id=>{
      await openReport(id,true);
      const key='report-request:'+libraryKey;
      if(JSON.parse(localStorage.getItem(key)||'null')?.request_id===pending.request_id)localStorage.removeItem(key);
      panel.remove();
    }));
    if(e.status!==403&&!/暂无|日期|时段|学习记录/.test(text))LocalCheck.attach(panel,'weekly',unknown?'F4':'F2');
    $('report-summary').before(panel);
  }finally{reportLoading=false}
};
window.addEventListener('zhixu:page-change',event=>{if(event.detail.page!=='reports'){clearTimeout(reportPoll);reportSequence++}});
