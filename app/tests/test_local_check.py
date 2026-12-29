"""Offline, synthetic checks. A probe may read data but must not write or echo it."""
from _support import TEMP
from contextlib import closing,redirect_stdout
from io import StringIO
import hashlib
import sqlite3
from types import SimpleNamespace
from unittest import TestCase,mock
import uuid
import local_check as lc

class LocalCheckTests(TestCase):
    def setUp(self):
        self.root=TEMP/uuid.uuid4().hex
        self.data=self.root/'data'
        (self.data/'uploads').mkdir(parents=True)
        self.key=uuid.uuid4().hex
        self.file=self.data/'uploads'/(self.key+'.txt')
        self.file.write_text('PRIVATE_DOCUMENT','utf8')
        self.path=self.data/'learning.db'
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
              CREATE TABLE documents(id,path,size,status,model_version);
              CREATE TABLE chunks(document_id,id,text);
              CREATE TABLE assessments(status,result_json,answers_json);
              CREATE TABLE messages(role,status);
              CREATE TABLE weekly_reports(status);
              CREATE TABLE material_logs(status);
            """)
            db.execute("INSERT INTO documents VALUES(?,?,?,'ready','test')",(self.key,str(self.file),self.file.stat().st_size))
            db.execute("INSERT INTO chunks VALUES(?,'fragment','PRIVATE_TEXT')",(self.key,))
            db.commit()

    def check(self,section,**kwargs):
        result=lc.check(section,self.data,**kwargs)
        for token in [self.key,'PRIVATE_',str(self.root)]:
            self.assertNotIn(token,str(result))
        return result

    def test_read_only_does_not_create_or_edit_files(self):
        def snapshot():
            return {p:hashlib.sha256(p.read_bytes()).digest() for p in self.root.rglob('*') if p.is_file()}
        before=snapshot()
        for section in lc.LABELS:
            self.check(section,config=lambda:False,index=lambda *_:True,network=False)
        self.assertEqual(snapshot(),before)
        folder=self.root/'missing'
        for key in ('tasks','files','search','storage'):
            self.assertEqual(lc.check(key,folder)['state'],'unknown')
        self.assertFalse(folder.exists())

    def test_offline_text_and_index_are_independent(self):
        self.assertEqual(self.check('network',network=False)['state'],'attention')
        self.assertEqual(self.check('text')['state'],'checked')
        probe=mock.Mock(return_value=True)
        self.assertEqual(self.check('search',index=probe)['state'],'checked')
        probe.assert_called_once_with('fragment',self.key,'test')
        self.assertEqual(self.check('search',index=lambda *_:False)['state'],'attention')
        self.assertEqual(self.check('search')['state'],'unknown')
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DELETE FROM chunks");db.commit()
        self.assertEqual(self.check('text')['state'],'attention')
        self.assertEqual(self.check('search',index=lambda *_:True)['state'],'empty')

    def test_configuration_and_storage_obstacles(self):
        self.assertEqual(self.check('config',config=lambda:False)['state'],'attention')
        self.assertEqual(self.check('config',config=lambda:True)['state'],'checked')
        with mock.patch.object(lc.shutil,'disk_usage',return_value=SimpleNamespace(free=1)):
            self.assertIn('空间不足',self.check('storage')['fact'])
        with mock.patch.object(lc.os,'access',return_value=False):
            self.assertIn('权限',self.check('storage')['fact'])
        with mock.patch.object(lc.shutil,'disk_usage',side_effect=PermissionError('PRIVATE_PATH')):
            self.assertEqual(self.check('storage')['state'],'unknown')

    def test_result_unknown_and_pending_grade_are_separate(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""INSERT INTO messages VALUES ('user','unknown');
                INSERT INTO assessments VALUES('save_pending','PRIVATE_GRADES','PRIVATE_ANSWERS');
                INSERT INTO assessments VALUES('submitted',null,'PRIVATE_ANSWERS');
                INSERT INTO weekly_reports VALUES('generating');""")
        result=self.check('tasks')
        self.assertEqual(result['state'],'attention')
        for phrase in ['问答 1','已交待评 1','评分待保存 1','周报与日志 1']:self.assertIn(phrase,result['fact'])
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""UPDATE messages SET status='done';UPDATE assessments SET status='completed';
                                UPDATE weekly_reports SET status='completed';""")
        self.assertEqual(self.check('tasks')['state'],'checked')

    def test_unreadable_and_restored(self):
        self.assertEqual(self.check('files')['state'],'checked')
        self.file.write_bytes(b'')
        self.assertEqual(self.check('files')['state'],'attention')
        self.file.write_text('PRIVATE_DOCUMENT','utf8')
        self.assertEqual(self.check('files')['state'],'checked')

    def test_failure_does_not_leak_or_prevent_other_steps(self):
        self.assertEqual(self.check('search',index=mock.Mock(side_effect=RuntimeError('PRIVATE_KEY')))['state'],'unknown')
        self.assertEqual(self.check('files')['state'],'checked')
        self.assertEqual(self.check('network')['state'],'unknown')

    def test_standalone_rejects_invalid_provider_fields(self):
        for key,value in [('LLM_BASE_URL','http://invalid.example'),('LLM_MODEL','spaces in model')]:
            out=StringIO()
            with mock.patch.dict(lc.os.environ,{'LLM_API_KEY':'PRIVATE_KEY',key:value},clear=True),redirect_stdout(out):
                lc.standalone(self.root)
            self.assertIn('配置缺失或格式不完整',out.getvalue())
            self.assertNotIn('PRIVATE',out.getvalue())

    def test_launcher_without_app_and_no_secrets(self):
        (self.root/'.env').write_text('LLM_API_KEY=PRIVATE_SECRET\n','utf8')
        out=StringIO()
        with mock.patch.dict(lc.os.environ,{},clear=True),redirect_stdout(out):
            lc.standalone(self.root)
        text=out.getvalue()
        self.assertIn('缺少',text)
        self.assertIn('LOCAL_RECOVERY.md',text)
        self.assertNotIn('PRIVATE',text)
        self.assertNotIn(str(self.root),text)
        self.assertIn('独立检查未连接',text)
        with self.assertRaises(ValueError):lc.standalone(self.root,'../private')
