"""Read-only local checks. This file must also run without application dependencies."""
from contextlib import contextmanager, closing
from pathlib import Path
import json
import os
import re
import shutil
import sqlite3
import sys

LABELS = dict(runtime='启动环境', config='在线配置', network='网络状态', files='资料文件',
              progress='处理进度', text='已读原文', search='本机检索', storage='本机保存', tasks='未完成任务')
STATES = dict(checked='已核对', attention='需处理', limited='有限可用', unknown='未完成', empty='暂无记录')


@contextmanager
def reader(data):
    """Never create a missing DB or initialize/repair the schema from a check."""
    path=data/'learning.db'
    if not path.is_file() or path.resolve()!=path.absolute():
        raise FileNotFoundError
    wal=data/'learning.db-wal'
    shm=data/'learning.db-shm'
    if (data/'learning.db-journal').exists() or any(p.is_symlink() for p in (wal,shm)):
        raise OSError
    # Do not build missing WAL sidecars for a service that has stopped.
    if wal.exists() and not shm.exists():
        raise OSError
    mode='mode=ro' if wal.exists() else 'mode=ro&immutable=1'
    with closing(sqlite3.connect(path.as_uri()+'?'+mode,uri=True,timeout=.35)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        yield db


def readable(data, key, raw, size):
    if not re.fullmatch('[a-f0-9]{32}',key):
        return False
    path=Path(raw)
    expected=data/'uploads'/(key+path.suffix.lower())
    try:
        if path.absolute()!=expected or expected.resolve()!=expected or not expected.is_file():
            return False
        if expected.stat().st_size!=size or not size:
            return False
        with expected.open('rb') as stream:
            return bool(stream.read(1))
    except (OSError,ValueError):
        return False


def check(section, data, *, config=None, index=None, network=None, worker=None, root=None):
    """Return fixed phrases and counters. Never interpolate provider or exception text."""
    def result(state,fact,next_step):
        return dict(section=section,label=LABELS[section],state=state,fact=fact,advice=next_step)
    try:
        if section=='runtime':
            root=root or Path(__file__).resolve().parent
            missing=sum(not (root/p).exists() for p in ('server.py','frontend/index.html','runtime/flask','runtime/chromadb'))
            if missing:
                return result('attention',f'缺少 {missing} 项启动文件。','核对应用安装目录，先保留资料库，再按随附说明恢复程序文件。')
            return result('checked','启动文件与依赖目录存在。','这里只检查文件是否存在，不代表主程序一定能启动。')
        if section=='config':
            if config is None:raise ValueError
            if not config():
                return result('attention','在线配置缺失或格式不完整。','在线问答、出题和简答评分可能受阻。请在设置中核对配置，本机功能可单独使用。')
            return result('checked','配置项已填写。','未发送测试请求，无法确认服务授权、额度或可达性。')
        if section=='network':
            if network is None:raise ValueError
            return (result('limited','系统未报告断网。','未连接外部服务，在线服务是否可用仍需核实。') if network else
                    result('attention','设备报告离线。','可先查阅已读原文或使用就绪的本机检索，稍后再检查连接。'))
        if section=='storage':
            if not data.is_dir():raise FileNotFoundError
            free=shutil.disk_usage(data).free
            if free<1024*1024:
                return result('attention','库所在磁盘可用空间不足 1 MB。','先检查磁盘空间，保留原文件和现有答卷。')
            if not os.access(data,os.W_OK) or ((data/'learning.db').exists() and not os.access(data/'learning.db',os.W_OK)):
                return result('attention','未检测到资料库写入权限。','请检查文件夹与数据库权限。不要删除或覆盖原库。')
            return result('limited',f'库所在磁盘可用约 {free//(1024*1024)} MB，基础权限检查未发现阻碍。',
                          '未试写。导出目录权限、文件锁和实际可写空间需在原任务核对。')
        with reader(data) as db:
            def count(query):return db.execute(query).fetchone()[0]
            if section=='files':
                rows=db.execute("""SELECT id,path,size FROM documents WHERE status NOT IN
                        ('deleted','deleting','delete_failed')""")
                total=bad=0
                for key,path,size in rows:
                    total+=1
                    if not readable(data,key,path,size):bad+=1
                if not total:return result('empty','没有可检查的原件。','可在知识档案馆添加资料。')
                return result('attention' if bad else 'checked',f'{total} 份原件，{bad} 份无法打开或大小不符。',
                              '仅检查大小和能否打开，不判断内容完整性。保留原始文件，在档案馆核对。')
            if section=='progress':
                counts=dict(db.execute("SELECT status,count(*) FROM documents WHERE status!='deleted' GROUP BY status"))
                processing=sum(counts.get(s,0) for s in ('queued','parsing','embedding','indexing'))
                failed=counts.get('error',0)+counts.get('delete_failed',0)
                partial=counts.get('partial',0)
                view=counts.get('view_only',0)
                if not counts:return result('empty','没有资料处理记录。','上传后可查看逐份进度。')
                state='attention' if failed or (processing and worker is False) else 'limited' if processing or partial or view else 'checked'
                return result(state,f'处理中 {processing} 份，部分可用 {partial} 份，仅查看 {view} 份，处理或清理失败 {failed} 份。',
                              '处理服务未就绪，请核对启动状态。' if processing and worker is False else
                              '在知识档案馆核对各份进度。重新解析会更新读取范围，先确认影响。')
            if section=='text':
                ready=count("SELECT count(*) FROM documents WHERE status IN ('ready','partial')")
                text=count("""SELECT count(*) FROM documents d WHERE status IN ('ready','partial')
                            AND EXISTS(SELECT 1 FROM chunks c WHERE c.document_id=d.id AND length(trim(c.text))>0)""")
                if not ready:return result('empty','暂无可查阅的已读文字。','仅查看的原件可从档案馆打开或导出。')
                return result('checked' if ready==text else 'attention',f'{ready} 份可用资料中，{text} 份有本机文字片段。',
                              '可在档案馆选择“查看已读文字”。已读文字不代表覆盖全部原件。')
            if section=='search':
                row=db.execute("""SELECT c.id,c.document_id,d.model_version FROM chunks c
                    JOIN documents d ON d.id=c.document_id WHERE d.status IN ('ready','partial')
                    AND length(trim(c.text))>0 LIMIT 1""").fetchone()
                if not row:return result('empty','没有可供检索的已读文字。','先检查解析进度，不能据此判断检索引擎有故障。')
                if not index:return result('unknown','独立检查未连接运行中的检索引擎。','主程序启动后再检查，原文可查性单独列出。')
                if not index(*row):
                    return result('attention','本地模型或当前资料索引未就绪。','保留资料，先查阅可用原文，再核对本地模型和索引恢复进度。')
                return result('checked','模型文件就绪，抽查一条当前版本索引并完成本机向量查询。','可在探索营地尝试“仅检索原文”。抽查不代表所有资料都能命中。')
            if section=='tasks':
                unknown=count("SELECT count(*) FROM messages WHERE role='user' AND status IN ('pending','unknown')")
                exams=count("SELECT count(*) FROM assessments WHERE status IN ('generating','grading','unknown','saving')")
                pending=count("SELECT count(*) FROM assessments WHERE status='save_pending' AND result_json IS NOT NULL")
                submitted=count("SELECT count(*) FROM assessments WHERE status='submitted' AND answers_json IS NOT NULL")
                reports=sum(count(f"SELECT count(*) FROM {table} WHERE status='generating'") for table in ('weekly_reports','material_logs'))
                retiring=count("SELECT count(*) FROM documents WHERE status IN ('deleting','delete_failed')")
                return result('attention' if unknown+exams+pending+reports+retiring else 'limited' if submitted else 'checked',
                    f'处理中或未确认的问答 {unknown}、测验 {exams}、周报与日志 {reports}、清理 {retiring}。已交待评 {submitted} 份，评分待保存 {pending} 份。',
                    '先查同一任务。已交答卷仍保留，已有评分只需在原试卷保存，不要重复评分。' if submitted+pending else
                    '请在原页面核对状态。停止等待不会撤销已发出的请求，浏览器下载需另行核对。')
    except Exception:
        pass
    return result('unknown','此项没有取得可靠证据。','保留已有内容，核对本机环境后重查。仍受阻请查看随附恢复说明。')


def system_network():
    if os.name=='nt':
        try:
            import ctypes
            flags=ctypes.c_ulong()
            return bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags),0))
        except Exception:pass
    return None


