import json,uuid
from flask import Blueprint,jsonify,request
from storage import allrows,one
from backend.services.assessment_service import generate_assessment,grade_assessment,retry
from backend.services.assessment_rules import optional_short
bp=Blueprint('assessments',__name__)
def body():
    value=request.get_json(silent=True)
    if value is None:return {}
    if not isinstance(value,dict):raise ValueError('请求须为JSON对象')
    return value
@bp.post('/api/assessments')
def create():
    p=body();doc=p.get('document_id');count=p.get('question_count',8)
    if not doc or not one("SELECT id FROM documents WHERE id=? AND status IN ('ready','partial')",(doc,)):return jsonify(error='请选择已解析的文档'),400
    if type(count)!=int or count not in [5,8,10,15]:return jsonify(error='题数须为5、8、10或15'),400
    request_id=p.get('request_id') or uuid.uuid4().hex
    if not isinstance(request_id,str) or len(request_id)>100:raise ValueError('请求编号无效')
    id=generate_assessment(doc,count,request_id)
    return jsonify(assessment_id=id),202
@bp.get('/api/assessments/history')
def history():
    doc=request.args.get('document_id')
    sql='SELECT id,document_id,status,question_count,score,elapsed_seconds,created_at,submitted_at,grading_policy FROM assessments'
    return jsonify(assessments=allrows(sql+(' WHERE document_id=?' if doc else '')+' ORDER BY created_at DESC',(doc,) if doc else ()))
@bp.get('/api/assessments/<id>')
def detail(id):
    row=one('SELECT * FROM assessments WHERE id=?',(id,))
    if not row:return jsonify(error='测评不存在'),404
    snapshot=json.loads(row.pop('source_snapshot','[]'))
    row.pop('answers_json',None)
    row['document_name']=(one('SELECT name FROM documents WHERE id=?',(row['document_id'],)) or {}).get('name','来源已删除')
    questions=allrows('SELECT * FROM assessment_questions WHERE assessment_id=? ORDER BY ordinal',(id,))
    for q in questions:
        q['is_optional']=optional_short(q,row);q['is_skipped']=bool(q['is_skipped'])
        for key in ['options','source_refs']:q[key]=json.loads(q[key])
        q['topic']=(one('SELECT topic FROM knowledge_points WHERE id=?',(q['knowledge_point_id'],)) or {}).get('topic','知识点')
        if row['status']=='completed':q['rubric']=json.loads(q['rubric'])
        if row['status']!='completed':
            for key in ['reference_answer','rubric','feedback','earned_score']:q.pop(key,None)
    row['scored_count']=sum(not q['is_skipped'] for q in questions) if row['status']=='completed' else None
    row['skipped_count']=sum(q['is_skipped'] for q in questions) if row['status']=='completed' else None
    return jsonify(assessment=row,questions=questions,sources=snapshot if row['status']=='completed' else [])
@bp.post('/api/assessments/<id>/submit')
def submit(id):
    if not one('SELECT id FROM assessments WHERE id=?',(id,)):return jsonify(error='测评不存在'),404
    grade_assessment(id,body().get('answers',[]))
    return jsonify(assessment_id=id),202
@bp.post('/api/assessments/<id>/retry')
def retry_assessment(id):
    if not one('SELECT id FROM assessments WHERE id=?',(id,)):return jsonify(error='测评不存在'),404
    retry(id);return jsonify(assessment_id=id),202
