"""RC2 harness. Run with the sibling _runtime/python.exe -B, from this directory's parent."""
from pathlib import Path
import sys, os, re, json, logging
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if sys.version_info[:2] != (3,12) or Path(sys.executable).resolve() != ROOT/'_runtime/python.exe':
    raise SystemExit('Use the isolated Python 3.12 runtime.')
desktop=len(sys.argv)==4 and sys.argv[3]=='--desktop'
if (not desktop and len(sys.argv)!=3) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,50}',sys.argv[1]):
    raise SystemExit('Usage: offline.py <sandbox-name> <port>')
name=sys.argv[1]
port=int(sys.argv[2])
if not 18000 <= port < 19000: raise ValueError('Only lab ports 18000-18999')
data=ROOT/'lab'/name
def safe(p):
    return p.resolve()==p and p.resolve().is_relative_to(ROOT)
for directory in [ROOT/'app',ROOT/'models',ROOT/'temp',data,data/'vectors',data/'uploads',data/'jobs']:
    if not safe(directory): raise RuntimeError('Refusing linked directory')
os.environ['ZHIXU_SKIP_BROWSER_ENV']='1'
for k in list(os.environ):
    if k.upper().startswith(('LLM_', 'OPENAI_', 'DEEPSEEK_', 'RERANK', 'EMBEDDING_', 'LEARNING_', 'FLASK_')):
        os.environ.pop(k,None)
os.environ.update(FLASK_PORT=str(port), LEARNING_DATA_DIR=str(data), LLM_API_KEY='',
    LLM_BASE_URL='http://127.0.0.1:1', LLM_MODEL='offline-fixture', RERANK_ENABLED='1',
    EMBEDDING_MODEL='bge-small-zh-v1.5', EMBEDDING_MODEL_PATH=str(ROOT/'models/bge-small-zh-v1.5'),
    RERANKER_MODEL_PATH=str(ROOT/'models/bge-reranker-base'), HF_HUB_OFFLINE='1',
    ANONYMIZED_TELEMETRY='False', TRANSFORMERS_OFFLINE='1', TMP=str(ROOT/'temp'),TEMP=str(ROOT/'temp'))
# Do not allow outbound network access from fixture code.
def audit(event,args):
    if event=='socket.connect' and isinstance(args[1],tuple) and args[1][0] not in ('127.0.0.1','::1'):
        raise PermissionError('Offline lab')
sys.addaudithook(audit)
import vector_store, config
if config.DATA!=data or config.MODEL!=ROOT/'models/bge-small-zh-v1.5' or config.get_llm_config()['api_key']:
    raise RuntimeError('Isolation failed')
# Use the ASCII relative path from ROOT rather than creating Chroma junctions outside the lab.
def local_vectors(path):
    if path.resolve()!=data/'vectors' or Path.cwd()!=ROOT:raise RuntimeError('Invalid vector path')
    return str(path.relative_to(ROOT))
vector_store.chroma_path=local_vectors
import llm
def simulated_answer(question,sources,history,scope):
    return '【离线演示】主动回忆要求先独立尝试，再用原文核对遗漏。间隔复习则把练习分散到不同日期。'
def simulated_task(role,payload):
    if role=='grading':
        return {'results':[dict(question_id=q['question_id'],earned_score=1,feedback='虚构答卷测试反馈') for q in payload['questions']]}
    if role=='report':
        return {'observations':'【离线演示】已记录学习活动，建议回看本次答题反馈。','recommendations':'先合上资料复述，再核对错题的来源。'}
    if role!='quiz' or payload['question_count']!=5:
        raise ValueError('离线演练仅提供 5 题固定样卷和周报样例。')
    def q(kind,topic,label,ref,options=None):
        return dict(question_type=kind,content=label,reference_answer=ref,topic=topic,
            difficulty='easy',rubric=[topic],source_refs=[payload['sources'][0]['source_id']],
            options=dict(zip('ABCD',options)) if options else {})
    return {'questions':[
        q('single','主动回忆','主动回忆的第一步是什么？','A',['合上资料尝试复述','照抄全部内容','直接看答案','只标颜色']),
        q('single','间隔复习','哪种方式属于间隔复习？','A',['分几天练习','一直重复抄写','仅阅读一遍','不再回顾']),
        q('boolean','纠错反馈','核对原文可以帮助定位遗漏。','A'),
        q('boolean','间隔复习','间隔复习要求所有练习在同一分钟内完成。','B'),
        q('short','主动回忆','用一句话概括主动回忆。','先独立复述，再对照资料。')]}
