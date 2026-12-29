"""One-use approval for a specific local operation. No prompts or credentials in the cache."""
from collections import OrderedDict
import hashlib
import json
import re
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from config import get_llm_config
from backend.services import selection
from storage import allrows,one
from backend.services.assessment_rules import DEFAULT_QUESTION_COUNT

COSTS = '本次实际费用未取得。本机当月估算缺少用量与费率，暂不可用。'
UNKNOWN = '该请求的结果未确认，可能已产生费用。请查询原对话和服务方记录，不要重复发送。'


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def describe(path,body):
    config=get_llm_config()
    target=urlsplit(config['base_url']).hostname
    purpose=scope=''
    evidence=[]
    if re.fullmatch(r'/conversations/[0-9a-f]{32}/messages',path):
        cid=path.split('/')[2]
        mode=body.get('scope','all')
        rows=selection.resolve(body)
        if mode=='general':
            purpose='通用问答'
            scope='仅发送问题与本次对话中最近的通用问答，不读取学习资料。'
        else:
            purpose='资料问答'
            evidence.append(rows)
            label=(f'全部 {len(rows)} 份可用资料：' if mode=='all' else '')+selection.label(rows)
            scope='在'+label+'中检索。发送问题、同范围的近期对话、命中片段、文件名、位置与解析提示。旧对话仅带入来源核验通过的问题和原文依据。'
        evidence.append(one('SELECT max(id) AS last FROM messages WHERE conversation_id=?',(cid,)))
    elif path=='/assessments':
        rows=selection.resolve(body,quiz=True)
        evidence.append(rows)
        purpose='出题'
        scope=f"从{selection.label(rows)}发送抽样片段和位置，生成 {body.get('question_count',DEFAULT_QUESTION_COUNT)} 道题。"
    elif re.fullmatch(r'/assessments/[0-9a-f]{32}/(grade|retry)',path):
        row=one("""SELECT a.id,a.phase,a.operation_id,a.draft_version,a.document_id,a.question_count,d.name
                   FROM assessments a JOIN documents d ON d.id=a.document_id WHERE a.id=?""",(path.split('/')[2],))
        if not row:raise ValueError('找不到试卷，请查询原任务')
        bindings=allrows("""SELECT d.id,d.name,d.status,d.reading_version FROM assessment_materials a
           JOIN documents d ON d.id=a.document_id WHERE a.assessment_id=? ORDER BY d.id""",(row['id'],))
        if bindings:
            if any(d['status'] not in ('ready','partial') for d in bindings):raise ValueError('试卷资料已不可用，请核对原任务')
            row['name']='、'.join(d['name'] for d in bindings)
            evidence.append(bindings)
        evidence.append(row)
        if row['phase']=='generation':
            purpose='出题'
            scope=f"再次从「{row['name']}」抽取片段和位置，生成 {row['question_count']} 道题。"
        else:
            purpose='联网评分'
            scope=f"发送「{row['name']}」试卷的简答题、你的简答、参考答案、评分标准和本卷依据片段。"
    else:
        raise ValueError('该操作没有联网入口')
    binding=digest([path,body,evidence,config['base_url'],config['model']])
    return binding,dict(purpose=purpose,scope=scope,host=target,model=config['model'],
                        estimate='预计费用未知。确认发送后，模型服务商可能向你的 API 账户收费。',costs=COSTS)


class Approvals:
    def __init__(self):
        self.pending=OrderedDict()
        self.lock=Lock()

    def preview(self,path,body):
        if not isinstance(path,str) or not isinstance(body,dict):raise ValueError('请核对发送内容')
        fingerprint,display=describe(path,body)
        ticket=secrets.token_urlsafe(24)
        trace=None
        if path=='/assessments':trace=('quiz',selection.ids(body,quiz=True))
        elif path.startswith('/assessments/'):
            task=one('SELECT document_id,phase FROM assessments WHERE id=?',(path.split('/')[2],))
            if task:
                targets=[r['document_id'] for r in allrows('SELECT document_id FROM assessment_materials WHERE assessment_id=?',(path.split('/')[2],))]
                trace=('quiz' if task['phase']=='generation' else 'grade',targets or [task['document_id']])
        elif body.get('scope') in ('document','selected'):trace=('question',selection.ids(body))
        with self.lock:
            while len(self.pending)>=128:self.pending.popitem(last=False)
            self.pending[ticket]=(monotonic()+180,fingerprint,trace)
        return dict(display,ticket=ticket)

    def cancel(self,ticket):
        with self.lock:item=self.pending.pop(str(ticket),None)
        return item[2] if item and item[0]>=monotonic() else None

    def consume(self,path,body):
        params=dict(body)
        ticket=str(params.pop('approval',''))
        with self.lock:record=self.pending.pop(ticket,None)
        if not record or record[0]<monotonic() or record[1]!=describe(path,params)[0]:
            raise ValueError('未确认、确认已过期或发送范围有变化，请重新核对')
