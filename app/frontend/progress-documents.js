/* Document scores and evidence-based overview. This module never changes study status. */
(()=>{
  'use strict';
  const mounted=new WeakMap();
  const states={
    not_started:['尚未开始','unknown'],
    learning:['学习中','learning'],
    in_progress:['学习中','learning'],
    review_needed:['待巩固','review'],
    completed:['有有效测评','completed']
  };
  const metrics=[
    ['documents','学习资料','份','当前范围的资料数量'],
    ['ready','可检索资料','份','含已注明局限的部分解析资料'],
    ['source_checks','核对原文','次','成功展开原文的次数，同次请求只计一次'],
    ['answered','成功回答','次','已成功完成的助手回复'],
    ['assessments','已完成测评','次','逐题分值完整且已成功保存'],
    ['graded_questions','已评题目','题','有效已评分题数，含未答得零分的必答题，选做跳过除外'],
    ['average_score','测评平均分','分','有效测评百分制分数的算术平均'],
    ['weak_points','待巩固知识点','个','有实际失分的知识点，按知识点去重']
  ];
  const validCount=value=>typeof value==='number'&&Number.isInteger(value)&&value>=0;
  const validScore=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=100;
  const score=value=>new Intl.NumberFormat('zh-CN',{maximumFractionDigits:2}).format(value);

  function mount({root,api,summaryRoot}={}){
    if(!root||root.nodeType!==1)throw new TypeError('ProgressDocuments需要有效的root容器');
    if(typeof api!=='function')throw new TypeError('ProgressDocuments需要api函数');
    if(summaryRoot&&summaryRoot.nodeType!==1)throw new TypeError('summaryRoot须为页面容器');
    if(summaryRoot===root)throw new TypeError('成绩与总览须使用两个不同容器');
    mounted.get(root)?.destroy();
    const document=root.ownerDocument;
    const make=(tag,text,className)=>{
      const element=document.createElement(tag);
      if(text!==undefined)element.textContent=text;
      if(className)element.className=className;
      return element;
    };
    const shell=make('section',undefined,'progress-documents');
    shell.setAttribute('aria-label','文档成绩');
    const heading=make('div',undefined,'progress-documents-heading');
    const title=make('div');title.append(make('h2','资料与测评成绩'),make('p','仅汇总逐题得分和满分可核对的有效测评。多资料试卷按整卷展示，全部资料汇总仅计一次。旧成绩在知识试炼中保留。','progress-documents-description'));
    const reload=make('button','刷新成绩','progress-documents-reload');reload.type='button';heading.append(title,reload);
    const notice=make('p','','progress-documents-notice');notice.setAttribute('role','status');notice.setAttribute('aria-live','polite');
    const list=make('div',undefined,'progress-documents-list');list.setAttribute('role','list');
    shell.append(heading,notice,list);root.replaceChildren(shell);
    let summaryShell=null,summaryBody=null,summaryNotice=null,summaryTotals=null;
    if(summaryRoot){
      summaryShell=make('section',undefined,'progress-documents-summary');summaryShell.setAttribute('aria-label','学习进度总览');
      summaryNotice=make('p','','progress-documents-notice');summaryNotice.setAttribute('role','status');summaryNotice.setAttribute('aria-live','polite');
      summaryBody=make('div',undefined,'progress-documents-stats');
      summaryTotals=make('div',undefined,'progress-documents-answer-totals');summaryTotals.hidden=true;
      summaryShell.append(make('h2','自动学习记录'),summaryNotice,summaryBody,summaryTotals,make('p','提问反映学习活动；掌握度依据测评证据。这里不计算课程完成百分比。','progress-documents-description'));
      summaryRoot.replaceChildren(summaryShell);
    }
    let selected=null,destroyed=false,request=0,controller=null;

    function message(parent,text,error=false){
      const box=make('div',text,'progress-documents-empty'+(error?' progress-documents-empty--error':''));
      if(error){
        const retry=make('button','重试读取','progress-documents-retry');retry.type='button';retry.addEventListener('click',()=>void refresh());box.append(retry);
      }
      parent.replaceChildren(box);
    }
    function renderRows(rows){
      list.replaceChildren();
      const filtered=selected===null?rows:rows.filter(row=>row.document_id===selected);
      if(!filtered.length){message(list,selected===null?'还没有学习资料。上传资料后，这里会自动记录测评成绩。':'没有找到这份资料，它可能已被删除。请重新选择资料。');return}
      for(const row of filtered){
        const card=make('article',undefined,'progress-documents-card');card.setAttribute('role','listitem');
        const header=make('div',undefined,'progress-documents-card-heading');
        const state=states[row.status]||['状态待确认','unknown'];
        const name=make('h3',typeof row.name==='string'&&row.name?row.name:'未命名资料');
        const badge=make('span',state[0],'progress-documents-status progress-documents-status--'+state[1]);
        header.append(name,badge);
        const values=make('dl',undefined,'progress-documents-values');
        for(const [key,label] of [['assessment_count','完成测评'],['highest_score','最高分'],['average_score','平均分']]){
          const cell=make('div');let value;
          if(key==='assessment_count')value=validCount(row[key])?`${row[key]} 次`:'待接入';
          else value=row[key]===null?(row.excluded?'暂无有效样本':'暂未测评'):validScore(row[key])?`${score(row[key])} 分`:'待接入';
          cell.append(make('dt',label),make('dd',value));values.append(cell);
        }
        card.append(header,values);if(row.excluded)card.append(make('p',row.excluded+' 次旧规则或依据不足的成绩未纳入汇总。','progress-documents-description'));list.append(card);
      }
    }
    function renderSummary(stats){
      summaryBody.replaceChildren();let missing=false;
      for(const [key,label,unit,explanation] of metrics){
        const item=make('article',undefined,'progress-documents-stat');
        let text,hasValue=false;
        if(key==='average_score'){
          if(stats[key]===null)text=stats.excluded?'暂无有效样本':'暂未测评';
          else if(validScore(stats[key])){text=score(stats[key]);hasValue=true}
          else{text='待接入';missing=true}
        }else if(validCount(stats[key])){text=String(stats[key]);hasValue=true}
        else{text='待接入';missing=true}
        item.append(make('span',label,'progress-documents-stat-label'));
        const value=make('strong',text,'progress-documents-stat-value');if(hasValue)value.append(make('small',unit));
        item.append(value,make('p',explanation,'progress-documents-stat-caption'));summaryBody.append(item);
      }
      const answerLine=make('p',undefined,'progress-documents-answer-line');
      answerLine.append(make('span','累计逐题','progress-documents-answer-label'));
      for(const [key,label] of [['correct_questions','答对'],['partial_questions','部分正确'],['incorrect_questions','错误'],['answered_questions','实际作答'],['skipped_questions','选做跳过']]){
        const item=make('span',undefined,'progress-documents-answer-item'),known=validCount(stats[key]);
        item.append(document.createTextNode(label+' '),make('strong',known?String(stats[key]):'待接入'));
        if(known)item.append(document.createTextNode(' 题'));else missing=true;
        answerLine.append(item);
      }
      summaryTotals.replaceChildren(answerLine,make('p','必答题未答计0分并计入错误；选做跳过不计入已评题数或错误。实际作答仅统计已填写答案的已评题目。','progress-documents-answer-caption'));
      summaryTotals.hidden=false;
      summaryNotice.textContent=missing?'部分统计字段待接入；已显示的数据来自当前接口。':selected===null?'全部资料范围':'当前所选资料范围';
    }
    function errorText(reason,fallback){return reason instanceof Error&&reason.message?reason.message:fallback}
    async function refresh(){
      if(destroyed)return {status:'destroyed'};
      const version=++request;controller?.abort();controller=new AbortController();
      const options={signal:controller.signal};
      const suffix=selected===null?'':'?document_id='+encodeURIComponent(selected);
      shell.dataset.state='loading';shell.setAttribute('aria-busy','true');reload.disabled=true;notice.textContent='正在读取文档成绩…';
      message(list,'正在读取…');
      if(summaryShell){summaryShell.dataset.state='loading';summaryShell.setAttribute('aria-busy','true');summaryNotice.textContent='正在汇总真实学习记录…';summaryTotals.hidden=true;message(summaryBody,'正在读取…')}
      const results=await Promise.allSettled([
        Promise.resolve().then(()=>api('/progress',options)),
        summaryShell?Promise.resolve().then(()=>api('/progress/stats'+suffix,options)):Promise.resolve(null)
      ]);
      if(destroyed)return {status:'destroyed'};
      if(version!==request)return {status:'stale'};
      const [documentsResult,statsResult]=results;
      let errors=0;
      if(documentsResult.status==='fulfilled'&&Array.isArray(documentsResult.value?.progress)&&documentsResult.value.progress.every(row=>row&&typeof row==='object')){
        renderRows(documentsResult.value.progress);shell.dataset.state='ready';notice.textContent=selected===null?'全部资料 · 仅展示真实测评结果':'所选资料 · 仅展示真实测评结果';
      }else{
        errors++;shell.dataset.state='error';notice.textContent='文档成绩读取失败';message(list,documentsResult.status==='rejected'?errorText(documentsResult.reason,'暂时无法读取成绩，请重试。'):'成绩数据格式不完整，请重试。',true);
      }
      shell.removeAttribute('aria-busy');reload.disabled=false;
      if(summaryShell){
        if(statsResult.status==='fulfilled'&&statsResult.value&&typeof statsResult.value==='object'&&!Array.isArray(statsResult.value)){
          renderSummary(statsResult.value);summaryShell.dataset.state='ready';
        }else{
          errors++;summaryShell.dataset.state='error';summaryNotice.textContent='统计读取失败';message(summaryBody,statsResult.status==='rejected'?errorText(statsResult.reason,'暂时无法读取统计，请重试。'):'统计数据格式不完整，请重试。',true);
        }
        summaryShell.removeAttribute('aria-busy');
      }
      return {status:errors===0?'ready':errors===2||!summaryShell?'error':'partial'};
    }
    function setDocument(id){
      if(id!==null&&id!==undefined&&typeof id!=='string')throw new TypeError('documentId须为字符串或null');
      selected=typeof id==='string'&&id.trim()?id:null;return refresh();
    }
    function destroy(){
      if(destroyed)return;destroyed=true;++request;controller?.abort();reload.removeEventListener('click',onReload);
      shell.remove();summaryShell?.remove();if(mounted.get(root)===instance)mounted.delete(root);
    }
    const onReload=()=>void refresh();reload.addEventListener('click',onReload);
    shell.dataset.state='idle';message(list,'进入旅程记录后读取文档成绩。');
    if(summaryShell){summaryShell.dataset.state='idle';message(summaryBody,'进入旅程记录后读取学习统计。')}
    const instance={refresh,setDocument,destroy};mounted.set(root,instance);return instance;
  }
  window.ProgressDocuments=Object.freeze({mount});
})();
