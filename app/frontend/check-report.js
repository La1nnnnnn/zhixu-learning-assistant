/* Only closed sets of public labels. Task text, paths and error objects never enter a report. */
window.CheckReport=(()=>{
  const version=document.querySelector('meta[name="zx-report-version"]')?.content;
  const labels={runtime:'启动环境',config:'在线配置',network:'网络状态',files:'资料文件',progress:'处理进度',
    text:'已读原文',search:'本机检索',storage:'本机保存',tasks:'未完成任务',advice:'辅助诊断'};
  const states={checked:'已核对',limited:'有限可用',attention:'需处理',empty:'暂无记录',unresolved:'尚未定位'};
  const tasks={omitted:'已省略',settings:'设置检查',upload:'资料上传',parse:'资料处理',remove:'资料清理',ask:'资料问答',
    search:'本机检索',quiz:'生成试卷',paper:'读取试卷',preview:'读取导出预览',draft:'保存草稿',
    submit:'交卷',grade:'试卷评分',save:'保存成绩',weekly:'学习周报',log:'资料追踪日志',
    export:'本机导出',note:'保存笔记'};
  const groups={F2:'处理受阻',F3:'提交或保存受阻',F4:'结果未确认',none:'未指定失败步骤'};
  const button=LocalCheck.button;
  const safe=(dict,k)=>typeof k==='string'&&Object.hasOwn(dict,k);
  function build(step,group,records){
    if(!/^知序 Beta · [0-9]{1,6}$/.test(version))return null;
    if(!safe(tasks,step)||!safe(groups,group)||!Array.isArray(records)||!records.length)return null;
    const entries=new Map();
    for(const row of records){
      if(!Array.isArray(row)||row.length!==2||!safe(labels,row[0])||!safe(states,row[1])||entries.has(row[0]))return null;
      entries.set(row[0],row[1]);
    }
    const keys=Object.keys(labels).filter(x=>entries.has(x));
    return {'版本':version,'失败步骤':tasks[step],'错误摘要':groups[group],
      '已完成检查':keys.map(k=>labels[k]),'检查结果':Object.fromEntries(keys.map(k=>[labels[k],states[entries.get(k)]]))};
  }
  const markdown=r=>['# 知序 · 本机检查摘要','','- 版本　'+r.版本,'- 失败步骤　'+r.失败步骤,
    '- 错误摘要　'+r.错误摘要,'- 已完成检查　'+r.已完成检查.join('、'),'','## 检查结果','',
    ...r.已完成检查.map(item=>'- '+item+'　'+r.检查结果[item]),''].join('\n');
  const same=(a,b)=>a&&b&&Object.keys(a).sort().join('|')===Object.keys(b).sort().join('|')&&
    a.版本===b.版本&&a.失败步骤===b.失败步骤&&a.错误摘要===b.错误摘要&&
    JSON.stringify(a.已完成检查)===JSON.stringify(b.已完成检查)&&
    Object.keys(a.检查结果).length===Object.keys(b.检查结果).length&&a.已完成检查.every(k=>a.检查结果[k]===b.检查结果[k]);
  function attach({controls,step,group,records,run,optional,preserved}){
    const selected=records.map(()=>true);
    let includeStep=true;
    const feedback=button('准备反馈',()=>open(false));
    const diagnose=button('辅助诊断',()=>open(true));
    if(optional)controls.append(diagnose);
    controls.append(feedback);
    function open(online){
      const id=crypto.randomUUID(),dialog=node('dialog',undefined,'check-dialog report-check');
      const title=online?'辅助诊断':'脱敏反馈报告';
      dialog.setAttribute('aria-label',title);
      const heading=node('h2',title);
      const info=node('p',online?'仅分析下方五类信息。需要单独确认本次联网，可能产生费用。':
        '暂无可用反馈渠道。可以自行留存，复制或导出均不会提交。','check-caption');
      const body=node('div',undefined,'check-body');
      const options=node('fieldset'),optionsTitle=node('legend','保留哪些检查结果');
      options.append(optionsTitle);
      const preview=node('pre'),reply=node('div',undefined,'report-response');
      const status=node('p',undefined,'check-note'),actions=node('div',undefined,'check-actions');
      status.setAttribute('role','status');
      const close=button('返回本机结果',()=>dialog.close());
      const refusal=button(online?'不诊断':'不反馈',()=>{(online?diagnose:feedback).remove();dialog.close()});
      const copy=button('复制摘要',copySummary),save=button('导出 Markdown',()=>{if(verified())LocalExport.open('feedback',id,verified)});
      const review=button('核对联网范围',authorize,'primary');
      const picked=()=>records.filter((_,i)=>selected[i]);
      const report=()=>build(includeStep?step:'omitted',includeStep?group:'none',picked());
      let ticket,submitted=false;
      function refresh(){
        const value=report();
        preview.textContent=value?markdown(value):'';
        status.textContent=value?'仅显示固定类别与状态。请核对预览，退出本次检查后不保留报告。':'请至少保留一项有效结果，删减无法确认的内容，或退出。';
        for(const b of [copy,save,review])b.disabled=!value;
      }
      function verified(){
        const value=report();
        if(!value||markdown(value)!==preview.textContent){
          status.textContent='无法确认脱敏完整性。请删减并重新核对，或退出。';return null;
        }
        return markdown(value);
      }
      function toggle(label,on,fn){
        const wrap=node('label'),box=node('input');box.type='checkbox';box.checked=on;
        box.onchange=()=>{fn(box.checked);refresh()};
        wrap.append(box,node('span',label));options.append(wrap);
      }
      if(step!=='settings')toggle('失败步骤和类别',includeStep,x=>{includeStep=x});
      records.forEach((r,i)=>toggle(safe(labels,r[0])&&safe(states,r[1])?labels[r[0]]:'未核实项',selected[i],x=>{selected[i]=x}));
      body.append(options,preview,reply);
      if(online)actions.append(refusal,review);
      else actions.append(refusal,close,copy,save);
      dialog.append(heading,info,body,status,actions);
      document.body.append(dialog);
      dialog.onclose=()=>{
        LocalExport.forgetReport(id);
        if(ticket&&!submitted)api('/diagnostics',json({action:'cancel',run})).catch(()=>{});
        if(ticket)diagnose.remove();
        dialog.remove();
      };
      refresh();dialog.showModal();refusal.focus();
      async function copySummary(){
        const text=verified();if(!text)return;
        copy.disabled=true;options.disabled=true;save.disabled=true;
        try{
          await navigator.clipboard.writeText(text);
          status.textContent='已复制所选摘要，未提交给维护者。';
        }catch{status.textContent='复制失败，请检查剪贴板权限。可重试或导出 Markdown。'}
        finally{copy.disabled=false;options.disabled=false;save.disabled=false}
      }
      function unavailable(sent){
        diagnose.remove();
        info.textContent=sent?'未取得可核实的诊断结果，不会自动重试。':'本次诊断未发送，已保留本机结果。';
        status.textContent=sent?'在线诊断暂不可用，本次结果未确认。可能已产生费用，请核对服务方账单。本机月估算缺少数据。':
          '在线诊断暂不可用，未请求模型。请返回本机结果，重新检查后再决定是否诊断。';
        actions.replaceChildren(close);
      }
      async function authorize(){
        if(!verified())return;
        if(!navigator.onLine)return unavailable(false);
        options.disabled=true;review.disabled=true;
        const selection={step:includeStep?step:'omitted',group:includeStep?group:'none',items:picked().map(row=>row[0])};
        try{
          const data=await api('/diagnostics',json({action:'preview',run,selection}));
          if(!dialog.open)return;
          if(!same(report(),data.report)||!verified())return unavailable(false);
          ticket=data.ticket;
          info.textContent='仅向 '+data.target+' 的 '+data.model+' 发送下方摘要。预计费用无法估算，可能按量收费。不会向维护者反馈。';
          status.textContent='仅限这一次。确认前取消不会调用模型或产生本次费用。';
          options.hidden=true;body.scrollTop=0;
          const cancel=button('取消诊断',()=>dialog.close());
          actions.replaceChildren(cancel,button('同意本次诊断',send,'primary'));cancel.focus();
        }catch{unavailable(false)}
      }
      async function send(){
        if(submitted||!verified())return;
        if(!navigator.onLine)return unavailable(false);
        submitted=true;diagnose.remove();actions.replaceChildren(button('停止等待',()=>dialog.close()));
        status.textContent='正在分析。停止等待不会撤销已发送的请求，可能仍有费用。';
        const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),22000);
        try{
          const result=await api('/diagnostics',{...json({action:'confirm',run,ticket,confirmed:true,report:report()}),signal:abort.signal});
          if(!dialog.open)return;
          if(result.status==='unavailable')return unavailable(true);
          records.push(['advice','unresolved']);selected.push(true);
          reply.append(node('strong','尚未定位'));
          if(result.status==='advice')reply.append(node('p','已有证据　'+result.evidence),
            node('p','可能原因　'+result.possible),node('p','建议　'+result.step));
          else reply.append(node('p','现有证据不足，无法确定原因。请保留原内容，回到原任务核对。'));
          reply.append(node('p',preserved||'本机检查结果仍保留。未执行修复或重新提交。'));
          status.textContent=result.cost;
          info.textContent='以下仅供核对。没有重提任务或修改资料。';
          actions.replaceChildren(close);
          if(feedback.isConnected)actions.append(button('准备反馈',()=>{dialog.close();open(false)}));
          body.scrollTop=body.scrollHeight;
        }catch(e){
          // The local API rejects invalid approval or page credentials before calling the provider.
          if(dialog.open)unavailable(e.status!==400&&e.status!==403);
        }finally{clearTimeout(timer)}
      }
    }
  }
  return {attach};
})();
