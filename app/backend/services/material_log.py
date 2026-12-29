"""Local material operations. Never persist a filename, body or private path here."""
import hashlib,json,re,uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import PurePosixPath
from storage import db,now
from backend.services.report_service import period_bounds,SHANGHAI

ACTIONS={'upload':'上传','question':'资料问答','source':'核对原文','quiz':'出题',
         'answer':'作答','submit':'交卷','grade':'评分','export':'资料导出','delete':'删除','search':'本机检索'}
STATES={'ok':'成功','failed':'失败','cancelled':'取消','unknown':'未确认'}

# Codes only. Never put exception text, paths, queries or answers in a snapshot.
REASONS={
    'source_failed':'核对原文失败','grade_interrupted':'评分启动中断，答卷仍待评分',
    'upload_failed':'文件解析失败','quiz_failed':'出题失败','answer_failed':'答卷保存失败',
    'submit_failed':'交卷失败','grade_failed':'评分失败','delete_failed':'删除清理未完成',
    'export_failed':'原件读取或保存失败','question_failed':'回答未通过核对',
    'upload_unknown':'解析结果未确认','quiz_unknown':'出题结果未确认',
    'grade_unknown':'评分结果未确认','delete_unknown':'清理结果未确认',
    'export_unknown':'文件保存结果未确认','question_unknown':'未取得明确的回答结果',
    'save_pending':'已收到评分，待本机保存','cancelled':'本人取消操作',
    'online_cancelled':'本人取消联网确认','export_cancelled':'本人取消导出',
    'delete_cancelled':'本人取消删除','permission':'无写入权限','exists':'已有同名文件',
    'mismatch':'文件与预览内容不一致','write':'文件写入失败','read':'原件读取或校验失败',
    'failed':'操作失败','unknown':'结果未确认'
}

def reason_code(kind,outcome,reason=None):
    if outcome=='ok':return None
    if reason is not None:
        if not isinstance(reason,str) or reason not in REASONS:raise ValueError('无效的日志原因')
        return reason
    specific=kind+'_'+outcome
    return specific if specific in REASONS else outcome

def initialize(c):
    c.executescript("""
      CREATE TABLE IF NOT EXISTS material_events(
        id INTEGER PRIMARY KEY,document_id TEXT NOT NULL,kind TEXT NOT NULL,operation TEXT NOT NULL,
        occurred TEXT NOT NULL,outcome TEXT NOT NULL,UNIQUE(document_id,kind,operation));
      CREATE INDEX IF NOT EXISTS event_date ON material_events(julianday(occurred),id);
      CREATE TABLE IF NOT EXISTS material_logs(
        id TEXT PRIMARY KEY,request_id TEXT UNIQUE NOT NULL,signature TEXT NOT NULL,
        start TEXT NOT NULL,end TEXT NOT NULL,created TEXT NOT NULL,
        snapshot TEXT NOT NULL,digest TEXT NOT NULL,status TEXT NOT NULL);
    """)
    # SQLite keeps old trigger bodies with IF NOT EXISTS. Replace only our own
    # definitions atomically, including on installs with a pre-existing event table.
    c.execute('SAVEPOINT trace_schema')
    try:
        if not any(r[1]=='reason' for r in c.execute('PRAGMA table_info(material_events)')):
            c.execute('ALTER TABLE material_events ADD COLUMN reason TEXT')
        install_triggers(c)
        c.execute("""UPDATE material_events SET outcome='failed',reason='grade_interrupted'
            WHERE kind='grade' AND outcome='unknown' AND operation IN
            (SELECT id FROM assessments WHERE status='submitted' AND remote_state IN ('prepared','local')
             AND result_json IS NULL)""")
        c.execute("""UPDATE material_events SET outcome='unknown',reason='save_pending'
            WHERE kind='grade' AND outcome='failed' AND operation IN
            (SELECT id FROM assessments WHERE status='save_pending')""")
    except Exception:
        c.execute('ROLLBACK TO trace_schema')
        raise
    finally:
        c.execute('RELEASE trace_schema')

