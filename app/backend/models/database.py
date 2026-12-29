from storage import db,allrows,one,now
from backend.services.assessment_rules import OPTIONAL_POLICY

def initialize_learning_schema():
    from backend.services.selection import initialize as initialize_selection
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
        for name, definition in [('draft_json','TEXT'),('draft_version','INTEGER NOT NULL DEFAULT 0'),
                                 ('draft_at','TEXT'),('operation_id','TEXT'),('remote_state','TEXT'),
                                 ('result_json','TEXT'),('online_grade','INTEGER NOT NULL DEFAULT 0'),('score_policy','TEXT')]:
            if name not in columns:
                c.execute(f'ALTER TABLE assessments ADD COLUMN {name} {definition}')
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS assessment_operation ON assessments(operation_id)")
        # A legacy interruption cannot be classified as a definitive failure.
        c.execute("""UPDATE assessments SET status='unknown', remote_state='unknown',operation_id=id,
                     error='旧任务结果未确认，请核对原任务' WHERE status='error' AND remote_state IS NULL""")
        columns={r[1] for r in c.execute('PRAGMA table_info(assessment_questions)')}
        if 'max_score' not in columns:c.execute('ALTER TABLE assessment_questions ADD COLUMN max_score REAL CHECK(max_score>0)')
        if 'is_skipped' not in columns:c.execute('ALTER TABLE assessment_questions ADD COLUMN is_skipped INTEGER NOT NULL DEFAULT 0')
        # Only unsubmitted exams adopt the new policy. Submitted/completed results remain immutable.
        c.execute("UPDATE assessments SET grading_policy=? WHERE submitted_at IS NULL AND status NOT IN ('completed','grading')",(OPTIONAL_POLICY,))
        columns={r[1] for r in c.execute('PRAGMA table_info(weekly_reports)')}
        for name,definition in [('request_id','TEXT'),('request_signature','TEXT'),('completed_at','TEXT'),('formula_version','TEXT'),('snapshot_digest','TEXT')]:
            if name not in columns:c.execute(f'ALTER TABLE weekly_reports ADD COLUMN {name} {definition}')
        c.execute('CREATE UNIQUE INDEX IF NOT EXISTS report_request_id ON weekly_reports(request_id)')

        initialize_selection(c)
        # Never infer question denominators from a historic percentage.
        c.executescript('''
        CREATE INDEX IF NOT EXISTS session_kind ON study_sessions(event_type,document_id,created_at);
        CREATE VIEW IF NOT EXISTS valid_results_v3 AS
          SELECT a.id,a.document_id,a.score,a.submitted_at,
                 SUM(q.earned_score) AS earned_total,
                 SUM(CASE WHEN q.is_skipped=0 THEN q.max_score END) AS max_total
          FROM assessments a JOIN assessment_questions q ON q.assessment_id=a.id
          WHERE a.status='completed' AND a.score_policy='points-v3'
            AND a.score BETWEEN 0 AND 100 AND julianday(a.submitted_at) IS NOT NULL
          GROUP BY a.id
          HAVING count(*)=a.question_count AND min(q.ordinal)=1 AND max(q.ordinal)=a.question_count
            AND count(q.max_score)=a.question_count AND min(q.max_score)>0
            AND sum(CASE WHEN (q.is_skipped=1 AND q.question_type='short' AND q.earned_score IS NULL
                                AND a.grading_policy='optional-short-v2' AND trim(coalesce(q.user_answer,''))='')
                           OR (q.is_skipped=0 AND q.earned_score BETWEEN 0 AND q.max_score)
                        THEN 1 ELSE 0 END)=a.question_count
            AND max_total>0 AND abs(100.0*earned_total/max_total-a.score)<=0.005001;
        CREATE VIEW IF NOT EXISTS answered_messages_v3 AS
          SELECT m.*,r.created_at AS answered_at FROM messages m JOIN messages r
            ON r.conversation_id=m.conversation_id AND r.request_id=m.request_id
          WHERE m.role='user' AND m.status='done' AND trim(m.content)<>''
            AND r.role='assistant' AND r.status='done' AND trim(r.content)<>'';
        ''')
