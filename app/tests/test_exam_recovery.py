"""Exercise transport and durable recovery without a live model or credentials."""
from _support import TEMP
from unittest import TestCase,mock
import uuid,urllib.error
import storage,llm
from backend.models.database import initialize_learning_schema
from backend.services import assessment_service as exam


class TransportTests(TestCase):
    def check_transport(self,role,error,outcome):
        settings={'model':'sample','api_key':'fixture','base_url':'http://127.0.0.1:1'}
        with mock.patch.object(llm,'get_llm_config',return_value=settings), \
             mock.patch.object(llm.urllib.request,'urlopen',side_effect=error) as send, \
             mock.patch('time.sleep') as wait:
            with self.assertRaises(outcome):llm.structured_call(role,{})
            self.assertEqual(send.call_count,1)
            wait.assert_not_called()

    def test_preview_and_creation_agree_on_quiz_size(self):
        from flask import Flask
        from backend.routes import assessment_routes as routes
        from backend.services import online_policy as policy
        app=Flask(__name__)
        approvals=app.extensions['approvals']=policy.Approvals()
        doc=dict(id='doc',name='sample',sha='abc',reading_version='v')
        config=dict(base_url='https://example.invalid',model='fake')
        patch=mock.patch.object(policy.selection,'resolve',return_value=[doc])
        patch.start()
        self.addCleanup(patch.stop)
        for value in (None,5,8,10,15):
            payload=dict(document_id='doc',confirmed=True,request_id='req')
            if value is not None:payload['question_count']=value
            expected=value or 5
            with self.subTest(value=value),mock.patch.object(policy,'get_llm_config',return_value=config), \
                 mock.patch.object(policy,'one',return_value=doc),mock.patch.object(routes,'one',return_value=doc), \
                 mock.patch.object(routes,'generate_assessment',return_value='quiz') as generate:
                preview=approvals.preview('/assessments',payload)
                self.assertIn(f'生成 {expected} 道题',preview['scope'])
                with app.test_request_context(json=dict(payload,approval=preview['ticket'])):
                    self.assertEqual(routes.create()[1],202)
                generate.assert_called_once_with('doc',expected,'req','{"doc":"v"}')

    def test_no_replay_on_timeout(self):
        for role in ('grading','quiz','report'):
            self.check_transport(role,TimeoutError(),TimeoutError)

    def test_ambiguous_gateway(self):
        self.check_transport('grading',urllib.error.HTTPError('',504,'timeout',{},None),TimeoutError)

    def test_explicit_rejection(self):
        self.check_transport('quiz',urllib.error.HTTPError('',401,'auth',{},None),ValueError)


class RecoveryTests(TestCase):
    def setUp(self):
        path=TEMP/uuid.uuid4().hex
        path.mkdir()
        change=mock.patch.object(storage,'DATA',path)
        change.start()
        self.addCleanup(change.stop)
        storage.initialize()
        initialize_learning_schema()
        with storage.db() as c:
            c.execute("""INSERT INTO documents(id,name,path,sha,size,status,stage,created_at)
                         VALUES('doc','name','path','abc',1,'ready','done','today')""")

    def add(self,status,stage):
        with storage.db() as c:
            c.execute("""INSERT INTO assessments(id,request_id,document_id,status,question_count,
                      created_at,remote_state,operation_id) VALUES('a','req','doc',?,5,'today',?,'op')""",(status,stage))

    def recovered(self):
        exam.recover()
        exam.recover()
        return storage.one('SELECT * FROM assessments')

    def test_never_sent_grade_returns_to_confirmation(self):
        self.add('grading','prepared')
        self.assertEqual(self.recovered()['status'],'submitted')

    def test_unknown_generation_keeps_id(self):
        self.add('generating','sent')
        row=self.recovered()
        self.assertEqual((row['status'],row['operation_id']),('unknown','op'))
        with mock.patch.object(exam,'launch') as run:
            self.assertEqual(exam.generate_assessment('doc',5,'req'),'a')
            with self.assertRaises(ValueError):exam.generate_assessment('doc',8,'req')
            run.assert_not_called()

    def test_legacy_error_not_retryable(self):
        self.add('error',None)
        initialize_learning_schema()
        self.assertEqual(self.recovered()['status'],'unknown')

    def test_legacy_completed_zero_preserved(self):
        self.add('completed',None)
        with storage.db() as c:c.execute("UPDATE assessments SET score=0, grading_policy='required-v1'")
        initialize_learning_schema()
        row=self.recovered()
        self.assertEqual((row['status'],row['score'],row['grading_policy']),('completed',0,'required-v1'))

    def test_reject_invalid_option_and_duplicate_key(self):
        questions=[dict(id='q',ordinal=1,question_type='boolean',options='{"A":"yes","B":"no"}')]
        with mock.patch.object(exam,'allrows',return_value=questions):
            row={'id':'a','question_count':1}
            for values in (['C'],['A','B'],[' '],[]):
                with self.assertRaises(ValueError):
                    exam.normalize_answers(row,[dict(question_id='q',user_answer=v) for v in values],True)
