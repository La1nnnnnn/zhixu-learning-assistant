"""Only synthetic fixtures under the temporary public test root."""
from _support import TEMP
from hashlib import sha256
from unittest import TestCase, mock
from uuid import uuid4
from flask import Flask
import storage
from backend.models.database import initialize_learning_schema
from backend.services import materials, material_log as log
from backend.routes.export_routes import bp


class ExportTests(TestCase):
    def setUp(self):
        root=TEMP/uuid4().hex
        root.mkdir()
        for module in (storage,materials):
            patch=mock.patch.object(module,'DATA',root)
            patch.start()
            self.addCleanup(patch.stop)
        storage.initialize()
        initialize_learning_schema()
        materials.initialize()
        self.doc=uuid4().hex
        self.data=b'\x00synthetic\r\n\xff'
        self.sha=sha256(self.data).hexdigest()
        self.file=root/'uploads'/(self.doc+'.png')
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_bytes(self.data)
        with storage.db() as c:
            log.initialize(c)
            c.execute("""INSERT INTO documents(id,name,path,sha,size,status,stage,created_at)
                VALUES(?,'synthetic.png',?,?,?,'view_only','ok','2020-01-01')""",
                (self.doc,str(self.file),self.sha,len(self.data)))
            c.execute("""INSERT INTO weekly_reports(id,status,period_start,period_end,stats_snapshot,content,created_at)
                VALUES('old','completed','2020-01-01T00:00:00Z','2020-01-02T00:00:00Z','{}','旧记录 42%','2020-01-03')""")
            log.record(c,self.doc,'source','example','ok')
            c.execute("UPDATE material_events SET occurred='2020-01-01T12:00:00Z'")
        self.key=log.generate(dict(period='custom',start_date='2020-01-01',end_date='2020-01-02',request_id=uuid4().hex))
        self.op=uuid4().hex
        self.route='original/'+self.doc
        app=Flask(__name__)
        app.register_blueprint(bp)
        app.register_error_handler(ValueError,lambda error:(str(error),400))
        self.client=app.test_client()

    def call(self,step,**body):
        return self.client.post('/api/exports/'+self.route+'/'+step,json={'operation':self.op,**body})

    def preview(self):
        result=self.call('preview')
        self.assertEqual(result.status_code,200)
        return result.get_json()

    def test_binary_export_and_one_operation(self):
        info=self.preview()
        self.assertEqual(info['filename'],'synthetic.png')
        self.assertNotIn(str(self.file.parent),str(info))
        for result in ('failed','failed'):
            self.assertEqual(self.call('result',result=result).status_code,200)
        response=self.call('content',version=info['version'],confirmed=True)
        self.assertEqual(response.data,self.data)
        self.assertEqual(self.call('result',result='ok',digest='wrong').status_code,400)
        self.assertEqual(self.call('result',result='ok',digest=info['digest']).status_code,200)
        self.assertEqual(storage.allrows("SELECT outcome FROM material_events WHERE kind='export'"),[dict(outcome='ok')])

    def test_receipt_requires_content_and_allows_replay(self):
        info=self.preview()
        for state in ('cancelled','failed'):
            self.assertEqual(self.call('result',result=state).status_code,200)
            self.assertEqual(self.call('result',result='ok',digest=self.sha).status_code,400)
        self.assertEqual(self.call('result',result='failed',reason='PRIVATE').status_code,400)
        self.assertEqual(self.call('content',confirmed=True,version=info['version']).status_code,200)
        for _ in range(2):self.assertEqual(self.call('result',result='ok',digest=self.sha).status_code,200)
        self.assertEqual(storage.allrows("SELECT outcome,reason FROM material_events WHERE kind='export'"),
                         [dict(outcome='ok',reason=None)])

    def test_preview_is_not_confirmation(self):
        for self.route in ('original/'+self.doc,'weekly/old','log/'+self.key):
            version=self.preview()['version']
            self.assertEqual(self.call('content',version=version).status_code,400)
            self.assertEqual(self.call('content',version=version,confirmed=True,operation=uuid4().hex).status_code,409)
        self.assertFalse(storage.allrows("SELECT * FROM material_events WHERE kind='export'"))

    def test_integrity_and_missing(self):
        version=self.preview()['version']
        self.file.write_bytes(b'x'*len(self.data))
        self.assertEqual(self.call('content',version=version,confirmed=True).status_code,400)
        storage.update_doc(self.doc,status='deleted')
        self.assertEqual(self.call('preview').status_code,400)

    def test_log_delete_invalidates_content_and_check(self):
        self.route='log/'+self.key
        old=self.preview()
        self.assertIn('synthetic.png',old['text'])
        storage.update_doc(self.doc,status='deleting')
        for step in ('check','content'):
            self.assertEqual(self.call(step,version=old['version'],confirmed=True).status_code,409)
        new=self.preview()
        self.assertNotIn('synthetic.png',new['text'])
        self.assertIn('已删除资料',new['text'])
        self.assertEqual(self.call('content',version=new['version'],confirmed=True).data,new['text'].encode())

    def test_legacy_report_is_unchanged(self):
        self.route='weekly/old'
        before=storage.one('SELECT * FROM weekly_reports')
        info=self.preview()
        self.assertIn('旧规则',info['scope'])
        self.assertTrue(info['filename'].endswith('.md'))
        self.assertEqual(self.call('content',version=info['version'],confirmed=True).data,before['content'].encode())
        self.assertEqual(storage.one('SELECT * FROM weekly_reports'),before)

    def test_period_or_body_change_or_incomplete(self):
        self.route='weekly/old'
        for column in ('period_end','content'):
            version=self.preview()['version']
            with storage.db() as c:
                c.execute(f"UPDATE weekly_reports SET {column}='2020-01-04T00:00:00Z'")
            self.assertEqual(self.call('content',version=version,confirmed=True).status_code,409)
        with storage.db() as c:c.execute("UPDATE weekly_reports SET status='generating'")
        self.assertEqual(self.call('preview').status_code,400)

    def test_no_diagnostic_or_unrelated_export(self):
        self.route='diagnostic/old'
        self.assertEqual(self.call('preview').status_code,400)