def install_triggers(c):
    # Mirror each exam operation once onto each selected material. Only the
    # primary row may fan out, so the mirror cannot trigger another fan-out.
    for change in ('INSERT','UPDATE'):
        c.execute(f'DROP TRIGGER IF EXISTS trace_paper_scope_{change}')
        c.execute(f"""CREATE TRIGGER trace_paper_scope_{change}
          AFTER {change} ON material_events
          WHEN new.kind IN ('quiz','answer','submit','grade')
            AND EXISTS(SELECT 1 FROM assessments a WHERE a.id=new.operation
                AND a.document_id=new.document_id AND a.selection_key IS NOT NULL)
          BEGIN
            INSERT INTO material_events(document_id,kind,operation,occurred,outcome,reason)
            SELECT document_id,new.kind,new.operation,new.occurred,new.outcome,new.reason FROM assessment_materials
              WHERE assessment_id=new.operation AND document_id!=new.document_id
            ON CONFLICT(document_id,kind,operation) DO UPDATE SET outcome=excluded.outcome,reason=excluded.reason;
          END""")
    # Link transitions to their originating operation inside the business transaction.
    def hook(name,change,table,when,kind,key,outcome,doc='new.document_id'):
        c.execute(f'DROP TRIGGER IF EXISTS trace_{name}')
        reason=f"CASE ({outcome}) WHEN 'failed' THEN '{kind}_failed' WHEN 'unknown' THEN '{kind}_unknown' END"
        if kind=='grade':
            reason=f"CASE WHEN new.status='save_pending' THEN 'save_pending' ELSE {reason} END"
        c.execute(f"""CREATE TRIGGER trace_{name} AFTER {change} ON {table}
            WHEN {when} BEGIN
            INSERT INTO material_events(document_id,kind,operation,occurred,outcome,reason)
            VALUES({doc},'{kind}',{key},strftime('%Y-%m-%dT%H:%M:%f+00:00','now'),{outcome},{reason})
            ON CONFLICT(document_id,kind,operation) DO UPDATE SET outcome=excluded.outcome,reason=excluded.reason;
            END""")
    hook('upload','INSERT','documents',"new.status='queued'",'upload','new.id',"'unknown'",'new.id')
    hook('parsed','UPDATE OF status','documents',"""new.status IN ('ready','partial','view_only','error')
         AND EXISTS(SELECT 1 FROM material_events WHERE document_id=new.id AND kind='upload'
                     AND outcome IN ('unknown','failed'))""",'upload','new.id',
         "CASE WHEN new.status='error' THEN 'failed' ELSE 'ok' END",'new.id')
    hook('quiz','INSERT','assessments',"new.status='generating'",'quiz','new.id',"'unknown'")
    hook('quiz_end','UPDATE OF status','assessments',
         "old.status='generating' AND new.status IN ('ready','error','unknown')",'quiz','new.id',
         "CASE new.status WHEN 'ready' THEN 'ok' WHEN 'error' THEN 'failed' ELSE 'unknown' END")
    hook('quiz_retry','UPDATE OF status','assessments',"new.status='generating'",'quiz','new.id',"'unknown'")
    hook('answer','UPDATE OF draft_version','assessments',
         "new.draft_version>old.draft_version AND new.draft_json NOT IN ('{}','[]')",'answer','new.id',"'ok'")
    for kind in ('answer','submit'):
        hook(kind+'_submitted','UPDATE OF submitted_at','assessments',
             "new.submitted_at IS NOT NULL AND old.submitted_at IS NULL",kind,'new.id',"'ok'")
    hook('grade','UPDATE OF status','assessments',
         """new.submitted_at IS NOT NULL AND new.status IN ('grading','unknown','error','saving','save_pending','completed')""",
         'grade','new.id',"""CASE WHEN new.status='completed' THEN 'ok'
           WHEN new.status='error' THEN 'failed' ELSE 'unknown' END""")
    c.execute("DROP TRIGGER IF EXISTS trace_grade_interrupted")
    c.execute("""CREATE TRIGGER trace_grade_interrupted AFTER UPDATE OF status ON assessments
        WHEN old.status='grading' AND new.status='submitted' AND old.remote_state IN ('prepared','local')
        AND new.result_json IS NULL BEGIN
        UPDATE material_events SET outcome='failed',reason='grade_interrupted'
        WHERE kind='grade' AND operation=new.id AND outcome='unknown';
        END""")
    hook('deleting','INSERT','material_deletions','1','delete','new.operation',"'unknown'")
    hook('removed','UPDATE OF status','documents',"""new.status IN ('deleted','deleting','delete_failed')
         AND EXISTS(SELECT 1 FROM material_deletions WHERE document_id=new.id)""",'delete',
         "(SELECT operation FROM material_deletions WHERE document_id=new.id)",
         "CASE new.status WHEN 'deleted' THEN 'ok' WHEN 'delete_failed' THEN 'failed' ELSE 'unknown' END",'new.id')
    hook('section','INSERT','study_sessions',"new.event_type='source_check'",'source','new.request_id',"'ok'")

def record(c,doc,kind,key,outcome,reason=None):
    if kind not in ACTIONS or outcome not in STATES:raise ValueError('资料操作类型或结果无效')
    c.execute("""INSERT INTO material_events(document_id,kind,operation,occurred,outcome,reason)
        SELECT id,?,?,?,?,? FROM documents WHERE id=?
        ON CONFLICT(document_id,kind,operation) DO UPDATE SET outcome=excluded.outcome,reason=excluded.reason
        WHERE material_events.outcome!='ok'""",(kind,key,now(),outcome,reason_code(kind,outcome,reason),doc))

@contextmanager
def assessment_attempt(assessment_id,kind):
    # A failed business transaction rolls back its triggers. Preserve only the
    # outcome, after rollback. A stale tab cannot demote a submitted result.
    try:
        yield
    except Exception:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute("SELECT document_id FROM assessments WHERE id=? AND status='ready'",(assessment_id,)).fetchone()
            if row:
                record(c,row['document_id'],kind,assessment_id,'failed')
                c.execute("UPDATE material_events SET outcome='failed',reason=? WHERE document_id=? AND kind=? AND operation=?",
                          (reason_code(kind,'failed'),row['document_id'],kind,assessment_id))
        raise

