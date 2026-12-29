const pageToken=document.querySelector('meta[name="zx-page"]').content;
const libraryKey=document.querySelector('meta[name="zx-library"]').content;
const pageHeaders=headers=>({...headers,'X-Zhixu-Page':pageToken});

function costNotice(){
  const info=node('details',undefined,'online-cost');
  info.append(node('summary','费用记录 · 金额暂缺'),
    node('p','本次实际费用未取得，请以服务方账单为准。'),
    node('p','本机当月估算缺少用量和费率，暂不可用。'));
  return info;
}

// Only a user-initiated chat send can use this preference. Never keep a ticket,
// question, file name, piece of source text or API key in the reminder state.
const questionReminder=(()=>{
  const key='zhixu-question-reminder:'+libraryKey;
  let shown=null;
  function read(){
    try{
      const raw=localStorage.getItem(key)||sessionStorage.getItem(key);
      if(!raw)return null;
      const value=JSON.parse(raw);
      if(typeof value?.host==='string'&&value.host&&typeof value.model==='string'&&value.model)return value;
    }catch{}
    return null;
  }
  function matches(a,b){
    return !!a&&!!b&&a.host===b.host&&a.model===b.model;
  }
  function render(){
    const line=document.querySelector('#question-form + .privacy');
    shown=null;
    if(!line)return;
    const pref=read();
    if(!pref){
      line.textContent='发送前可核对接收方、范围和费用提示。仅检索原文在本机完成。';
      return;
    }
    const restore=node('button','恢复提问提醒','restore-question-reminder');
    restore.type='button';
    restore.onclick=()=>save('always');
    const note=node('span','发送至 '+pref.host+' / '+pref.model+'，可能计费。发送范围包括问题、相关对话，资料问答还包括命中片段和文件名。');
    line.replaceChildren(note,restore);
    shown=pref;
  }
  function save(mode,data){
    try{
      localStorage.removeItem(key);
      sessionStorage.removeItem(key);
      if(mode==='never'||mode==='restart'){
        const store=mode==='never'?localStorage:sessionStorage;
        store.setItem(key,JSON.stringify({host:data.host,model:data.model}));
      }
      render();
    }catch{
      shown=null;
      toast('提醒设置未能保存，本页将继续在提问前确认。');
    }
  }
  function options(){
    const group=node('fieldset',undefined,'question-reminder');
    group.append(node('legend','提问费用提醒'));
    const tip=node('small','仅影响在线提问。取消发送不会更改设置。');
    for(const [value,title] of [['always','每次通知'],['restart','下次启动再通知'],['never','不再通知']]){
      const label=node('label'),input=node('input');
      input.type='radio';input.name='question-reminder';input.value=value;
      input.checked=value==='always';
      input.onchange=()=>{
        tip.textContent=value==='always'?'仅影响在线提问。取消发送不会更改设置。':
          (value==='restart'?'本次运行期间':'今后')+'，点击提问或按 Enter 将直接发送，仍可能计费。可在输入框下恢复提醒。';
      };
      label.append(input,node('span',title));group.append(label);
    }
    group.append(tip);
    return group;
  }
  window.addEventListener('DOMContentLoaded',render);
  window.addEventListener('storage',event=>{if(event.key===key||event.key===null)render()});
  document.addEventListener('zhixu:api-settings-saved',event=>{
    if(shown&&event.detail.receiverChanged)save('always');
  });
  return {save,options,skip:data=>matches(shown,data)&&matches(read(),data)};
})();

async function authorizeOnline(path,payload){
  const question=/^\/conversations\/[a-f0-9]{32}\/messages$/.test(path);
  const data=await api('/online/preview',json({path,payload}));
  if(question&&questionReminder.skip(data)){
    payload.approval=data.ticket;
    return true;
  }
  const accepted=await new Promise(resolve=>{
    const dialog=node('dialog',undefined,'remove-material online-confirm');
    const title=node('h2','确认'+data.purpose);title.id='online-confirm-title';
    dialog.setAttribute('aria-labelledby',title.id);
    const scope=node('div',undefined,'remove-info');
    scope.append(node('p',data.scope),node('p','接收方 · '+data.host+'  /  '+data.model,'online-host'));
    const price=node('p',data.estimate,'online-price');
    const cancel=node('button','取消','secondary');
    const labels={'出题':'确认出题','联网评分':'确认评分'};
    const accept=node('button',labels[data.purpose]||'确认发送','primary');
    cancel.onclick=()=>dialog.close();
    accept.onclick=()=>dialog.close('yes');
    const actions=node('div',undefined,'exam-controls');actions.append(cancel,accept);
    dialog.append(title,scope,price,node('p','取消后不会发送。请求发出后，即使超时也可能产生费用。'));
    const options=question?questionReminder.options():null;
    if(options)dialog.append(options);
    dialog.append(actions);
    dialog.onclose=()=>{
      const confirmed=dialog.returnValue==='yes';
      if(confirmed&&options)questionReminder.save(options.querySelector('input:checked').value,data);
      dialog.remove();resolve(confirmed);
    };
    document.body.append(dialog);dialog.showModal();cancel.focus();
  });
  if(!accepted){
    await api('/online/cancel',json({ticket:data.ticket})).catch(()=>{});
    return false;
  }
  payload.approval=data.ticket;
  return true;
}

function showAnswerCost(box,scope){
  if(scope==='general')box.prepend(node('small','通用问答 · 未依据个人资料','online-mode'));
  box.append(costNotice());
}
