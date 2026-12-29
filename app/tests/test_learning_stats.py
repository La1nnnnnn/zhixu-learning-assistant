"""Synthetic v3 scoring and period snapshots. Never open a personal library."""
from _support import TEMP
from unittest import TestCase,mock
from datetime import datetime,timezone
import json,uuid
import storage
from backend.models.database import initialize_learning_schema
from backend.services import assessment_service as exam,progress_service as progress,report_service as reports

T='2020-05-06T09:00:00+00:00'
START='2020-05-06T00:00:00+00:00'
END='2020-05-07T00:00:00+00:00'

class StatsTests(TestCase):
    def setUp(self):
        base=TEMP/uuid.uuid4().hex
        base.mkdir()
        patch=mock.patch.object(storage,'DATA',base)
        patch.start()
        self.addCleanup(patch.stop)
        storage.initialize()
        initialize_learning_schema()
        with storage.db() as c:
            c.execute("INSERT INTO documents(id,name,path,sha,size,status,stage,created_at) VALUES('d','fixture','file','abc',1,'ready','ok',?)",(T,))
            c.execute("INSERT INTO conversations(id,title,created_at) VALUES('chat','quiz',?)",(T,))
            c.execute("INSERT INTO knowledge_points(id,document_id,topic,updated_at) VALUES('k','d','回忆',?)",(T,))
        self.payload=dict(period='custom',start_date='2020-05-06',end_date='2020-05-06',request_id='same')

    def paper(self,aid='a',values=(6,0),status='completed',legacy=False,stamp=T):
        score=10*sum(values) if status=='completed' else None
        with storage.db() as c:
            c.execute("""INSERT INTO assessments(id,document_id,status,score,question_count,request_id,created_at,submitted_at,
                       grading_policy,score_policy) VALUES(?,'d',?,?,3,?,?,?,'optional-short-v2',?)""",
                       (aid,status,score,aid,stamp,stamp,None if legacy else 'points-v3'))
            for i,(earned,limit) in enumerate(zip((*values,None),(6,4,12)),1):
                c.execute("""INSERT INTO assessment_questions(id,assessment_id,ordinal,question_type,content,reference_answer,
                          rubric,source_refs,knowledge_point_id,difficulty,user_answer,earned_score,is_skipped,max_score)
                          VALUES(?,?,?,?, 'text','A','[]','[]','k','easy',?,?,?,?)""",
                          (aid+str(i),aid,i,'short' if i==3 else 'single','' if i==3 else 'B',earned,i==3,None if legacy else limit))

    def question(self,req,status='done',reply=True):
        with storage.db() as c:
            for role in (['user','assistant'] if reply else ['user']):
                c.execute("""INSERT INTO messages(conversation_id,request_id,role,content,scope,document_id,status,created_at)
                       VALUES('chat',?,?,'text','document','d',?,?)""",(req,role,status if role=='user' else 'done',T))

    def test_weighted_skip_and_duplicate(self):
        self.paper()
        r=progress.get_knowledge()[0]
        self.assertEqual((r['mastery_rate'],r['graded_count'],r['assessment_count']),(60,2,1))
        self.assertEqual(progress.get_summary('d')['skipped_questions'],1)
        snap=reports.snapshot(START,END)
        self.assertEqual(snap['topics'][0]['max_score'],10)
        self.assertEqual(snap['topics'][0]['score_rate'],60)
        self.assertEqual(progress.get_progress()[0]['average_score'],60)
        with mock.patch.object(reports,'launch',side_effect=lambda fn,i:fn(i)):
            rid=reports.generate_report(self.payload)
            self.assertEqual(reports.generate_report(self.payload),rid)
        content=storage.one('SELECT content FROM weekly_reports')['content']
        self.assertIn('6 / 10 | 60%',content)
        self.assertIn('失分 4 分',content)

    def test_multi_material_score_counts_once(self):
        self.paper()
        with storage.db() as c:
            c.execute("INSERT INTO documents(id,name,path,sha,size,status,stage,created_at) VALUES('other','second','file2','def',1,'ready','ok',?)",(T,))
            c.execute("UPDATE assessments SET selection_key=? WHERE id='a'",(json.dumps({'d':'v','other':'x'}),))
        self.assertEqual({r['document_id']:r['assessment_count'] for r in progress.get_progress()},
                         {'d':1,'other':1})
        for row in [progress.get_summary('d'),progress.get_summary('other'),
                    progress.get_summary(),reports.snapshot(START,END)]:
            self.assertEqual((row['assessments'],row['graded_questions'],row['average_score']),(1,2,60))

    def test_no_fixed_threshold(self):
        self.paper(values=(6,3))
        self.assertEqual(progress.get_knowledge(weak=True)[0]['mastery_rate'],90)
        self.assertEqual(progress.get_summary()['weak_points'],1)
        self.assertEqual(len(reports.snapshot(START,END)['weak_points']),1)

    def test_zero_and_no_sample(self):
        self.assertIsNone(progress.get_knowledge()[0]['mastery_rate'])
        self.paper(values=(0,0))
        self.assertEqual(progress.get_knowledge()[0]['mastery_rate'],0)
        self.assertEqual(reports.snapshot(START,END)['average_score'],0)

    def test_legacy_readonly(self):
        self.paper(legacy=True)
        with storage.db() as c:
            c.execute("""INSERT INTO weekly_reports(id,status,period_start,period_end,stats_snapshot,content,created_at)
                      VALUES('old','completed',?,?,'{}','original',?)""",(START,END,T))
        before=storage.one('SELECT * FROM weekly_reports')
        initialize_learning_schema()
        self.assertEqual(storage.one('SELECT * FROM weekly_reports'),before)
        self.assertEqual(storage.one('SELECT score FROM assessments')['score'],60)
        self.assertIsNone(progress.get_summary()['average_score'])
        self.assertIsNone(progress.get_knowledge()[0]['mastery_rate'])
        self.assertEqual(reports.snapshot(START,END)['excluded'],1)
        self.paper('new',(6,4))
        self.assertEqual(progress.get_progress()[0]['average_score'],100)

    def test_incomplete_and_unscored_excluded(self):
        self.paper(status='submitted')
        self.paper('b')
        with storage.db() as c:c.execute("UPDATE assessment_questions SET max_score=NULL WHERE id='b2'")
        self.assertEqual(progress.get_summary()['assessments'],0)
        self.assertEqual(reports.snapshot(START,END)['submitted_only'],1)
        self.assertEqual(progress.get_knowledge(weak=True),[])

    def test_only_successful_messages(self):
        for state in ['unknown','error','cancelled','pending']:self.question(state,state)
        self.question('no_reply',reply=False)
        self.assertEqual(progress.get_summary()['questions'],0)
        self.assertEqual(progress.get_progress()[0]['status'],'not_started')
        with self.assertRaisesRegex(ValueError,'暂无学习记录'):reports.generate_report(self.payload)
        self.assertFalse(storage.allrows('SELECT id FROM weekly_reports'))
        self.question('ok')
        self.assertEqual(progress.get_summary('d')['answered'],1)
        self.assertEqual(reports.snapshot(START,END)['questions'],1)

    def test_range_and_history(self):
        current=datetime(2026,12,27,10,tzinfo=timezone.utc)
        a,b=reports.period_bounds(dict(self.payload,end_date='2026-12-27'),current)
        self.assertEqual(datetime.fromisoformat(b),current)
        for end in ['2020-01-01','2027-01-01','2026-02-30']:
            with self.assertRaises(ValueError):reports.period_bounds(dict(self.payload,end_date=end),current)
        self.question('ok')
        with mock.patch.object(reports,'launch',side_effect=lambda fn,i:fn(i)):
            reports.generate_report(self.payload)
            self.paper(stamp='2019-05-01T01:00:00+00:00')
            reports.generate_report(dict(self.payload,request_id='second'))
        rows=storage.allrows('SELECT content FROM weekly_reports ORDER BY rowid')
        self.assertIn('暂未测评',rows[0]['content'])
        self.assertIn('本期暂无有效测评',rows[1]['content'])
        self.assertNotIn('失分 ',rows[1]['content'])

    def test_snapshot_retry(self):
        self.question('once')
        with mock.patch.object(reports,'launch'):
            rid=reports.generate_report(self.payload)
        self.question('later')
        with mock.patch.object(reports,'format_content',side_effect=ValueError('fixture')):reports.build(rid)
        with mock.patch.object(reports,'launch',side_effect=lambda fn,i:fn(i)):reports.retry_report(rid)
        row=storage.one('SELECT * FROM weekly_reports')
        self.assertEqual(row['status'],'completed')
        self.assertEqual(json.loads(row['stats_snapshot'])['questions'],1)
        self.assertEqual(progress.get_summary()['questions'],2)

    def test_reject_changed_snapshot(self):
        self.question('ok')
        with mock.patch.object(reports,'launch'):rid=reports.generate_report(self.payload)
        with storage.db() as c:c.execute("""UPDATE weekly_reports SET stats_snapshot=json_set(stats_snapshot,'$.questions',10)""")
        reports.build(rid)
        self.assertEqual(storage.one('SELECT status,content FROM weekly_reports'),dict(status='error',content=None))

    def test_score_and_save_once(self):
        self.paper(status='saving')
        grades={'a1':[6,'yes'],'a2':[0,'review'],'a3':[None,'skip']}
        receipt=dict(grades=grades,score=60,elapsed=20)
        with storage.db() as c:
            c.execute("UPDATE assessments SET result_json=?,answers_json=?",(json.dumps(receipt),json.dumps(dict(a1='A',a2='B',a3=''))))
        exam.commit_result('a')
        exam.commit_result('a')
        self.assertEqual(progress.get_summary()['assessments'],1)
        self.assertEqual(storage.one('SELECT count(*) n FROM study_sessions')['n'],1)
        self.assertEqual(progress.get_knowledge()[0]['mastery_rate'],60)

    def test_unequal_weights_in_actual_grader(self):
        self.paper(status='grading')
        with storage.db() as c:
            c.execute("UPDATE assessments SET started_at=?,operation_id='op',answers_json=?",
                      (T,json.dumps(dict(a1='A',a2='B',a3=''))))
            c.execute("UPDATE assessment_questions SET options=?,earned_score=NULL,is_skipped=0",
                      (json.dumps({'A':'yes','B':'no'}),))
        with mock.patch.object(exam,'assessment_available',return_value=True),mock.patch.object(exam,'structured_call') as online:
            exam.grade('a')
            online.assert_not_called()
        self.assertEqual(storage.one("SELECT status,score FROM assessments"),dict(status='completed',score=60))
        self.assertEqual([x['earned_score'] for x in storage.allrows('SELECT earned_score FROM assessment_questions ORDER BY ordinal')],[6,0,None])

    def test_same_topic_across_two_exams(self):
        self.paper()
        self.paper('b',(6,4))
        r=reports.snapshot(START,END)['topics'][0]
        self.assertEqual((r['question_count'],r['assessment_count'],r['score_rate']),(4,2,80))
        self.assertTrue(progress.get_knowledge()[0]['has_loss'])

    def test_period_boundary_is_exclusive(self):
        self.paper(stamp=START)
        self.paper('b',(6,4),stamp=END)
        stats=reports.snapshot(START,END)
        self.assertEqual((stats['assessments'],stats['average_score']),(1,60))