def question(c,cid,req,scope,doc,sources,outcome):
    if scope=='general':return
    targets={doc} if scope=='document' else {s.get('document_id') for s in sources}
    key=hashlib.sha256(json.dumps([cid,req]).encode()).hexdigest()
    for target in targets-{None}:record(c,target,'question',key,outcome)

def cancel(ticket,meta):
    if not meta:return
    kind,doc=meta
    if doc:
        with db() as c:
            for key in (doc if isinstance(doc,list) else [doc]):
                record(c,key,kind,hashlib.sha256(ticket.encode()).hexdigest(),'cancelled','online_cancelled')

def search(c,sources,request_id):
    # One local retrieval per hit document. Never store the search query.
    op=hashlib.sha256(request_id.encode()).hexdigest()
    for doc in {s.get('document_id') for s in sources}-{None}:
        record(c,doc,'search',op,'ok')

def validate_id(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{32}',value):raise ValueError('请核对操作编号')
    return value

def digest(row):
    return hashlib.sha256(json.dumps([row[k] for k in ('start','end','snapshot')]).encode()).hexdigest()

def unpack(row):
    if row['digest']!=digest(row):raise ValueError('资料日志校验失败，不提供不一致的明细')
    events=json.loads(row['snapshot'])
    if not events or len({e['id'] for e in events})!=len(events) or any(
            e['kind'] not in ACTIONS or e['outcome'] not in STATES or
            not datetime.fromisoformat(row['start'])<=datetime.fromisoformat(e['occurred'])<datetime.fromisoformat(row['end'])
            for e in events):raise ValueError('资料日志统计不一致')
    return events

def finish(log_id):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM material_logs WHERE id=?',(log_id,)).fetchone()
        if not row:raise ValueError('日志不存在')
        if row['status']=='completed':return
        try:
            unpack(row)
            status='completed'
        except (ValueError,TypeError,KeyError):
            status='error'
        c.execute('UPDATE material_logs SET status=? WHERE id=?',(status,log_id))

def generate(payload):
    key=validate_id(payload.get('request_id'))
    signature=json.dumps([payload.get(k) for k in ('period','start_date','end_date')])
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        previous=c.execute('SELECT * FROM material_logs WHERE request_id=?',(key,)).fetchone()
        if previous:
            if previous['signature']!=signature:raise ValueError('该编号对应的日期范围不同')
            return previous['id']
        start,end=period_bounds(payload)
        events=[dict(x) for x in c.execute("""SELECT id,document_id,kind,occurred,outcome,reason FROM material_events
          WHERE julianday(occurred)>=julianday(?) AND julianday(occurred)<julianday(?)
          ORDER BY julianday(occurred),id""",(start,end))]
        if not events:raise ValueError('该时段暂无资料使用记录')
        log_id=uuid.uuid4().hex
        snap=dict(start=start,end=end,snapshot=json.dumps(events,separators=(',',':')))
        c.execute("INSERT INTO material_logs VALUES(?,?,?,?,?,?,?,?,?)",
            (log_id,key,signature,start,end,now(),snap['snapshot'],digest(snap),'generating'))
    finish(log_id)
    return log_id

def date_label(value):
    return datetime.fromisoformat(value).astimezone(SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')

def detail(log_id):
    with db() as c:
        c.execute('BEGIN')
        row=c.execute('SELECT * FROM material_logs WHERE id=?',(validate_id(log_id),)).fetchone()
        if not row:raise ValueError('找不到该日志，请刷新历史')
        result=dict(id=log_id,status=row['status'],start=date_label(row['start']),end=date_label(row['end']),entries=[])
        if row['status']!='completed':return result
        names={d['id']:PurePosixPath(d['name'].replace('\\','/')).name for d in c.execute(
            "SELECT id,name FROM documents WHERE status NOT IN ('deleted','deleting','delete_failed')")}
        for e in unpack(row):
            name=names.get(e['document_id'],'已删除资料')
            name=re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]',' ',name)
            result['entries'].append(dict(time=date_label(e['occurred']),name=name,
                action=ACTIONS[e['kind']],outcome=STATES[e['outcome']],
                reason='—' if e['outcome']=='ok' else REASONS.get(e.get('reason'),'未记录具体原因')))
        return result

def markdown(log):
    if log['status']!='completed':raise ValueError('日志尚未生成成功')
    def escape(text):return re.sub(r'([\\|<>*#_!\[\]~&\x60])',r'\\\1',text)
    rows=['# 知序 · 资料追踪日志','',f"{log['start']} 至 {log['end']}（北京时间，不含终点）",'',
          f"共 {len(log['entries'])} 条资料操作。重试按同一次记录，结果以生成时为准。",'',
          '| 使用时间 | 资料 | 操作 | 结果 | 原因 |','| --- | --- | --- | --- | --- |']
    for e in log['entries']:
        rows.append(f"| {e['time']} | {escape(e['name'])} | {e['action']} | {e['outcome']} | {e['reason']} |")
    return '\n'.join(rows)+'\n'
