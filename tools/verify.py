"""Run the local RC2 exercise in two fresh data directories with no user data."""
from pathlib import Path
from http.client import HTTPConnection
import contextlib, hashlib, json, os, socket, sqlite3, subprocess, sys, time, uuid
BASE=Path(__file__).resolve().parents[1]
os.chdir(BASE)
PY=BASE/'_runtime/python.exe'
PORT=18746
HOST='127.0.0.1'
URL=f'http://{HOST}:{PORT}'
def sha(p):
    with p.open('rb') as stream: return hashlib.file_digest(stream,'sha256').hexdigest()
def require(value,why):
    if not value: raise RuntimeError(str(why))
PAGE_TOKEN=''
def page_token(port):
    import re
    conn=HTTPConnection(HOST,port,timeout=5)
    try:
        conn.request('GET','/')
        return re.search(r'name="zx-page" content="([a-f0-9]{32})"',conn.getresponse().read().decode()).group(1)
    finally:conn.close()

def http(path,body=None,method=None,binary=False,*,approve=False):
    if approve:
        ticket=http('/online/preview',dict(path=path,payload=body))['ticket']
        body=dict(body,approval=ticket)
    conn=HTTPConnection(HOST,PORT,timeout=1 if path=="/health" else 25)
    headers={'Origin':URL,'X-Zhixu-Page':PAGE_TOKEN}
    if binary:headers['Content-Type']='multipart/form-data; boundary=ZXFIX'
    elif body is not None:
        headers['Content-Type']='application/json'
        body=json.dumps(body).encode()
    try:
        conn.request(method or ('POST' if body is not None else 'GET'),'/api'+path,body,headers)
        r=conn.getresponse(); raw=r.read()
        require(200<=r.status<300,(path,r.status,raw[:320]))
        return json.loads(raw)
    finally:conn.close()
def wait_for(f,timeout=45):
    start=time.monotonic()
    while True:
        result=f()
        if result:return result
        if time.monotonic()-start>timeout:raise TimeoutError('No expected status: '+str(f))
        time.sleep(.25)
def task(path,prop,status):
    def poll():
        r=http(path)
        item=r[prop]
        require(item['status']!='error',item.get('error','failed'))
        return r if item['status']==status else None
    return wait_for(poll)
def check_paths(name):
    require(name.isascii() and name.replace('_','').isalnum() and len(name)<=50,name)
    p=BASE/'lab'/name
    require(p.resolve()==p and p.parent.resolve()==BASE/'lab',p)
    return p
@contextlib.contextmanager
def serve(name):
    global PAGE_TOKEN
    path=check_paths(name)
    expect=hashlib.sha256((str(BASE/'app').casefold()+'\n'+str(path).casefold()).encode()).hexdigest()[:16]
    with socket.socket() as s:s.bind((HOST,PORT))
    p=subprocess.Popen([PY,'-B','tools/offline.py',name,str(PORT)])
    try:
        def ready():
            require(p.poll() is None,'Startup exited')
            try:return http('/health')
            except OSError:return None
        health=wait_for(ready)
        require(health['instance_id']==expect and health['worker_ready'] and not health['llm_configured'],health)
        require(health['model_ready'] and health['retrieval']['available'],health)
        PAGE_TOKEN=page_token(PORT)
        yield health
    finally:
        PAGE_TOKEN=''
        if p.poll() is None:p.terminate()
        p.wait(timeout=15)
        with socket.socket() as s:s.bind((HOST,PORT))
def upload(title,text):
    raw=('--ZXFIX\r\nContent-Disposition: form-data; name="file"; filename="'+title+'.md"\r\nContent-Type: text/markdown\r\n\r\n'+text+'\r\n--ZXFIX--\r\n').encode()
    r=http('/documents/upload',raw,binary=True)
    require(not r.get('duplicate'),'Unexpected duplicate')
    doc=r['document']['id']
    task('/documents/'+doc,'document','ready')
    return doc
def search(doc,mark):
    q={'scope':'document','document_id':doc,'query':'怎样开展主动回忆和间隔复习？','rerank':True}
    for _ in range(2):
        r=http('/search',q)
        if r['retrieval']['used']:break
        time.sleep(1)
    require(r['retrieval']['used'],r['retrieval'])
    require(any(mark in x['text'] and x['document_id']==doc for x in r['sources']),r['sources'])
    return len(r['sources'])
def seed(tag):
    require(not http('/documents')['documents'],'Lab must be empty')
    mark='青禾练习' if tag=='a' else '远山练习'
    doc=upload('学习方法入门',f'# 学习方法入门 · {mark}\n\n## 主动回忆\n\n{mark}：合上资料，先独立尝试复述，再翻开原文核对遗漏。对照原文能够帮助定位遗漏。\n\n## 间隔复习\n\n{mark}：把练习分散到不同日期，通过间隔重复巩固记忆。')
    mark2='远山练习' if tag=='a' and os.getenv('ZX_DELETE_TEST')=='1' else mark
    other=upload('课堂笔记与复习计划',f'# 复习计划\n\n{mark2}的第二份独立资料。每次练习结束后，写下最难回忆的内容，再安排下一次回顾。')
    n=search(doc,mark)
    http('/progress/'+doc,{'notes':'【合成笔记】先回忆，再核对。'+mark},'PUT')
    chat=http('/conversations',{})['id']
    answer=http('/conversations/'+chat+'/messages',{'scope':'document','document_id':doc,'message':'怎样开展主动回忆和间隔复习？','request_id':uuid.uuid4().hex},approve=True)
    require(answer.get('sources'),'No history sources')
    quiz=http('/assessments',{'confirmed':True,'document_id':doc,'question_count':5,'request_id':uuid.uuid4().hex},approve=True)['assessment_id']
    path='/assessments/'+quiz
    qs=task(path,'assessment','ready')['questions']
    answers=[]
    for i,q in enumerate(qs):
        if q['question_type']=='short':continue
        correct=['合上资料尝试复述','分几天练习','正确','错误'][i]
        letter=next(k for k,v in q['options'].items() if v==correct)
        if tag=='b' or i==3:letter=next(k for k in q['options'] if k!=letter)
        answers.append({'question_id':q['id'],'user_answer':letter})
    saved=http(path+'/draft',{'answers':answers,'version':0})
    http(path+'/submit',{'answers':answers,'version':saved['version']})
    item=task(path,'assessment','completed')['assessment']
    require(item['score']==(75 if tag=='a' else 0) and item['skipped_count']==1,item)
    report=http('/reports/generate',{'period':'week','request_id':uuid.uuid4().hex})['report_id']
    task('/reports/'+report,'report','completed')
    return dict(mark=mark,doc=doc,other=other,chat=chat,quiz=quiz,report=report,score=item['score'],sources=n)
