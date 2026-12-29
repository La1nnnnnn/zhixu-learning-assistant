/* R-11..13. Only fixed, public labels pass from a task to this dialog. */
window.LocalCheck=(()=>{
  const steps=[
    ['runtime','启动环境'],['config','在线配置'],['network','网络状态'],
    ['files','资料文件'],['progress','处理进度'],['text','已读原文'],
    ['search','本机检索'],['storage','本机保存'],['tasks','未完成任务']
  ];
  const states={checked:'已核对',limited:'有限可用',attention:'需处理',unknown:'未完成',empty:'暂无记录'};
  const tasks={
    upload:['资料上传','未接收的文件仍在原位置。按逐份提示检查格式和大小。'],
    parse:['资料处理','原有记录仍在。请先核对文件与解析进度，再决定是否重新解析。'],
    remove:['资料清理','已有成绩和周报保留。请回到原资料核对剩余清理项目。'],
    ask:['资料问答','当前问题仍在页面。重新提问前请核对原任务和可能的费用。'],
    search:['本机检索','问题仍在页面。可以先在档案馆查看已读文字。'],
    quiz:['生成试卷','请从测评历史核对原任务。重新出题前需要确认范围和费用。'],
    paper:['读取试卷','先从测评历史核对试卷。重新读取不会交卷或发起评分。'],
    preview:['读取导出预览','本次尚未写入文件，请核对原内容后重新读取预览。'],
    draft:['保存草稿','请保留当前输入并核对草稿版本，不要关闭页面。'],
    submit:['交卷','请核对原答卷和草稿版本，未成功交卷不会开始评分。'],
    grade:['试卷评分','已交答卷仍在。请从原试卷查看状态，重新联网评分前需确认费用。'],
    save:['保存成绩','已收到完整评分。回原试卷仅保存成绩，无需重评。'],
    weekly:['学习周报','保留已有历史。请查看原任务，已生成的周报无需再次生成。'],
    log:['资料追踪日志','历史记录仍在。请按原时段核对生成的日志。'],
    export:['本机导出','保留原件或已生成结果。只核对本次文件，明确失败后再换位置。'],
    note:['保存笔记','请先保留当前输入，再核对本机保存条件。']
  };
  const classes={F2:'处理受阻',F3:'提交或保存受阻',F4:'结果未确认'};
  function button(text,fn,style='secondary'){
    const b=node('button',text,style);b.type='button';b.onclick=fn;return b;
  }
  function help(step,group='F2'){
    return button('问题自检',()=>open(step,group),'secondary check-entry');
  }
  function attach(host,step,group='F2'){
    if(!host||!tasks[step]||!classes[group])return;
    host.querySelector('.check-entry')?.remove();
    const b=help(step,group);b.dataset.failure=group;host.append(b);
  }
  function open(step,group){
    if(document.querySelector('.check-dialog'))return;
    const box=node('dialog',undefined,'check-dialog');
    box.setAttribute('aria-label','问题自检');
    const context=tasks[step];
    const title=node('h2','问题自检');
    const caption=node('p','只读本机状态，不发送资料、不改写记录、不调用在线模型。','check-caption');
    const panel=node('div',undefined,'check-panel');
    if(context){
      panel.append(node('strong',context[0]+' · '+classes[group]));
      if(group==='F4')panel.append(node('p','请先核对原任务状态。停止等待不会终止原任务，自检不会重新提交。'));
      panel.append(node('p',context[1]));
    }
    const body=node('div',undefined,'check-body');
    body.append(node('p','将检查启动环境、配置、网络、资料、进度、原文、检索、保存条件和未完成任务。'));
    const note=node('p','配置只显示齐备情况。检查不会读取问题、答卷或密钥内容到页面。','check-note');
    note.setAttribute('role','status');
    const controls=node('div',undefined,'check-actions');
    let controller=null,runId=0,runKey,records,optional;
    const back=button(context?'返回原任务':'返回设置',()=>box.close());
    const start=button('开始本机检查',run,'primary');
    const stop=button('停止检查',()=>{runId++;controller?.abort();finish(true)});
    controls.append(back,start);
    const guide=node('details',undefined,'check-guide');
    guide.append(node('summary','主程序打不开怎么办？'),node('p','在程序目录打开 self-check.bat 进行独立检查。若该入口也受阻，保留资料库与备份，查看 LOCAL_RECOVERY.md。未完成的检查无法判断结果。'));
    box.append(title,caption,panel,body,guide,note,controls);
    box.onclose=()=>{runId++;controller?.abort();box.remove()};
    document.body.append(box);box.showModal();start.focus();
    function finish(stopped){
      const count=state=>body.querySelectorAll('[data-state="'+state+'"]').length;
      const unknown=count('unknown'),warnings=count('attention');
      const waiting=body.querySelectorAll('[data-state="waiting"]').length;
      for(const row of body.querySelectorAll('[data-state="waiting"]')){
        row.dataset.state='unknown';row.querySelector('span').textContent='未完成';
      }
      note.textContent=(stopped?'检查已停止。':'本轮检查结束。')+
        (warnings?warnings+' 项需处理。':'本地检查暂未确定原因。')+
        (unknown+waiting?'还有 '+(unknown+waiting)+' 项未完成，请复查或查看恢复说明。':'')+
        (context?'返回原任务核对实际结果。':'');
      start.textContent='重新检查';controls.replaceChildren(back,start);
      if(records.length){
        CheckReport.attach({controls,step:context?step:'settings',group:context?group:'none',
          records,run:runKey,optional:optional&&!stopped&&!warnings&&!unknown&&!waiting&&navigator.onLine,
          preserved:context?.[1]});
      }
    }
    async function run(){
      const token=++runId;runKey=crypto.randomUUID().replaceAll('-','');records=[];optional=false;
      body.replaceChildren();controls.replaceChildren(stop);
      const rows=steps.map(([key,label])=>{
        const row=node('section'),head=node('div');
        row.dataset.item=key;row.dataset.state='waiting';
        head.append(node('strong',label),node('span','待检查'));row.append(head);body.append(row);
        return row;
      });
      body.scrollTop=0;
      for(const [i,[key,label]] of steps.entries()){
        if(token!==runId)return;
        const row=rows[i],badge=row.querySelector('span');
        note.textContent='正在检查 '+(i+1)+' / '+steps.length+' · '+label;
        badge.textContent='检查中';
        controller=new AbortController();
        const timeout=setTimeout(()=>controller.abort(),4500);
        try{
          const data=await api('/local-check/'+key,{signal:controller.signal,headers:{'X-Check-Run':runKey}});
          if(token!==runId)return;
          if(data.section!==key||!Object.hasOwn(states,data.state))throw Error();
          if(key==='network'&&!navigator.onLine){
            data.state='attention';data.fact='浏览器报告离线。';
            data.advice='可在知识档案馆查看已读文字，检索能力请看本机检索项。';
          }
          if(data.state!=='unknown')records.push([key,data.state]);
          optional=key==='tasks'&&data.optional===true;
          row.dataset.state=data.state;badge.textContent=states[data.state];
          row.append(node('p',data.fact),node('p',data.advice,'small'));
        }catch(e){
          if(token!==runId)return;
          row.dataset.state='unknown';badge.textContent='未完成';
          if(e.status===403){
            body.replaceChildren(node('p','当前页面无权读取此资料库。请退出并核对启动入口。'));
            controls.replaceChildren(back);note.textContent='访问受限，未继续检查。';return;
          }
          row.append(node('p','未取得本机结果。请核对服务或使用独立检查。'));
          if(!e.status||controller.signal.aborted)break;
        }finally{clearTimeout(timeout)}
      }
      if(token===runId)finish(false);
    }
  }
  // Pin the request seen at failure time. Another tab may have cleared or replaced it.
  function lookup(path,id,field,onFound){
    const query=button('查询原任务',async()=>{
      if(query.disabled)return;
      query.disabled=true;
      try{
        const data=await api(path+encodeURIComponent(id));
        if(!query.isConnected)return;
        if(!data[field]){toast('暂未查到原任务，请稍后从历史核对。');return}
        $('toast').hidden=true;
        await onFound(data[field]);
      }catch(e){toast(e.status===403?'访问受限，请核对当前资料库。':'原任务仍未确认，请稍后再查。')}
      finally{query.disabled=false}
    });
    return query;
  }
  function read(doc){
    const box=node('dialog',undefined,'check-dialog local-text');
    box.dataset.doc=doc.id;box.setAttribute('aria-label','查看已读文字');
    const title=node('h2',doc.name),position=node('p'),copy=node('pre'),actions=node('div',undefined,'check-actions');
    let page=0;
    const prev=button('上一段',()=>load(page-1)),next=button('下一段',()=>load(page+1));
    actions.append(prev,next,button('关闭',()=>box.close(),'primary'));
    box.append(title,node('p','仅显示已提取的文字，请对照原件核对上下文。'),position,copy,actions);
    document.body.append(box);box.onclose=()=>box.remove();box.showModal();
    async function load(n){
      prev.disabled=next.disabled=true;
      try{
        const data=await api('/documents/'+doc.id+'/reading?position='+n);
        if(!box.open||removedMaterials.has(doc.id))return;
        page=n;position.textContent=(data.partial?'部分可用 · ':'')+data.location+' · '+(page+1)+' / '+data.total;
        copy.textContent=data.text;copy.scrollTop=0;
        prev.disabled=page===0;next.disabled=page+1>=data.total;
      }catch{title.textContent='暂不可查';position.textContent='请核对当前资料库与读取进度。';copy.textContent=''}
    }
    load(0);
  }
  return {help,attach,read,button,lookup,retire(id){
    for(const box of document.querySelectorAll('.local-text'))if(box.dataset.doc===id)box.close();
  }};
})();