def standalone(root,lab=None):
    """No config.py import. Importing the application would initialize data directories."""
    if lab:
        if not re.fullmatch('[A-Za-z0-9_-]{1,50}',lab):raise ValueError
        data=root.parent/'lab'/lab
        if data.resolve()!=data:raise ValueError
        configured=lambda:False
    else:
        values={}
        source=root/'.env'
        if source.is_file():
            for line in source.read_text('utf-8-sig').splitlines():
                key,sep,value=line.partition('=')
                if sep and key.strip() in ('LEARNING_DATA_DIR','LLM_API_KEY','LLM_BASE_URL','LLM_MODEL'):
                    values[key.strip()]=value.strip().strip('"').strip("'")
        def get(key,default=''):return os.environ.get(key,values.get(key,default)).strip()
        location=get('LEARNING_DATA_DIR','data')
        if not location:raise ValueError
        data=(root/location).resolve()
        def configured():
            from config_validation import validate_url,validate_model
            try:
                validate_url(get('LLM_BASE_URL','https://api.deepseek.com').rstrip('/'))
                validate_model(get('LLM_MODEL','deepseek-flash'))
            except ValueError:
                return False
            return bool(get('LLM_API_KEY') and not get('LLM_API_KEY').startswith('sk-your'))
    print('知序 · 问题自检  /  独立入口 · 本机只读')
    print('不启动主程序，不调用在线服务，不修复或改写学习资料。')
    incomplete=False
    for section in LABELS:
        item=check(section,data,root=root,config=configured,network=system_network() if section=='network' else None)
        print(f"\n【{item['label']} · {STATES[item['state']]}】{item['fact']}\n{item['advice']}",flush=True)
        incomplete |= item['state']=='unknown'
    print('部分项目未完成，请按上方提示复查。' if incomplete else '已列出本地证据。未发现异常也不能排除其他原因。')
    print('需要帮助时请查看随附 LOCAL_RECOVERY.md。')


if __name__=='__main__':
    try:
        base=Path(__file__).resolve().parent
        if len(sys.argv)==3 and sys.argv[1]=='--lab':
            standalone(base,sys.argv[2])
        elif len(sys.argv)==1:
            standalone(base,'preview' if (base.parent/'tools/offline.py').is_file() else None)
        else:raise ValueError
    except (Exception,KeyboardInterrupt):
        print('独立检查中断，未列出的项目尚未完成。请保留原文件，查看 LOCAL_RECOVERY.md 后重试。')
        sys.exit(1)
