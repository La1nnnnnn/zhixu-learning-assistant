"""Document lifecycle. A permanent anonymous row keeps learning records addressable."""
import json
import re
import shutil
import stat
import uuid
from pathlib import Path

from config import DATA
from storage import db, one, allrows, now

REMOVED = ('deleting', 'delete_failed', 'deleted')
USABLE = ('ready', 'partial')
STEPS = ('vectors', 'cache', 'upload')
LABELS = dict(vectors='向量索引', cache='解析缓存', upload='应用内文件')
ANON = '已删除资料'
BLOCKED = '原件已删除或暂不可用，缺少评分依据。已保存的答卷和成绩会保留。'


def initialize():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS material_deletions(
            document_id TEXT PRIMARY KEY REFERENCES documents(id),
            operation TEXT UNIQUE NOT NULL, pending TEXT NOT NULL, updated TEXT NOT NULL,
            history_end INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS assessment_materials(
            assessment_id TEXT REFERENCES assessments(id) ON DELETE CASCADE,
            document_id TEXT REFERENCES documents(id),
            PRIMARY KEY(assessment_id, document_id));
        INSERT OR IGNORE INTO assessment_materials SELECT id,document_id FROM assessments;
        """)
        # A restarted process owns the single-service lock. No old task can finish.
        c.execute("UPDATE documents SET status='delete_failed',stage='删除中断，请核对后重试' WHERE status='deleting'")
        for row in c.execute("""SELECT id FROM documents WHERE status='delete_failed'
                            AND id NOT IN (SELECT document_id FROM material_deletions)""").fetchall():
            retire(c, row['id'], uuid.uuid4().hex)
            c.execute("UPDATE documents SET status='delete_failed' WHERE id=?", (row['id'],))


def array(value):
    try:
        data = json.loads(value)
        if isinstance(data, list):
            return data
    except (ValueError, TypeError):
        pass
    return [None]  # unknown provenance


def owner(source, fallback=None):
    if not isinstance(source, dict):
        return None
    ref = source.get('chunk_id') or source.get('id') or source.get('source_id')
    match = re.fullmatch(r'([0-9a-f]{32})-\d+', str(ref))
    explicit = source.get('document_id')
    if explicit is not None and not isinstance(explicit,str):
        return None
    if match and explicit and match[1] != explicit:
        return None
    return explicit or (match[1] if match else fallback)


def visible_sources(raw, scope='all', doc=None, assessment=False, connection=None, retiring=None, selected=()):
    """RC2 quiz snapshots use chunk IDs, chat citations use S numbers."""
    if connection is None:
        with db() as c:
            return visible_sources(raw, scope, doc, assessment, c, retiring, selected)
    result = []
    for i, item in enumerate(array(raw), 1):
        src = item if isinstance(item, dict) else {}
        key = owner(src, doc if assessment else None)
        ref = str(src.get('source_id', ''))
        valid = re.fullmatch(r'[a-f0-9]{32}-\d+' if assessment else r'S\d+', ref)
        if assessment and valid and key != ref.rsplit('-',1)[0]:
            valid = False
        row = connection.execute('SELECT status FROM documents WHERE id=?', (key,)).fetchone() if isinstance(key,str) else None
        allowed = scope == 'all' or (scope == 'document' and key == doc) or (scope=='selected' and key in selected)
        removed = bool(row and (row['status'] in REMOVED or key == retiring))
        if valid and allowed and row and not removed and not src.get('deleted') and (
                retiring or row['status'] in USABLE):
            result.append(src)
        else:
            stub = {'source_id':ref if valid else f'S{i}', 'deleted':True}
            if removed and allowed:
                stub.update(document_id=key, reason='removed')
            result.append(stub)
    return result


def checked_history(turns, scope, doc, selected, stamp, cutoff):
    """Accept complete pairs only. Never replay old unversioned assistant prose."""
    keys={r['id'] for r in selected}
    prompts={}
    safe=[]
    builder=None
    for turn in turns:
        req=turn['request_id']
        if not req or turn['id']<=cutoff or turn['scope']!=scope or turn['document_id']!=doc:
            continue
        if turn['role']=='user':
            prompts[req]=turn
            continue
        if turn['role']!='assistant':continue
        question=prompts.pop(req,None)
        if question is None or question['selection_key']!=turn['selection_key']:
            safe.clear()
            continue
        refs=visible_sources(turn['sources'],scope,doc,selected=keys)
        if any(r.get('deleted') for r in refs) or (scope!='general' and not refs):
            safe.clear()
            continue
        if turn['selection_key']==stamp or (scope=='general' and not turn['selection_key']):
            safe.extend((question,turn))
            continue
        # A different explicit revision can never fall back to legacy handling.
        if turn['selection_key'] is not None or scope not in ('document','all') or any(
                r['status']!='ready' for r in selected) or {owner(r) for r in refs}!=keys:
            safe.clear()
            continue
        if builder is None:
            from retrieval_context import ContextBuilder
            builder=ContextBuilder({key:one('SELECT * FROM documents WHERE id=?',(key,)) for key in keys})
        checked=[]
        for src in refs:
            chunk=src.get('chunk_id')
            if not isinstance(chunk,str) or not re.fullmatch(r'[a-f0-9]{32}-\d+',chunk):break
            row=one('SELECT * FROM chunks WHERE id=? AND document_id=?',(chunk,owner(src)))
            if not row:break
            try:
                rebuilt=builder.source(dict(id=chunk,text=row['text'],distance=0,metadata=row))
            except (KeyError,TypeError,ValueError):
                break
            if src.get('context_location',src.get('location'))!=rebuilt.get('context_location',rebuilt['location']):break
            if any(src.get(field)!=rebuilt.get(field) for field in (
                    'document_id','filename','location','kind','text','parse_notes')):break
            rebuilt['source_id']=src['source_id']
            checked.append(rebuilt)
        if len(checked)!=len(refs) or len({r['source_id'] for r in checked})!=len(checked):
            safe.clear()
            continue
        summary='旧对话的原文依据（已重新核对）'+ '\n'.join(r['text'][:300] for r in checked)[:1200]
        safe.extend((question,dict(turn,content=summary,sources=json.dumps(checked))))
    return safe


def assessment_available(row):
    if not row:
        return False
    if not one("SELECT id FROM documents WHERE id=? AND status IN ('ready','partial')", (row['document_id'],)):
        return False
    if one("""SELECT 1 FROM assessment_materials a LEFT JOIN documents d ON d.id=a.document_id
           WHERE a.assessment_id=? AND (d.id IS NULL OR d.status NOT IN ('ready','partial'))""", (row['id'],)):
        return False
    if row.get('selection_key'):
        for key,version in json.loads(row['selection_key']).items():
            if not one("SELECT id FROM documents WHERE id=? AND reading_version=? AND status IN ('ready','partial')",(key,version)):
                return False
    elif one("""SELECT 1 FROM documents d WHERE d.status='partial' AND
             (d.id=? OR d.id IN (SELECT document_id FROM assessment_materials WHERE assessment_id=?))""",
             (row['document_id'],row['id'])):
        # Older papers have no evidence that the partial reading scope was accepted.
        return False
    sources = visible_sources(row['source_snapshot'], doc=row['document_id'], assessment=True)
    return not any(s.get('deleted') for s in sources) and (bool(sources) or row['phase']=='generation')


def strip_quotes(content, sources, doc):
    """Remove filenames, verbatim source lines and long inline quotations.
    Keep independent explanation, and never use this as the model input guard.
    """
    mask='〔原件已删除〕'
    for src in sources:
        if not isinstance(src,dict) or owner(src)!=doc:
            continue
        for field in ('filename','path'):
            value=src.get(field)
            if isinstance(value,str) and value:
                content=content.replace(value,mask)
        text=src.get('text')
        if not isinstance(text,str) or not text:
            continue
        for line in text.splitlines():
            if len(line.strip())>=4:
                content=content.replace(line.strip(),mask)
        # A 12-character shingle marks a continuous quotation even when
        # surrounded by punctuation or split across source lines.
        width=12
        if len(content)<width or len(text)<width:
            continue
        shingles={text[i:i+width] for i in range(len(text)-width+1)}
        spans=[]
        for i in range(len(content)-width+1):
            if content[i:i+width] not in shingles:
                continue
            if spans and i<=spans[-1][1]:
                spans[-1][1]=i+width
            else:
                spans.append([i,i+width])
        for a,b in reversed(spans):
            content=content[:a]+mask+content[b:]
    return content


def retire(c, doc, operation, clear_quiz=False):
    # One commit revokes access and scrubs old snapshots. No cascading DELETE.
    c.execute("""UPDATE documents SET name=?,status='deleting',stage='清理应用内副本',
              warnings='[]',parse_report='{}',error=NULL,size=0,chunk_count=0,model_version=NULL
              WHERE id=?""", (ANON,doc))
    c.execute('DELETE FROM chunks WHERE document_id=?', (doc,))
    # Read stable batches before updating the same table, even on large libraries.
    last=0
    while True:
        batch=c.execute("SELECT * FROM messages WHERE role='assistant' AND id>? ORDER BY id LIMIT 100",(last,)).fetchall()
        if not batch:break
        last=batch[-1]['id']
        for m in batch:
            safe = visible_sources(m['sources'], m['scope'], m['document_id'], False, c, doc, json.loads(m['selection_key'] or '{}'))
            original=array(m['sources'])
            if safe != original:
                content=strip_quotes(m['content'],original,doc)
                c.execute('UPDATE messages SET sources=?,content=? WHERE id=?', (json.dumps(safe),content,m['id']))
    for entry in c.execute('SELECT id FROM assessments').fetchall():
        a=c.execute('SELECT id,document_id,status,source_snapshot FROM assessments WHERE id=?',(entry['id'],)).fetchone()
        items = visible_sources(a['source_snapshot'], 'all', a['document_id'], True, c, doc)
        for s in items:
            other = owner(s)
            if other and c.execute("SELECT 1 FROM documents WHERE id=?",(other,)).fetchone():
                c.execute('INSERT OR IGNORE INTO assessment_materials VALUES(?,?)', (a['id'],other))
        if a['document_id']==doc or any(s.get('deleted') for s in items):
            c.execute("UPDATE assessments SET error=? WHERE id=? AND status='error'",(BLOCKED,a['id']))
        if items != array(a['source_snapshot']):
            c.execute('UPDATE assessments SET source_snapshot=? WHERE id=?', (json.dumps(items),a['id']))
        ids = {s['source_id'] for s in items}
        affected={s['source_id'] for s in items if s.get('document_id')==doc}
        if clear_quiz and (a['document_id']==doc or affected) and a['status'] in ('saving','save_pending'):
            raise ValueError('这份资料还有待保存的成绩，请先在知识试炼中完成保存')
        for q in c.execute('SELECT id,source_refs FROM assessment_questions WHERE assessment_id=?',(a['id'],)).fetchall():
            refs = array(q['source_refs'])
            safe = [r for r in refs if isinstance(r,str) and r in ids]
            # Only clear generated question fields on explicit opt-in.
            # Never erase personal answers, notes, progress or score values.
            if clear_quiz and (affected.intersection(safe) or (not safe and a['document_id']==doc)):
                c.execute("""UPDATE assessment_questions SET content='关联题目已清理',options='{}',
                          reference_answer='已清理',rubric='[]',feedback=NULL WHERE id=?""",(q['id'],))
            if refs != safe:
                c.execute('UPDATE assessment_questions SET source_refs=? WHERE id=?',(json.dumps(safe),q['id']))
    c.execute("""INSERT INTO material_deletions SELECT ?,?,?,?,coalesce(max(id),0) FROM messages""",
              (doc,operation,json.dumps(STEPS),now()))


def state(doc):
    row = one("""SELECT d.status,m.operation,m.pending FROM documents d LEFT JOIN material_deletions m
                 ON m.document_id=d.id WHERE d.id=?""", (doc,))
    if not row:
        raise ValueError('资料记录不存在，无法确认删除结果')
    row['remaining'] = [LABELS[x] for x in json.loads(row.pop('pending') or '[]')]
    return row


def start(doc, operation, retry, clear_quiz=False):
    if not re.fullmatch('[0-9a-f]{32}', doc) or not re.fullmatch('[0-9a-f]{32}', operation):
        raise ValueError('资料或操作编号无效')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT status,path FROM documents WHERE id=?',(doc,)).fetchone()
        if not row:
            raise ValueError('资料不存在，请先核对结果')
        job = c.execute('SELECT * FROM material_deletions WHERE document_id=?',(doc,)).fetchone()
        if job:
            if row['status'] != 'delete_failed' or not retry or operation != job['operation']:
                return None
            c.execute("UPDATE documents SET status='deleting',stage='继续清理' WHERE id=?", (doc,))
        else:
            if retry or row['status'] not in (*USABLE,'view_only','error'):
                raise ValueError('资料正在处理或状态已变化，请刷新后再操作')
            if c.execute("SELECT 1 FROM assessments WHERE status IN ('generating','grading')").fetchone():
                raise ValueError('有测评正在出题或评分，请完成后再删除')
            retire(c, doc, operation, clear_quiz)
        return row['path'], json.loads(job['pending']) if job else list(STEPS)


def safe_path(folder, name):
    base = DATA.resolve(strict=True)
    target = base / folder / name
    for part in (target.parent, target):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('清理路径异常')
    if target.resolve() != target:
        raise ValueError('清理路径异常')
    return target


def cleanup(client, doc, path, pending):
    try:
        for step in pending[:]:
            if step == 'vectors':
                for saved in client.list_collections():
                    name = saved if isinstance(saved, str) else saved.name
                    if name.startswith('learning-'):
                        index = client.get_collection(name, embedding_function=None)
                        index.delete(where={'document_id':doc})
                        if index.get(where={'document_id':doc},limit=1,include=[])['ids']:
                            raise RuntimeError('索引未清空')
            elif step == 'cache':
                folder = safe_path('jobs',doc)
                if folder.exists():
                    shutil.rmtree(folder)
                if folder.exists():
                    raise RuntimeError('缓存未清空')
            elif step == 'upload':
                suffix = Path(path).suffix.lower()
                target = safe_path('uploads',doc+suffix)
                if suffix not in ('.pdf','.pptx','.docx','.md','.txt','.png','.jpg','.jpeg') or Path(path).absolute()!=target:
                    raise ValueError('文件路径异常')
                target.unlink(missing_ok=True)
                if target.exists():
                    raise RuntimeError('文件未清除')
            else:
                raise ValueError('清理步骤异常')
            pending.remove(step)
            with db() as c:
                c.execute('UPDATE material_deletions SET pending=?,updated=? WHERE document_id=?',
                          (json.dumps(pending),now(),doc))
                if not pending:
                    c.execute("""UPDATE documents SET path='',sha=?,status='deleted',stage='已删除'
                                 WHERE id=?""", ('deleted:'+doc,doc))
    except Exception:
        with db() as c:
            c.execute("""UPDATE documents SET status='delete_failed',stage='清理未完成，已停止使用'
                         WHERE id=? AND status='deleting'""",(doc,))
    return state(doc)
