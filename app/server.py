import sys,os
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'runtime'))
os.environ.setdefault('ANONYMIZED_TELEMETRY','False')
os.environ.setdefault('HF_HUB_OFFLINE','1');os.environ.setdefault('TRANSFORMERS_OFFLINE','1')
import hashlib,json,re,shutil,threading,uuid,zipfile
import chromadb
from chromadb.config import Settings
from flask import Flask,request,jsonify,send_from_directory
from werkzeug.exceptions import HTTPException,NotFound
from config import DATA,PORT,API_KEY,MODEL_NAME,get_llm_config
from storage import initialize,db,allrows,one,now,document,update_doc
from embedding import encoder
from ingestion import Worker
from llm import answer
from backend.services import materials,online_policy,material_log,selection
from backend.services.progress_service import get_summary,record_question
from backend.services.dialogue_policy import is_style_feedback,is_source_question,latest_learning_question,merge_fragments
from data_lock import acquire_service_lock
from vector_store import prepare_vectors,recovery_status,is_index_error,mark_index_error
from reranking import reranker
from retrieval_context import retrieve_dense,ContextBuilder

def create_app(start_worker=True, *, portable_root=None):
    if portable_root is not None and (portable_root != Path.cwd() or DATA != portable_root/'userdata/library'):
        raise ValueError('Unexpected portable data directory')
    acquire_service_lock(DATA)
    initialize()
    from backend.models.database import initialize_learning_schema
    from backend.routes.assessment_routes import bp as assessment_bp
    from backend.routes.report_routes import bp as report_bp
    from backend.routes.progress_routes import bp as progress_bp
    from backend.routes.settings_routes import bp as settings_bp
    initialize_learning_schema()
    materials.initialize()
    from backend.routes.material_log_routes import bp as material_log_bp
    with db() as c:
        material_log.initialize(c)
        c.execute("UPDATE material_logs SET status='error' WHERE status='generating'")
    from backend.services.assessment_service import recover
    from backend.services.report_service import recover as recover_reports
    if start_worker:
        recover();recover_reports()
    app=Flask(__name__,static_folder=str(ROOT/'frontend'),static_url_path='/static')
    app.register_blueprint(assessment_bp);app.register_blueprint(report_bp);app.register_blueprint(progress_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(material_log_bp)
    from backend.routes.export_routes import bp as export_bp
    app.register_blueprint(export_bp)
    app.config['MAX_CONTENT_LENGTH']=100*1024*1024
    client=chromadb.PersistentClient(path=prepare_vectors(),settings=Settings(anonymized_telemetry=False))
    collection=client.get_or_create_collection('learning-'+hashlib.sha256(encoder.version().encode()).hexdigest()[:16],metadata={'hnsw:space':'cosine'},embedding_function=None)
    worker=Worker(collection);app.extensions['worker']=worker;app.extensions['collection']=collection
    chat_lock=threading.Lock()
    page_token=uuid.uuid4().hex
    from backend.services.diagnostics import Diagnostics,VERSION as report_version
    diagnostic=Diagnostics()
    app.extensions['diagnostics']=diagnostic
    approvals=online_policy.Approvals()
    app.extensions['approvals']=approvals
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS library_identity(id TEXT PRIMARY KEY)")
        identity=c.execute("SELECT id FROM library_identity LIMIT 1").fetchone()
        if not identity:
            c.execute("INSERT INTO library_identity VALUES(?)",(uuid.uuid4().hex,))
            identity=c.execute("SELECT id FROM library_identity").fetchone()
        c.execute("UPDATE messages SET status='unknown' WHERE role='user' AND status='pending'")
    library_key=online_policy.digest([str(DATA.resolve()).casefold(),identity[0]])[:24]

    # Deletion cannot race a chat, a scope read or the start of a quiz.
    # Background quiz workers hold a persisted generating/grading state.
    from flask import g
    lifecycle=threading.Lock()
    readers=0
    @app.teardown_request
    def finish_read(error):
        nonlocal readers
        if g.pop('using_materials',False):
            with lifecycle:readers-=1
    if start_worker:worker.start()
    @app.before_request
    def local_only():
        if request.host.split(':')[0] not in ['127.0.0.1','localhost']:return jsonify(error='仅允许本机访问'),403
        if request.path.startswith('/api/') and request.endpoint!='health':
            if request.headers.get('X-Zhixu-Page')!=page_token or request.headers.get('Sec-Fetch-Site')=='cross-site':
                return jsonify(error='页面与当前服务不匹配。请保留未保存输入，刷新并核对资料库。'),403
        if request.endpoint=='upload':
            # Only this endpoint needs multipart overhead plus up to ten files.
            request.max_content_length=(selection.MAX_FILES*100+1)*1024*1024
        if request.method not in ['GET','HEAD','OPTIONS']:
            origin=request.headers.get('Origin')
            if origin and origin not in [f'http://127.0.0.1:{PORT}',f'http://localhost:{PORT}']:return jsonify(error='请求来源不允许'),403
        nonlocal readers
        if request.path=='/api/settings/llm' and request.method=='PUT':
            if chat_lock.locked() or one("SELECT 1 FROM assessments WHERE status IN ('generating','grading')"):
                return jsonify(error='请在本次联网任务结束后再修改设置'),409
        # Polling lists and counters must not contend with deletion. Keep
        # source reads, reparse, retrieval and model calls protected.
        polling=request.method=='GET' and request.endpoint in ('documents','stats','health')
        if request.path.startswith('/api/') and not polling and request.endpoint not in ('delete','deletion_state'):
            with lifecycle:
                readers+=1
                g.using_materials=True
    @app.after_request
    def headers(response):
        if request.path=='/' or request.path.startswith('/api/'):response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response
    @app.errorhandler(Exception)
    def error(e):
        if isinstance(e,HTTPException):return jsonify(error='文档每份最多 100 MB，图片每份最多 20 MB，每批最多 10 份' if e.code==413 else e.description),e.code
        if isinstance(e,ValueError):return jsonify(error=str(e)),400
        if mark_index_error(e):
            app.logger.error('Local vector index is unreadable; retained originals and requested recovery')
            return jsonify(error='本地向量索引异常，原文件仍保留。请重新启动知序，程序会自动重建索引'),503
        app.logger.error('Local request failed: %s',type(e).__name__)
        return jsonify(error='本地处理失败，请检查配置或重试'),500
    def body():
        value=request.get_json(silent=True)
        if value is None:return {}
        if not isinstance(value,dict):raise ValueError('请求须为JSON对象')
        return value
    def require_doc(id):
        row=one('SELECT * FROM documents WHERE id=?',(id,))
        if not row or row["status"] in materials.REMOVED:raise NotFound(description='资料不存在或已删除')
        return row
    def retrieve(q,scope='all',doc_id=None,use_rerank=None,diagnostics=None,chosen=None):
        if scope not in ['all','document','general','selected']:raise ValueError('资料范围无效')
        if not q.strip():raise ValueError('问题不能为空')
        if scope=='general':return []
        rows=allrows("SELECT * FROM documents WHERE status IN ('ready','partial') AND model_version=?",(encoder.version(),))
        available={r['id']:r for r in rows}
        if chosen is not None:
            if not chosen or not set(chosen)<=set(available):raise ValueError('所选资料已变化，请重新确认')
            available={key:available[key] for key in chosen}
        if scope=='document':
            if not doc_id or doc_id not in available:raise ValueError('请选择已经完成索引的资料')
            available={doc_id:available[doc_id]}
        if not available:raise ValueError('没有可用资料，请先上传并等待索引完成')
        if not collection.count():return []
        where={'document_id':doc_id} if scope=='document' else {'document_id':{'$in':list(available)}}
        result,ranking=retrieve_dense(collection,encoder,reranker,q,available,where,use_rerank)
        if diagnostics is not None:diagnostics.update(ranking)
        return result
    app.extensions['retrieve']=retrieve
    @app.get('/')
    def index():
        page=(ROOT/'frontend/index.html').read_text('utf8')
        return page.replace('__ZX_PAGE__',page_token).replace('__ZX_LIBRARY__',library_key).replace('__ZX_REPORT_VERSION__',report_version)
    @app.post('/api/online/preview')
    def preview():
        data=body()
        return jsonify(approvals.preview(data.get('path'),data.get('payload')))
    @app.post('/api/online/cancel')
    def cancel():
        ticket=str(body().get('ticket'))
        material_log.cancel(ticket,approvals.cancel(ticket))
        return jsonify(cancelled=True)
    @app.get('/api/health')
    def health():
        key=get_llm_config()['api_key']
        instance_id=hashlib.sha256((str(ROOT.resolve()).casefold()+'\n'+str(DATA.resolve()).casefold()).encode()).hexdigest()[:16]
        recovery=recovery_status();index_status='recovering' if recovery and recovery['pending'] else 'ready'
        try:collection.count()
        except Exception as error:
            if not is_index_error(error):raise
            mark_index_error(error);index_status='broken'
        return jsonify(application='zhixu',instance_id=instance_id,status='healthy',model=MODEL_NAME,model_ready=encoder.ready(),llm_configured=bool(key and not key.startswith('sk-your')),worker_ready=bool(worker.thread and worker.thread.is_alive()),index_status=index_status,index_recovery=recovery,retrieval=reranker.status())
    @app.get('/api/local-check/<section>')
    def local_status(section):
        from local_check import LABELS,check,system_network
        if section not in LABELS:return jsonify(error='未知检查项目'),404
        def configured():
            from config import get_public_llm_config
            state=get_public_llm_config()
            return state['configured'] and not state['configuration_error']
        def probe(chunk,owner,version):
            if not encoder.ready() or version!=encoder.version() or (DATA/'index-repair-requested.json').exists():
                return False
            sample=collection.get(ids=[chunk],include=['embeddings'])
            if not sample['ids']:return False
            result=collection.query(query_embeddings=[sample['embeddings'][0].tolist()],n_results=1,
                where={'document_id':owner},include=['distances'])
            return bool(result['ids'][0])
        item=check(section,DATA,config=configured,index=probe,
            network=system_network() if section=='network' else None,
            worker=bool(worker.thread and worker.thread.is_alive()))
        item['optional']=diagnostic.observe(request.headers.get('X-Check-Run'),item)
        return jsonify(item)

    @app.post('/api/diagnostics')
    def diagnostic_action():
        if request.content_length is None or request.content_length>8192:
            return jsonify(error='请重新核对脱敏摘要。'),400
        try:
            return jsonify(diagnostic.action(request.get_json(silent=True)))
        except Exception:
            return jsonify(error='本次授权或检查记录无效，请先重新检查。'),400

    @app.get('/api/documents/<id>/citations/<chunk>')
    def current_citation(id,chunk):
        # Only the current, readable version may be opened. Never echo a stale snapshot.
        doc=one("SELECT * FROM documents WHERE id=?",(id,))
        if not doc or doc['status'] in materials.REMOVED:
            return jsonify(error='原资料已删除，无法查看原文。'),410
        if doc['status'] not in materials.USABLE:
            return jsonify(error='原文位置无法核实。'),404
        part=one("SELECT id,document_id,location,text,kind FROM chunks WHERE document_id=? AND id=?",(id,chunk))
        if not part:return jsonify(error='原文位置无法核实。'),404
        if request.args.get('quiz')=='1':
            return jsonify(filename=doc['name'],text=part['text'],location=part['location'])
        item=ContextBuilder({id:doc}).source(dict(id=chunk,metadata=part,text=part['text'],distance=0))
        return jsonify(filename=doc['name'],text=item['text'],location=item['location'],
                       context_location=item.get('context_location'),section_title=item.get('section_title'))

    @app.get('/api/documents/<id>/reading')
    def read_chunk(id):
        from local_check import reader
        position=request.args.get('position',0,type=int)
        with reader(DATA) as c:
            source=c.execute("SELECT status FROM documents WHERE id=? AND status IN ('ready','partial')",(id,)).fetchone()
            if not source or position<0:raise ValueError('资料不可查，请重新选择')
            total=c.execute('SELECT count(*) FROM chunks WHERE document_id=?',(id,)).fetchone()[0]
            row=c.execute("""SELECT location,text FROM chunks WHERE document_id=?
                          ORDER BY CAST(substr(id,instr(id,'-')+1) AS INTEGER) LIMIT 1 OFFSET ?""",(id,position)).fetchone()
            if not row:raise ValueError('暂无可查文字，请核对资料状态')
            return jsonify(location=row[0],text=row[1],total=total,partial=source[0]=='partial')

    @app.get('/api/documents')
    def documents():
        rows=allrows('SELECT * FROM documents ORDER BY created_at DESC')
        archived=[dict(id=r['id'],name=materials.ANON+' · '+r['id'][:6]) for r in rows if r['status'] in materials.REMOVED]
        return jsonify(documents=[document(r) for r in rows if r['status']!='deleted'],archived=archived)
    @app.post('/api/documents/upload')
    def upload():
        files=[file for _,file in request.files.items(multi=True)]
        selection.check_batch(files)
        if len(files)==1:
            selection.check_files(files)
            return store_upload(files[0])
        results=[]
        for file in files:
            try:
                selection.check_files([file])
                response,_=store_upload(file)
                results.append(response.get_json())
            except ValueError as error:results.append(dict(error=str(error)))
            except OSError:results.append(dict(error='读取或写入文件失败，请检查可用空间和权限'))
        return jsonify(results=results),202
    def store_upload(file):
        name=Path(file.filename.replace('\\','/')).name;ext=Path(name).suffix.lower()
        if ext not in ['.pdf','.pptx','.docx','.md','.txt','.png','.jpg','.jpeg']:raise ValueError('支持 PDF/PPTX/DOCX/MD/TXT/PNG/JPG；旧 PPT/DOC 请先转换')
        id=uuid.uuid4().hex;path=DATA/'uploads'/(id+ext);file.save(path)
        try:
            if not path.stat().st_size:raise ValueError('不能上传空文件')
            if ext in ['.pptx','.docx']:
                with zipfile.ZipFile(path) as z:
                    if len(z.infolist())>6000 or sum(i.file_size for i in z.infolist())>600*1024*1024:raise ValueError('文档解压后内容过大，请拆分上传')
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            previous=one('SELECT * FROM documents WHERE sha=?',(digest,))
            if previous and previous['status'] in materials.REMOVED:
                raise ValueError('相同资料尚未清理完成，请先核对删除结果')
            if previous:path.unlink();return jsonify(duplicate=True,document=document(previous)),200
            stored_path = path.relative_to(portable_root) if portable_root is not None else path
            with db() as c:c.execute('INSERT INTO documents(id,name,path,sha,size,status,stage,created_at) VALUES(?,?,?,?,?,?,?,?)',(id,name,str(stored_path),digest,path.stat().st_size,'queued','等待处理',now()))
        except zipfile.BadZipFile:
            path.unlink(missing_ok=True)
            raise ValueError('文档格式无效或已损坏，请确认文件后重新上传') from None
        except Exception:
            path.unlink(missing_ok=True);raise
        return jsonify(document=document(one('SELECT * FROM documents WHERE id=?',(id,)))),202
    @app.get('/api/documents/<id>')
    def detail(id):return jsonify(document=document(require_doc(id)))
    @app.get('/api/documents/<id>/preview')
    def preview_original(id):
        from flask import Response
        import io
        row=require_doc(id)
        if row['status']!='view_only':raise ValueError('此预览仅供无文字原件使用')
        path=Path(row['path'])
        ext=path.suffix.lower()
        if ext not in ('.pdf','.png','.jpg','.jpeg') or materials.safe_path('uploads',id+ext)!=path.absolute():
            raise ValueError('请导出原件后在本机查看')
        number=request.args.get('page',1,type=int)
        count=1
        if ext=='.pdf':
            import pymupdf
            with pymupdf.open(path) as doc:
                count=len(doc)
                if not 1<=number<=count:raise ValueError('页码无效')
                page=doc[number-1]
                scale=min(2,1600/max(page.rect.width,page.rect.height,1))
                data=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale)).tobytes('png')
        else:
            from PIL import Image,ImageOps
            with Image.open(path) as image:
                image.thumbnail((1800,1800))
                stream=io.BytesIO()
                ImageOps.exif_transpose(image).convert('RGB').save(stream,format='PNG')
                data=stream.getvalue()
        return Response(data,mimetype='image/png',headers={'X-Page-Count':str(count)})
    @app.post('/api/documents/<id>/section')
    @app.get('/api/documents/<id>/section')
    def section(id):
        row=require_doc(id)
        if row['status'] not in ['ready','partial']:raise ValueError('资料正在处理，请完成后重新检索')
        location=request.args.get('location','')
        if not location or len(location)>500:raise ValueError('请指定有效的原文位置')
        op=material_log.validate_id(body().get('request_id')) if request.method=='POST' else None
        try:result=ContextBuilder({id:row}).section(id,location)
        except Exception:
            if op:
                with db() as c:material_log.record(c,id,'source','source:'+id+':'+op,'failed')
            raise
        text=result['text'];limit=200000
        if request.method=='POST' and text.strip():
            operation=body().get('request_id')
            if not isinstance(operation,str) or not re.fullmatch('[0-9a-f]{32}',operation):raise ValueError('核对编号无效')
            with db() as c:
                c.execute('INSERT OR IGNORE INTO study_sessions VALUES(?,?,?,?,?)',
                          (uuid.uuid4().hex,id,'source_check','source:'+id+':'+operation,now()))
        return jsonify(section={'text':text[:limit],'location':result['location'],'title':result['heading_path'],'total_chars':len(text),'truncated':len(text)>limit})
    @app.post('/api/documents/<id>/reparse')
    def reparse(id):
        row=require_doc(id)
        if row['status'] in ['queued','parsing','embedding','indexing']:return jsonify(document=document(row)),202
        update_doc(id,status='queued',stage='等待重新处理',error=None)
        return jsonify(document=document(require_doc(id))),202
    @app.get('/api/documents/<id>/deletion')
    def deletion_state(id):
        return jsonify(materials.state(id))
    @app.delete('/api/documents/<id>')
    def delete(id):
        data=body()
        if data.get('confirm') is not True:raise ValueError('请先确认删除影响')
        with lifecycle:
            if readers:return jsonify(error='资料正在使用，请稍后再确认删除'),409
            task=materials.start(id,str(data.get('operation','')),data.get('retry') is True,data.get('clear_quiz') is True)
        if not task:return jsonify(materials.state(id))
        return jsonify(materials.cleanup(client,id,*task))
    @app.post('/api/search')
    def search():
        p=body();q=str(p.get('query',''))[:5000]
        if 'rerank' in p and not isinstance(p['rerank'],bool):raise ValueError('重排序选项须为布尔值')
        ranking={}
        request_id=p.get('request_id',uuid.uuid4().hex)
        if not isinstance(request_id,str) or not 1<=len(request_id)<=100:raise ValueError('请核对检索编号')
        chosen=selection.resolve(p)
        sources=retrieve(q,p.get('scope','all'),p.get('document_id'),p.get('rerank'),ranking,[r['id'] for r in chosen])
        if sources:
            with db() as c:material_log.search(c,sources,request_id)
        return jsonify(sources=sources,retrieval=ranking,notice='检索相关性不等于资料足以回答，请核对原文')
    @app.get('/api/conversations')
    def conversations():return jsonify(conversations=allrows('''SELECT c.*,
      (SELECT count(*) FROM messages m WHERE m.conversation_id=c.id) AS message_count
      FROM conversations c ORDER BY c.created_at DESC,c.id DESC'''))
    @app.post('/api/conversations')
    def create_conversation():
        id=uuid.uuid4().hex
        with db() as c:c.execute('INSERT INTO conversations(id,title,created_at) VALUES(?,?,?)',(id,'新的学习对话',now()))
        return jsonify(id=id),201
    @app.put('/api/conversations/<id>/title')
    def rename_conversation(id):
        p=request.get_json(silent=True)
        if not isinstance(p,dict) or not isinstance(p.get('title'),str):raise ValueError('标题须为1至80字的单行文字')
        title=p['title'].strip()
        if not title or len(title)>80 or any(ord(char)<32 or ord(char)==127 for char in title):raise ValueError('标题须为1至80字的单行文字')
        if not chat_lock.acquire(blocking=False):return jsonify(error='回答正在生成，请完成后再修改或删除对话'),409
        try:
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                if not c.execute('SELECT id FROM conversations WHERE id=?',(id,)).fetchone():return jsonify(error='对话不存在'),404
                c.execute('UPDATE conversations SET title=?,title_is_custom=1 WHERE id=?',(title,id))
            return jsonify(status='renamed',conversation={'id':id,'title':title})
        finally:chat_lock.release()
    @app.delete('/api/conversations/<id>')
    def delete_conversation(id):
        if not chat_lock.acquire(blocking=False):return jsonify(error='回答正在生成，请完成后再修改或删除对话'),409
        try:
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                if not c.execute('SELECT id FROM conversations WHERE id=?',(id,)).fetchone():return jsonify(error='对话不存在'),404
                count=c.execute('SELECT count(*) FROM messages WHERE conversation_id=?',(id,)).fetchone()[0]
                # Match the actual message/event pair, not a LIKE prefix containing IDs.
                c.execute('''DELETE FROM study_sessions WHERE event_type='question' AND EXISTS(
                  SELECT 1 FROM messages m WHERE m.conversation_id=? AND m.role='user'
                  AND study_sessions.request_id='question:'||m.conversation_id||':'||m.request_id||':'||study_sessions.document_id)''',(id,))
                c.execute('DELETE FROM conversations WHERE id=?',(id,))
            return jsonify(status='deleted',conversation_id=id,deleted_messages=count)
        finally:chat_lock.release()
    @app.get('/api/conversations/<id>')
    def history(id):
        conversation=one('SELECT * FROM conversations WHERE id=?',(id,))
        if not conversation:return jsonify(error='对话不存在'),404
        messages=allrows('SELECT * FROM messages WHERE conversation_id=? ORDER BY id',(id,))
        for message in messages:
            message['sources']=materials.visible_sources(message['sources'],message['scope'],message['document_id'],selected=json.loads(message.get('selection_key') or '{}'))
        return jsonify(conversation=conversation,messages=messages)
    @app.post('/api/conversations/<id>/messages')
    def chat(id):
        p=body();q=str(p.get('message','')).strip();reqid=str(p.get('request_id',''))
        scope=p.get('scope','all');docid=p.get('document_id')
        if not q or len(q)>5000 or not reqid or len(reqid)>100:raise ValueError('问题须为1—5000字，并附唯一请求编号')
        requested_ids=selection.ids(p)
        if not chat_lock.acquire(blocking=False):return jsonify(error='上一个回答仍在生成，请稍后重试'),409
        try:
            create=not one('SELECT id FROM conversations WHERE id=?',(id,))
            if create and (p.get('new_chat') is not True or not re.fullmatch('[a-f0-9]{32}',id)):
                return jsonify(error='对话不存在'),404
            existing=one("SELECT * FROM messages WHERE conversation_id=? AND request_id=? AND role='assistant'",(id,reqid))
            user=one("SELECT * FROM messages WHERE conversation_id=? AND request_id=? AND role='user'",(id,reqid))
            if user and (user['content']!=q or user['scope']!=scope or user['document_id']!=docid or (scope=='selected' and set(requested_ids)!=set(json.loads(user['selection_key'] or '{}')))):return jsonify(error='请求编号已用于其他内容'),409
            if existing:return jsonify(reply=existing['content'],sources=materials.visible_sources(existing['sources'],scope,docid,selected=requested_ids),costs=online_policy.COSTS)
            if user:return jsonify(error=online_policy.UNKNOWN),409
            prior=allrows("SELECT id,request_id,role,content,scope,document_id,sources,selection_key FROM messages WHERE conversation_id=? AND status='done' ORDER BY id DESC LIMIT 20",(id,))[::-1]
            # Only recent turns in the same document scope are supplied to the model.
            prior=[x for x in prior if x['scope']==scope and x['document_id']==docid]
            # A question about a removed source may still need a local tombstone.
            previous=next((x for x in reversed(prior) if x['role']=='assistant'),None)
            if scope=='document' and previous and (is_source_question(q) or re.search(r'(?i)\bS\d+\b',q)):
                stale=materials.visible_sources(previous['sources'],scope,docid)
                if any(x.get('reason')=='removed' for x in stale):
                    return jsonify(reply='原件已删除。请重新选择可用资料后提问。',sources=[x for x in stale if x.get('deleted')])
            if scope=='all' and previous and any(x.get('deleted') for x in materials.visible_sources(previous['sources'])):
                return jsonify(reply='上轮资料范围已变化。请重新选择可用资料或新建对话。',sources=[])
            selected=selection.resolve(p)
            keys=[x['id'] for x in selected]
            scope_key=selection.stamp(selected)
            cutoff=one('SELECT coalesce(max(history_end),0) AS n FROM material_deletions')['n']
            prior=materials.checked_history(prior,scope,docid,selected,scope_key,cutoff)
            previous=prior[-1] if prior else None
            learning_question=latest_learning_question(prior)
            effective_question=q
            if is_source_question(q) or re.search(r'(?i)(?<![a-z0-9])S\d+(?![a-z0-9])',q):
                mapped=materials.visible_sources(previous['sources'],scope,docid,selected=keys) if previous else []
                requested=set(re.findall(r'(?i)S\d+',q.upper()))
                sources=[s for s in mapped if not requested or s['source_id'] in requested]
                if any(s.get('deleted') for s in sources) or requested-{s['source_id'] for s in sources} or not sources:
                    removed=any(s.get('reason')=='removed' for s in sources)
                    return jsonify(reply=('原件已删除。' if removed else '无法核对引用。')+'请重新选择可用资料后提问。',sources=[s for s in sources if s.get('deleted')])
                if any(s.get('deleted') for s in mapped):
                    return jsonify(reply='引用范围已变化，请先选择仍可用的单份资料并重新提问。',sources=[])
                effective_question='请解释上一轮回答的引用编号。以下来源是那一轮保留的原始映射，不是重新检索的结果。用户问题：'+q
            elif scope=='all' and previous and any(s.get('deleted') for s in materials.visible_sources(previous['sources'])):
                return jsonify(reply='上轮资料范围已变化。请重新选择单份资料，或新建对话后再向全部可用资料提问。',sources=[])
            elif is_style_feedback(q) and learning_question:
                sources=retrieve(learning_question,scope,docid,chosen=keys)
                effective_question='用户正在纠正表达方式，不是在询问来源编号。请直接重新回答这个学习问题：'+learning_question+'\n用户表达偏好：'+q+'\n正文不要列 S 编号，不要解释编号，不重复道歉。'
            else:
                followup=bool(re.search(r'^(那|它|这个|上述|刚才|为什么|继续|举个)',q))
                sources=retrieve((learning_question[-100:]+'\n'+q) if followup and learning_question else q,scope,docid,chosen=keys)
            if scope!='general' and not sources:
                return jsonify(reply='未找到可用的原文依据，请换一个问题或重新选择资料。',sources=[])
            checked=materials.visible_sources(json.dumps(sources),scope,docid,selected=keys)
            if any(s.get('deleted') for s in checked):raise ValueError('资料已不可用，请重新确认范围')
            approvals.consume('/conversations/'+id+'/messages',p)
            with db() as c:
                material_log.question(c,id,reqid,scope,docid,sources,'unknown')
                if create:c.execute('INSERT INTO conversations(id,title,created_at) VALUES(?,?,?)',(id,'新的学习对话',now()))
                c.execute('INSERT INTO messages(conversation_id,request_id,role,content,scope,document_id,status,created_at,selection_key) VALUES(?,?,?,?,?,?,?,?,?)',(id,reqid,'user',q,scope,docid,'pending',now(),scope_key))
                c.execute("UPDATE conversations SET title=? WHERE id=? AND title='新的学习对话' AND title_is_custom=0",(q[:30],id))
            try:
                reply=answer(effective_question,sources,[{'role':x['role'],'content':re.sub(r'\[S\d+\]','',x['content']) if x['role']=='assistant' else x['content']} for x in prior[-10:]],scope)
                if set(re.findall(r'\[(S\d+)\]',reply))-{s['source_id'] for s in sources}:raise ValueError('回答包含不存在的引用编号，请重试')
            except Exception as e:
                unknown=not isinstance(e,ValueError)
                with db() as c:
                    material_log.question(c,id,reqid,scope,docid,sources,'unknown' if unknown else 'failed')
                    c.execute("UPDATE messages SET status=? WHERE conversation_id=? AND request_id=? AND role='user'",('unknown' if unknown else 'error',id,reqid))
                if unknown:return jsonify(error=online_policy.UNKNOWN),409
                raise
            with db() as c:
                material_log.question(c,id,reqid,scope,docid,sources,'ok')
                record_question(c,id,reqid,scope,docid,sources,now())
                c.execute("UPDATE messages SET status='done' WHERE conversation_id=? AND request_id=? AND role='user'",(id,reqid))
                c.execute('INSERT INTO messages(conversation_id,request_id,role,content,sources,scope,document_id,created_at,selection_key) VALUES(?,?,?,?,?,?,?,?,?)',(id,reqid,'assistant',reply,json.dumps(sources,ensure_ascii=False),scope,docid,now(),scope_key))
            return jsonify(reply=reply,sources=sources,costs=online_policy.COSTS)
        finally:chat_lock.release()
    @app.get('/api/progress/stats')
    def stats():
        doc=request.args.get('document_id')
        if doc and not one('SELECT id FROM documents WHERE id=?',(doc,)):return jsonify(error='文档不存在'),404
        return jsonify(get_summary(doc))
    return app

if __name__=='__main__':create_app().run(host='127.0.0.1',port=PORT,debug=False,threaded=True)