# Deletion regression records synthetic marker presence only, never prompt text.
if name.startswith(('del_','exam_','privacy_')):
    import json, time
    def observe(kind, payload):
        text=json.dumps(payload,ensure_ascii=False)
        flags=dict(kind=kind,a='青禾练习' in text or '学习方法入门.md' in text,
                   b='远山练习' in text or '课堂笔记与复习计划.md' in text)
        with (data/'checks.jsonl').open('a',encoding='utf8') as f:
            f.write(json.dumps(flags)+chr(10))
    def spy_answer(question,sources,history,scope):
        observe('answer',[question,sources,history,scope])
        if name.startswith('privacy_'):
            if question.startswith('模拟超时'):raise TimeoutError()
            if question.startswith('模拟中断'):time.sleep(90)
        if question.startswith('等待测试'):time.sleep(1.5)
        return simulated_answer(question,sources,history,scope)
    def spy_task(kind,payload):
        observe(kind,payload)
        if name.startswith('exam_'):
            if (data/('pause_'+kind)).is_file():time.sleep(90)
            if (data/('timeout_'+kind)).is_file():raise TimeoutError()
            if (data/('invalid_'+kind)).is_file():return {'results':[]}
        return simulated_task(kind,payload)
    llm.answer=spy_answer
    llm.structured_call=spy_task
else:
    llm.answer=simulated_answer
    llm.structured_call=simulated_task
import server
from flask import request, jsonify
from werkzeug.serving import make_server
logging.getLogger('werkzeug').setLevel(logging.ERROR)
web=server.create_app()
if name.startswith('privacy_assist_'):
    # In-memory fixture, no API key and no real provider. Restricted to this synthetic lab.
    import local_check
    simulated=dict(base_url='http://127.0.0.1:1',model='offline-fixture',api_key='synthetic')
    config.get_public_llm_config=lambda:dict(configured=True,configuration_error=False,base_url=simulated['base_url'],model=simulated['model'],locked_fields=[])
    local_check.system_network=lambda:True
    diagnostic=web.extensions['diagnostics']
    diagnostic.settings=lambda:simulated
    diagnostic.network=lambda:not (data/'offline_at_confirm').exists()
    def mock_diagnostic(settings,report):
        with (data/'synthetic_diagnostic.jsonl').open('a',encoding='utf8') as f:
            f.write(json.dumps(report,ensure_ascii=False)+'\n')
        if (data/'timeout').exists():raise TimeoutError('PRIVATE_SERVICE')
        return {'focus':report['已完成检查'][0] if len(report['已完成检查'])==1 else '本机保存'}
    diagnostic.provider=mock_diagnostic
if name.startswith('del_overlap_'):
    # Hold selected synthetic reads after the app's lifecycle guard has run.
    @web.before_request
    def hold_read():
        key=request.args.get('fixture_hold')
        if request.method!='GET' or key not in ('detail','documents','stats','health'):return
        (data/('entered_'+key)).touch()
        deadline=time.monotonic()+15
        while not (data/('release_'+key)).exists():
            if time.monotonic()>deadline:return jsonify(error='fixture barrier timed out'),504
            time.sleep(.02)

@web.before_request
def protect_settings():
    if request.path.startswith('/api/settings/') and request.method!='GET':
        return jsonify(error='隔离环境禁止写入真实配置'),403
if desktop:
    sys.path.insert(0,str(ROOT/'desktop'))
    from service import serve_window
    serve_window(web,port)
else:
    print(f'RC2 offline fixture | {name} | http://127.0.0.1:{port} | synthetic data only',flush=True)
    with make_server('127.0.0.1',port,web,threaded=True) as http:
        http.serve_forever()
