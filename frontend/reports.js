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
  for(const report of data.reports){const row=node('article',undefined,'report-history-row'),text=node('div');text.append(node('strong',`${reportTime(report.period_start)} → ${reportTime(report.period_end)}`),node('p',`${reportStates[report.status]||report.status} · 生成于 ${reportTime(report.created_at)}`,'small'));const view=node('button','查看','secondary');view.onclick=()=>openReport(report.id,true).catch(e=>toast(e.message));row.append(text,view);box.append(row)}
}
async function loadReports(){
  await renderReportHistory();
  if(!$('page-reports').classList.contains('active'))return;
  const active=reportId||localStorage.getItem('report-active');if(active)await openReport(active);
}
async function openReport(id,focus=false){
  clearTimeout(reportPoll);const sequence=++reportSequence;reportId=id;localStorage.setItem('report-active',id);
  const data=await api('/reports/'+id);if(sequence!==reportSequence)return;
  const report=data.report,area=$('report-detail');area.hidden=false;area.replaceChildren();$('report-generate').disabled=report.status==='generating';
  const header=node('div',undefined,'report-detail-head');header.append(node('h2','你的学习复盘'),node('span',reportStates[report.status]||report.status,'pill'));area.append(header);
  if(report.status==='generating'){
    area.append(node('p','已保存统计快照，正在生成学习观察与建议。可以离开页面，稍后从历史继续。','honest-empty'));
    reportPoll=setTimeout(()=>openReport(id).catch(reportReadError),2000);
  }else if(report.status==='error'){
    area.append(node('p',report.error||'生成失败，请重试','notice'));const retry=node('button','使用原快照重试','primary');retry.onclick=async()=>{retry.disabled=true;try{await api(`/reports/${id}/retry`,{method:'POST'});await openReport(id)}catch(e){toast(e.message);retry.disabled=false}};area.append(retry);
  }else if(report.status==='completed'){
    const download=node('a','下载 Markdown','primary');download.href=`/api/reports/${id}/download`;download.setAttribute('download','');area.append(download,renderReportMarkdown(report.content||''));
  }
  if(report.status!=='generating'){
    const remove=node('button','删除这份报告','text-button');remove.onclick=()=>{const confirm=node('button','确认删除报告','secondary'),cancel=node('button','取消','secondary');confirm.onclick=async()=>{try{await api('/reports/'+id,{method:'DELETE'});localStorage.removeItem('report-active');reportId=null;reportSequence++;area.hidden=true;await renderReportHistory();toast('报告已删除')}catch(e){toast(e.message)}};cancel.onclick=()=>openReport(id).catch(e=>toast(e.message));remove.replaceWith(confirm,cancel)};area.append(remove);
    await renderReportHistory();
  }
  if(focus){area.setAttribute('tabindex','-1');area.focus({preventScroll:true});area.scrollIntoView({behavior:'instant',block:'start'})}
}
function reportReadError(error){toast(error.message);const area=$('report-detail');area.hidden=false;const button=node('button','重新读取报告','secondary');button.onclick=()=>openReport(reportId).catch(reportReadError);area.replaceChildren(node('p',error.message,'notice'),button);$('report-generate').disabled=false}
$('report-period').onchange=e=>{$('report-dates').hidden=e.target.value!=='custom'};
$('report-generate').onclick=async()=>{
  if(reportLoading)return;
  const payload=reportPayload();if(payload.period==='custom'&&(!payload.start_date||!payload.end_date)){toast('请先选择开始和结束日期');return}
  reportLoading=true;$('report-generate').disabled=true;
  try{
    // Retain the request token if the response is lost; the server reuses the snapshot.
    let pending;try{pending=JSON.parse(localStorage.getItem('report-request')||'null')}catch{}
    const signature=JSON.stringify(payload);if(!pending||pending.signature!==signature)pending={signature,request_id:crypto.randomUUID()};localStorage.setItem('report-request',JSON.stringify(pending));
    const result=await api('/reports/generate',json({...payload,request_id:pending.request_id}));localStorage.removeItem('report-request');
    await renderReportHistory();await openReport(result.report_id,true);
  }catch(e){toast(e.message);$('report-generate').disabled=false}finally{reportLoading=false}
};
window.addEventListener('zhixu:page-change',event=>{if(event.detail.page!=='reports'){clearTimeout(reportPoll);reportSequence++}});
