from _support import TEMP
from unittest import TestCase,mock
from pathlib import Path
import json,uuid
import storage
from backend.models.database import initialize_learning_schema
from backend.services import materials as m,assessment_service as quizzes


class Index:
    def __init__(self):
        self.docs={'learning-old':True,'learning-new':True,'other':True}
        self.calls=[]
        self.fail=False
    def list_collections(self):
        return list(self.docs)
    def get_collection(self,name,embedding_function):
        self.current=name
        return self
    def delete(self,where):
        self.calls.append(self.current)
        if self.fail:raise PermissionError()
        self.docs[self.current]=False
    def get(self,**kw):return {'ids':['remaining'] if self.docs[self.current] else []}


class MaterialTests(TestCase):
    def setUp(self):
        self.base=TEMP/uuid.uuid4().hex
        for sub in ['uploads','jobs']:(self.base/sub).mkdir(parents=True)
        for mod in [m,storage]:
            item=mock.patch.object(mod,'DATA',self.base)
            item.start()
            self.addCleanup(item.stop)
        storage.initialize()
        initialize_learning_schema()
        m.initialize()
        self.doc=uuid.uuid4().hex
        self.op=uuid.uuid4().hex
        self.path=self.base/'uploads'/(self.doc+'.txt')
        self.path.write_text('seed')
        self.job=self.base/'jobs'/self.doc
        self.job.mkdir()
        self.index=Index()
        with storage.db() as c:
            c.execute("""INSERT INTO documents(id,name,path,sha,size,status,stage,created_at)
                      VALUES(?,?,?,'original',4,'ready','ready','today')""",(self.doc,'private.txt',str(self.path)))
            c.execute("INSERT INTO chunks VALUES(?,?,?,'here','text')",(self.doc+'-0',self.doc,'original'))
            c.execute("INSERT INTO learning_progress(document_id,notes,updated_at) VALUES(?,'note','today')",(self.doc,))
    def start(self,retry=False):
        return m.start(self.doc,self.op,retry)
    def clean(self,retry=False):
        return m.cleanup(self.index,self.doc,*self.start(retry))

    def test_retry_keeps_completed_steps(self):
        with mock.patch.object(m.shutil,'rmtree',side_effect=PermissionError()):
            state=self.clean()
        self.assertEqual(state['status'],'delete_failed')
        self.assertEqual(state['remaining'],['解析缓存','应用内文件'])
        self.assertEqual(storage.allrows('SELECT * FROM chunks'),[])
        self.assertIsNone(m.start(self.doc,uuid.uuid4().hex,True))
        self.assertIsNone(self.start())
        self.assertEqual(self.clean(True)['status'],'deleted')
        self.assertEqual(self.index.calls,['learning-old','learning-new'])
        self.assertTrue(self.index.docs['other'])
        self.assertFalse(self.job.exists() or self.path.exists())
        self.assertEqual(storage.one('SELECT notes FROM learning_progress')['notes'],'note')

    def test_crash_before_cleanup(self):
        self.start()
        self.assertIsNone(self.start(True))
        m.initialize()
        self.assertEqual(m.state(self.doc)['status'],'delete_failed')
        self.assertEqual(self.clean(True)['status'],'deleted')
        self.assertIsNone(self.start(True))

    def test_path_outside_uploads_is_never_unlinked(self):
        original=self.base/'original.txt'
        original.write_text('user original')
        storage.update_doc(self.doc,path=str(original))
        self.assertEqual(self.clean()['remaining'],['应用内文件'])
        self.assertEqual(original.read_text(),'user original')
        self.assertTrue(self.path.exists())

    def test_vector_failure_does_not_claim_success(self):
        self.index.fail=True
        self.assertEqual(self.clean()['status'],'delete_failed')
        self.assertTrue(self.path.exists())
        self.index.fail=False
        self.assertEqual(self.clean(True)['status'],'deleted')

    def test_scope_missing_document_and_corrupt_references(self):
        ref=dict(document_id=self.doc,source_id='S1',text='private',filename='private.txt')
        raw=json.dumps([ref])
        self.assertEqual(m.visible_sources(raw),[ref])
        for value in [m.visible_sources(raw,'document','other'),m.visible_sources(raw,'general'),
                      m.visible_sources('bad json'),m.visible_sources('[null]')]:
            self.assertEqual(value,[{'source_id':'S1','deleted':True}])
        storage.update_doc(self.doc,status='parsing')
        self.assertNotIn('private',str(m.visible_sources(raw)))
        with self.assertRaises(ValueError):self.start()

    def test_block_grading_preserve_submitted_answers(self):
        with storage.db() as c:
            c.execute("""INSERT INTO assessments(id,document_id,status,question_count,request_id,created_at,
                         phase,answers_json,source_snapshot) VALUES('quiz',?,'grading',5,'request','today',
                         'grading','{"q":"answer"}',?)""",
                      (self.doc,json.dumps([dict(source_id=self.doc+'-0',text='private')])))
        with self.assertRaises(ValueError):self.start()
        quizzes.recover()
        self.clean()
        with mock.patch.object(quizzes,'structured_call') as spy:
            with self.assertRaisesRegex(ValueError,'依据'):quizzes.retry('quiz')
            quizzes.grade('quiz')
            spy.assert_not_called()
        q=storage.one('SELECT * FROM assessments')
        self.assertIsNone(q['score'])
        self.assertEqual(q['answers_json'],'{"q":"answer"}')
        self.assertNotIn('private',q['source_snapshot'])

    def test_no_verbatim_source_in_answer(self):
        text='这里是一段独立的原文，不应在删除后继续显示在旧对话的引用中。'
        items=[dict(document_id=self.doc,text=text,filename='private.txt')]
        result=m.strip_quotes('分析结果：private.txt 的例子「'+text[2:-3]+'」',items,self.doc)
        self.assertIn('分析结果',result)
        self.assertNotIn('private',result)
        self.assertNotIn('删除后',result)

    def mixed_quiz(self,status='completed'):
        other=uuid.uuid4().hex
        refs=[x+'-0' for x in (self.doc,other)]
        snapshot=json.dumps([dict(source_id=ref,text='raw'+ref) for ref in refs])
        with storage.db() as c:
            c.execute("""INSERT INTO documents(id,name,path,sha,size,status,stage,created_at)
                         VALUES(?,'b.txt','other','b',4,'ready','ready','today')""",(other,))
            c.execute("""INSERT INTO assessments(id,document_id,status,question_count,request_id,created_at,source_snapshot,score)
                         VALUES('mix',?,?,2,'req','today',?,75)""",(self.doc,status,snapshot))
            for i,ref in enumerate(refs,1):
                c.execute("""INSERT INTO assessment_questions(id,assessment_id,ordinal,question_type,content,
                          options,reference_answer,rubric,source_refs,difficulty,user_answer,feedback)
                          VALUES(?,'mix',?,'single',?,'{"A":"example"}','A','["hint"]',?,'easy','mine','why')""",
                          (str(i),i,'question'+str(i),json.dumps([ref])))

    def test_keep_quiz_by_default(self):
        self.mixed_quiz()
        self.start()
        self.assertEqual(storage.one("SELECT content FROM assessment_questions WHERE id='1'")['content'],'question1')

    def test_clear_only_linked_questions(self):
        self.mixed_quiz()
        second="SELECT * FROM assessment_questions WHERE id='2'"
        before=storage.one(second)
        m.start(self.doc,self.op,False,True)
        self.assertEqual(storage.one(second),before)
        q=storage.one("SELECT * FROM assessment_questions WHERE id='1'")
        self.assertEqual([q[k] for k in ('content','options','reference_answer','rubric','feedback','user_answer')],
                         ['关联题目已清理','{}','已清理','[]',None,'mine'])
        self.assertEqual(storage.one('SELECT score FROM assessments')['score'],75)
        self.assertEqual(storage.one('SELECT notes FROM learning_progress')['notes'],'note')

    def test_pending_save_rolls_back_opt_in(self):
        self.mixed_quiz('save_pending')
        with self.assertRaisesRegex(ValueError,'待保存'):
            m.start(self.doc,self.op,False,True)
        self.assertEqual(storage.one("SELECT status FROM documents WHERE id=?",(self.doc,))['status'],'ready')
        self.assertEqual(storage.one('SELECT count(*) AS n FROM chunks')['n'],1)
        self.assertEqual(storage.allrows('SELECT * FROM material_deletions'),[])

    def test_redaction_across_page_boundaries(self):
        raw=json.dumps([dict(source_id='S1',document_id=self.doc,text='old private source')])
        with storage.db() as c:
            c.execute("INSERT INTO conversations(id,title,created_at) VALUES('chat','Test','today')")
            c.executemany("""INSERT INTO messages(conversation_id,request_id,role,content,sources,scope,created_at)
                          VALUES('chat',?,'assistant','old private source',?,'all','today')""",
                          [(str(i),raw) for i in range(305)])
        self.clean()
        rows=storage.allrows('SELECT content,sources FROM messages')
        self.assertEqual(len(rows),305)
        self.assertTrue(all('old private' not in str(r) and json.loads(r['sources'])[0]['deleted'] for r in rows))

    def test_restore_missing_active_source_refused(self):
        from data_backup import _relocate_documents
        self.path.unlink()
        with self.assertRaisesRegex(ValueError,'missing an uploaded'):
            _relocate_documents(self.base/'learning.db',str(self.base),self.base/'target')

    def test_restore_missing_unverified_delete_refused(self):
        from data_backup import _relocate_documents
        self.start()
        storage.update_doc(self.doc,status='delete_failed')
        self.path.unlink()
        with self.assertRaisesRegex(ValueError,'missing an uploaded'):
            _relocate_documents(self.base/'learning.db',str(self.base),self.base/'target')

    def test_failed_final_commit_restores_to_retryable_record(self):
        from data_backup import _relocate_documents
        with storage.db() as c:
            c.execute("""CREATE TRIGGER interrupt_upload BEFORE UPDATE ON material_deletions
                         WHEN NEW.pending='[]' BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        state=self.clean()
        self.assertEqual(state['status'],'delete_failed')
        self.assertEqual(state['remaining'],['应用内文件'])
        self.assertFalse(self.path.exists())
        with storage.db() as c:
            c.execute('DROP TRIGGER interrupt_upload')
        dest=self.base/'restored'
        (dest/'uploads').mkdir(parents=True)
        self.assertEqual(_relocate_documents(self.base/'learning.db',str(self.base),dest),1)
        self.assertEqual(m.state(self.doc),state)
        with mock.patch.object(m,'DATA',dest):
            self.assertEqual(self.clean(True)['status'],'deleted')
        self.assertEqual(self.index.calls,['learning-old','learning-new'])

    def test_restore_deleting_only_final_step_can_be_resumed(self):
        from data_backup import _relocate_documents
        self.start()
        self.path.unlink()
        with storage.db() as c:
            c.execute('UPDATE material_deletions SET pending=?',(json.dumps(['upload']),))
        dest=self.base/'target'
        self.assertEqual(_relocate_documents(self.base/'learning.db',str(self.base),dest),1)
        self.assertEqual(m.state(self.doc)['status'],'delete_failed')
        self.assertEqual(m.state(self.doc)['operation'],self.op)
        self.assertEqual(storage.one('SELECT path FROM documents')['path'],str(dest/'uploads'/self.path.name))
        (dest/'uploads').mkdir(parents=True)
        with mock.patch.object(m,'DATA',dest):
            self.assertEqual(self.clean(True)['status'],'deleted')
        self.assertEqual(self.index.calls,[])
