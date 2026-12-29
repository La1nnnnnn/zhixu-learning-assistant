import hashlib,json,threading,uuid,unicodedata
from datetime import datetime
from storage import db,one,allrows,now
from llm import structured_call
from backend.services.materials import assessment_available,BLOCKED
from backend.services.assessment_rules import OPTIONAL_POLICY,optional_short
from backend.services.quiz_quality import reorder_single_choices,validate_boolean_focus
lock=threading.RLock()
def question_distribution(count):
    boolean=(count-1)//2
    return {'single':count-1-boolean,'boolean':boolean,'short':1}
def dump(x):return json.dumps(x,ensure_ascii=False)
def normalize(x):return unicodedata.normalize('NFKC',str(x)).strip()
def launch(function,id):threading.Thread(target=function,args=(id,),daemon=True).start()
UNKNOWN='结果尚未确认，可能已产生费用。只能查询原任务，请勿重新发起。'

def recover():
    with db() as c:
        c.execute("""UPDATE assessments SET status='save_pending' WHERE status IN ('grading','saving')
                     AND result_json IS NOT NULL""")
        c.execute("""UPDATE assessments SET status='submitted',error=NULL WHERE status='grading'
                     AND remote_state IN ('prepared','local')""")
        c.execute("""UPDATE assessments SET status='error',error='出题前服务中断，尚未发送'
                     WHERE status='generating' AND remote_state='prepared'""")
        c.execute("""UPDATE assessments SET status='unknown',error=?,remote_state='unknown',
                     operation_id=coalesce(operation_id,id) WHERE status IN ('generating','grading')""",(UNKNOWN,))

def send_once(row,kind,payload):
    if not assessment_available(row):raise ValueError(BLOCKED)
    with db() as c:
        call=c.execute("""UPDATE assessments SET remote_state='sent' WHERE id=? AND operation_id=?
                          AND status=? AND remote_state='prepared'""",(row['id'],row['operation_id'],row['status']))
        if call.rowcount!=1:raise RuntimeError('操作状态已改变')
    return structured_call(kind,payload)

def generate_assessment(document_id,question_count,request_id,selection_key=None):
    with lock:
        existing=one('SELECT * FROM assessments WHERE request_id=?',(request_id,))
        if existing:
            if existing['document_id']!=document_id or existing['question_count']!=question_count or (selection_key and existing['selection_key']!=selection_key):raise ValueError('请求编号已用于另一份测评')
            return existing['id']
        id=uuid.uuid4().hex
        with db() as c:
            c.execute('INSERT INTO assessments(id,document_id,status,question_count,request_id,created_at,grading_policy,score_policy) VALUES(?,?,?,?,?,?,?,\'points-v3\')',(id,document_id,'generating',question_count,request_id,now(),OPTIONAL_POLICY))
            c.execute("UPDATE assessments SET operation_id=?,remote_state='prepared',selection_key=? WHERE id=?",(id,selection_key,id))
            for owner in json.loads(selection_key or '{}') or [document_id]:
                c.execute('INSERT OR IGNORE INTO assessment_materials VALUES(?,?)',(id,owner))
            if selection_key:
                c.execute("UPDATE material_events SET outcome=outcome WHERE operation=? AND kind='quiz' AND document_id=?",(id,document_id))
        launch(build,id)
        return id
