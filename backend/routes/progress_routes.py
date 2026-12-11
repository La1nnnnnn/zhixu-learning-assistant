from flask import Blueprint,jsonify,request
from storage import allrows,one,db,now
from backend.services.progress_service import get_knowledge,get_progress
bp=Blueprint('learning_progress',__name__)
@bp.get('/api/knowledge/mastery')
def mastery():
    doc=request.args.get('document_id')
    if doc and not one('SELECT id FROM documents WHERE id=?',(doc,)):return jsonify(error='文档不存在'),404
    return jsonify(knowledge_points=get_knowledge(doc))
@bp.get('/api/knowledge/weak')
def weak():
    doc=request.args.get('document_id')
    if doc and not one('SELECT id FROM documents WHERE id=?',(doc,)):return jsonify(error='文档不存在'),404
    return jsonify(weak_points=get_knowledge(doc,weak=True))
@bp.get('/api/progress')
def progress():return jsonify(progress=get_progress())
@bp.put('/api/progress/<id>')
def notes(id):
    if not one('SELECT id FROM documents WHERE id=?',(id,)):return jsonify(error='文档不存在'),404
    p=request.get_json(silent=True)
    if not isinstance(p,dict):return jsonify(error='请求须为JSON对象'),400
    if 'status' in p:return jsonify(error='学习状态由行为和测评更新；此接口仅保存个人笔记'),400
    if not isinstance(p.get('notes'),str) or len(p['notes'])>20000:return jsonify(error='笔记须为不超过20000字的文本'),400
    with db() as c:c.execute("INSERT INTO learning_progress(document_id,notes,updated_at) VALUES(?,?,?) ON CONFLICT(document_id) DO UPDATE SET notes=excluded.notes,updated_at=excluded.updated_at",(id,p['notes'],now()))
    return jsonify(status='saved')
