/* Recheck the precise document versions before each new task. */
const readingRange=(()=>{
  const choices={scope:[],'quiz-document':[]};
  const usable=d=>['ready','partial'].includes(d.status)&&!removedMaterials.has(d.id);
  const list=()=>documents.filter(usable);
  const label=d=>d.name+(d.status==='partial'?' · 部分可用':'');
  function entries(id){
    const value=$(id).value;
    if(value==='all')return list();
    const ids=value==='selected'?choices[id]:[value];
    const rows=ids.map(key=>list().find(d=>d.id===key));
    if(rows.some(d=>!d))throw Error('所选资料不可用，请重新选择。');
    return rows;
  }
  function restore(id,previous){
    const select=$(id);
    if(previous==='selected'){
      const rows=choices[id].map(key=>list().find(d=>d.id===key));
      if(rows.length&&rows.every(Boolean)){
        const text='已选 '+rows.length+' 份 · '+rows.map(d=>d.name).join('、');
        let opt=select.querySelector('option[value="selected"]');
        if(!opt){opt=node('option');opt.value='selected';select.append(opt)}
        opt.textContent=text;select.title=text;select.value='selected';return;
      }
      choices[id]=[];
    }
    if(previous&&![...select.options].some(x=>x.value===previous)){
      select.dataset.invalid='true';
      if(!select.querySelector('option[value=""]')){
        const opt=node('option','请重新选择资料');opt.value='';opt.disabled=true;select.prepend(opt);
      }
      select.value='';select.title='';
    }else if(previous)select.value=previous;
  }
  function dialog(title,help){
    const box=node('dialog',undefined,'range-dialog');
    box.setAttribute('aria-label',title);
    const body=node('div',undefined,'range-body'),actions=node('div',undefined,'range-actions');
    const cancel=node('button','取消','secondary');
    cancel.onclick=()=>box.close();
    actions.append(cancel);
    box.append(node('h2',title),node('p',help),body,actions);
    document.body.append(box);
    box.onclose=()=>box.remove();
    return {box,body,actions};
  }
  function choose(id){
    const available=list();
    if(!available.length){toast('暂无可选资料，请先添加含有文字的文件。');return}
    const {box,body,actions}=dialog('选择学习资料','每次可选 1～10 份。部分可用的资料将在使用前单独核对。');
    const select=$(id),picked=new Set(select.value==='selected'?choices[id]:[]);
    const count=node('strong'),apply=node('button','使用所选资料','primary');
    count.setAttribute('role','status');
    function update(){
      count.textContent='已选 '+picked.size+' / 10 份';
      apply.disabled=!picked.size||picked.size>10;
    }
    for(const d of available){
      const row=node('label'),input=node('input');input.type='checkbox';input.checked=picked.has(d.id);
      input.onchange=()=>{
        if(input.checked)picked.add(d.id);else picked.delete(d.id);
        update();
        if(picked.size>10)count.textContent='已选 '+picked.size+' 份，最多 10 份';
      };
      row.append(input,node('span',d.name),node('small',d.status==='partial'?'部分可用':'可用'));
      body.append(row);
    }
    apply.onclick=()=>{
      choices[id]=[...picked];
      delete select.dataset.invalid;
      restore(id,'selected');
      if(id==='scope')sources([]);
      box.close();
    };
    update();actions.prepend(count);actions.append(apply);box.showModal();
  }
  function confirmRead(rows){
    return new Promise(resolve=>{
      const {box,body,actions}=dialog('核对已读范围','以下资料只读取了一部分。未读内容不会作为回答或出题依据。取消后可重新选材。');
      for(const d of rows){
        const area=node('section'),report=d.parse_report||{},locations=report.read_locations||
          (report.pages||[]).filter(p=>p.has_text).map(p=>p.location||('第 '+p.page+' 页'));
        const missing=(report.pages||[]).filter(p=>!p.has_text).map(p=>p.location||('第 '+p.page+' 页'));
        area.append(node('strong',d.name),node('p','已读范围 · '+(locations.length?locations.join('、'):d.chunk_count+' 个文字片段，详细位置请核对原件')),
          node('p','缺失或不确定 · '+(missing.length?missing.join('、'):'无法完整判定，请核对原件。')));
        for(const text of d.warnings||[])area.append(node('small',text));
        body.append(area);
      }
      const accept=node('button','仅使用已读部分','primary');
      accept.onclick=()=>box.close('yes');actions.append(accept);
      box.onclose=()=>{box.remove();resolve(box.returnValue==='yes')};box.showModal();
    });
  }
  async function prepare(id){
    const value=$(id).value;
    if(value==='general')return {scope:'general'};
    const rows=entries(id);
    if(!rows.length)throw Error('暂无可用资料，请重新选择或主动切换通用问答。');
    if(rows.length>10)throw Error('每次最多选择 10 份资料，请使用多选调整范围。');
    const partial=rows.filter(d=>d.status==='partial');
    const versions=items=>Object.fromEntries(items.map(d=>[d.id,d.reading_version]));
    const ids=rows.map(d=>d.id);
    if(partial.length&&!await confirmRead(partial))return null;
    const result={selection_versions:versions(rows),read_ack:versions(partial)};
    if(id==='quiz-document')return {...result,document_id:ids[0],document_ids:ids};
    return {...result,...(value==='all'?{scope:'all'}:value==='selected'?
      {scope:'selected',document_ids:ids}:{scope:'document',document_id:ids[0]})};
  }
  function view(d){
    const {box,body,actions}=dialog(d.name,'仅查看原件，当前没有可用文字。');
    box.dataset.preview=d.id;
    const picture=node('img'),prev=node('button','上一页','secondary'),next=node('button','下一页','secondary'),counter=node('span');
    picture.alt='原件预览';body.append(picture);actions.firstChild.textContent='关闭';
    actions.prepend(prev,counter,next);
    let page=1,link;
    async function load(number){
      prev.disabled=next.disabled=true;
      try{
        const response=await fetch('/api/documents/'+d.id+'/preview?page='+number,{headers:pageHeaders()});
        if(!response.ok)throw Error('预览不可用，请核对资料状态。');
        const blob=await response.blob(),total=Number(response.headers.get('X-Page-Count'));
        if(!box.open||removedMaterials.has(d.id))return;
        if(link)URL.revokeObjectURL(link);
        link=URL.createObjectURL(blob);picture.src=link;page=number;
        counter.textContent=page+' / '+total;
        prev.disabled=page<=1;next.disabled=page>=total;
      }catch(e){body.replaceChildren(node('p',e.message))}
    }
    prev.onclick=()=>load(page-1);next.onclick=()=>load(page+1);
    box.onclose=()=>{if(link)URL.revokeObjectURL(link);box.remove()};
    box.showModal();load(1);
  }
  function retire(key){
    for(const box of document.querySelectorAll('.range-dialog'))if(!box.dataset.preview||box.dataset.preview===key)box.close();
    for(const id of Object.keys(choices)){
      if(choices[id].includes(key)){
        choices[id]=[];
        const select=$(id);
        if(select.value==='selected'){
          select.dataset.invalid='true';select.title='';select.value='';
          if(id==='scope')sources([]);
        }
        select.querySelector('option[value="selected"]')?.remove();
      }
    }
  }
  for(const id of Object.keys(choices)){
    $(id+'-choose').onclick=()=>choose(id);
    $(id).addEventListener('change',()=>{delete $(id).dataset.invalid;$(id).title=''});
  }
  return {restore,prepare,retire,label,view};
})();
