from _support import TEMP
from unittest import TestCase,mock
from backend.services import online_policy as policy
import llm,urllib.error

class ApprovalTests(TestCase):
    def setUp(self):
        self.config=dict(api_key='fixture-not-secret',base_url='http://127.0.0.1:1',model='fixture')
        self.path='/conversations/'+'a'*32+'/messages'
        self.body={'scope':'general','message':'synthetic prompt','request_id':'test'}
        self.grants=policy.Approvals()
        for name,value in [('get_llm_config',self.config),('one',{'last':0})]:
            change=mock.patch.object(policy,name,return_value=value)
            change.start()
            self.addCleanup(change.stop)

    def issue(self):
        preview=self.grants.preview(self.path,self.body)
        self.assertNotIn(self.config['api_key'],str(preview))
        self.assertNotIn(self.body['message'],str(self.grants.pending))
        return dict(self.body,approval=preview['ticket'])

    def test_single_use(self):
        req=self.issue()
        self.grants.consume(self.path,req)
        with self.assertRaises(ValueError):self.grants.consume(self.path,req)

    def test_cancel_then_send(self):
        req=self.issue()
        self.grants.cancel(req['approval'])
        with self.assertRaises(ValueError):self.grants.consume(self.path,req)

    def test_expiry(self):
        req=self.issue()
        with mock.patch.object(policy,'monotonic',return_value=10**20):
            with self.assertRaises(ValueError):self.grants.consume(self.path,req)

    def test_provider_changed(self):
        req=self.issue()
        self.config['base_url']='http://127.0.0.1:2'
        with self.assertRaises(ValueError):self.grants.consume(self.path,req)

    def test_general_never_reads_materials(self):
        with mock.patch.object(policy,'allrows',side_effect=AssertionError()):
            self.grants.consume(self.path,self.issue())
            with self.assertRaises(ValueError):
                self.grants.preview(self.path,dict(self.body,document_id='other'))

    def test_other_conversation(self):
        req=self.issue()
        with self.assertRaises(ValueError):self.grants.consume(self.path.replace('a'*32,'b'*32),req)

    def test_chat_timeout_not_retried(self):
        with mock.patch.object(llm,'get_llm_config',return_value=self.config),mock.patch.object(
                llm.urllib.request,'urlopen',side_effect=TimeoutError()) as send:
            with self.assertRaises(TimeoutError):llm.answer('test',[],[],'general')
            self.assertEqual(send.call_count,1)

    def test_account_limit_not_timeout(self):
        with mock.patch.object(llm,'get_llm_config',return_value=self.config),mock.patch.object(
                llm.urllib.request,'urlopen',side_effect=urllib.error.HTTPError('',402,'billing',{},None)):
            with self.assertRaisesRegex(ValueError,'额度'):llm.answer('test',[],[],'general')
