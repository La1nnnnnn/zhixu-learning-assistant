"""One local check run, one optional advisory request. No database or chat history."""
from collections import OrderedDict
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import hashlib
import json
import re
import secrets

from config import get_llm_config
from config_validation import validate_model, validate_url
from local_check import LABELS, STATES, system_network

VERSION='知序 Beta · 24'
STEPS=dict(omitted='已省略',settings='设置检查',upload='资料上传',parse='资料处理',remove='资料清理',ask='资料问答',
           search='本机检索',quiz='生成试卷',paper='读取试卷',preview='读取导出预览',draft='保存草稿',
           submit='交卷',grade='试卷评分',save='保存成绩',weekly='学习周报',log='资料追踪日志',
           export='本机导出',note='保存笔记')
GROUPS=dict(F2='处理受阻',F3='提交或保存受阻',F4='结果未确认',none='未指定失败步骤')
UNSAFE='无法核对脱敏内容，请删减后重新检查。'
BLOCKED='请先完成本机检查，核对本地建议及服务状态。'
COST='本次实际费用未取得，本机月估算缺少用量和费率。请以服务方账单为准。'
ADVICE={
    'runtime':('启动文件齐全，仍可能有依赖未加载或运行权限受限。','保留原资料库，核对运行环境和启动提示。'),
    'files':('能够打开原件不代表文件内容完整或格式可解析。','在档案馆对照原件，核对格式、大小和读取范围。'),
    'progress':('文件处理可能仍在进行，或只有部分内容可用。','在档案馆查看各份资料进度，确认范围后再使用。'),
    'text':('已提取文字可能未覆盖所需段落。','打开已读文字并与原件对照，检查选材和缺失的段落。'),
    'network':('网络状态只能反映本机信号，服务端连接可能中断。','核对网络及服务方状态，先查询原任务。'),
    'storage':('基础权限检查无法排除文件锁或目标位置受限。','保留原结果，核对目标目录及可用空间。'),
    'search':('单条向量抽查无法排除其他资料的索引不完整。','先打开已读文字，核对所选范围与引用。'),
    'config':('已填写配置无法证明服务授权或额度有效。','在设置和服务方账户核对授权及额度。'),
    'tasks':('本机记录可能尚未反映服务端的最终结果。','从原任务核对状态和账单，不要重复提交。')
}

EMPTY_ADVICE={
    'files':('当前库没有可检查的原件。','先核对打开的资料库，再决定是否添加资料。'),
    'progress':('当前库没有可核对的处理记录。','请先在档案馆确认资料是否已接收。'),
    'text':('当前库还没有可查阅的文字片段。','先核对资料处理进度和可读范围。'),
    'search':('暂时没有可用于抽查检索的文字。','先核对资料是否已读，暂时无法判断检索是否可用。')
}

def require(ok,message=UNSAFE):
    if not ok:raise ValueError(message)

def snapshot(config):
    validate_url(config['base_url'])
    validate_model(config['model'])
    require(config['api_key'] and not config['api_key'].startswith('sk-your'),BLOCKED)
    return hashlib.sha256(json.dumps(config,sort_keys=True).encode()).digest()

