"""Page-scoped local operations. The main app checks the library token and origin."""
from flask import Blueprint,request,jsonify
from storage import db,one,allrows
from backend.services import material_log as log

bp=Blueprint('material_log',__name__,url_prefix='/api/material-logs')

def body():
    value=request.get_json(silent=True)
    if not isinstance(value,dict):raise ValueError('请核对本次操作')
    return value

@bp.get('')
def history():
    return jsonify(logs=allrows('SELECT id,start,end,status,created FROM material_logs ORDER BY created DESC,id DESC'))

@bp.post('')
def generate():
    return jsonify(id=log.generate(body()))

@bp.get('/requests/<key>')
def lookup(key):
    result=one('SELECT id FROM material_logs WHERE request_id=?',(log.validate_id(key),))
    return jsonify(id=result['id'] if result else None)

@bp.get('/<key>')
def detail(key):
    return jsonify(log.detail(key))

@bp.post('/<key>/retry')
def retry(key):
    item=log.detail(key)
    if item['status']=='error':log.finish(key)
    return jsonify(log.detail(key))

@bp.delete('/<key>')
def delete_history(key):
    if body().get('confirmed') is not True:raise ValueError('请确认移除历史日志')
    with db() as c:
        if not c.execute("DELETE FROM material_logs WHERE id=? AND status!='generating'",(log.validate_id(key),)).rowcount:
            raise ValueError('日志不存在或仍在生成')
    return jsonify(removed=True)

@bp.post('/documents/<doc>/cancel-delete')
def cancel_delete(doc):
    op=log.validate_id(body().get('operation'))
    with db() as c:
        if c.execute("SELECT 1 FROM documents WHERE id=? AND status IN ('ready','partial','view_only','error')",(doc,)).fetchone():
            log.record(c,doc,'delete',op,'cancelled')
    return jsonify(cancelled=True)