def validate_questions(value,count,source_ids):
    questions=value.get('questions') if isinstance(value,dict) else None
    if not isinstance(questions,list) or len(questions)!=count:raise ValueError('模型返回题量不符，请重试')
    seen=set();types=set()
    for q in questions:
        if not isinstance(q,dict):raise ValueError('题目结构错误')
        kind=q.get('question_type');types.add(kind)
        if kind not in ['single','boolean','short']:raise ValueError('题型不符合要求')
        for key in ['content','reference_answer','topic','difficulty']:
            if not isinstance(q.get(key),str) or not q[key].strip():raise ValueError('题目缺少字段：'+key)
        if q['difficulty'] not in ['easy','medium','hard']:raise ValueError('难度字段无效')
        if q['content'].strip() in seen:raise ValueError('生成了重复题目')
        seen.add(q['content'].strip())
        if not isinstance(q.get('rubric'),list) or not q['rubric'] or not all(isinstance(x,str) and x.strip() for x in q['rubric']):raise ValueError('题目缺少评分要点')
        if not isinstance(q.get('source_refs'),list) or not q['source_refs'] or any(x not in source_ids for x in q['source_refs']):raise ValueError('题目来源无效')
        options=q.get('options')
        if kind=='boolean':
            validate_boolean_focus(q['content'])
            q['options']={'A':'正确','B':'错误'};options=q['options']
        if kind in ['single','boolean']:
            if not isinstance(options,dict) or set(options)!=set('ABCD' if kind=='single' else 'AB') or not all(isinstance(v,str) and v.strip() for v in options.values()):raise ValueError('选项不完整')
            if len({normalize(v) for v in options.values()})!=len(options):raise ValueError('选项内容重复，无法保证唯一答案')
            q['reference_answer']=normalize(q['reference_answer']).upper()
            if q['reference_answer'] not in options:raise ValueError('客观题必须有唯一答案字母')
        else:
            q['options']={}
            if q['difficulty']!='easy' or len(q['rubric'])>2 or len(q['content'])>220 or len(q['reference_answer'])>400:
                raise ValueError('选做简答题须为基础小题：最多2个要点，不出长篇综合设计题')
    if types!={'single','boolean','short'}:raise ValueError('试卷必须包含单选、判断和简答')
    counts={kind:sum(q['question_type']==kind for q in questions) for kind in types}
    if counts!=question_distribution(count):raise ValueError('题型配比不符：简答题必须为1道，单选与判断按指定数量生成')
    return questions
def fail(id,e):
    with db() as c:
        row=c.execute('SELECT status,remote_state FROM assessments WHERE id=?',(id,)).fetchone()
        if not row or row['status'] not in ('generating','grading'):return
        uncertain=row['remote_state']=='sent' and not isinstance(e,ValueError)
        message=UNKNOWN if uncertain else (str(e)[:240] if isinstance(e,ValueError) else '本机处理未完成')
        c.execute("UPDATE assessments SET status=?,error=?,remote_state=? WHERE id=?",
                  ('unknown' if uncertain else 'error',message,'unknown' if uncertain else 'failed',id))

def build(id):
    try:
        row=one('SELECT * FROM assessments WHERE id=?',(id,))
        if not row:return
        if not assessment_available(row):raise ValueError(BLOCKED)
        # Round-robin across materials first, then across locations within each material.
        from itertools import zip_longest
        def interleave(groups):
            return [chunk for cycle in zip_longest(*groups) for chunk in cycle if chunk is not None]
        documents=json.loads(row.get('selection_key') or '{}') or {row['document_id']:None}
        batches=[]
        for owner in documents:
            chunks=allrows("""SELECT id,document_id,text,location,kind FROM chunks WHERE document_id=?
                            ORDER BY CAST(substr(id,instr(id,'-')+1) AS INTEGER)""",(owner,))
            if not chunks:raise ValueError('所选资料缺少可用依据，请补充文字或调整选材')
            groups={}
            for c in chunks:groups.setdefault(c['location'],[]).append(c)
            batches.append(interleave(groups.values()))
        ordered=interleave(batches)
        sources=[];budget=0
        for chunk in ordered:
            if budget+len(chunk['text'])>22000:continue
            sources.append({**chunk,'source_id':chunk['id']});budget+=len(chunk['text'])
            if len(sources)>=48:break
        if {s['document_id'] for s in sources}!=set(documents):raise ValueError('无法覆盖全部选材，请减少资料或拆分文档')
        output=send_once(row,'quiz',{'question_count':row['question_count'],'question_distribution':question_distribution(row['question_count']),'required_types':['single','boolean','short'],'short_answer_policy':{'optional':True,'difficulty':'easy','max_rubric_points':2,'answer_style':'1至3句话，只考一个资料中直接支持的基础概念'},'sources':sources,'coverage_note':'仅考察所给已读片段。不得猜测缺失内容，依据不足请返回空题目列表。不要宣称覆盖整篇文档；客观题reference_answer仅输出正确选项字母'})
        if isinstance(output,dict) and output.get('questions')==[]:raise ValueError('已读片段不足以出题，请补充文字或改选资料')
        questions=reorder_single_choices(validate_questions(output,row['question_count'],{s['source_id'] for s in sources}))
        with db() as c:
            if not c.execute('SELECT id FROM assessments WHERE id=?',(id,)).fetchone():return
            for ordinal,q in enumerate(questions,1):
                owner=q['source_refs'][0].split('-')[0]
                topic=normalize(q['topic']);kid=hashlib.sha256((owner+'|'+topic.casefold()).encode()).hexdigest()
                c.execute('INSERT OR IGNORE INTO knowledge_points(id,document_id,topic,updated_at) VALUES(?,?,?,?)',(kid,owner,topic,now()))
                c.execute('INSERT INTO assessment_questions(id,assessment_id,ordinal,question_type,content,options,reference_answer,rubric,source_refs,knowledge_point_id,difficulty,max_score) VALUES(?,?,?,?,?,?,?,?,?,?,?,1.0)',(uuid.uuid4().hex,id,ordinal,q['question_type'],q['content'],dump(q['options']),q['reference_answer'],dump(q['rubric']),dump(q['source_refs']),kid,q['difficulty']))
            c.execute("UPDATE assessments SET status='ready',phase='taking',remote_state='finished',source_snapshot=?,started_at=?,error=NULL WHERE id=?",(dump(sources),now(),id))
    except Exception as e:fail(id,e)
