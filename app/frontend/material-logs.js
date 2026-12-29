/* Material usage is separate from learning statistics. No text from the library is cached here. */
(()=>{
  const path='/material-logs',detail=$('trace-detail'),history=$('trace-history');
  const localKey='trace-request:'+libraryKey;
  const uid=()=>crypto.randomUUID().replaceAll('-','');
  const day=d=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(d);
  const today=day(new Date()),monday=new Date(today+'T00:00:00Z');
  monday.setUTCDate(monday.getUTCDate()-(monday.getUTCDay()+6)%7);
  $('trace-from').value=day(monday);
  $('trace-to').value=today;
  for(const input of [$('trace-from'),$('trace-to')])input.max=today;
  let active=null,revision=0,historyRequest=0;
  function notice(text){
    $('trace-status').textContent=text;
    $('trace-status').hidden=!text;
  }
  function button(label,action,style='secondary'){
    const b=node('button',label,style);
    b.type='button';
    b.onclick=async()=>{
      if(b.disabled)return;
      b.disabled=true;
      try{await action()}catch(e){toast(e.message)}finally{b.disabled=false}
    };
    return b;
  }
  function confirmAction(title,body,accept){
    return new Promise(resolve=>{
      const modal=node('dialog',undefined,'trace-confirm');
      modal.setAttribute('aria-label',title);
      const close=button('取消',()=>modal.close());
      const controls=node('div',undefined,'trace-controls');
      controls.append(close,button(accept,()=>modal.close('ok'),'primary'));
      modal.append(node('h2',title),node('p',body),controls);
      modal.onclose=()=>{modal.remove();resolve(modal.returnValue==='ok')};
      document.body.append(modal);modal.showModal();close.focus();
    });
  }
  function exportOriginal(doc){return LocalExport.open('original',doc.id)}
  async function load(){
    const token=++historyRequest;
    const data=await api(path);
    if(token!==historyRequest)return;
    history.replaceChildren();
    if(!data.logs.length)history.append(node('p','尚未生成日志。选择日期后可核对资料使用情况。'));
    for(const item of data.logs){
      const row=node('article',undefined,'report-history-row'),copy=node('div');
      const label=({completed:'已完成',error:'生成失败',generating:'生成中'})[item.status];
      copy.append(node('strong',reportTime(item.start)+' → '+reportTime(item.end)),node('p',label+' · 生成于 '+reportTime(item.created),'small'));
      const actions=node('div',undefined,'trace-controls');
      actions.append(button('查看',()=>open(item.id)),button('移除',async()=>{
        if(!await confirmAction('移除这份历史日志？','只移除此份日志，保留资料、操作记录、周报和已导出文件。','确认移除'))return;
        await api(path+'/'+item.id,{...json({confirmed:true}),method:'DELETE'});
        if(active===item.id){active=null;revision++;detail.hidden=true;detail.replaceChildren()}
        await load();notice('历史日志已移除。');
      },'text-button'));
      row.append(copy,actions);history.append(row);
    }
  }
  async function open(id,focus=true){
    const seq=++revision;
    active=id;
    detail.hidden=false;
    detail.replaceChildren(node('p','正在核对日志…'));
    let item;
    try{item=await api(path+'/'+id)}catch(e){
      if(seq!==revision)return;
      if(e.status===403)detail.replaceChildren(node('p','访问受限，请核对当前资料库。'));
      else detail.replaceChildren(node('p','暂时无法读取日志明细，请核对本机服务。'),button('重新读取',()=>open(id)),LocalCheck.help('log'));
      return;
    }
    if(seq!==revision)return;
    detail.replaceChildren(node('h2','资料使用明细'),node('p',item.start+' 至 '+item.end+'（北京时间，不含终点）','small'));
    if(item.status!=='completed'){
      const failed=item.status==='error';
      detail.append(node('p',failed?'生成失败，历史记录未被覆盖。':'生成结果未确认，请查询原任务。'),
        button(failed?'按原快照重试':'查询原任务',async()=>{
          if(failed)await api(path+'/'+id+'/retry',{method:'POST'});
          await open(id);await load()
        }));
      detail.append(LocalCheck.help('log',failed?'F2':'F4'));
      return;
    }
    const controls=node('div',undefined,'trace-controls');
    controls.append(node('strong','共 '+item.entries.length+' 条操作'),button('导出 Markdown',()=>LocalExport.open('log',id),'primary'));
    const wrap=node('div',undefined,'report-table-wrap'),table=node('table'),head=node('thead'),line=node('tr'),body=node('tbody');
    for(const title of ['使用时间','资料','操作','结果','原因'])line.append(node('th',title));
    head.append(line);
    for(const e of item.entries){
      const row=node('tr');
      row.append(node('td',e.time),node('td',e.name),node('td',e.action),node('td',e.outcome),node('td',e.reason));
      body.append(row);
    }
    table.append(head,body);wrap.append(table);
    detail.append(controls,node('p','按生成时的结果展示，已删除资料隐藏原名。资料操作次数不计作学习成绩。','small'),wrap);
    if(focus)detail.scrollIntoView({block:'start'});
  }
  $('trace-generate').onclick=async()=>{
    const start=$('trace-from').value,end=$('trace-to').value;
    if(!start||!end||start>end||end>day(new Date())){notice('请更正日期，结束日不能早于开始日或晚于今天。');return}
    const generate=$('trace-generate');
    generate.disabled=true;notice('正在核对资料操作…');
    const signature=start+'/'+end;
    let keys;
    try{
      keys=JSON.parse(localStorage.getItem(localKey)||'{}');
      let id;
      if(keys[signature]){
        id=(await api(path+'/requests/'+keys[signature])).id;
        if(!id)throw Error('未确认');
      }
      if(!id){
        const request_id=keys[signature]||uid();
        keys[signature]=request_id;
        localStorage.setItem(localKey,JSON.stringify(keys));
        id=(await api(path,json({period:'custom',start_date:start,end_date:end,request_id}))).id;
      }
      await open(id);await load();
      delete keys[signature];localStorage.setItem(localKey,JSON.stringify(keys));notice('');
    }catch(e){
      if(e.status===400&&keys){delete keys[signature];localStorage.setItem(localKey,JSON.stringify(keys))}
      const unknown=!e.status||e.status>=500;
      notice(e.status===403?'访问受限，请核对当前资料库。':unknown?'生成结果未确认。再次点击会先查询原任务。':e.message);
      if(unknown&&keys?.[signature])$('trace-status').append(LocalCheck.lookup(path+'/requests/',keys[signature],'id',async id=>{
        await open(id);await load();
        const latest=JSON.parse(localStorage.getItem(localKey)||'{}');
        if(latest[signature]===keys[signature]){
          delete latest[signature];localStorage.setItem(localKey,JSON.stringify(latest));
        }
        notice('');
      }));
      if(e.status!==403&&!/暂无|日期|时段/.test(e.message))LocalCheck.attach($('trace-status'),'log',unknown?'F4':'F2');
    }
    finally{generate.disabled=false}
  };
  function show(trace){
    $('trace-pane').hidden=!trace;$('weekly-pane').hidden=trace;
    $('tab-weekly').setAttribute('aria-pressed',String(!trace));
    $('tab-trace').setAttribute('aria-pressed',String(trace));
    if(trace)load().catch(e=>notice(e.message));
  }
  $('tab-weekly').onclick=()=>show(false);
  $('tab-trace').onclick=()=>show(true);
  window.MaterialLogs={load,exportOriginal,retire(){
    if(active){detail.replaceChildren();open(active,false).catch(e=>notice(e.message))}
  }};
})();
