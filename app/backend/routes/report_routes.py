import json
from flask import Blueprint,jsonify,request
from storage import allrows,one,db
from backend.services.report_service import generate_report,retry_report,period_bounds,snapshot
bp=Blueprint('reports',__name__)
@bp.get('/api/reports')
def history():return jsonify(reports=allrows('SELECT id,status,period_start,period_end,created_at,completed_at,error,formula_version FROM weekly_reports ORDER BY created_at DESC'))
@bp.get('/api/reports/requests/<request_id>')
def by_request(request_id):
    row=one('SELECT id FROM weekly_reports WHERE request_id=?',(request_id,))
    return jsonify(report_id=row['id'] if row else None)
@bp.get('/api/reports/<id>')
def detail(id):
    row=one('SELECT * FROM weekly_reports WHERE id=?',(id,))
    if not row:return jsonify(error='报告不存在'),404
    row['stats_snapshot']=json.loads(row['stats_snapshot'])
    row.pop('request_signature',None);row.pop('request_id',None)
    return jsonify(report=row)
@bp.post('/api/reports/preview')
def preview():
    payload=request.get_json(silent=True)
    if not isinstance(payload,dict):return jsonify(error='请选择报告范围'),400
    try:return jsonify(snapshot(*period_bounds(payload)))
    except ValueError as e:return jsonify(error=str(e)),400

@bp.post('/api/reports/generate')
def generate():
    try:return jsonify(report_id=generate_report(request.get_json(silent=True))),202
    except ValueError as e:return jsonify(error=str(e)),400

@bp.post('/api/reports/<id>/retry')
def retry(id):
    if not one('SELECT id FROM weekly_reports WHERE id=?',(id,)):return jsonify(error='报告不存在'),404
    retry_report(id)
    return jsonify(report_id=id),202

@bp.delete('/api/reports/<id>')
def remove(id):
    with db() as c:
        row=c.execute('SELECT status FROM weekly_reports WHERE id=?',(id,)).fetchone()
        if not row:return jsonify(error='报告不存在'),404
        if row['status']=='generating':return jsonify(error='请等待生成结束后再删除'),409
        c.execute('DELETE FROM weekly_reports WHERE id=?',(id,))
    return jsonify(status='deleted')
