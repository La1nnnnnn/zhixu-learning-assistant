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
from backend.services.progress_service import get_summary,record_question
from backend.services.dialogue_policy import is_style_feedback,is_source_question,latest_learning_question,merge_fragments
from data_lock import acquire_service_lock
from vector_store import prepare_vectors,recovery_status,is_index_error,mark_index_error
from reranking import reranker
from retrieval_context import retrieve_dense,ContextBuilder

def create_app(start_worker=True):
    acquire_service_lock(DATA)
    initialize()
    from backend.models.database import initialize_learning_schema
    from backend.routes.assessment_routes import bp as assessment_bp
    from backend.routes.report_routes import bp as report_bp
    from backend.routes.progress_routes import bp as progress_bp
    from backend.routes.settings_routes import bp as settings_bp
    initialize_learning_schema()
    from backend.services.assessment_service import recover
    from backend.services.report_service import recover as recover_reports
    if start_worker:
        recover();recover_reports()
    app=Flask(__name__,static_folder=str(ROOT/'frontend'),static_url_path='/static')
    app.register_blueprint(assessment_bp);app.register_blueprint(report_bp);app.register_blueprint(progress_bp)
    app.register_blueprint(settings_bp)
    app.config['MAX_CONTENT_LENGTH']=100*1024*1024
    client=chromadb.PersistentClient(path=prepare_vectors(),settings=Settings(anonymized_telemetry=False))
    collection=client.get_or_create_collection('learning-'+hashlib.sha256(encoder.version().encode()).hexdigest()[:16],metadata={'hnsw:space':'cosine'},embedding_function=None)
    worker=Worker(collection);app.extensions['worker']=worker;app.extensions['collection']=collection
    chat_lock=threading.Lock()
    if start_worker:worker.start()
    @app.before_request
    def local_only():
        if request.host.split(':')[0] not in ['127.0.0.1','localhost']:return jsonify(error='仅允许本机访问'),403
        if request.method not in ['GET','HEAD','OPTIONS']:
            origin=request.headers.get('Origin')
            if origin and origin not in [f'http://127.0.0.1:{PORT}',f'http://localhost:{PORT}']:return jsonify(error='请求来源不允许'),403
    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response
    @app.errorhandler(Exception)
    def error(e):
        if isinstance(e,HTTPException):return jsonify(error='文件超过100MB限制' if e.code==413 else e.description),e.code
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
        if not row:raise NotFound(description='资料不存在或已删除')
        return row
    def retrieve(q,scope='all',doc_id=None,use_rerank=None,diagnostics=None):
        if scope not in ['all','document','general']:raise ValueError('资料范围无效')
        if not q.strip():raise ValueError('问题不能为空')
        if scope=='general':return []
        rows=allrows("SELECT * FROM documents WHERE status IN ('ready','partial') AND model_version=?",(encoder.version(),))
        available={r['id']:r for r in rows}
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
    def index():return send_from_directory(ROOT/'frontend','index.html')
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
    @app.get('/api/documents')
    def documents():return jsonify(documents=[document(r) for r in allrows('SELECT * FROM documents ORDER BY created_at DESC')])
    @app.post('/api/documents/upload')
    def upload():
        file=request.files.get('file')
        if not file or not file.filename:raise ValueError('请选择文件')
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
            if previous:path.unlink();return jsonify(duplicate=True,document=document(previous)),200
            with db() as c:c.execute('INSERT INTO documents(id,name,path,sha,size,status,stage,created_at) VALUES(?,?,?,?,?,?,?,?)',(id,name,str(path),digest,path.stat().st_size,'queued','等待处理',now()))
        except zipfile.BadZipFile:
            path.unlink(missing_ok=True)
            raise ValueError('文档格式无效或已损坏，请确认文件后重新上传') from None
        except Exception:
            path.unlink(missing_ok=True);raise
        return jsonify(document=document(one('SELECT * FROM documents WHERE id=?',(id,)))),202
    @app.get('/api/documents/<id>')
    def detail(id):return jsonify(document=document(require_doc(id)))
    @app.get('/api/documents/<id>/section')
    def section(id):
        row=require_doc(id)
        if row['status'] not in ['ready','partial']:raise ValueError('资料正在处理，请完成后重新检索')
        location=request.args.get('location','')
        if not location or len(location)>500:raise ValueError('请指定有效的原文位置')
        result=ContextBuilder({id:row}).section(id,location)
        text=result['text'];limit=200000
        return jsonify(section={'text':text[:limit],'location':result['location'],'title':result['heading_path'],'total_chars':len(text),'truncated':len(text)>limit})
    @app.post('/api/documents/<id>/reparse')
    def reparse(id):
        row=require_doc(id)
        if row['status'] in ['queued','parsing','embedding','indexing']:return jsonify(document=document(row)),202
        update_doc(id,status='queued',stage='等待重新处理',error=None)
        return jsonify(document=document(require_doc(id))),202
    @app.delete('/api/documents/<id>')
    def delete(id):
        row=require_doc(id)
        if row['status'] in ['queued','parsing','embedding','indexing']:return jsonify(error='资料处理中，请处理结束后再删除'),409
        update_doc(id,status='deleting',stage='清理索引')
        try:
            # A document may have been indexed by previous model versions as well.
            for saved in client.list_collections():
                name=saved if isinstance(saved,str) else saved.name
                if name.startswith('learning-'):client.get_collection(name,embedding_function=None).delete(where={'document_id':id})
            Path(row['path']).unlink(missing_ok=True)
            job=(DATA/'jobs'/id).resolve()
            if job.parent!=(DATA/'jobs').resolve():raise ValueError('Invalid job cleanup path')
            if job.exists():shutil.rmtree(job)
            with db() as c:c.execute('DELETE FROM documents WHERE id=?',(id,))
        except Exception:
            update_doc(id,status='error',stage='删除未完成',error='可重试删除以完成清理');raise
        return jsonify(status='deleted')
    @app.post('/api/search')
    def search():
        p=body();q=str(p.get('query',''))[:5000]
        if 'rerank' in p and not isinstance(p['rerank'],bool):raise ValueError('重排序选项须为布尔值')
        ranking={}
        sources=retrieve(q,p.get('scope','all'),p.get('document_id'),p.get('rerank'),ranking)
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
            message['sources']=json.loads(message['sources'])
            for source in message['sources']:source['deleted']=not bool(one('SELECT id FROM documents WHERE id=?',(source['document_id'],)))
        return jsonify(conversation=conversation,messages=messages)
    @app.post('/api/conversations/<id>/messages')
    def chat(id):
        p=body();q=str(p.get('message','')).strip();reqid=str(p.get('request_id',''))
        scope=p.get('scope','all');docid=p.get('document_id')
        if not q or len(q)>5000 or not reqid or len(reqid)>100:raise ValueError('问题须为1—5000字，并附唯一请求编号')
        if not chat_lock.acquire(blocking=False):return jsonify(error='上一个回答仍在生成，请稍后重试'),409
        try:
            if not one('SELECT id FROM conversations WHERE id=?',(id,)):return jsonify(error='对话不存在'),404
            existing=one("SELECT * FROM messages WHERE conversation_id=? AND request_id=? AND role='assistant'",(id,reqid))
            user=one("SELECT * FROM messages WHERE conversation_id=? AND request_id=? AND role='user'",(id,reqid))
            if user and (user['content']!=q or user['scope']!=scope or user['document_id']!=docid):return jsonify(error='请求编号已用于其他内容'),409
            if existing:return jsonify(reply=existing['content'],sources=json.loads(existing['sources']))
            prior=allrows("SELECT role,content,scope,document_id,sources FROM messages WHERE conversation_id=? AND status='done' ORDER BY id DESC LIMIT 20",(id,))[::-1]
            # Only recent turns in the same document scope are supplied to the model.
            prior=[x for x in prior if x['scope']==scope and x['document_id']==docid]
            learning_question=latest_learning_question(prior)
            effective_question=q
            if is_source_question(q) and prior:
                previous=next((x for x in reversed(prior) if x['role']=='assistant'),None)
                sources=json.loads(previous['sources']) if previous else []
                effective_question='请解释上一轮回答的引用编号。以下来源是那一轮保留的原始映射，不是重新检索的结果。用户问题：'+q
            elif is_style_feedback(q) and learning_question:
                sources=retrieve(learning_question,scope,docid)
                effective_question='用户正在纠正表达方式，不是在询问来源编号。请直接重新回答这个学习问题：'+learning_question+'\n用户表达偏好：'+q+'\n正文不要列 S 编号，不要解释编号，不重复道歉。'
            else:
                followup=bool(re.search(r'^(那|它|这个|上述|刚才|为什么|继续|举个)',q))
                sources=retrieve((learning_question[-100:]+'\n'+q) if followup and learning_question else q,scope,docid)
            with db() as c:
                if not user:c.execute('INSERT INTO messages(conversation_id,request_id,role,content,scope,document_id,status,created_at) VALUES(?,?,?,?,?,?,?,?)',(id,reqid,'user',q,scope,docid,'pending',now()))
                else:c.execute("UPDATE messages SET status='pending' WHERE id=?",(user['id'],))
                c.execute("UPDATE conversations SET title=? WHERE id=? AND title='新的学习对话' AND title_is_custom=0",(q[:30],id))
                record_question(c,id,reqid,scope,docid,sources,user['created_at'] if user else now())
            try:
                reply=answer(effective_question,sources,[{'role':x['role'],'content':re.sub(r'\[S\d+\]','',x['content']) if x['role']=='assistant' else x['content']} for x in prior[-10:]],scope)
                if set(re.findall(r'\[(S\d+)\]',reply))-{s['source_id'] for s in sources}:raise ValueError('回答包含不存在的引用编号，请重试')
            except Exception:
                with db() as c:c.execute("UPDATE messages SET status='error' WHERE conversation_id=? AND request_id=? AND role='user'",(id,reqid))
                raise
            with db() as c:
                c.execute("UPDATE messages SET status='done' WHERE conversation_id=? AND request_id=? AND role='user'",(id,reqid))
                c.execute('INSERT INTO messages(conversation_id,request_id,role,content,sources,scope,document_id,created_at) VALUES(?,?,?,?,?,?,?,?)',(id,reqid,'assistant',reply,json.dumps(sources,ensure_ascii=False),scope,docid,now()))
            return jsonify(reply=reply,sources=sources)
        finally:chat_lock.release()
    @app.get('/api/progress/stats')
    def stats():
        doc=request.args.get('document_id')
        if doc and not one('SELECT id FROM documents WHERE id=?',(doc,)):return jsonify(error='文档不存在'),404
        return jsonify(get_summary(doc))
    return app

if __name__=='__main__':create_app().run(host='127.0.0.1',port=PORT,debug=False,threaded=True)
