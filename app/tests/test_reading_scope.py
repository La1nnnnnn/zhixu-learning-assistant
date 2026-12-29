"""AC40–42: synthetic libraries, simulated file lengths and offline OCR."""
from _support import TEMP
from unittest import TestCase,mock
from types import SimpleNamespace
import uuid,json
from PIL import Image
import storage,ingestion
from backend.models.database import initialize_learning_schema
from backend.services import selection,materials,material_log,online_policy,assessment_service

class UploadRules(TestCase):
    def sample(self,name,size):
        stream=mock.Mock()
        stream.tell.return_value=size
        return SimpleNamespace(filename=name,stream=stream)

    def test_exact_and_one_byte_over(self):
        for name,mb in [('input.PNG',20),('photo.jpeg',20),('book.pdf',100),('text.md',100)]:
            with self.subTest(name=name):
                selection.check_files([self.sample(name,mb*1024*1024)])
                with self.assertRaisesRegex(ValueError,str(mb)):
                    selection.check_files([self.sample(name,mb*1024*1024+1)])

    def test_no_truncation(self):
        f=self.sample('file.pdf',512)
        selection.check_files([f]*10)
        with self.assertRaisesRegex(ValueError,'10'):selection.check_files([f]*11)
        with self.assertRaisesRegex(ValueError,'转换'):selection.check_files([self.sample('file.doc',12)])

