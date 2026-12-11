"""Keep Windows HNSW I/O on an ASCII alias; retain physical data in DATA/vectors."""
import ctypes,hashlib,json,os,subprocess,tempfile,uuid
from pathlib import Path
from datetime import datetime,timezone
from config import DATA
from storage import db,allrows

BIN_FILES=('header.bin','data_level0.bin','length.bin','link_lists.bin')
RECOVERY_STAGE='索引修复：等待重建'

def _ascii(path):
    return str(path).isascii()

def chroma_path(directory):
    """A junction lives outside DATA so backups still copy real vector files."""
    directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=True)
    if os.name!='nt' or _ascii(directory):return str(directory)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetShortPathNameW.argtypes=[ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint]
    kernel.GetShortPathNameW.restype=ctypes.c_uint
    buffer=ctypes.create_unicode_buffer(32768)
    size=kernel.GetShortPathNameW(str(directory),buffer,len(buffer))
    if size and size<len(buffer) and _ascii(buffer.value):return buffer.value
    identity=hashlib.sha256((os.path.normcase(str(directory))+'\n'+str(Path.home())).encode()).hexdigest()[:24]
    system=Path(os.environ.get('SystemRoot','C:/Windows'))
    candidates=[Path(os.environ.get('LOCALAPPDATA',tempfile.gettempdir()))/'Zhixu'/'vector-links',
                Path(tempfile.gettempdir())/'Zhixu-vector-links',
                system/'Temp'/'Zhixu-vector-links',Path(directory.anchor)/'Zhixu-vector-links']
    for base in candidates:
        if not _ascii(base):continue
        try:
            base.mkdir(parents=True,exist_ok=True)
            if base.resolve().is_relative_to(directory.parent):continue
            alias=base/identity
            if alias.exists():
                if os.path.samefile(alias,directory):return str(alias)
                continue
            if alias.is_symlink():continue
            environment=os.environ.copy();environment.update(ZHIXU_VECTOR_ALIAS=str(alias),ZHIXU_VECTOR_TARGET=str(directory))
            shell=system/'System32/WindowsPowerShell/v1.0/powershell.exe'
            command="$ErrorActionPreference='Stop'; New-Item -ItemType Junction -Path $env:ZHIXU_VECTOR_ALIAS -Target $env:ZHIXU_VECTOR_TARGET | Out-Null"
            result=subprocess.run([str(shell),'-NoProfile','-NonInteractive','-Command',command],env=environment,
              stdin=subprocess.DEVNULL,capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode==0 and os.path.samefile(alias,directory):return str(alias)
        except (OSError,subprocess.TimeoutExpired):continue
    raise ValueError('无法建立本地索引路径映射，请检查目录权限或将应用放到英文路径；原文件未改动')

def is_index_error(error):
    text=str(error).lower()
    return any(word in text for word in ['error loading hnsw index','error constructing hnsw segment reader','error creating hnsw segment reader'])

def mark_index_error(error):
    if not is_index_error(error):return False
    (DATA/'index-repair-requested.json').write_text(json.dumps({'reason':'hnsw-unreadable'},indent=2),encoding='utf-8')
    return True

def prepare_vectors():
    """Called before opening Chroma or starting a worker, under the DATA lock."""
    folder=DATA/'vectors'
    missing=[p.parent.name for p in folder.glob('*/index_metadata.pickle') if not all((p.parent/name).is_file() for name in BIN_FILES)]
    request=DATA/'index-repair-requested.json';state_path=DATA/'index-recovery.json'
    try:state=json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
    except (OSError,ValueError):state={}
    resume=state.get('phase')=='prepared'
    rows=allrows("SELECT id FROM documents WHERE status IN ('ready','partial')")
    missing_store=bool(rows) and not (folder/'chroma.sqlite3').is_file()
    if missing or request.exists() or missing_store or resume:
        if not resume:
            state={'phase':'prepared','reason':'missing-hnsw-files' if missing else 'unreadable-or-missing-index',
                   'document_ids':[r['id'] for r in rows],'created_at':datetime.now(timezone.utc).isoformat()}
            state_path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
        if folder.exists() and (missing or request.exists() or not resume):
            if folder.is_symlink() or folder.resolve().parent!=DATA.resolve():raise ValueError('索引目录异常，已停止自动修复')
            archive=DATA.parent/'index-recovery-backups'/('vectors-'+uuid.uuid4().hex)
            archive.parent.mkdir(parents=True,exist_ok=True)
            if archive.exists() or archive.resolve().parent!=archive.parent.resolve():raise ValueError('索引备份路径异常')
            folder.rename(archive);state['previous_index']=str(archive)
        folder.mkdir(exist_ok=True)
        with db() as connection:
            for identifier in state['document_ids']:
                connection.execute("UPDATE documents SET status='queued',stage=?,error=NULL WHERE id=? AND status IN ('ready','partial')",(RECOVERY_STAGE,identifier))
        state['phase']='queued';state_path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
        request.unlink(missing_ok=True)
    return chroma_path(folder)

def recovery_status():
    path=DATA/'index-recovery.json'
    if not path.exists():return None
    try:state=json.loads(path.read_text(encoding='utf-8'));identifiers=set(state.get('document_ids',[]))
    except (OSError,ValueError):return None
    rows=[r for r in allrows('SELECT id,status FROM documents') if r['id'] in identifiers]
    completed=sum(r['status'] in ('ready','partial') for r in rows)
    pending=sum(r['status'] in ('queued','parsing','embedding','indexing') for r in rows)
    return {'total':len(rows),'completed':completed,'pending':pending,'failed':len(rows)-completed-pending}
