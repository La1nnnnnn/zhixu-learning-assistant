import json, sqlite3
from contextlib import contextmanager
from datetime import datetime,timezone
from config import DATA
def now():return datetime.now(timezone.utc).isoformat()
@contextmanager
def db():
    con=sqlite3.connect(DATA/'learning.db',timeout=30)
    con.row_factory=sqlite3.Row;con.execute('PRAGMA foreign_keys=ON');con.execute('PRAGMA journal_mode=WAL')
    try:yield con;con.commit()
    except Exception:con.rollback();raise
    finally:con.close()
def initialize():
    with db() as c:c.executescript('''
    CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY,name TEXT NOT NULL,path TEXT NOT NULL,sha TEXT UNIQUE NOT NULL,size INTEGER NOT NULL,status TEXT NOT NULL,stage TEXT NOT NULL,chunk_count INTEGER DEFAULT 0,warnings TEXT DEFAULT '[]',error TEXT,model_version TEXT,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY,document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,text TEXT NOT NULL,location TEXT NOT NULL,kind TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY,title TEXT NOT NULL,created_at TEXT NOT NULL,title_is_custom INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,request_id TEXT,role TEXT NOT NULL,content TEXT NOT NULL,sources TEXT DEFAULT '[]',scope TEXT,document_id TEXT,status TEXT DEFAULT 'done',created_at TEXT NOT NULL,UNIQUE(conversation_id,request_id,role));
    ''')
    with db() as c:
        if 'title_is_custom' not in {row[1] for row in c.execute('PRAGMA table_info(conversations)')}:
            c.execute('ALTER TABLE conversations ADD COLUMN title_is_custom INTEGER NOT NULL DEFAULT 0')
        if 'parse_report' not in {row[1] for row in c.execute('PRAGMA table_info(documents)')}:
            c.execute("ALTER TABLE documents ADD COLUMN parse_report TEXT NOT NULL DEFAULT '{}'")
def allrows(sql,args=()):
    with db() as c:return [dict(r) for r in c.execute(sql,args).fetchall()]
def one(sql,args=()):
    rows=allrows(sql,args);return rows[0] if rows else None
def update_doc(id,**fields):
    with db() as c:c.execute('UPDATE documents SET '+','.join(f'{k}=?' for k in fields)+' WHERE id=?',(*fields.values(),id))
def document(row):
    return {k:(json.loads(v) if k in ['warnings','parse_report'] else v) for k,v in row.items() if k not in ['path','sha']}