class SelectionTests(TestCase):
    def setUp(self):
        self.base=TEMP/uuid.uuid4().hex
        (self.base/'jobs').mkdir(parents=True)
        for module in (storage,ingestion):
            patch=mock.patch.object(module,'DATA',self.base)
            patch.start()
            self.addCleanup(patch.stop)
        storage.initialize()
        initialize_learning_schema()
        materials.initialize()
        self.keys=[uuid.uuid4().hex for i in range(11)]
        with storage.db() as c:
            material_log.initialize(c)
            for i,key in enumerate(self.keys):
                c.execute("""INSERT INTO documents(id,name,path,sha,size,status,stage,created_at)
                          VALUES(?,?,?,?,1,'ready','ok','today')""",(key,'doc'+str(i),key,str(i)))
                c.execute("INSERT INTO chunks VALUES(?,?,?,'here','native')",(key+'-0',key,'text'+str(i)))
        self.a,self.b,self.other=self.keys[:3]

    def test_set_bounds_for_both_tasks(self):
        for quiz in (False,True):
            for n in [1,10,11]:
                p=dict(scope='selected',document_ids=self.keys[:n])
                if quiz:p['document_id']=self.a
                if n<=10:self.assertEqual(len(selection.resolve(p,quiz)),n)
                else:
                    with self.assertRaisesRegex(ValueError,'10'):selection.resolve(p,quiz)
        with self.assertRaisesRegex(ValueError,'10'):selection.resolve({'scope':'all'})
        for values in ([],[self.a,self.a],[self.a,'other'],[None],self.a):
            with self.assertRaises(ValueError):selection.resolve(dict(scope='selected',document_ids=values))

    def test_legacy_followup_rebuilds_only_proven_sources(self):
        selected=selection.resolve(dict(scope='document',document_id=self.a))
        source=dict(source_id='S1',chunk_id=self.a+'-0',document_id=self.a,location='here',kind='native',
                    filename='doc0',text='text0')
        common=dict(request_id='old',scope='document',document_id=self.a,selection_key=None)
        turns=[dict(common,id=7,role='user',content='previous question'),
               dict(common,id=8,role='assistant',content='UNVERIFIED_PROSE',sources=json.dumps([source]))]
        def history(cutoff=0):
            return materials.checked_history(turns,'document',self.a,selected,selection.stamp(selected),cutoff)
        verified=history()
        self.assertEqual(verified[0]['content'],'previous question')
        self.assertIn('text0',verified[1]['content'])
        self.assertNotIn('UNVERIFIED_PROSE',str(verified))
        self.assertFalse(history(7))
        for change in [dict(text='changed'),dict(document_id=self.b),dict(kind='ocr'),dict(deleted=True),
                       dict(chunk_id=self.b+'-0'),dict(filename='different')]:
            turns[1]['sources']=json.dumps([{**source,**change}])
            self.assertFalse(history())
        turns[1]['sources']=json.dumps([source])
        selected[0]['status']='partial'
        self.assertFalse(history())
        selected[0]['status']='ready'
        for turn in turns:turn['selection_key']='stale'
        self.assertFalse(history())

    def test_partial_requires_current_version(self):
        storage.update_doc(self.b,status='partial')
        p=dict(scope='selected',document_ids=[self.a,self.b])
        for quiz in (False,True):
            if quiz:p['document_id']=self.a
            with self.assertRaisesRegex(ValueError,'确认'):selection.resolve(p,quiz)
            version=storage.one('SELECT reading_version FROM documents WHERE id=?',(self.b,))['reading_version']
            p['read_ack']={self.b:version}
            self.assertEqual(len(selection.resolve(p,quiz)),2)
            storage.update_doc(self.b,parse_report=json.dumps(dict(version=quiz)))
            with self.assertRaisesRegex(ValueError,'确认'):selection.resolve(p,quiz)
            del p['read_ack']

    def test_approval_cannot_change_set(self):
        body=dict(scope='selected',document_ids=[self.a,self.b])
        path='/conversations/'+'f'*32+'/messages'
        with mock.patch.object(online_policy,'get_llm_config',return_value=dict(base_url='https://example.invalid',model='local')):
            gate=online_policy.Approvals()
            result=gate.preview(path,body)
            self.assertNotIn('doc2',result['scope'])
            with self.assertRaises(ValueError):
                gate.consume(path,dict(body,document_ids=[self.a,self.other],approval=result['ticket']))

    def test_only_selected_sources_visible(self):
        raw=json.dumps([dict(document_id=k,source_id='S'+str(i),text='private') for i,k in enumerate(self.keys[:3],1)])
        refs=materials.visible_sources(raw,'selected',selected=[self.a,self.b])
        self.assertEqual([x.get('text') for x in refs],['private','private',None])
        self.assertTrue(refs[-1]['deleted'])

    def test_paper_audit_and_stale_reparse(self):
        rows=selection.resolve(dict(document_id=self.a,document_ids=[self.a,self.b]),True)
        with mock.patch.object(assessment_service,'launch'):
            key=assessment_service.generate_assessment(self.a,5,'req',selection.stamp(rows))
        with storage.db() as c:
            c.execute("UPDATE assessments SET status='error' WHERE id=?",(key,))
        self.assertEqual([e['outcome'] for e in storage.allrows("SELECT * FROM material_events WHERE kind='quiz'")],['failed','failed'])
        paper=storage.one('SELECT * FROM assessments WHERE id=?',(key,))
        self.assertTrue(materials.assessment_available(paper))
        storage.update_doc(self.b,status='queued')
        storage.update_doc(self.b,status='ready')
        self.assertFalse(materials.assessment_available(paper))

    def test_legacy_paper_cannot_reuse_unconfirmed_partial_material(self):
        with mock.patch.object(assessment_service,'launch'):
            key=assessment_service.generate_assessment(self.a,5,'legacy')
        paper=storage.one('SELECT * FROM assessments WHERE id=?',(key,))
        self.assertTrue(materials.assessment_available(paper))
        storage.update_doc(self.a,status='partial')
        self.assertFalse(materials.assessment_available(paper))

    def image_case(self,raw,ocr=None):
        path=self.base/'fixture.png'
        if raw:path.write_bytes(raw)
        else:Image.new('RGB',(340,180),'white').save(path)
        storage.update_doc(self.a,status='queued',path=str(path))
        def run(*args,**kwargs):
            if ocr is None:raise FileNotFoundError('no local OCR')
            data=[dict(file='ocr-0.png',status='ok',lines=[dict(text=ocr)])]
            (self.base/'jobs'/self.a/'ocr-results.json').write_text(json.dumps(data),'utf8')
            return SimpleNamespace(returncode=0)
        with mock.patch.object(ingestion.subprocess,'run',side_effect=run),mock.patch.object(ingestion,'encoder') as encoder:
            encoder.split.side_effect=lambda t:[t]
            encoder.version.return_value='fixture'
            encoder.encode.return_value=[[1.0]]
            ingestion.Worker(mock.Mock()).process(storage.one('SELECT * FROM documents WHERE id=?',(self.a,)))
        return storage.one('SELECT * FROM documents WHERE id=?',(self.a,))

    def test_missing_ocr_view_only_removes_previous_chunks(self):
        row=self.image_case(None)
        self.assertEqual(row['status'],'view_only')
        self.assertIn('未转发',json.loads(row['warnings'])[0])
        self.assertFalse(storage.allrows('SELECT * FROM chunks WHERE document_id=?',(self.a,)))
        with self.assertRaises(ValueError):selection.resolve(dict(scope='document',document_id=self.a))

    def test_blank_and_damaged_distinct(self):
        self.assertEqual(self.image_case(None,'')['status'],'view_only')
        self.assertEqual(self.image_case(b'not an image')['status'],'error')

    def test_ocr_evidence_preserves_origin(self):
        row=self.image_case(None,'合成图中文字')
        self.assertEqual(row['status'],'partial')
        self.assertEqual(storage.one('SELECT kind,location FROM chunks WHERE document_id=?',(self.a,)),dict(kind='ocr',location='图片'))
