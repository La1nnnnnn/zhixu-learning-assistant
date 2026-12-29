"""Local exports. The browser owns the destination. No private path is sent here."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

from flask import Blueprint, Response, jsonify, request
from storage import db, one
from backend.services import material_log as log, materials
from backend.services.report_service import SHANGHAI
from backend.services.selection import IMAGE, DOCUMENT

bp = Blueprint('exports', __name__, url_prefix='/api/exports')


def local_time(value):
    return datetime.fromisoformat(value).astimezone(SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')


def original(key, include_bytes):
    row = one("""SELECT name,path,sha,size FROM documents WHERE id=?
                 AND status IN ('ready','partial','view_only')""", (log.validate_id(key),))
    if not row:
        raise ValueError('原件已不可用，请重新核对资料')
    path = Path(row['path'])
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', '_',
                  Path(row['name'].replace('\\','/')).name)
    ext = path.suffix.lower()
    if ext not in IMAGE | DOCUMENT or Path(name).suffix.lower() != ext:
        raise ValueError('原件格式无法核实，请核对资料')
    data = None
    if include_bytes:
        try:
            target = materials.safe_path('uploads',key+ext)
            if target != path.absolute() or target.stat().st_size != row['size']:
                raise ValueError
            data = target.read_bytes()
            if sha256(data).hexdigest() != row['sha']:
                raise ValueError
        except (OSError, ValueError):
            raise ValueError('原件读取或完整性校验失败，请核对原资料') from None
    return dict(filename=name, size=row['size'], digest=row['sha'],
                scope='所选资料的完整原件，包含未识别内容，不含个人笔记或答卷。'), data


def snapshot(kind, key, operation, include_bytes=False):
    if kind == 'original':
        meta, data = original(key, include_bytes)
    else:
        if kind == 'log':
            item = log.detail(key)
            text = log.markdown(item)
            start, end = item['start'], item['end']
            label = '资料日志'
            note = f"共 {len(item['entries'])} 条操作"
        elif kind == 'weekly':
            row = one("""SELECT content,period_start,period_end,formula_version
                         FROM weekly_reports WHERE id=? AND status='completed'""", (key,))
            if not row or not row['content']:
                raise ValueError('周报不存在或尚未完成，请查看原任务')
            text = row['content']
            start, end = local_time(row['period_start']), local_time(row['period_end'])
            label = '周报'
            note = '按满分统计' if row['formula_version']=='points-v3' else '旧规则，保留原值'
        else:
            raise ValueError('不支持该导出类型')
        data = text.encode('utf-8')
        meta = dict(filename=f'知序{label}-{start[:10]}-{sha256(key.encode()).hexdigest()[:8]}.md',
                    scope=f'{start} 至 {end}（北京时间，不含终点） · {note}',
                    size=len(data),digest=sha256(data).hexdigest(),text=text)
    binding = [kind,key,operation,meta['filename'],meta['scope'],meta['size'],meta['digest']]
    meta['version'] = sha256(json.dumps(binding).encode()).hexdigest()
    return meta, data


@bp.post('/<kind>/<key>/<step>')
def export(kind, key, step):
    body = request.get_json(silent=True)
    if not isinstance(body,dict):
        raise ValueError('请重新核对导出内容')
    op = log.validate_id(body.get('operation'))
    if step == 'result' and kind == 'original':
        status = body.get('result')
        if status not in ('cancelled','failed','ok'):
            raise ValueError('请核对导出状态')
        reason=body.get('reason')
        if reason is not None and (status!='failed' or reason not in ('exists','permission','write','read','mismatch')):
            raise ValueError('无法核对导出原因')
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute("""SELECT d.sha,e.outcome FROM documents d LEFT JOIN material_events e
                ON e.document_id=d.id AND e.operation=? AND e.kind='export'
                WHERE d.id=? AND d.status IN ('ready','partial','view_only')""",(op,key)).fetchone()
            if not row or (status == 'ok' and (row['outcome'] not in ('unknown','ok') or body.get('digest') != row['sha'])):
                raise ValueError('未能核对原件导出记录')
            log.record(c,key,'export',op,status,reason)
        return jsonify(recorded=True)
    if step not in ('preview','content','check'):
        raise ValueError('请核对导出步骤')
    if step == 'content' and body.get('confirmed') is not True:
        raise ValueError('请先确认本次导出')
    meta, data = snapshot(kind,key,op,step=='content')
    if step == 'preview':
        return jsonify(meta)
    if body.get('version') != meta['version']:
        return jsonify(error='内容或范围有变化，请重新预览并确认'),409
    if step == 'check':
        return jsonify(current=True)
    if kind == 'original':
        with db() as c:
            log.record(c,key,'export',op,'unknown')
    return Response(data, mimetype='application/octet-stream',
                    headers={'Content-Disposition':'attachment; filename="local-copy.bin"'})