def normalize_answers(row,answers,complete):
    if not isinstance(answers,list):raise ValueError('答案格式无效')
    questions=allrows('SELECT * FROM assessment_questions WHERE assessment_id=? ORDER BY ordinal',(row['id'],))
    valid={q['id']:q for q in questions}
    if len(valid)!=row['question_count']:raise ValueError('试卷尚未完整保存')
    mapping={}
    for a in answers:
        key=a.get('question_id') if isinstance(a,dict) else None
        if not isinstance(key,str) or key not in valid or key in mapping:raise ValueError('答案包含未知或重复题目')
        value=a.get('user_answer','')
        if not isinstance(value,str) or len(value)>10000:raise ValueError('答案格式有误或超过 10000 字')
        if valid[key]['question_type']!='short' and value and value not in json.loads(valid[key]['options']):
            raise ValueError('请选择有效选项')
        mapping[key]=value
    missing=[str(q['ordinal']) for q in questions if not optional_short(q,row) and not mapping.get(q['id'],'').strip()]
    if complete and missing:raise ValueError('请先完成必答题：第 '+'、'.join(missing)+' 题')
    online=any(q['question_type']=='short' and mapping.get(q['id'],'').strip() for q in questions)
    return dump({k:mapping.get(k,'') for k in sorted(valid)}),online

def save_draft(id,answers,version):
    with lock:
        row=one("SELECT * FROM assessments WHERE id=? AND status='ready'",(id,))
        if not row or not assessment_available(row):raise ValueError('试卷已锁定或资料不可用')
        content,_=normalize_answers(row,answers,False)
        if type(version)!=int:raise ValueError('缺少草稿版本')
        if row['draft_json']==content:return dict(version=row['draft_version'],saved_at=row['draft_at'])
        if row['draft_version']!=version:raise ValueError('其他页面已保存新版本，当前输入已保留，请核对后再保存')
        stamp=now()
        with db() as c:
            if not c.execute("""UPDATE assessments SET draft_json=?,draft_at=?,draft_version=draft_version+1
                    WHERE id=? AND draft_version=? AND status='ready'""",(content,stamp,id,version)).rowcount:
                raise ValueError('草稿版本已变化，请核对后再保存')
        return dict(version=version+1,saved_at=stamp)

