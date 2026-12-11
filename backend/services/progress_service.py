"""Read-only aggregates; question activity never adds mastery points."""
import uuid
from storage import db

FORMULA='earned-score/graded-count-v1'

def question_match(document_column):
    # Include historic all-scope questions only when their actual saved sources name the doc.
    return f'''(m.document_id={document_column} OR EXISTS(
      SELECT 1 FROM study_sessions s WHERE s.event_type='question'
      AND s.document_id={document_column}
      AND s.request_id='question:'||m.conversation_id||':'||m.request_id||':'||s.document_id)
      OR EXISTS(SELECT 1 FROM messages r,json_each(CASE WHEN json_valid(r.sources) THEN r.sources ELSE '[]' END) j
      WHERE r.conversation_id=m.conversation_id AND r.request_id=m.request_id AND r.role='assistant'
      AND json_extract(j.value,'$.document_id')={document_column}))'''

def record_question(connection,conversation_id,request_id,scope,document_id,sources,created_at):
    targets={s.get('document_id') for s in sources if isinstance(s,dict)} if scope!='general' else set()
    if scope=='document':targets.add(document_id)
    for target in targets-{None}:
        if not connection.execute('SELECT id FROM documents WHERE id=?',(target,)).fetchone():continue
        changed=connection.execute('INSERT OR IGNORE INTO study_sessions VALUES(?,?,?,?,?)',
          (uuid.uuid4().hex,target,'question',f'question:{conversation_id}:{request_id}:{target}',created_at)).rowcount
        if changed:connection.execute('''INSERT INTO learning_progress(document_id,status,updated_at)
          VALUES(?,?,?) ON CONFLICT(document_id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at''',
          (target,'learning',created_at))

def get_knowledge(document_id=None,weak=False):
    where=(' WHERE k.document_id=?' if document_id else '')
    with db() as c:
        rows=[dict(r) for r in c.execute('''SELECT k.*,d.name AS document_name,
          (SELECT count(DISTINCT a.id) FROM assessment_questions q JOIN assessments a ON a.id=q.assessment_id
            WHERE q.knowledge_point_id=k.id AND a.status='completed' AND q.earned_score IS NOT NULL) AS assessment_count,
          (SELECT a.submitted_at FROM assessment_questions q JOIN assessments a ON a.id=q.assessment_id
            WHERE q.knowledge_point_id=k.id AND a.status='completed' AND q.earned_score IS NOT NULL
            ORDER BY julianday(a.submitted_at) DESC,a.id DESC LIMIT 1) AS last_assessed_at
          FROM knowledge_points k JOIN documents d ON d.id=k.document_id'''+where+' ORDER BY k.document_id,k.topic,k.id',
          (document_id,) if document_id else ())]
    for row in rows:
        row['mastery_rate']=round(100*row['earned_score']/row['graded_count'],2) if row['graded_count'] else None
        row['formula_version']=FORMULA
    return [r for r in rows if r['graded_count'] and r['earned_score']/r['graded_count']<.8] if weak else rows

def get_progress():
    match=question_match('d.id')
    with db() as c:
        rows=[dict(r) for r in c.execute(f'''SELECT d.id AS document_id,d.name,
          COALESCE(p.notes,'') AS notes,p.updated_at AS progress_updated_at,
          (SELECT count(*) FROM assessments a WHERE a.document_id=d.id AND a.status='completed') AS assessment_count,
          (SELECT max(score) FROM assessments a WHERE a.document_id=d.id AND a.status='completed') AS highest_score,
          (SELECT round(avg(score),2) FROM assessments a WHERE a.document_id=d.id AND a.status='completed') AS average_score,
          (SELECT score FROM assessments a WHERE a.document_id=d.id AND a.status='completed'
            ORDER BY julianday(submitted_at) DESC,a.id DESC LIMIT 1) AS latest_score,
          (SELECT submitted_at FROM assessments a WHERE a.document_id=d.id AND a.status='completed'
            ORDER BY julianday(submitted_at) DESC,a.id DESC LIMIT 1) AS last_assessed_at,
          (SELECT m.created_at FROM messages m WHERE m.role='user' AND trim(m.content)<>'' AND {match}
            ORDER BY julianday(m.created_at) DESC,m.id DESC LIMIT 1) AS last_question_at,
          CASE WHEN (SELECT max(julianday(m.created_at)) FROM messages m WHERE m.role='user'
            AND trim(m.content)<>'' AND {match}) > COALESCE((SELECT max(julianday(submitted_at))
            FROM assessments a WHERE a.document_id=d.id AND a.status='completed'),0) THEN 1 ELSE 0 END AS question_is_latest
          FROM documents d LEFT JOIN learning_progress p ON p.document_id=d.id ORDER BY d.created_at,d.id''')]
    for row in rows:
        row['status']='learning' if row.pop('question_is_latest') else ('completed' if row['latest_score']>=80 else 'review_needed') if row['latest_score'] is not None else 'not_started'
    return rows

def get_summary(document_id=None):
    with db() as c:
        c.execute('BEGIN')
        doc_where=' WHERE id=?' if document_id else ''
        doc_args=(document_id,) if document_id else ()
        summary=dict(c.execute("SELECT count(*) AS documents,count(CASE WHEN status IN ('ready','partial') THEN 1 END) AS ready FROM documents"+doc_where,doc_args).fetchone())
        match=(' AND '+question_match('?')) if document_id else ''
        message_args=(document_id,)*3 if document_id else ()
        summary.update(dict(c.execute('''SELECT count(*) AS questions,
          count(CASE WHEN EXISTS(SELECT 1 FROM messages r WHERE r.conversation_id=m.conversation_id
            AND r.request_id=m.request_id AND r.role='assistant' AND r.status='done') THEN 1 END) AS answered
          FROM messages m WHERE m.role='user' AND trim(m.content)<>\'\' '''+match,message_args).fetchone()))
        assessment_where=" WHERE a.status='completed'"+(' AND a.document_id=?' if document_id else '')
        summary.update(dict(c.execute('SELECT count(*) AS assessments,round(avg(score),2) AS average_score FROM assessments a'+assessment_where,doc_args).fetchone()))
        summary.update(dict(c.execute('''SELECT count(*) AS graded_questions,
          count(CASE WHEN q.earned_score=1 THEN 1 END) AS correct_questions,
          count(CASE WHEN q.earned_score>0 AND q.earned_score<1 THEN 1 END) AS partial_questions,
          count(CASE WHEN q.earned_score=0 THEN 1 END) AS incorrect_questions,
          count(CASE WHEN trim(COALESCE(q.user_answer,''))<>'' THEN 1 END) AS answered_questions
          FROM assessment_questions q JOIN assessments a ON a.id=q.assessment_id'''+assessment_where+' AND q.earned_score IS NOT NULL',doc_args).fetchone()))
        summary['skipped_questions']=c.execute('SELECT count(*) FROM assessment_questions q JOIN assessments a ON a.id=q.assessment_id'+assessment_where+' AND q.is_skipped=1',doc_args).fetchone()[0]
        summary['weak_points']=c.execute('''SELECT count(*) FROM knowledge_points WHERE graded_count>0
          AND earned_score/graded_count<0.8'''+(' AND document_id=?' if document_id else ''),doc_args).fetchone()[0]
    summary.update(mastery=None,formula_version=FORMULA)
    return summary
