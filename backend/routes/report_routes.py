import json
from datetime import datetime
from io import BytesIO
from flask import Blueprint,jsonify,request,send_file
from storage import allrows,one,db
from backend.services.report_service import generate_report,retry_report,SHANGHAI
bp=Blueprint('reports',__name__)
@bp.get('/api/reports')
def history():return jsonify(reports=allrows('SELECT id,status,period_start,period_end,created_at,completed_at,error FROM weekly_reports ORDER BY created_at DESC'))
@bp.get('/api/reports/<id>')
def detail(id):
    row=one('SELECT * FROM weekly_reports WHERE id=?',(id,))
    if not row:return jsonify(error='报告不存在'),404
    row['stats_snapshot']=json.loads(row['stats_snapshot'])
    row.pop('request_signature',None);row.pop('request_id',None)
    return jsonify(report=row)
@bp.post('/api/reports/generate')
def generate():
    try:return jsonify(report_id=generate_report(request.get_json(silent=True))),202
    except ValueError as e:return jsonify(error=str(e)),400

@bp.post('/api/reports/<id>/retry')
def retry(id):
    if not one('SELECT id FROM weekly_reports WHERE id=?',(id,)):return jsonify(error='报告不存在'),404
    retry_report(id)
    return jsonify(report_id=id),202

@bp.get('/api/reports/<id>/download')
def download(id):
    row=one('SELECT * FROM weekly_reports WHERE id=?',(id,))
    if not row:return jsonify(error='报告不存在'),404
    if row['status']!='completed':return jsonify(error='报告尚未完成'),409
    start_day=datetime.fromisoformat(row['period_start']).astimezone(SHANGHAI).date()
    return send_file(BytesIO(row['content'].encode('utf-8-sig')),mimetype='text/markdown; charset=utf-8',as_attachment=True,download_name=f"learning-report-{start_day}-{id[:8]}.md")

@bp.delete('/api/reports/<id>')
def remove(id):
    with db() as c:
        row=c.execute('SELECT status FROM weekly_reports WHERE id=?',(id,)).fetchone()
        if not row:return jsonify(error='报告不存在'),404
        if row['status']=='generating':return jsonify(error='请等待生成结束后再删除'),409
        c.execute('DELETE FROM weekly_reports WHERE id=?',(id,))
    return jsonify(status='deleted')
