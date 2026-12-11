import hashlib,json,threading,uuid,unicodedata
from datetime import datetime
from storage import db,one,allrows,now
from llm import structured_call
from backend.services.assessment_rules import OPTIONAL_POLICY,optional_short
from backend.services.quiz_quality import reorder_single_choices,validate_boolean_focus
lock=threading.RLock()
def question_distribution(count):
    boolean=(count-1)//2
    return {'single':count-1-boolean,'boolean':boolean,'short':1}
def dump(x):return json.dumps(x,ensure_ascii=False)
def normalize(x):return unicodedata.normalize('NFKC',str(x)).strip()
def launch(function,id):threading.Thread(target=function,args=(id,),daemon=True).start()
def recover():
    with db() as c:c.execute("UPDATE assessments SET status='error',error='服务重启中断，请点击重试' WHERE status IN ('generating','grading')")
def generate_assessment(document_id,question_count,request_id):
    with lock:
        existing=one('SELECT * FROM assessments WHERE request_id=?',(request_id,))
        if existing:
            if existing['document_id']!=document_id or existing['question_count']!=question_count:raise ValueError('请求编号已用于另一份测评')
            return existing['id']
        id=uuid.uuid4().hex
        with db() as c:c.execute('INSERT INTO assessments(id,document_id,status,question_count,request_id,created_at,grading_policy) VALUES(?,?,?,?,?,?,?)',(id,document_id,'generating',question_count,request_id,now(),OPTIONAL_POLICY))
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
    with db() as c:c.execute("UPDATE assessments SET status='error',error=? WHERE id=?",(str(e)[:400],id))