def submit_answers(id,answers,version):
    with lock:
        row=one('SELECT * FROM assessments WHERE id=?',(id,))
        if not row:raise ValueError('测评不存在')
        content,online=normalize_answers(row,answers,True)
        if type(version)!=int or version!=row['draft_version']:raise ValueError('草稿版本已变化，不能提交旧稿')
        if row['submitted_at']:
            if row['answers_json']!=content:raise ValueError('已锁定答卷，不能重复覆盖')
            return
        if row['status']!='ready' or not assessment_available(row):raise ValueError(BLOCKED)
        if row['draft_json']!=content:raise ValueError('请先保存当前答卷，再确认交卷')
        with db() as c:
            c.execute("""UPDATE assessments SET status='submitted',phase='grading',answers_json=?,submitted_at=?,
                         online_grade=?,remote_state='local',operation_id=?,error=NULL WHERE id=?""",
                      (content,now(),int(online),uuid.uuid4().hex,id))
        if not online:begin_grade(id,False)

def begin_grade(id,confirmed):
    with lock:
        row=one('SELECT * FROM assessments WHERE id=?',(id,))
        if not row:raise ValueError('测评不存在')
        if row['status'] in ('grading','completed','saving','save_pending','unknown'):return
        if row['status']!='submitted':raise ValueError('请先交卷或查询原任务')
        if not assessment_available(row):raise ValueError(BLOCKED)
        if row['online_grade'] and confirmed is not True:raise ValueError('请先确认联网评分及费用风险')
        with db() as c:
            c.execute("""UPDATE assessments SET status='grading',remote_state=?,error=NULL WHERE id=?""",
                      ('prepared' if row['online_grade'] else 'local',id))
        launch(grade,id)

def objective(answer,correct,kind,options):
    value=normalize(answer).upper()
    if kind=='boolean':value={'TRUE':'A','正确':'A','对':'A','FALSE':'B','错误':'B','错':'B'}.get(value,value)
    if value not in options:
        matches=[k for k,v in options.items() if normalize(v)==normalize(answer)]
        if len(matches)==1:value=matches[0]
    return float(value==correct)
def maximum(row,q):
    if row['score_policy'] is None:return 1.0  # in-flight legacy paper only
    value=q['max_score']
    if not isinstance(value,(float,int)) or not 0<value<float('inf'):
        raise ValueError('缺少有效的题目满分，未计入成绩')
    return value

def percent(row,questions,grades,answers):
    earned=possible=0.
    for q in questions:
        points,feedback=grades[q['id']]
        limit=maximum(row,q)
        if (points is None)!=(optional_short(q,dict(row)) and not answers[q['id']].strip()):
            raise ValueError('选做题计分状态不一致')
        if points is None:continue
        if type(points) not in (int,float) or not 0<=points<=limit or not isinstance(feedback,str) or not feedback.strip():
            raise ValueError('得分、满分或反馈不完整，未计入成绩')
        earned+=points
        possible+=limit
    if not possible:raise ValueError('没有有效计分题，未写入成绩')
    return round(100*earned/possible,2)

def grade(id):
    try:
        row=one('SELECT * FROM assessments WHERE id=?',(id,))
        if not row or row['status']!='grading':return
        if not assessment_available(row):raise ValueError(BLOCKED)
        questions=allrows('SELECT * FROM assessment_questions WHERE assessment_id=? ORDER BY ordinal',(id,));answers=json.loads(row['answers_json']);short=[];grades={}
        for q in questions:
            value=answers[q['id']]
            if not value.strip() and optional_short(q,row):grades[q['id']]=(None,'本题为选做，未作答不计分，不影响总分或掌握度。')
            elif not value:grades[q['id']]=(0.,'必答题未作答，计0分。')
            elif q['question_type']=='short':short.append({'question_id':q['id'],'question':q['content'],'reference_answer':q['reference_answer'],'rubric':json.loads(q['rubric']),'user_answer':value})
            else:
                score=objective(value,q['reference_answer'],q['question_type'],json.loads(q['options']));grades[q['id']]=(score,'回答正确。' if score else '回答错误，请对照参考答案复习。')
        if short:
            result=send_once(row,'grading',{'questions':short,'sources':json.loads(row['source_snapshot'])});values=result.get('results',[])
            if not isinstance(values,list) or len(values)!=len(short):raise ValueError('评分返回题量不完整')
            expected={x['question_id'] for x in short};seen=set()
            for item in values:
                qid=item.get('question_id');score=item.get('earned_score')
                if qid not in expected or qid in seen or type(score) not in [int,float] or score not in [0,.5,1] or not isinstance(item.get('feedback'),str):raise ValueError('评分结果不符合约定')
                if item.get('needs_review'):raise ValueError('评分标准存在歧义，需要复核；未写入成绩，可重试')
                seen.add(qid);grades[qid]=(float(score),item['feedback'])
        # The grader returns fractions. Store points once before any save retry.
        for q in questions:
            points,feedback=grades[q['id']]
            if points is not None:
                grades[q['id']]=(points*maximum(row,q),feedback)
        score=percent(row,questions,grades,answers)
        elapsed=max(0,int((datetime.fromisoformat(row['submitted_at'])-datetime.fromisoformat(row['started_at'])).total_seconds()))
        with db() as c:
            c.execute("""UPDATE assessments SET status='saving',result_json=?,remote_state='finished'
                         WHERE id=? AND status='grading' AND operation_id=?""",
                      (dump(dict(grades=grades,score=score,elapsed=elapsed)),id,row['operation_id']))
        try:
            commit_result(id)
        except Exception:
            with db() as c:
                c.execute("UPDATE assessments SET status='save_pending' WHERE id=? AND status='saving'",(id,))
    except Exception as e:fail(id,e)

