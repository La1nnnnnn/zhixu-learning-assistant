from storage import db,allrows,one,now
from backend.services.assessment_rules import OPTIONAL_POLICY

def initialize_learning_schema():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS learning_progress(
          document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
          status TEXT NOT NULL DEFAULT 'not_started',notes TEXT NOT NULL DEFAULT '',updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS study_sessions(
          id TEXT PRIMARY KEY,document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
          event_type TEXT NOT NULL,request_id TEXT UNIQUE NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS knowledge_points(
          id TEXT PRIMARY KEY,document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
          topic TEXT NOT NULL,mastery_level TEXT NOT NULL DEFAULT 'unknown',
          earned_score REAL NOT NULL DEFAULT 0,graded_count INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT NOT NULL,UNIQUE(document_id,topic));
        CREATE TABLE IF NOT EXISTS assessments(
          id TEXT PRIMARY KEY,document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
          status TEXT NOT NULL DEFAULT 'pending',question_count INTEGER NOT NULL,
          request_id TEXT UNIQUE NOT NULL,score REAL,elapsed_seconds INTEGER,
          error TEXT,created_at TEXT NOT NULL,submitted_at TEXT);
        CREATE TABLE IF NOT EXISTS assessment_questions(
          id TEXT PRIMARY KEY,assessment_id TEXT NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
          ordinal INTEGER NOT NULL,question_type TEXT NOT NULL,content TEXT NOT NULL,
          options TEXT NOT NULL DEFAULT '{}',reference_answer TEXT NOT NULL,rubric TEXT NOT NULL,
          source_refs TEXT NOT NULL,knowledge_point_id TEXT REFERENCES knowledge_points(id) ON DELETE SET NULL,
          difficulty TEXT NOT NULL,user_answer TEXT,earned_score REAL,feedback TEXT,
          UNIQUE(assessment_id,ordinal));
        CREATE TABLE IF NOT EXISTS weekly_reports(
          id TEXT PRIMARY KEY,status TEXT NOT NULL DEFAULT 'pending',period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,stats_snapshot TEXT NOT NULL,content TEXT,error TEXT,
          created_at TEXT NOT NULL);
        ''')
        columns={r[1] for r in c.execute('PRAGMA table_info(assessments)')}
        for name,definition in [('source_snapshot',"TEXT NOT NULL DEFAULT '[]'"),('answers_json','TEXT'),('started_at','TEXT'),('phase',"TEXT DEFAULT 'generation'"),('grading_policy',"TEXT NOT NULL DEFAULT 'required-v1'")]:
            if name not in columns:c.execute(f'ALTER TABLE assessments ADD COLUMN {name} {definition}')
        columns={r[1] for r in c.execute('PRAGMA table_info(assessment_questions)')}
        if 'is_skipped' not in columns:c.execute('ALTER TABLE assessment_questions ADD COLUMN is_skipped INTEGER NOT NULL DEFAULT 0')
        # Only unsubmitted exams adopt the new policy. Submitted/completed results remain immutable.
        c.execute("UPDATE assessments SET grading_policy=? WHERE submitted_at IS NULL AND status NOT IN ('completed','grading')",(OPTIONAL_POLICY,))
        columns={r[1] for r in c.execute('PRAGMA table_info(weekly_reports)')}
        for name,definition in [('request_id','TEXT'),('request_signature','TEXT'),('completed_at','TEXT')]:
            if name not in columns:c.execute(f'ALTER TABLE weekly_reports ADD COLUMN {name} {definition}')
        c.execute('CREATE UNIQUE INDEX IF NOT EXISTS report_request_id ON weekly_reports(request_id)')
