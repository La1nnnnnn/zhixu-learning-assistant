"""Server authority for a bounded, revision-specific reading scope."""
import json
from pathlib import Path
from storage import allrows

MAX_FILES=10
IMAGE={'.png','.jpg','.jpeg'}
DOCUMENT={'.pdf','.pptx','.docx','.md','.txt'}

def check_batch(files):
    if not files:raise ValueError('请选择文件')
    if len(files)>MAX_FILES:raise ValueError('每批最多上传 10 份资料，请分批上传')
def check_files(files):
    check_batch(files)
    for file in files:
        ext=Path(file.filename or '').suffix.lower()
        if ext not in IMAGE|DOCUMENT:raise ValueError('支持 PDF/PPTX/DOCX/MD/TXT/PNG/JPG，旧 PPT/DOC 请先转换')
        limit=20 if ext in IMAGE else 100
        file.stream.seek(0,2)
        size=file.stream.tell()
        file.stream.seek(0)
        if not size:raise ValueError('不能上传空文件')
        if size>limit*1024*1024:raise ValueError(('图片' if ext in IMAGE else '文档')+f'单份最多 {limit} MB，请调整后重新上传')

def ids(payload,quiz=False):
    mode='quiz' if quiz else payload.get('scope','all')
    doc=payload.get('document_id')
    many=payload.get('document_ids')
    if mode not in ('all','document','general','selected','quiz'):raise ValueError('请重新选择资料范围')
    if mode=='quiz' and not quiz:raise ValueError('提问范围无效')
    if mode not in ('document','quiz') and doc is not None:raise ValueError('提问范围不一致')
    if mode!='selected' and mode!='quiz' and many is not None:raise ValueError('提问范围不一致')
    if mode in ('general','all'):return []
    values=many if many is not None else [doc]
    if (not isinstance(values,list) or not values or any(not isinstance(v,str) or not v for v in values)
            or len(set(values))!=len(values) or (quiz and doc!=values[0])):
        raise ValueError('请选择不重复的可用资料')
    if len(values)>MAX_FILES:raise ValueError('每次最多选择 10 份资料，请调整范围')
    return values

def check(rows,payload):
    if not rows:raise ValueError('当前范围没有可用资料，请重新选择')
    if len(rows)>MAX_FILES:raise ValueError('每次最多选择 10 份资料，请改用多选')
    versions={r['id']:r.get('reading_version','') for r in rows}
    if 'selection_versions' in payload and payload['selection_versions']!=versions:
        raise ValueError('资料或读取范围已变化，请刷新后重新选择')
    required={r['id']:versions[r['id']] for r in rows if r.get('status')=='partial'}
    if payload.get('read_ack',{})!=required or any(not v for v in required.values()):
        raise ValueError('部分资料读取不完整，请先核对已读与缺失范围并确认')
    return rows

def resolve(payload,quiz=False):
    chosen=ids(payload,quiz)
    if not quiz and payload.get('scope')=='general':return []
    sql="""SELECT id,name,sha,status,model_version,reading_version FROM documents
           WHERE status IN ('ready','partial')"""
    if chosen:
        lookup={r['id']:r for r in allrows(sql+' AND id IN ('+','.join('?' for _ in chosen)+')',chosen)}
        if len(lookup)!=len(chosen):raise ValueError('所选资料不可用或已删除，请重新选择')
        rows=[lookup[k] for k in chosen]
    else:
        rows=allrows(sql+' ORDER BY id LIMIT 11')
    return check(rows,payload)

def stamp(rows):
    return json.dumps({r['id']:r['reading_version'] for r in rows},sort_keys=True,separators=(',',':'))

def label(rows):
    return '、'.join('「'+r['name']+'」'+('（仅已读部分）' if r.get('status')=='partial' else '') for r in rows)

def initialize(c):
    for table,column in [('documents','reading_version'),('messages','selection_key'),('assessments','selection_key')]:
        if column not in {r[1] for r in c.execute('PRAGMA table_info('+table+')')}:
            c.execute('ALTER TABLE '+table+' ADD COLUMN '+column+' TEXT')
    c.execute("UPDATE documents SET reading_version=lower(hex(randomblob(16))) WHERE reading_version IS NULL")
    c.executescript("""
      CREATE TRIGGER IF NOT EXISTS reading_start AFTER INSERT ON documents WHEN new.reading_version IS NULL
      BEGIN UPDATE documents SET reading_version=lower(hex(randomblob(16))) WHERE id=new.id; END;
      CREATE TRIGGER IF NOT EXISTS reading_changed AFTER UPDATE OF status,parse_report,model_version ON documents
      WHEN new.status!=old.status OR new.parse_report IS NOT old.parse_report OR new.model_version IS NOT old.model_version
      BEGIN UPDATE documents SET reading_version=lower(hex(randomblob(16))) WHERE id=new.id; END;
    """)