def commit_result(id):
    with lock:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute("SELECT * FROM assessments WHERE id=?",(id,)).fetchone()
            if not row:raise ValueError('测评不存在')
            if row['status']=='completed':return
            if row['status'] not in ('save_pending','saving') or not row['result_json']:raise ValueError('未找到完整评分，请先查询原任务')
            receipt=json.loads(row['result_json'])
            grades=receipt['grades'];score=receipt['score'];elapsed=receipt['elapsed']
            answers=json.loads(row['answers_json'])
            questions=c.execute('SELECT * FROM assessment_questions WHERE assessment_id=?',(id,)).fetchall()
            if len(questions)!=row['question_count'] or set(grades)!={q['id'] for q in questions}:
                raise ValueError('评分记录不完整，未计入成绩')
            if score!=percent(row,questions,grades,answers):raise ValueError('成绩与逐题得分不一致')
            for q in questions:
                points,feedback=grades[q['id']]
                c.execute('UPDATE assessment_questions SET user_answer=?,earned_score=?,feedback=?,is_skipped=? WHERE id=?',(answers[q['id']],points,feedback,int(points is None),q['id']))
                if points is not None:c.execute('UPDATE knowledge_points SET earned_score=earned_score+?,graded_count=graded_count+1,updated_at=? WHERE id=?',(points,now(),q['knowledge_point_id']))
            c.execute("UPDATE assessments SET status='completed',phase='completed',result_json=NULL,score=?,elapsed_seconds=?,error=NULL WHERE id=?",(score,elapsed,id))
            c.execute("INSERT INTO learning_progress(document_id,status,updated_at) VALUES(?,?,?) ON CONFLICT(document_id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at",(row['document_id'],'completed',now()))
            c.execute('INSERT OR IGNORE INTO study_sessions VALUES(?,?,?,?,?)',(uuid.uuid4().hex,row['document_id'],'assessment','assessment:'+id,now()))

def retry(id,operation=None,confirmed=False):
    with lock:
        row=one('SELECT * FROM assessments WHERE id=?',(id,))
        if not row or not assessment_available(row):raise ValueError(BLOCKED)
        if row['status']!='error' or row['remote_state'] not in ('prepared','failed'):
            raise ValueError('仅明确失败的任务可以重试，请先查询原任务')
        if not operation or row['operation_id']!=operation:raise ValueError('任务已变化，请核对最新状态')
        grading=row['phase']=='grading'
        online=not grading or row['online_grade']
        if online and confirmed is not True:raise ValueError('请重新确认联网和费用风险')
        with db() as c:
            c.execute("""UPDATE assessments SET status=?,operation_id=?,remote_state=?,error=NULL WHERE id=?""",
                      ('grading' if grading else 'generating',uuid.uuid4().hex,'prepared' if online else 'local',id))
        launch(grade if grading else build,id)
