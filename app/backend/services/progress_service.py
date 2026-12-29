"""Read-only aggregates; question activity never adds mastery points."""
import uuid
from storage import db

FORMULA='points-v3'

def question_match(document_column):
    # Include historic all-scope questions only when their actual saved sources name the doc.
    return f'''(m.document_id={document_column} OR EXISTS(
      SELECT 1 FROM study_sessions s WHERE s.event_type='question'
      AND s.document_id={document_column}
      AND s.request_id='question:'||m.conversation_id||':'||m.request_id||':'||s.document_id)
      OR EXISTS(SELECT 1 FROM messages r,json_each(CASE WHEN json_valid(r.sources) THEN r.sources ELSE '[]' END) j
      WHERE r.conversation_id=m.conversation_id AND r.request_id=m.request_id AND r.role='assistant'
      AND json_extract(CASE WHEN j.type='object' THEN j.value END,'$.document_id')={document_column}))'''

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
    with db() as c:
        rows=[dict(r) for r in c.execute("""
          SELECT k.id,k.document_id,k.topic,d.name AS document_name,
            count(a.id) AS graded_count,count(DISTINCT a.id) AS assessment_count,
            sum(CASE WHEN a.id IS NOT NULL THEN q.earned_score END) AS earned_score,
            sum(CASE WHEN a.id IS NOT NULL THEN q.max_score END) AS max_score,
            max(a.submitted_at) AS last_assessed_at
          FROM knowledge_points k JOIN documents d ON d.id=k.document_id
          LEFT JOIN assessment_questions q ON q.knowledge_point_id=k.id AND q.is_skipped=0
          LEFT JOIN valid_results_v3 a ON a.id=q.assessment_id
          WHERE (? IS NULL OR k.document_id=?) GROUP BY k.id ORDER BY k.document_id,k.topic,k.id
        """,(document_id,document_id))]
    for row in rows:
        row['mastery_rate']=round(100*row['earned_score']/row['max_score'],2) if row['max_score'] else None
        row['has_loss']=bool(row['max_score'] and row['earned_score']<row['max_score'])
        row['formula_version']=FORMULA
    return [r for r in rows if r['has_loss']] if weak else rows

def get_progress():
    match=question_match('d.id')
    with db() as c:
        rows=[dict(r) for r in c.execute(f"""
          WITH links AS (
            SELECT id,document_id FROM assessments
            UNION SELECT a.id,j.key FROM assessments a,json_each(a.selection_key) j),
          scored AS (
            SELECT a.id,l.document_id,a.score,a.submitted_at,
            row_number() OVER (PARTITION BY l.document_id ORDER BY julianday(a.submitted_at) DESC,a.id DESC) AS rn
            FROM valid_results_v3 a JOIN links l ON l.id=a.id)
          SELECT d.id AS document_id,d.name,coalesce(p.notes,'') AS notes,p.updated_at AS progress_updated_at,
            count(a.id) AS assessment_count,max(a.score) AS highest_score,round(avg(a.score),2) AS average_score,
            max(CASE WHEN a.rn=1 THEN a.score END) AS latest_score,max(a.submitted_at) AS last_assessed_at,
            (SELECT count(*) FROM assessments h JOIN links l ON l.id=h.id WHERE l.document_id=d.id AND h.status='completed')-count(a.id) AS excluded,
            (SELECT max(m.answered_at) FROM answered_messages_v3 m WHERE {match}) AS last_question_at,
            (SELECT max(created_at) FROM study_sessions WHERE document_id=d.id AND event_type='source_check') AS last_check_at
          FROM documents d LEFT JOIN learning_progress p ON p.document_id=d.id
          LEFT JOIN scored a ON a.document_id=d.id GROUP BY d.id ORDER BY d.created_at,d.id""")]
    for r in rows:
        r['status']='completed' if r['assessment_count'] else 'learning' if r['last_question_at'] or r['last_check_at'] else 'not_started'
    return rows

def get_summary(document_id=None):
    args=(document_id,) if document_id else ()
    with db() as c:
        c.execute('BEGIN')
        summary=dict(c.execute("""SELECT count(CASE WHEN status NOT IN ('deleted','deleting','delete_failed') THEN 1 END) AS documents,
            count(CASE WHEN status IN ('ready','partial') THEN 1 END) AS ready FROM documents"""+
            (' WHERE id=?' if document_id else ''),args).fetchone())
        # A multi-material exam appears once per selected material, once globally.
        on_paper='a.id IN (SELECT h.id FROM assessments h WHERE h.document_id=? OR EXISTS(SELECT 1 FROM json_each(h.selection_key) j WHERE j.key=?))'
        where=' WHERE '+on_paper if document_id else ''
        summary['questions']=summary['answered']=c.execute("SELECT count(*) FROM answered_messages_v3 m"+
            (' WHERE '+question_match('?') if document_id else ''),args*3).fetchone()[0]
        summary['source_checks']=c.execute("SELECT count(*) FROM study_sessions WHERE event_type='source_check'"+
            (' AND document_id=?' if document_id else ''),args).fetchone()[0]
        summary.update(dict(c.execute('SELECT count(*) AS assessments,round(avg(score),2) AS average_score FROM valid_results_v3 a'+where,args*2).fetchone()))
        summary['excluded']=c.execute("SELECT count(*) FROM assessments a WHERE a.status='completed'"+
            (' AND '+on_paper if document_id else ''),args*2).fetchone()[0]-summary['assessments']
        summary.update(dict(c.execute("""SELECT count(q.earned_score) AS graded_questions,
          count(CASE WHEN q.earned_score=q.max_score THEN 1 END) AS correct_questions,
          count(CASE WHEN q.earned_score>0 AND q.earned_score<q.max_score THEN 1 END) AS partial_questions,
          count(CASE WHEN q.earned_score=0 THEN 1 END) AS incorrect_questions,
          count(CASE WHEN q.is_skipped=1 THEN 1 END) AS skipped_questions,
          count(CASE WHEN q.is_skipped=0 AND trim(q.user_answer)<>'' THEN 1 END) AS answered_questions,
          count(DISTINCT CASE WHEN q.earned_score<q.max_score THEN q.knowledge_point_id END) AS weak_points
          FROM assessment_questions q JOIN valid_results_v3 a ON a.id=q.assessment_id"""+where,args*2).fetchone()))
    summary.update(mastery=None,formula_version=FORMULA)
    return summary
