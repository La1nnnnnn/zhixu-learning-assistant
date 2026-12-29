"""R-09 uses a disposable database. Never connect to a live library."""
from _support import TEMP
from unittest import TestCase,mock
import uuid,json
import storage
from backend.models.database import initialize_learning_schema
from backend.services import materials,material_log as log,progress_service as progress

class MaterialLogTests(TestCase):
    def setUp(self):
        base=TEMP/uuid.uuid4().hex
        base.mkdir()
        patch=mock.patch.object(storage,'DATA',base)
        patch.start()
        self.addCleanup(patch.stop)
        storage.initialize()
        initialize_learning_schema()
        materials.initialize()
        self.doc=uuid.uuid4().hex
        self.request=dict(period='custom',start_date='2020-01-01',end_date='2020-01-31',request_id=uuid.uuid4().hex)
        with storage.db() as c:
            log.initialize(c)
            c.execute("""INSERT INTO documents(id,name,path,sha,size,status,stage,created_at)
                VALUES(?,'folder/private|sample.md','PRIVATE_PATH','abc',1,'ready','ok','2020-01-01')""",(self.doc,))

    def record(self,kind='question',key='op',outcome='ok',date='2020-01-21T12:00:00+00:00'):
        with storage.db() as c:
            log.record(c,self.doc,kind,key,outcome)
            c.execute('UPDATE material_events SET occurred=? WHERE operation=?',(date,key))

    def test_all_actions_distinct_and_admin_not_learning(self):
        for action in log.ACTIONS:self.record(action,action)
        result=log.detail(log.generate(self.request))
        self.assertEqual(len(result['entries']),10)
        self.assertIn('本机检索',[x['action'] for x in result['entries']])
        self.assertEqual(progress.get_summary()['questions'],0)
        self.assertEqual(progress.get_summary()['assessments'],0)
        self.assertNotIn('PRIVATE_PATH',log.markdown(result))
        self.assertNotIn('folder/',log.markdown(result))
        self.assertIn(r'private\|sample.md',log.markdown(result))

    def test_source_failure_phrase(self):
        self.record('source','src','failed')
        result=log.detail(log.generate(self.request))
        self.assertEqual(result['entries'][0]['reason'],'核对原文失败')
        self.assertIn('核对原文失败',log.markdown(result))

    def test_grade_interrupted_before_send(self):
        from backend.services.assessment_service import recover
        for mode in ('prepared','local'):
            with storage.db() as c:
                c.execute("""INSERT INTO assessments(id,document_id,status,question_count,request_id,created_at,submitted_at,remote_state)
                          VALUES(?,?,'submitted',5,?,'2020','2020',?)""",(mode,self.doc,mode,mode))
                c.execute("UPDATE assessments SET status='grading' WHERE id=?",(mode,))
            recover()
            with storage.db() as c:
                row=lambda:tuple(c.execute("SELECT outcome,reason FROM material_events WHERE kind='grade' AND operation=?",(mode,)).fetchone())
                self.assertEqual(row(),('failed','grade_interrupted'))
                c.execute("UPDATE assessments SET status='grading' WHERE id=?",(mode,))
                c.execute("UPDATE assessments SET status='completed' WHERE id=?",(mode,))
                self.assertEqual(row(),('ok',None))

    def test_reason_and_snapshot_compatibility(self):
        self.record('delete','d','failed')
        self.record('export','e','cancelled')
        self.record('quiz','q','unknown')
        key=log.generate(self.request)
        result=log.detail(key)
        self.assertEqual({r['reason'] for r in result['entries']},
            {'删除清理未完成','本人取消导出','出题结果未确认'})
        self.assertIn('删除清理未完成',log.markdown(result))
        with storage.db() as c:
            with self.assertRaises(ValueError):log.record(c,self.doc,'export','x','failed','PRIVATE_PATH')
            row=dict(c.execute('SELECT * FROM material_logs WHERE id=?',(key,)).fetchone())
            old=json.loads(row['snapshot'])
            for e in old:e.pop('reason')
            row['snapshot']=json.dumps(old)
            c.execute('UPDATE material_logs SET snapshot=?,digest=?',(row['snapshot'],log.digest(row)))
        self.assertEqual({r['reason'] for r in log.detail(key)['entries']},{'未记录具体原因'})

    def test_search_logs_distinct_hits_without_activity(self):
        before=progress.get_summary()
        with storage.db() as c:
            for _ in range(2):log.search(c,[{'document_id':self.doc,'text':'PRIVATE'}]*3,'one')
            log.search(c,[],'no-hit')
        rows=storage.allrows('SELECT * FROM material_events')
        self.assertEqual([(r['kind'],r['document_id']) for r in rows],[('search',self.doc)])
        self.assertNotIn('PRIVATE',str(rows))
        self.assertEqual(progress.get_summary(),before)
        self.assertFalse(storage.allrows('SELECT * FROM study_sessions'))

    def test_upgrade_preserves_events_and_replaces_old_trigger(self):
        with storage.db() as c:
            c.execute('DROP TRIGGER trace_grade')
            c.execute("""CREATE TRIGGER trace_grade AFTER UPDATE OF status ON assessments
                       BEGIN SELECT RAISE(ABORT,'old trigger'); END""")
            c.execute("""INSERT INTO assessments(id,document_id,status,question_count,request_id,created_at,submitted_at)
                       VALUES('old',?,'save_pending',5,'req','2020','2020')""",(self.doc,))
            log.record(c,self.doc,'grade','old','failed')
            log.initialize(c)
            log.initialize(c)
            self.assertEqual(tuple(c.execute("SELECT outcome,reason FROM material_events WHERE kind='grade'").fetchone()),
                             ('unknown','save_pending'))
            c.execute("UPDATE assessments SET status='grading'")
            c.execute("UPDATE assessments SET status='save_pending'")
            self.assertEqual(tuple(c.execute("SELECT outcome,reason FROM material_events WHERE kind='grade'").fetchone()),
                             ('unknown','save_pending'))
            c.execute("UPDATE assessments SET status='completed'")
            self.assertEqual([tuple(row) for row in c.execute("SELECT outcome,reason FROM material_events WHERE kind='grade'")],[('ok',None)])

    def test_migrate_old_event_schema_without_changing_frozen_logs(self):
        self.record('export','old','failed')
        key=log.generate(self.request)
        frozen=storage.one('SELECT * FROM material_logs')
        with storage.db() as c:
            for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'trace_%'").fetchall():
                c.execute('DROP TRIGGER '+r[0])
            c.execute('ALTER TABLE material_events DROP COLUMN reason')
            log.initialize(c)
            log.initialize(c)
        self.assertEqual(storage.one('SELECT * FROM material_logs'),frozen)
        self.assertEqual(log.detail(key)['entries'][0]['reason'],'原件读取或保存失败')
        self.assertEqual(storage.one("SELECT count(*) AS n FROM material_events")['n'],1)

    def test_retry_preserves_first_date_and_freezes_outcomes(self):
        self.record(outcome='failed')
        first=log.generate(self.request)
        with storage.db() as c:log.record(c,self.doc,'question','op','ok')
        self.assertEqual(log.generate(self.request),first)
        self.assertEqual(log.detail(first)['entries'][0]['outcome'],'失败')
        second=log.detail(log.generate(dict(self.request,request_id=uuid.uuid4().hex)))
        self.assertEqual([x['outcome'] for x in second['entries']],['成功'])
        self.assertEqual(second['entries'][0]['time'],'2020-01-21 20:00:00')
        with self.assertRaises(ValueError):log.generate(dict(self.request,start_date='2020-01-02'))

    def test_unknown_cancelled_and_success(self):
        for status in log.STATES:self.record(key=status,outcome=status)
        result=log.detail(log.generate(self.request))
        self.assertEqual({x['outcome'] for x in result['entries']},set(log.STATES.values()))

    def test_no_general_no_duplicate_multi_source(self):
        with storage.db() as c:
            items=[dict(document_id=self.doc,text='PRIVATE_CONTENT')]*2
            log.question(c,'chat','PRIVATE_QUESTION','general',None,items,'ok')
            self.assertFalse(c.execute('SELECT * FROM material_events').fetchall())
            for state in ('unknown','ok'):log.question(c,'chat','PRIVATE_QUESTION','all',None,items,state)
            rows=[dict(x) for x in c.execute('SELECT * FROM material_events')]
        self.assertEqual(len(rows),1)
        self.assertNotIn('PRIVATE_',str(rows))

    def test_empty_and_boundaries(self):
        self.record(date='2020-01-31T16:00:00+00:00')
        with self.assertRaisesRegex(ValueError,'暂无资料'):log.generate(self.request)
        self.assertFalse(storage.allrows('SELECT * FROM material_logs'))
        self.record('source','op2',date='2019-12-31T16:00:00+00:00')
        self.assertEqual(len(log.detail(log.generate(self.request))['entries']),1)

    def test_anonymize_previous_export_and_no_filename_at_rest(self):
        self.record()
        key=log.generate(self.request)
        self.assertNotIn('private',storage.one('SELECT snapshot FROM material_logs')['snapshot'])
        storage.update_doc(self.doc,status='delete_failed')
        text=log.markdown(log.detail(key))
        self.assertNotIn('private',text)
        self.assertIn('已删除资料',text)
        self.assertNotIn(self.doc,text)

    def test_snapshot_integrity(self):
        self.record()
        key=log.generate(self.request)
        with storage.db() as c:c.execute("UPDATE material_logs SET snapshot='[]'")
        with self.assertRaisesRegex(ValueError,'校验'):log.detail(key)

    def test_failed_generation_reuses_snapshot(self):
        self.record()
        with mock.patch.object(log,'unpack',side_effect=ValueError('fixture')):
            key=log.generate(self.request)
        self.assertEqual(log.detail(key)['status'],'error')
        self.record('grade','different')
        log.finish(key)
        self.assertEqual(len(log.detail(key)['entries']),1)

    def test_assessment_lifecycle_no_repeated_grades(self):
        with storage.db() as c:
            c.execute("""INSERT INTO assessments(id,document_id,status,question_count,request_id,created_at)
                       VALUES('a',?,'generating',5,'r','2020')""",(self.doc,))
            for status in ('error','generating','ready'):
                c.execute('UPDATE assessments SET status=?',(status,))
            c.execute("UPDATE assessments SET draft_version=1,draft_json='PRIVATE_ANSWER'")
            c.execute("UPDATE assessments SET status='submitted',submitted_at='2020-01-02'")
            for status in ('grading','save_pending','completed'):
                c.execute('UPDATE assessments SET status=?',(status,))
        rows=storage.allrows('SELECT * FROM material_events')
        self.assertNotIn('PRIVATE_ANSWER',str(rows))
        self.assertEqual(len(rows),4)
        self.assertEqual({x['kind']:x['outcome'] for x in rows},dict(quiz='ok',answer='ok',submit='ok',grade='ok'))
