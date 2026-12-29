import json,uuid
from backend.services.material_log import assessment_attempt
from backend.services import selection
from flask import Blueprint,jsonify,request,current_app
from storage import allrows,one
from backend.services.materials import assessment_available,visible_sources,array
from backend.services.assessment_service import lock,generate_assessment,save_draft,submit_answers,begin_grade,commit_result,retry
from backend.services.assessment_rules import optional_short,DEFAULT_QUESTION_COUNT
bp=Blueprint('assessments',__name__)
def body():
    value=request.get_json(silent=True)
    if value is None:return {}
    if not isinstance(value,dict):raise ValueError('请求须为JSON对象')
    return value
@bp.post('/api/assessments')
def create():
    p=body();doc=p.get('document_id');count=p.get('question_count',DEFAULT_QUESTION_COUNT)
    chosen=selection.resolve(p,quiz=True)
    if not doc or not one("SELECT id FROM documents WHERE id=? AND status IN ('ready','partial')",(doc,)):return jsonify(error='请选择已解析的文档'),400
    if type(count)!=int or count not in [5,8,10,15]:return jsonify(error='题数须为5、8、10或15'),400
    request_id=p.get('request_id') or uuid.uuid4().hex
    if not isinstance(request_id,str) or len(request_id)>100:raise ValueError('请求编号无效')
    if p.get('confirmed') is not True:raise ValueError('请确认出题范围和费用风险')
    current_app.extensions['approvals'].consume('/assessments',p)
    id=generate_assessment(doc,count,request_id,selection.stamp(chosen))
    return jsonify(assessment_id=id),202
@bp.get('/api/assessments/requests/<request_id>')
def by_request(request_id):
    row=one('SELECT id FROM assessments WHERE request_id=?',(request_id,))
    return jsonify(assessment_id=row['id'] if row else None)

@bp.get('/api/assessments/history')
def history():
    doc=request.args.get('document_id')
    sql='SELECT id,document_id,status,question_count,score,elapsed_seconds,created_at,submitted_at,grading_policy,score_policy,selection_key FROM assessments'
    rows=allrows(sql+' ORDER BY created_at DESC')
    for row in rows:
        row['document_ids']=list(json.loads(row.pop('selection_key') or '{}')) or [row['document_id']]
    return jsonify(assessments=[row for row in rows if not doc or doc in row['document_ids']])
@bp.get('/api/assessments/<id>')
def detail(id):
    row=one('SELECT * FROM assessments WHERE id=?',(id,))
    if not row:return jsonify(error='测评不存在'),404
    row['source_blocked']=not assessment_available(row)
    snapshot=visible_sources(row.pop('source_snapshot'),doc=row['document_id'],assessment=True)
    refs={s['source_id'] for s in snapshot}
    row.pop('result_json',None)
    draft=row.pop('draft_json',None)
    frozen=row.pop('answers_json',None)
    row['draft']=json.loads(draft or '{}') if row['status']=='ready' else {}
    row['submitted_answers']=json.loads(frozen or '{}') if row['submitted_at'] and row['status']!='completed' else {}
    row['document_name']=(one('SELECT name FROM documents WHERE id=?',(row['document_id'],)) or {}).get('name','来源已删除')
    linked=allrows("""SELECT d.id,d.name FROM assessment_materials am JOIN documents d ON d.id=am.document_id
                        WHERE am.assessment_id=? ORDER BY d.id""",(id,))
    if len(linked)>1:row['document_name']='、'.join(d['name'] for d in linked)
    row['document_ids']=[d['id'] for d in linked] or [row['document_id']]
    row.pop('selection_key',None)
    questions=allrows('SELECT * FROM assessment_questions WHERE assessment_id=? ORDER BY ordinal',(id,))
    for q in questions:
        q['is_optional']=optional_short(q,row);q['is_skipped']=bool(q['is_skipped'])
        q['options']=json.loads(q['options'])
        q['source_refs']=[r for r in array(q['source_refs']) if isinstance(r,str) and r in refs]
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
    p=body()
    with assessment_attempt(id,'submit'):
        submit_answers(id,p.get('answers',[]),p.get('version'))
    return jsonify(assessment_id=id),202
@bp.post('/api/assessments/<id>/retry')
def retry_assessment(id):
    if not one('SELECT id FROM assessments WHERE id=?',(id,)):return jsonify(error='测评不存在'),404
    p=body()
    row=one('SELECT phase,online_grade FROM assessments WHERE id=?',(id,))
    if row['phase']=='generation' or row['online_grade']:
        current_app.extensions['approvals'].consume('/assessments/'+id+'/retry',p)
    retry(id,p.get('operation'),p.get('confirmed'))
    return jsonify(assessment_id=id),202

@bp.post('/api/assessments/<id>/draft')
def draft(id):
    p=body()
    with assessment_attempt(id,'answer'):
        return jsonify(save_draft(id,p.get('answers'),p.get('version')))

@bp.post('/api/assessments/<id>/grade')
def grade(id):
    p=body()
    with lock:
        row=one('SELECT status,online_grade FROM assessments WHERE id=?',(id,))
        if row and row['online_grade'] and row['status']=='submitted':
            current_app.extensions['approvals'].consume('/assessments/'+id+'/grade',p)
        begin_grade(id,p.get('confirmed'))
    return jsonify(assessment_id=id),202

@bp.post('/api/assessments/<id>/save-result')
def save_result(id):
    commit_result(id)
    return jsonify(assessment_id=id)