def summary(states,selection):
    """Only substitute values from fixed dictionaries. Never forward client text."""
    require(type(selection) is dict and set(selection)=={'step','group','items'})
    step,group,items=selection['step'],selection['group'],selection['items']
    require(type(step) is str and step in STEPS and type(group) is str and group in GROUPS)
    require(type(items) is list and 0<len(items)<=len(LABELS))
    require(all(type(key) is str and key in LABELS and states.get(key) in STATES
                and states[key]!='unknown' for key in items))
    require(len(set(items))==len(items))
    keys=[key for key in LABELS if key in items]
    return {'版本':VERSION,'失败步骤':STEPS[step],'错误摘要':GROUPS[group],
            '已完成检查':[LABELS[k] for k in keys],
            '检查结果':{LABELS[k]:STATES[states[k]] for k in keys}}

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def advise(settings,report):
    # No file tools, conversational context or automatic retries. The response
    # can only select one of the fixed local suggestions.
    instruction=('仅根据用户提供的脱敏检查结果，选一个值得进一步核对的环节。'
                 '仅输出 JSON 对象 {"focus":"网络状态"}，focus 必须来自已完成检查的名称。'
                 '没有相关依据则返回 {"focus":""}。不得推断私人内容。')
    messages=[dict(role='system',content=instruction),dict(role='user',content=json.dumps(report,ensure_ascii=False))]
    from llm import completion_body
    body=completion_body(settings,messages=messages,response_format={'type':'json_object'},temperature=0,max_tokens=80)
    req=Request(settings['base_url'].rstrip('/')+'/chat/completions',body,
                headers={'Content-Type':'application/json'})
    req.add_unredirected_header('Authorization','Bearer '+settings['api_key'])
    with build_opener(NoRedirect()).open(req,timeout=20) as response:
        data=json.loads(response.read(65536))
    return json.loads(data['choices'][0]['message']['content'])

class Diagnostics:
    def __init__(self,settings=get_llm_config,provider=advise,network=system_network):
        self.settings=settings
        self.provider=provider
        self.network=network
        self.runs=OrderedDict()
        self.lock=Lock()

    def _expire(self):
        now=monotonic()
        for key in list(self.runs):
            if self.runs[key]['until']<=now:del self.runs[key]

    def _ready(self,states):
        return (set(states)==set(LABELS) and states['config']=='checked'
                and states['network']=='limited' and all(s in ('empty','limited','checked') for s in states.values()))

    def observe(self,key,item):
        if not key or not re.fullmatch('[a-f0-9]{32}',key):return False
        with self.lock:
            self._expire()
            if item['section']=='runtime' and key not in self.runs:
                while len(self.runs)>=64:self.runs.popitem(last=False)
                self.runs[key]=dict(until=monotonic()+300,states={})
            run=self.runs.get(key)
            if not run or run.get('sealed'):return False
            states=run['states']
            if item['section']!=list(LABELS)[len(states)]:
                self.runs.pop(key,None)
                return False
            states[item['section']]=item['state']
            if len(states)<len(LABELS):return False
            run['sealed']=True
            if not self._ready(states):return False
            try:run['config']=snapshot(self.settings())
            except Exception:return False
            return True

    def action(self,body):
        require(type(body) is dict and type(body.get('run')) is str)
        key=body['run']
        with self.lock:
            self._expire()
            if body.get('action')=='cancel':
                self.runs.pop(key,None)
                return dict(cancelled=True)
            run=self.runs.get(key)
            require(run and run.get('config') and self._ready(run['states']),BLOCKED)
            settings=self.settings()
            require(self.network() is True and snapshot(settings)==run['config'],BLOCKED)
            if body.get('action')=='preview':
                require(set(body)=={'run','action','selection'})
                report=summary(run['states'],body['selection'])
                run['report']=report
                run['ticket']=secrets.token_urlsafe(24)
                return dict(report=report,target=urlsplit(settings['base_url']).hostname,
                            model=settings['model'],ticket=run['ticket'])
            require(set(body)=={'run','action','ticket','confirmed','report'} and body['action']=='confirm')
            require(body['confirmed'] is True and run.get('ticket') and body['ticket']==run['ticket'])
            require(body['report']==run['report'])
            self.runs.pop(key)
            report=run['report']
        try:
            answer=self.provider(settings,report)
        except Exception:
            return dict(status='unavailable',cost=COST)
        focus=answer.get('focus') if type(answer) is dict else None
        for item,(possible,step) in ADVICE.items():
            if LABELS[item]==focus and focus in report['检查结果']:
                if run['states'][item]=='empty' and item in EMPTY_ADVICE:
                    possible,step=EMPTY_ADVICE[item]
                return dict(status='advice',evidence=focus+' · '+report['检查结果'][focus],
                            possible=possible,step=step,cost=COST)
        return dict(status='insufficient',cost=COST)
