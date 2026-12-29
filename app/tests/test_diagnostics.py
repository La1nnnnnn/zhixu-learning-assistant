"""Synthetic cases only. No outbound service."""
from _support import TEMP
import unittest
from unittest.mock import Mock,patch
import json
from backend.services.diagnostics import Diagnostics,summary,advise,LABELS,ADVICE,VERSION

class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.settings=dict(api_key='PRIVATE_KEY',model='example',base_url='https://example.invalid')
        self.provider=Mock(return_value={'focus':'本机保存'})
        self.service=Diagnostics(lambda:self.settings,self.provider,lambda:True)
        self.run_id='a'*32
        self.states={k:'checked' for k in LABELS}
        self.states.update(network='limited',storage='limited')
        self.selection=dict(step='draft',group='F2',items=['storage','runtime'])
        self.preview=dict(run=self.run_id,action='preview',selection=self.selection)

    def observe(self):
        for section,state in self.states.items():
            ready=self.service.observe(self.run_id,dict(section=section,state=state,fact='PRIVATE'))
        return ready

    def ticket(self):
        self.assertTrue(self.observe())
        info=self.service.action(self.preview)
        return dict(action='confirm',run=self.run_id,confirmed=True,ticket=info['ticket'],report=info['report'])

    def test_each_single_retained_check_has_matching_advice(self):
        self.assertEqual(set(ADVICE),set(LABELS))
        for key,label in LABELS.items():
            with self.subTest(section=key):
                self.selection['items']=[key]
                self.provider.return_value={'focus':label}
                body=self.ticket()
                self.assertEqual(body['report']['版本'],VERSION)
                self.assertEqual(body['report']['已完成检查'],[label])
                result=self.service.action(body)
                self.assertEqual(result['status'],'advice')
                self.assertEqual(result['evidence'],label+' · '+body['report']['检查结果'][label])
                self.assertTrue(result['possible'] and result['step'])
        self.assertEqual(self.provider.call_count,len(LABELS))

    def test_empty_library_does_not_claim_search_or_text_exists(self):
        for key in ('files','progress','text','search'):
            with self.subTest(section=key),patch.dict(self.states,{key:'empty'}):
                self.selection['items']=[key]
                self.provider.return_value={'focus':LABELS[key]}
                result=self.service.action(self.ticket())
                self.assertEqual(result['status'],'advice')
                self.assertIn('暂无记录',result['evidence'])
                self.assertIn('没有',result['possible'])

    def test_attention_incomplete_offline_and_missing_config_are_ineligible(self):
        for i,(section,state) in enumerate([('runtime','attention'),('search','unknown'),('network','attention'),('config','attention')]):
            self.run_id=str(i)*32
            with patch.dict(self.states,{section:state}):
                self.assertFalse(self.observe())
                with self.assertRaises(ValueError):self.service.action(dict(self.preview,run=self.run_id))
        self.provider.assert_not_called()

    def test_skip_checks_is_rejected(self):
        with self.assertRaises(ValueError):self.service.action(self.preview)
        for key in ('runtime','tasks'):
            self.assertFalse(self.service.observe(self.run_id,dict(section=key,state='checked')))
        with self.assertRaises(ValueError):self.service.action(self.preview)
        self.provider.assert_not_called()

    def test_forbidden_categories_and_edited_preview_blocked(self):
        body=self.ticket()
        for extra in ('PRIVATE_KEY','原文','问题正文','完整聊天','个人答卷',r'C:\private\folder','完整日志'):
            with self.assertRaises(ValueError):summary(self.states,dict(self.selection,extra=extra))
            with self.assertRaises(ValueError):summary(self.states,dict(self.selection,items=['storage',extra]))
            with self.assertRaises(ValueError):self.service.action(dict(body,report={**body['report'],'错误摘要':extra}))
        self.provider.assert_not_called()
        self.service.action(body)
        self.assertNotIn('PRIVATE',str(self.provider.call_args.args[1]))

    def test_separate_consent_bound_to_selection_and_single_use(self):
        body=self.ticket()
        for value in (False,1,'yes',None):
            with self.assertRaises(ValueError):self.service.action(dict(body,confirmed=value))
        with self.assertRaises(ValueError):self.service.action(dict(body,ticket='lesson-approval'))
        with self.assertRaises(ValueError):self.service.action(dict(body,extra='chat'))
        self.provider.assert_not_called()
        answer=self.service.action(body)
        self.assertEqual(answer['status'],'advice')
        self.assertEqual(body['report']['已完成检查'],['启动环境','本机保存'])
        with self.assertRaises(ValueError):self.service.action(body)
        self.provider.assert_called_once()

    def test_cancel_and_changed_credentials(self):
        body=self.ticket()
        self.settings['api_key']='another_fake_key'
        with self.assertRaises(ValueError):self.service.action(body)
        self.service.action(dict(action='cancel',run=self.run_id))
        with self.assertRaises(ValueError):self.service.action(body)
        self.provider.assert_not_called()

    def test_expiration(self):
        body=self.ticket()
        with patch('backend.services.diagnostics.monotonic',return_value=10**15):
            with self.assertRaises(ValueError):self.service.action(body)
        self.provider.assert_not_called()

    def test_no_arbitrary_output_or_guess(self):
        self.provider.return_value={'focus':'网络状态','action':'PRIVATE resubmit'}
        answer=self.service.action(self.ticket())
        self.assertEqual(answer['status'],'insufficient')
        self.assertNotIn('PRIVATE',str(answer))

    def test_timeout_consumes_ticket_and_no_retry(self):
        self.provider.side_effect=TimeoutError('PRIVATE')
        body=self.ticket()
        result=self.service.action(body)
        self.assertEqual(result['status'],'unavailable')
        self.assertIn('费用未取得',result['cost'])
        with self.assertRaises(ValueError):self.service.action(body)
        self.provider.assert_called_once()
        self.assertNotIn('PRIVATE',str(result))

    def test_adapter_only_sends_selected_report(self):
        report=summary(self.states,self.selection)
        with patch('backend.services.diagnostics.build_opener') as opener:
            conn=opener.return_value.open
            conn.return_value.__enter__.return_value.read.return_value=json.dumps(
                {'choices':[{'message':{'content':'{"focus":"本机保存"}'}}]}).encode()
            self.assertEqual(advise(self.settings,report),{'focus':'本机保存'})
            req=conn.call_args.args[0]
            body=json.loads(req.data)
            self.assertEqual([m['role'] for m in body['messages']],['system','user'])
            self.assertEqual(json.loads(body['messages'][1]['content']),report)
            self.assertNotIn('PRIVATE',str(body))
            self.assertEqual(conn.call_args.kwargs['timeout'],20)
            conn.assert_called_once()