def snapshot(path,expected_quizzes=1):
    db=sqlite3.connect((path/'learning.db').as_uri()+'?mode=ro',uri=True)
    try:
        require(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','Integrity error')
        require(not db.execute('PRAGMA foreign_key_check').fetchall(),'Foreign key error')
        tables=['documents','chunks','conversations','messages','learning_progress','study_sessions','knowledge_points','assessments','assessment_questions','weekly_reports']
        tables+= [t for t in ('material_deletions','assessment_materials') if db.execute('SELECT 1 FROM sqlite_master WHERE type=? AND name=?',('table',t)).fetchone()]
        counts={}; hashes={}
        for tab in tables:
            values=db.execute('SELECT * FROM '+tab+' ORDER BY rowid').fetchall()
            counts[tab]=len(values)
            if tab!='documents':hashes[tab]=hashlib.sha256(json.dumps(values,ensure_ascii=False).encode()).hexdigest()
        docs=[]
        for docid,p,digest,status in db.execute('SELECT id,path,sha,status FROM documents ORDER BY id'):
            if status=='deleted':
                require(p=='' and digest=='deleted:'+docid and not list((path/'uploads').glob(docid+'.*')),'Unsafe deletion record')
                docs.append([docid,digest])
                continue
            require(Path(p).resolve().parent==(path/'uploads').resolve() and sha(Path(p))==digest,'Wrong file path or digest')
            docs.append([docid,digest])
        require(counts['documents']==2 and counts['assessments']==expected_quizzes and counts['weekly_reports']==1,counts)
        require(db.execute("SELECT COUNT(*) FROM learning_progress WHERE notes<>''").fetchone()[0]==1,'Note lost')
        return dict(counts=counts,hashes=hashes,documents=docs)
    finally:db.close()
def cli(*args,refuse=False):
    p=subprocess.run([PY,'-B','app/data_backup.py',*args],capture_output=True,timeout=90)
    msg=(p.stderr+p.stdout).decode('utf-8','replace')
    if refuse:require(p.returncode!=0 and 'already exists' in msg,msg)
    else:require(p.returncode==0,msg)
def verify():
    run='lab_'+time.strftime('%Y%m%d_%H%M%S')
    out=BASE/'validation'/run
    out.mkdir()
    r=dict(run=run,port=PORT,source='99adaea',online=False,fixtures={},models={},python=subprocess.check_output([PY,'-V']).decode().strip())
    for folder in (BASE/'models').iterdir():
        manifest=json.loads((folder/'manifest.json').read_text('utf-8-sig'))
        for f,meta in manifest['files'].items():
            require(sha(folder/f)==meta['sha256'],f)
        r['models'][folder.name]=len(manifest['files'])
    for tag in ('a','b'):
        name=run+'_'+tag
        restore=name+'_restored'
        original=check_paths(name);target=check_paths(restore)
        require(not original.exists() and not target.exists(),'Not a fresh sandbox')
        with serve(name) as health:
            f=seed(tag)
            f.update(instance=health['instance_id'],original=name,restored=restore)
            print('Seeded',name,f['score'],flush=True)
        before=snapshot(original)
        archive=out/(tag+'.zip')
        cli('backup','--data',original,'--output',archive)
        cli('verify','--archive',archive)
        cli('restore','--archive',archive,'--destination',target)
        cli('restore','--archive',archive,'--destination',target,refuse=True)
        require(snapshot(target)==before,'Restored content mismatch')
        require(json.loads((target/'restore-info.json').read_text('utf-8'))['api_key_restored'] is False,'Configuration restored')
        with serve(restore) as health:
            require(health['instance_id']!=f['instance'],'Same instance')
            search(f['doc'],f['mark'])
            require(http('/assessments/'+f['quiz'])['assessment']['score']==f['score'],'Score changed')
            require(http('/reports/'+f['report'])['report']['status']=='completed','Missing report')
            http('/progress/'+f['doc'],{'notes':'【合成笔记】仅恢复副本有此增量'},'PUT')
        require(snapshot(target)['hashes']['learning_progress']!=before['hashes']['learning_progress'],'No isolated change')
        with serve(name) as health:
            require(health['instance_id']==f['instance'],'Wrong rollback instance')
            search(f['doc'],f['mark'])
        require(before==snapshot(original),'Rollback content mismatch')
        f.update(snapshot=before,archive_sha256=sha(archive),no_overwrite=True,isolated_write=True,rollback=True)
        r['fixtures'][tag]=f
        print('Verified',tag, before['counts'],flush=True)
    require(r['fixtures']['a']['doc']!=r['fixtures']['b']['doc'],'Not independent')
    (out/'verification.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf8')
    print('PASS',out,flush=True)
if __name__=='__main__': verify()
