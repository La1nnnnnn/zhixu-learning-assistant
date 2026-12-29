/* Knowledge mastery module. Data comes from the API; no fabricated dimensions. */
(()=>{
  'use strict';
  const mounted=new WeakMap();
  const integer=value=>Number.isInteger(value)&&value>=0;
  const rate=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=100;
  const formatRate=value=>`${Number(value.toFixed(2))}%`;
  const short=(value,max=12)=>value.length>max?value.slice(0,max-3)+'…'+value.slice(-2):value;
  function mount({root,api,echarts=window.echarts}={}){
    if(!root||typeof root.replaceChildren!=='function')throw new TypeError('ProgressMastery需要一个挂载元素');
    if(typeof api!=='function')throw new TypeError('ProgressMastery需要api函数');
    mounted.get(root)?.destroy();
    const doc=root.ownerDocument,selectionByScope=new Map();
    let documentId=null,requestVersion=0,destroyed=false,points=[],selection=new Set(),chart=null,chartRoot=null,chartPoints=[];
    let pickerHint=null,pickerInputs=[],radarBody=null,observer=null;
    const element=(tag,text,className)=>{const el=doc.createElement(tag);if(text!==undefined)el.textContent=text;if(className)el.className=className;return el};
    const section=(title,subtitle)=>{const box=element('section',undefined,'progress-mastery-section');box.append(element('h3',title));if(subtitle)box.append(element('p',subtitle,'progress-mastery-note'));return box};
    const known=point=>rate(point.mastery_rate)&&integer(point.graded_count)&&point.graded_count>0;
    const origin=point=>String(point.document_name||`资料 ${point.document_id||'待接入'}`);
    const title=point=>String(point.topic||'未命名知识点');
    const scopeKey=()=>documentId===null?'all':'doc:'+documentId;
    const dateLabel=value=>{
      if(!value)return '待接入';
      const time=new Date(value);if(Number.isNaN(time.valueOf()))return '待接入';
      return new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).format(time);
    };
    function disposeChart(){
      if(chart){chart.dispose();chart=null}chartRoot=null;chartPoints=[];
    }
    function shell(message){
      disposeChart();pickerHint=null;pickerInputs=[];radarBody=null;
      root.classList.add('progress-mastery');root.replaceChildren();
      const header=element('div',undefined,'progress-mastery-heading');header.append(element('div','KNOWLEDGE CHECKPOINT','progress-mastery-eyebrow'),element('h2','知识点掌握度'));
      root.append(header,element('p','得分率按同一知识点的实得分合计除以满分合计计算。提问不增加掌握度。','progress-mastery-note'));
      if(message)root.append(element('p',message,'progress-mastery-empty'));
    }
    function bar(point){
      const track=element('div',undefined,'progress-mastery-bar');track.setAttribute('role','meter');track.setAttribute('aria-label',title(point)+' · '+origin(point));
      track.setAttribute('aria-valuemin','0');track.setAttribute('aria-valuemax','100');track.setAttribute('aria-valuenow',String(point.mastery_rate));track.setAttribute('aria-valuetext',formatRate(point.mastery_rate));
      const fill=element('span');fill.style.width=point.mastery_rate+'%';track.append(fill);return track;
    }
    function radarLayout(){
      const compact=chartRoot.getBoundingClientRect().width<520;
      return {indicator:chartPoints.map(p=>({name:short(title(p),compact?5:12)+'\n'+short(origin(p),compact?5:10),max:100})),radius:compact?'46%':'56%',axisName:{fontSize:compact?10:11,color:'#6d587f',lineHeight:17}};
    }
    function createChart(){
      if(destroyed||!chartRoot||chart||chartPoints.length<3||!echarts?.init)return;
      if(chartRoot.getBoundingClientRect().width<=0||chartRoot.getBoundingClientRect().height<=0)return;
      try{
        chart=echarts.init(chartRoot);
        chart.setOption({animation:false,aria:{enabled:true},tooltip:{renderMode:'richText',confine:true},
          radar:{...radarLayout(),center:['50%','51%'],splitNumber:4,
            splitLine:{lineStyle:{color:'#d1c3da'}},splitArea:{areaStyle:{color:['#fffcef','#f0e9f5']}}},
          series:[{type:'radar',name:'累计题目得分率',data:[{value:chartPoints.map(p=>p.mastery_rate),name:'累计题目得分率'}],
            symbol:'rect',symbolSize:5,lineStyle:{color:'#806097',width:2},itemStyle:{color:'#806097'},areaStyle:{color:'#a38bbb66'}}]});
      }catch{
        if(chart){try{chart.dispose()}catch{}chart=null}
        chartRoot.replaceChildren(element('p','图表暂时无法显示，知识点明细仍可查看。','progress-mastery-empty'));
      }
    }
    function resize(){if(destroyed)return;if(chart){chart.resize();chart.setOption({radar:radarLayout()})}else createChart()}
    function renderRadar(){
      disposeChart();if(!radarBody)return;radarBody.replaceChildren();
      const chosen=points.filter(p=>known(p)&&selection.has(p.id));
      if(pickerHint)pickerHint.textContent=`已选择 ${chosen.length} / 10 个已测知识点。`;
      pickerInputs.forEach(({input,id,eligible})=>{input.checked=selection.has(id);input.disabled=!eligible||(!input.checked&&selection.size>=10)});
      if(!chosen.length){radarBody.append(element('p',points.some(known)?'请选择知识点，查看你的测评证据。':'暂无有效测评数据。完成一次知识试炼后自动更新。','progress-mastery-empty'));return}
      if(chosen.length<3){
        radarBody.append(element('p','当前选择不足3个已测知识点，以条形明细展示，不补假维度。','progress-mastery-note'));
        for(const point of chosen){const item=element('div',undefined,'progress-mastery-mini');item.append(element('strong',title(point)),element('span',origin(point),'progress-mastery-origin'),element('b',formatRate(point.mastery_rate)),bar(point));radarBody.append(item)}return;
      }
      if(!echarts?.init){radarBody.append(element('p','图表资源未加载，完整测评数据见下方明细。','progress-mastery-empty'));return}
      chartRoot=element('div',undefined,'progress-mastery-chart');chartPoints=chosen;
      chartRoot.setAttribute('role','img');chartRoot.setAttribute('aria-label','知识点累计题目得分率：'+chosen.map(p=>title(p)+'（'+origin(p)+'）'+formatRate(p.mastery_rate)).join('；'));
      radarBody.append(chartRoot);createChart();
    }
    function renderWeak(){
      const weak=points.filter(p=>known(p)&&p.has_loss);
      const box=section('待巩固知识点', '仅列实际失分的知识点，请结合原题复习。');
      if(!weak.length){box.append(element('p',points.some(known)?'目前已测知识点没有失分。':'尚无已测知识点，暂不能判断薄弱项。','progress-mastery-empty'));return box}
      const list=element('ul',undefined,'progress-mastery-weak-list');
      for(const point of weak){const item=element('li',undefined,'progress-mastery-weak-item');const name=element('div');name.append(element('strong',title(point)),element('span',origin(point),'progress-mastery-origin'));item.append(name,element('b',formatRate(point.mastery_rate),'progress-mastery-score'),bar(point),element('p',`已评 ${point.graded_count} 题 · ${integer(point.assessment_count)?point.assessment_count+' 次测评':'测评次数待接入'}`,'progress-mastery-note'));list.append(item)}
      box.append(list);return box;
    }
    function renderDetails(){
      const box=section('完整知识点明细','相同名称但来自不同资料的知识点，保留各自测评证据。');
      if(!points.length){box.append(element('p','当前范围没有知识点记录。','progress-mastery-empty'));return box}
      const wrap=element('div',undefined,'progress-mastery-table-wrap'),table=element('table',undefined,'progress-mastery-table');
      table.append(element('caption','知识点测评证据明细，时间使用北京时间'));const head=element('thead'),row=element('tr');
      for(const label of ['知识点 / 来源资料','累计得分率','已评题数','测评次数','最近测评','状态']){const th=element('th',label);th.scope='col';row.append(th)}head.append(row);table.append(head);
      const body=element('tbody');
      for(const point of points){
        const row=element('tr');row.dataset.knowledgeId=point.id;
        const name=element('td');name.append(element('strong',title(point)),element('span',origin(point),'progress-mastery-origin'));
        const status=known(point)?point.has_loss?'有失分':'未失分':'暂无有效样本';
        row.append(name,element('td',known(point)?formatRate(point.mastery_rate)+'（'+point.earned_score+' / '+point.max_score+'）':'暂无有效样本'),element('td',integer(point.graded_count)?String(point.graded_count):'待接入'),
          element('td',integer(point.assessment_count)?String(point.assessment_count):'待接入'),element('td',!known(point)&&point.last_assessed_at===null?'暂无有效样本':dateLabel(point.last_assessed_at)),element('td',status));body.append(row);
      }table.append(body);wrap.append(table);box.append(wrap);return box;
    }
    function render(){
      shell();const assessed=points.filter(known),weak=assessed.filter(p=>p.has_loss);
      const summary=element('div',undefined,'progress-mastery-counts');
      for(const [count,label]of [[assessed.length,'已测知识点'],[weak.length,'待巩固'],[points.length-assessed.length,'暂无有效样本']]){const item=element('div');item.append(element('b',String(count)),element('span',label));summary.append(item)}root.append(summary);
      const radar=section('选择你的雷达维度','默认优先显示得分率较低的前10项。最多选择10个已测知识点；维度选择不改变完整明细。');
      const picker=element('details',undefined,'progress-mastery-picker');picker.append(element('summary','选择知识点'));const options=element('div',undefined,'progress-mastery-options');
      for(const point of points){
        const label=element('label',undefined,'progress-mastery-choice'),input=element('input');input.type='checkbox';input.value=point.id;const eligible=known(point);
        input.addEventListener('change',()=>{
          if(input.checked){if(selection.size>=10){input.checked=false;return}selection.add(point.id)}else selection.delete(point.id);
          selectionByScope.set(scopeKey(),new Set(selection));renderRadar();
        });
        const copy=element('span');copy.append(element('strong',title(point)),element('small',origin(point)+' · '+(eligible?formatRate(point.mastery_rate):'暂无有效样本')));label.append(input,copy);options.append(label);pickerInputs.push({input,id:point.id,eligible});
      }
      if(points.length)radar.append(picker);picker.append(options);pickerHint=element('p','', 'progress-mastery-note');pickerHint.setAttribute('aria-live','polite');radar.append(pickerHint);
      radarBody=element('div',undefined,'progress-mastery-radar-body');radar.append(radarBody);root.append(radar,renderWeak(),renderDetails());
      // Point records retain formula_version for traceability; internal IDs are not UI copy.
      root.append(element('p','得分率 = 累计有效得分 ÷ 对应满分合计 × 100%。没有样本时不显示零分。','progress-mastery-footnote'));renderRadar();
    }
    async function refresh(){
      if(destroyed)return {status:'destroyed'};
      const version=++requestVersion,requestedDoc=documentId;root.setAttribute('aria-busy','true');shell('正在读取测评证据…');
      try{
        const result=await api('/knowledge/mastery'+(requestedDoc===null?'':'?document_id='+encodeURIComponent(requestedDoc)));
        if(destroyed||version!==requestVersion)return {status:'superseded'};
        if(!result||!Array.isArray(result.knowledge_points))throw new Error('掌握度数据格式异常，请稍后重试');
        const scoped=result.knowledge_points.filter(p=>requestedDoc===null||p.document_id===requestedDoc),seen=new Set();
        for(const point of scoped){if(!point||typeof point.id!=='string'||seen.has(point.id))throw new Error('知识点标识缺失或重复，请稍后重试');seen.add(point.id)}
        points=scoped.slice().sort((a,b)=>((known(a)?a.mastery_rate:Infinity)-(known(b)?b.mastery_rate:Infinity))||origin(a).localeCompare(origin(b),'zh-CN')||title(a).localeCompare(title(b),'zh-CN')||a.id.localeCompare(b.id));
        const eligible=points.filter(known),previous=selectionByScope.get(scopeKey());
        selection=previous?new Set([...previous].filter(id=>eligible.some(p=>p.id===id)).slice(0,10)):new Set(eligible.slice(0,10).map(p=>p.id));
        render();return {status:'ready',knowledgePoints:points.length};
      }catch(error){
        if(destroyed||version!==requestVersion)return {status:'superseded'};
        points=[];shell('暂时无法读取掌握度，请稍后重试。');const note=element('p',error?.message||'本地服务响应异常','progress-mastery-error');note.setAttribute('role','alert');
        const retry=element('button','重新读取','progress-mastery-retry');retry.type='button';retry.addEventListener('click',()=>refresh());root.append(note,retry);return {status:'error'};
      }finally{if(!destroyed&&version===requestVersion)root.removeAttribute('aria-busy')}
    }
    function setDocument(id){documentId=id===null||id===undefined||id===''?null:String(id);return refresh()}
    function destroy(){
      if(destroyed)return;destroyed=true;requestVersion++;observer?.disconnect();disposeChart();root.replaceChildren();root.removeAttribute('aria-busy');root.classList.remove('progress-mastery');mounted.delete(root);
    }
    const controller={refresh,setDocument,resize,destroy};mounted.set(root,controller);shell('进入旅程记录后，读取真实测评证据。');
    if(typeof ResizeObserver==='function'){observer=new ResizeObserver(()=>resize());observer.observe(root)}
    return controller;
  }
  window.ProgressMastery=Object.freeze({mount});
})();