def build(id):
    try:
        row=one('SELECT * FROM assessments WHERE id=?',(id,))
        if not row:return
        chunks=allrows('SELECT id,text,location,kind FROM chunks WHERE document_id=? ORDER BY CAST(substr(id,instr(id,\'-\')+1) AS INTEGER)',(row['document_id'],))
        if not chunks:raise ValueError('文档没有可用内容')
        groups={}
        for c in chunks:groups.setdefault(c['location'],[]).append(c)
        ordered=[group[i] for i in range(max(map(len,groups.values()))) for group in groups.values() if i<len(group)]
        sources=[];budget=0
        for chunk in ordered:
            if budget+len(chunk['text'])>22000:continue
            sources.append({**chunk,'source_id':chunk['id']});budget+=len(chunk['text'])
            if len(sources)>=48:break
        if not sources:raise ValueError('资料超出出题输入预算，请拆分文档')
        output=structured_call('quiz',{'question_count':row['question_count'],'question_distribution':question_distribution(row['question_count']),'required_types':['single','boolean','short'],'short_answer_policy':{'optional':True,'difficulty':'easy','max_rubric_points':2,'answer_style':'1至3句话，只考一个资料中直接支持的基础概念'},'sources':sources,'coverage_note':'仅考察所给片段，不宣称覆盖整篇文档；客观题reference_answer仅输出正确选项字母'})
        questions=reorder_single_choices(validate_questions(output,row['question_count'],{s['source_id'] for s in sources}))
        with db() as c:
            if not c.execute('SELECT id FROM assessments WHERE id=?',(id,)).fetchone():return
            for ordinal,q in enumerate(questions,1):
                topic=normalize(q['topic']);kid=hashlib.sha256((row['document_id']+'|'+topic.casefold()).encode()).hexdigest()
                c.execute('INSERT OR IGNORE INTO knowledge_points(id,document_id,topic,updated_at) VALUES(?,?,?,?)',(kid,row['document_id'],topic,now()))
                c.execute('INSERT INTO assessment_questions(id,assessment_id,ordinal,question_type,content,options,reference_answer,rubric,source_refs,knowledge_point_id,difficulty) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(uuid.uuid4().hex,id,ordinal,q['question_type'],q['content'],dump(q['options']),q['reference_answer'],dump(q['rubric']),dump(q['source_refs']),kid,q['difficulty']))
            c.execute("UPDATE assessments SET status='ready',phase='taking',source_snapshot=?,started_at=?,error=NULL WHERE id=?",(dump(sources),now(),id))
    except Exception as e:fail(id,e)
def grade_assessment(id,answers):
    if not isinstance(answers,list):raise ValueError('答案格式无效')
    with lock:
        row=one('SELECT * FROM assessments WHERE id=?',(id,));questions=allrows('SELECT id FROM assessment_questions WHERE assessment_id=?',(id,));valid={q['id'] for q in questions};mapping={}
        for a in answers:
            if not isinstance(a,dict) or a.get('question_id') not in valid or a['question_id'] in mapping or not isinstance(a.get('user_answer',''),str):raise ValueError('答案包含未知或重复题目')
            if len(a.get('user_answer',''))>10000:raise ValueError('单题答案不能超过10000字')
            mapping[a['question_id']]=a.get('user_answer','').strip()
        normalized=dump({q:mapping.get(q,'') for q in sorted(valid)})
        if row['status'] in ['completed','grading']:
            if row['answers_json']!=normalized:raise ValueError('该测评已提交不同答案，不能重复覆盖')
            return
        if row['status']!='ready':raise ValueError('测评尚未准备好，请先处理错误或等待出题')
        with db() as c:c.execute("UPDATE assessments SET status='grading',phase='grading',answers_json=?,submitted_at=?,error=NULL WHERE id=?",(normalized,now(),id))
        launch(grade,id)
def objective(answer,correct,kind,options):
    value=normalize(answer).upper()
    if kind=='boolean':value={'TRUE':'A','正确':'A','对':'A','FALSE':'B','错误':'B','错':'B'}.get(value,value)
    if value not in options:
        matches=[k for k,v in options.items() if normalize(v)==normalize(answer)]
        if len(matches)==1:value=matches[0]
    return float(value==correct)
def grade(id):
    try:
        row=one('SELECT * FROM assessments WHERE id=?',(id,))
        if not row:return
        questions=allrows('SELECT * FROM assessment_questions WHERE assessment_id=? ORDER BY ordinal',(id,));answers=json.loads(row['answers_json']);short=[];grades={}
        for q in questions:
            value=answers[q['id']]
            if not value and optional_short(q,row):grades[q['id']]=(None,'本题为选做，未作答不计分，不影响总分或掌握度。')
            elif not value:grades[q['id']]=(0.,'必答题未作答，计0分。')
            elif q['question_type']=='short':short.append({'question_id':q['id'],'question':q['content'],'reference_answer':q['reference_answer'],'rubric':json.loads(q['rubric']),'user_answer':value})
            else:
                score=objective(value,q['reference_answer'],q['question_type'],json.loads(q['options']));grades[q['id']]=(score,'回答正确。' if score else '回答错误，请对照参考答案复习。')
        if short:
            result=structured_call('grading',{'questions':short,'sources':json.loads(row['source_snapshot'])});values=result.get('results',[])
            if not isinstance(values,list) or len(values)!=len(short):raise ValueError('评分返回题量不完整')
            expected={x['question_id'] for x in short};seen=set()
            for item in values:
                qid=item.get('question_id');score=item.get('earned_score')
                if qid not in expected or qid in seen or type(score) not in [int,float] or score not in [0,.5,1] or not isinstance(item.get('feedback'),str):raise ValueError('评分结果不符合约定')
                if item.get('needs_review'):raise ValueError('评分标准存在歧义，需要复核；未写入成绩，可重试')
                seen.add(qid);grades[qid]=(float(score),item['feedback'])
        scored=[points for points,feedback in grades.values() if points is not None]
        if not scored:raise ValueError('没有有效计分题，未写入成绩')
        score=round(100*sum(scored)/len(scored),2)
        elapsed=max(0,int((datetime.fromisoformat(row['submitted_at'])-datetime.fromisoformat(row['started_at'])).total_seconds()))
        with db() as c:
            current=c.execute('SELECT status FROM assessments WHERE id=?',(id,)).fetchone()
            if not current or current[0]=='completed':return
            for q in questions:
                points,feedback=grades[q['id']]
                c.execute('UPDATE assessment_questions SET user_answer=?,earned_score=?,feedback=?,is_skipped=? WHERE id=?',(answers[q['id']],points,feedback,int(points is None),q['id']))
                if points is not None:c.execute('UPDATE knowledge_points SET earned_score=earned_score+?,graded_count=graded_count+1,updated_at=? WHERE id=?',(points,now(),q['knowledge_point_id']))
            c.execute("UPDATE knowledge_points SET mastery_level=CASE WHEN earned_score/graded_count>=0.8 THEN 'mastered' ELSE 'weak' END WHERE document_id=? AND graded_count>0",(row['document_id'],))
            c.execute("UPDATE assessments SET status='completed',phase='completed',score=?,elapsed_seconds=?,error=NULL WHERE id=?",(score,elapsed,id))
            c.execute("INSERT INTO learning_progress(document_id,status,updated_at) VALUES(?,?,?) ON CONFLICT(document_id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at",(row['document_id'],'completed' if score>=80 else 'review_needed',now()))
            c.execute('INSERT OR IGNORE INTO study_sessions VALUES(?,?,?,?,?)',(uuid.uuid4().hex,row['document_id'],'assessment','assessment:'+id,now()))
    except Exception as e:fail(id,e)
def retry(id):
    with lock:
        row=one('SELECT * FROM assessments WHERE id=?',(id,))
        if row['status']!='error':raise ValueError('只有失败的测评可以重试')
        function=grade if row['phase']=='grading' else build
        with db() as c:c.execute('UPDATE assessments SET status=?,error=NULL WHERE id=?',('grading' if function==grade else 'generating',id))
        launch(function,id)
